"""Higher-Ed Phase U1 Business Logic: MOHE Eligibility, Admission Docs, Academic-ID Sequence & Financial Clearance."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.branding.asset_security import validate_tenant_slug_for_media

MAX_ADMISSION_DOC_BYTES = 5 * 1024 * 1024  # 5 MB

ADMISSION_DOC_MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

ALLOWED_HIGH_SCHOOL_STREAMS: frozenset[str] = frozenset({"SCIENTIFIC", "LITERARY", "TECHNICAL"})


def normalize_phone_digits(raw_phone: str | None) -> str:
    """Normalizes phone/WhatsApp strings to digits for safe lookup comparisons."""
    digits = re.sub(r"\D+", "", raw_phone or "")
    if digits.startswith("00967"):
        digits = digits[5:]
    elif digits.startswith("967") and len(digits) > 9:
        digits = digits[3:]
    if digits.startswith("0") and len(digits) >= 9:
        digits = digits[1:]
    return digits


def evaluate_yemeni_university_eligibility(
    *,
    high_school_percentage: float | Decimal,
    high_school_stream: str,
    specialization: dict[str, Any],
) -> dict[str, Any]:
    """Validates applicant High-School GPA & Stream against Yemeni MOHE specialization rules."""
    gpa = Decimal(str(high_school_percentage)).quantize(Decimal("0.01"))
    min_gpa = Decimal(str(specialization.get("min_high_school_gpa", "60.00"))).quantize(Decimal("0.01"))
    raw_streams = specialization.get("allowed_high_school_streams") or ["SCIENTIFIC", "LITERARY", "TECHNICAL"]
    allowed_streams = [str(s).strip().upper() for s in raw_streams if str(s).strip()]
    normalized_stream = (high_school_stream or "").strip().upper()

    stream_ok = normalized_stream in allowed_streams
    gpa_ok = gpa >= min_gpa

    stream_labels_ar = {
        "SCIENTIFIC": "العلمي",
        "LITERARY": "الأدبي",
        "TECHNICAL": "التقني / المهني",
    }
    allowed_ar = " / ".join(stream_labels_ar.get(s, s) for s in allowed_streams)

    reasons_ar: list[str] = []
    reasons_en: list[str] = []
    if not gpa_ok:
        reasons_ar.append(
            f"معدل الثانوية ({gpa}%) أقل من الحد الأدنى المطلوب لتخصص "
            f"{specialization.get('name_ar') or ''} ({min_gpa}%)."
        )
        reasons_en.append(
            f"High-school GPA ({gpa}%) is below the MOHE minimum ({min_gpa}%) for "
            f"{specialization.get('name_en') or 'this specialization'}."
        )
    if not stream_ok:
        reasons_ar.append(
            f"القسم الدراسي ({stream_labels_ar.get(normalized_stream, normalized_stream)}) "
            f"غير مؤهل لهذا التخصص (الأقسام المسموحة: {allowed_ar})."
        )
        reasons_en.append(
            f"High-school stream ({normalized_stream}) is not eligible for this program "
            f"(allowed: {', '.join(allowed_streams)})."
        )

    return {
        "eligible": bool(gpa_ok and stream_ok),
        "gpa_ok": bool(gpa_ok),
        "stream_ok": bool(stream_ok),
        "high_school_percentage": float(gpa),
        "high_school_stream": normalized_stream,
        "min_high_school_gpa": float(min_gpa),
        "allowed_high_school_streams": allowed_streams,
        "reasons_ar": reasons_ar,
        "reasons_en": reasons_en,
    }


def _verify_admission_doc_magic_bytes(raw_bytes: bytes, ext: str) -> None:
    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("File bytes do not match a valid PDF signature (%PDF-).")
    elif ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File bytes do not match a valid PNG signature.")
    elif ext == ".jpg":
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError("File bytes do not match a valid JPEG signature.")
    elif ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise ValueError("File bytes do not match a valid WebP signature.")
    else:
        raise ValueError(f"Unsupported document extension: {ext}")


def _infer_ext_from_magic(raw_bytes: bytes) -> str | None:
    if raw_bytes.startswith(b"%PDF-"):
        return ".pdf"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return ".webp"
    return None


def validate_and_store_admission_document(
    *,
    media_root: Path,
    tenant_slug: str,
    raw_bytes: bytes,
    content_type: str,
    original_filename: str | None = None,
    media_base_url: str = "/media",
    max_bytes: int = MAX_ADMISSION_DOC_BYTES,
) -> dict[str, Any]:
    """Magic-byte validates (.pdf/.png/.jpg/.webp) and confines uploads to `/media/{tenant_slug}/admissions/`."""
    slug = validate_tenant_slug_for_media(tenant_slug)
    if not raw_bytes:
        raise ValueError("Uploaded document is empty.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Document exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.")

    mime = (content_type or "").split(";", 1)[0].strip().lower()
    ext = ADMISSION_DOC_MIME_TO_EXT.get(mime)
    if not ext:
        ext = _infer_ext_from_magic(raw_bytes)
    if not ext:
        raise ValueError("Unsupported file type. Allowed formats: PDF, PNG, JPG, WebP.")

    _verify_admission_doc_magic_bytes(raw_bytes, ext)

    digest = hashlib.sha256(raw_bytes).hexdigest()
    target_dir = (media_root / slug / "admissions").resolve()
    root_resolved = media_root.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    if not target_dir.is_relative_to(root_resolved):
        raise ValueError("Confined admission directory escaped MEDIA_ROOT boundary.")

    filename = f"adm-{digest[:16]}-{secrets.token_hex(3)}{ext}"
    dest = (target_dir / filename).resolve()
    if not dest.is_relative_to(target_dir):
        raise ValueError("Resolved admission file path escaped tenant admissions directory.")

    dest.write_bytes(raw_bytes)
    public_url = f"{media_base_url.rstrip('/')}/{slug}/admissions/{filename}"
    safe_original = re.sub(r"[^A-Za-z0-9._\-\u0600-\u06FF ]+", "_", (original_filename or filename)).strip()[:140]
    return {
        "url": public_url,
        "filename": safe_original or filename,
        "stored_filename": filename,
        "content_type": mime or f"application/{ext.lstrip('.')}",
        "size_bytes": len(raw_bytes),
        "sha256": digest,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }


def extract_year_prefix(academic_year_label: str | None) -> str:
    m = re.search(r"(20\d{2})", academic_year_label or "")
    if m:
        return m.group(1)
    return str(datetime.now(timezone.utc).year)


async def generate_unique_application_no(
    db: AsyncSession,
    *,
    academic_year_label: str | None = None,
) -> str:
    """Generates a unique trackable electronic admission number `ADM-2026-XXXXX`."""
    year = extract_year_prefix(academic_year_label)
    for _ in range(25):
        candidate = f"ADM-{year}-{secrets.randbelow(90000) + 10000}"
        exists = (
            await db.execute(
                text(
                    "SELECT 1 FROM university_admission_applications WHERE application_no = :no LIMIT 1"
                ),
                {"no": candidate},
            )
        ).scalar_one_or_none()
        if not exists:
            return candidate
    return f"ADM-{year}-{secrets.token_hex(4).upper()}"


async def generate_next_academic_no(
    db: AsyncSession,
    *,
    academic_year_label: str | None = None,
) -> str:
    """Atomically allocates the next sequential University Academic ID (`الرقم الأكاديمي`, e.g. `202610001`)."""
    year = extract_year_prefix(academic_year_label)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('higher_ed_academic_no_seq'))"))

    pattern = f"^{year}[0-9]{{5,}}$"
    max_seq = (
        await db.execute(
            text(
                """
                SELECT COALESCE(MAX(seq_num), 10000) AS max_seq
                FROM (
                    SELECT CAST(SUBSTRING(issued_academic_no FROM 5) AS BIGINT) AS seq_num
                    FROM university_admission_applications
                    WHERE issued_academic_no ~ :pat
                    UNION ALL
                    SELECT CAST(SUBSTRING(admission_no FROM 5) AS BIGINT) AS seq_num
                    FROM students
                    WHERE admission_no ~ :pat
                    UNION ALL
                    SELECT CAST(SUBSTRING(username FROM 5) AS BIGINT) AS seq_num
                    FROM users
                    WHERE username ~ :pat
                ) combined
                """
            ),
            {"pat": pattern},
        )
    ).scalar_one()

    next_num = max(int(max_seq or 10000), 10000) + 1
    return f"{year}{next_num}"


def resolve_initial_student_password(
    *,
    national_id_no: str | None,
    high_school_seat_no: str | None,
    phone_whatsapp: str | None,
) -> tuple[str, str]:
    """Determines initial activation credential (National ID -> High-School Seat No -> Phone -> random)."""
    nid = (national_id_no or "").strip()
    if len(nid) >= 4:
        return nid, "NATIONAL_ID"
    seat = (high_school_seat_no or "").strip()
    if len(seat) >= 4:
        return seat, "HIGH_SCHOOL_SEAT_NO"
    phone_digits = re.sub(r"\D+", "", phone_whatsapp or "")
    if len(phone_digits) >= 6:
        return phone_digits, "PHONE_WHATSAPP"
    return f"STU{secrets.randbelow(900000) + 100000}", "GENERATED_PIN"


async def evaluate_student_financial_clearance(
    db: AsyncSession,
    *,
    student_id: str,
    default_currency: str = "USD",
) -> dict[str, Any]:
    """Evaluates real-time student AR balance from `student_invoices` for Financial Clearance."""
    row = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*)::int AS invoice_count,
                    COALESCE(SUM(net_amount + COALESCE(late_fee_amount, 0) - COALESCE(credited_amount, 0)), 0) AS total_billed,
                    COALESCE(SUM(paid_amount), 0) AS total_paid,
                    COALESCE(SUM(GREATEST(net_amount + COALESCE(late_fee_amount, 0) - COALESCE(credited_amount, 0) - paid_amount, 0)), 0) AS outstanding_balance,
                    COALESCE(SUM(
                        CASE
                            WHEN due_date < CURRENT_DATE
                             AND (net_amount + COALESCE(late_fee_amount, 0) - COALESCE(credited_amount, 0) - paid_amount) > 0
                            THEN 1 ELSE 0
                        END
                    ), 0)::int AS overdue_count,
                    MAX(currency_code) AS currency_code
                FROM student_invoices
                WHERE student_id = CAST(:sid AS uuid)
                  AND status NOT IN ('VOID', 'CANCELLED', 'DRAFT')
                """
            ),
            {"sid": student_id},
        )
    ).mappings().first()

    total_billed = Decimal(str(row["total_billed"] if row else 0)).quantize(Decimal("0.01"))
    total_paid = Decimal(str(row["total_paid"] if row else 0)).quantize(Decimal("0.01"))
    outstanding = Decimal(str(row["outstanding_balance"] if row else 0)).quantize(Decimal("0.01"))
    overdue_count = int(row["overdue_count"] if row else 0)
    invoice_count = int(row["invoice_count"] if row else 0)
    currency_code = str((row["currency_code"] if row and row["currency_code"] else None) or default_currency)

    cleared = outstanding <= Decimal("0.00")
    return {
        "student_id": student_id,
        "financial_clearance_ok": cleared,
        "invoice_count": invoice_count,
        "total_billed": float(total_billed),
        "total_paid": float(total_paid),
        "outstanding_balance": float(outstanding),
        "overdue_count": overdue_count,
        "currency_code": currency_code,
        "status_label_ar": "مُخلى مالياً (لا توجد مستحقات متأخرة)" if cleared else f"غير مُخلى مالياً — رصيد مستحق: {outstanding} {currency_code}",
        "status_label_en": "Financially Cleared (Zero Outstanding Balance)" if cleared else f"Financial Hold — Outstanding Balance: {outstanding} {currency_code}",
    }
