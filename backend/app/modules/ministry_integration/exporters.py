"""Official Branded WeasyPrint PDF, Formula-Safe XLSX & UTF-8 BOM CSV Exporters for Phase P18.

Inherits Phase P16.1 tenant base64 logo resolution, RTL/Bidi rendering, and cryptographic
QR manifest verification via `app.modules.documents.pdf_engine.render_branded_pdf`.
"""
from __future__ import annotations

import csv
import html
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.documents.pdf_engine import render_branded_pdf
from app.modules.ministry_integration.service import sanitize_spreadsheet_cell

_HEADER_FILL = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)


def _build_safe_xlsx(
    *,
    sheet_title: str,
    headers: list[str],
    rows: list[list[Any]],
    rtl: bool = True,
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = (sheet_title or "Ministry")[:31]
    ws.sheet_view.rightToLeft = rtl

    ws.append([sanitize_spreadsheet_cell(h) for h in headers])
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for r in rows:
        ws.append([sanitize_spreadsheet_cell(v) for v in r])

    for col_idx in range(1, len(headers) + 1):
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        max_len = len(str(headers[col_idx - 1]))
        for r in rows[:200]:
            if col_idx - 1 < len(r) and r[col_idx - 1] is not None:
                max_len = max(max_len, len(str(r[col_idx - 1])))
        ws.column_dimensions[col_letter].width = min(42, max(12, max_len + 4))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_safe_csv(*, headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    for r in rows:
        writer.writerow([sanitize_spreadsheet_cell(v) for v in r])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# ------------------------------------------------------------------
# 1. MoHESR Sealed Graduation Attestation Roster (PDF + XLSX)
# ------------------------------------------------------------------
async def export_graduation_roster_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    batch: dict[str, Any],
    items: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    locale: str = "ar",
) -> bytes:
    is_ar = locale != "en"
    gov = (profile or {}).get("governorate_name_ar" if is_ar else "governorate_name_en") or "أمانة العاصمة صنعاء"
    stat_code = (profile or {}).get("statistical_institution_code") or "—"
    lic_no = (profile or {}).get("license_number") or "—"
    manifest_hash = str(batch.get("payload_sha256") or "")[:24]

    key_values = [
        ("رقم الكشف / Batch Code", str(batch.get("batch_code") or "")),
        ("الجهة الإشرافية / Authority", "وزارة التعليم العالي والبحث العلمي — YCIT-HE / MoHESR"),
        ("الرقم الإحصائي / Statistical Code", str(stat_code)),
        ("رقم الترخيص / License No.", str(lic_no)),
        ("المحافظة / Governorate", str(gov)),
        ("إجمالي الخريجين المعتمدين / Cleared Graduates", str(len(items))),
        ("بصمة الكشف / SHA-256 Hash", f"{manifest_hash}..."),
    ]

    cols = (
        ["#", "الرقم الأكاديمي", "الاسم الرباعي الرسمي", "التخصص", "المعدل", "الساعات", "رقم التنسيق OAS", "حالة إخلاء الطرف P12", "رقم التصديق"]
        if is_ar
        else ["#", "Academic ID", "Official 4-Part Arabic Name", "Program", "CGPA", "Credits", "OAS No.", "P12 Clearance", "Attestation No."]
    )
    t_rows = []
    for idx, it in enumerate(items, start=1):
        p = it.get("payload_json") or {}
        t_rows.append([
            str(idx),
            str(p.get("admission_no") or "—"),
            str(p.get("full_name_ar") or "—"),
            str(p.get("program_name_ar" if is_ar else "program_name_en") or p.get("program_code") or "—"),
            str(p.get("cgpa") if p.get("cgpa") is not None else "—"),
            str(p.get("completed_credits") if p.get("completed_credits") is not None else "—"),
            str(p.get("oas_coordination_no") or "—"),
            str(p.get("clearance_status") or "APPROVED_COMPLETED"),
            str(p.get("ministry_graduation_attestation_no") or "قيد التصديق"),
        ])

    extra_sig_html = f"""
    <div style="margin-top:20px; border:1px solid #cbd5e1; border-radius:8px; padding:12px; background:#f8fafc;">
      <div style="display:flex; justify-content:space-between; text-align:center; font-size:11px;">
        <div style="width:30%;">
          <div style="font-weight:700; color:#0f172a;">{"عميد الكلية / الشؤون الأكاديمية" if is_ar else "Faculty Dean / Academic Affairs"}</div>
          <div style="margin-top:28px; border-top:1px dashed #64748b; padding-top:4px; color:#475569;">{"التوقيع والختم" if is_ar else "Signature & Stamp"}</div>
        </div>
        <div style="width:30%;">
          <div style="font-weight:700; color:#0f172a;">{"المسجل العام بالجامعة" if is_ar else "University Registrar General"}</div>
          <div style="margin-top:28px; border-top:1px dashed #64748b; padding-top:4px; color:#475569;">{"التوقيع والختم" if is_ar else "Signature & Stamp"}</div>
        </div>
        <div style="width:34%;">
          <div style="font-weight:700; color:#1e3a8a;">{"تصديق وزارة التعليم العالي والبحث العلمي" if is_ar else "MoHESR Official Attestation"}</div>
          <div style="margin-top:28px; border-top:1px dashed #1e3a8a; padding-top:4px; color:#1e3a8a;">{"الختم الوزاري ورقم التصديق" if is_ar else "Ministry Stamp & Attestation No."}</div>
        </div>
      </div>
      <div style="margin-top:10px; font-size:9px; color:#64748b; text-align:center; direction:ltr;">
        SHA-256 Manifest Digest: {html.escape(str(batch.get("payload_sha256") or ""))}
      </div>
    </div>
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="MOHESR_GRADUATION_ROSTER",
        title_ar="كشف الخريجين الرسمي للتصديق الوزاري (وزارة التعليم العالي)",
        title_en="Official Graduation Attestation Roster (MoHESR Yemen)",
        subtitle_ar="يضم فقط الطلاب المستوفين لإخلاء الطرف الرقمي المتكامل (P12)",
        subtitle_en="Includes strictly P12 multi-department cleared graduates",
        locale=locale,
        document_no=str(batch.get("batch_code") or ""),
        entity_id=str(batch.get("id") or ""),
        key_values=key_values,
        table_columns=cols,
        table_rows=t_rows,
        body_html=extra_sig_html,
        landscape=True,
        include_signatures=False,
        record_verification=True,
        commit_verification=True,
        metadata={"batch_code": batch.get("batch_code"), "sha256": batch.get("payload_sha256")},
    )
    return rendered.pdf_bytes


def export_graduation_roster_xlsx(items: list[dict[str, Any]], *, locale: str = "ar") -> bytes:
    is_ar = locale != "en"
    headers = (
        ["م", "الرقم الأكاديمي", "الاسم الرباعي", "رقم الهوية", "رقم جلوس الثانوية", "رقم التنسيق OAS", "التخصص", "المعدل التراكمي", "الساعات المكتملة", "حالة إخلاء الطرف", "رقم التصديق الوزاري"]
        if is_ar
        else ["No", "Academic ID", "4-Part Arabic Name", "National ID", "Secondary Seat No", "OAS Coordination No", "Program", "CGPA", "Completed Credits", "P12 Clearance", "Ministry Attestation No"]
    )
    rows = []
    for idx, it in enumerate(items, start=1):
        p = it.get("payload_json") or {}
        rows.append([
            idx,
            p.get("admission_no"),
            p.get("full_name_ar"),
            p.get("national_id_or_birth_cert_no"),
            p.get("secondary_or_basic_seat_no"),
            p.get("oas_coordination_no"),
            p.get("program_name_ar" if is_ar else "program_name_en") or p.get("program_code"),
            p.get("cgpa"),
            p.get("completed_credits"),
            p.get("clearance_status"),
            p.get("ministry_graduation_attestation_no"),
        ])
    return _build_safe_xlsx(sheet_title="Graduation Roster", headers=headers, rows=rows, rtl=is_ar)


# ------------------------------------------------------------------
# 2. CAQAY Self-Evaluation Evidence Pack (PDF + XLSX)
# ------------------------------------------------------------------
async def export_caqay_evidence_pack_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    readiness: dict[str, Any],
    quotas: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    locale: str = "ar",
) -> bytes:
    is_ar = locale != "en"
    summary_cards = [
        {"label": "نسبة الجاهزية / Readiness", "value": f"{readiness['overall_readiness_pct']}%"},
        {"label": "نسبة الطلاب للتدريس / SFR", "value": f"{readiness['student_to_faculty_ratio']}:1"},
        {"label": "نسبة المقاعد / Seat Ratio", "value": f"{readiness['facility_seat_ratio']}x"},
        {"label": "ربط NARS / NARS %", "value": f"{readiness['nars_completeness_pct']}%"},
    ]
    key_values = [
        ("حالة الاعتماد / Accreditation", str((profile or {}).get("accreditation_status") or "LICENSED")),
        ("رقم الترخيص / License", str((profile or {}).get("license_number") or "—")),
        ("أعضاء هيئة التدريس (دكتوراه/ماجستير)", f"{readiness['active_faculty']} ({readiness['phd_faculty_count']} PhD / {readiness['masters_faculty_count']} MSc)"),
        ("القاعات والمعامل والأجهزة", f"{readiness['total_rooms']} قاعة | {readiness['lab_count']} معمل | {readiness['lab_equipment_count']} جهاز"),
        ("المناهج ومخرجات التعلم", f"{readiness['curricula_count']} منهج | {readiness['nars_outcomes_count']}/{readiness['learning_outcomes_count']} NARS"),
    ]
    cols = (
        ["رمز التخصص", "التخصص", "الطاقة المعتمدة", "المسجلون", "المتبقي", "مقاعد المنح", "الحد الأدنى %", "مرجع CAQAY", "NARS"]
        if is_ar
        else ["Program Code", "Program", "Approved Cap.", "Enrolled", "Remaining", "Scholarship", "Min Avg %", "CAQAY Ref", "NARS"]
    )
    t_rows = [
        [
            str(q.get("ministry_program_code") or "—"),
            str(q.get("program_name_ar" if is_ar else "program_name_en") or "—"),
            str(q.get("approved_seat_capacity") or 0),
            str(q.get("enrolled_count") or 0),
            str(q.get("remaining_seats") or 0),
            str(q.get("ministry_scholarship_seats") or 0),
            str(q.get("min_high_school_average") or 0),
            str(q.get("caqay_accreditation_ref") or "—"),
            "نعم" if q.get("caqay_nars_mapped") else "لا",
        ]
        for q in quotas
    ]

    gaps = readiness.get("gaps") or []
    gap_html = ""
    if gaps:
        items_li = "".join(
            f"<li><strong>[{html.escape(g['severity'])}]</strong> {html.escape(g['message_ar' if is_ar else 'message_en'])}</li>"
            for g in gaps
        )
        gap_html = f"""
        <div style="margin-top:14px; border:1px solid #f59e0b; background:#fffbeb; border-radius:6px; padding:10px; font-size:11px;">
          <div style="font-weight:700; color:#92400e; margin-bottom:6px;">{"فجوات الجاهزية المرصودة للتطوير" if is_ar else "Detected Readiness Gaps"}</div>
          <ul style="margin:0; padding-inline-start:18px; color:#78350f;">{items_li}</ul>
        </div>
        """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="CAQAY_EVIDENCE_PACK",
        title_ar="حقيبة التقييم الذاتي والجاهزية لمجلس الاعتماد الأكاديمي (CAQAY)",
        title_en="CAQAY Self-Evaluation & Accreditation Evidence Pack",
        locale=locale,
        summary_cards=summary_cards,
        key_values=key_values,
        table_columns=cols,
        table_rows=t_rows,
        body_html=gap_html,
        landscape=True,
        include_signatures=True,
        record_verification=True,
        commit_verification=True,
    )
    return rendered.pdf_bytes


def export_caqay_evidence_pack_xlsx(
    readiness: dict[str, Any],
    quotas: list[dict[str, Any]],
    *,
    locale: str = "ar",
) -> bytes:
    is_ar = locale != "en"
    headers = (
        ["المؤشر / رمز التخصص", "القيمة / التخصص", "التفاصيل / الطاقة", "المسجلون", "المتبقي", "مقاعد المنح", "الحد الأدنى %", "NARS"]
        if is_ar
        else ["Metric / Program", "Value / Name", "Details / Capacity", "Enrolled", "Remaining", "Scholarships", "Min Avg %", "NARS"]
    )
    rows: list[list[Any]] = [
        ["OVERALL_READINESS", f"{readiness['overall_readiness_pct']}%", "CAQAY Composite Score", "", "", "", "", ""],
        ["STUDENT_FACULTY_RATIO", f"{readiness['student_to_faculty_ratio']}:1", f"{readiness['active_students']} students / {readiness['active_faculty']} faculty", "", "", "", "", ""],
        ["FACILITY_SEAT_RATIO", readiness["facility_seat_ratio"], f"{readiness['total_facility_seats']} seats / {readiness['lab_count']} labs / {readiness['lab_equipment_count']} assets", "", "", "", "", ""],
        ["NARS_COMPLETENESS", f"{readiness['nars_completeness_pct']}%", f"{readiness['nars_outcomes_count']}/{readiness['learning_outcomes_count']} outcomes", "", "", "", "", ""],
    ]
    for q in quotas:
        rows.append([
            q.get("ministry_program_code"),
            q.get("program_name_ar" if is_ar else "program_name_en"),
            q.get("approved_seat_capacity"),
            q.get("enrolled_count"),
            q.get("remaining_seats"),
            q.get("ministry_scholarship_seats"),
            q.get("min_high_school_average"),
            "YES" if q.get("caqay_nars_mapped") else "NO",
        ])
    return _build_safe_xlsx(sheet_title="CAQAY Evidence", headers=headers, rows=rows, rtl=is_ar)


# ------------------------------------------------------------------
# 3. MoE Grade 9 / Grade 12 Exam Candidates (PDF + XLSX + CSV)
# ------------------------------------------------------------------
async def export_moe_exam_candidates_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    batch: dict[str, Any],
    items: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    locale: str = "ar",
) -> bytes:
    is_ar = locale != "en"
    gov = (profile or {}).get("governorate_name_ar" if is_ar else "governorate_name_en") or "أمانة العاصمة صنعاء"
    dir_name = (profile or {}).get("directorate_name_ar" if is_ar else "directorate_name_en") or "—"
    stat_code = (profile or {}).get("statistical_institution_code") or "—"
    key_values = [
        ("الجهة الإشرافية", "وزارة التربية والتعليم — مكتب التربية بالمحافظة/المديرية"),
        ("الرقم الإحصائي للمدرسة", str(stat_code)),
        ("المحافظة / المديرية", f"{gov} — {dir_name}"),
        ("رقم الدفعة / Batch", str(batch.get("batch_code") or "")),
        ("عدد المرشحين / Candidates", str(len(items))),
    ]
    cols = (
        ["#", "رقم القيد", "الاسم الرباعي الرسمي", "رقم الميلاد/الهوية", "المرحلة", "درجة أعمال السنة", "حالة القفل", "رقم الجلوس الوزاري"]
        if is_ar
        else ["#", "Student No", "Official 4-Part Name", "Birth Cert/ID", "Level", "Continuous Score", "Locked", "MoE Seat No"]
    )
    t_rows = []
    for idx, it in enumerate(items, start=1):
        p = it.get("payload_json") or {}
        t_rows.append([
            str(idx),
            str(p.get("admission_no") or "—"),
            str(p.get("full_name_ar") or "—"),
            str(p.get("national_id_or_birth_cert_no") or "—"),
            str(p.get("ministry_exam_grade_level") or "—"),
            str(p.get("continuous_assessment_score") if p.get("continuous_assessment_score") is not None else "—"),
            "مقفل" if p.get("continuous_assessment_locked") else "مفتوح",
            str(p.get("grade9_or_12_candidate_seat_no") or "—"),
        ])

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="MOE_EXAM_CANDIDATES",
        title_ar="كشف مرشحي الشهادة الأساسية / الثانوية العامة وأعمال السنة",
        title_en="MoE Grade 9 / 12 National Exam Candidate Roster",
        locale=locale,
        document_no=str(batch.get("batch_code") or ""),
        key_values=key_values,
        table_columns=cols,
        table_rows=t_rows,
        landscape=True,
        include_signatures=True,
        record_verification=True,
        commit_verification=True,
    )
    return rendered.pdf_bytes


def export_moe_exam_candidates_xlsx(items: list[dict[str, Any]], *, locale: str = "ar") -> bytes:
    is_ar = locale != "en"
    headers = (
        ["م", "رقم القيد", "الاسم الرباعي", "رقم الميلاد/الهوية", "المرحلة", "درجة أعمال السنة", "مقفل", "رقم الجلوس الوزاري", "الرقم السري PSN", "الدرجة الوزارية"]
        if is_ar
        else ["No", "Admission No", "4-Part Name", "Birth Cert/ID", "Level", "Continuous Assessment", "Locked", "MoE Seat No", "PSN PIN", "Final Exam Score"]
    )
    rows = []
    for idx, it in enumerate(items, start=1):
        p = it.get("payload_json") or {}
        rows.append([
            idx,
            p.get("admission_no"),
            p.get("full_name_ar"),
            p.get("national_id_or_birth_cert_no"),
            p.get("ministry_exam_grade_level"),
            p.get("continuous_assessment_score"),
            "YES" if p.get("continuous_assessment_locked") else "NO",
            p.get("grade9_or_12_candidate_seat_no"),
            p.get("secondary_psn_pin"),
            p.get("ministry_final_exam_score"),
        ])
    return _build_safe_xlsx(sheet_title="MoE Candidates", headers=headers, rows=rows, rtl=is_ar)


def export_moe_exam_candidates_csv(items: list[dict[str, Any]], *, locale: str = "ar") -> bytes:
    is_ar = locale != "en"
    headers = (
        ["admission_no", "full_name_ar", "national_id_or_birth_cert_no", "ministry_exam_grade_level", "continuous_assessment_score", "grade9_or_12_candidate_seat_no", "secondary_psn_pin", "ministry_final_exam_score"]
        if is_ar
        else ["admission_no", "full_name_ar", "national_id_or_birth_cert_no", "ministry_exam_grade_level", "continuous_assessment_score", "grade9_or_12_candidate_seat_no", "secondary_psn_pin", "ministry_final_exam_score"]
    )
    rows = []
    for it in items:
        p = it.get("payload_json") or {}
        rows.append([p.get(k) for k in headers])
    return _build_safe_csv(headers=headers, rows=rows)


# ------------------------------------------------------------------
# 4. MoE Annual Educational Statistical Census & Civil Service Export
# ------------------------------------------------------------------
async def export_moe_census_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    census: dict[str, Any],
    profile: dict[str, Any] | None,
    locale: str = "ar",
) -> bytes:
    is_ar = locale != "en"
    summary_cards = [
        {"label": "إجمالي الطلبة / Students", "value": str(census["total_students"])},
        {"label": "ذكور / Male", "value": str(census["total_male"])},
        {"label": "إناث / Female", "value": str(census["total_female"])},
        {"label": "كثافة الفصل / Density", "value": str(census["facilities"]["classroom_density"])},
    ]
    key_values = [
        ("الرقم الإحصائي", str((profile or {}).get("statistical_institution_code") or "—")),
        ("المحافظة / المديرية", f"{(profile or {}).get('governorate_name_ar') or '—'} — {(profile or {}).get('directorate_name_ar') or '—'}"),
        ("القاعات والفصول", f"{census['facilities']['classrooms']} فصل | {census['facilities']['total_seats']} مقعد"),
        ("الكادر التعليمي والإداري", f"{census['staffing']['total_staff']} (ثابت: {census['staffing']['permanent_staff']} | تعاقد: {census['staffing']['contract_staff']})"),
        ("الكتب المدرسية المصروفة", str(census["textbooks_distributed"])),
    ]
    cols = (
        ["رمز الصف", "الصف / المرحلة", "ذكور", "إناث", "الإجمالي"]
        if is_ar
        else ["Grade Code", "Grade / Stage", "Male", "Female", "Total"]
    )
    t_rows = [
        [
            str(r.get("grade_code") or "—"),
            str(r.get("grade_name_ar" if is_ar else "grade_name_en") or "—"),
            str(r.get("male_count") or 0),
            str(r.get("female_count") or 0),
            str(r.get("total_students") or 0),
        ]
        for r in (census.get("enrollment_by_grade") or [])
    ]
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="MOE_ANNUAL_CENSUS",
        title_ar="الإحصاء التربوي السنوي (وزارة التربية والتعليم)",
        title_en="MoE Annual Educational Statistical Census",
        locale=locale,
        summary_cards=summary_cards,
        key_values=key_values,
        table_columns=cols,
        table_rows=t_rows,
        landscape=False,
        include_signatures=True,
        record_verification=True,
        commit_verification=True,
    )
    return rendered.pdf_bytes


def export_moe_census_xlsx(census: dict[str, Any], *, locale: str = "ar") -> bytes:
    is_ar = locale != "en"
    headers = (
        ["رمز الصف", "اسم الصف", "المرحلة", "ذكور", "إناث", "الإجمالي"]
        if is_ar
        else ["Grade Code", "Grade Name", "Stage", "Male", "Female", "Total"]
    )
    rows = [
        [
            r.get("grade_code"),
            r.get("grade_name_ar" if is_ar else "grade_name_en"),
            r.get("stage_code"),
            r.get("male_count"),
            r.get("female_count"),
            r.get("total_students"),
        ]
        for r in (census.get("enrollment_by_grade") or [])
    ]
    rows.append([])
    rows.append(["CLASSROOMS", census["facilities"]["classrooms"], "DENSITY", census["facilities"]["classroom_density"], "STAFF", census["staffing"]["total_staff"]])
    return _build_safe_xlsx(sheet_title="Annual Census", headers=headers, rows=rows, rtl=is_ar)


def export_civil_service_attendance_xlsx(rows_data: list[dict[str, Any]], *, locale: str = "ar") -> bytes:
    is_ar = locale != "en"
    headers = (
        ["الرقم الوظيفي", "الاسم الكامل", "المسمى الوظيفي", "نوع العقد", "الدرجة الوظيفية", "أيام الحضور", "أيام الغياب", "دقائق التأخير", "النصاب الأسبوعي"]
        if is_ar
        else ["Employee Code", "Full Name", "Designation", "Contract Type", "Civil Service Grade", "Present Days", "Absent Days", "Late Minutes", "Max Weekly Periods"]
    )
    rows = [
        [
            r.get("employee_code"),
            r.get("full_name_ar" if is_ar else "full_name_en"),
            r.get("designation_ar" if is_ar else "designation_en"),
            r.get("contract_type"),
            r.get("civil_service_grade"),
            r.get("present_days"),
            r.get("absent_days"),
            r.get("late_minutes"),
            r.get("max_weekly_periods"),
        ]
        for r in rows_data
    ]
    return _build_safe_xlsx(sheet_title="Civil Service", headers=headers, rows=rows, rtl=is_ar)
