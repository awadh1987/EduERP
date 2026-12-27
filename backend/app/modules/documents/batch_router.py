"""Phase B: Batch Operations & Multi-Document Tenant/Platform-Branded PDF & ZIP Pack Engine.

Mounted at `/api/v1/documents/batch/`:
  - POST /print-students                 -> ID_CARDS | ENROLLMENT_CERTIFICATES | SECTION_ROSTER (merged_pdf | zip)
  - POST /print-report-cards             -> Tenant-Branded Report Cards per Section/Grade/Students (merged_pdf | zip)
  - POST /print-attendance-sheet         -> Section-scoped Attendance Sheet (pdf | xlsx)
  - POST /print-tuition-statements       -> TUITION_STATEMENTS | RECEIPTS PDF pack (merged_pdf | zip)
  - POST /print-payslips                 -> PAYSLIPS | STAFF_ID_CARDS PDF pack (merged_pdf | zip)
  - POST /print-operations               -> LIBRARY_CATALOG | TRANSPORT_MANIFESTS | INVENTORY_SHEETS (merged_pdf | zip)
  - POST /super-admin/print-saas-invoices -> Platform-Branded SaaS Invoices PDF pack (merged_pdf | zip, ZERO tenant branding)
"""
from __future__ import annotations

import html
import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import ControlSessionLocal, TenantContext, get_tenant_db, resolve_tenant
from app.modules.academics.router import _compute_student_term_report_data
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.documents.bulk_router import sanitize_cell_value
from app.modules.documents.pdf_engine import (
    load_tenant_pdf_branding,
    render_batch_branded_pdfs,
    render_branded_pdf,
    resolve_confined_media_file_uri,
)
from app.modules.finance.tuition_router import _build_student_statement

batch_documents_router = APIRouter(
    prefix="/api/v1/documents/batch",
    tags=["Batch Branded PDF & ZIP Packs (Phase B)"],
)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def _norm_pdf_zip_format(raw: str) -> Literal["PDF", "ZIP"]:
    val = (raw or "merged_pdf").strip().lower()
    if val in {"zip", "archive"}:
        return "ZIP"
    if val in {"merged_pdf", "pdf", "merged"}:
        return "PDF"
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Unsupported output_format '{raw}'. Allowed: 'merged_pdf' or 'zip'.",
    )


def _norm_locale(raw: str | None, request: Request | None = None, default: str = "ar") -> str:
    if raw and raw.strip().lower() in {"ar", "en"}:
        return raw.strip().lower()
    if request is not None:
        st_loc = getattr(request.state, "locale", None)
        if st_loc in {"ar", "en"}:
            return st_loc
    return "en" if (default or "ar").lower().startswith("en") else "ar"


def _batch_response(result, *, branding_scope: str) -> Response:
    tokens = [
        str(m["verification_token"])
        for m in result.manifest
        if m.get("verification_token")
    ]
    return Response(
        content=result.content_bytes,
        media_type=result.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "X-Document-Count": str(result.document_count),
            "X-Batch-SHA256": result.sha256_hash,
            "X-Branding-Scope": branding_scope,
            "X-Verification-Tokens": ",".join(tokens[:20]),
        },
    )


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val))


async def _query_scoped_students(
    db: AsyncSession,
    current_user: AuthenticatedUser,
    *,
    student_ids: list[UUID] | None = None,
    campus_id: UUID | None = None,
    grade_id: UUID | None = None,
    section_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)

    where: list[str] = ["1=1"]
    params: dict[str, Any] = {"lim": limit}

    if student_ids:
        where.append("s.id = ANY(CAST(:sids AS uuid[]))")
        params["sids"] = [str(x) for x in student_ids]
    if eff_campus is not None:
        where.append("se.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        if not allowed_campuses:
            return []
        where.append("se.campus_id = ANY(CAST(:acids AS uuid[]))")
        params["acids"] = [str(c) for c in allowed_campuses]
    if grade_id is not None:
        where.append("se.program_grade_id = CAST(:gid AS uuid)")
        params["gid"] = str(grade_id)
    if section_id is not None:
        where.append("se.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if academic_year_id is not None:
        where.append("se.academic_year_id = CAST(:yid AS uuid)")
        params["yid"] = str(academic_year_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.admission_no, s.national_id,
                       s.full_name_en, s.full_name_ar, s.date_of_birth::text AS date_of_birth,
                       s.gender, s.status, s.qr_badge_token, s.photo_url,
                       s.blood_group, s.nationality,
                       se.campus_id::text AS campus_id,
                       c.code AS campus_code, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       se.academic_year_id::text AS academic_year_id,
                       ay.code AS academic_year_code, ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar,
                       se.program_grade_id::text AS grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       se.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       COALESCE(se.roll_number, '') AS roll_number,
                       COALESCE(se.enrollment_status, 'ENROLLED') AS enrollment_status,
                       g.full_name_en AS guardian_name_en, g.full_name_ar AS guardian_name_ar,
                       g.phone_primary AS guardian_phone
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT se1.*
                    FROM student_enrollments se1
                    WHERE se1.student_id = s.id
                    ORDER BY se1.enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                LEFT JOIN campuses c ON c.id = se.campus_id
                LEFT JOIN academic_years ay ON ay.id = se.academic_year_id
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN sections sec ON sec.id = se.section_id
                LEFT JOIN LATERAL (
                    SELECT g1.full_name_en, g1.full_name_ar, g1.phone_primary
                    FROM student_guardians sg1
                    JOIN guardians g1 ON g1.id = sg1.guardian_id
                    WHERE sg1.student_id = s.id
                    ORDER BY sg1.is_financial_sponsor DESC
                    LIMIT 1
                ) g ON TRUE
                WHERE {' AND '.join(where)}
                ORDER BY COALESCE(pg.code, ''), COALESCE(sec.name_en, ''), COALESCE(se.roll_number, ''), s.full_name_en ASC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    results = [dict(r) for r in rows]
    # Strict campus ABAC check when explicit student_ids were passed
    if student_ids and not current_user.has_all_campus_access:
        if len(results) < len(set(str(x) for x in student_ids)):
            # Verify whether omitted students belong to a forbidden campus
            unscoped = (
                await db.execute(
                    text(
                        """
                        SELECT s.id::text AS sid, se.campus_id::text AS cid
                        FROM students s
                        LEFT JOIN LATERAL (
                            SELECT campus_id FROM student_enrollments
                            WHERE student_id = s.id ORDER BY enrolled_at DESC LIMIT 1
                        ) se ON TRUE
                        WHERE s.id = ANY(CAST(:sids AS uuid[]))
                        """
                    ),
                    {"sids": [str(x) for x in student_ids]},
                )
            ).mappings().all()
            for urow in unscoped:
                if urow["cid"]:
                    assert_campus_access(current_user, urow["cid"])
    return results


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class BatchPrintStudentsRequest(BaseModel):
    doc_kind: Literal["ID_CARDS", "ENROLLMENT_CERTIFICATES", "SECTION_ROSTER"] = "ID_CARDS"
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    student_ids: list[UUID] | None = Field(default=None, max_length=300)
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    section_id: UUID | None = None
    academic_year_id: UUID | None = None
    locale: Literal["ar", "en"] | None = None


class BatchPrintReportCardsRequest(BaseModel):
    term_id: UUID | None = None
    student_ids: list[UUID] | None = Field(default=None, max_length=300)
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    section_id: UUID | None = None
    academic_year_id: UUID | None = None
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    locale: Literal["ar", "en"] | None = None


class BatchPrintAttendanceSheetRequest(BaseModel):
    section_id: UUID | None = None
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    attendance_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    output_format: Literal["pdf", "xlsx", "PDF", "XLSX"] = "pdf"
    locale: Literal["ar", "en"] | None = None


class BatchPrintTuitionStatementsRequest(BaseModel):
    doc_kind: Literal["TUITION_STATEMENTS", "RECEIPTS"] = "TUITION_STATEMENTS"
    student_ids: list[UUID] | None = Field(default=None, max_length=300)
    receipt_ids: list[UUID] | None = Field(default=None, max_length=300)
    campus_id: UUID | None = None
    grade_id: UUID | None = None
    section_id: UUID | None = None
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    locale: Literal["ar", "en"] | None = None


class BatchPrintPayslipsRequest(BaseModel):
    doc_kind: Literal["PAYSLIPS", "STAFF_ID_CARDS"] = "PAYSLIPS"
    payroll_run_id: UUID | None = None
    staff_ids: list[UUID] | None = Field(default=None, max_length=300)
    campus_id: UUID | None = None
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    locale: Literal["ar", "en"] | None = None


class BatchPrintOperationsRequest(BaseModel):
    doc_kind: Literal["LIBRARY_CATALOG", "TRANSPORT_MANIFESTS", "INVENTORY_SHEETS"]
    item_ids: list[UUID] | None = Field(default=None, max_length=300)
    route_ids: list[UUID] | None = Field(default=None, max_length=100)
    collection_id: UUID | None = None
    campus_id: UUID | None = None
    category: str | None = Field(default=None, max_length=60)
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    locale: Literal["ar", "en"] | None = None


class BatchPrintSaasInvoicesRequest(BaseModel):
    invoice_ids: list[UUID] | None = Field(default=None, max_length=300)
    tenant_id: UUID | None = None
    status: str | None = None
    output_format: Literal["merged_pdf", "zip", "pdf", "PDF", "ZIP"] = "merged_pdf"
    locale: Literal["ar", "en"] | None = None


# ------------------------------------------------------------------
# 1. Batch Student Documents (ID Cards, Enrollment Certs, Section Rosters)
# ------------------------------------------------------------------
@batch_documents_router.post("/print-students")
async def batch_print_students(
    payload: BatchPrintStudentsRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"

    students = await _query_scoped_students(
        db,
        current_user,
        student_ids=payload.student_ids,
        campus_id=payload.campus_id,
        grade_id=payload.grade_id,
        section_id=payload.section_id,
        academic_year_id=payload.academic_year_id,
    )
    if not students:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No students matched the requested batch scope.",
        )

    eff_campus_id = str(payload.campus_id) if payload.campus_id else students[0].get("campus_id")
    eff_year_id = str(payload.academic_year_id) if payload.academic_year_id else students[0].get("academic_year_id")
    eff_sec_id = str(payload.section_id) if payload.section_id else students[0].get("section_id")

    items: list[dict[str, Any]] = []

    if payload.doc_kind == "ID_CARDS":
        for st in students:
            photo_uri = resolve_confined_media_file_uri(st.get("photo_url"), scope_slug=tenant.slug)
            avatar_html = (
                f'<img src="{_esc(photo_uri)}" style="width:92px;height:110px;object-fit:cover;border-radius:10px;border:2px solid #cbd5e1;" />'
                if photo_uri
                else '<div style="width:92px;height:110px;border-radius:10px;border:2px dashed #cbd5e1;display:flex;align-items:center;justify-content:center;font-size:11px;color:#64748b;background:#f8fafc;">ID PHOTO</div>'
            )
            st_name = st["full_name_ar"] if is_ar else st["full_name_en"]
            grade_lbl = (st["grade_name_ar"] if is_ar else st["grade_name_en"]) or "—"
            sec_lbl = (st["section_name_ar"] if is_ar else st["section_name_en"]) or "—"
            campus_lbl = (st["campus_name_ar"] if is_ar else st["campus_name_en"]) or "—"
            body_html = f"""
            <div style="border:2px solid #1e3a8a;border-radius:14px;padding:18px;background:linear-gradient(135deg,#ffffff 0%,#f8fafc 100%);margin-top:8px;">
              <div style="display:flex;gap:18px;align-items:center;">
                <div>{avatar_html}</div>
                <div style="flex:1;">
                  <div style="font-size:16px;font-weight:800;color:#0f172a;margin-bottom:4px;">{_esc(st_name)}</div>
                  <div style="font-size:12px;color:#475569;margin-bottom:8px;">{_esc(st['full_name_en'])} · {_esc(st['full_name_ar'])}</div>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px 14px;font-size:11px;">
                    <div><strong>{'الرقم الأكاديمي' if is_ar else 'Admission No'}:</strong> {_esc(st['admission_no'])}</div>
                    <div><strong>{'الصف / الشعبة' if is_ar else 'Grade / Section'}:</strong> {_esc(grade_lbl)} — {_esc(sec_lbl)}</div>
                    <div><strong>{'الفرع' if is_ar else 'Campus'}:</strong> {_esc(campus_lbl)}</div>
                    <div><strong>{'فصيلة الدم' if is_ar else 'Blood Group'}:</strong> {_esc(st.get('blood_group') or '—')}</div>
                    <div><strong>{'ولي الأمر' if is_ar else 'Guardian'}:</strong> {_esc((st['guardian_name_ar'] if is_ar else st['guardian_name_en']) or '—')}</div>
                    <div><strong>{'هاتف الطوارئ' if is_ar else 'Emergency Phone'}:</strong> {_esc(st.get('guardian_phone') or '—')}</div>
                  </div>
                </div>
              </div>
              <div style="margin-top:12px;padding-top:8px;border-top:1px dashed #cbd5e1;font-size:10px;color:#475569;display:flex;justify-content:space-between;">
                <span>{'رمز البطاقة' if is_ar else 'Badge Token'}: {_esc(st.get('qr_badge_token') or st['admission_no'])}</span>
                <span>{'العام الدراسي' if is_ar else 'Academic Year'}: {_esc(st.get('academic_year_code') or '—')}</span>
              </div>
            </div>
            """
            items.append(
                {
                    "doc_type": "STUDENT_ID_CARD",
                    "title_en": "Official Student Identity Card",
                    "title_ar": "بطاقة هوية الطالب الرسمية",
                    "subtitle_en": f"{st.get('grade_name_en') or ''} · {st.get('section_name_en') or ''}".strip(" ·"),
                    "subtitle_ar": f"{st.get('grade_name_ar') or ''} · {st.get('section_name_ar') or ''}".strip(" ·"),
                    "issued_to": st_name,
                    "document_no": f"ID-{st['admission_no']}",
                    "entity_id": st["id"],
                    "campus_id": st.get("campus_id"),
                    "academic_year_id": st.get("academic_year_id"),
                    "section_id": st.get("section_id"),
                    "body_html": body_html,
                    "include_signatures": True,
                    "show_accountant_signature": False,
                    "metadata": {"admission_no": st["admission_no"], "doc_kind": "ID_CARDS"},
                }
            )
    elif payload.doc_kind == "ENROLLMENT_CERTIFICATES":
        today_str = date.today().isoformat()
        for st in students:
            st_name = st["full_name_ar"] if is_ar else st["full_name_en"]
            grade_lbl = (st["grade_name_ar"] if is_ar else st["grade_name_en"]) or "—"
            sec_lbl = (st["section_name_ar"] if is_ar else st["section_name_en"]) or "—"
            ay_lbl = (st["academic_year_ar"] if is_ar else st["academic_year_en"]) or st.get("academic_year_code") or "—"
            campus_lbl = (st["campus_name_ar"] if is_ar else st["campus_name_en"]) or "—"
            if is_ar:
                cert_html = f"""
                <div style="border:1px solid #cbd5e1;border-radius:12px;padding:18px;background:#ffffff;line-height:1.9;font-size:12.5px;">
                  <p style="font-weight:700;font-size:14px;color:#0f172a;margin-top:0;">إفادة قيد وانتظام دراسي</p>
                  <p>تشهد إدارة المدرسة بأن الطالب/ة <strong>{_esc(st['full_name_ar'])}</strong>
                  (الرقم الأكاديمي: <strong>{_esc(st['admission_no'])}</strong>)
                  مقيد/ة ومنتظم/ة في الدراسة للعام الدراسي <strong>{_esc(ay_lbl)}</strong>
                  في <strong>{_esc(grade_lbl)}</strong> — الشعبة <strong>{_esc(sec_lbl)}</strong>
                  بفرع <strong>{_esc(campus_lbl)}</strong>، وحالته/ا الدراسية الحالية: <strong>{_esc(st['enrollment_status'])}</strong>.</p>
                  <p>أُصدرت هذه الإفادة بناءً على طلب ولي الأمر لتقديمها لمن يهمه الأمر دون أدنى مسؤولية مالية على المدرسة.</p>
                  <p style="font-size:11px;color:#475569;margin-bottom:0;">تاريخ الإصدار: {_esc(today_str)}</p>
                </div>
                """
            else:
                cert_html = f"""
                <div style="border:1px solid #cbd5e1;border-radius:12px;padding:18px;background:#ffffff;line-height:1.8;font-size:12.5px;">
                  <p style="font-weight:700;font-size:14px;color:#0f172a;margin-top:0;">TO WHOM IT MAY CONCERN</p>
                  <p>This is to certify that <strong>{_esc(st['full_name_en'])}</strong>
                  (Admission No: <strong>{_esc(st['admission_no'])}</strong>) is officially enrolled
                  for the Academic Year <strong>{_esc(ay_lbl)}</strong> in
                  <strong>{_esc(grade_lbl)}</strong> — Section <strong>{_esc(sec_lbl)}</strong>
                  at <strong>{_esc(campus_lbl)}</strong>, with current status <strong>{_esc(st['enrollment_status'])}</strong>.</p>
                  <p>This certificate is issued upon request for official verification purposes.</p>
                  <p style="font-size:11px;color:#475569;margin-bottom:0;">Date of Issue: {_esc(today_str)}</p>
                </div>
                """
            items.append(
                {
                    "doc_type": "ENROLLMENT_CERTIFICATE",
                    "title_en": "Official Certificate of Enrollment",
                    "title_ar": "شهادة قيد وانتظام طالب",
                    "issued_to": st_name,
                    "document_no": f"ENR-{st['admission_no']}",
                    "entity_id": st["id"],
                    "campus_id": st.get("campus_id"),
                    "academic_year_id": st.get("academic_year_id"),
                    "section_id": st.get("section_id"),
                    "key_values": [
                        ("الرقم الأكاديمي" if is_ar else "Admission No", st["admission_no"]),
                        ("الهوية الوطنية" if is_ar else "National ID", st.get("national_id") or "—"),
                        ("تاريخ الميلاد" if is_ar else "Date of Birth", st.get("date_of_birth") or "—"),
                        ("الصف / الشعبة" if is_ar else "Grade / Section", f"{grade_lbl} / {sec_lbl}"),
                    ],
                    "body_html": cert_html,
                    "include_signatures": True,
                    "show_accountant_signature": False,
                    "metadata": {"admission_no": st["admission_no"], "doc_kind": "ENROLLMENT_CERTIFICATES"},
                }
            )
    else:  # SECTION_ROSTER (grouped per section so each section gets its own branded roster page/file)
        groups: dict[str, list[dict[str, Any]]] = {}
        for st in students:
            gkey = st.get("section_id") or st.get("grade_id") or "ALL"
            groups.setdefault(gkey, []).append(st)

        is_uni_batch = str(tenant.institution_type or "").upper() in {"COLLEGE_UNIVERSITY", "COLLEGE"}
        is_inst_batch = str(tenant.institution_type or "").upper() == "TRAINING_INSTITUTE"
        for gkey, grp in groups.items():
            first = grp[0]
            grade_en = first.get("grade_name_en") or (
                "All Programs" if is_uni_batch else "All Courses" if is_inst_batch else "All Grades"
            )
            grade_ar = first.get("grade_name_ar") or (
                "جميع التخصصات والبرامج" if is_uni_batch else "جميع الدورات" if is_inst_batch else "جميع الصفوف"
            )
            sec_en = first.get("section_name_en") or "Unassigned"
            sec_ar = first.get("section_name_ar") or "غير موزع"
            cols = (
                ["#", "الرقم الأكاديمي", "رقم الجلوس", "اسم الطالب", "الجنس", "ولي الأمر", "الهاتف", "الحالة"]
                if is_ar
                else ["#", "Admission No", "Roll", "Student Name", "Gender", "Guardian", "Phone", "Status"]
            )
            trows = [
                [
                    str(idx),
                    s["admission_no"],
                    s.get("roll_number") or "—",
                    s["full_name_ar"] if is_ar else s["full_name_en"],
                    s["gender"],
                    (s["guardian_name_ar"] if is_ar else s["guardian_name_en"]) or "—",
                    s.get("guardian_phone") or "—",
                    s["status"],
                ]
                for idx, s in enumerate(grp, start=1)
            ]
            items.append(
                {
                    "doc_type": "SECTION_ROSTER",
                    "title_en": f"Section Student Roster — {grade_en} ({sec_en})",
                    "title_ar": f"كشف طلاب الشعبة — {grade_ar} ({sec_ar})",
                    "issued_to": f"{grade_ar} - {sec_ar}" if is_ar else f"{grade_en} - {sec_en}",
                    "document_no": f"ROSTER-{first.get('grade_code') or 'ALL'}-{sec_en}",
                    "entity_id": first.get("section_id"),
                    "campus_id": first.get("campus_id"),
                    "academic_year_id": first.get("academic_year_id"),
                    "section_id": first.get("section_id"),
                    "summary_cards": [
                        {"label": "إجمالي الطلاب" if is_ar else "Total Students", "value": str(len(grp))},
                        {"label": "ذكور" if is_ar else "Male", "value": str(sum(1 for x in grp if x["gender"] == "MALE"))},
                        {"label": "إناث" if is_ar else "Female", "value": str(sum(1 for x in grp if x["gender"] == "FEMALE"))},
                    ],
                    "table_columns": cols,
                    "table_rows": trows,
                    "include_signatures": True,
                    "show_accountant_signature": False,
                    "metadata": {"section_id": first.get("section_id"), "student_count": len(grp)},
                }
            )

    result = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="tenant",
        campus_id=eff_campus_id,
        academic_year_id=eff_year_id,
        section_id=eff_sec_id,
        batch_name=f"students_{payload.doc_kind.lower()}",
        landscape=(payload.doc_kind == "SECTION_ROSTER"),
        created_by=current_user.user_id,
    )
    return _batch_response(result, branding_scope="tenant")


# ------------------------------------------------------------------
# 2. Batch Report Cards (Tenant-Branded Multi-Page PDF or ZIP)
# ------------------------------------------------------------------
@batch_documents_router.post("/print-report-cards")
async def batch_print_report_cards(
    payload: BatchPrintReportCardsRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.reports.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"

    term_id_str = str(payload.term_id) if payload.term_id else None
    if not term_id_str:
        trow = (
            await db.execute(
                text(
                    """
                    SELECT t.id::text
                    FROM academic_terms t
                    JOIN academic_years ay ON ay.id = t.academic_year_id
                    ORDER BY ay.is_current DESC, t.end_date DESC
                    LIMIT 1
                    """
                )
            )
        ).scalar_one_or_none()
        if not trow:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No academic term found to generate report cards.",
            )
        term_id_str = str(trow)

    students = await _query_scoped_students(
        db,
        current_user,
        student_ids=payload.student_ids,
        campus_id=payload.campus_id,
        grade_id=payload.grade_id,
        section_id=payload.section_id,
        academic_year_id=payload.academic_year_id,
    )
    if not students:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No students matched the report card batch scope.",
        )

    reports_with_students: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for st in students:
        report = await _compute_student_term_report_data(db, student_id=st["id"], term_id=term_id_str)
        reports_with_students.append((st, report))

    # Compute class rank across the batch scope (standard competition rank)
    sorted_pcts = sorted(
        [float(rep["summary"]["overall_percentage"]) for _, rep in reports_with_students],
        reverse=True,
    )
    rank_lookup: dict[float, int] = {}
    for idx_r, pct_val in enumerate(sorted_pcts, start=1):
        rank_lookup.setdefault(pct_val, idx_r)

    items: list[dict[str, Any]] = []
    for st, report in reports_with_students:
        st_name = st["full_name_ar"] if is_ar else st["full_name_en"]
        term_name = report["term"]["name_ar"] if is_ar else report["term"]["name_en"]
        ay_name = report["term"]["academic_year_ar"] if is_ar else report["term"]["academic_year_en"]
        summ = report["summary"]
        class_rank = rank_lookup.get(float(summ["overall_percentage"]), 1)

        cols = (
            ["الرمز", "المادة الدراسية", "الساعات", "الدرجة", "العظمى", "النسبة %", "التقدير", "المعدل"]
            if is_ar
            else ["Code", "Subject", "Credits", "Obtained", "Max", "%", "Grade", "GPA"]
        )
        trows = [
            [
                sub["subject_code"],
                sub["subject_name_ar"] if is_ar else sub["subject_name_en"],
                f"{sub['credit_hours']:.1f}",
                f"{sub['marks_obtained']:.2f}",
                f"{sub['max_marks']:.2f}",
                f"{sub['percentage']:.1f}%",
                sub["grade_letter"],
                f"{sub['gpa_points']:.2f}",
            ]
            for sub in report["subjects"]
        ]
        if not trows:
            trows = [
                [
                    "—",
                    "لا توجد درجات مرصودة لهذا الفصل حتى الآن" if is_ar else "No exam marks recorded for this term yet",
                    "—",
                    "0",
                    "0",
                    "0%",
                    "—",
                    "0.00",
                ]
            ]

        items.append(
            {
                "doc_type": "REPORT_CARD",
                "title_en": "Official Academic Report Card",
                "title_ar": "كشف الدرجات الفصلي الرسمي",
                "subtitle_en": f"{term_name} · {ay_name}",
                "subtitle_ar": f"{term_name} · {ay_name}",
                "issued_to": st_name,
                "document_no": f"RC-{st['admission_no']}",
                "entity_id": st["id"],
                "campus_id": st.get("campus_id"),
                "academic_year_id": st.get("academic_year_id"),
                "section_id": st.get("section_id"),
                "key_values": [
                    ("الرقم الأكاديمي" if is_ar else "Admission No", st["admission_no"]),
                    ("الصف" if is_ar else "Grade", (st["grade_name_ar"] if is_ar else st["grade_name_en"]) or "—"),
                    ("الشعبة / رقم الجلوس" if is_ar else "Section / Roll", f"{(st['section_name_ar'] if is_ar else st['section_name_en']) or '—'} / {st.get('roll_number') or '—'}"),
                    ("الترتيب على الشعبة" if is_ar else "Class Rank", f"#{class_rank} / {len(reports_with_students)}"),
                ],
                "summary_cards": [
                    {"label": "النسبة الإجمالية" if is_ar else "Overall %", "value": f"{summ['overall_percentage']:.1f}%"},
                    {"label": "المعدل الفصلي" if is_ar else "Term GPA", "value": f"{summ['term_gpa']:.2f}"},
                    {"label": "التقدير العام" if is_ar else "Overall Grade", "value": str(summ["overall_grade_letter"])},
                    {"label": "الترتيب" if is_ar else "Class Rank", "value": f"#{class_rank}"},
                ],
                "table_columns": cols,
                "table_rows": trows,
                "include_signatures": True,
                "show_accountant_signature": False,
                "metadata": {"term_id": term_id_str, "admission_no": st["admission_no"], "class_rank": class_rank},
            }
        )

    result = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="tenant",
        campus_id=str(payload.campus_id) if payload.campus_id else students[0].get("campus_id"),
        academic_year_id=str(payload.academic_year_id) if payload.academic_year_id else students[0].get("academic_year_id"),
        section_id=str(payload.section_id) if payload.section_id else students[0].get("section_id"),
        batch_name="report_cards_pack",
        created_by=current_user.user_id,
    )
    return _batch_response(result, branding_scope="tenant")


# ------------------------------------------------------------------
# 3. Section-Scoped Attendance Sheet (PDF or XLSX)
# ------------------------------------------------------------------
@batch_documents_router.post("/print-attendance-sheet")
async def batch_print_attendance_sheet(
    payload: BatchPrintAttendanceSheetRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"
    out_fmt = payload.output_format.strip().upper()
    target_date = payload.attendance_date or date.today()
    start_d = payload.start_date or target_date
    end_d = payload.end_date or target_date

    students = await _query_scoped_students(
        db,
        current_user,
        campus_id=payload.campus_id,
        grade_id=payload.grade_id,
        section_id=payload.section_id,
    )
    if not students:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No students found in the specified attendance sheet scope.",
        )

    sids = [s["id"] for s in students]
    att_rows = (
        await db.execute(
            text(
                """
                SELECT student_id::text AS student_id,
                       attendance_date::text AS attendance_date,
                       status, check_in_method
                FROM student_attendance
                WHERE student_id = ANY(CAST(:sids AS uuid[]))
                  AND attendance_date BETWEEN :sd AND :ed
                ORDER BY attendance_date DESC
                """
            ),
            {"sids": sids, "sd": start_d, "ed": end_d},
        )
    ).mappings().all()

    att_by_student: dict[str, dict[str, int | str]] = {}
    for ar in att_rows:
        sid = ar["student_id"]
        st_rec = att_by_student.setdefault(
            sid, {"PRESENT": 0, "ABSENT": 0, "LATE": 0, "EXCUSED": 0, "latest": ar["status"], "method": ar["check_in_method"]}
        )
        if ar["status"] in ("PRESENT", "ABSENT", "LATE", "EXCUSED"):
            st_rec[ar["status"]] = int(st_rec[ar["status"]]) + 1

    eff_campus_id = str(payload.campus_id) if payload.campus_id else students[0].get("campus_id")
    eff_sec_id = str(payload.section_id) if payload.section_id else students[0].get("section_id")
    date_label = str(start_d) if start_d == end_d else f"{start_d} -> {end_d}"

    cols = (
        ["#", "الرقم الأكاديمي", "اسم الطالب", "الصف / الشعبة", "حاضر", "غائب", "متأخر", "بعذر", "آخر حالة", "توقيع المعلم"]
        if is_ar
        else ["#", "Admission No", "Student Name", "Grade / Section", "Present", "Absent", "Late", "Excused", "Latest Status", "Notes / Sign"]
    )
    trows: list[list[str]] = []
    tot_p = tot_a = tot_l = tot_e = 0
    for idx, st in enumerate(students, start=1):
        rec = att_by_student.get(st["id"], {})
        p = int(rec.get("PRESENT", 0))
        a = int(rec.get("ABSENT", 0))
        l_cnt = int(rec.get("LATE", 0))
        e = int(rec.get("EXCUSED", 0))
        tot_p += p
        tot_a += a
        tot_l += l_cnt
        tot_e += e
        grade_sec = f"{(st['grade_name_ar'] if is_ar else st['grade_name_en']) or '—'} / {(st['section_name_ar'] if is_ar else st['section_name_en']) or '—'}"
        trows.append(
            [
                str(idx),
                st["admission_no"],
                st["full_name_ar"] if is_ar else st["full_name_en"],
                grade_sec,
                str(p),
                str(a),
                str(l_cnt),
                str(e),
                str(rec.get("latest") or ("—" if start_d == end_d else "N/A")),
                "",
            ]
        )

    if out_fmt == "XLSX":
        branding = await load_tenant_pdf_branding(
            db, tenant, campus_id=eff_campus_id, section_id=eff_sec_id
        )
        wb = Workbook()
        ws = wb.active
        ws.title = "Attendance"
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols))
        ws.cell(
            row=1,
            column=1,
            value=sanitize_cell_value(
                f"{branding.get('brand_name_ar') or tenant.slug} | {branding.get('brand_name_en') or tenant.slug} — Attendance Sheet ({date_label})"
            ),
        ).font = Font(bold=True, size=12, color="1E3A8A")
        hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        hdr_font = Font(bold=True, color="FFFFFF", size=10)
        thin = Side(border_style="thin", color="CBD5E1")
        bdr = Border(left=thin, right=thin, top=thin, bottom=thin)
        for c_idx, cname in enumerate(cols, start=1):
            cell = ws.cell(row=3, column=c_idx, value=sanitize_cell_value(cname))
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = bdr
            ws.column_dimensions[get_column_letter(c_idx)].width = 20
        for r_idx, row_vals in enumerate(trows, start=4):
            for c_idx, val in enumerate(row_vals, start=1):
                cell = ws.cell(row=r_idx, column=c_idx, value=sanitize_cell_value(val))
                cell.border = bdr
        ws.freeze_panes = "A4"
        buf = io.BytesIO()
        wb.save(buf)
        xlsx_bytes = buf.getvalue()
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{tenant.slug}_attendance_{start_d}.xlsx"',
                "X-Document-Count": str(len(trows)),
                "X-Branding-Scope": "tenant",
            },
        )

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="ATTENDANCE_SHEET",
        title_en=f"Attendance Sheet ({date_label})",
        title_ar=f"كشف الحضور والغياب ({date_label})",
        locale=locale,
        branding_scope="tenant",
        document_no=f"ATT-{start_d.strftime('%Y%m%d')}",
        campus_id=eff_campus_id,
        section_id=eff_sec_id,
        summary_cards=[
            {"label": "الطلاب" if is_ar else "Students", "value": str(len(students))},
            {"label": "حضور" if is_ar else "Present", "value": str(tot_p)},
            {"label": "غياب" if is_ar else "Absent", "value": str(tot_a)},
            {"label": "تأخر / عذر" if is_ar else "Late / Excused", "value": f"{tot_l} / {tot_e}"},
        ],
        table_columns=cols,
        table_rows=trows,
        landscape=True,
        include_signatures=True,
        show_accountant_signature=False,
        created_by=current_user.user_id,
        metadata={"start_date": str(start_d), "end_date": str(end_d), "student_count": len(students)},
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Document-Count": "1",
            "X-Batch-SHA256": rendered.sha256_hash,
            "X-Branding-Scope": "tenant",
            "X-Verification-Tokens": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 4. Batch Tuition Statements & Payment Receipts PDF Packs
# ------------------------------------------------------------------
@batch_documents_router.post("/print-tuition-statements")
async def batch_print_tuition_statements(
    payload: BatchPrintTuitionStatementsRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"
    currency = (tenant.currency_code or "YER").upper()

    items: list[dict[str, Any]] = []
    eff_campus_id = str(payload.campus_id) if payload.campus_id else None
    eff_sec_id = str(payload.section_id) if payload.section_id else None

    if payload.doc_kind == "RECEIPTS":
        eff_campus, allowed_campuses = resolve_campus_scope(current_user, payload.campus_id)
        where = ["1=1"]
        params: dict[str, Any] = {}
        if payload.receipt_ids:
            where.append("r.id = ANY(CAST(:rids AS uuid[]))")
            params["rids"] = [str(x) for x in payload.receipt_ids]
        if payload.student_ids:
            where.append("r.student_id = ANY(CAST(:sids AS uuid[]))")
            params["sids"] = [str(x) for x in payload.student_ids]
        if eff_campus is not None:
            where.append("inv.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            if not allowed_campuses:
                raise HTTPException(status_code=404, detail="No receipts accessible in campus scope.")
            where.append("inv.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]
        if payload.grade_id is not None:
            where.append("se.program_grade_id = CAST(:gid AS uuid)")
            params["gid"] = str(payload.grade_id)
        if payload.section_id is not None:
            where.append("se.section_id = CAST(:sec_id AS uuid)")
            params["sec_id"] = str(payload.section_id)

        r_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT r.id::text AS id, r.receipt_no, r.amount, r.payment_method,
                           r.external_reference, r.verification_status, r.paid_at,
                           COALESCE(r.currency_code, :cur) AS currency_code,
                           inv.invoice_no, inv.campus_id::text AS campus_id,
                           inv.net_amount AS invoice_net, inv.paid_amount AS invoice_paid,
                           s.id::text AS student_id, s.admission_no, s.full_name_en, s.full_name_ar,
                           se.section_id::text AS section_id
                    FROM payment_receipts r
                    JOIN student_invoices inv ON inv.id = r.invoice_id
                    JOIN students s ON s.id = r.student_id
                    LEFT JOIN LATERAL (
                        SELECT program_grade_id, section_id FROM student_enrollments
                        WHERE student_id = s.id ORDER BY enrolled_at DESC LIMIT 1
                    ) se ON TRUE
                    WHERE {' AND '.join(where)}
                    ORDER BY r.paid_at DESC
                    LIMIT 300
                    """
                ),
                {**params, "cur": currency},
            )
        ).mappings().all()

        if not r_rows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No payment receipts matched the requested scope.",
            )
        if not eff_campus_id:
            eff_campus_id = r_rows[0]["campus_id"]

        for rc in r_rows:
            st_name = rc["full_name_ar"] if is_ar else rc["full_name_en"]
            paid_date = rc["paid_at"].strftime("%Y-%m-%d %H:%M") if hasattr(rc["paid_at"], "strftime") else str(rc["paid_at"] or "")
            rem = max(Decimal("0.00"), Decimal(str(rc["invoice_net"] or 0)) - Decimal(str(rc["invoice_paid"] or 0)))
            items.append(
                {
                    "doc_type": "PAYMENT_RECEIPT",
                    "title_en": "Official Tuition Payment Receipt",
                    "title_ar": "سند قبض رسوم دراسية رسمي",
                    "issued_to": st_name,
                    "document_no": rc["receipt_no"],
                    "entity_id": rc["id"],
                    "campus_id": rc["campus_id"],
                    "section_id": rc["section_id"],
                    "key_values": [
                        ("رقم السند" if is_ar else "Receipt No", rc["receipt_no"]),
                        ("رقم الفاتورة" if is_ar else "Invoice No", rc["invoice_no"]),
                        ("الرقم الأكاديمي" if is_ar else "Admission No", rc["admission_no"]),
                        ("تاريخ التحصيل" if is_ar else "Payment Date", paid_date),
                        ("طريقة الدفع" if is_ar else "Payment Method", rc["payment_method"]),
                        ("المرجع الخارجي" if is_ar else "External Ref", rc["external_reference"] or "—"),
                    ],
                    "summary_cards": [
                        {"label": "المبلغ المستلم" if is_ar else "Amount Received", "value": f"{float(rc['amount']):,.2f} {rc['currency_code']}"},
                        {"label": "إجمالي الفاتورة" if is_ar else "Invoice Total", "value": f"{float(rc['invoice_net']):,.2f} {rc['currency_code']}"},
                        {"label": "المتبقي" if is_ar else "Balance Remaining", "value": f"{float(rem):,.2f} {rc['currency_code']}"},
                        {"label": "حالة التحقق" if is_ar else "Verification", "value": rc["verification_status"]},
                    ],
                    "include_signatures": True,
                    "show_accountant_signature": True,
                    "metadata": {"receipt_no": rc["receipt_no"], "invoice_no": rc["invoice_no"]},
                }
            )
    else:  # TUITION_STATEMENTS
        students = await _query_scoped_students(
            db,
            current_user,
            student_ids=payload.student_ids,
            campus_id=payload.campus_id,
            grade_id=payload.grade_id,
            section_id=payload.section_id,
        )
        if not students:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No students matched the tuition statements batch scope.",
            )
        if not eff_campus_id:
            eff_campus_id = students[0].get("campus_id")

        for st in students:
            stmt = await _build_student_statement(db, UUID(st["id"]), currency)
            st_name = st["full_name_ar"] if is_ar else st["full_name_en"]
            cols = (
                ["التاريخ", "النوع", "المرجع", "البيان", "مدين", "دائن", "الرصيد"]
                if is_ar
                else ["Date", "Type", "Reference", "Description", "Debit", "Credit", "Balance"]
            )
            trows = [
                [
                    e["date"],
                    e["type"],
                    e["ref_no"],
                    e["description_ar"] if is_ar else e["description_en"],
                    f"{e['debit']:,.2f}",
                    f"{e['credit']:,.2f}",
                    f"{e['running_balance']:,.2f}",
                ]
                for e in stmt["entries"]
            ]
            if not trows:
                trows = [["—", "—", "—", "لا توجد حركات مالية مسجلة" if is_ar else "No financial transactions yet", "0.00", "0.00", "0.00"]]

            items.append(
                {
                    "doc_type": "TUITION_STATEMENT",
                    "title_en": "Official Student Tuition Statement",
                    "title_ar": "كشف حساب الرسوم الدراسية للطالب",
                    "issued_to": st_name,
                    "document_no": f"STMT-{st['admission_no']}",
                    "entity_id": st["id"],
                    "campus_id": st.get("campus_id"),
                    "academic_year_id": st.get("academic_year_id"),
                    "section_id": st.get("section_id"),
                    "key_values": [
                        ("الرقم الأكاديمي" if is_ar else "Admission No", st["admission_no"]),
                        ("الصف / الشعبة" if is_ar else "Grade / Section", f"{(st['grade_name_ar'] if is_ar else st['grade_name_en']) or '—'} / {(st['section_name_ar'] if is_ar else st['section_name_en']) or '—'}"),
                        ("ولي الأمر" if is_ar else "Guardian", (st["guardian_name_ar"] if is_ar else st["guardian_name_en"]) or "—"),
                        ("العملة" if is_ar else "Currency", stmt["currency_code"]),
                    ],
                    "summary_cards": [
                        {"label": "إجمالي المفوتر" if is_ar else "Total Invoiced", "value": f"{stmt['total_invoiced']:,.2f} {stmt['currency_code']}"},
                        {"label": "إجمالي المدفوع" if is_ar else "Total Paid", "value": f"{stmt['total_paid']:,.2f} {stmt['currency_code']}"},
                        {"label": "إشعارات دائنة" if is_ar else "Credited", "value": f"{stmt['total_credited']:,.2f} {stmt['currency_code']}"},
                        {"label": "الرصيد المستحق" if is_ar else "Closing Balance", "value": f"{stmt['closing_ar_balance']:,.2f} {stmt['currency_code']}"},
                    ],
                    "table_columns": cols,
                    "table_rows": trows,
                    "include_signatures": True,
                    "show_accountant_signature": True,
                    "metadata": {"admission_no": st["admission_no"], "closing_ar_balance": stmt["closing_ar_balance"]},
                }
            )

    result = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="tenant",
        campus_id=eff_campus_id,
        section_id=eff_sec_id,
        batch_name=f"finance_{payload.doc_kind.lower()}",
        created_by=current_user.user_id,
    )
    return _batch_response(result, branding_scope="tenant")


# ------------------------------------------------------------------
# 5. Batch HR Payslips & Staff ID Cards
# ------------------------------------------------------------------
@batch_documents_router.post("/print-payslips")
async def batch_print_payslips(
    payload: BatchPrintPayslipsRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    req_perm = "hr.payroll.read" if payload.doc_kind == "PAYSLIPS" else "hr.staff.read"
    if not has_permission(current_user.permissions, req_perm):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission: {req_perm}",
        )

    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"
    currency = (tenant.currency_code or "YER").upper()
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, payload.campus_id)

    items: list[dict[str, Any]] = []
    eff_campus_id = str(eff_campus) if eff_campus else None

    if payload.doc_kind == "STAFF_ID_CARDS":
        where = ["sp.is_active = TRUE"]
        params: dict[str, Any] = {}
        if payload.staff_ids:
            where.append("sp.id = ANY(CAST(:sids AS uuid[]))")
            params["sids"] = [str(x) for x in payload.staff_ids]
        if eff_campus is not None:
            where.append("sp.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            if not allowed_campuses:
                raise HTTPException(status_code=404, detail="No staff accessible in campus scope.")
            where.append("sp.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]

        s_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT sp.id::text AS id, sp.campus_id::text AS campus_id,
                           sp.employee_code, sp.designation_en, sp.designation_ar,
                           sp.contract_type, sp.hire_date::text AS hire_date, sp.photo_url,
                           u.full_name_en, u.full_name_ar, u.email, u.phone,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar
                    FROM staff_profiles sp
                    JOIN users u ON u.id = sp.user_id
                    LEFT JOIN campuses c ON c.id = sp.campus_id
                    WHERE {' AND '.join(where)}
                    ORDER BY sp.employee_code ASC
                    LIMIT 300
                    """
                ),
                params,
            )
        ).mappings().all()
        if not s_rows:
            raise HTTPException(status_code=404, detail="No staff records matched the batch scope.")
        if not eff_campus_id:
            eff_campus_id = s_rows[0]["campus_id"]

        for st in s_rows:
            photo_uri = resolve_confined_media_file_uri(st.get("photo_url"), scope_slug=tenant.slug)
            avatar_html = (
                f'<img src="{_esc(photo_uri)}" style="width:92px;height:110px;object-fit:cover;border-radius:10px;border:2px solid #cbd5e1;" />'
                if photo_uri
                else '<div style="width:92px;height:110px;border-radius:10px;border:2px dashed #cbd5e1;display:flex;align-items:center;justify-content:center;font-size:11px;color:#64748b;background:#f8fafc;">STAFF PHOTO</div>'
            )
            st_name = st["full_name_ar"] if is_ar else st["full_name_en"]
            desig = st["designation_ar"] if is_ar else st["designation_en"]
            campus_lbl = (st["campus_name_ar"] if is_ar else st["campus_name_en"]) or "—"
            body_html = f"""
            <div style="border:2px solid #0f766e;border-radius:14px;padding:18px;background:linear-gradient(135deg,#ffffff 0%,#f0fdfa 100%);">
              <div style="display:flex;gap:18px;align-items:center;">
                <div>{avatar_html}</div>
                <div style="flex:1;">
                  <div style="font-size:16px;font-weight:800;color:#0f172a;">{_esc(st_name)}</div>
                  <div style="font-size:12px;font-weight:700;color:#0f766e;margin:2px 0 8px;">{_esc(desig)}</div>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px 14px;font-size:11px;">
                    <div><strong>{'الرقم الوظيفي' if is_ar else 'Employee Code'}:</strong> {_esc(st['employee_code'])}</div>
                    <div><strong>{'نوع العقد' if is_ar else 'Contract'}:</strong> {_esc(st['contract_type'])}</div>
                    <div><strong>{'الفرع' if is_ar else 'Campus'}:</strong> {_esc(campus_lbl)}</div>
                    <div><strong>{'تاريخ التعيين' if is_ar else 'Hire Date'}:</strong> {_esc(st['hire_date'] or '—')}</div>
                    <div><strong>{'البريد' if is_ar else 'Email'}:</strong> {_esc(st['email'] or '—')}</div>
                    <div><strong>{'الهاتف' if is_ar else 'Phone'}:</strong> {_esc(st['phone'] or '—')}</div>
                  </div>
                </div>
              </div>
            </div>
            """
            items.append(
                {
                    "doc_type": "STAFF_ID_CARD",
                    "title_en": "Official Staff Identity Badge",
                    "title_ar": "البطاقة الوظيفية الرسمية",
                    "issued_to": st_name,
                    "document_no": f"SID-{st['employee_code']}",
                    "entity_id": st["id"],
                    "campus_id": st["campus_id"],
                    "body_html": body_html,
                    "include_signatures": True,
                    "show_accountant_signature": False,
                    "metadata": {"employee_code": st["employee_code"]},
                }
            )
    else:  # PAYSLIPS
        run_id_str = str(payload.payroll_run_id) if payload.payroll_run_id else None
        if not run_id_str:
            r_where = ["1=1"]
            r_params: dict[str, Any] = {}
            if eff_campus is not None:
                r_where.append("campus_id = CAST(:cid AS uuid)")
                r_params["cid"] = str(eff_campus)
            elif allowed_campuses is not None:
                if not allowed_campuses:
                    raise HTTPException(status_code=404, detail="No payroll runs accessible in campus scope.")
                r_where.append("campus_id = ANY(CAST(:acids AS uuid[]))")
                r_params["acids"] = [str(c) for c in allowed_campuses]
            run_id_str = (
                await db.execute(
                    text(
                        f"SELECT id::text FROM payroll_runs WHERE {' AND '.join(r_where)} ORDER BY period_month DESC LIMIT 1"
                    ),
                    r_params,
                )
            ).scalar_one_or_none()
            if not run_id_str:
                raise HTTPException(status_code=404, detail="No payroll run found for payslip batch generation.")

        run_row = (
            await db.execute(
                text(
                    "SELECT id::text AS id, campus_id::text AS campus_id, period_month::text AS period_month, status FROM payroll_runs WHERE id = CAST(:rid AS uuid)"
                ),
                {"rid": run_id_str},
            )
        ).mappings().first()
        if not run_row:
            raise HTTPException(status_code=404, detail="Payroll run not found.")
        assert_campus_access(current_user, run_row["campus_id"])
        eff_campus_id = run_row["campus_id"]

        slip_where = ["pi.payroll_run_id = CAST(:rid AS uuid)"]
        slip_params: dict[str, Any] = {"rid": run_id_str}
        if payload.staff_ids:
            slip_where.append("pi.staff_id = ANY(CAST(:sids AS uuid[]))")
            slip_params["sids"] = [str(x) for x in payload.staff_ids]

        slips = (
            await db.execute(
                text(
                    f"""
                    SELECT pi.id::text AS item_id, pi.staff_id::text AS staff_id,
                           sp.employee_code, sp.designation_en, sp.designation_ar,
                           sp.contract_type, sp.bank_iban, sp.campus_id::text AS campus_id,
                           u.full_name_en, u.full_name_ar,
                           pi.basic_salary, pi.allowances_total, pi.overtime_amount,
                           pi.deductions_total, pi.net_salary, pi.breakdown_json
                    FROM payroll_items pi
                    JOIN staff_profiles sp ON sp.id = pi.staff_id
                    JOIN users u ON u.id = sp.user_id
                    WHERE {' AND '.join(slip_where)}
                    ORDER BY sp.employee_code ASC
                    """
                ),
                slip_params,
            )
        ).mappings().all()
        if not slips:
            raise HTTPException(status_code=404, detail="No payroll slips found for the selected run/staff.")

        period_label = str(run_row["period_month"])[:7]
        for sl in slips:
            st_name = sl["full_name_ar"] if is_ar else sl["full_name_en"]
            desig = sl["designation_ar"] if is_ar else sl["designation_en"]
            gross = float(sl["basic_salary"]) + float(sl["allowances_total"]) + float(sl["overtime_amount"])
            breakdown = sl["breakdown_json"] if isinstance(sl["breakdown_json"], dict) else {}
            allow_dict = breakdown.get("allowances") if isinstance(breakdown.get("allowances"), dict) else {}

            cols = ["البند" if is_ar else "Component", "النوع" if is_ar else "Type", "المبلغ" if is_ar else "Amount"]
            trows: list[list[str]] = [
                ["الراتب الأساسي" if is_ar else "Basic Salary", "استحقاق" if is_ar else "Earning", f"{float(sl['basic_salary']):,.2f} {currency}"],
            ]
            for ak, av in allow_dict.items():
                trows.append([str(ak), "بدل" if is_ar else "Allowance", f"{float(av):,.2f} {currency}"])
            if not allow_dict and float(sl["allowances_total"]) > 0:
                trows.append(["البدلات" if is_ar else "Allowances", "استحقاق" if is_ar else "Earning", f"{float(sl['allowances_total']):,.2f} {currency}"])
            if float(sl["overtime_amount"]) > 0:
                trows.append(["العمل الإضافي" if is_ar else "Overtime", "استحقاق" if is_ar else "Earning", f"{float(sl['overtime_amount']):,.2f} {currency}"])
            trows.append(["الاستقطاعات والغياب" if is_ar else "Deductions", "استقطاع" if is_ar else "Deduction", f"-{float(sl['deductions_total']):,.2f} {currency}"])
            trows.append(["صافي الراتب المستحق" if is_ar else "NET PAYABLE SALARY", "الصافي" if is_ar else "NET", f"{float(sl['net_salary']):,.2f} {currency}"])

            items.append(
                {
                    "doc_type": "PAYSLIP",
                    "title_en": f"Official Employee Payslip ({period_label})",
                    "title_ar": f"قسيمة راتب الموظف الرسمية ({period_label})",
                    "issued_to": st_name,
                    "document_no": f"PAY-{period_label}-{sl['employee_code']}",
                    "entity_id": sl["item_id"],
                    "campus_id": sl["campus_id"],
                    "key_values": [
                        ("الرقم الوظيفي" if is_ar else "Employee Code", sl["employee_code"]),
                        ("المسمى الوظيفي" if is_ar else "Designation", desig),
                        ("نوع العقد" if is_ar else "Contract Type", sl["contract_type"]),
                        ("الحساب البنكي (IBAN)" if is_ar else "Bank IBAN", sl["bank_iban"] or "—"),
                        ("حالة المسير" if is_ar else "Run Status", run_row["status"]),
                    ],
                    "summary_cards": [
                        {"label": "إجمالي الاستحقاق" if is_ar else "Gross Pay", "value": f"{gross:,.2f} {currency}"},
                        {"label": "الاستقطاعات" if is_ar else "Deductions", "value": f"{float(sl['deductions_total']):,.2f} {currency}"},
                        {"label": "صافي الراتب" if is_ar else "Net Salary", "value": f"{float(sl['net_salary']):,.2f} {currency}"},
                    ],
                    "table_columns": cols,
                    "table_rows": trows,
                    "include_signatures": True,
                    "show_accountant_signature": True,
                    "metadata": {"payroll_run_id": run_id_str, "employee_code": sl["employee_code"], "period_month": period_label},
                }
            )

    result = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="tenant",
        campus_id=eff_campus_id,
        batch_name=f"hr_{payload.doc_kind.lower()}",
        created_by=current_user.user_id,
    )
    return _batch_response(result, branding_scope="tenant")


# ------------------------------------------------------------------
# 6. Batch Operations Packs (Library Catalog/Barcodes, Transport Manifests, Inventory Sheets)
# ------------------------------------------------------------------
@batch_documents_router.post("/print-operations")
async def batch_print_operations(
    payload: BatchPrintOperationsRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    # Enforce fine-grained permission per operation doc_kind
    required_perm_map = {
        "LIBRARY_CATALOG": "operations.library.read",
        "TRANSPORT_MANIFESTS": "operations.transport.read",
        "INVENTORY_SHEETS": "operations.inventory.read",
    }
    req_perm = required_perm_map[payload.doc_kind]
    if not has_permission(current_user.permissions, req_perm):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission: {req_perm}",
        )

    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, tenant.default_locale)
    is_ar = locale == "ar"
    currency = (tenant.currency_code or "YER").upper()
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, payload.campus_id)
    eff_campus_id = str(eff_campus) if eff_campus else None

    items: list[dict[str, Any]] = []

    if payload.doc_kind == "TRANSPORT_MANIFESTS":
        where = ["tr.is_active = TRUE"]
        params: dict[str, Any] = {}
        if payload.route_ids:
            where.append("tr.id = ANY(CAST(:rids AS uuid[]))")
            params["rids"] = [str(x) for x in payload.route_ids]
        if eff_campus is not None:
            where.append("tr.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            if not allowed_campuses:
                raise HTTPException(status_code=404, detail="No transport routes accessible in campus scope.")
            where.append("tr.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]

        routes = (
            await db.execute(
                text(
                    f"""
                    SELECT tr.id::text AS id, tr.campus_id::text AS campus_id,
                           tr.route_code, tr.name_en, tr.name_ar, tr.vehicle_plate,
                           tr.seat_capacity, tr.stops_json
                    FROM transport_routes tr
                    WHERE {' AND '.join(where)}
                    ORDER BY tr.route_code ASC
                    """
                ),
                params,
            )
        ).mappings().all()
        if not routes:
            raise HTTPException(status_code=404, detail="No transport routes matched the requested scope.")
        if not eff_campus_id:
            eff_campus_id = routes[0]["campus_id"]

        for rt in routes:
            riders = (
                await db.execute(
                    text(
                        """
                        SELECT s.admission_no, s.full_name_en, s.full_name_ar,
                               sta.pickup_stop, sta.dropoff_stop,
                               pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                               g.phone_primary AS guardian_phone
                        FROM student_transport_assignments sta
                        JOIN students s ON s.id = sta.student_id
                        LEFT JOIN LATERAL (
                            SELECT program_grade_id FROM student_enrollments
                            WHERE student_id = s.id ORDER BY enrolled_at DESC LIMIT 1
                        ) se ON TRUE
                        LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                        LEFT JOIN LATERAL (
                            SELECT g1.phone_primary FROM student_guardians sg1
                            JOIN guardians g1 ON g1.id = sg1.guardian_id
                            WHERE sg1.student_id = s.id
                            ORDER BY sg1.is_financial_sponsor DESC LIMIT 1
                        ) g ON TRUE
                        WHERE sta.route_id = CAST(:rid AS uuid) AND sta.is_active = TRUE
                        ORDER BY sta.pickup_stop ASC, s.full_name_en ASC
                        """
                    ),
                    {"rid": rt["id"]},
                )
            ).mappings().all()

            cols = (
                ["#", "الرقم الأكاديمي", "اسم الطالب", "الصف", "محطة الركوب", "محطة النزول", "هاتف ولي الأمر"]
                if is_ar
                else ["#", "Admission No", "Student Name", "Grade", "Pickup Stop", "Dropoff Stop", "Guardian Phone"]
            )
            trows = [
                [
                    str(i),
                    r["admission_no"],
                    r["full_name_ar"] if is_ar else r["full_name_en"],
                    (r["grade_ar"] if is_ar else r["grade_en"]) or "—",
                    r["pickup_stop"] or "—",
                    r["dropoff_stop"] or "—",
                    r["guardian_phone"] or "—",
                ]
                for i, r in enumerate(riders, start=1)
            ]
            if not trows:
                trows = [["—", "—", "لا يوجد طلاب مخصصون لهذا المسار حالياً" if is_ar else "No students currently assigned", "—", "—", "—", "—"]]

            is_uni_tr = str(tenant.institution_type or "").upper() in {"COLLEGE_UNIVERSITY", "COLLEGE"}
            is_inst_tr = str(tenant.institution_type or "").upper() == "TRAINING_INSTITUTE"
            transport_ar = "النقل الجامعي" if is_uni_tr else "نقل المعهد" if is_inst_tr else "النقل المدرسي"
            transport_en = "University Shuttle" if is_uni_tr else "Institute Shuttle" if is_inst_tr else "Bus Route"
            items.append(
                {
                    "doc_type": "TRANSPORT_MANIFEST",
                    "title_en": f"{transport_en} Boarding Manifest — {rt['route_code']}",
                    "title_ar": f"كشف ركاب {transport_ar} — {rt['route_code']}",
                    "issued_to": rt["name_ar"] if is_ar else rt["name_en"],
                    "document_no": f"BUS-{rt['route_code']}",
                    "entity_id": rt["id"],
                    "campus_id": rt["campus_id"],
                    "summary_cards": [
                        {"label": "رقم اللوحة" if is_ar else "Vehicle Plate", "value": rt["vehicle_plate"] or "—"},
                        {"label": "السعة المقعدية" if is_ar else "Seat Capacity", "value": str(rt["seat_capacity"])},
                        {"label": "الطلاب المسجلون" if is_ar else "Assigned Riders", "value": str(len(riders))},
                    ],
                    "table_columns": cols,
                    "table_rows": trows,
                    "landscape": True,
                    "include_signatures": True,
                    "show_accountant_signature": False,
                    "metadata": {"route_code": rt["route_code"], "rider_count": len(riders)},
                }
            )

    elif payload.doc_kind == "LIBRARY_CATALOG":
        where = ["1=1"]
        params = {}
        if payload.item_ids:
            where.append("li.id = ANY(CAST(:iids AS uuid[]))")
            params["iids"] = [str(x) for x in payload.item_ids]
        if payload.collection_id:
            where.append("li.collection_id = CAST(:col_id AS uuid)")
            params["col_id"] = str(payload.collection_id)
        if eff_campus is not None:
            where.append("(lc.campus_id = CAST(:cid AS uuid) OR lc.campus_id IS NULL)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            where.append("(lc.campus_id = ANY(CAST(:acids AS uuid[])) OR lc.campus_id IS NULL)")
            params["acids"] = [str(c) for c in allowed_campuses]

        books = (
            await db.execute(
                text(
                    f"""
                    SELECT li.id::text AS id, li.ddc_code, li.isbn, li.title_ar, li.title_en,
                           li.author_name, li.media_type,
                           lc.code AS collection_code, lc.name_en AS col_en, lc.name_ar AS col_ar,
                           lc.campus_id::text AS campus_id
                    FROM library_items li
                    LEFT JOIN library_collections lc ON lc.id = li.collection_id
                    WHERE {' AND '.join(where)}
                    ORDER BY COALESCE(li.ddc_code, ''), li.title_en ASC
                    LIMIT 300
                    """
                ),
                params,
            )
        ).mappings().all()
        if not books:
            raise HTTPException(status_code=404, detail="No library items matched the requested scope.")
        if not eff_campus_id:
            eff_campus_id = books[0]["campus_id"]

        cols = (
            ["#", "تصنيف ديوي (DDC)", "ISBN / الباركود", "عنوان الكتاب", "المؤلف", "النوع", "المجموعة"]
            if is_ar
            else ["#", "DDC Code", "ISBN / Barcode", "Book Title", "Author", "Media Type", "Collection"]
        )
        trows = [
            [
                str(i),
                b["ddc_code"] or "—",
                b["isbn"] or f"LIB-{b['id'][:8].upper()}",
                (b["title_ar"] if is_ar else b["title_en"]) or b["title_en"] or b["title_ar"] or "—",
                b["author_name"] or "—",
                b["media_type"] or "BOOK",
                (b["col_ar"] if is_ar else b["col_en"]) or b["collection_code"] or "—",
            ]
            for i, b in enumerate(books, start=1)
        ]
        # Barcode label grid HTML
        cards_html = "".join(
            f"""<div style="border:1px solid #cbd5e1;border-radius:8px;padding:8px;background:#f8fafc;font-size:10px;">
                <div style="font-weight:700;color:#0f172a;">{_esc((b['title_ar'] if is_ar else b['title_en']) or b['title_en'] or '')}</div>
                <div style="color:#475569;margin-top:2px;">DDC: <strong>{_esc(b['ddc_code'] or '000')}</strong> · {_esc(b['author_name'] or '—')}</div>
                <div style="font-family:monospace;font-size:11px;letter-spacing:1.5px;margin-top:4px;background:#fff;border:1px dashed #94a3b8;padding:3px 6px;text-align:center;">*{_esc(b['isbn'] or b['id'][:10].upper())}*</div>
            </div>"""
            for b in books[:24]
        )
        items.append(
            {
                "doc_type": "LIBRARY_CATALOG",
                "title_en": "Library Catalog & Barcode Labels",
                "title_ar": "فهرس المكتبة وملصقات الباركود",
                "document_no": f"LIB-{date.today().strftime('%Y%m%d')}",
                "campus_id": eff_campus_id,
                "summary_cards": [
                    {"label": "إجمالي العناوين" if is_ar else "Total Titles", "value": str(len(books))},
                ],
                "table_columns": cols,
                "table_rows": trows,
                "body_html": f'<div style="margin-top:14px;"><div style="font-size:12px;font-weight:700;margin-bottom:8px;">{"ملصقات الباركود للطباعة" if is_ar else "Printable Barcode Labels"}</div><div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;">{cards_html}</div></div>',
                "landscape": True,
                "include_signatures": True,
                "show_accountant_signature": False,
                "metadata": {"book_count": len(books)},
            }
        )

    else:  # INVENTORY_SHEETS
        where = ["1=1"]
        params = {}
        if payload.item_ids:
            where.append("ii.id = ANY(CAST(:iids AS uuid[]))")
            params["iids"] = [str(x) for x in payload.item_ids]
        if payload.category:
            where.append("ii.item_category = :cat")
            params["cat"] = payload.category.strip().upper()
        if eff_campus is not None:
            where.append("ii.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            if not allowed_campuses:
                raise HTTPException(status_code=404, detail="No inventory items accessible in campus scope.")
            where.append("ii.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]

        inv_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT ii.id::text AS id, ii.campus_id::text AS campus_id,
                           ii.sku, ii.item_category, ii.name_en, ii.name_ar,
                           ii.quantity_on_hand, ii.reorder_level,
                           COALESCE(ii.unit_cost, 0) AS unit_cost,
                           COALESCE(ii.unit_price, 0) AS unit_price
                    FROM inventory_items ii
                    WHERE {' AND '.join(where)}
                    ORDER BY ii.item_category ASC, ii.sku ASC
                    LIMIT 300
                    """
                ),
                params,
            )
        ).mappings().all()
        if not inv_rows:
            raise HTTPException(status_code=404, detail="No inventory items matched the requested scope.")
        if not eff_campus_id:
            eff_campus_id = inv_rows[0]["campus_id"]

        total_qty = sum(int(r["quantity_on_hand"] or 0) for r in inv_rows)
        total_val = sum(Decimal(str(r["quantity_on_hand"] or 0)) * Decimal(str(r["unit_cost"] or r["unit_price"] or 0)) for r in inv_rows)
        low_stock = sum(1 for r in inv_rows if int(r["quantity_on_hand"] or 0) <= int(r["reorder_level"] or 0))

        cols = (
            ["#", "SKU", "الفئة", "اسم الصنف", "الكمية المتوفرة", "حد إعادة الطلب", "تكلفة الوحدة", "القيمة الإجمالية", "الحالة"]
            if is_ar
            else ["#", "SKU", "Category", "Item Name", "Qty On Hand", "Reorder Level", "Unit Cost", "Total Value", "Stock Status"]
        )
        trows = []
        for i, r in enumerate(inv_rows, start=1):
            qty = int(r["quantity_on_hand"] or 0)
            reorder = int(r["reorder_level"] or 0)
            uc = Decimal(str(r["unit_cost"] or r["unit_price"] or 0))
            val = qty * uc
            is_low = qty <= reorder
            trows.append(
                [
                    str(i),
                    r["sku"],
                    r["item_category"],
                    r["name_ar"] if is_ar else r["name_en"],
                    str(qty),
                    str(reorder),
                    f"{float(uc):,.2f}",
                    f"{float(val):,.2f} {currency}",
                    ("منخفض" if is_ar else "LOW") if is_low else ("متوفر" if is_ar else "OK"),
                ]
            )

        items.append(
            {
                "doc_type": "INVENTORY_SHEET",
                "title_en": "Official Warehouse & Inventory Stock Sheet",
                "title_ar": "كشف الجرد والمخزون الرسمي",
                "document_no": f"INV-{date.today().strftime('%Y%m%d')}",
                "campus_id": eff_campus_id,
                "summary_cards": [
                    {"label": "عدد الأصناف" if is_ar else "SKU Count", "value": str(len(inv_rows))},
                    {"label": "إجمالي الوحدات" if is_ar else "Total Units", "value": str(total_qty)},
                    {"label": "القيمة التقديرية" if is_ar else "Stock Value", "value": f"{float(total_val):,.2f} {currency}"},
                    {"label": "أصناف منخفضة" if is_ar else "Low Stock", "value": str(low_stock)},
                ],
                "table_columns": cols,
                "table_rows": trows,
                "landscape": True,
                "include_signatures": True,
                "show_accountant_signature": True,
                "metadata": {"item_count": len(inv_rows), "low_stock_count": low_stock},
            }
        )

    result = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="tenant",
        campus_id=eff_campus_id,
        batch_name=f"ops_{payload.doc_kind.lower()}",
        created_by=current_user.user_id,
    )
    return _batch_response(result, branding_scope="tenant")


# ------------------------------------------------------------------
# 7. Super Admin: Platform-Branded SaaS Invoices PDF Pack (Strict Platform Isolation)
# ------------------------------------------------------------------
@batch_documents_router.post(
    "/super-admin/print-saas-invoices",
    dependencies=[Depends(require_platform_super_admin)],
)
async def super_admin_batch_print_saas_invoices(
    payload: BatchPrintSaasInvoicesRequest,
    request: Request,
) -> Response:
    """Renders Platform-Branded SaaS Invoices PDF/ZIP Pack. Strictly uses Platform Branding (NEVER tenant branding)."""
    fmt = _norm_pdf_zip_format(payload.output_format)
    locale = _norm_locale(payload.locale, request, "ar")
    is_ar = locale == "ar"

    conds = ["1=1"]
    params: dict[str, Any] = {}
    if payload.invoice_ids:
        conds.append("i.id = ANY(CAST(:iids AS uuid[]))")
        params["iids"] = [str(x) for x in payload.invoice_ids]
    if payload.tenant_id:
        conds.append("i.tenant_id = CAST(:tid AS uuid)")
        params["tid"] = str(payload.tenant_id)
    if payload.status:
        conds.append("i.status = :st")
        params["st"] = payload.status.strip().upper()

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT i.id::text AS id, i.invoice_number, i.tenant_id::text AS tenant_id,
                           t.slug AS tenant_slug, t.name_en AS tenant_name_en, t.name_ar AS tenant_name_ar,
                           i.invoice_type, i.status, i.currency_code,
                           i.subtotal_amount, i.discount_amount, i.tax_rate_percent,
                           i.vat_amount, i.total_amount, i.amount_paid,
                           i.due_date::text AS due_date, i.issued_at, i.paid_at,
                           i.line_items_json
                    FROM saas_invoices i
                    JOIN tenants t ON t.id = i.tenant_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY i.issued_at DESC
                    LIMIT 300
                    """
                ),
                params,
            )
        ).mappings().all()

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No SaaS invoices matched the requested filters.",
        )

    items: list[dict[str, Any]] = []
    for inv in rows:
        cur = (inv["currency_code"] or "USD").upper()
        tenant_label = inv["tenant_name_ar"] if is_ar else inv["tenant_name_en"]
        raw_lines = inv["line_items_json"]
        if isinstance(raw_lines, str):
            try:
                raw_lines = json.loads(raw_lines)
            except Exception:
                raw_lines = []
        lines_list = raw_lines if isinstance(raw_lines, list) else []

        cols = (
            ["البند", "الكمية", "سعر الوحدة", "الإجمالي"]
            if is_ar
            else ["Description", "Qty", "Unit Price", "Line Total"]
        )
        trows = [
            [
                str(ln.get("description_ar" if is_ar else "description_en") or ln.get("description") or inv["invoice_type"]),
                str(ln.get("quantity", 1)),
                f"{float(ln.get('unit_price', inv['subtotal_amount'] or 0)):,.2f} {cur}",
                f"{float(ln.get('amount', inv['subtotal_amount'] or 0)):,.2f} {cur}",
            ]
            for ln in lines_list
        ] or [
            [
                f"SaaS Platform Subscription ({inv['invoice_type']})",
                "1",
                f"{float(inv['subtotal_amount'] or 0):,.2f} {cur}",
                f"{float(inv['subtotal_amount'] or 0):,.2f} {cur}",
            ]
        ]

        issued_str = inv["issued_at"].strftime("%Y-%m-%d") if hasattr(inv["issued_at"], "strftime") else str(inv["issued_at"] or "")
        bal = max(Decimal("0.00"), Decimal(str(inv["total_amount"] or 0)) - Decimal(str(inv["amount_paid"] or 0)))

        items.append(
            {
                "doc_type": "SAAS_PLATFORM_INVOICE",
                "title_en": "Platform SaaS Subscription Invoice",
                "title_ar": "فاتورة اشتراك منصة سحابة التعليم المدرسي",
                "subtitle_en": f"Billed to: {inv['tenant_name_en']} ({inv['tenant_slug']})",
                "subtitle_ar": f"صادرة إلى: {inv['tenant_name_ar']} ({inv['tenant_slug']})",
                "issued_to": tenant_label,
                "document_no": inv["invoice_number"],
                "entity_id": inv["id"],
                "key_values": [
                    ("رقم الفاتورة" if is_ar else "Invoice Number", inv["invoice_number"]),
                    ("المؤسسة التعليمية" if is_ar else "Tenant School", f"{tenant_label} ({inv['tenant_slug']})"),
                    ("تاريخ الإصدار" if is_ar else "Issued Date", issued_str),
                    ("تاريخ الاستحقاق" if is_ar else "Due Date", inv["due_date"] or "—"),
                    ("الحالة" if is_ar else "Status", inv["status"]),
                ],
                "summary_cards": [
                    {"label": "المجموع الفرعي" if is_ar else "Subtotal", "value": f"{float(inv['subtotal_amount'] or 0):,.2f} {cur}"},
                    {"label": "الخصم / الضريبة" if is_ar else "Discount / VAT", "value": f"-{float(inv['discount_amount'] or 0):,.2f} / +{float(inv['vat_amount'] or 0):,.2f}"},
                    {"label": "الإجمالي" if is_ar else "Total Due", "value": f"{float(inv['total_amount'] or 0):,.2f} {cur}"},
                    {"label": "المتبقي" if is_ar else "Balance", "value": f"{float(bal):,.2f} {cur}"},
                ],
                "table_columns": cols,
                "table_rows": trows,
                "include_signatures": True,
                "show_accountant_signature": True,
                "metadata": {"invoice_number": inv["invoice_number"], "tenant_slug": inv["tenant_slug"]},
            }
        )

    # STRICT PLATFORM ISOLATION: db=None, tenant=None, branding_scope="platform"
    result = await render_batch_branded_pdfs(
        db=None,
        tenant=None,
        items=items,
        output_format=fmt,
        locale=locale,
        branding_scope="platform",
        batch_name="platform_saas_invoices",
    )
    return _batch_response(result, branding_scope="platform")
