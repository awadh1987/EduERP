"""Smart Multi-Format Bulk Import & Export Engine Router (Phase A).

Mounted at `/api/v1/documents/bulk/`:
  - GET  /modules                           -> Lists all 13 supported module adapters & schemas
  - GET  /templates/{module_key}            -> Smart XLSX (openpyxl + live DB DataValidation dropdowns) / CSV BOM template
  - POST /import/{module_key}/preview       -> Magic-byte validated multi-format (.xlsx/.csv/.json/.zip) dry-run preview
  - GET  /import/jobs                       -> Campus-scoped import job history
  - GET  /import/jobs/{job_id}              -> Live job status & counts (supports Celery async polling)
  - GET  /import/jobs/{job_id}/errors.xlsx  -> Downloadable styled Error-Only .xlsx report
  - POST /import/jobs/{job_id}/commit       -> Atomic commit (`all_or_nothing` / `skip_errors`, Celery async for >300 rows)
  - POST /export/{module_key}               -> Scoped XLSX (styled tenant header) / CSV (UTF-8 BOM) / Branded PDF export
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, assert_campus_access, require_permission, resolve_campus_scope
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.bulk_adapters import (
    MODULE_SPECS,
    ModuleAdapterSpec,
    commit_preview_rows,
    fetch_scoped_export_rows,
    get_module_spec,
    load_live_tenant_lookups,
    validate_preview_rows,
)
from app.modules.documents.pdf_engine import load_tenant_pdf_branding, render_branded_pdf

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
BULK_ASYNC_ROW_THRESHOLD = int(os.getenv("BULK_ASYNC_ROW_THRESHOLD", "300"))
MAX_BULK_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_ZIP_ENTRY_BYTES = 5 * 1024 * 1024  # 5 MB per photo/doc
FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

bulk_documents_router = APIRouter(
    prefix="/api/v1/documents/bulk",
    tags=["Smart Bulk Import & Export Engine (Phase A)"],
)


# ------------------------------------------------------------------
# Security, Formula Sanitization & Magic-Byte Validation Helpers
# ------------------------------------------------------------------
def sanitize_cell_value(value: Any) -> str:
    """Neutralizes Excel/CSV formula injection (=, +, -, @, tab, CR)."""
    raw = "" if value is None else str(value)
    if raw and raw[0] in FORMULA_PREFIXES:
        return "'" + raw
    return raw


def _detect_and_validate_magic_bytes(filename: str, raw_bytes: bytes) -> str:
    """Validates file extension against actual magic bytes; returns canonical format XLSX|CSV|JSON|ZIP."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > MAX_BULK_UPLOAD_BYTES:
        raise ValueError("Uploaded file exceeds the 25 MB maximum size limit.")

    ext = Path(filename or "").suffix.lower()
    is_pk_zip = raw_bytes[:4] in {b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"}

    if ext == ".xlsx":
        if not is_pk_zip:
            raise ValueError("Invalid XLSX file: magic bytes do not match OOXML ZIP signature.")
        return "XLSX"
    if ext == ".zip":
        if not is_pk_zip:
            raise ValueError("Invalid ZIP file: magic bytes do not match PK ZIP signature.")
        return "ZIP"
    if ext == ".json":
        if b"\x00" in raw_bytes[:2048]:
            raise ValueError("Invalid JSON file: binary content detected.")
        try:
            text_val = raw_bytes.decode("utf-8-sig").strip()
            if not text_val or text_val[0] not in {"[", "{"}:
                raise ValueError("Invalid JSON file: must start with '[' or '{'.")
        except UnicodeDecodeError as exc:
            raise ValueError("Invalid JSON file: must be valid UTF-8.") from exc
        return "JSON"
    if ext == ".csv":
        if is_pk_zip or b"\x00" in raw_bytes[:2048] or raw_bytes.startswith(b"%PDF-"):
            raise ValueError("Invalid CSV file: binary signature detected.")
        try:
            raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Invalid CSV file: must be valid UTF-8.") from exc
        return "CSV"

    raise ValueError(f"Unsupported file extension '{ext or '(none)'}'. Allowed: .xlsx, .csv, .json, .zip.")


def _validate_media_entry_magic_bytes(name: str, data: bytes) -> str:
    """Validates individual ZIP media attachment magic bytes (PNG/JPG/WebP/PDF)."""
    ext = Path(name).suffix.lower()
    if ext == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if ext in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if ext == ".webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if ext == ".pdf" and data.startswith(b"%PDF-"):
        return ".pdf"
    raise ValueError(f"File '{name}' failed magic-byte verification (allowed: PNG, JPG, WebP, PDF).")


def _parse_tabular_upload(file_format: str, raw_bytes: bytes) -> list[dict[str, Any]]:
    """Extracts raw row dictionaries from validated XLSX, CSV, or JSON uploads."""
    if file_format == "JSON":
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
        if isinstance(parsed, dict) and isinstance(parsed.get("rows"), list):
            parsed = parsed["rows"]
        if not isinstance(parsed, list):
            raise ValueError("JSON payload must be an array of objects (or {'rows': [...]}).")
        return [dict(item) for item in parsed if isinstance(item, dict)]

    if file_format == "CSV":
        text_body = raw_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text_body))
        rows: list[dict[str, Any]] = []
        for row in reader:
            cleaned = {str(k).strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k is not None}
            if any(str(v or "").strip() for v in cleaned.values()):
                rows.append(cleaned)
        return rows

    if file_format == "XLSX":
        wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        try:
            # Prefer 'Data' sheet if present, else first visible non-lookup sheet
            ws = None
            if "Data" in wb.sheetnames:
                ws = wb["Data"]
            else:
                for sname in wb.sheetnames:
                    if not sname.startswith("_") and sname.lower() != "instructions":
                        ws = wb[sname]
                        break
            if ws is None:
                ws = wb.active

            iter_rows = ws.iter_rows(values_only=True)
            header_row = next(iter_rows, None)
            if not header_row:
                return []
            headers = [str(c).strip() if c is not None else "" for c in header_row]
            rows = []
            for values in iter_rows:
                row_dict = {
                    headers[i]: (values[i] if i < len(values) else "")
                    for i in range(len(headers))
                    if headers[i]
                }
                if any(str(v or "").strip() for v in row_dict.values()):
                    rows.append(row_dict)
            return rows
        finally:
            wb.close()

    raise ValueError(f"Cannot parse tabular rows from format '{file_format}'.")


# ------------------------------------------------------------------
# Smart XLSX & CSV Template Generators (With Live DB Dropdowns)
# ------------------------------------------------------------------
def build_smart_xlsx_template(
    spec: ModuleAdapterSpec,
    lookups: dict[str, Any],
    *,
    school_name_en: str = "Educational Institution ERP",
    school_name_ar: str = "النظام التعليمي المؤسسي",
) -> bytes:
    """Builds a formatted openpyxl .xlsx template with bilingual headers, live DB dropdowns & 2 examples."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"

    # Hidden _Lookups sheet populated from live tenant DB values
    ws_lookups = wb.create_sheet(title="_Lookups")
    ws_lookups.sheet_state = "hidden"

    dropdown_map: dict[str, list[str]] = lookups.get("dropdown_values") or {}
    lookup_ranges: dict[str, str] = {}
    lookup_col_idx = 1
    for lkey, values in dropdown_map.items():
        clean_vals = [str(v) for v in values if str(v).strip()]
        if not clean_vals:
            continue
        col_letter = get_column_letter(lookup_col_idx)
        ws_lookups.cell(row=1, column=lookup_col_idx, value=lkey)
        for r_i, val in enumerate(clean_vals, start=2):
            ws_lookups.cell(row=r_i, column=lookup_col_idx, value=val)
        lookup_ranges[lkey] = f"=_Lookups!${col_letter}$2:${col_letter}${len(clean_vals) + 1}"
        lookup_col_idx += 1

    # Styling definitions
    req_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    opt_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    ex_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    ex_font = Font(name="Calibri", size=10, italic=True, color="334155")
    thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Row 1: Bilingual Headers (required marked with *)
    for c_idx, col in enumerate(spec.columns, start=1):
        star = " *" if col.required else ""
        header_text = f"{col.label_en}{star} | {col.label_ar}"
        cell = ws.cell(row=1, column=c_idx, value=header_text)
        cell.fill = req_fill if col.required else opt_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border

        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = max(22, min(38, len(header_text) + 4))

        # Attach live DB DataValidation dropdown OR enum dropdown across rows 2..500
        if col.lookup_key and col.lookup_key in lookup_ranges:
            dv = DataValidation(type="list", formula1=lookup_ranges[col.lookup_key], allow_blank=not col.required)
            dv.promptTitle = col.label_en
            dv.prompt = f"Select a live {col.label_en} from tenant database"
            ws.add_data_validation(dv)
            dv.add(f"{col_letter}2:{col_letter}500")
        elif col.enum_values:
            formula = '"' + ",".join(col.enum_values) + '"'
            dv = DataValidation(type="list", formula1=formula, allow_blank=not col.required)
            dv.promptTitle = col.label_en
            dv.prompt = f"Allowed values: {', '.join(col.enum_values)}"
            ws.add_data_validation(dv)
            dv.add(f"{col_letter}2:{col_letter}500")

    ws.row_dimensions[1].height = 28
    ws.freeze_panes = "A2"

    # Build 2 realistic example rows populated from live tenant DB codes where available
    def _live_example(col_spec, ex_idx: int) -> str:
        if col_spec.lookup_key and dropdown_map.get(col_spec.lookup_key):
            vals = dropdown_map[col_spec.lookup_key]
            return vals[min(ex_idx, len(vals) - 1)]
        return col_spec.example_1 if ex_idx == 0 else col_spec.example_2

    for r_offset in (0, 1):
        row_num = 2 + r_offset
        for c_idx, col in enumerate(spec.columns, start=1):
            cell = ws.cell(row=row_num, column=c_idx, value=_live_example(col, r_offset))
            cell.fill = ex_fill
            cell.font = ex_font
            cell.border = cell_border

    # Sheet 2: Instructions & Live Reference Guide
    ws_info = wb.create_sheet(title="Instructions")
    ws_info.cell(row=1, column=1, value=f"{school_name_en} / {school_name_ar}").font = Font(bold=True, size=13, color="1E3A8A")
    ws_info.cell(row=2, column=1, value=f"Module: {spec.title_en} | {spec.title_ar}").font = Font(bold=True, size=11)
    ws_info.cell(row=4, column=1, value="1. Fill records in the 'Data' sheet starting from Row 2 (replace or overwrite the 2 example rows).")
    ws_info.cell(row=5, column=1, value="2. Columns shaded in dark blue with '*' are REQUIRED. Use the dropdown lists for live tenant values.")
    ws_info.cell(row=6, column=1, value="3. Upload this .xlsx directly into Bulk Import -> Preview to validate every row before committing.")
    ws_info.cell(row=7, column=1, value="1. قم بتعبئة البيانات في ورقة 'Data' بدءاً من الصف 2 (مع استبدال صفي المثال).")
    ws_info.cell(row=8, column=1, value="2. الأعمدة المظللة بالأزرق الداكن وعلامة '*' إلزامية. استخدم القوائم المنسدلة للقيم الحية من قاعدة بيانات المؤسسة.")
    ws_info.column_dimensions["A"].width = 96

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_smart_csv_template(spec: ModuleAdapterSpec, lookups: dict[str, Any]) -> bytes:
    """Builds a UTF-8 BOM CSV template with bilingual headers and 2 live-populated example rows."""
    dropdown_map: dict[str, list[str]] = lookups.get("dropdown_values") or {}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([f"{c.label_en}{' *' if c.required else ''} | {c.label_ar}" for c in spec.columns])
    for ex_idx in (0, 1):
        row_vals = []
        for col in spec.columns:
            if col.lookup_key and dropdown_map.get(col.lookup_key):
                vals = dropdown_map[col.lookup_key]
                val = vals[min(ex_idx, len(vals) - 1)]
            else:
                val = col.example_1 if ex_idx == 0 else col.example_2
            row_vals.append(sanitize_cell_value(val))
        writer.writerow(row_vals)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# ------------------------------------------------------------------
# Error-Only .xlsx Generator (Confined to MEDIA_ROOT/{slug}/bulk_errors)
# ------------------------------------------------------------------
def build_error_only_xlsx(spec: ModuleAdapterSpec, preview_rows: list[dict[str, Any]]) -> bytes:
    """Generates a styled Error-Only .xlsx containing invalid rows and bilingual error explanations."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Errors"

    hdr_fill = PatternFill(start_color="991B1B", end_color="991B1B", fill_type="solid")
    err_fill = PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    err_font = Font(name="Calibri", size=10, bold=True, color="991B1B")

    headers = [
        "Row # | رقم الصف",
        "Errors (EN)",
        "الأخطاء (AR)",
        *[f"{c.label_en} | {c.label_ar}" for c in spec.columns],
    ]
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(c_idx)].width = 24 if c_idx > 3 else (14 if c_idx == 1 else 36)

    out_row = 2
    for r in preview_rows:
        if r.get("status") != "ERROR":
            continue
        errs = r.get("errors") or []
        msg_en = "; ".join(e.get("message_en", "") for e in errs)
        msg_ar = "؛ ".join(e.get("message_ar", "") for e in errs)
        ws.cell(row=out_row, column=1, value=r.get("row_index"))
        c_en = ws.cell(row=out_row, column=2, value=sanitize_cell_value(msg_en))
        c_ar = ws.cell(row=out_row, column=3, value=sanitize_cell_value(msg_ar))
        c_en.fill = err_fill
        c_en.font = err_font
        c_ar.fill = err_fill
        c_ar.font = err_font

        data = r.get("data") or {}
        for col_i, col in enumerate(spec.columns, start=4):
            ws.cell(row=out_row, column=col_i, value=sanitize_cell_value(data.get(col.key, "")))
        out_row += 1

    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _resolve_tenant_bulk_dir(tenant_slug: str, sub: str) -> Path:
    root = MEDIA_ROOT.resolve()
    target = (root / tenant_slug.strip().lower() / sub).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Bulk directory escaped MEDIA_ROOT boundary.")
    target.mkdir(parents=True, exist_ok=True)
    return target


# ------------------------------------------------------------------
# ZIP Bulk Photo/Document Matching Preview & Commit Helpers
# ------------------------------------------------------------------
async def _preview_zip_media_upload(
    db: AsyncSession,
    *,
    tenant_slug: str,
    job_id: str,
    module_key: str,
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Validates a .zip archive of photos/docs matched by student_code or employee_code."""
    if module_key == "students_and_guardians":
        rows_db = (await db.execute(text("SELECT id::text, admission_no FROM students"))).mappings().all()
        code_to_id = {r["admission_no"].upper(): r["id"] for r in rows_db}
        target_label = "student_code"
    elif module_key == "hr_staff":
        rows_db = (await db.execute(text("SELECT id::text, employee_code FROM staff_profiles"))).mappings().all()
        code_to_id = {r["employee_code"].upper(): r["id"] for r in rows_db}
        target_label = "employee_code"
    else:
        raise ValueError(f"ZIP bulk media import is only supported for students_and_guardians and hr_staff, not '{module_key}'.")

    staging_dir = _resolve_tenant_bulk_dir(tenant_slug, f"bulk_staging/{job_id}")
    preview_rows: list[dict[str, Any]] = []
    errors_list: list[dict[str, Any]] = []

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        members = [m for m in zf.infolist() if not m.is_dir() and not m.filename.startswith("__MACOSX/")]
        for idx, info in enumerate(members, start=1):
            fname = info.filename
            if ".." in fname or fname.startswith("/") or "\\" in fname:
                err = {"field": "file", "message_en": f"Forbidden path traversal in '{fname}'.", "message_ar": f"مسار ملف غير مسموح '{fname}'."}
                preview_rows.append({"row_index": idx, "status": "ERROR", "data": {"filename": fname}, "resolved": {}, "errors": [err]})
                errors_list.append({"row_index": idx, **err})
                continue
            if info.file_size > MAX_ZIP_ENTRY_BYTES:
                err = {"field": "file", "message_en": f"File '{fname}' exceeds 5 MB limit.", "message_ar": f"الملف '{fname}' يتجاوز الحد الأقصى 5 ميجابايت."}
                preview_rows.append({"row_index": idx, "status": "ERROR", "data": {"filename": fname}, "resolved": {}, "errors": [err]})
                errors_list.append({"row_index": idx, **err})
                continue

            entry_bytes = zf.read(info)
            base_name = Path(fname).name
            code = Path(base_name).stem.strip().upper()
            row_errs: list[dict[str, str]] = []
            safe_ext = ""
            try:
                safe_ext = _validate_media_entry_magic_bytes(base_name, entry_bytes)
            except ValueError as exc:
                row_errs.append({"field": "file", "message_en": str(exc), "message_ar": f"فشل فحص نوع الملف '{base_name}'."})

            matched_id = code_to_id.get(code)
            if not matched_id:
                row_errs.append(
                    {
                        "field": target_label,
                        "message_en": f"No matching record found for {target_label} '{code}'.",
                        "message_ar": f"لا يوجد سجل مطابق للرمز '{code}'.",
                    }
                )

            staged_rel = ""
            if not row_errs:
                digest = hashlib.sha256(entry_bytes).hexdigest()[:10]
                staged_name = f"{re.sub(r'[^A-Za-z0-9_-]', '_', code)}_{digest}{safe_ext}"
                staged_path = (staging_dir / staged_name).resolve()
                if not staged_path.is_relative_to(staging_dir):
                    raise ValueError("Staged media path escaped staging boundary.")
                staged_path.write_bytes(entry_bytes)
                staged_rel = staged_name

            status_val = "ERROR" if row_errs else "UPDATE"
            for e in row_errs:
                errors_list.append({"row_index": idx, **e})
            preview_rows.append(
                {
                    "row_index": idx,
                    "status": status_val,
                    "data": {"filename": base_name, "matched_code": code, "size_bytes": len(entry_bytes)},
                    "resolved": {"_entity_id": matched_id, "_staged_file": staged_rel, "_ext": safe_ext},
                    "errors": row_errs,
                }
            )

    total = len(preview_rows)
    err_cnt = sum(1 for r in preview_rows if r["status"] == "ERROR")
    return {
        "module_key": module_key,
        "total_rows": total,
        "valid_rows": total - err_cnt,
        "error_rows": err_cnt,
        "create_count": 0,
        "update_count": total - err_cnt,
        "rows": preview_rows,
        "errors": errors_list,
        "is_zip_media": True,
    }


async def _commit_zip_media_rows(
    db: AsyncSession,
    *,
    tenant_slug: str,
    job_id: str,
    module_key: str,
    preview_rows: list[dict[str, Any]],
    mode: str,
) -> dict[str, Any]:
    valid_rows = [r for r in preview_rows if r.get("status") == "UPDATE"]
    if mode == "all_or_nothing" and len(valid_rows) != len(preview_rows):
        return {"status": "ROLLED_BACK", "created_count": 0, "updated_count": 0, "skipped_count": len(preview_rows), "runtime_errors": []}

    staging_dir = _resolve_tenant_bulk_dir(tenant_slug, f"bulk_staging/{job_id}")
    dest_sub = "avatars"
    dest_dir = _resolve_tenant_bulk_dir(tenant_slug, dest_sub)
    updated_count = 0
    for r in valid_rows:
        res = r.get("resolved") or {}
        staged_name = res.get("_staged_file")
        entity_id = res.get("_entity_id")
        if not staged_name or not entity_id:
            continue
        src = (staging_dir / staged_name).resolve()
        if not src.is_relative_to(staging_dir) or not src.is_file():
            continue
        dst = (dest_dir / staged_name).resolve()
        if not dst.is_relative_to(dest_dir):
            continue
        shutil.copy2(src, dst)
        public_url = f"{MEDIA_BASE_URL.rstrip('/')}/{tenant_slug}/{dest_sub}/{staged_name}"
        if module_key == "students_and_guardians":
            await db.execute(
                text("UPDATE students SET photo_url = :u, updated_at = NOW() WHERE id = CAST(:id AS uuid)"),
                {"u": public_url, "id": entity_id},
            )
        elif module_key == "hr_staff":
            await db.execute(
                text("UPDATE staff_profiles SET photo_url = :u WHERE id = CAST(:id AS uuid)"),
                {"u": public_url, "id": entity_id},
            )
        updated_count += 1

    shutil.rmtree(staging_dir, ignore_errors=True)
    return {
        "status": "COMPLETED",
        "created_count": 0,
        "updated_count": updated_count,
        "skipped_count": len(preview_rows) - len(valid_rows),
        "runtime_errors": [],
    }


# ------------------------------------------------------------------
# Shared Commit Driver (Used by Sync Endpoint & Celery Async Worker)
# ------------------------------------------------------------------
async def execute_bulk_commit_job(
    db: AsyncSession,
    *,
    tenant_slug: str,
    job_id: str,
    actor_user_id: str | None,
    mode: str = "all_or_nothing",
) -> dict[str, Any]:
    """Atomically executes a PREVIEWED/PROCESSING bulk import job and updates audit trail."""
    job = (
        await db.execute(
            text(
                """
                SELECT id::text, module_key, file_format, status, total_rows, valid_rows, error_rows,
                       preview_payload, campus_id::text
                FROM bulk_import_jobs
                WHERE id = CAST(:jid AS uuid)
                FOR UPDATE
                """
            ),
            {"jid": job_id},
        )
    ).mappings().first()
    if not job:
        raise ValueError("Bulk import job not found.")

    module_key = job["module_key"]
    spec = get_module_spec(module_key)
    payload = dict(job["preview_payload"] or {})
    preview_rows: list[dict[str, Any]] = list(payload.get("rows") or [])
    is_zip_media = bool(payload.get("is_zip_media")) or job["file_format"] == "ZIP"

    try:
        if is_zip_media:
            result = await _commit_zip_media_rows(
                db,
                tenant_slug=tenant_slug,
                job_id=job_id,
                module_key=module_key,
                preview_rows=preview_rows,
                mode=mode,
            )
        else:
            result = await commit_preview_rows(
                db,
                spec,
                preview_rows,
                actor_user_id=actor_user_id,
                mode=mode,
            )
    except Exception as exc:
        await db.rollback()
        await db.execute(
            text(
                """
                UPDATE bulk_import_jobs
                SET status = 'ROLLED_BACK',
                    rolled_back = TRUE,
                    errors_json = errors_json || CAST(:err AS jsonb),
                    completed_at = NOW()
                WHERE id = CAST(:jid AS uuid)
                """
            ),
            {
                "jid": job_id,
                "err": json.dumps([{"message_en": str(exc)[:400]}], ensure_ascii=False),
            },
        )
        await db.commit()
        return {
            "job_id": job_id,
            "module_key": module_key,
            "status": "ROLLED_BACK",
            "created_count": 0,
            "updated_count": 0,
            "committed_rows": 0,
            "rolled_back": True,
            "error": str(exc)[:400],
        }

    final_status = result["status"]
    created_cnt = int(result["created_count"])
    updated_cnt = int(result["updated_count"])
    committed_cnt = created_cnt + updated_cnt
    rolled_back = final_status == "ROLLED_BACK"

    await db.execute(
        text(
            """
            UPDATE bulk_import_jobs
            SET mode = 'COMMIT',
                status = :st,
                created_count = :cc,
                updated_count = :uc,
                committed_rows = :tot,
                rolled_back = :rb,
                completed_at = NOW()
            WHERE id = CAST(:jid AS uuid)
            """
        ),
        {
            "jid": job_id,
            "st": final_status,
            "cc": created_cnt,
            "uc": updated_cnt,
            "tot": committed_cnt,
            "rb": rolled_back,
        },
    )
    await db.commit()

    return {
        "job_id": job_id,
        "module_key": module_key,
        "status": final_status,
        "created_count": created_cnt,
        "updated_count": updated_cnt,
        "committed_rows": committed_cnt,
        "skipped_count": int(result.get("skipped_count", 0)),
        "rolled_back": rolled_back,
        "runtime_errors": result.get("runtime_errors", []),
    }


# ------------------------------------------------------------------
# Styled Scoped Export Generators (XLSX / CSV / Branded PDF)
# ------------------------------------------------------------------
def build_styled_export_xlsx(
    spec: ModuleAdapterSpec,
    rows: list[dict[str, Any]],
    *,
    branding: dict[str, Any],
    locale: str = "ar",
) -> bytes:
    """Builds a styled openpyxl .xlsx export with tenant header banner, bilingual headers & safe cells."""
    wb = Workbook()
    ws = wb.active
    ws.title = spec.module_key[:31]
    is_ar = (locale or "ar").lower().startswith("ar")
    if is_ar:
        ws.views.sheetView[0].rightToLeft = True

    primary_hex = (branding.get("primary_color") or "#1E3A8A").lstrip("#").upper()
    banner_fill = PatternFill(start_color=primary_hex, end_color=primary_hex, fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    hdr_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    ncols = max(1, len(spec.columns))
    end_col = get_column_letter(ncols)

    # Row 1: Tenant Letterhead Banner
    ws.merge_cells(f"A1:{end_col}1")
    school_title = f"{branding.get('brand_name_ar', '')} — {branding.get('brand_name_en', '')}"
    b_cell = ws.cell(row=1, column=1, value=school_title)
    b_cell.fill = banner_fill
    b_cell.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    b_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # Row 2: Module Title & Export Timestamp
    ws.merge_cells(f"A2:{end_col}2")
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    campus_lbl = branding.get("campus_name_ar") if is_ar else branding.get("campus_name_en")
    sub_text = f"{spec.title_ar} | {spec.title_en} · {campus_lbl or ''} · {len(rows)} rows · {ts}"
    s_cell = ws.cell(row=2, column=1, value=sub_text)
    s_cell.fill = sub_fill
    s_cell.font = Font(name="Calibri", size=10, italic=True, color="334155")
    s_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Row 3: Bilingual Column Headers
    for c_idx, col in enumerate(spec.columns, start=1):
        h_text = f"{col.label_ar} | {col.label_en}" if is_ar else f"{col.label_en} | {col.label_ar}"
        cell = ws.cell(row=3, column=c_idx, value=h_text)
        cell.fill = hdr_fill
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[get_column_letter(c_idx)].width = max(18, min(36, len(h_text) + 3))
    ws.row_dimensions[3].height = 24
    ws.freeze_panes = "A4"

    # Data rows
    for r_idx, row in enumerate(rows, start=4):
        for c_idx, col in enumerate(spec.columns, start=1):
            val = sanitize_cell_value(row.get(col.key, ""))
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = border
            if r_idx % 2 == 1:
                cell.fill = zebra_fill

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_export_csv_bom(spec: ModuleAdapterSpec, rows: list[dict[str, Any]], *, locale: str = "ar") -> bytes:
    """Builds a UTF-8 BOM CSV export with formula-injection neutralization."""
    is_ar = (locale or "ar").lower().startswith("ar")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [f"{c.label_ar} | {c.label_en}" if is_ar else f"{c.label_en} | {c.label_ar}" for c in spec.columns]
    )
    for row in rows:
        writer.writerow([sanitize_cell_value(row.get(c.key, "")) for c in spec.columns])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class BulkCommitRequest(BaseModel):
    mode: Literal["all_or_nothing", "skip_errors"] = "all_or_nothing"
    skip_errors: bool | None = None
    force_sync: bool = False


class ScopedExportRequest(BaseModel):
    format: Literal["XLSX", "CSV", "PDF"] = "XLSX"
    campus_id: str | None = None
    academic_year_id: str | None = None
    grade_id: str | None = None
    section_id: str | None = None
    ids: list[str] = Field(default_factory=list)
    locale: Literal["ar", "en"] | None = None


# ------------------------------------------------------------------
# FastAPI Routes
# ------------------------------------------------------------------
@bulk_documents_router.get("/modules")
async def list_bulk_modules(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> list[dict[str, Any]]:
    """Lists all 13 Phase A supported bulk import/export module adapters and their institution-adapted schemas."""
    inst_type = getattr(tenant, "institution_type", None)
    adapted_specs = [get_module_spec(mk, institution_type=inst_type) for mk in MODULE_SPECS]
    return [
        {
            "module_key": spec.module_key,
            "title_en": spec.title_en,
            "title_ar": spec.title_ar,
            "category_en": spec.category_en,
            "category_ar": spec.category_ar,
            "supports_zip_media": spec.supports_zip_media,
            "columns": [
                {
                    "key": c.key,
                    "label_en": c.label_en,
                    "label_ar": c.label_ar,
                    "required": c.required,
                    "lookup_key": c.lookup_key,
                    "enum_values": list(c.enum_values) if c.enum_values else None,
                }
                for c in spec.columns
            ],
        }
        for spec in adapted_specs
    ]


@bulk_documents_router.get("/templates/{module_key}")
async def download_smart_template(
    module_key: str,
    format: str = Query(default="xlsx", pattern="^(xlsx|csv|XLSX|CSV)$"),
    campus_id: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> Response:
    """Generates a live-DB-backed smart .xlsx (with Excel DataValidation dropdowns) or UTF-8 BOM .csv template."""
    try:
        spec = get_module_spec(module_key, institution_type=tenant.institution_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    eff_cid, allowed_cids = resolve_campus_scope(user, UUID(campus_id) if campus_id else None)
    scoped_cids = [str(eff_cid)] if eff_cid else ([str(c) for c in allowed_cids] if allowed_cids else None)
    lookups = await load_live_tenant_lookups(db, allowed_campus_ids=scoped_cids)
    branding = await load_tenant_pdf_branding(db, tenant, campus_id=str(eff_cid) if eff_cid else None)

    fmt = format.strip().lower()
    if fmt == "csv":
        content = build_smart_csv_template(spec, lookups)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{tenant.slug}_{spec.module_key}_template.csv"'},
        )

    xlsx_bytes = build_smart_xlsx_template(
        spec,
        lookups,
        school_name_en=branding["brand_name_en"],
        school_name_ar=branding["brand_name_ar"],
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{tenant.slug}_{spec.module_key}_template.xlsx"'},
    )


@bulk_documents_router.post("/import/{module_key}/preview")
async def preview_bulk_import(
    module_key: str,
    file: UploadFile = File(...),
    campus_id: str | None = Form(default=None),
    academic_year_id: str | None = Form(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.write")),
) -> dict[str, Any]:
    """Dry-run multi-format upload preview validating every row against real PostgreSQL constraints."""
    try:
        spec = get_module_spec(module_key, institution_type=tenant.institution_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if campus_id:
        assert_campus_access(user, campus_id)

    raw_bytes = await file.read()
    fname = Path(file.filename or "upload.xlsx").name[:250]
    try:
        file_format = _detect_and_validate_magic_bytes(fname, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job_id = str(uuid4())
    try:
        if file_format == "ZIP":
            if not spec.supports_zip_media:
                raise ValueError(f"ZIP bulk media upload is not supported for module '{spec.module_key}'.")
            report = await _preview_zip_media_upload(
                db, tenant_slug=tenant.slug, job_id=job_id, module_key=spec.module_key, raw_bytes=raw_bytes
            )
        else:
            raw_rows = _parse_tabular_upload(file_format, raw_bytes)
            report = await validate_preview_rows(
                db,
                spec,
                raw_rows,
                user=user,
                default_campus_id=campus_id or (user.campus_ids[0] if user.campus_ids else None),
                default_academic_year_id=academic_year_id,
            )
    except (ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Write Error-Only .xlsx when errors exist
    error_report_path: str | None = None
    if report["error_rows"] > 0:
        err_dir = _resolve_tenant_bulk_dir(tenant.slug, "bulk_errors")
        err_file = (err_dir / f"{job_id}_errors.xlsx").resolve()
        if not err_file.is_relative_to(err_dir):
            raise HTTPException(status_code=400, detail="Error report path escaped confined directory.")
        err_file.write_bytes(build_error_only_xlsx(spec, report["rows"]))
        error_report_path = f"{MEDIA_BASE_URL.rstrip('/')}/{tenant.slug}/bulk_errors/{job_id}_errors.xlsx"

    await db.execute(
        text(
            """
            INSERT INTO bulk_import_jobs (
                id, module_key, entity_type, file_name, file_format, mode,
                campus_id, academic_year_id, status,
                total_rows, valid_rows, error_rows, committed_rows,
                created_count, updated_count, errors_json, preview_payload,
                error_report_path, rolled_back, created_by
            )
            VALUES (
                CAST(:id AS uuid), :module_key, :entity_type, :file_name, :file_format, 'DRY_RUN',
                CAST(:campus_id AS uuid), CAST(:ay_id AS uuid), 'PREVIEWED',
                :total_rows, :valid_rows, :error_rows, 0,
                0, 0, CAST(:errors_json AS jsonb), CAST(:preview_payload AS jsonb),
                :error_report_path, FALSE, CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": job_id,
            "module_key": spec.module_key,
            "entity_type": spec.module_key.upper()[:24],
            "file_name": fname,
            "file_format": file_format,
            "campus_id": campus_id or (user.campus_ids[0] if user.campus_ids else None),
            "ay_id": academic_year_id,
            "total_rows": report["total_rows"],
            "valid_rows": report["valid_rows"],
            "error_rows": report["error_rows"],
            "errors_json": json.dumps(report["errors"], ensure_ascii=False),
            "preview_payload": json.dumps(
                {"rows": report["rows"], "is_zip_media": bool(report.get("is_zip_media"))},
                ensure_ascii=False,
                default=str,
            ),
            "error_report_path": error_report_path,
            "uid": user.user_id,
        },
    )
    await db.commit()

    return {
        "job_id": job_id,
        "status": "PREVIEWED",
        "module_key": spec.module_key,
        "file_name": fname,
        "file_format": file_format,
        "total_rows": report["total_rows"],
        "valid_rows": report["valid_rows"],
        "error_rows": report["error_rows"],
        "create_count": report["create_count"],
        "update_count": report["update_count"],
        "can_commit_all": report["total_rows"] > 0 and report["error_rows"] == 0,
        "can_commit_skip_errors": report["valid_rows"] > 0,
        "error_report_available": bool(error_report_path),
        "error_report_url": f"/api/v1/documents/bulk/import/jobs/{job_id}/errors.xlsx" if error_report_path else None,
        "rows": [
            {
                "row_index": r["row_index"],
                "status": r["status"],
                "data": r["data"],
                "errors": r["errors"],
            }
            for r in report["rows"][:250]
        ],
        "errors": report["errors"][:250],
    }


@bulk_documents_router.get("/import/jobs")
async def list_bulk_import_jobs(
    module_key: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> list[dict[str, Any]]:
    """Lists recent bulk import jobs scoped by campus ABAC."""
    params: dict[str, Any] = {"lim": limit}
    clauses = ["1=1"]
    if not (user.has_all_campus_access or "*" in user.permissions):
        clauses.append("(campus_id IS NULL OR campus_id::text = ANY(:allowed_campuses))")
        params["allowed_campuses"] = list(user.campus_ids)
    if module_key:
        clauses.append("module_key = :mk")
        params["mk"] = module_key.strip().lower()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT j.id::text, COALESCE(j.module_key, LOWER(j.entity_type)) AS module_key,
                       j.file_name, j.file_format, j.campus_id::text, j.academic_year_id::text,
                       j.status, j.total_rows, j.valid_rows, j.error_rows,
                       j.created_count, j.updated_count, j.committed_rows,
                       (j.error_report_path IS NOT NULL) AS error_report_available,
                       j.created_by::text, j.created_at, j.completed_at,
                       u.full_name_en AS created_by_en, u.full_name_ar AS created_by_ar
                FROM bulk_import_jobs j
                LEFT JOIN users u ON u.id = j.created_by
                WHERE {' AND '.join(clauses)}
                ORDER BY j.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    out = []
    for r in rows:
        d = dict(r)
        for k in ("created_at", "completed_at"):
            if d.get(k) is not None and hasattr(d[k], "isoformat"):
                d[k] = d[k].isoformat()
        d["error_report_url"] = (
            f"/api/v1/documents/bulk/import/jobs/{d['id']}/errors.xlsx"
            if d.get("error_report_available")
            else None
        )
        out.append(d)
    return out


@bulk_documents_router.get("/import/jobs/{job_id}")
async def get_bulk_import_job_status(
    job_id: str,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> dict[str, Any]:
    """Returns live status and counts for a bulk import job (used for async Celery polling)."""
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, COALESCE(module_key, LOWER(entity_type)) AS module_key,
                       file_name, file_format, campus_id::text, academic_year_id::text,
                       status, total_rows, valid_rows, error_rows,
                       created_count, updated_count, committed_rows, rolled_back,
                       errors_json, (error_report_path IS NOT NULL) AS error_report_available,
                       created_by::text, created_at, completed_at
                FROM bulk_import_jobs
                WHERE id = CAST(:jid AS uuid)
                LIMIT 1
                """
            ),
            {"jid": job_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Bulk import job not found.")
    if row["campus_id"]:
        assert_campus_access(user, row["campus_id"])
    d = dict(row)
    for k in ("created_at", "completed_at"):
        if d.get(k) is not None and hasattr(d[k], "isoformat"):
            d[k] = d[k].isoformat()
    d["error_report_url"] = (
        f"/api/v1/documents/bulk/import/jobs/{d['id']}/errors.xlsx" if d.get("error_report_available") else None
    )
    return d


@bulk_documents_router.get("/import/jobs/{job_id}/errors.xlsx")
async def download_bulk_import_errors_xlsx(
    job_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> Response:
    """Downloads the styled Error-Only .xlsx report for a previewed/committed bulk import job."""
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, module_key, campus_id::text, error_report_path, preview_payload
                FROM bulk_import_jobs
                WHERE id = CAST(:jid AS uuid)
                LIMIT 1
                """
            ),
            {"jid": job_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Bulk import job not found.")
    if row["campus_id"]:
        assert_campus_access(user, row["campus_id"])

    err_dir = _resolve_tenant_bulk_dir(tenant.slug, "bulk_errors")
    expected_file = (err_dir / f"{job_id}_errors.xlsx").resolve()
    if expected_file.is_relative_to(err_dir) and expected_file.is_file():
        content = expected_file.read_bytes()
    else:
        # Regenerate cleanly from stored preview_payload if file was cleaned up
        spec = get_module_spec(row["module_key"])
        rows_data = list((row["preview_payload"] or {}).get("rows") or [])
        if not any(r.get("status") == "ERROR" for r in rows_data):
            raise HTTPException(status_code=404, detail="This import job has no validation errors.")
        content = build_error_only_xlsx(spec, rows_data)

    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{tenant.slug}_{row["module_key"]}_errors.xlsx"'},
    )


@bulk_documents_router.post("/import/jobs/{job_id}/commit")
async def commit_bulk_import_job(
    job_id: str,
    payload: BulkCommitRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.write")),
) -> dict[str, Any]:
    """Commits a PREVIEWED bulk import job atomically (or dispatches to Celery for >300 rows)."""
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, module_key, campus_id::text, status, total_rows, valid_rows, error_rows
                FROM bulk_import_jobs
                WHERE id = CAST(:jid AS uuid)
                LIMIT 1
                """
            ),
            {"jid": job_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Bulk import job not found.")
    if row["campus_id"]:
        assert_campus_access(user, row["campus_id"])
    if row["status"] != "PREVIEWED":
        raise HTTPException(
            status_code=409,
            detail=f"Bulk job '{job_id}' cannot be committed from status '{row['status']}'. Expected 'PREVIEWED'.",
        )

    effective_mode = "skip_errors" if payload.skip_errors is True else payload.mode

    # Dispatch asynchronously via Celery for large imports (> 300 rows)
    if int(row["total_rows"]) > BULK_ASYNC_ROW_THRESHOLD and not payload.force_sync:
        await db.execute(
            text("UPDATE bulk_import_jobs SET status = 'PROCESSING', mode = 'COMMIT' WHERE id = CAST(:jid AS uuid)"),
            {"jid": job_id},
        )
        await db.commit()
        try:
            from app.worker import execute_bulk_import_commit_job

            execute_bulk_import_commit_job.delay(tenant.slug, job_id, user.user_id, effective_mode)
            return {
                "job_id": job_id,
                "module_key": row["module_key"],
                "status": "PROCESSING",
                "async_queued": True,
                "total_rows": row["total_rows"],
            }
        except Exception:
            # Graceful fallback to synchronous atomic execution if Celery broker is unreachable
            pass

    return await execute_bulk_commit_job(
        db,
        tenant_slug=tenant.slug,
        job_id=job_id,
        actor_user_id=user.user_id,
        mode=effective_mode,
    )


@bulk_documents_router.post("/export/{module_key}")
async def scoped_bulk_export(
    module_key: str,
    payload: ScopedExportRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.import_export.read")),
) -> Response:
    """Exports scoped live DB records to styled XLSX, UTF-8 BOM CSV, or Tenant-Branded QR-Verified PDF."""
    try:
        spec = get_module_spec(module_key, institution_type=tenant.institution_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    eff_cid, allowed_cids = resolve_campus_scope(user, UUID(payload.campus_id) if payload.campus_id else None)
    rows = await fetch_scoped_export_rows(
        db,
        spec,
        campus_id=str(eff_cid) if eff_cid else None,
        allowed_campus_ids=[str(c) for c in allowed_cids] if allowed_cids is not None else None,
        academic_year_id=payload.academic_year_id,
        grade_id=payload.grade_id,
        section_id=payload.section_id,
        ids=payload.ids or None,
    )

    eff_locale = payload.locale or getattr(request.state, "locale", "ar")
    is_ar = eff_locale == "ar"
    fmt = payload.format.upper()

    if fmt == "CSV":
        csv_bytes = build_export_csv_bom(spec, rows, locale=eff_locale)
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{tenant.slug}_{spec.module_key}_export.csv"',
                "X-Export-Row-Count": str(len(rows)),
            },
        )

    if fmt == "XLSX":
        branding = await load_tenant_pdf_branding(
            db,
            tenant,
            campus_id=str(eff_cid) if eff_cid else payload.campus_id,
            academic_year_id=payload.academic_year_id,
            section_id=payload.section_id,
        )
        xlsx_bytes = build_styled_export_xlsx(spec, rows, branding=branding, locale=eff_locale)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{tenant.slug}_{spec.module_key}_export.xlsx"',
                "X-Export-Row-Count": str(len(rows)),
            },
        )

    # Tenant-Branded WeasyPrint PDF with cryptographic QR verification
    pdf_cols = [c.label_ar if is_ar else c.label_en for c in spec.columns[:10]]
    pdf_keys = [c.key for c in spec.columns[:10]]
    pdf_rows = [[row.get(k, "") for k in pdf_keys] for row in rows[:500]]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type=f"EXPORT_{spec.module_key.upper()}"[:60],
        title_en=f"{spec.title_en} — Official Export",
        title_ar=f"{spec.title_ar} — تقرير وتصدير رسمي",
        locale=eff_locale,
        branding_scope="tenant",
        issued_to=user.full_name_ar if is_ar else user.full_name_en,
        document_no=f"EXP-{spec.module_key[:8].upper()}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}",
        campus_id=str(eff_cid) if eff_cid else payload.campus_id,
        academic_year_id=payload.academic_year_id,
        section_id=payload.section_id,
        summary_cards=[
            {"label": "الوحدة" if is_ar else "Module", "value": spec.title_ar if is_ar else spec.title_en},
            {"label": "عدد السجلات" if is_ar else "Total Records", "value": str(len(rows))},
        ],
        table_columns=pdf_cols,
        table_rows=pdf_rows,
        landscape=len(pdf_cols) > 6,
        include_signatures=True,
        show_accountant_signature=spec.module_key in {
            "coa_accounts",
            "journal_entries",
            "fee_structures",
            "student_tuition_assignments",
            "vendors",
            "budget_lines",
            "fixed_assets",
        },
        record_verification=True,
        created_by=user.user_id,
        metadata={"module_key": spec.module_key, "row_count": len(rows)},
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{tenant.slug}_{spec.module_key}_export.pdf"',
            "X-Export-Row-Count": str(len(rows)),
            "X-Document-Verification-Token": rendered.verification_token or "",
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )
