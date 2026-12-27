"""Multi-Scope Libraries (Tenant, Campus, Grade & Digital E-Library) & Smart Circulation Router.

Phases E4 + Accounting Phase 2 + Education Upgrade Phase 4 (Migration 0026):
  - Multi-scope Library Collections (Tenant / Campus / Grade / Digital) with loan & fine policies
  - Rich Cataloged Titles (ISBN-13, DDC call number, publisher, edition, language, tags, bilingual
    summaries, cover image & digital PDF/EPUB upload with strict magic-byte validation, plus
    authenticated inline stream confined to `/media/{tenant_slug}/library/`)
  - Individual Physical Copies with sequential barcode/accession auto-generation &
    Printable Barcode/Spine Labels PDF via `pdf_engine.py`
  - Circulation Desk: Atomic Check-Out (enforcing collection loan limits & reservation priority),
    Check-In (auto-calculating overdue fine & posting balanced GL entry via Phase 2 hook
    `DR 1200 / CR 4150` + collection `DR 1101 / CR 1200`), Renew, and Reservations Queue
  - Parent / Student / Teacher Portal OPAC: searchable catalog, inline eBook reading, active loans,
    fines, and self-service reservations with strict cross-student isolation.
"""
from __future__ import annotations

import html as html_lib
import io
import json
import os
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import CANONICAL_23_GRADES
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import MEDIA_ROOT, render_branded_pdf
from app.modules.finance.gl_service import (
    ACCOUNT_LIBRARY_FINES_REVENUE,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_TUITION_RECEIVABLE,
    JournalLineInput,
    post_journal_entry,
    quantize_money,
    resolve_locked_fx_rate,
)

library_router = APIRouter(prefix="/api/v1/library", tags=["Multi-Scope Library & E-Library"])

VALID_GRADE_CODES: frozenset[str] = frozenset(g.code for g in CANONICAL_23_GRADES)
ALLOWED_DIGITAL_ASSET_EXTS: frozenset[str] = frozenset(
    {".pdf", ".epub", ".mp3", ".m4a", ".wav", ".mp4", ".webm"}
)

ALLOWED_COVER_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

ALLOWED_EBOOK_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".epub": "application/epub+zip",
}

BLOCKED_ACTIVE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".php", ".phtml", ".exe", ".sh", ".bat", ".cmd", ".ps1", ".js", ".mjs",
        ".cjs", ".html", ".htm", ".svg", ".xml", ".jsp", ".asp", ".aspx", ".py", ".rb",
    }
)

MAX_COVER_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_EBOOK_FILE_BYTES = 80 * 1024 * 1024   # 80 MB
MAX_EPUB_UNCOMPRESSED_BYTES = 150 * 1024 * 1024
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b")

# Code 39 encoding table (1=narrow, 3=wide; bars/spaces alternate starting with bar)
_CODE39_PATTERNS: dict[str, str] = {
    "0": "111221211", "1": "211211112", "2": "112211112", "3": "212211111",
    "4": "111221112", "5": "211221111", "6": "112221111", "7": "111211212",
    "8": "211211211", "9": "112211211", "A": "211112112", "B": "112112112",
    "C": "212112111", "D": "111122112", "E": "211122111", "F": "112122111",
    "G": "111112212", "H": "211112211", "I": "112112211", "J": "111122211",
    "K": "211111122", "L": "112111122", "M": "212111121", "N": "111121122",
    "O": "211121121", "P": "112121121", "Q": "111111222", "R": "211111221",
    "S": "112111221", "T": "111121221", "U": "221111112", "V": "122111112",
    "W": "222111111", "X": "121121112", "Y": "221121111", "Z": "122121111",
    "-": "121111212", ".": "221111211", " ": "122111211", "$": "121212111",
    "/": "121211121", "+": "121112121", "%": "111212121", "*": "121121211",
}


# ------------------------------------------------------------------
# Permission & Media Validation Helpers
# ------------------------------------------------------------------
def _require_any_permission(*perm_codes: str) -> Callable[..., Any]:
    async def _dep(current_user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if any(has_permission(current_user.permissions, p) for p in perm_codes):
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission (one of: {', '.join(perm_codes)})",
        )

    return _dep


def validate_library_scope(
    scope_type: str,
    *,
    campus_id: str | None = None,
    grade_code: str | None = None,
    grade_id: str | None = None,
) -> dict[str, Any]:
    scope = (scope_type or "").strip().upper()
    if scope not in {"TENANT", "CAMPUS", "GRADE", "DIGITAL"}:
        raise ValueError(f"Invalid library scope_type '{scope}'.")
    if scope == "CAMPUS" and not campus_id:
        raise ValueError("CAMPUS-scoped library collection requires campus_id.")
    if scope == "GRADE":
        gc = (grade_code or "").strip().upper()
        if not grade_id and gc not in VALID_GRADE_CODES:
            raise ValueError(
                f"GRADE-scoped collection requires valid grade_code (PRE0..PG-PHD) or grade_id, got '{gc}'."
            )
    return {"scope_type": scope, "campus_id": campus_id, "grade_code": grade_code, "grade_id": grade_id}


def validate_digital_library_asset_url(url: str | None, tenant_slug: str) -> str | None:
    if not url:
        return None
    cleaned = url.strip()
    expected = f"/media/{tenant_slug.strip().lower()}/"
    if not cleaned.startswith(expected):
        raise ValueError(f"Digital e-library asset must be confined to '{expected}'.")
    if ".." in cleaned or "\\" in cleaned or "?" in cleaned or "#" in cleaned:
        raise ValueError("Digital asset URL contains forbidden path characters.")
    ext = Path(cleaned).suffix.lower()
    if ext not in ALLOWED_DIGITAL_ASSET_EXTS:
        raise ValueError(f"Unsupported digital library asset extension '{ext}'.")
    return cleaned


def _estimate_pdf_pages(raw_bytes: bytes) -> int:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        return max(1, len(reader.pages))
    except Exception:
        matches = _PDF_PAGE_RE.findall(raw_bytes)
        return max(1, len(matches)) if matches else 1


def validate_library_upload_bytes(
    filename: str,
    raw_bytes: bytes,
    *,
    allowed_extensions: dict[str, str],
    max_bytes: int,
) -> tuple[str, str, str, int | None]:
    """Strict magic-byte + double-extension validation. Returns (display_name, disk_name, mime, page_count)."""
    display_name = Path(filename or "upload.bin").name.strip()
    if not display_name or ".." in display_name or "/" in display_name or "\\" in display_name or "\x00" in display_name:
        raise ValueError("Invalid filename or path traversal detected.")
    parts = display_name.lower().split(".")
    if len(parts) < 2:
        raise ValueError(f"File '{display_name}' must have a valid extension.")
    ext = f".{parts[-1]}"
    if ext in BLOCKED_ACTIVE_EXTENSIONS:
        raise ValueError(f"Blocked executable/script extension '{ext}'.")
    for mid in parts[1:-1]:
        if f".{mid}" in BLOCKED_ACTIVE_EXTENSIONS:
            raise ValueError(f"Blocked double-extension filename '{display_name}'.")
    mime = allowed_extensions.get(ext)
    if not mime:
        allowed_str = ", ".join(sorted(e.lstrip(".").upper() for e in allowed_extensions))
        raise ValueError(f"Unsupported extension '{ext}'. Allowed: {allowed_str}.")
    if not raw_bytes:
        raise ValueError("Uploaded file is empty (0 bytes).")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Uploaded file exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")

    page_count: int | None = None
    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("Spoofed PDF rejected: missing %PDF- magic header.")
        page_count = _estimate_pdf_pages(raw_bytes)
    elif ext == ".epub":
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise ValueError("Spoofed EPUB rejected: missing ZIP archive magic header.")
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                infos = zf.infolist()
                if sum(i.file_size for i in infos) > MAX_EPUB_UNCOMPRESSED_BYTES:
                    raise ValueError("EPUB uncompressed archive exceeds size ceiling.")
                names = {i.filename for i in infos}
                has_container = "META-INF/container.xml" in names
                has_mime = "mimetype" in names and b"epub" in zf.read("mimetype")[:64].lower()
                if not (has_container or has_mime):
                    raise ValueError("Spoofed EPUB rejected: missing EPUB container/mimetype structure.")
        except zipfile.BadZipFile as exc:
            raise ValueError("Corrupt or spoofed EPUB file.") from exc
    elif ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Spoofed PNG rejected: missing PNG magic header.")
    elif ext in {".jpg", ".jpeg"}:
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError("Spoofed JPEG rejected: missing JPEG magic header.")
    elif ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise ValueError("Spoofed WEBP rejected: missing RIFF/WEBP magic header.")

    safe_stem = _SAFE_STEM_RE.sub("_", Path(display_name).stem).strip("_")[:64] or "book"
    canon_ext = ".jpg" if ext == ".jpeg" else ext
    disk_name = f"{uuid.uuid4().hex[:12]}_{safe_stem}{canon_ext}"
    return display_name, disk_name, mime, page_count


def _resolve_library_media_dir(tenant_slug: str, subdir: str) -> tuple[Path, str]:
    slug = tenant_slug.strip().lower()
    if not slug or "/" in slug or "\\" in slug or ".." in slug:
        raise HTTPException(status_code=400, detail="Invalid tenant slug for media confinement.")
    root = Path(os.getenv("MEDIA_ROOT", str(MEDIA_ROOT))).resolve()
    tenant_lib_root = (root / slug / "library").resolve()
    target_dir = (tenant_lib_root / subdir).resolve()
    if not target_dir.is_relative_to(tenant_lib_root):
        raise HTTPException(status_code=400, detail="Invalid library media subdirectory.")
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir, f"/media/{slug}/library/{subdir}"


def _resolve_confined_library_file(media_url_or_path: str, tenant_slug: str) -> Path:
    slug = tenant_slug.strip().lower()
    expected_prefix = f"/media/{slug}/library/"
    cleaned = (media_url_or_path or "").strip()
    if not cleaned.startswith(expected_prefix) or ".." in cleaned or "\\" in cleaned:
        raise HTTPException(status_code=403, detail="Library file path outside tenant media confinement.")
    rel = cleaned[len(expected_prefix):]
    root = Path(os.getenv("MEDIA_ROOT", str(MEDIA_ROOT))).resolve()
    tenant_lib_root = (root / slug / "library").resolve()
    candidate = (tenant_lib_root / rel).resolve()
    if not candidate.is_relative_to(tenant_lib_root):
        raise HTTPException(status_code=403, detail="Path traversal blocked.")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Digital library file not found on storage.")
    return candidate


def _render_code39_svg(barcode_text: str, *, height: int = 34) -> str:
    """Renders a crisp, scanner-readable inline SVG Code 39 barcode with zero external deps."""
    clean = re.sub(r"[^A-Z0-9\-\.\ \$\/\+%]", "-", (barcode_text or "").upper())[:32]
    encoded = f"*{clean}*"
    x = 4
    narrow = 1.3
    wide = 3.2
    rects: list[str] = []
    for ch in encoded:
        pat = _CODE39_PATTERNS.get(ch, _CODE39_PATTERNS["-"])
        for idx, digit in enumerate(pat):
            w = wide if digit == "2" else narrow
            if idx % 2 == 0:
                rects.append(f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="{height}" fill="#0f172a"/>')
            x += w
        x += narrow  # inter-character gap
    total_w = max(80.0, x + 4)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.1f} {height}" '
        f'width="100%" height="{height}" preserveAspectRatio="xMidYMid meet">'
        + "".join(rects)
        + "</svg>"
    )


def build_library_fine_gl_entry(
    *,
    student_id: str,
    loan_id: str,
    overdue_days: int,
    daily_rate: float,
    currency_code: str = "YER",
    debit_gl_code: str = "1200",
    credit_gl_code: str = "4150",
) -> dict[str, Any]:
    """Builds a strictly balanced Double-Entry GL journal & invoice payload for overdue library fines."""
    if overdue_days <= 0:
        raise ValueError("Overdue days must be positive to assess a library fine.")
    if daily_rate <= 0:
        raise ValueError("Daily fine rate must be positive.")

    amount = (Decimal(str(overdue_days)) * Decimal(str(daily_rate))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    lines = [
        {
            "gl_account_code": debit_gl_code,
            "side": "DEBIT",
            "debit": float(amount),
            "credit": 0.0,
            "memo": f"Accounts Receivable — Library Overdue Fine ({overdue_days}d)",
        },
        {
            "gl_account_code": credit_gl_code,
            "side": "CREDIT",
            "debit": 0.0,
            "credit": float(amount),
            "memo": f"Library Fines & Fees Revenue — Loan {loan_id}",
        },
    ]
    total_debit = sum(Decimal(str(l["debit"])) for l in lines)
    total_credit = sum(Decimal(str(l["credit"])) for l in lines)
    assert total_debit == total_credit and total_debit > 0, "Library fine GL journal must balance"

    return {
        "student_id": student_id,
        "loan_id": loan_id,
        "amount": float(amount),
        "currency_code": currency_code.upper(),
        "debit_gl_code": debit_gl_code,
        "credit_gl_code": credit_gl_code,
        "total_debit": float(total_debit),
        "total_credit": float(total_credit),
        "balanced": True,
        "lines": lines,
    }


async def _assess_and_post_library_fine_gl(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    actor_user_id: str,
    loan_id: str,
    student_id: str | None,
    staff_user_id: str | None,
    overdue_days: int,
    daily_rate: float,
    currency_code: str | None = None,
    credit_gl_code: str = ACCOUNT_LIBRARY_FINES_REVENUE,
    campus_id_hint: UUID | None = None,
) -> dict[str, Any]:
    """Shared Phase 2 GL fine assessment hook (DR 1200 / CR 4150). Caller commits."""
    base_cur = (tenant.currency_code or "USD").upper()
    tx_cur = (currency_code or base_cur).upper()
    cr_code = (credit_gl_code or ACCOUNT_LIBRARY_FINES_REVENUE).strip()
    gl_payload = build_library_fine_gl_entry(
        student_id=student_id or staff_user_id or "",
        loan_id=loan_id,
        overdue_days=overdue_days,
        daily_rate=daily_rate,
        currency_code=tx_cur,
        debit_gl_code=ACCOUNT_TUITION_RECEIVABLE,
        credit_gl_code=cr_code,
    )
    fine_amt = quantize_money(gl_payload["amount"])
    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_fines (
                    loan_id, student_id, staff_user_id, amount, currency_code,
                    debit_gl_code, credit_gl_code, status, created_by
                ) VALUES (
                    CAST(:loan_id AS uuid), CAST(:student_id AS uuid), CAST(:staff_uid AS uuid),
                    :amount, :currency, :dr_gl, :cr_gl, 'POSTED', CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, amount, currency_code, debit_gl_code, credit_gl_code, status
                """
            ),
            {
                "loan_id": loan_id,
                "student_id": student_id,
                "staff_uid": staff_user_id,
                "amount": fine_amt,
                "currency": tx_cur,
                "dr_gl": gl_payload["debit_gl_code"],
                "cr_gl": gl_payload["credit_gl_code"],
                "actor": actor_user_id,
            },
        )
    ).mappings().one()

    campus_id = campus_id_hint
    if campus_id is None and student_id:
        campus_id = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(
                        (SELECT campus_id FROM student_enrollments WHERE student_id = CAST(:sid AS uuid) ORDER BY enrolled_at DESC LIMIT 1),
                        (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                    )
                    """
                ),
                {"sid": student_id},
            )
        ).scalar_one()
    if campus_id is None:
        campus_id = (
            await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one()

    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    posted_je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=today_dt,
        reference_type="LIBRARY_FINE",
        reference_id=UUID(row["id"]),
        description=f"Library Overdue Fine ({overdue_days}d) Loan {loan_id[:8]}",
        lines=[
            JournalLineInput(account_code=ACCOUNT_TUITION_RECEIVABLE, debit=fine_amt),
            JournalLineInput(account_code=cr_code, credit=fine_amt),
        ],
        created_by=actor_user_id,
        entry_prefix="LIB-JE",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_cur,
        idempotency_key=f"lib-fine:{row['id']}",
    )
    await db.execute(
        text("UPDATE library_fines SET journal_entry_id = CAST(:je AS uuid) WHERE id = CAST(:fid AS uuid)"),
        {"je": posted_je["journal_entry_id"], "fid": row["id"]},
    )
    return {
        **dict(row),
        "amount": float(fine_amt),
        "journal_entry_id": posted_je["journal_entry_id"],
        "gl_journal": gl_payload,
        "posted_journal": posted_je,
    }


async def _assert_portal_student_access(
    db: AsyncSession,
    current_user: AuthenticatedUser,
    student_id: UUID | None,
) -> tuple[str | None, list[str]]:
    """Enforces strict cross-student isolation for STUDENT & PARENT portal calls."""
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])
    if is_staff:
        return (str(student_id) if student_id else None), ([str(student_id)] if student_id else [])

    if "STUDENT" in roles:
        own_id = (
            await db.execute(
                text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
                {"uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not own_id:
            return None, []
        if student_id and str(student_id) != str(own_id):
            raise HTTPException(status_code=403, detail="Cross-student access forbidden.")
        return str(own_id), [str(own_id)]

    if "PARENT" in roles:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT sg.student_id::text
                    FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE g.user_id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).scalars().all()
        linked_ids = [str(x) for x in rows]
        if student_id:
            if str(student_id) not in linked_ids:
                raise HTTPException(status_code=403, detail="Cross-student access forbidden.")
            return str(student_id), linked_ids
        return (linked_ids[0] if linked_ids else None), linked_ids

    raise HTTPException(status_code=403, detail="Portal access forbidden.")


async def _generate_next_copy_barcodes(
    db: AsyncSession,
    *,
    collection_code: str,
    count: int,
) -> list[tuple[str, str]]:
    """Generates `count` collision-free sequential (barcode, accession_no) tuples."""
    prefix = re.sub(r"[^A-Z0-9]", "", (collection_code or "LIB").upper())[:6] or "LIB"
    yr = date.today().year
    base_prefix = f"LIB-{prefix}-{yr}-"
    existing_max = (
        await db.execute(
            text(
                """
                SELECT COALESCE(
                    MAX(
                        CASE
                            WHEN barcode ~ ('^' || :pfx || '[0-9]+$')
                            THEN SUBSTRING(barcode FROM LENGTH(:pfx) + 1)::BIGINT
                            ELSE 0
                        END
                    ),
                    0
                )
                FROM library_copies
                WHERE barcode LIKE (:pfx || '%')
                """
            ),
            {"pfx": base_prefix},
        )
    ).scalar_one()
    start = int(existing_max or 0) + 1
    out: list[tuple[str, str]] = []
    for idx in range(count):
        seq = start + idx
        bc = f"{base_prefix}{seq:05d}"
        acc = f"ACC-{yr}-{prefix}-{seq:05d}"
        out.append((bc, acc))
    return out


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class LibraryCollectionCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    scope_type: Literal["TENANT", "CAMPUS", "GRADE", "DIGITAL"] = "TENANT"
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    grade_code: str | None = None
    name_ar: str = Field(..., min_length=2, max_length=180)
    name_en: str = Field(..., min_length=2, max_length=180)
    description_en: str | None = None
    description_ar: str | None = None
    loan_days_default: int = Field(default=14, ge=1, le=365)
    daily_fine_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    max_loans_per_student: int = Field(default=3, ge=1, le=50)
    is_digital_enabled: bool = True


class LibraryCollectionPatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    description_en: str | None = None
    description_ar: str | None = None
    scope_type: Literal["TENANT", "CAMPUS", "GRADE", "DIGITAL"] | None = None
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    grade_code: str | None = None
    loan_days_default: int | None = Field(default=None, ge=1, le=365)
    daily_fine_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    max_loans_per_student: int | None = Field(default=None, ge=1, le=50)
    is_digital_enabled: bool | None = None
    is_active: bool | None = None


class LibraryItemCreate(BaseModel):
    collection_id: UUID
    ddc_code: str = Field(default="000", min_length=1, max_length=32)
    ddc_call_number: str | None = Field(default=None, max_length=64)
    marc_record_json: dict[str, Any] = Field(default_factory=dict)
    isbn: str | None = Field(default=None, max_length=32)
    isbn_13: str | None = Field(default=None, max_length=32)
    title_ar: str = Field(..., min_length=2, max_length=255)
    title_en: str = Field(..., min_length=2, max_length=255)
    author_name: str = Field(..., min_length=2, max_length=180)
    publisher: str | None = Field(default=None, max_length=180)
    publish_year: int | None = Field(default=None, ge=1400, le=2100)
    edition: str | None = Field(default=None, max_length=60)
    language: str = Field(default="ar", max_length=32)
    media_type: Literal["PRINT", "EBOOK_PDF", "EPUB", "AUDIO", "VIDEO"] = "PRINT"
    cover_image_url: str | None = None
    digital_asset_url: str | None = None
    digital_file_path: str | None = None
    is_downloadable: bool = True
    subjects_tags: list[str] = Field(default_factory=list)
    summary_en: str | None = None
    summary_ar: str | None = None
    linked_curriculum_code: str | None = None
    linked_exam_code: str | None = None
    # Optional convenience to auto-generate N physical copies on creation
    initial_copies_count: int = Field(default=0, ge=0, le=100)
    campus_id: UUID | None = None
    shelf_location: str | None = Field(default=None, max_length=80)
    aisle_location: str | None = Field(default=None, max_length=80)


class LibraryItemPatchPayload(BaseModel):
    collection_id: UUID | None = None
    ddc_code: str | None = Field(default=None, max_length=32)
    ddc_call_number: str | None = Field(default=None, max_length=64)
    isbn: str | None = Field(default=None, max_length=32)
    isbn_13: str | None = Field(default=None, max_length=32)
    title_ar: str | None = Field(default=None, min_length=2, max_length=255)
    title_en: str | None = Field(default=None, min_length=2, max_length=255)
    author_name: str | None = Field(default=None, min_length=2, max_length=180)
    publisher: str | None = Field(default=None, max_length=180)
    publish_year: int | None = Field(default=None, ge=1400, le=2100)
    edition: str | None = Field(default=None, max_length=60)
    language: str | None = Field(default=None, max_length=32)
    media_type: Literal["PRINT", "EBOOK_PDF", "EPUB", "AUDIO", "VIDEO"] | None = None
    is_downloadable: bool | None = None
    subjects_tags: list[str] | None = None
    summary_en: str | None = None
    summary_ar: str | None = None
    linked_curriculum_code: str | None = None
    linked_exam_code: str | None = None


class LibraryCopyBatchCreate(BaseModel):
    count: int = Field(default=1, ge=1, le=100)
    campus_id: UUID | None = None
    shelf_location: str | None = Field(default=None, max_length=80)
    aisle_location: str | None = Field(default=None, max_length=80)
    condition: Literal["NEW", "GOOD", "WORN", "DAMAGED", "LOST"] = "NEW"
    status: Literal["AVAILABLE", "LOANED", "RESERVED", "MAINTENANCE"] = "AVAILABLE"
    custom_barcode: str | None = Field(default=None, max_length=64)
    custom_accession_no: str | None = Field(default=None, max_length=64)
    acquired_date: date | None = None
    notes: str | None = None


class LibraryCopyPatchPayload(BaseModel):
    campus_id: UUID | None = None
    shelf_location: str | None = Field(default=None, max_length=80)
    aisle_location: str | None = Field(default=None, max_length=80)
    condition: Literal["NEW", "GOOD", "WORN", "DAMAGED", "LOST"] | None = None
    status: Literal["AVAILABLE", "LOANED", "RESERVED", "MAINTENANCE"] | None = None
    notes: str | None = None


class BarcodeLabelsPdfRequest(BaseModel):
    copy_ids: list[UUID] = Field(default_factory=list)
    item_ids: list[UUID] = Field(default_factory=list)
    locale: str = "ar"


class CirculationCheckoutRequest(BaseModel):
    copy_barcode: str | None = Field(default=None, max_length=64)
    copy_id: UUID | None = None
    borrower_type: Literal["STUDENT", "STAFF"] = "STUDENT"
    student_id: UUID | None = None
    student_code: str | None = Field(default=None, max_length=64)
    staff_user_id: UUID | None = None
    staff_code: str | None = Field(default=None, max_length=120)
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class CirculationCheckinRequest(BaseModel):
    loan_id: UUID | None = None
    copy_barcode: str | None = Field(default=None, max_length=64)
    return_condition: Literal["NEW", "GOOD", "WORN", "DAMAGED", "LOST"] = "GOOD"
    return_date: date | None = None
    daily_fine_override: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    waive_fine: bool = False
    notes: str | None = Field(default=None, max_length=500)


class CirculationRenewRequest(BaseModel):
    loan_id: UUID
    extra_days: int | None = Field(default=None, ge=1, le=90)


class ReservationCreateRequest(BaseModel):
    item_id: UUID
    borrower_type: Literal["STUDENT", "STAFF"] = "STUDENT"
    student_id: UUID | None = None
    student_code: str | None = None
    staff_user_id: UUID | None = None
    expires_in_days: int = Field(default=7, ge=1, le=30)
    notes: str | None = Field(default=None, max_length=400)


class PortalReservationCreateRequest(BaseModel):
    item_id: UUID
    student_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=300)


class LibraryFinePostPayload(BaseModel):
    loan_id: UUID
    student_id: UUID
    overdue_days: int = Field(..., ge=1, le=365)
    daily_rate: float = Field(..., gt=0)
    currency_code: str = Field(default="YER", max_length=8)
    credit_gl_code: str = Field(default="4150", max_length=20)


# ------------------------------------------------------------------
# 1. Library Collections CRUD
# ------------------------------------------------------------------
@library_router.get("/collections")
async def list_library_collections(
    scope_type: str | None = Query(default=None),
    grade_code: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conds = ["1=1"]
    params: dict[str, Any] = {}
    if scope_type:
        conds.append("lc.scope_type = :scope")
        params["scope"] = scope_type.strip().upper()
    if grade_code:
        conds.append("lc.grade_code = :gc")
        params["gc"] = grade_code.strip().upper()
    if campus_id is not None:
        conds.append("(lc.campus_id = :cid OR lc.campus_id IS NULL)")
        params["cid"] = campus_id
    elif not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conds.append("(lc.campus_id IS NULL OR lc.campus_id = ANY(:allowed_campuses))")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT lc.id::text AS id, lc.code, lc.scope_type,
                       lc.campus_id::text AS campus_id,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       lc.grade_id::text AS grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       lc.grade_code, lc.name_ar, lc.name_en,
                       lc.description_en, lc.description_ar,
                       lc.loan_days_default, lc.daily_fine_amount::float AS daily_fine_amount,
                       lc.max_loans_per_student, lc.is_digital_enabled,
                       lc.is_active, lc.created_at,
                       (SELECT COUNT(*) FROM library_items li WHERE li.collection_id = lc.id)::int AS titles_count,
                       (SELECT COUNT(*) FROM library_copies cp JOIN library_items li2 ON li2.id = cp.item_id WHERE li2.collection_id = lc.id)::int AS copies_count
                FROM library_collections lc
                LEFT JOIN campuses c ON c.id = lc.campus_id
                LEFT JOIN programs_or_grades pg ON pg.id = lc.grade_id
                WHERE {' AND '.join(conds)}
                ORDER BY lc.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@library_router.post("/collections", status_code=201)
async def create_library_collection(
    body: LibraryCollectionCreate,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if body.campus_id is not None:
        assert_campus_access(current_user, body.campus_id)

    resolved_grade_code = body.grade_code.strip().upper() if body.grade_code else None
    if body.grade_id and not resolved_grade_code:
        resolved_grade_code = (
            await db.execute(
                text("SELECT code FROM programs_or_grades WHERE id = :gid"),
                {"gid": body.grade_id},
            )
        ).scalar_one_or_none()

    try:
        validate_library_scope(
            body.scope_type,
            campus_id=str(body.campus_id) if body.campus_id else None,
            grade_code=resolved_grade_code,
            grade_id=str(body.grade_id) if body.grade_id else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_collections (
                    code, scope_type, campus_id, grade_id, grade_code,
                    name_ar, name_en, description_en, description_ar,
                    loan_days_default, daily_fine_amount, max_loans_per_student, is_digital_enabled
                ) VALUES (
                    :code, :scope, CAST(:cid AS uuid), CAST(:gid AS uuid), :gc,
                    :name_ar, :name_en, :desc_en, :desc_ar,
                    :loan_days, :daily_fine, :max_loans, :digital_enabled
                )
                RETURNING id::text AS id, code, scope_type, campus_id::text AS campus_id,
                          grade_id::text AS grade_id, grade_code, name_ar, name_en,
                          description_en, description_ar, loan_days_default,
                          daily_fine_amount::float AS daily_fine_amount,
                          max_loans_per_student, is_digital_enabled, is_active
                """
            ),
            {
                "code": body.code.strip().upper(),
                "scope": body.scope_type,
                "cid": str(body.campus_id) if body.campus_id else None,
                "gid": str(body.grade_id) if body.grade_id else None,
                "gc": resolved_grade_code,
                "name_ar": body.name_ar.strip(),
                "name_en": body.name_en.strip(),
                "desc_en": body.description_en.strip() if body.description_en else None,
                "desc_ar": body.description_ar.strip() if body.description_ar else None,
                "loan_days": body.loan_days_default,
                "daily_fine": quantize_money(body.daily_fine_amount),
                "max_loans": body.max_loans_per_student,
                "digital_enabled": body.is_digital_enabled,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@library_router.patch("/collections/{collection_id}")
async def update_library_collection(
    collection_id: str,
    payload: LibraryCollectionPatchPayload,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    if "campus_id" in data and data["campus_id"] is not None:
        assert_campus_access(current_user, data["campus_id"])
        data["campus_id"] = str(data["campus_id"])
    if "grade_id" in data and data["grade_id"] is not None:
        data["grade_id"] = str(data["grade_id"])
    if "daily_fine_amount" in data:
        data["daily_fine_amount"] = quantize_money(data["daily_fine_amount"])

    sets: list[str] = ["updated_at = NOW()"]
    for k in data:
        if k in {"campus_id", "grade_id"}:
            sets.append(f"{k} = CAST(:{k} AS uuid)")
        else:
            sets.append(f"{k} = :{k}")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE library_collections
                SET {', '.join(sets)}
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, code, scope_type, campus_id::text AS campus_id,
                          grade_id::text AS grade_id, grade_code, name_en, name_ar,
                          description_en, description_ar, loan_days_default,
                          daily_fine_amount::float AS daily_fine_amount,
                          max_loans_per_student, is_digital_enabled, is_active
                """
            ),
            {**data, "cid": collection_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library collection not found.")
    await db.commit()
    return dict(row)


@library_router.delete("/collections/{collection_id}")
async def delete_library_collection(
    collection_id: str,
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM library_collections WHERE id = CAST(:cid AS uuid) RETURNING id::text"),
        {"cid": collection_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Library collection not found.")
    await db.commit()
    return {"status": "deleted", "collection_id": collection_id}


# ------------------------------------------------------------------
# 2. Cataloged Titles CRUD + Cover & Digital eBook Upload / Inline Stream
# ------------------------------------------------------------------
def _serialize_library_item(r: dict[str, Any]) -> dict[str, Any]:
    item = dict(r)
    if hasattr(item.get("created_at"), "isoformat"):
        item["created_at"] = item["created_at"].isoformat()
    if hasattr(item.get("updated_at"), "isoformat"):
        item["updated_at"] = item["updated_at"].isoformat()
    has_digital = bool(item.get("digital_file_path") or item.get("digital_asset_url"))
    item["has_digital_ebook"] = has_digital
    item["stream_url"] = f"/api/v1/library/items/{item['id']}/digital" if has_digital else None
    tags = item.get("subjects_tags")
    if isinstance(tags, str):
        try:
            tags = json.loads(tags)
        except Exception:
            tags = []
    item["subjects_tags"] = tags if isinstance(tags, list) else []
    return item


@library_router.get("/items")
async def list_library_items(
    collection_id: str | None = None,
    search: str | None = None,
    language: str | None = None,
    media_type: str | None = None,
    digital_only: bool = False,
    available_only: bool = False,
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if collection_id:
        conds.append("i.collection_id = CAST(:cid AS uuid)")
        params["cid"] = collection_id
    if language:
        conds.append("LOWER(i.language) = LOWER(:lang)")
        params["lang"] = language.strip()
    if media_type:
        conds.append("i.media_type = :mt")
        params["mt"] = media_type.strip().upper()
    if digital_only:
        conds.append("(i.digital_file_path IS NOT NULL OR i.digital_asset_url IS NOT NULL)")
    if search and search.strip():
        conds.append(
            """(
                i.title_en ILIKE :q OR i.title_ar ILIKE :q OR i.author_name ILIKE :q
                OR COALESCE(i.isbn, '') ILIKE :q OR COALESCE(i.isbn_13, '') ILIKE :q
                OR COALESCE(i.ddc_call_number, i.ddc_code, '') ILIKE :q
                OR COALESCE(i.publisher, '') ILIKE :q
                OR EXISTS (SELECT 1 FROM library_copies cp_s WHERE cp_s.item_id = i.id AND cp_s.barcode ILIKE :q)
            )"""
        )
        params["q"] = f"%{search.strip()}%"

    having_sql = ""
    if available_only:
        having_sql = "AND EXISTS (SELECT 1 FROM library_copies cp_a WHERE cp_a.item_id = i.id AND cp_a.status = 'AVAILABLE')"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT i.id::text AS id, i.collection_id::text AS collection_id,
                       c.code AS collection_code, c.name_en AS collection_en, c.name_ar AS collection_ar,
                       c.loan_days_default, c.daily_fine_amount::float AS daily_fine_amount,
                       i.ddc_code, COALESCE(i.ddc_call_number, i.ddc_code) AS ddc_call_number,
                       i.isbn, COALESCE(i.isbn_13, i.isbn) AS isbn_13,
                       i.title_en, i.title_ar, i.author_name,
                       i.publisher, i.publish_year, i.edition, i.language,
                       i.media_type, i.cover_image_url,
                       i.digital_asset_url, i.digital_file_path,
                       i.digital_mime_type, i.digital_original_filename,
                       i.digital_size_bytes, i.digital_page_count, i.is_downloadable,
                       i.subjects_tags, i.summary_en, i.summary_ar,
                       i.linked_curriculum_code, i.linked_exam_code,
                       i.created_at, i.updated_at,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = i.id)::int AS total_copies,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = i.id AND cp.status = 'AVAILABLE')::int AS available_copies,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = i.id AND cp.status = 'LOANED')::int AS loaned_copies,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = i.id AND cp.status = 'RESERVED')::int AS reserved_copies
                FROM library_items i
                LEFT JOIN library_collections c ON c.id = i.collection_id
                WHERE {' AND '.join(conds)} {having_sql}
                ORDER BY i.created_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()
    return [_serialize_library_item(dict(r)) for r in rows]


@library_router.post("/items", status_code=201)
async def create_library_item(
    body: LibraryItemCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    col = (
        await db.execute(
            text("SELECT id, code, campus_id FROM library_collections WHERE id = :cid"),
            {"cid": body.collection_id},
        )
    ).mappings().first()
    if not col:
        raise HTTPException(status_code=404, detail="Library collection not found.")

    effective_campus_id = body.campus_id or col["campus_id"]
    if effective_campus_id is not None:
        assert_campus_access(current_user, effective_campus_id)

    raw_digital = body.digital_file_path or body.digital_asset_url
    try:
        safe_url = validate_digital_library_asset_url(raw_digital, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    safe_cover: str | None = None
    if body.cover_image_url:
        cleaned_cover = body.cover_image_url.strip()
        if not cleaned_cover.startswith(f"/media/{tenant.slug.lower()}/") or ".." in cleaned_cover:
            raise HTTPException(status_code=422, detail="Cover image URL must be confined to tenant /media/ directory.")
        safe_cover = cleaned_cover

    ddc_call = (body.ddc_call_number or body.ddc_code or "000").strip()
    isbn_val = (body.isbn or body.isbn_13 or "").strip() or None
    isbn13_val = (body.isbn_13 or body.isbn or "").strip() or None
    clean_tags = [t.strip() for t in (body.subjects_tags or []) if t and t.strip()][:20]

    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_items (
                    collection_id, ddc_code, ddc_call_number, marc_record_json,
                    isbn, isbn_13, title_ar, title_en, author_name,
                    publisher, publish_year, edition, language,
                    media_type, cover_image_url, digital_asset_url, digital_file_path,
                    is_downloadable, subjects_tags, summary_en, summary_ar,
                    linked_curriculum_code, linked_exam_code
                ) VALUES (
                    CAST(:cid AS uuid), :ddc, :ddc_call, CAST(:marc AS jsonb),
                    :isbn, :isbn13, :title_ar, :title_en, :author,
                    :publisher, :pub_year, :edition, :lang,
                    :media_type, :cover_url, :url, :url,
                    :is_dl, CAST(:tags AS jsonb), :sum_en, :sum_ar,
                    :cur_code, :exam_code
                )
                RETURNING id::text AS id, collection_id::text AS collection_id,
                          ddc_code, ddc_call_number, isbn, isbn_13, title_ar, title_en,
                          author_name, publisher, publish_year, edition, language,
                          media_type, cover_image_url, digital_asset_url, digital_file_path,
                          is_downloadable, subjects_tags, summary_en, summary_ar,
                          linked_curriculum_code, linked_exam_code
                """
            ),
            {
                "cid": str(body.collection_id),
                "ddc": body.ddc_code.strip(),
                "ddc_call": ddc_call,
                "marc": json.dumps(body.marc_record_json),
                "isbn": isbn_val,
                "isbn13": isbn13_val,
                "title_ar": body.title_ar.strip(),
                "title_en": body.title_en.strip(),
                "author": body.author_name.strip(),
                "publisher": body.publisher.strip() if body.publisher else None,
                "pub_year": body.publish_year,
                "edition": body.edition.strip() if body.edition else None,
                "lang": (body.language or "ar").strip()[:32],
                "media_type": body.media_type,
                "cover_url": safe_cover,
                "url": safe_url,
                "is_dl": body.is_downloadable,
                "tags": json.dumps(clean_tags, ensure_ascii=False),
                "sum_en": body.summary_en.strip() if body.summary_en else None,
                "sum_ar": body.summary_ar.strip() if body.summary_ar else None,
                "cur_code": body.linked_curriculum_code,
                "exam_code": body.linked_exam_code,
            },
        )
    ).mappings().one()

    generated_copies: list[dict[str, Any]] = []
    if body.initial_copies_count > 0:
        pairs = await _generate_next_copy_barcodes(
            db, collection_code=str(col["code"]), count=body.initial_copies_count
        )
        for bc, acc in pairs:
            cp = (
                await db.execute(
                    text(
                        """
                        INSERT INTO library_copies (
                            item_id, barcode, accession_no, campus_id,
                            shelf_location, aisle_location, condition, status, copy_status
                        ) VALUES (
                            CAST(:item_id AS uuid), :bc, :acc, CAST(:cid AS uuid),
                            :shelf, :aisle, 'NEW', 'AVAILABLE', 'AVAILABLE'
                        )
                        RETURNING id::text AS id, barcode, accession_no, shelf_location,
                                  aisle_location, condition, status
                        """
                    ),
                    {
                        "item_id": row["id"],
                        "bc": bc,
                        "acc": acc,
                        "cid": str(effective_campus_id) if effective_campus_id else None,
                        "shelf": body.shelf_location,
                        "aisle": body.aisle_location,
                    },
                )
            ).mappings().one()
            generated_copies.append(dict(cp))

    await db.commit()
    result = _serialize_library_item(dict(row))
    result["generated_copies"] = generated_copies
    return result


@library_router.patch("/items/{item_id}")
async def update_library_item(
    item_id: UUID,
    payload: LibraryItemPatchPayload,
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"iid": str(item_id)}
    for k, v in data.items():
        if k == "collection_id":
            sets.append("collection_id = CAST(:collection_id AS uuid)")
            params["collection_id"] = str(v)
        elif k == "subjects_tags":
            sets.append("subjects_tags = CAST(:subjects_tags AS jsonb)")
            params["subjects_tags"] = json.dumps([t.strip() for t in v if t and t.strip()][:20], ensure_ascii=False)
        else:
            sets.append(f"{k} = :{k}")
            params[k] = v

    row = (
        await db.execute(
            text(
                f"""
                UPDATE library_items
                SET {', '.join(sets)}
                WHERE id = CAST(:iid AS uuid)
                RETURNING id::text AS id, collection_id::text AS collection_id,
                          ddc_code, ddc_call_number, isbn, isbn_13, title_en, title_ar,
                          author_name, publisher, publish_year, edition, language,
                          media_type, cover_image_url, digital_file_path, is_downloadable,
                          subjects_tags, summary_en, summary_ar
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library item not found.")
    await db.commit()
    return _serialize_library_item(dict(row))


@library_router.post("/items/{item_id}/upload-cover")
async def upload_library_item_cover(
    item_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(text("SELECT id::text FROM library_items WHERE id = :iid"), {"iid": item_id})
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=404, detail="Library item not found.")

    raw = await file.read()
    try:
        display_name, disk_name, mime, _ = validate_library_upload_bytes(
            file.filename or "cover.png",
            raw,
            allowed_extensions=ALLOWED_COVER_EXTENSIONS,
            max_bytes=MAX_COVER_IMAGE_BYTES,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    target_dir, url_prefix = _resolve_library_media_dir(tenant.slug, "covers")
    dest = (target_dir / disk_name).resolve()
    if not dest.is_relative_to(target_dir):
        raise HTTPException(status_code=400, detail="Path confinement violation.")
    dest.write_bytes(raw)
    cover_url = f"{url_prefix}/{disk_name}"

    await db.execute(
        text("UPDATE library_items SET cover_image_url = :url, updated_at = NOW() WHERE id = :iid"),
        {"url": cover_url, "iid": item_id},
    )
    await db.commit()
    return {
        "item_id": str(item_id),
        "cover_image_url": cover_url,
        "original_filename": display_name,
        "mime_type": mime,
        "size_bytes": len(raw),
    }


@library_router.post("/items/{item_id}/upload-digital")
async def upload_library_item_digital_ebook(
    item_id: UUID,
    file: UploadFile = File(...),
    is_downloadable: bool = Query(default=True),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(text("SELECT id::text FROM library_items WHERE id = :iid"), {"iid": item_id})
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=404, detail="Library item not found.")

    raw = await file.read()
    try:
        display_name, disk_name, mime, page_count = validate_library_upload_bytes(
            file.filename or "ebook.pdf",
            raw,
            allowed_extensions=ALLOWED_EBOOK_EXTENSIONS,
            max_bytes=MAX_EBOOK_FILE_BYTES,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    target_dir, url_prefix = _resolve_library_media_dir(tenant.slug, "ebooks")
    dest = (target_dir / disk_name).resolve()
    if not dest.is_relative_to(target_dir):
        raise HTTPException(status_code=400, detail="Path confinement violation.")
    dest.write_bytes(raw)
    file_url = f"{url_prefix}/{disk_name}"
    media_type = "EPUB" if mime == "application/epub+zip" else "EBOOK_PDF"

    await db.execute(
        text(
            """
            UPDATE library_items
            SET digital_file_path = :path,
                digital_asset_url = :path,
                digital_mime_type = :mime,
                digital_original_filename = :fname,
                digital_size_bytes = :sz,
                digital_page_count = :pages,
                is_downloadable = :dl,
                media_type = :mt,
                updated_at = NOW()
            WHERE id = :iid
            """
        ),
        {
            "path": file_url,
            "mime": mime,
            "fname": display_name,
            "sz": len(raw),
            "pages": page_count,
            "dl": is_downloadable,
            "mt": media_type,
            "iid": item_id,
        },
    )
    await db.commit()
    return {
        "item_id": str(item_id),
        "digital_file_path": file_url,
        "stream_url": f"/api/v1/library/items/{item_id}/digital",
        "original_filename": display_name,
        "mime_type": mime,
        "size_bytes": len(raw),
        "page_count": page_count,
        "media_type": media_type,
        "is_downloadable": is_downloadable,
    }


@library_router.get("/items/{item_id}/digital")
async def stream_library_item_digital_ebook(
    item_id: UUID,
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> FileResponse:
    """Authenticated inline stream (or download if permitted) of a tenant-confined PDF/EPUB eBook."""
    row = (
        await db.execute(
            text(
                """
                SELECT li.id::text AS id, li.digital_file_path, li.digital_asset_url,
                       li.digital_mime_type, li.digital_original_filename,
                       li.is_downloadable, lc.is_digital_enabled
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE li.id = :iid
                """
            ),
            {"iid": item_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library title not found.")

    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])
    if not row["is_digital_enabled"] and not is_staff:
        raise HTTPException(status_code=403, detail="Digital reading is disabled for this collection.")

    file_ref = row["digital_file_path"] or row["digital_asset_url"]
    if not file_ref:
        raise HTTPException(status_code=404, detail="No digital eBook attached to this title.")

    disk_path = _resolve_confined_library_file(str(file_ref), tenant.slug)
    mime = row["digital_mime_type"] or (
        "application/epub+zip" if disk_path.suffix.lower() == ".epub" else "application/pdf"
    )
    fname = row["digital_original_filename"] or disk_path.name
    allow_dl = bool(row["is_downloadable"]) or is_staff
    disposition = "attachment" if (download and allow_dl) else "inline"

    return FileResponse(
        path=str(disk_path),
        media_type=mime,
        headers={
            "Content-Disposition": f'{disposition}; filename="{fname}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


@library_router.delete("/items/{item_id}")
async def delete_library_item(
    item_id: str,
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    active_loan = (
        await db.execute(
            text("SELECT 1 FROM library_copy_loans WHERE item_id = CAST(:iid AS uuid) AND returned_at IS NULL LIMIT 1"),
            {"iid": item_id},
        )
    ).scalar_one_or_none()
    if active_loan:
        raise HTTPException(status_code=409, detail="Cannot delete title while physical copies are checked out.")
    res = await db.execute(
        text("DELETE FROM library_items WHERE id = CAST(:iid AS uuid) RETURNING id::text"),
        {"iid": item_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Library item not found.")
    await db.commit()
    return {"status": "deleted", "item_id": item_id}


# ------------------------------------------------------------------
# 3. Physical Copies & Printable Barcode / Spine Labels PDF
# ------------------------------------------------------------------
@library_router.get("/copies")
async def list_library_copies(
    item_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    copy_status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conds = ["1=1"]
    params: dict[str, Any] = {}
    if item_id is not None:
        conds.append("cp.item_id = :iid")
        params["iid"] = item_id
    if campus_id is not None:
        conds.append("cp.campus_id = :cid")
        params["cid"] = campus_id
    elif not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conds.append("(cp.campus_id IS NULL OR cp.campus_id = ANY(:allowed_campuses))")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if copy_status:
        conds.append("cp.status = :st")
        params["st"] = copy_status.strip().upper()
    if search and search.strip():
        conds.append(
            "(cp.barcode ILIKE :q OR COALESCE(cp.accession_no, '') ILIKE :q OR li.title_en ILIKE :q OR li.title_ar ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT cp.id::text AS id, cp.item_id::text AS item_id,
                       cp.barcode, COALESCE(cp.accession_no, cp.barcode) AS accession_no,
                       cp.campus_id::text AS campus_id,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       cp.shelf_location, cp.aisle_location, cp.condition, cp.status,
                       cp.acquired_date::text AS acquired_date, cp.notes, cp.created_at,
                       li.title_en, li.title_ar, li.author_name,
                       COALESCE(li.ddc_call_number, li.ddc_code) AS ddc_call_number,
                       lc.code AS collection_code, lc.name_en AS collection_en, lc.name_ar AS collection_ar,
                       al.id::text AS active_loan_id,
                       al.borrower_name_en AS active_borrower_en,
                       al.borrower_name_ar AS active_borrower_ar,
                       al.due_date::text AS active_due_date
                FROM library_copies cp
                JOIN library_items li ON li.id = cp.item_id
                JOIN library_collections lc ON lc.id = li.collection_id
                LEFT JOIN campuses c ON c.id = cp.campus_id
                LEFT JOIN library_copy_loans al ON al.copy_id = cp.id AND al.returned_at IS NULL
                WHERE {' AND '.join(conds)}
                ORDER BY cp.created_at DESC, cp.barcode ASC
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@library_router.post("/items/{item_id}/copies", status_code=201)
async def add_library_item_copies(
    item_id: UUID,
    body: LibraryCopyBatchCreate,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    meta = (
        await db.execute(
            text(
                """
                SELECT li.id::text AS item_id, lc.code AS collection_code, lc.campus_id AS col_campus_id
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE li.id = :iid
                """
            ),
            {"iid": item_id},
        )
    ).mappings().first()
    if not meta:
        raise HTTPException(status_code=404, detail="Library title not found.")

    effective_campus_id = body.campus_id or meta["col_campus_id"]
    if effective_campus_id is None:
        effective_campus_id = (
            await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()
    if effective_campus_id is not None:
        assert_campus_access(current_user, effective_campus_id)

    if body.count == 1 and body.custom_barcode:
        pairs = [
            (
                body.custom_barcode.strip().upper(),
                (body.custom_accession_no or body.custom_barcode).strip().upper(),
            )
        ]
    else:
        pairs = await _generate_next_copy_barcodes(
            db, collection_code=str(meta["collection_code"]), count=body.count
        )

    created: list[dict[str, Any]] = []
    for bc, acc in pairs:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO library_copies (
                        item_id, barcode, accession_no, campus_id,
                        shelf_location, aisle_location, condition, status, copy_status,
                        acquired_date, notes
                    ) VALUES (
                        :iid, :bc, :acc, CAST(:cid AS uuid),
                        :shelf, :aisle, :cond, :st, :st,
                        :acq, :notes
                    )
                    RETURNING id::text AS id, item_id::text AS item_id, barcode, accession_no,
                              campus_id::text AS campus_id, shelf_location, aisle_location,
                              condition, status, acquired_date::text AS acquired_date, notes
                    """
                ),
                {
                    "iid": item_id,
                    "bc": bc,
                    "acc": acc,
                    "cid": str(effective_campus_id) if effective_campus_id else None,
                    "shelf": body.shelf_location,
                    "aisle": body.aisle_location,
                    "cond": body.condition,
                    "st": body.status,
                    "acq": body.acquired_date,
                    "notes": body.notes,
                },
            )
        ).mappings().one()
        created.append(dict(row))

    await db.commit()
    return {"item_id": str(item_id), "created_count": len(created), "copies": created}


@library_router.patch("/copies/{copy_id}")
async def update_library_copy(
    copy_id: UUID,
    payload: LibraryCopyPatchPayload,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id, campus_id, status FROM library_copies WHERE id = :cid"),
            {"cid": copy_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Library copy not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    if "campus_id" in data and data["campus_id"] is not None:
        assert_campus_access(current_user, data["campus_id"])
        data["campus_id"] = str(data["campus_id"])

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"cid": str(copy_id)}
    for k, v in data.items():
        if k == "campus_id":
            sets.append("campus_id = CAST(:campus_id AS uuid)")
            params["campus_id"] = v
        elif k == "status":
            sets.append("status = :status, copy_status = :status")
            params["status"] = v
        else:
            sets.append(f"{k} = :{k}")
            params[k] = v

    row = (
        await db.execute(
            text(
                f"""
                UPDATE library_copies
                SET {', '.join(sets)}
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, item_id::text AS item_id, barcode, accession_no,
                          shelf_location, aisle_location, condition, status, notes
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@library_router.delete("/copies/{copy_id}")
async def delete_library_copy(
    copy_id: UUID,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    cp = (
        await db.execute(
            text("SELECT id, campus_id, status FROM library_copies WHERE id = :cid"),
            {"cid": copy_id},
        )
    ).mappings().first()
    if not cp:
        raise HTTPException(status_code=404, detail="Library copy not found.")
    if cp["campus_id"]:
        assert_campus_access(current_user, cp["campus_id"])
    if cp["status"] == "LOANED":
        raise HTTPException(status_code=409, detail="Cannot delete a copy that is currently checked out.")
    has_history = (
        await db.execute(
            text("SELECT 1 FROM library_copy_loans WHERE copy_id = :cid LIMIT 1"),
            {"cid": copy_id},
        )
    ).scalar_one_or_none()
    if has_history:
        await db.execute(
            text("UPDATE library_copies SET status = 'MAINTENANCE', copy_status = 'MAINTENANCE', condition = 'LOST', updated_at = NOW() WHERE id = :cid"),
            {"cid": copy_id},
        )
        await db.commit()
        return {"status": "retired_to_maintenance", "copy_id": str(copy_id)}

    await db.execute(text("DELETE FROM library_copies WHERE id = :cid"), {"cid": copy_id})
    await db.commit()
    return {"status": "deleted", "copy_id": str(copy_id)}


@library_router.post("/copies/barcode-labels-pdf")
async def export_library_barcode_labels_pdf(
    body: BarcodeLabelsPdfRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Generates a Tenant-Branded Printable Barcode & Spine Labels PDF via `pdf_engine.py`."""
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if body.copy_ids:
        conds.append("cp.id = ANY(:cids)")
        params["cids"] = list(body.copy_ids)
    elif body.item_ids:
        conds.append("cp.item_id = ANY(:iids)")
        params["iids"] = list(body.item_ids)
    else:
        conds.append("cp.status <> 'MAINTENANCE'")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT cp.id::text AS id, cp.barcode, COALESCE(cp.accession_no, cp.barcode) AS accession_no,
                       cp.shelf_location, cp.aisle_location, cp.condition,
                       li.title_en, li.title_ar, li.author_name,
                       COALESCE(li.ddc_call_number, li.ddc_code) AS ddc_call_number,
                       lc.code AS collection_code, lc.name_en AS collection_en, lc.name_ar AS collection_ar
                FROM library_copies cp
                JOIN library_items li ON li.id = cp.item_id
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE {' AND '.join(conds)}
                ORDER BY cp.barcode ASC
                LIMIT 120
                """
            ),
            params,
        )
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No library copies found for barcode label printing.")

    is_ar = (body.locale or "ar").lower().startswith("ar")
    cards: list[str] = []
    for r in rows:
        title = html_lib.escape(str(r["title_ar"] if is_ar else r["title_en"])[:56])
        author = html_lib.escape(str(r["author_name"] or "")[:36])
        ddc = html_lib.escape(str(r["ddc_call_number"] or "000"))
        bc = str(r["barcode"])
        acc = html_lib.escape(str(r["accession_no"] or bc))
        loc = html_lib.escape(" / ".join(p for p in [r["aisle_location"], r["shelf_location"]] if p) or "—")
        col_code = html_lib.escape(str(r["collection_code"] or "LIB"))
        svg = _render_code39_svg(bc, height=34)
        cards.append(
            f"""
            <div style="border:1pt dashed #64748b;border-radius:5pt;padding:6pt 7pt;background:#ffffff;page-break-inside:avoid;">
              <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:0.5pt solid #cbd5e1;padding-bottom:3pt;margin-bottom:4pt;">
                <span style="font-size:7pt;font-weight:700;background:#1E3A8A;color:#fff;padding:1pt 4pt;border-radius:3pt;">DDC {ddc}</span>
                <span style="font-size:6.8pt;font-weight:700;color:#0f766e;">{col_code} · {loc}</span>
              </div>
              <div style="font-size:8pt;font-weight:700;color:#0f172a;line-height:1.25;min-height:19pt;">{title}</div>
              <div style="font-size:6.8pt;color:#475569;margin-bottom:4pt;">{author}</div>
              <div style="background:#fff;padding:2pt 0;">{svg}</div>
              <div style="display:flex;justify-content:space-between;font-family:'DejaVu Sans Mono',monospace;font-size:6.8pt;font-weight:700;color:#0f172a;margin-top:2pt;" dir="ltr">
                <span>{html_lib.escape(bc)}</span>
                <span>{acc}</span>
              </div>
            </div>
            """
        )

    body_html = (
        '<div style="display:grid;grid-template-columns:repeat(3, 1fr);gap:8pt;">'
        + "".join(cards)
        + "</div>"
    )
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="LIBRARY_BARCODE_LABELS",
        title_en="Library Barcode & Spine Labels Sheet",
        title_ar="ملصقات الباركود وكعب الكتب للمكتبة",
        subtitle_en=f"{len(rows)} Physical Copies Ready for Print & Cut",
        subtitle_ar=f"{len(rows)} نسخة جاهزة للطباعة والقص",
        locale=body.locale,
        body_html=body_html,
        include_signatures=False,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={"copy_count": len(rows)},
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Document-Count": str(len(rows)),
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 4. Circulation Desk APIs (Check-Out, Check-In + Phase 2 GL Fine, Renew, Reservations)
# ------------------------------------------------------------------
async def _resolve_borrower(
    db: AsyncSession,
    *,
    borrower_type: str,
    student_id: UUID | None = None,
    student_code: str | None = None,
    staff_user_id: UUID | None = None,
    staff_code: str | None = None,
) -> dict[str, Any]:
    if borrower_type == "STUDENT":
        if student_id:
            row = (
                await db.execute(
                    text("SELECT id::text AS id, admission_no AS code, full_name_en, full_name_ar FROM students WHERE id = :sid"),
                    {"sid": student_id},
                )
            ).mappings().first()
        elif student_code and student_code.strip():
            row = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, admission_no AS code, full_name_en, full_name_ar
                        FROM students
                        WHERE UPPER(admission_no) = UPPER(:code) OR full_name_en ILIKE :q OR full_name_ar ILIKE :q
                        ORDER BY (UPPER(admission_no) = UPPER(:code)) DESC
                        LIMIT 1
                        """
                    ),
                    {"code": student_code.strip(), "q": f"%{student_code.strip()}%"},
                )
            ).mappings().first()
        else:
            raise HTTPException(status_code=422, detail="student_id or student_code is required for STUDENT checkout.")
        if not row:
            raise HTTPException(status_code=404, detail="Student borrower not found.")
        return {
            "borrower_type": "STUDENT",
            "student_id": row["id"],
            "staff_user_id": None,
            "borrower_code": row["code"],
            "borrower_name_en": row["full_name_en"],
            "borrower_name_ar": row["full_name_ar"],
        }

    # STAFF borrower
    if staff_user_id:
        row = (
            await db.execute(
                text(
                    """
                    SELECT u.id::text AS id, COALESCE(sp.employee_no, u.username) AS code,
                           u.full_name_en, u.full_name_ar
                    FROM users u
                    LEFT JOIN staff_profiles sp ON sp.user_id = u.id
                    WHERE u.id = :uid
                    """
                ),
                {"uid": staff_user_id},
            )
        ).mappings().first()
    elif staff_code and staff_code.strip():
        row = (
            await db.execute(
                text(
                    """
                    SELECT u.id::text AS id, COALESCE(sp.employee_no, u.username) AS code,
                           u.full_name_en, u.full_name_ar
                    FROM users u
                    LEFT JOIN staff_profiles sp ON sp.user_id = u.id
                    WHERE UPPER(COALESCE(sp.employee_no, '')) = UPPER(:code)
                       OR LOWER(u.username) = LOWER(:code)
                       OR LOWER(COALESCE(u.email, '')) = LOWER(:code)
                    LIMIT 1
                    """
                ),
                {"code": staff_code.strip()},
            )
        ).mappings().first()
    else:
        raise HTTPException(status_code=422, detail="staff_user_id or staff_code is required for STAFF checkout.")
    if not row:
        raise HTTPException(status_code=404, detail="Staff borrower not found.")
    return {
        "borrower_type": "STAFF",
        "student_id": None,
        "staff_user_id": row["id"],
        "borrower_code": row["code"],
        "borrower_name_en": row["full_name_en"],
        "borrower_name_ar": row["full_name_ar"],
    }


@library_router.get("/circulation/loans")
async def list_circulation_loans(
    loan_status: str | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conds = ["1=1"]
    params: dict[str, Any] = {}
    if student_id:
        conds.append("l.student_id = :sid")
        params["sid"] = student_id
    if campus_id:
        conds.append("l.campus_id = :cid")
        params["cid"] = campus_id
    elif not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conds.append("(l.campus_id IS NULL OR l.campus_id = ANY(:allowed_campuses))")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if loan_status and loan_status.upper() != "ALL":
        st = loan_status.strip().upper()
        if st == "OVERDUE":
            conds.append("l.returned_at IS NULL AND l.due_date < CURRENT_DATE")
        elif st == "ACTIVE":
            conds.append("l.returned_at IS NULL")
        else:
            conds.append("l.status = :st")
            params["st"] = st
    if search and search.strip():
        conds.append(
            """(
                cp.barcode ILIKE :q OR li.title_en ILIKE :q OR li.title_ar ILIKE :q
                OR COALESCE(l.borrower_code, '') ILIKE :q
                OR COALESCE(l.borrower_name_en, '') ILIKE :q
                OR COALESCE(l.borrower_name_ar, '') ILIKE :q
            )"""
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT l.id::text AS id, l.copy_id::text AS copy_id, l.item_id::text AS item_id,
                       l.collection_id::text AS collection_id, l.campus_id::text AS campus_id,
                       cp.barcode, COALESCE(cp.accession_no, cp.barcode) AS accession_no,
                       li.title_en, li.title_ar, li.author_name,
                       lc.code AS collection_code, lc.name_en AS collection_en, lc.name_ar AS collection_ar,
                       lc.daily_fine_amount::float AS collection_daily_fine,
                       l.borrower_type, l.student_id::text AS student_id, l.staff_user_id::text AS staff_user_id,
                       l.borrower_code, l.borrower_name_en, l.borrower_name_ar,
                       l.checked_out_at, l.due_date::text AS due_date, l.renewed_count,
                       l.returned_at, l.return_condition,
                       CASE
                           WHEN l.returned_at IS NULL THEN GREATEST(0, (CURRENT_DATE - l.due_date))::int
                           ELSE l.overdue_days
                       END AS overdue_days,
                       l.fine_amount::float AS fine_amount,
                       l.fine_id::text AS fine_id,
                       f.status AS fine_status,
                       f.journal_entry_id::text AS fine_journal_entry_id,
                       CASE
                           WHEN l.returned_at IS NULL AND l.due_date < CURRENT_DATE THEN 'OVERDUE'
                           ELSE l.status
                       END AS effective_status,
                       l.notes
                FROM library_copy_loans l
                JOIN library_copies cp ON cp.id = l.copy_id
                JOIN library_items li ON li.id = l.item_id
                JOIN library_collections lc ON lc.id = l.collection_id
                LEFT JOIN library_fines f ON f.id = l.fine_id
                WHERE {' AND '.join(conds)}
                ORDER BY (l.returned_at IS NULL) DESC, l.due_date ASC, l.checked_out_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for dt_key in ("checked_out_at", "returned_at"):
            if hasattr(item.get(dt_key), "isoformat"):
                item[dt_key] = item[dt_key].isoformat()
        out.append(item)
    return out


@library_router.post("/circulation/checkout", status_code=201)
async def checkout_library_copy(
    body: CirculationCheckoutRequest,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if not body.copy_id and not (body.copy_barcode and body.copy_barcode.strip()):
        raise HTTPException(status_code=422, detail="Either copy_barcode or copy_id is required.")

    # Lock copy atomically
    if body.copy_id:
        cp = (
            await db.execute(
                text(
                    """
                    SELECT cp.id, cp.item_id, cp.barcode, cp.campus_id, cp.status, cp.condition,
                           li.collection_id, li.title_en, li.title_ar,
                           lc.loan_days_default, lc.max_loans_per_student, lc.daily_fine_amount
                    FROM library_copies cp
                    JOIN library_items li ON li.id = cp.item_id
                    JOIN library_collections lc ON lc.id = li.collection_id
                    WHERE cp.id = :cid
                    FOR UPDATE OF cp
                    """
                ),
                {"cid": body.copy_id},
            )
        ).mappings().first()
    else:
        cp = (
            await db.execute(
                text(
                    """
                    SELECT cp.id, cp.item_id, cp.barcode, cp.campus_id, cp.status, cp.condition,
                           li.collection_id, li.title_en, li.title_ar,
                           lc.loan_days_default, lc.max_loans_per_student, lc.daily_fine_amount
                    FROM library_copies cp
                    JOIN library_items li ON li.id = cp.item_id
                    JOIN library_collections lc ON lc.id = li.collection_id
                    WHERE UPPER(cp.barcode) = UPPER(:bc) OR UPPER(COALESCE(cp.accession_no, '')) = UPPER(:bc)
                    FOR UPDATE OF cp
                    """
                ),
                {"bc": body.copy_barcode.strip()},
            )
        ).mappings().first()

    if not cp:
        raise HTTPException(status_code=404, detail="Library physical copy not found.")
    if cp["campus_id"]:
        assert_campus_access(current_user, cp["campus_id"])

    borrower = await _resolve_borrower(
        db,
        borrower_type=body.borrower_type,
        student_id=body.student_id,
        student_code=body.student_code,
        staff_user_id=body.staff_user_id,
        staff_code=body.staff_code,
    )

    # Check copy availability (allow RESERVED only if reserved for THIS borrower)
    matching_reservation_id: str | None = None
    if cp["status"] == "RESERVED":
        res_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, student_id::text AS student_id, staff_user_id::text AS staff_user_id
                    FROM library_reservations
                    WHERE status = 'ACTIVE'
                      AND (copy_id = :cp_id OR item_id = :item_id)
                    ORDER BY (copy_id = :cp_id) DESC, queue_position ASC, created_at ASC
                    LIMIT 1
                    """
                ),
                {"cp_id": cp["id"], "item_id": cp["item_id"]},
            )
        ).mappings().first()
        if res_row and (
            (borrower["student_id"] and res_row["student_id"] == borrower["student_id"])
            or (borrower["staff_user_id"] and res_row["staff_user_id"] == borrower["staff_user_id"])
        ):
            matching_reservation_id = res_row["id"]
        else:
            raise HTTPException(
                status_code=409,
                detail=f"Copy '{cp['barcode']}' is currently RESERVED for another borrower in the hold queue.",
            )
    elif cp["status"] != "AVAILABLE":
        raise HTTPException(
            status_code=409,
            detail=f"Copy '{cp['barcode']}' is not available for checkout (current status: {cp['status']}).",
        )

    # Enforce collection max_loans_per_student policy
    if borrower["borrower_type"] == "STUDENT" and borrower["student_id"]:
        active_count = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM library_copy_loans
                        WHERE student_id = CAST(:sid AS uuid)
                          AND collection_id = :col_id
                          AND returned_at IS NULL
                        """
                    ),
                    {"sid": borrower["student_id"], "col_id": cp["collection_id"]},
                )
            ).scalar_one()
            or 0
        )
        max_loans = int(cp["max_loans_per_student"] or 3)
        if active_count >= max_loans:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Borrower has reached the collection loan limit ({active_count}/{max_loans} active loans)."
                ),
            )

    due_dt = body.due_date or (date.today() + timedelta(days=int(cp["loan_days_default"] or 14)))

    loan = (
        await db.execute(
            text(
                """
                INSERT INTO library_copy_loans (
                    copy_id, item_id, collection_id, campus_id,
                    borrower_type, student_id, staff_user_id,
                    borrower_code, borrower_name_en, borrower_name_ar,
                    checked_out_by, due_date, status, notes
                ) VALUES (
                    :copy_id, :item_id, :col_id, :campus_id,
                    :btype, CAST(:sid AS uuid), CAST(:staff_id AS uuid),
                    :bcode, :bname_en, :bname_ar,
                    CAST(:actor AS uuid), :due_dt, 'ACTIVE', :notes
                )
                RETURNING id::text AS id, copy_id::text AS copy_id, item_id::text AS item_id,
                          borrower_type, student_id::text AS student_id, staff_user_id::text AS staff_user_id,
                          borrower_code, borrower_name_en, borrower_name_ar,
                          checked_out_at, due_date::text AS due_date, status
                """
            ),
            {
                "copy_id": cp["id"],
                "item_id": cp["item_id"],
                "col_id": cp["collection_id"],
                "campus_id": cp["campus_id"],
                "btype": borrower["borrower_type"],
                "sid": borrower["student_id"],
                "staff_id": borrower["staff_user_id"],
                "bcode": borrower["borrower_code"],
                "bname_en": borrower["borrower_name_en"],
                "bname_ar": borrower["borrower_name_ar"],
                "actor": current_user.user_id,
                "due_dt": due_dt,
                "notes": body.notes,
            },
        )
    ).mappings().one()

    await db.execute(
        text("UPDATE library_copies SET status = 'LOANED', copy_status = 'LOANED', updated_at = NOW() WHERE id = :cid"),
        {"cid": cp["id"]},
    )

    if matching_reservation_id:
        await db.execute(
            text(
                """
                UPDATE library_reservations
                SET status = 'FULFILLED', copy_id = :cp_id,
                    fulfilled_loan_id = CAST(:lid AS uuid), fulfilled_at = NOW(), updated_at = NOW()
                WHERE id = CAST(:rid AS uuid)
                """
            ),
            {"cp_id": cp["id"], "lid": loan["id"], "rid": matching_reservation_id},
        )

    await db.commit()
    res = dict(loan)
    if hasattr(res.get("checked_out_at"), "isoformat"):
        res["checked_out_at"] = res["checked_out_at"].isoformat()
    res["barcode"] = cp["barcode"]
    res["title_en"] = cp["title_en"]
    res["title_ar"] = cp["title_ar"]
    return res


@library_router.post("/circulation/checkin")
async def checkin_library_copy(
    body: CirculationCheckinRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if not body.loan_id and not (body.copy_barcode and body.copy_barcode.strip()):
        raise HTTPException(status_code=422, detail="Either loan_id or copy_barcode is required for check-in.")

    if body.loan_id:
        loan = (
            await db.execute(
                text(
                    """
                    SELECT l.id, l.copy_id, l.item_id, l.collection_id, l.campus_id,
                           l.borrower_type, l.student_id, l.staff_user_id,
                           l.due_date, l.returned_at,
                           cp.barcode, lc.daily_fine_amount
                    FROM library_copy_loans l
                    JOIN library_copies cp ON cp.id = l.copy_id
                    JOIN library_collections lc ON lc.id = l.collection_id
                    WHERE l.id = :lid
                    FOR UPDATE OF l, cp
                    """
                ),
                {"lid": body.loan_id},
            )
        ).mappings().first()
    else:
        loan = (
            await db.execute(
                text(
                    """
                    SELECT l.id, l.copy_id, l.item_id, l.collection_id, l.campus_id,
                           l.borrower_type, l.student_id, l.staff_user_id,
                           l.due_date, l.returned_at,
                           cp.barcode, lc.daily_fine_amount
                    FROM library_copy_loans l
                    JOIN library_copies cp ON cp.id = l.copy_id
                    JOIN library_collections lc ON lc.id = l.collection_id
                    WHERE (UPPER(cp.barcode) = UPPER(:bc) OR UPPER(COALESCE(cp.accession_no, '')) = UPPER(:bc))
                      AND l.returned_at IS NULL
                    FOR UPDATE OF l, cp
                    """
                ),
                {"bc": body.copy_barcode.strip()},
            )
        ).mappings().first()

    if not loan:
        raise HTTPException(status_code=404, detail="Active library loan not found.")
    if loan["campus_id"]:
        assert_campus_access(current_user, loan["campus_id"])
    if loan["returned_at"] is not None:
        raise HTTPException(status_code=409, detail="This loan has already been checked in.")

    eff_return_date = body.return_date or date.today()
    overdue_days = max(0, (eff_return_date - loan["due_date"]).days)
    daily_rate = (
        quantize_money(body.daily_fine_override)
        if body.daily_fine_override is not None
        else quantize_money(loan["daily_fine_amount"] or Decimal("0.00"))
    )

    fine_result: dict[str, Any] | None = None
    fine_amount = Decimal("0.00")
    fine_id: str | None = None

    if overdue_days > 0 and daily_rate > Decimal("0.00") and not body.waive_fine:
        fine_result = await _assess_and_post_library_fine_gl(
            db,
            tenant=tenant,
            actor_user_id=current_user.user_id,
            loan_id=str(loan["id"]),
            student_id=str(loan["student_id"]) if loan["student_id"] else None,
            staff_user_id=str(loan["staff_user_id"]) if loan["staff_user_id"] else None,
            overdue_days=overdue_days,
            daily_rate=float(daily_rate),
            campus_id_hint=loan["campus_id"],
        )
        fine_amount = quantize_money(fine_result["amount"])
        fine_id = str(fine_result["id"])

    # Determine next physical copy status (check active hold queue if copy is in good condition)
    assigned_reservation_id: str | None = None
    if body.return_condition in ("DAMAGED", "LOST"):
        next_status = "MAINTENANCE"
        next_copy_status = body.return_condition
    else:
        next_res = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id
                    FROM library_reservations
                    WHERE item_id = :iid AND status = 'ACTIVE' AND copy_id IS NULL
                      AND (expires_at IS NULL OR expires_at > NOW())
                    ORDER BY queue_position ASC, created_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """
                ),
                {"iid": loan["item_id"]},
            )
        ).scalar_one_or_none()
        if next_res:
            next_status = "RESERVED"
            next_copy_status = "RESERVED"
            assigned_reservation_id = str(next_res)
            await db.execute(
                text("UPDATE library_reservations SET copy_id = :cp_id, updated_at = NOW() WHERE id = CAST(:rid AS uuid)"),
                {"cp_id": loan["copy_id"], "rid": assigned_reservation_id},
            )
        else:
            next_status = "AVAILABLE"
            next_copy_status = "AVAILABLE"

    await db.execute(
        text(
            """
            UPDATE library_copies
            SET condition = :cond, status = :st, copy_status = :cst, updated_at = NOW()
            WHERE id = :cp_id
            """
        ),
        {
            "cond": body.return_condition,
            "st": next_status,
            "cst": next_copy_status,
            "cp_id": loan["copy_id"],
        },
    )

    loan_status_next = "LOST" if body.return_condition == "LOST" else "RETURNED"
    await db.execute(
        text(
            """
            UPDATE library_copy_loans
            SET returned_at = NOW(),
                checked_in_by = CAST(:actor AS uuid),
                return_condition = :cond,
                overdue_days = :odays,
                fine_amount = :famt,
                fine_id = CAST(:fid AS uuid),
                status = :lst,
                notes = COALESCE(:notes, notes),
                updated_at = NOW()
            WHERE id = :lid
            """
        ),
        {
            "actor": current_user.user_id,
            "cond": body.return_condition,
            "odays": overdue_days,
            "famt": fine_amount,
            "fid": fine_id,
            "lst": loan_status_next,
            "notes": body.notes,
            "lid": loan["id"],
        },
    )
    await db.commit()
    return {
        "loan_id": str(loan["id"]),
        "barcode": loan["barcode"],
        "status": loan_status_next,
        "return_condition": body.return_condition,
        "next_copy_status": next_status,
        "assigned_reservation_id": assigned_reservation_id,
        "overdue_days": overdue_days,
        "fine_amount": float(fine_amount),
        "fine_id": fine_id,
        "fine_gl": fine_result,
    }


@library_router.post("/circulation/renew")
async def renew_library_loan(
    body: CirculationRenewRequest,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    loan = (
        await db.execute(
            text(
                """
                SELECT l.id, l.item_id, l.campus_id, l.due_date, l.returned_at, l.renewed_count,
                       lc.loan_days_default
                FROM library_copy_loans l
                JOIN library_collections lc ON lc.id = l.collection_id
                WHERE l.id = :lid
                FOR UPDATE OF l
                """
            ),
            {"lid": body.loan_id},
        )
    ).mappings().first()
    if not loan:
        raise HTTPException(status_code=404, detail="Loan not found.")
    if loan["campus_id"]:
        assert_campus_access(current_user, loan["campus_id"])
    if loan["returned_at"] is not None:
        raise HTTPException(status_code=409, detail="Cannot renew a returned loan.")
    if int(loan["renewed_count"] or 0) >= 3:
        raise HTTPException(status_code=409, detail="Maximum renewal limit (3) reached for this loan.")

    has_hold = (
        await db.execute(
            text(
                """
                SELECT 1 FROM library_reservations
                WHERE item_id = :iid AND status = 'ACTIVE'
                  AND (expires_at IS NULL OR expires_at > NOW())
                LIMIT 1
                """
            ),
            {"iid": loan["item_id"]},
        )
    ).scalar_one_or_none()
    if has_hold:
        raise HTTPException(status_code=409, detail="Cannot renew: another borrower has an active reservation on this title.")

    extra = body.extra_days or int(loan["loan_days_default"] or 14)
    base_dt = max(loan["due_date"], date.today())
    new_due = base_dt + timedelta(days=extra)

    await db.execute(
        text(
            """
            UPDATE library_copy_loans
            SET due_date = :due, renewed_count = renewed_count + 1, updated_at = NOW()
            WHERE id = :lid
            """
        ),
        {"due": new_due, "lid": loan["id"]},
    )
    await db.commit()
    return {
        "loan_id": str(loan["id"]),
        "new_due_date": str(new_due),
        "renewed_count": int(loan["renewed_count"] or 0) + 1,
    }


@library_router.get("/reservations")
@library_router.get("/circulation/reservations")
async def list_library_reservations(
    res_status: str | None = Query(default=None),
    item_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if res_status and res_status.upper() != "ALL":
        conds.append("r.status = :st")
        params["st"] = res_status.strip().upper()
    if item_id:
        conds.append("r.item_id = :iid")
        params["iid"] = item_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, r.item_id::text AS item_id, r.copy_id::text AS copy_id,
                       r.borrower_type, r.student_id::text AS student_id, r.staff_user_id::text AS staff_user_id,
                       COALESCE(s.admission_no, u.username) AS borrower_code,
                       COALESCE(s.full_name_en, u.full_name_en) AS borrower_name_en,
                       COALESCE(s.full_name_ar, u.full_name_ar) AS borrower_name_ar,
                       li.title_en, li.title_ar, li.author_name,
                       cp.barcode AS reserved_copy_barcode,
                       r.queue_position, r.status, r.expires_at, r.fulfilled_at, r.cancelled_at,
                       r.notes, r.created_at
                FROM library_reservations r
                JOIN library_items li ON li.id = r.item_id
                LEFT JOIN library_copies cp ON cp.id = r.copy_id
                LEFT JOIN students s ON s.id = r.student_id
                LEFT JOIN users u ON u.id = r.staff_user_id
                WHERE {' AND '.join(conds)}
                ORDER BY (r.status = 'ACTIVE') DESC, r.queue_position ASC, r.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for k in ("expires_at", "fulfilled_at", "cancelled_at", "created_at"):
            if hasattr(item.get(k), "isoformat"):
                item[k] = item[k].isoformat()
        out.append(item)
    return out


async def _create_reservation_internal(
    db: AsyncSession,
    *,
    item_id: UUID,
    borrower: dict[str, Any],
    expires_in_days: int,
    notes: str | None,
    actor_user_id: str,
) -> dict[str, Any]:
    item_row = (
        await db.execute(
            text(
                """
                SELECT li.id, li.title_en, li.title_ar, lc.campus_id
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE li.id = :iid
                """
            ),
            {"iid": item_id},
        )
    ).mappings().first()
    if not item_row:
        raise HTTPException(status_code=404, detail="Library title not found.")

    if borrower["student_id"]:
        dup_sql = "SELECT 1 FROM library_reservations WHERE item_id = :iid AND status = 'ACTIVE' AND student_id = CAST(:bid AS uuid) LIMIT 1"
        dup_bid = borrower["student_id"]
    else:
        dup_sql = "SELECT 1 FROM library_reservations WHERE item_id = :iid AND status = 'ACTIVE' AND staff_user_id = CAST(:bid AS uuid) LIMIT 1"
        dup_bid = borrower["staff_user_id"]

    dup = (
        await db.execute(text(dup_sql), {"iid": item_id, "bid": dup_bid})
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail="Borrower already has an active reservation on this title.")

    next_pos = int(
        (
            await db.execute(
                text(
                    "SELECT COALESCE(MAX(queue_position), 0) + 1 FROM library_reservations WHERE item_id = :iid AND status = 'ACTIVE'"
                ),
                {"iid": item_id},
            )
        ).scalar_one()
        or 1
    )
    expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_reservations (
                    item_id, campus_id, borrower_type, student_id, staff_user_id,
                    queue_position, status, expires_at, notes, created_by
                ) VALUES (
                    :iid, :cid, :btype, CAST(:sid AS uuid), CAST(:uid AS uuid),
                    :qpos, 'ACTIVE', :exp, :notes, CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, item_id::text AS item_id, borrower_type,
                          student_id::text AS student_id, staff_user_id::text AS staff_user_id,
                          queue_position, status, expires_at, created_at
                """
            ),
            {
                "iid": item_id,
                "cid": item_row["campus_id"],
                "btype": borrower["borrower_type"],
                "sid": borrower["student_id"],
                "uid": borrower["staff_user_id"],
                "qpos": next_pos,
                "exp": expires_at,
                "notes": notes,
                "actor": actor_user_id,
            },
        )
    ).mappings().one()
    res = dict(row)
    for k in ("expires_at", "created_at"):
        if hasattr(res.get(k), "isoformat"):
            res[k] = res[k].isoformat()
    res["title_en"] = item_row["title_en"]
    res["title_ar"] = item_row["title_ar"]
    return res


@library_router.post("/reservations", status_code=201)
@library_router.post("/circulation/reservations", status_code=201)
async def create_library_reservation(
    body: ReservationCreateRequest,
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    borrower = await _resolve_borrower(
        db,
        borrower_type=body.borrower_type,
        student_id=body.student_id,
        student_code=body.student_code,
        staff_user_id=body.staff_user_id,
    )
    res = await _create_reservation_internal(
        db,
        item_id=body.item_id,
        borrower=borrower,
        expires_in_days=body.expires_in_days,
        notes=body.notes,
        actor_user_id=current_user.user_id,
    )
    await db.commit()
    return res


@library_router.post("/reservations/{reservation_id}/fulfill")
@library_router.post("/circulation/reservations/{reservation_id}/fulfill")
async def fulfill_library_reservation(
    reservation_id: UUID,
    copy_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res_row = (
        await db.execute(
            text(
                """
                SELECT id, item_id, copy_id, borrower_type, student_id, staff_user_id, status
                FROM library_reservations
                WHERE id = :rid
                FOR UPDATE
                """
            ),
            {"rid": reservation_id},
        )
    ).mappings().first()
    if not res_row:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    if res_row["status"] != "ACTIVE":
        raise HTTPException(status_code=409, detail=f"Reservation is already {res_row['status']}.")

    target_copy_id = copy_id or res_row["copy_id"]
    if target_copy_id is None:
        target_copy_id = (
            await db.execute(
                text(
                    """
                    SELECT id FROM library_copies
                    WHERE item_id = :iid AND status = 'AVAILABLE'
                    ORDER BY created_at ASC
                    LIMIT 1
                    """
                ),
                {"iid": res_row["item_id"]},
            )
        ).scalar_one_or_none()
    if target_copy_id is None:
        raise HTTPException(status_code=409, detail="No available physical copy to fulfill this reservation.")

    # Checkout directly using the circulation checkout logic
    checkout_payload = CirculationCheckoutRequest(
        copy_id=target_copy_id,
        borrower_type=res_row["borrower_type"],
        student_id=res_row["student_id"],
        staff_user_id=res_row["staff_user_id"],
        notes=f"Fulfilled reservation {str(reservation_id)[:8]}",
    )
    loan_res = await checkout_library_copy(checkout_payload, current_user=current_user, db=db)

    # Ensure reservation is marked FULFILLED even if copy was AVAILABLE rather than RESERVED
    await db.execute(
        text(
            """
            UPDATE library_reservations
            SET status = 'FULFILLED', copy_id = CAST(:cp_id AS uuid),
                fulfilled_loan_id = CAST(:lid AS uuid), fulfilled_at = NOW(), updated_at = NOW()
            WHERE id = :rid AND status = 'ACTIVE'
            """
        ),
        {"cp_id": str(target_copy_id), "lid": loan_res["id"], "rid": reservation_id},
    )
    await db.commit()
    return {"reservation_id": str(reservation_id), "status": "FULFILLED", "loan": loan_res}


@library_router.post("/reservations/{reservation_id}/cancel")
@library_router.post("/circulation/reservations/{reservation_id}/cancel")
async def cancel_library_reservation(
    reservation_id: UUID,
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.manage", "operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res_row = (
        await db.execute(
            text("SELECT id, copy_id, status FROM library_reservations WHERE id = :rid FOR UPDATE"),
            {"rid": reservation_id},
        )
    ).mappings().first()
    if not res_row:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    if res_row["status"] != "ACTIVE":
        return {"reservation_id": str(reservation_id), "status": res_row["status"]}

    await db.execute(
        text("UPDATE library_reservations SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW() WHERE id = :rid"),
        {"rid": reservation_id},
    )
    if res_row["copy_id"]:
        await db.execute(
            text(
                """
                UPDATE library_copies
                SET status = 'AVAILABLE', copy_status = 'AVAILABLE', updated_at = NOW()
                WHERE id = :cp_id AND status = 'RESERVED'
                """
            ),
            {"cp_id": res_row["copy_id"]},
        )
    await db.commit()
    return {"reservation_id": str(reservation_id), "status": "CANCELLED"}


# ------------------------------------------------------------------
# 5. Portal OPAC (Student / Parent / Teacher Self-Service)
# ------------------------------------------------------------------
@library_router.get("/portal/opac")
async def portal_search_opac(
    q: str | None = Query(default=None),
    collection_id: UUID | None = Query(default=None),
    language: str | None = Query(default=None),
    digital_only: bool = Query(default=False),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Searchable School Library OPAC for Students, Parents, Teachers & Staff."""
    conds = ["lc.is_active = TRUE"]
    params: dict[str, Any] = {}
    if collection_id:
        conds.append("li.collection_id = :cid")
        params["cid"] = collection_id
    if language:
        conds.append("LOWER(li.language) = LOWER(:lang)")
        params["lang"] = language.strip()
    if digital_only:
        conds.append("lc.is_digital_enabled = TRUE AND (li.digital_file_path IS NOT NULL OR li.digital_asset_url IS NOT NULL)")
    if q and q.strip():
        conds.append(
            """(
                li.title_en ILIKE :q OR li.title_ar ILIKE :q OR li.author_name ILIKE :q
                OR COALESCE(li.isbn_13, li.isbn, '') ILIKE :q
                OR COALESCE(li.ddc_call_number, li.ddc_code, '') ILIKE :q
                OR COALESCE(li.summary_en, '') ILIKE :q
                OR COALESCE(li.summary_ar, '') ILIKE :q
            )"""
        )
        params["q"] = f"%{q.strip()}%"

    col_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, scope_type, name_en, name_ar,
                       loan_days_default, is_digital_enabled
                FROM library_collections
                WHERE is_active = TRUE
                ORDER BY name_en ASC
                """
            )
        )
    ).mappings().all()

    item_rows = (
        await db.execute(
            text(
                f"""
                SELECT li.id::text AS id, li.collection_id::text AS collection_id,
                       lc.code AS collection_code, lc.name_en AS collection_en, lc.name_ar AS collection_ar,
                       lc.loan_days_default, lc.is_digital_enabled,
                       li.ddc_code, COALESCE(li.ddc_call_number, li.ddc_code) AS ddc_call_number,
                       li.isbn, COALESCE(li.isbn_13, li.isbn) AS isbn_13,
                       li.title_en, li.title_ar, li.author_name,
                       li.publisher, li.publish_year, li.edition, li.language,
                       li.media_type, li.cover_image_url,
                       li.digital_file_path, li.digital_asset_url,
                       li.digital_mime_type, li.digital_original_filename,
                       li.digital_page_count, li.is_downloadable,
                       li.subjects_tags, li.summary_en, li.summary_ar,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = li.id)::int AS total_copies,
                       (SELECT COUNT(*) FROM library_copies cp WHERE cp.item_id = li.id AND cp.status = 'AVAILABLE')::int AS available_copies
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE {' AND '.join(conds)}
                ORDER BY li.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    items = []
    for r in item_rows:
        ser = _serialize_library_item(dict(r))
        if not ser.get("is_digital_enabled"):
            ser["has_digital_ebook"] = False
            ser["stream_url"] = None
        items.append(ser)

    return {
        "collections": [dict(c) for c in col_rows],
        "items": items,
        "total": len(items),
    }


@library_router.get("/portal/my-activity")
async def portal_get_my_library_activity(
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns active/recent loans, fines, and reservations for the authenticated portal student/parent/staff."""
    resolved_student_id, _ = await _assert_portal_student_access(db, current_user, student_id)
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])

    if resolved_student_id:
        loan_where = "l.student_id = CAST(:target_id AS uuid)"
        fine_where = "f.student_id = CAST(:target_id AS uuid)"
        res_where = "r.student_id = CAST(:target_id AS uuid)"
        target_id = resolved_student_id
    elif is_staff:
        loan_where = "l.staff_user_id = CAST(:target_id AS uuid)"
        fine_where = "f.staff_user_id = CAST(:target_id AS uuid)"
        res_where = "r.staff_user_id = CAST(:target_id AS uuid)"
        target_id = current_user.user_id
    else:
        return {"student_id": None, "loans": [], "fines": [], "reservations": []}

    loans = (
        await db.execute(
            text(
                f"""
                SELECT l.id::text AS id, l.item_id::text AS item_id, cp.barcode,
                       li.title_en, li.title_ar, li.author_name, li.cover_image_url,
                       l.checked_out_at, l.due_date::text AS due_date, l.returned_at,
                       l.renewed_count,
                       CASE WHEN l.returned_at IS NULL THEN GREATEST(0, (CURRENT_DATE - l.due_date))::int ELSE l.overdue_days END AS overdue_days,
                       l.fine_amount::float AS fine_amount,
                       CASE WHEN l.returned_at IS NULL AND l.due_date < CURRENT_DATE THEN 'OVERDUE' ELSE l.status END AS status
                FROM library_copy_loans l
                JOIN library_copies cp ON cp.id = l.copy_id
                JOIN library_items li ON li.id = l.item_id
                WHERE {loan_where}
                ORDER BY (l.returned_at IS NULL) DESC, l.due_date ASC
                LIMIT 100
                """
            ),
            {"target_id": target_id},
        )
    ).mappings().all()

    fines = (
        await db.execute(
            text(
                f"""
                SELECT f.id::text AS id, f.loan_id::text AS loan_id,
                       f.amount::float AS amount, f.currency_code, f.status, f.created_at
                FROM library_fines f
                WHERE {fine_where}
                ORDER BY f.created_at DESC
                LIMIT 50
                """
            ),
            {"target_id": target_id},
        )
    ).mappings().all()

    reservations = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, r.item_id::text AS item_id,
                       li.title_en, li.title_ar, li.author_name,
                       r.queue_position, r.status, r.expires_at, r.created_at
                FROM library_reservations r
                JOIN library_items li ON li.id = r.item_id
                WHERE {res_where}
                ORDER BY (r.status = 'ACTIVE') DESC, r.created_at DESC
                LIMIT 50
                """
            ),
            {"target_id": target_id},
        )
    ).mappings().all()

    def _fmt(rows: Any) -> list[dict[str, Any]]:
        out_list = []
        for r in rows:
            d = dict(r)
            for k in ("checked_out_at", "returned_at", "expires_at", "created_at"):
                if hasattr(d.get(k), "isoformat"):
                    d[k] = d[k].isoformat()
            out_list.append(d)
        return out_list

    return {
        "student_id": resolved_student_id,
        "loans": _fmt(loans),
        "fines": _fmt(fines),
        "reservations": _fmt(reservations),
    }


@library_router.post("/portal/reservations", status_code=201)
async def portal_create_reservation(
    body: PortalReservationCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    resolved_student_id, _ = await _assert_portal_student_access(db, current_user, body.student_id)
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])

    if resolved_student_id:
        borrower = await _resolve_borrower(db, borrower_type="STUDENT", student_id=UUID(resolved_student_id))
    elif is_staff:
        borrower = await _resolve_borrower(db, borrower_type="STAFF", staff_user_id=UUID(current_user.user_id))
    else:
        raise HTTPException(status_code=400, detail="No student profile linked to this account.")

    res = await _create_reservation_internal(
        db,
        item_id=body.item_id,
        borrower=borrower,
        expires_in_days=7,
        notes=body.notes,
        actor_user_id=current_user.user_id,
    )
    await db.commit()
    return res


@library_router.post("/portal/reservations/{reservation_id}/cancel")
async def portal_cancel_reservation(
    reservation_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res_row = (
        await db.execute(
            text(
                """
                SELECT id, copy_id, student_id, staff_user_id, status
                FROM library_reservations
                WHERE id = :rid
                FOR UPDATE
                """
            ),
            {"rid": reservation_id},
        )
    ).mappings().first()
    if not res_row:
        raise HTTPException(status_code=404, detail="Reservation not found.")

    if res_row["student_id"]:
        await _assert_portal_student_access(db, current_user, res_row["student_id"])
    elif res_row["staff_user_id"] and str(res_row["staff_user_id"]) != current_user.user_id:
        if "*" not in (current_user.permissions or []):
            raise HTTPException(status_code=403, detail="Cannot cancel another user's reservation.")

    if res_row["status"] != "ACTIVE":
        return {"reservation_id": str(reservation_id), "status": res_row["status"]}

    await db.execute(
        text("UPDATE library_reservations SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW() WHERE id = :rid"),
        {"rid": reservation_id},
    )
    if res_row["copy_id"]:
        await db.execute(
            text("UPDATE library_copies SET status = 'AVAILABLE', copy_status = 'AVAILABLE', updated_at = NOW() WHERE id = :cp_id AND status = 'RESERVED'"),
            {"cp_id": res_row["copy_id"]},
        )
    await db.commit()
    return {"reservation_id": str(reservation_id), "status": "CANCELLED"}


# ------------------------------------------------------------------
# 6. Reading Lists & Preserved Phase 2 GL Library Fine Endpoints
# ------------------------------------------------------------------
@library_router.get("/reading-lists")
async def get_exam_curriculum_reading_lists(
    curriculum_code: str | None = Query(default=None),
    exam_code: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT li.id::text AS id, li.ddc_code, li.isbn, li.title_ar, li.title_en,
                       li.author_name, li.media_type, li.digital_asset_url,
                       li.linked_curriculum_code, li.linked_exam_code,
                       lc.scope_type, lc.grade_code
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE (li.linked_curriculum_code IS NOT NULL OR li.linked_exam_code IS NOT NULL)
                  AND (:cc IS NULL OR li.linked_curriculum_code = :cc)
                  AND (:ec IS NULL OR li.linked_exam_code = :ec)
                ORDER BY li.created_at DESC
                """
            ),
            {"cc": curriculum_code, "ec": exam_code},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@library_router.post("/fines/post-to-gl", status_code=201)
async def post_overdue_fine_to_ar_and_gl(
    body: LibraryFinePostPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res = await _assess_and_post_library_fine_gl(
        db,
        tenant=tenant,
        actor_user_id=current_user.user_id,
        loan_id=str(body.loan_id),
        student_id=str(body.student_id),
        staff_user_id=None,
        overdue_days=body.overdue_days,
        daily_rate=body.daily_rate,
        currency_code=body.currency_code,
        credit_gl_code=body.credit_gl_code or ACCOUNT_LIBRARY_FINES_REVENUE,
    )
    await db.commit()
    return res


@library_router.post("/fines/{fine_id}/collect")
async def collect_library_fine(
    fine_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    fine = (
        await db.execute(
            text(
                """
                SELECT id, student_id, amount, currency_code, debit_gl_code, status, journal_entry_id
                FROM library_fines WHERE id = :fid FOR UPDATE
                """
            ),
            {"fid": fine_id},
        )
    ).mappings().first()
    if not fine:
        raise HTTPException(status_code=404, detail="Library fine not found.")
    if fine["status"] == "PAID":
        return {"id": str(fine["id"]), "status": "PAID", "idempotent_replay": True}
    campus_id = (
        await db.execute(
            text(
                """
                SELECT COALESCE(
                    (SELECT campus_id FROM journal_entries WHERE id = :je_id),
                    (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                )
                """
            ),
            {"je_id": fine["journal_entry_id"]},
        )
    ).scalar_one()
    amt = quantize_money(fine["amount"])
    base_cur = (tenant.currency_code or "USD").upper()
    tx_cur = str(fine["currency_code"] or base_cur).upper()
    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=today_dt,
        reference_type="LIBRARY_FINE",
        reference_id=fine["id"],
        description=f"Library Fine Collection ({str(fine['id'])[:8]})",
        lines=[
            JournalLineInput(account_code=ACCOUNT_MAIN_CASH, debit=amt),
            JournalLineInput(account_code=fine["debit_gl_code"] or ACCOUNT_TUITION_RECEIVABLE, credit=amt),
        ],
        created_by=current_user.user_id,
        entry_prefix="LIB-COL",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_cur,
        idempotency_key=f"lib-fine-col:{fine['id']}",
    )
    await db.execute(
        text(
            """
            UPDATE library_fines
            SET status = 'PAID', collected_at = NOW(), collection_journal_entry_id = CAST(:je AS uuid)
            WHERE id = :fid
            """
        ),
        {"je": je["journal_entry_id"], "fid": fine["id"]},
    )
    await db.commit()
    return {"id": str(fine["id"]), "status": "PAID", "amount": float(amt), "journal_entry": je}


@library_router.get("/fines")
async def list_library_fines(
    _user: AuthenticatedUser = Depends(_require_any_permission("operations.library.read", "library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT f.id::text AS id, f.loan_id::text AS loan_id,
                       f.student_id::text AS student_id, f.staff_user_id::text AS staff_user_id,
                       COALESCE(s.full_name_en, u.full_name_en) AS full_name_en,
                       COALESCE(s.full_name_ar, u.full_name_ar) AS full_name_ar,
                       f.amount::float AS amount, f.currency_code,
                       f.debit_gl_code, f.credit_gl_code,
                       f.journal_entry_id::text AS journal_entry_id,
                       f.collection_journal_entry_id::text AS collection_journal_entry_id,
                       f.status, f.collected_at, f.created_at
                FROM library_fines f
                LEFT JOIN students s ON s.id = f.student_id
                LEFT JOIN users u ON u.id = f.staff_user_id
                ORDER BY f.created_at DESC
                LIMIT 150
                """
            )
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        for k in ("created_at", "collected_at"):
            if hasattr(item.get(k), "isoformat"):
                item[k] = item[k].isoformat()
        out.append(item)
    return out
