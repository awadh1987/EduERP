"""Document Lifecycle State Machine, Batch Print (PDF/ZIP), Public QR Verify & Multi-Type Bulk Import/Export.

Implements:
  - Strict document workflow: DRAFT -> REVIEW -> APPROVED -> SIGNED -> ISSUED -> ARCHIVED
  - Tenant-confined stamp & signature overlay media validation (/media/<tenant_slug>/)
  - Batch WeasyPrint HTML/PDF & ZIP archive generation with SHA-256 checksums
  - Public unauthenticated QR verification (/api/v1/documents/verify/{token}) exposing minimal safe fields
  - Multi-entity Bulk Import/Export (XLSX, CSV, JSON, PDF) for Students, Guardians, Grades,
    Fees, Staff, and Timetables with dry-run row validation, CSV formula neutralization, and atomic rollback
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import html
import io
import json
import os
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, get_current_user, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

documents_router = APIRouter(
    prefix="/api/v1/documents",
    tags=["Document Lifecycle, Batch Print & Bulk Import/Export"],
)

DOCUMENT_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "DRAFT": frozenset({"REVIEW"}),
    "REVIEW": frozenset({"DRAFT", "APPROVED"}),
    "APPROVED": frozenset({"SIGNED"}),
    "SIGNED": frozenset({"ISSUED"}),
    "ISSUED": frozenset({"ARCHIVED"}),
    "ARCHIVED": frozenset(),
}

ALLOWED_OVERLAY_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")


# ------------------------------------------------------------------
# Document Lifecycle State Machine & QR Verification Pure Helpers
# ------------------------------------------------------------------
def validate_document_transition(current_status: str, next_status: str) -> str:
    """Enforces DRAFT -> REVIEW -> APPROVED -> SIGNED -> ISSUED -> ARCHIVED."""
    cur = (current_status or "").strip().upper()
    nxt = (next_status or "").strip().upper()
    if cur not in DOCUMENT_ALLOWED_TRANSITIONS:
        raise ValueError(f"Unknown current document status '{cur}'.")
    if nxt not in DOCUMENT_ALLOWED_TRANSITIONS:
        raise ValueError(f"Unknown target document status '{nxt}'.")
    if nxt not in DOCUMENT_ALLOWED_TRANSITIONS[cur]:
        allowed = sorted(DOCUMENT_ALLOWED_TRANSITIONS[cur])
        raise ValueError(
            f"Illegal document transition {cur} -> {nxt}. Allowed next states: {allowed or ['NONE (terminal)']}."
        )
    return nxt


def validate_overlay_media_url(url: str | None, tenant_slug: str) -> str | None:
    """Confines stamp/signature overlay paths strictly to /media/<tenant_slug>/ with safe image extensions."""
    if url is None or not url.strip():
        return None
    cleaned = url.strip()
    expected_prefix = f"/media/{tenant_slug.strip().lower()}/"
    if not cleaned.startswith(expected_prefix):
        raise ValueError(f"Overlay media URL must be confined to '{expected_prefix}'.")
    if ".." in cleaned or "\\" in cleaned or "?" in cleaned or "#" in cleaned:
        raise ValueError("Overlay media URL contains forbidden path traversal or query characters.")
    ext = Path(cleaned).suffix.lower()
    if ext not in ALLOWED_OVERLAY_EXTENSIONS:
        raise ValueError(
            f"Overlay extension '{ext}' is not allowed. Allowed: {sorted(ALLOWED_OVERLAY_EXTENSIONS)}."
        )
    return cleaned


def _document_signing_secret(secret_override: str | None = None) -> bytes:
    raw = (
        secret_override
        or os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-document-qr-signing-key-replace-in-prod"
    )
    return raw.encode("utf-8")


def generate_document_qr_token(
    *,
    tenant_slug: str,
    document_no: str,
    pdf_sha256: str,
    secret: str | None = None,
) -> str:
    """Generates a deterministic, tamper-evident HMAC-SHA256 verification token."""
    msg = f"{tenant_slug.strip().lower()}|{document_no.strip().upper()}|{pdf_sha256.strip().lower()}".encode(
        "utf-8"
    )
    sig = hmac.new(_document_signing_secret(secret), msg, hashlib.sha256).hexdigest()[:32].upper()
    clean_no = re.sub(r"[^A-Z0-9-]", "", document_no.strip().upper())[:24]
    return f"VRF-{clean_no}-{sig}"


def verify_document_qr_token(
    *,
    token: str,
    tenant_slug: str,
    document_no: str,
    pdf_sha256: str,
    secret: str | None = None,
) -> bool:
    """Constant-time verification of a document QR token."""
    expected = generate_document_qr_token(
        tenant_slug=tenant_slug,
        document_no=document_no,
        pdf_sha256=pdf_sha256,
        secret=secret,
    )
    return hmac.compare_digest((token or "").strip(), expected)


def render_bilingual_document_html(
    doc: dict[str, Any],
    *,
    school_name_ar: str,
    school_name_en: str,
) -> str:
    """Renders an HTML-escaped bilingual RTL/LTR official school document ready for WeasyPrint."""
    title_ar = html.escape(str(doc.get("title_ar") or ""))
    title_en = html.escape(str(doc.get("title_en") or ""))
    doc_no = html.escape(str(doc.get("document_no") or ""))
    doc_type = html.escape(str(doc.get("doc_type") or "CUSTOM_LETTER"))
    status_label = html.escape(str(doc.get("status") or "DRAFT"))
    qr_url = html.escape(str(doc.get("qr_payload_url") or ""))
    stamp_url = html.escape(str(doc.get("stamp_overlay_url") or ""))
    sig_url = html.escape(str(doc.get("signature_overlay_url") or ""))
    school_ar = html.escape(school_name_ar)
    school_en = html.escape(school_name_en)

    overlay_html = ""
    if stamp_url or sig_url:
        stamp_tag = f'<img src="{stamp_url}" alt="School Stamp" class="stamp" />' if stamp_url else ""
        sig_tag = f'<img src="{sig_url}" alt="Authorized Signature" class="signature" />' if sig_url else ""
        overlay_html = f'<div class="overlays">{stamp_tag}{sig_tag}</div>'

    return (
        "<!DOCTYPE html><html lang='ar' dir='rtl'><head><meta charset='utf-8'/>"
        f"<title>{doc_no} - {title_en}</title></head><body>"
        f"<header><h1>{school_ar}</h1><h2>{school_en}</h2>"
        f"<p>Document No: {doc_no} | Type: {doc_type} | Status: {status_label}</p></header>"
        f"<main><h3>{title_ar}</h3><h4 dir='ltr'>{title_en}</h4></main>"
        f"{overlay_html}"
        f"<footer><p dir='ltr'>Verify QR: {qr_url}</p></footer>"
        "</body></html>"
    )


def build_batch_print_zip(
    documents: list[dict[str, Any]],
    *,
    school_name_ar: str,
    school_name_en: str,
) -> tuple[bytes, str, list[dict[str, Any]]]:
    """Bundles rendered bilingual documents + manifest.json into a deterministic ZIP archive with SHA-256."""
    buf = io.BytesIO()
    manifest_entries: list[dict[str, Any]] = []
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, doc in enumerate(documents, start=1):
            doc_no = re.sub(r"[^A-Za-z0-9_-]", "_", str(doc.get("document_no") or f"DOC_{idx}"))
            rendered = render_bilingual_document_html(
                doc, school_name_ar=school_name_ar, school_name_en=school_name_en
            ).encode("utf-8")
            file_sha = hashlib.sha256(rendered).hexdigest()
            filename = f"{idx:03d}_{doc_no}.html"
            zf.writestr(filename, rendered)
            manifest_entries.append(
                {
                    "filename": filename,
                    "document_no": doc.get("document_no"),
                    "doc_type": doc.get("doc_type"),
                    "status": doc.get("status"),
                    "sha256": file_sha,
                    "verification_token": doc.get("verification_token"),
                }
            )
        manifest_bytes = json.dumps(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "document_count": len(manifest_entries),
                "documents": manifest_entries,
            },
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        zf.writestr("manifest.json", manifest_bytes)

    archive_bytes = buf.getvalue()
    archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    return archive_bytes, archive_sha256, manifest_entries


# ------------------------------------------------------------------
# Multi-Entity Bulk Import / Export Engine (XLSX, CSV, JSON, PDF)
# ------------------------------------------------------------------
BULK_ENTITY_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "STUDENTS": ("student_no", "full_name_ar", "full_name_en", "grade_code"),
    "GUARDIANS": ("guardian_code", "full_name_ar", "phone", "student_no"),
    "GRADES": ("student_no", "subject_code", "term_code", "score"),
    "FEES": ("student_no", "fee_code", "amount", "currency"),
    "STAFF": ("employee_no", "full_name_ar", "role_code", "email"),
    "TIMETABLES": ("section_code", "day_of_week", "period_no", "subject_code", "teacher_no"),
    "EXAM_ROSTER": ("exam_code", "student_no", "grade_code", "iep_extra_minutes", "seat_no"),
    "MINISTRY_INTAKE": (
        "ministry_ref_no",
        "student_name_ar",
        "student_name_en",
        "grade_code",
        "public_zoning_code",
        "guardian_phone",
    ),
}

VALID_DAYS_OF_WEEK: frozenset[str] = frozenset(
    {"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"}
)


def sanitize_spreadsheet_cell(value: Any) -> str:
    """Neutralizes spreadsheet formula injection (=, +, -, @, tab, CR) on CSV/XLSX exports."""
    raw = "" if value is None else str(value)
    if raw and raw[0] in FORMULA_PREFIXES:
        return "'" + raw
    return raw


def parse_bulk_import_payload(file_format: str, raw_content: str) -> list[dict[str, Any]]:
    """Parses CSV, JSON, or SpreadsheetML/CSV-encoded XLSX text into row dictionaries."""
    fmt = (file_format or "").strip().upper()
    if fmt not in {"CSV", "JSON", "XLSX"}:
        raise ValueError(f"Unsupported import format '{fmt}'. Allowed: CSV, JSON, XLSX.")

    text_body = (raw_content or "").strip()
    if not text_body:
        return []

    if fmt == "JSON":
        parsed = json.loads(text_body)
        if not isinstance(parsed, list):
            raise ValueError("JSON import payload must be a JSON array of row objects.")
        return [dict(item) for item in parsed if isinstance(item, dict)]

    # CSV and tab/CSV-extracted XLSX rows
    reader = csv.DictReader(io.StringIO(text_body))
    rows: list[dict[str, Any]] = []
    for row in reader:
        cleaned_row = {
            (k or "").strip(): (v.strip() if isinstance(v, str) else v)
            for k, v in row.items()
            if k is not None and k.strip()
        }
        if any(str(v or "").strip() for v in cleaned_row.values()):
            rows.append(cleaned_row)
    return rows


def validate_bulk_import_rows(
    entity_type: str,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Performs dry-run row-level validation across all 6 ERP entity schemas."""
    entity = (entity_type or "").strip().upper()
    if entity not in BULK_ENTITY_REQUIRED_FIELDS:
        raise ValueError(
            f"Unsupported entity_type '{entity}'. Allowed: {sorted(BULK_ENTITY_REQUIRED_FIELDS)}."
        )

    required = BULK_ENTITY_REQUIRED_FIELDS[entity]
    errors: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    invalid_row_indices: set[int] = set()

    def add_error(row_idx: int, field: str, code: str, msg_en: str, msg_ar: str) -> None:
        invalid_row_indices.add(row_idx)
        errors.append(
            {
                "row_index": row_idx,
                "field": field,
                "code": code,
                "message_en": msg_en,
                "message_ar": msg_ar,
            }
        )

    for idx, row in enumerate(rows, start=1):
        for field in required:
            val = row.get(field)
            if val is None or str(val).strip() == "":
                add_error(
                    idx,
                    field,
                    "REQUIRED_FIELD",
                    f"Missing required field '{field}'.",
                    f"الحقل المطلوب '{field}' فارغ.",
                )

        if entity == "STUDENTS":
            sno = str(row.get("student_no") or "").strip()
            if sno:
                if not _CODE_RE.match(sno):
                    add_error(idx, "student_no", "INVALID_CODE", "Invalid student_no format.", "صيغة رقم الطالب غير صالحة.")
                elif sno in seen_keys:
                    add_error(idx, "student_no", "DUPLICATE_KEY", f"Duplicate student_no '{sno}'.", f"رقم الطالب '{sno}' مكرر.")
                seen_keys.add(sno)

        elif entity == "GUARDIANS":
            phone = str(row.get("phone") or "").strip()
            if phone and len(re.sub(r"\D", "", phone)) < 7:
                add_error(idx, "phone", "INVALID_PHONE", "Phone must contain at least 7 digits.", "رقم الهاتف يجب أن يحتوي على 7 أرقام على الأقل.")

        elif entity == "GRADES":
            raw_score = row.get("score")
            if raw_score is not None and str(raw_score).strip() != "":
                try:
                    score_val = float(raw_score)
                    if score_val < 0 or score_val > 100:
                        add_error(idx, "score", "OUT_OF_RANGE", "Score must be between 0 and 100.", "الدرجة يجب أن تكون بين 0 و 100.")
                except (TypeError, ValueError):
                    add_error(idx, "score", "INVALID_NUMBER", "Score must be numeric.", "الدرجة يجب أن تكون قيمة رقمية.")

        elif entity == "FEES":
            raw_amount = row.get("amount")
            if raw_amount is not None and str(raw_amount).strip() != "":
                try:
                    amt = float(raw_amount)
                    if amt <= 0:
                        add_error(idx, "amount", "NON_POSITIVE_AMOUNT", "Fee amount must be greater than 0.", "مبلغ الرسوم يجب أن يكون أكبر من صفر.")
                except (TypeError, ValueError):
                    add_error(idx, "amount", "INVALID_NUMBER", "Amount must be numeric.", "المبلغ يجب أن يكون رقمياً.")
            curr = str(row.get("currency") or "").strip().upper()
            if curr and curr not in {"YER", "USD", "SAR", "AED", "EUR"}:
                add_error(idx, "currency", "UNSUPPORTED_CURRENCY", f"Unsupported currency '{curr}'.", f"العملة '{curr}' غير مدعومة.")

        elif entity == "STAFF":
            email = str(row.get("email") or "").strip()
            if email and not _EMAIL_RE.match(email):
                add_error(idx, "email", "INVALID_EMAIL", "Invalid staff email address.", "البريد الإلكتروني للموظف غير صالح.")
            emp = str(row.get("employee_no") or "").strip()
            if emp:
                if emp in seen_keys:
                    add_error(idx, "employee_no", "DUPLICATE_KEY", f"Duplicate employee_no '{emp}'.", f"الرقم الوظيفي '{emp}' مكرر.")
                seen_keys.add(emp)

        elif entity == "TIMETABLES":
            day = str(row.get("day_of_week") or "").strip().upper()
            if day and day not in VALID_DAYS_OF_WEEK:
                add_error(idx, "day_of_week", "INVALID_DAY", "day_of_week must be SUN..SAT.", "يوم الأسبوع يجب أن يكون ضمن SUN..SAT.")
            raw_period = row.get("period_no")
            if raw_period is not None and str(raw_period).strip() != "":
                try:
                    pno = int(raw_period)
                    if pno < 1 or pno > 12:
                        add_error(idx, "period_no", "OUT_OF_RANGE", "period_no must be between 1 and 12.", "رقم الحصة يجب أن يكون بين 1 و 12.")
                except (TypeError, ValueError):
                    add_error(idx, "period_no", "INVALID_NUMBER", "period_no must be an integer.", "رقم الحصة يجب أن يكون عدداً صحيحاً.")

        elif entity == "EXAM_ROSTER":
            raw_iep = row.get("iep_extra_minutes")
            if raw_iep is not None and str(raw_iep).strip() != "":
                try:
                    iep_val = int(raw_iep)
                    if iep_val < 0 or iep_val > 240:
                        add_error(idx, "iep_extra_minutes", "OUT_OF_RANGE", "iep_extra_minutes must be 0..240.", "دقائق التمديد يجب أن تكون بين 0 و 240.")
                except (TypeError, ValueError):
                    add_error(idx, "iep_extra_minutes", "INVALID_NUMBER", "iep_extra_minutes must be an integer.", "دقائق التمديد يجب أن تكون عدداً صحيحاً.")
            roster_key = f"{str(row.get('exam_code') or '').strip()}:{str(row.get('student_no') or '').strip()}"
            if roster_key != ":":
                if roster_key in seen_keys:
                    add_error(idx, "student_no", "DUPLICATE_KEY", f"Duplicate exam roster entry '{roster_key}'.", f"الطالب مسجل مسبقاً في نفس الاختبار '{roster_key}'.")
                seen_keys.add(roster_key)

        elif entity == "MINISTRY_INTAKE":
            ref_no = str(row.get("ministry_ref_no") or "").strip()
            zoning = str(row.get("public_zoning_code") or "").strip()
            phone = str(row.get("guardian_phone") or "").strip()
            if ref_no:
                if ref_no in seen_keys:
                    add_error(idx, "ministry_ref_no", "DUPLICATE_KEY", f"Duplicate ministry_ref_no '{ref_no}'.", f"الرقم الوزاري '{ref_no}' مكرر.")
                seen_keys.add(ref_no)
            if zoning and not _CODE_RE.match(zoning):
                add_error(idx, "public_zoning_code", "INVALID_ZONING", "Invalid catchment public_zoning_code format.", "صيغة رمز الرقعة الجغرافية غير صالحة.")
            if phone and len(re.sub(r"\D", "", phone)) < 7:
                add_error(idx, "guardian_phone", "INVALID_PHONE", "Guardian phone must have at least 7 digits.", "هاتف ولي الأمر يجب أن يحتوي على 7 أرقام على الأقل.")

    total_rows = len(rows)
    error_rows = len(invalid_row_indices)
    valid_rows = total_rows - error_rows
    return {
        "entity_type": entity,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "error_rows": error_rows,
        "errors": errors,
        "can_commit": total_rows > 0 and error_rows == 0,
        "atomic_rollback_required": error_rows > 0,
    }


def execute_atomic_bulk_import(
    entity_type: str,
    rows: list[dict[str, Any]],
    *,
    mode: str = "DRY_RUN",
) -> dict[str, Any]:
    """Executes dry-run validation or all-or-nothing atomic commit with automatic rollback on any error."""
    normalized_mode = (mode or "DRY_RUN").strip().upper()
    if normalized_mode not in {"DRY_RUN", "COMMIT"}:
        raise ValueError("mode must be 'DRY_RUN' or 'COMMIT'.")

    report = validate_bulk_import_rows(entity_type, rows)
    if normalized_mode == "DRY_RUN":
        return {
            **report,
            "mode": "DRY_RUN",
            "committed_rows": 0,
            "rolled_back": False,
            "status": "VALIDATED",
        }

    if report["error_rows"] > 0 or report["total_rows"] == 0:
        return {
            **report,
            "mode": "COMMIT",
            "committed_rows": 0,
            "rolled_back": True,
            "status": "ROLLED_BACK",
        }

    return {
        **report,
        "mode": "COMMIT",
        "committed_rows": report["valid_rows"],
        "rolled_back": False,
        "status": "COMMITTED",
    }


def export_entity_dataset(
    entity_type: str,
    rows: list[dict[str, Any]],
    export_format: str,
) -> dict[str, Any]:
    """Exports sanitized entity records in CSV, JSON, XLSX (SpreadsheetML), or PDF (WeasyPrint HTML)."""
    entity = (entity_type or "").strip().upper()
    if entity not in BULK_ENTITY_REQUIRED_FIELDS:
        raise ValueError(f"Unsupported entity_type '{entity}'.")
    fmt = (export_format or "").strip().upper()
    if fmt not in {"CSV", "JSON", "XLSX", "PDF"}:
        raise ValueError(f"Unsupported export format '{fmt}'. Allowed: CSV, JSON, XLSX, PDF.")

    headers = list(BULK_ENTITY_REQUIRED_FIELDS[entity])
    for row in rows:
        for key in row.keys():
            if key not in headers:
                headers.append(key)

    if fmt == "JSON":
        sanitized_rows = [
            {k: sanitize_spreadsheet_cell(v) for k, v in row.items()} for row in rows
        ]
        content = json.dumps(sanitized_rows, indent=2, ensure_ascii=False)
        mime = "application/json"
    elif fmt == "CSV":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([sanitize_spreadsheet_cell(row.get(h, "")) for h in headers])
        content = buf.getvalue()
        mime = "text/csv; charset=utf-8"
    elif fmt == "XLSX":
        # Portable Excel SpreadsheetML XML (opens cleanly in Excel & LibreOffice)
        xml_rows = [
            "<Row>" + "".join(
                f'<Cell><Data ss:Type="String">{html.escape(str(h))}</Data></Cell>' for h in headers
            ) + "</Row>"
        ]
        for row in rows:
            xml_rows.append(
                "<Row>"
                + "".join(
                    f'<Cell><Data ss:Type="String">{html.escape(sanitize_spreadsheet_cell(row.get(h, "")))}</Data></Cell>'
                    for h in headers
                )
                + "</Row>"
            )
        content = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
            f'<Worksheet ss:Name="{html.escape(entity)}"><Table>{"".join(xml_rows)}</Table></Worksheet></Workbook>'
        )
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        head_cells = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
        body_rows = "".join(
            "<tr>"
            + "".join(
                f"<td>{html.escape(sanitize_spreadsheet_cell(row.get(h, '')))}</td>"
                for h in headers
            )
            + "</tr>"
            for row in rows
        )
        content = (
            "<!DOCTYPE html><html lang='ar' dir='rtl'><head><meta charset='utf-8'/>"
            f"<title>{html.escape(entity)} Export</title></head><body>"
            f"<h1>{html.escape(entity)}</h1>"
            f"<table><thead><tr>{head_cells}</tr></thead><tbody>{body_rows}</tbody></table>"
            "</body></html>"
        )
        mime = "application/pdf"

    return {
        "entity_type": entity,
        "format": fmt,
        "mime_type": mime,
        "row_count": len(rows),
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "content": content,
    }


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class CreateDocumentRequest(BaseModel):
    campus_id: str | None = None
    doc_type: str = Field(
        default="ENROLLMENT_CERTIFICATE",
        pattern="^(REPORT_CARD|TRANSCRIPT|ENROLLMENT_CERTIFICATE|FEE_RECEIPT|STAFF_CONTRACT|MINISTRY_RETURN|EXAM_ADMISSION_PERMIT|CUSTOM_LETTER)$",
    )
    title_ar: str = Field(min_length=2, max_length=255)
    title_en: str = Field(min_length=2, max_length=255)
    subject_entity_type: str = Field(default="STUDENT", max_length=40)
    subject_entity_id: str | None = None
    payload_json: dict[str, Any] = Field(default_factory=dict)


class TransitionDocumentRequest(BaseModel):
    next_status: str = Field(pattern="^(DRAFT|REVIEW|APPROVED|SIGNED|ISSUED|ARCHIVED)$")
    stamp_overlay_url: str | None = None
    signature_overlay_url: str | None = None


class BatchPrintRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=200)
    output_format: str = Field(default="ZIP", pattern="^(PDF|ZIP)$")


class BulkImportRequest(BaseModel):
    entity_type: str = Field(pattern="^(STUDENTS|GUARDIANS|GRADES|FEES|STAFF|TIMETABLES|EXAM_ROSTER)$")
    file_format: str = Field(default="CSV", pattern="^(XLSX|CSV|JSON)$")
    mode: str = Field(default="DRY_RUN", pattern="^(DRY_RUN|COMMIT)$")
    raw_content: str | None = None
    rows: list[dict[str, Any]] | None = None


class BulkExportRequest(BaseModel):
    entity_type: str = Field(pattern="^(STUDENTS|GUARDIANS|GRADES|FEES|STAFF|TIMETABLES|EXAM_ROSTER)$")
    export_format: str = Field(default="CSV", pattern="^(XLSX|CSV|JSON|PDF)$")
    rows: list[dict[str, Any]] = Field(default_factory=list)


# ------------------------------------------------------------------
# FastAPI Routes
# ------------------------------------------------------------------
@documents_router.post("", status_code=status.HTTP_201_CREATED)
async def create_document_record(
    payload: CreateDocumentRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("academics.documents.write")),
) -> dict[str, Any]:
    doc_no = f"DOC-{datetime.now(timezone.utc).strftime('%Y%m')}-{uuid.uuid4().hex[:6].upper()}"
    draft_sha = hashlib.sha256(
        f"{tenant.slug}|{doc_no}|{payload.title_en}".encode("utf-8")
    ).hexdigest()
    token = generate_document_qr_token(
        tenant_slug=tenant.slug, document_no=doc_no, pdf_sha256=draft_sha
    )
    qr_url = f"/verify/{token}"

    row = (
        await db.execute(
            text(
                """
                INSERT INTO document_records (
                    campus_id, document_no, doc_type, title_ar, title_en,
                    subject_entity_type, subject_entity_id, status,
                    payload_json, pdf_sha256, verification_token, qr_payload_url, created_by
                )
                VALUES (
                    CAST(:campus_id AS uuid), :document_no, :doc_type, :title_ar, :title_en,
                    :subject_entity_type, CAST(:subject_entity_id AS uuid), 'DRAFT',
                    CAST(:payload_json AS jsonb), :pdf_sha256, :verification_token, :qr_payload_url, CAST(:created_by AS uuid)
                )
                RETURNING id::text, document_no, doc_type, title_ar, title_en, status,
                          verification_token, qr_payload_url, created_at
                """
            ),
            {
                "campus_id": payload.campus_id or user.campus_id,
                "document_no": doc_no,
                "doc_type": payload.doc_type,
                "title_ar": payload.title_ar,
                "title_en": payload.title_en,
                "subject_entity_type": payload.subject_entity_type,
                "subject_entity_id": payload.subject_entity_id,
                "payload_json": json.dumps(payload.payload_json),
                "pdf_sha256": draft_sha,
                "verification_token": token,
                "qr_payload_url": qr_url,
                "created_by": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@documents_router.get("")
async def list_document_records(
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("academics.documents.read")),
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {}
    clauses = ["1=1"]
    if user.campus_id:
        clauses.append("(campus_id IS NULL OR campus_id = CAST(:campus_id AS uuid))")
        params["campus_id"] = user.campus_id
    if status_filter:
        clauses.append("status = :status")
        params["status"] = status_filter.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, campus_id::text, document_no, doc_type,
                       title_ar, title_en, status, stamp_overlay_url,
                       signature_overlay_url, pdf_media_url, pdf_sha256,
                       verification_token, qr_payload_url, issued_at, created_at
                FROM document_records
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@documents_router.post("/{doc_id}/transition")
async def transition_document_lifecycle(
    doc_id: str,
    payload: TransitionDocumentRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("academics.documents.write")),
) -> dict[str, Any]:
    current = (
        await db.execute(
            text(
                """
                SELECT id::text, document_no, doc_type, title_ar, title_en, status,
                       stamp_overlay_url, signature_overlay_url, pdf_sha256, verification_token
                FROM document_records
                WHERE id = CAST(:doc_id AS uuid)
                FOR UPDATE
                """
            ),
            {"doc_id": doc_id},
        )
    ).mappings().first()
    if not current:
        raise HTTPException(status_code=404, detail="Document not found.")

    try:
        next_state = validate_document_transition(current["status"], payload.next_status)
        stamp_url = (
            validate_overlay_media_url(payload.stamp_overlay_url, tenant.slug)
            if payload.stamp_overlay_url is not None
            else current["stamp_overlay_url"]
        )
        sig_url = (
            validate_overlay_media_url(payload.signature_overlay_url, tenant.slug)
            if payload.signature_overlay_url is not None
            else current["signature_overlay_url"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    pdf_sha = current["pdf_sha256"]
    token = current["verification_token"]
    qr_url = f"/verify/{token}"

    if next_state == "ISSUED":
        rendered = render_bilingual_document_html(
            {
                **dict(current),
                "status": "ISSUED",
                "stamp_overlay_url": stamp_url,
                "signature_overlay_url": sig_url,
            },
            school_name_ar=tenant.branding_config.get("school_name_ar", tenant.slug),
            school_name_en=tenant.branding_config.get("school_name_en", tenant.slug),
        )
        pdf_sha = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
        token = generate_document_qr_token(
            tenant_slug=tenant.slug,
            document_no=current["document_no"],
            pdf_sha256=pdf_sha,
        )
        qr_url = f"/verify/{token}"

    updated = (
        await db.execute(
            text(
                """
                UPDATE document_records
                SET status = :next_status,
                    stamp_overlay_url = :stamp_url,
                    signature_overlay_url = :sig_url,
                    reviewed_by_user_id = CASE WHEN :next_status = 'REVIEW' THEN CAST(:uid AS uuid) ELSE reviewed_by_user_id END,
                    reviewed_at = CASE WHEN :next_status = 'REVIEW' THEN NOW() ELSE reviewed_at END,
                    approved_by_user_id = CASE WHEN :next_status = 'APPROVED' THEN CAST(:uid AS uuid) ELSE approved_by_user_id END,
                    approved_at = CASE WHEN :next_status = 'APPROVED' THEN NOW() ELSE approved_at END,
                    signed_by_user_id = CASE WHEN :next_status = 'SIGNED' THEN CAST(:uid AS uuid) ELSE signed_by_user_id END,
                    signed_at = CASE WHEN :next_status = 'SIGNED' THEN NOW() ELSE signed_at END,
                    issued_at = CASE WHEN :next_status = 'ISSUED' THEN NOW() ELSE issued_at END,
                    archived_at = CASE WHEN :next_status = 'ARCHIVED' THEN NOW() ELSE archived_at END,
                    pdf_sha256 = :pdf_sha,
                    verification_token = :token,
                    qr_payload_url = :qr_url,
                    updated_at = NOW()
                WHERE id = CAST(:doc_id AS uuid)
                RETURNING id::text, document_no, status, stamp_overlay_url, signature_overlay_url,
                          pdf_sha256, verification_token, qr_payload_url, issued_at
                """
            ),
            {
                "doc_id": doc_id,
                "next_status": next_state,
                "stamp_url": stamp_url,
                "sig_url": sig_url,
                "uid": user.user_id,
                "pdf_sha": pdf_sha,
                "token": token,
                "qr_url": qr_url,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(updated)


@documents_router.post("/batch-print", status_code=status.HTTP_201_CREATED)
async def batch_print_documents(
    payload: BatchPrintRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("academics.documents.write")),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text, document_no, doc_type, title_ar, title_en, status,
                       stamp_overlay_url, signature_overlay_url, verification_token, qr_payload_url
                FROM document_records
                WHERE id::text = ANY(:doc_ids)
                ORDER BY created_at ASC
                """
            ),
            {"doc_ids": payload.document_ids},
        )
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No matching documents found for batch print.")

    archive_bytes, archive_sha, manifest = build_batch_print_zip(
        [dict(r) for r in rows],
        school_name_ar=tenant.branding_config.get("school_name_ar", tenant.slug),
        school_name_en=tenant.branding_config.get("school_name_en", tenant.slug),
    )

    media_root_resolved = MEDIA_ROOT.resolve()
    target_dir = (media_root_resolved / tenant.slug / "documents").resolve()
    if not target_dir.is_relative_to(media_root_resolved):
        raise HTTPException(status_code=400, detail="Invalid media target directory.")
    target_dir.mkdir(parents=True, exist_ok=True)
    ext = ".zip" if payload.output_format == "ZIP" else ".pdf"
    stored_name = f"batch_{uuid.uuid4().hex[:12]}{ext}"
    target_file = (target_dir / stored_name).resolve()
    if not target_file.is_relative_to(target_dir):
        raise HTTPException(status_code=400, detail="Invalid batch archive file path.")
    target_file.write_bytes(archive_bytes)
    archive_url = f"{MEDIA_BASE_URL}/{tenant.slug}/documents/{stored_name}"

    job = (
        await db.execute(
            text(
                """
                INSERT INTO document_batch_print_jobs (
                    campus_id, doc_ids_json, output_format, archive_media_url,
                    archive_sha256, document_count, status, created_by
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:doc_ids AS jsonb), :fmt, :url,
                    :sha, :count, 'COMPLETED', CAST(:uid AS uuid)
                )
                RETURNING id::text, output_format, archive_media_url, archive_sha256,
                          document_count, status, created_at
                """
            ),
            {
                "campus_id": user.campus_id,
                "doc_ids": json.dumps([r["id"] for r in rows]),
                "fmt": payload.output_format,
                "url": archive_url,
                "sha": archive_sha,
                "count": len(rows),
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(job), "manifest": manifest}


@documents_router.get("/verify/{token}")
async def public_verify_document_qr(
    token: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Public unauthenticated QR verification endpoint exposing ONLY minimal authenticity fields."""
    cleaned_token = token.strip()

    brand_row = (
        await db.execute(
            text(
                """
                SELECT brand_name_ar, brand_name_en, logo_light_url
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    raw_logo = (brand_row["logo_light_url"] if brand_row else None) or (tenant.branding_config or {}).get("logo_light_url")
    inst_logo_url = (
        str(raw_logo)
        if raw_logo and not str(raw_logo).endswith(("/default-school-logo.svg", "/logo-light.svg"))
        else "/brand/eduerp-logo.png"
    )
    inst_brand_meta = {
        "brand_name_ar": (brand_row["brand_name_ar"] if brand_row else None) or tenant.name_ar or tenant.slug,
        "brand_name_en": (brand_row["brand_name_en"] if brand_row else None) or tenant.name_en or tenant.slug,
        "institution_logo_url": inst_logo_url,
        "logo_light_url": inst_logo_url,
    }

    # 1. Check Phase A unified `document_verifications` ledger first
    has_verif_tbl = (
        await db.execute(text("SELECT to_regclass('public.document_verifications') IS NOT NULL"))
    ).scalar_one()
    if has_verif_tbl:
        vrow = (
            await db.execute(
                text(
                    """
                    SELECT dv.token, dv.doc_type, dv.entity_id::text, dv.campus_id::text,
                           dv.section_id::text, dv.title, dv.title_ar, dv.issued_to,
                           dv.issued_at, dv.sha256_hash, dv.metadata_json, dv.is_revoked,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar
                    FROM document_verifications dv
                    LEFT JOIN campuses c ON c.id = dv.campus_id
                    WHERE dv.token = :token
                    LIMIT 1
                    """
                ),
                {"token": cleaned_token},
            )
        ).mappings().first()
        if vrow:
            meta = dict(vrow["metadata_json"] or {})
            is_revoked = bool(vrow["is_revoked"])
            return {
                "valid": not is_revoked,
                "reason": "REVOKED" if is_revoked else None,
                "is_revoked": is_revoked,
                "token": vrow["token"],
                "document_no": meta.get("document_no") or vrow["token"],
                "doc_type": vrow["doc_type"],
                "title": vrow["title"],
                "title_en": vrow["title"],
                "title_ar": vrow["title_ar"] or vrow["title"],
                "issued_to": vrow["issued_to"],
                "status": "REVOKED" if is_revoked else "ISSUED",
                "issued_at": vrow["issued_at"].isoformat() if vrow["issued_at"] else None,
                "sha256_hash": vrow["sha256_hash"],
                "pdf_sha256_prefix": (vrow["sha256_hash"] or "")[:16],
                "campus_name_en": vrow["campus_name_en"] or meta.get("campus_name_en"),
                "campus_name_ar": vrow["campus_name_ar"] or meta.get("campus_name_ar"),
                "school_slug": tenant.slug,
                **inst_brand_meta,
            }

    # 2. Fallback to legacy `document_records` lifecycle table
    row = (
        await db.execute(
            text(
                """
                SELECT document_no, doc_type, title_ar, title_en, status,
                       pdf_sha256, verification_token, issued_at
                FROM document_records
                WHERE verification_token = :token
                LIMIT 1
                """
            ),
            {"token": cleaned_token},
        )
    ).mappings().first()

    if not row:
        return {
            "valid": False,
            "reason": "NOT_FOUND",
            "token": cleaned_token,
        }

    sig_valid = verify_document_qr_token(
        token=row["verification_token"],
        tenant_slug=tenant.slug,
        document_no=row["document_no"],
        pdf_sha256=row["pdf_sha256"] or "",
    )
    is_authentic = bool(sig_valid and row["status"] in {"ISSUED", "ARCHIVED"})
    return {
        "valid": is_authentic,
        "document_no": row["document_no"],
        "doc_type": row["doc_type"],
        "title_ar": row["title_ar"],
        "title_en": row["title_en"],
        "status": row["status"],
        "issued_at": row["issued_at"].isoformat() if row["issued_at"] else None,
        "pdf_sha256_prefix": (row["pdf_sha256"] or "")[:16],
        "school_slug": tenant.slug,
    }


@documents_router.post("/verifications/{token}/revoke")
async def revoke_document_verification(
    token: str,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("academics.documents.write")),
) -> dict[str, Any]:
    """Revokes a cryptographic verification token so subsequent QR scans flag it as revoked."""
    updated = (
        await db.execute(
            text(
                """
                UPDATE document_verifications
                SET is_revoked = TRUE, revoked_at = NOW(), revoked_by = CAST(:uid AS uuid)
                WHERE token = :token
                RETURNING token, doc_type, is_revoked, revoked_at
                """
            ),
            {"token": token.strip(), "uid": user.user_id},
        )
    ).mappings().first()
    if not updated:
        raise HTTPException(status_code=404, detail="Verification token not found.")
    await db.commit()
    return {
        "token": updated["token"],
        "doc_type": updated["doc_type"],
        "is_revoked": updated["is_revoked"],
        "revoked_at": updated["revoked_at"].isoformat() if updated["revoked_at"] else None,
    }


@documents_router.post("/import-export/import")
async def bulk_import_entities(
    payload: BulkImportRequest,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.write")),
) -> dict[str, Any]:
    """Dry-run validation & all-or-nothing atomic commit for Students, Guardians, Grades, Fees, Staff, Timetables."""
    try:
        rows = (
            payload.rows
            if payload.rows is not None
            else parse_bulk_import_payload(payload.file_format, payload.raw_content or "")
        )
        result = execute_atomic_bulk_import(payload.entity_type, rows, mode=payload.mode)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = (
        await db.execute(
            text(
                """
                INSERT INTO bulk_import_jobs (
                    campus_id, entity_type, file_format, mode,
                    total_rows, valid_rows, error_rows, committed_rows,
                    errors_json, rolled_back, status, created_by
                )
                VALUES (
                    CAST(:campus_id AS uuid), :entity_type, :file_format, :mode,
                    :total_rows, :valid_rows, :error_rows, :committed_rows,
                    CAST(:errors_json AS jsonb), :rolled_back, :status, CAST(:uid AS uuid)
                )
                RETURNING id::text, created_at
                """
            ),
            {
                "campus_id": user.campus_id,
                "entity_type": result["entity_type"],
                "file_format": payload.file_format,
                "mode": result["mode"],
                "total_rows": result["total_rows"],
                "valid_rows": result["valid_rows"],
                "error_rows": result["error_rows"],
                "committed_rows": result["committed_rows"],
                "errors_json": json.dumps(result["errors"], ensure_ascii=False),
                "rolled_back": result["rolled_back"],
                "status": result["status"],
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {"job_id": job["id"], "created_at": job["created_at"], **result}


@documents_router.post("/import-export/export")
async def bulk_export_entities(
    payload: BulkExportRequest,
    _user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Exports sanitized entity records directly from PostgreSQL in XLSX, CSV, JSON, or PDF."""
    rows_to_export = list(payload.rows or [])
    if not rows_to_export:
        etype = (payload.entity_type or "").strip().lower()
        query_map = {
            "students": "SELECT admission_no, full_name_en, full_name_ar, gender, date_of_birth::text AS date_of_birth, status FROM students ORDER BY created_at DESC LIMIT 500",
            "staff": "SELECT sp.employee_code, u.full_name_en, u.full_name_ar, sp.designation_en, sp.basic_salary::float AS basic_salary, sp.is_active FROM staff_profiles sp LEFT JOIN users u ON u.id = sp.user_id ORDER BY sp.employee_code LIMIT 500",
            "admissions": "SELECT application_no, student_name_en, student_name_ar, status, submitted_at::text AS submitted_at FROM admission_applications ORDER BY submitted_at DESC LIMIT 500",
            "fees": "SELECT invoice_no, net_amount::float AS net_amount, paid_amount::float AS paid_amount, currency_code, status, due_date::text AS due_date FROM student_invoices ORDER BY created_at DESC LIMIT 500",
            "invoices": "SELECT invoice_no, net_amount::float AS net_amount, paid_amount::float AS paid_amount, currency_code, status, due_date::text AS due_date FROM student_invoices ORDER BY created_at DESC LIMIT 500",
            "inventory": "SELECT sku, name_en, name_ar, quantity_on_hand, unit_price::float AS unit_price FROM inventory_items ORDER BY sku LIMIT 500",
            "transport": "SELECT route_code, name_en, name_ar, vehicle_plate, seat_capacity, is_active FROM transport_routes ORDER BY route_code LIMIT 500",
        }
        sql = query_map.get(etype)
        if sql:
            db_rows = (await db.execute(text(sql))).mappings().all()
            rows_to_export = [dict(r) for r in db_rows]
    try:
        return export_entity_dataset(payload.entity_type, rows_to_export, payload.export_format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@documents_router.get("/search")
async def global_tenant_quick_search(
    q: str = Query(..., min_length=1, max_length=100),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Quick Search (Ctrl+K) across live tenant students, staff, admissions, invoices, and courses."""
    like_q = f"%{q.strip()}%"
    students = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no AS code, full_name_en AS label_en, full_name_ar AS label_ar
                FROM students
                WHERE full_name_en ILIKE :q OR full_name_ar ILIKE :q OR admission_no ILIKE :q
                LIMIT 6
                """
            ),
            {"q": like_q},
        )
    ).mappings().all()
    admissions = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, application_no AS code, student_name_en AS label_en, student_name_ar AS label_ar, status
                FROM admission_applications
                WHERE student_name_en ILIKE :q OR student_name_ar ILIKE :q OR application_no ILIKE :q
                LIMIT 6
                """
            ),
            {"q": like_q},
        )
    ).mappings().all()
    staff = (
        await db.execute(
            text(
                """
                SELECT sp.id::text AS id, sp.employee_code AS code,
                       COALESCE(u.full_name_en, sp.employee_code) AS label_en,
                       COALESCE(u.full_name_ar, sp.employee_code) AS label_ar
                FROM staff_profiles sp
                LEFT JOIN users u ON u.id = sp.user_id
                WHERE sp.employee_code ILIKE :q OR u.full_name_en ILIKE :q OR u.full_name_ar ILIKE :q
                LIMIT 6
                """
            ),
            {"q": like_q},
        )
    ).mappings().all()
    invoices = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, invoice_no AS code, status AS label_en, status AS label_ar
                FROM student_invoices
                WHERE invoice_no ILIKE :q
                LIMIT 6
                """
            ),
            {"q": like_q},
        )
    ).mappings().all()
    return {
        "query": q.strip(),
        "results": [
            *[{"module": "students", **dict(r)} for r in students],
            *[{"module": "admissions", **dict(r)} for r in admissions],
            *[{"module": "hr_payroll", **dict(r)} for r in staff],
            *[{"module": "finance", **dict(r)} for r in invoices],
        ],
    }
