"""Adaptive Student 30-Day Attendance Matrix & University/Institute Lecture Deprivation (DN) Router (Phase P3)."""
from __future__ import annotations

import calendar
import csv
import html
import io
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, get_current_user, has_permission, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import render_branded_pdf

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))

attendance_matrix_router = APIRouter(
    prefix="/api/v1/academics",
    tags=["Adaptive Attendance Matrix & Lecture Deprivation (DN)"],
)

_YM_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def _parse_year_month(year_month: str) -> tuple[int, int, date, date, int]:
    m = _YM_RE.match((year_month or "").strip())
    if not m:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="year_month must match YYYY-MM (e.g. 2026-10).",
        )
    yr, mo = int(m.group(1)), int(m.group(2))
    days_in_month = calendar.monthrange(yr, mo)[1]
    return yr, mo, date(yr, mo, 1), date(yr, mo, days_in_month), days_in_month


def _status_code_short(st: str | None) -> str:
    return {
        "PRESENT": "P",
        "LATE": "L",
        "ABSENT": "A",
        "EXCUSED": "E",
        "EXCUSED_MEDICAL": "E",
    }.get((st or "").upper(), "")


def _assert_lecture_perm(user: AuthenticatedUser, *candidates: str) -> None:
    if any(has_permission(user.permissions, p) for p in candidates):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Missing required permission (one of: {', '.join(candidates)}).",
    )


# ------------------------------------------------------------------
# 1. Student 30/31-Day Monthly Presence Matrix + XLSX/CSV/PDF Export
# ------------------------------------------------------------------
async def _build_student_monthly_matrix(
    db: AsyncSession,
    *,
    year_month: str,
    program_grade_id: UUID | None = None,
    section_id: UUID | None = None,
    campus_id: UUID | None = None,
) -> dict[str, Any]:
    yr, mo, start_d, end_d, days_in_month = _parse_year_month(year_month)

    stu_conds = ["s.status = 'ACTIVE'"]
    params: dict[str, Any] = {"start_d": start_d, "end_d": end_d}
    if program_grade_id is not None:
        stu_conds.append("se.program_grade_id = CAST(:pg_id AS uuid)")
        params["pg_id"] = str(program_grade_id)
    if section_id is not None:
        stu_conds.append("se.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if campus_id is not None:
        stu_conds.append("se.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)

    students = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS student_id, s.admission_no,
                       s.full_name_ar, s.full_name_en,
                       s.biometric_enroll_id, s.rfid_card_uid,
                       se.program_grade_id::text AS program_grade_id,
                       se.section_id::text AS section_id,
                       COALESCE(pg.name_ar, '') AS program_name_ar,
                       COALESCE(pg.name_en, '') AS program_name_en,
                       COALESCE(sec.name_ar, '') AS section_name_ar,
                       COALESCE(sec.name_en, '') AS section_name_en
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id, program_grade_id, section_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY (enrollment_status = 'ENROLLED') DESC, enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN sections sec ON sec.id = se.section_id
                WHERE {' AND '.join(stu_conds)}
                ORDER BY s.admission_no ASC, s.full_name_en ASC
                LIMIT 600
                """
            ),
            params,
        )
    ).mappings().all()

    student_ids = [s["student_id"] for s in students]
    att_map: dict[tuple[str, int], dict[str, Any]] = {}
    if student_ids:
        att_rows = (
            await db.execute(
                text(
                    """
                    SELECT student_id::text AS student_id,
                           EXTRACT(DAY FROM attendance_date)::int AS day_num,
                           status, check_in_method, check_in_time
                    FROM student_attendance
                    WHERE student_id = ANY(CAST(:sids AS uuid[]))
                      AND attendance_date BETWEEN :start_d AND :end_d
                      AND timetable_slot_id IS NULL
                    ORDER BY attendance_date ASC
                    """
                ),
                {"sids": student_ids, "start_d": start_d, "end_d": end_d},
            )
        ).mappings().all()
        for r in att_rows:
            att_map[(r["student_id"], int(r["day_num"]))] = dict(r)

    rows_out: list[dict[str, Any]] = []
    pct_sum = 0.0
    for st in students:
        sid = st["student_id"]
        daily_statuses: dict[str, str] = {}
        daily_details: dict[str, dict[str, Any]] = {}
        present_cnt = 0
        late_cnt = 0
        absent_cnt = 0
        excused_cnt = 0
        for d_num in range(1, days_in_month + 1):
            d_key = f"{d_num:02d}"
            rec = att_map.get((sid, d_num))
            if rec:
                stt = str(rec["status"]).upper()
                daily_statuses[d_key] = _status_code_short(stt)
                daily_details[d_key] = {
                    "status": stt,
                    "method": rec.get("check_in_method") or "MANUAL",
                    "check_in_time": rec["check_in_time"].isoformat()
                    if hasattr(rec.get("check_in_time"), "isoformat")
                    else None,
                }
                if stt == "PRESENT":
                    present_cnt += 1
                elif stt == "LATE":
                    late_cnt += 1
                elif stt == "ABSENT":
                    absent_cnt += 1
                elif stt == "EXCUSED":
                    excused_cnt += 1
            else:
                daily_statuses[d_key] = ""

        recorded_days = present_cnt + late_cnt + absent_cnt + excused_cnt
        att_pct = (
            round(((present_cnt + late_cnt + excused_cnt) / recorded_days) * 100.0, 2)
            if recorded_days > 0
            else 0.0
        )
        pct_sum += att_pct
        rows_out.append(
            {
                **dict(st),
                "daily_statuses": daily_statuses,
                "daily_details": daily_details,
                "present_count": present_cnt,
                "late_count": late_cnt,
                "absent_count": absent_cnt,
                "excused_count": excused_cnt,
                "recorded_days": recorded_days,
                "attendance_pct": att_pct,
            }
        )

    return {
        "year_month": year_month,
        "year": yr,
        "month": mo,
        "days_in_month": days_in_month,
        "days": list(range(1, days_in_month + 1)),
        "total_students": len(rows_out),
        "avg_attendance_pct": round(pct_sum / len(rows_out), 2) if rows_out else 0.0,
        "rows": rows_out,
    }


@attendance_matrix_router.get("/attendance/monthly-matrix")
async def get_student_monthly_attendance_matrix(
    year_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _build_student_monthly_matrix(
        db,
        year_month=year_month,
        program_grade_id=program_grade_id,
        section_id=section_id,
        campus_id=campus_id,
    )


@attendance_matrix_router.get("/attendance/monthly-matrix/export")
async def export_student_monthly_attendance_matrix(
    request: Request,
    year_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    format: Literal["xlsx", "csv", "pdf"] = Query(default="xlsx"),
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    matrix = await _build_student_monthly_matrix(
        db,
        year_month=year_month,
        program_grade_id=program_grade_id,
        section_id=section_id,
        campus_id=campus_id,
    )
    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"
    days = matrix["days"]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        headers = [
            "الرقم الأكاديمي / القيد" if is_ar else "Admission No",
            "اسم الطالب" if is_ar else "Student Name",
            "رقم البصمة" if is_ar else "Biometric ID",
            *[f"{d:02d}" for d in days],
            "حاضر" if is_ar else "Present",
            "متأخر" if is_ar else "Late",
            "غائب" if is_ar else "Absent",
            "النسبة %" if is_ar else "Attendance %",
        ]
        writer.writerow(headers)
        for r in matrix["rows"]:
            writer.writerow(
                [
                    r["admission_no"],
                    r["full_name_ar"] if is_ar else r["full_name_en"],
                    r.get("biometric_enroll_id") or "",
                    *[r["daily_statuses"].get(f"{d:02d}", "") for d in days],
                    r["present_count"],
                    r["late_count"],
                    r["absent_count"],
                    r["attendance_pct"],
                ]
            )
        return Response(
            content=("\ufeff" + buf.getvalue()).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="student_attendance_matrix_{year_month}.csv"'},
        )

    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = f"Attendance {year_month}"
        ws.views.sheetView[0].rightToLeft = is_ar

        hdr_fill = PatternFill("solid", fgColor="1E3A8A")
        hdr_font = Font(bold=True, color="FFFFFF", size=10)
        headers = [
            "الرقم الأكاديمي" if is_ar else "ID",
            "اسم الطالب" if is_ar else "Student Name",
            "البصمة" if is_ar else "Enroll ID",
            *[f"{d:02d}" for d in days],
            "حاضر" if is_ar else "P",
            "متأخر" if is_ar else "L",
            "غائب" if is_ar else "A",
            "النسبة %" if is_ar else "%",
        ]
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")

        for r in matrix["rows"]:
            ws.append(
                [
                    r["admission_no"],
                    r["full_name_ar"] if is_ar else r["full_name_en"],
                    r.get("biometric_enroll_id") or "",
                    *[r["daily_statuses"].get(f"{d:02d}", "") for d in days],
                    r["present_count"],
                    r["late_count"],
                    r["absent_count"],
                    r["attendance_pct"],
                ]
            )
        ws.column_dimensions["A"].width = 16
        ws.column_dimensions["B"].width = 28
        ws.column_dimensions["C"].width = 12

        out = io.BytesIO()
        wb.save(out)
        return Response(
            content=out.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="student_attendance_matrix_{year_month}.xlsx"'},
        )

    # PDF via WeasyPrint branded engine
    day_ths = "".join(f"<th style='padding:2px;font-size:8px;text-align:center;'>{d:02d}</th>" for d in days)
    tr_html = []
    for r in matrix["rows"]:
        cells = "".join(
            f"<td style='padding:2px;font-size:8px;text-align:center;border:1px solid #cbd5e1;'>{html.escape(r['daily_statuses'].get(f'{d:02d}', ''))}</td>"
            for d in days
        )
        tr_html.append(
            f"<tr>"
            f"<td style='padding:3px;font-size:9px;border:1px solid #cbd5e1;font-family:monospace;'>{html.escape(str(r['admission_no']))}</td>"
            f"<td style='padding:3px;font-size:9px;border:1px solid #cbd5e1;'>{html.escape(str(r['full_name_ar'] if is_ar else r['full_name_en']))}</td>"
            f"{cells}"
            f"<td style='padding:3px;font-size:9px;text-align:center;border:1px solid #cbd5e1;font-weight:700;'>{r['present_count']}</td>"
            f"<td style='padding:3px;font-size:9px;text-align:center;border:1px solid #cbd5e1;color:#b45309;font-weight:700;'>{r['late_count']}</td>"
            f"<td style='padding:3px;font-size:9px;text-align:center;border:1px solid #cbd5e1;color:#be123c;font-weight:700;'>{r['absent_count']}</td>"
            f"<td style='padding:3px;font-size:9px;text-align:center;border:1px solid #cbd5e1;font-weight:700;'>{r['attendance_pct']}%</td>"
            f"</tr>"
        )
    body_html = (
        f"<div style='margin-top:8px;overflow-x:auto;'>"
        f"<table style='width:100%;border-collapse:collapse;'>"
        f"<thead><tr style='background:#1e3a8a;color:#fff;'>"
        f"<th style='padding:4px;font-size:9px;'>{'الرقم' if is_ar else 'ID'}</th>"
        f"<th style='padding:4px;font-size:9px;'>{'الاسم' if is_ar else 'Student'}</th>"
        f"{day_ths}"
        f"<th style='padding:4px;font-size:9px;'>{'ح' if is_ar else 'P'}</th>"
        f"<th style='padding:4px;font-size:9px;'>{'ت' if is_ar else 'L'}</th>"
        f"<th style='padding:4px;font-size:9px;'>{'غ' if is_ar else 'A'}</th>"
        f"<th style='padding:4px;font-size:9px;'>%</th>"
        f"</tr></thead><tbody>{''.join(tr_html)}</tbody></table></div>"
    )
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="MONTHLY_ATTENDANCE_MATRIX",
        title_en=f"Monthly Student Attendance Matrix ({year_month})",
        title_ar=f"كشف الحضور والغياب الشهري ({year_month})",
        subtitle_en=f"Total Students: {matrix['total_students']} • Average Attendance: {matrix['avg_attendance_pct']}%",
        subtitle_ar=f"عدد الطلاب: {matrix['total_students']} • متوسط نسبة الحضور: {matrix['avg_attendance_pct']}%",
        locale=eff_locale,
        issued_to=tenant.branding_config.get("brand_name_ar" if is_ar else "brand_name_en", tenant.slug),
        document_no=f"ATT-MAT-{year_month}",
        body_html=body_html,
        include_signatures=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={"year_month": year_month, "total_students": matrix["total_students"]},
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="student_attendance_matrix_{year_month}.pdf"'},
    )


# ------------------------------------------------------------------
# 2. University / Institute Course Lecture Sessions & Roll-Call
# ------------------------------------------------------------------
class LectureSessionCreate(BaseModel):
    subject_course_id: UUID | None = None
    lms_course_id: UUID | None = None
    program_grade_id: UUID | None = None
    section_id: UUID | None = None
    instructor_user_id: UUID | None = None
    live_session_id: UUID | None = None
    session_date: date
    session_type: Literal["LECTURE", "LAB", "TUTORIAL", "SEMINAR"] = "LECTURE"
    topic_title: str | None = Field(default=None, max_length=240)
    contact_hours: Decimal = Field(default=Decimal("2.00"), gt=Decimal("0"), le=Decimal("12"))
    first_warning_pct: Decimal = Field(default=Decimal("15.00"), gt=Decimal("0"), lt=Decimal("100"))
    max_absence_deprivation_pct: Decimal = Field(default=Decimal("25.00"), gt=Decimal("0"), le=Decimal("100"))


class LectureSessionPatch(BaseModel):
    session_date: date | None = None
    session_type: Literal["LECTURE", "LAB", "TUTORIAL", "SEMINAR"] | None = None
    topic_title: str | None = Field(default=None, max_length=240)
    contact_hours: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("12"))
    live_session_id: UUID | None = None
    first_warning_pct: Decimal | None = Field(default=None, gt=Decimal("0"), lt=Decimal("100"))
    max_absence_deprivation_pct: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("100"))


class LectureRecordItem(BaseModel):
    student_id: UUID
    status: Literal["PRESENT", "ABSENT", "LATE", "EXCUSED_MEDICAL"]
    source: str = Field(default="MANUAL", max_length=24)
    excuse_note: str | None = Field(default=None, max_length=500)


class LectureBulkMarkPayload(BaseModel):
    mark_all_present: bool = False
    exceptions: list[LectureRecordItem] = Field(default_factory=list)
    records: list[LectureRecordItem] = Field(default_factory=list)


class LectureSyncBiometricsPayload(BaseModel):
    device_id: UUID | None = None
    mark_missing_absent: bool = True


class LectureSyncLivePayload(BaseModel):
    live_session_id: UUID | None = None
    mark_missing_absent: bool = True


async def _load_session_enrolled_students(db: AsyncSession, sess: dict[str, Any]) -> list[dict[str, Any]]:
    """Resolves enrolled students for a lecture session (by section -> program -> active cohort)."""
    conds = ["s.status = 'ACTIVE'"]
    params: dict[str, Any] = {}
    if sess.get("section_id"):
        conds.append("se.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = sess["section_id"]
    elif sess.get("program_grade_id"):
        conds.append("se.program_grade_id = CAST(:pg_id AS uuid)")
        params["pg_id"] = sess["program_grade_id"]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS student_id, s.admission_no,
                       s.full_name_ar, s.full_name_en,
                       s.biometric_enroll_id, s.rfid_card_uid
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT program_grade_id, section_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY (enrollment_status = 'ENROLLED') DESC, enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                WHERE {' AND '.join(conds)}
                ORDER BY s.admission_no ASC
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@attendance_matrix_router.get("/lecture-attendance/sessions")
async def list_lecture_attendance_sessions(
    subject_course_id: UUID | None = Query(default=None),
    lms_course_id: UUID | None = Query(default=None),
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _assert_lecture_perm(current_user, "attendance.lectures.read", "attendance.lectures.*", "attendance.summary.read")

    conds = ["1=1"]
    params: dict[str, Any] = {}
    if subject_course_id:
        conds.append("cs.subject_course_id = CAST(:sc_id AS uuid)")
        params["sc_id"] = str(subject_course_id)
    if lms_course_id:
        conds.append("cs.lms_course_id = CAST(:lc_id AS uuid)")
        params["lc_id"] = str(lms_course_id)
    if program_grade_id:
        conds.append("cs.program_grade_id = CAST(:pg_id AS uuid)")
        params["pg_id"] = str(program_grade_id)
    if section_id:
        conds.append("cs.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT cs.id::text AS id,
                       cs.subject_course_id::text AS subject_course_id,
                       cs.lms_course_id::text AS lms_course_id,
                       cs.program_grade_id::text AS program_grade_id,
                       cs.section_id::text AS section_id,
                       cs.instructor_user_id::text AS instructor_user_id,
                       cs.live_session_id::text AS live_session_id,
                       cs.session_date::text AS session_date,
                       cs.session_type, cs.topic_title,
                       cs.contact_hours::float AS contact_hours,
                       cs.first_warning_pct::float AS first_warning_pct,
                       cs.max_absence_deprivation_pct::float AS max_absence_deprivation_pct,
                       COALESCE(sc.code, lc.code, 'COURSE') AS course_code,
                       COALESCE(sc.name_ar, lc.title_ar, 'مقرر دراسي') AS course_name_ar,
                       COALESCE(sc.name_en, lc.title_en, 'Course') AS course_name_en,
                       COALESCE(pg.name_ar, '') AS program_name_ar,
                       COALESCE(sec.name_ar, '') AS section_name_ar,
                       COALESCE(u.full_name_ar, u.full_name_en, '') AS instructor_name,
                       (SELECT COUNT(*)::int FROM course_lecture_attendance_records r WHERE r.session_id = cs.id) AS total_marked,
                       (SELECT COUNT(*)::int FROM course_lecture_attendance_records r WHERE r.session_id = cs.id AND r.status IN ('PRESENT','LATE')) AS present_count,
                       (SELECT COUNT(*)::int FROM course_lecture_attendance_records r WHERE r.session_id = cs.id AND r.status = 'ABSENT') AS absent_count,
                       cs.created_at
                FROM course_lecture_attendance_sessions cs
                LEFT JOIN subjects_courses sc ON sc.id = cs.subject_course_id
                LEFT JOIN lms_courses lc ON lc.id = cs.lms_course_id
                LEFT JOIN programs_or_grades pg ON pg.id = cs.program_grade_id
                LEFT JOIN sections sec ON sec.id = cs.section_id
                LEFT JOIN users u ON u.id = cs.instructor_user_id
                WHERE {' AND '.join(conds)}
                ORDER BY cs.session_date DESC, cs.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@attendance_matrix_router.post("/lecture-attendance/sessions", status_code=status.HTTP_201_CREATED)
async def create_lecture_attendance_session(
    payload: LectureSessionCreate,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO course_lecture_attendance_sessions (
                    subject_course_id, lms_course_id, program_grade_id, section_id,
                    instructor_user_id, live_session_id, session_date, session_type,
                    topic_title, contact_hours, first_warning_pct, max_absence_deprivation_pct
                )
                VALUES (
                    CAST(:sc_id AS uuid), CAST(:lc_id AS uuid), CAST(:pg_id AS uuid), CAST(:sec_id AS uuid),
                    CAST(:inst_id AS uuid), CAST(:live_id AS uuid), :sdate, :stype,
                    :topic, :chours, :w1, :dn_pct
                )
                RETURNING id::text AS id, subject_course_id::text AS subject_course_id,
                          lms_course_id::text AS lms_course_id, program_grade_id::text AS program_grade_id,
                          section_id::text AS section_id, instructor_user_id::text AS instructor_user_id,
                          live_session_id::text AS live_session_id, session_date::text AS session_date,
                          session_type, topic_title, contact_hours::float AS contact_hours,
                          first_warning_pct::float AS first_warning_pct,
                          max_absence_deprivation_pct::float AS max_absence_deprivation_pct, created_at
                """
            ),
            {
                "sc_id": str(payload.subject_course_id) if payload.subject_course_id else None,
                "lc_id": str(payload.lms_course_id) if payload.lms_course_id else None,
                "pg_id": str(payload.program_grade_id) if payload.program_grade_id else None,
                "sec_id": str(payload.section_id) if payload.section_id else None,
                "inst_id": str(payload.instructor_user_id) if payload.instructor_user_id else current_user.user_id,
                "live_id": str(payload.live_session_id) if payload.live_session_id else None,
                "sdate": payload.session_date,
                "stype": payload.session_type,
                "topic": payload.topic_title.strip() if payload.topic_title else None,
                "chours": payload.contact_hours,
                "w1": payload.first_warning_pct,
                "dn_pct": payload.max_absence_deprivation_pct,
            },
        )
    ).mappings().one()
    await db.commit()
    item = dict(row)
    if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
        item["created_at"] = item["created_at"].isoformat()
    return item


@attendance_matrix_router.patch("/lecture-attendance/sessions/{session_id}")
async def update_lecture_attendance_session(
    session_id: UUID,
    payload: LectureSessionPatch,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")
    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(session_id)}
    for col in ("session_date", "session_type", "topic_title", "contact_hours", "first_warning_pct", "max_absence_deprivation_pct"):
        v = getattr(payload, col)
        if v is not None:
            sets.append(f"{col} = :{col}")
            params[col] = v.strip() if isinstance(v, str) else v
    if payload.live_session_id is not None:
        sets.append("live_session_id = CAST(:live_id AS uuid)")
        params["live_id"] = str(payload.live_session_id)

    row = (
        await db.execute(
            text(
                f"""
                UPDATE course_lecture_attendance_sessions
                SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, session_date::text AS session_date,
                          session_type, topic_title, contact_hours::float AS contact_hours,
                          first_warning_pct::float AS first_warning_pct,
                          max_absence_deprivation_pct::float AS max_absence_deprivation_pct
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")
    await db.commit()
    return dict(row)


@attendance_matrix_router.delete("/lecture-attendance/sessions/{session_id}")
async def delete_lecture_attendance_session(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")
    deleted = (
        await db.execute(
            text("DELETE FROM course_lecture_attendance_sessions WHERE id = CAST(:id AS uuid) RETURNING id::text"),
            {"id": str(session_id)},
        )
    ).scalar_one_or_none()
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")
    await db.commit()
    return {"status": "deleted", "id": deleted}


@attendance_matrix_router.get("/lecture-attendance/sessions/{session_id}/roster")
async def get_lecture_session_roster(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_lecture_perm(current_user, "attendance.lectures.read", "attendance.lectures.*", "attendance.summary.read")
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, subject_course_id::text AS subject_course_id,
                       lms_course_id::text AS lms_course_id, program_grade_id::text AS program_grade_id,
                       section_id::text AS section_id, live_session_id::text AS live_session_id,
                       session_date::text AS session_date, session_type, topic_title
                FROM course_lecture_attendance_sessions
                WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")

    enrolled = await _load_session_enrolled_students(db, dict(sess))
    saved_rows = (
        await db.execute(
            text(
                """
                SELECT student_id::text AS student_id, status, source, excuse_note
                FROM course_lecture_attendance_records
                WHERE session_id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(session_id)},
        )
    ).mappings().all()
    saved_map = {r["student_id"]: dict(r) for r in saved_rows}

    roster = []
    seen_ids: set[str] = set()
    for st in enrolled:
        sid = st["student_id"]
        seen_ids.add(sid)
        rec = saved_map.get(sid)
        roster.append(
            {
                **st,
                "status": rec["status"] if rec else None,
                "source": rec["source"] if rec else None,
                "excuse_note": rec["excuse_note"] if rec else None,
            }
        )

    # Also include any marked student not in current section filter
    missing_ids = [sid for sid in saved_map if sid not in seen_ids]
    if missing_ids:
        extra_stus = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS student_id, admission_no, full_name_ar, full_name_en,
                           biometric_enroll_id, rfid_card_uid
                    FROM students WHERE id = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"ids": missing_ids},
            )
        ).mappings().all()
        for st in extra_stus:
            rec = saved_map[st["student_id"]]
            roster.append({**dict(st), **rec})

    return {"session": dict(sess), "roster": roster}


async def _enqueue_deprivation_alerts_for_session(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    session_id: str,
    affected_student_ids: list[str],
    background_tasks: BackgroundTasks | None = None,
) -> int:
    """Checks updated absence ratios for affected students and queues WARNING_15 / DEPRIVED_DN alerts."""
    if not affected_student_ids:
        return 0
    try:
        from app.modules.communications.notification_engine import enqueue_domain_event_notifications

        async with db.begin_nested():
            sess_meta = (
                await db.execute(
                    text(
                        """
                        SELECT cs.subject_course_id::text AS subject_course_id,
                               cs.lms_course_id::text AS lms_course_id,
                               COALESCE(sc.name_ar, lc.title_ar, 'المقرر') AS course_name_ar,
                               COALESCE(sc.name_en, lc.title_en, 'Course') AS course_name_en
                        FROM course_lecture_attendance_sessions cs
                        LEFT JOIN subjects_courses sc ON sc.id = cs.subject_course_id
                        LEFT JOIN lms_courses lc ON lc.id = cs.lms_course_id
                        WHERE cs.id = CAST(:sid AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"sid": session_id},
                )
            ).mappings().first()
            if not sess_meta:
                return 0

            report = await build_deprivation_report(
                db,
                subject_course_id=UUID(sess_meta["subject_course_id"]) if sess_meta["subject_course_id"] else None,
                lms_course_id=UUID(sess_meta["lms_course_id"]) if sess_meta["lms_course_id"] else None,
                allowed_student_ids=affected_student_ids,
            )
            queued_total = 0
            for row in report.get("rows", []):
                dep = row.get("deprivation_status")
                if dep not in {"WARNING_15", "DEPRIVED_DN"}:
                    continue
                event_code = "ATTENDANCE_DEPRIVED_DN" if dep == "DEPRIVED_DN" else "ATTENDANCE_WARNING_15"
                stu_id = row["student_id"]
                already = (
                    await db.execute(
                        text(
                            """
                            SELECT 1 FROM notification_outbox
                            WHERE metadata_json->>'event_code' = :ev
                              AND metadata_json->>'student_id' = :stu
                              AND COALESCE(metadata_json->>'course_code', '') = :cc
                              AND created_at >= NOW() - INTERVAL '24 hours'
                            LIMIT 1
                            """
                        ),
                        {"ev": event_code, "stu": stu_id, "cc": str(row.get("course_code") or "")},
                    )
                ).scalar_one_or_none()
                if already:
                    continue

                contact = (
                    await db.execute(
                        text(
                            """
                            SELECT u.email, u.phone, s.emergency_contact_json->>'phone_whatsapp' AS wa_phone
                            FROM students s
                            LEFT JOIN users u ON u.id = s.user_id
                            WHERE s.id = CAST(:stu AS uuid)
                            LIMIT 1
                            """
                        ),
                        {"stu": stu_id},
                    )
                ).mappings().first()
                if not contact:
                    continue
                loc = tenant.default_locale or "ar"
                course_label = row.get("course_name_ar") if loc == "ar" else row.get("course_name_en")
                res = await enqueue_domain_event_notifications(
                    db,
                    tenant,
                    event_code=event_code,
                    email=contact.get("email"),
                    phone=contact.get("wa_phone") or contact.get("phone"),
                    locale=loc,
                    variables={
                        "student_name": row.get("full_name_ar") if loc == "ar" else row.get("full_name_en"),
                        "course_name": course_label or sess_meta["course_name_ar"],
                        "absence_pct": str(row.get("absence_percent") or 0),
                    },
                    metadata={
                        "student_id": stu_id,
                        "course_code": str(row.get("course_code") or ""),
                        "deprivation_status": dep,
                        "absence_percent": row.get("absence_percent"),
                    },
                    background_tasks=background_tasks,
                )
                queued_total += len(res)
        return queued_total
    except Exception:
        return 0


@attendance_matrix_router.post("/lecture-attendance/sessions/{session_id}/mark-bulk")
async def mark_lecture_attendance_bulk(
    session_id: UUID,
    payload: LectureBulkMarkPayload,
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """1-click 'Mark All Enrolled Students Present & Toggle Exceptions' or explicit bulk save."""
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, program_grade_id::text AS program_grade_id,
                       section_id::text AS section_id
                FROM course_lecture_attendance_sessions
                WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")

    to_save: dict[str, tuple[str, str, str | None]] = {}
    if payload.mark_all_present:
        enrolled = await _load_session_enrolled_students(db, dict(sess))
        for st in enrolled:
            to_save[st["student_id"]] = ("PRESENT", "MANUAL_BULK", None)

    for rec in payload.records:
        to_save[str(rec.student_id)] = (rec.status, rec.source or "MANUAL", rec.excuse_note)
    for exc in payload.exceptions:
        to_save[str(exc.student_id)] = (exc.status, exc.source or "MANUAL", exc.excuse_note)

    if not to_save:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No student records provided or enrolled for this session.",
        )

    counts = {"PRESENT": 0, "ABSENT": 0, "LATE": 0, "EXCUSED_MEDICAL": 0}
    for stu_id, (st_val, src_val, note_val) in to_save.items():
        await db.execute(
            text(
                """
                INSERT INTO course_lecture_attendance_records (
                    session_id, student_id, status, source, excuse_note, updated_at
                )
                VALUES (
                    CAST(:sess_id AS uuid), CAST(:stu_id AS uuid), :st, :src, :note, NOW()
                )
                ON CONFLICT (session_id, student_id) DO UPDATE
                SET status = EXCLUDED.status,
                    source = EXCLUDED.source,
                    excuse_note = EXCLUDED.excuse_note,
                    updated_at = NOW()
                """
            ),
            {
                "sess_id": str(session_id),
                "stu_id": stu_id,
                "st": st_val,
                "src": src_val,
                "note": note_val,
            },
        )
        if st_val in counts:
            counts[st_val] += 1

    absent_ids = [sid for sid, (st_val, _, _) in to_save.items() if st_val == "ABSENT"]
    alerts_queued = await _enqueue_deprivation_alerts_for_session(
        db,
        tenant,
        session_id=str(session_id),
        affected_student_ids=absent_ids,
        background_tasks=background_tasks,
    )

    await db.commit()
    return {
        "session_id": str(session_id),
        "saved_count": len(to_save),
        "summary": counts,
        "alerts_queued": alerts_queued,
    }


@attendance_matrix_router.post("/lecture-attendance/sessions/{session_id}/sync-biometrics")
async def sync_lecture_session_from_biometrics(
    session_id: UUID,
    payload: LectureSyncBiometricsPayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """1-click Sync from Biometric Hall Terminal Punches on the lecture session date."""
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, program_grade_id::text AS program_grade_id,
                       section_id::text AS section_id, session_date
                FROM course_lecture_attendance_sessions
                WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")

    enrolled = await _load_session_enrolled_students(db, dict(sess))
    enrolled_ids = {s["student_id"] for s in enrolled}

    conds = [
        "student_id IS NOT NULL",
        "(punch_timestamp AT TIME ZONE 'UTC')::date = :sdate",
    ]
    params: dict[str, Any] = {"sdate": sess["session_date"]}
    if payload.device_id:
        conds.append("device_id = CAST(:did AS uuid)")
        params["did"] = str(payload.device_id)

    punched_ids = set(
        (
            await db.execute(
                text(f"SELECT DISTINCT student_id::text FROM biometric_raw_punches WHERE {' AND '.join(conds)}"),
                params,
            )
        ).scalars().all()
    )

    present_synced = 0
    absent_synced = 0
    target_ids = enrolled_ids | punched_ids
    for sid in target_ids:
        if sid in punched_ids:
            st_val = "PRESENT"
            present_synced += 1
        elif payload.mark_missing_absent:
            st_val = "ABSENT"
            absent_synced += 1
        else:
            continue

        await db.execute(
            text(
                """
                INSERT INTO course_lecture_attendance_records (
                    session_id, student_id, status, source, updated_at
                )
                VALUES (CAST(:sess AS uuid), CAST(:stu AS uuid), :st, 'BIOMETRIC', NOW())
                ON CONFLICT (session_id, student_id) DO UPDATE
                SET status = EXCLUDED.status, source = 'BIOMETRIC', updated_at = NOW()
                """
            ),
            {"sess": str(session_id), "stu": sid, "st": st_val},
        )

    await db.commit()
    return {
        "session_id": str(session_id),
        "session_date": sess["session_date"].isoformat(),
        "present_synced": present_synced,
        "absent_synced": absent_synced,
    }


@attendance_matrix_router.post("/lecture-attendance/sessions/{session_id}/sync-live-classroom")
async def sync_lecture_session_from_live_classroom(
    session_id: UUID,
    payload: LectureSyncLivePayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """1-click Sync from Live Virtual Classroom (`lms_live_sessions` / `lms_live_attendance`)."""
    _assert_lecture_perm(current_user, "attendance.lectures.write", "attendance.lectures.*", "attendance.mark")
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, program_grade_id::text AS program_grade_id,
                       section_id::text AS section_id, live_session_id::text AS live_session_id
                FROM course_lecture_attendance_sessions
                WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found.")

    live_id = str(payload.live_session_id) if payload.live_session_id else sess["live_session_id"]
    if not live_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No live_session_id linked to this lecture session; specify live_session_id.",
        )

    if payload.live_session_id and str(payload.live_session_id) != sess["live_session_id"]:
        await db.execute(
            text(
                "UPDATE course_lecture_attendance_sessions SET live_session_id = CAST(:lid AS uuid), updated_at = NOW() WHERE id = CAST(:sid AS uuid)"
            ),
            {"lid": live_id, "sid": str(session_id)},
        )

    joined_ids = set(
        (
            await db.execute(
                text(
                    "SELECT DISTINCT student_id::text FROM lms_live_attendance WHERE live_session_id = CAST(:lid AS uuid)"
                ),
                {"lid": live_id},
            )
        ).scalars().all()
    )

    enrolled = await _load_session_enrolled_students(db, dict(sess))
    enrolled_ids = {s["student_id"] for s in enrolled}
    target_ids = enrolled_ids | joined_ids

    present_synced = 0
    absent_synced = 0
    for sid in target_ids:
        if sid in joined_ids:
            st_val = "PRESENT"
            present_synced += 1
        elif payload.mark_missing_absent:
            st_val = "ABSENT"
            absent_synced += 1
        else:
            continue

        await db.execute(
            text(
                """
                INSERT INTO course_lecture_attendance_records (
                    session_id, student_id, status, source, updated_at
                )
                VALUES (CAST(:sess AS uuid), CAST(:stu AS uuid), :st, 'LIVE_CLASSROOM', NOW())
                ON CONFLICT (session_id, student_id) DO UPDATE
                SET status = EXCLUDED.status, source = 'LIVE_CLASSROOM', updated_at = NOW()
                """
            ),
            {"sess": str(session_id), "stu": sid, "st": st_val},
        )

    await db.commit()
    return {
        "session_id": str(session_id),
        "live_session_id": live_id,
        "present_synced": present_synced,
        "absent_synced": absent_synced,
    }


# ------------------------------------------------------------------
# 3. Deterministic Deprivation (DN) Report & Exports
# ------------------------------------------------------------------
def compute_deprivation_status(
    *,
    absence_percent: float,
    first_warning_pct: float = 15.0,
    max_absence_deprivation_pct: float = 25.0,
) -> str:
    if absence_percent >= max_absence_deprivation_pct:
        return "DEPRIVED_DN"
    if absence_percent >= first_warning_pct:
        return "WARNING_15"
    return "GOOD_STANDING"


async def build_deprivation_report(
    db: AsyncSession,
    *,
    subject_course_id: UUID | None = None,
    lms_course_id: UUID | None = None,
    program_grade_id: UUID | None = None,
    student_id: UUID | None = None,
    allowed_student_ids: list[str] | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if subject_course_id:
        conds.append("cs.subject_course_id = CAST(:sc_id AS uuid)")
        params["sc_id"] = str(subject_course_id)
    if lms_course_id:
        conds.append("cs.lms_course_id = CAST(:lc_id AS uuid)")
        params["lc_id"] = str(lms_course_id)
    if program_grade_id:
        conds.append("cs.program_grade_id = CAST(:pg_id AS uuid)")
        params["pg_id"] = str(program_grade_id)
    if student_id:
        conds.append("r.student_id = CAST(:stu_id AS uuid)")
        params["stu_id"] = str(student_id)
    if allowed_student_ids is not None:
        if not allowed_student_ids:
            return {
                "summary": {"total_rows": 0, "good_standing": 0, "warning_15": 0, "deprived_dn": 0},
                "rows": [],
            }
        conds.append("r.student_id = ANY(CAST(:allowed_sids AS uuid[]))")
        params["allowed_sids"] = allowed_student_ids

    raw_rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    r.student_id::text AS student_id,
                    s.admission_no,
                    s.full_name_ar,
                    s.full_name_en,
                    COALESCE(cs.subject_course_id::text, cs.lms_course_id::text, 'UNASSIGNED') AS course_key,
                    cs.subject_course_id::text AS subject_course_id,
                    cs.lms_course_id::text AS lms_course_id,
                    COALESCE(sc.code, lc.code, 'COURSE') AS course_code,
                    COALESCE(sc.name_ar, lc.title_ar, 'مقرر دراسي') AS course_name_ar,
                    COALESCE(sc.name_en, lc.title_en, 'Course') AS course_name_en,
                    COUNT(*)::int AS total_sessions,
                    SUM(CASE WHEN r.status = 'PRESENT' THEN 1 ELSE 0 END)::int AS present_sessions,
                    SUM(CASE WHEN r.status = 'LATE' THEN 1 ELSE 0 END)::int AS late_sessions,
                    SUM(CASE WHEN r.status = 'ABSENT' THEN 1 ELSE 0 END)::int AS absent_sessions,
                    SUM(CASE WHEN r.status = 'EXCUSED_MEDICAL' THEN 1 ELSE 0 END)::int AS excused_sessions,
                    MIN(cs.first_warning_pct)::float AS first_warning_pct,
                    MIN(cs.max_absence_deprivation_pct)::float AS max_absence_deprivation_pct
                FROM course_lecture_attendance_records r
                JOIN course_lecture_attendance_sessions cs ON cs.id = r.session_id
                JOIN students s ON s.id = r.student_id
                LEFT JOIN subjects_courses sc ON sc.id = cs.subject_course_id
                LEFT JOIN lms_courses lc ON lc.id = cs.lms_course_id
                WHERE {' AND '.join(conds)}
                GROUP BY
                    r.student_id, s.admission_no, s.full_name_ar, s.full_name_en,
                    cs.subject_course_id, cs.lms_course_id,
                    sc.code, sc.name_ar, sc.name_en, lc.code, lc.title_ar, lc.title_en
                ORDER BY
                    (SUM(CASE WHEN r.status = 'ABSENT' THEN 1 ELSE 0 END)::float / GREATEST(COUNT(*), 1)) DESC,
                    s.admission_no ASC
                """
            ),
            params,
        )
    ).mappings().all()

    rows_out: list[dict[str, Any]] = []
    counts = {"total_rows": 0, "good_standing": 0, "warning_15": 0, "deprived_dn": 0}
    for r in raw_rows:
        total_s = int(r["total_sessions"] or 0)
        absent_s = int(r["absent_sessions"] or 0)
        excused_s = int(r["excused_sessions"] or 0)
        present_s = int(r["present_sessions"] or 0)
        late_s = int(r["late_sessions"] or 0)
        w1 = float(r["first_warning_pct"] if r["first_warning_pct"] is not None else 15.0)
        dn_thr = float(r["max_absence_deprivation_pct"] if r["max_absence_deprivation_pct"] is not None else 25.0)
        abs_pct = float(
            (Decimal(absent_s) * Decimal("100") / Decimal(total_s)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ) if total_s > 0 else 0.0

        dep_status = compute_deprivation_status(
            absence_percent=abs_pct,
            first_warning_pct=w1,
            max_absence_deprivation_pct=dn_thr,
        )
        if status_filter and dep_status != status_filter:
            continue

        counts["total_rows"] += 1
        if dep_status == "DEPRIVED_DN":
            counts["deprived_dn"] += 1
        elif dep_status == "WARNING_15":
            counts["warning_15"] += 1
        else:
            counts["good_standing"] += 1

        rows_out.append(
            {
                "student_id": r["student_id"],
                "admission_no": r["admission_no"],
                "full_name_ar": r["full_name_ar"],
                "full_name_en": r["full_name_en"],
                "subject_course_id": r["subject_course_id"],
                "lms_course_id": r["lms_course_id"],
                "course_code": r["course_code"],
                "course_name_ar": r["course_name_ar"],
                "course_name_en": r["course_name_en"],
                "total_sessions": total_s,
                "present_sessions": present_s,
                "late_sessions": late_s,
                "absent_sessions": absent_s,
                "excused_sessions": excused_s,
                "absence_percent": abs_pct,
                "first_warning_pct": w1,
                "max_absence_deprivation_pct": dn_thr,
                "deprivation_status": dep_status,
                "status_label_ar": (
                    "محروم من الامتحان (DN)"
                    if dep_status == "DEPRIVED_DN"
                    else "إنذار غياب (15%+)"
                    if dep_status == "WARNING_15"
                    else "منتظم"
                ),
                "status_label_en": (
                    "Deprived (DN)"
                    if dep_status == "DEPRIVED_DN"
                    else "Absence Warning (15%+)"
                    if dep_status == "WARNING_15"
                    else "Good Standing"
                ),
            }
        )

    return {"summary": counts, "rows": rows_out}


async def _resolve_portal_allowed_student_ids(
    db: AsyncSession, current_user: AuthenticatedUser
) -> list[str] | None:
    """Returns None for admin/staff (unrestricted), or list of owned student IDs for students/parents."""
    if any(
        has_permission(current_user.permissions, p)
        for p in ("attendance.lectures.write", "attendance.mark", "attendance.summary.read", "sis.students.read")
    ):
        return None

    own_ids = set(
        (
            await db.execute(
                text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid)"),
                {"uid": current_user.user_id},
            )
        ).scalars().all()
    )
    child_ids = set(
        (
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
    )
    return sorted(own_ids | child_ids)


@attendance_matrix_router.get("/lecture-attendance/deprivation-report")
async def get_lecture_deprivation_report(
    subject_course_id: UUID | None = Query(default=None),
    lms_course_id: UUID | None = Query(default=None),
    program_grade_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    status_filter: Literal["GOOD_STANDING", "WARNING_15", "DEPRIVED_DN"] | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    allowed_sids = await _resolve_portal_allowed_student_ids(db, current_user)
    return await build_deprivation_report(
        db,
        subject_course_id=subject_course_id,
        lms_course_id=lms_course_id,
        program_grade_id=program_grade_id,
        student_id=student_id,
        allowed_student_ids=allowed_sids,
        status_filter=status_filter,
    )


@attendance_matrix_router.get("/lecture-attendance/deprivation-report/export")
async def export_lecture_deprivation_report(
    request: Request,
    format: Literal["xlsx", "csv", "pdf"] = Query(default="xlsx"),
    subject_course_id: UUID | None = Query(default=None),
    lms_course_id: UUID | None = Query(default=None),
    program_grade_id: UUID | None = Query(default=None),
    status_filter: Literal["GOOD_STANDING", "WARNING_15", "DEPRIVED_DN"] | None = Query(default=None),
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    _assert_lecture_perm(current_user, "attendance.lectures.read", "attendance.lectures.*", "attendance.summary.read")
    report = await build_deprivation_report(
        db,
        subject_course_id=subject_course_id,
        lms_course_id=lms_course_id,
        program_grade_id=program_grade_id,
        status_filter=status_filter,
    )
    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "الرقم الأكاديمي" if is_ar else "Academic ID",
                "اسم الطالب" if is_ar else "Student Name",
                "رمز المقرر" if is_ar else "Course Code",
                "المقرر" if is_ar else "Course",
                "إجمالي المحاضرات" if is_ar else "Total Sessions",
                "الغياب" if is_ar else "Absent",
                "غياب بعذر" if is_ar else "Excused",
                "نسبة الغياب %" if is_ar else "Absence %",
                "الحالة الأكاديمية" if is_ar else "Status",
            ]
        )
        for r in report["rows"]:
            writer.writerow(
                [
                    r["admission_no"],
                    r["full_name_ar"] if is_ar else r["full_name_en"],
                    r["course_code"],
                    r["course_name_ar"] if is_ar else r["course_name_en"],
                    r["total_sessions"],
                    r["absent_sessions"],
                    r["excused_sessions"],
                    r["absence_percent"],
                    r["status_label_ar"] if is_ar else r["status_label_en"],
                ]
            )
        return Response(
            content=("\ufeff" + buf.getvalue()).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="deprivation_dn_report.csv"'},
        )

    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Deprivation DN Report"
        ws.views.sheetView[0].rightToLeft = is_ar

        hdr_fill = PatternFill("solid", fgColor="991B1B")
        hdr_font = Font(bold=True, color="FFFFFF", size=10)
        headers = [
            "الرقم الأكاديمي" if is_ar else "Academic ID",
            "اسم الطالب" if is_ar else "Student Name",
            "رمز المقرر" if is_ar else "Course Code",
            "المقرر" if is_ar else "Course",
            "المحاضرات" if is_ar else "Total Sessions",
            "الغياب" if is_ar else "Absent",
            "بعذر" if is_ar else "Excused",
            "نسبة الغياب %" if is_ar else "Absence %",
            "الحالة (DN)" if is_ar else "Status",
        ]
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")

        for r in report["rows"]:
            ws.append(
                [
                    r["admission_no"],
                    r["full_name_ar"] if is_ar else r["full_name_en"],
                    r["course_code"],
                    r["course_name_ar"] if is_ar else r["course_name_en"],
                    r["total_sessions"],
                    r["absent_sessions"],
                    r["excused_sessions"],
                    r["absence_percent"],
                    r["status_label_ar"] if is_ar else r["status_label_en"],
                ]
            )
        out = io.BytesIO()
        wb.save(out)
        return Response(
            content=out.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="deprivation_dn_report.xlsx"'},
        )

    # PDF via WeasyPrint branded engine
    trs = []
    for r in report["rows"]:
        badge_bg = (
            "#fee2e2;color:#991b1b"
            if r["deprivation_status"] == "DEPRIVED_DN"
            else "#fef3c7;color:#92400e"
            if r["deprivation_status"] == "WARNING_15"
            else "#dcfce7;color:#166534"
        )
        trs.append(
            f"<tr>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;font-family:monospace;'>{html.escape(str(r['admission_no']))}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;'>{html.escape(str(r['full_name_ar'] if is_ar else r['full_name_en']))}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;'>{html.escape(str(r['course_code']))} — {html.escape(str(r['course_name_ar'] if is_ar else r['course_name_en']))}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;text-align:center;'>{r['total_sessions']}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;text-align:center;'>{r['absent_sessions']}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;text-align:center;'>{r['excused_sessions']}</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;text-align:center;font-weight:700;'>{r['absence_percent']}%</td>"
            f"<td style='padding:5px;border:1px solid #cbd5e1;text-align:center;'><span style='padding:2px 6px;border-radius:4px;font-weight:700;background:{badge_bg};'>{html.escape(str(r['status_label_ar'] if is_ar else r['status_label_en']))}</span></td>"
            f"</tr>"
        )
    body_html = (
        f"<table style='width:100%;border-collapse:collapse;font-size:10px;margin-top:8px;'>"
        f"<thead><tr style='background:#7f1d1d;color:#fff;'>"
        f"<th style='padding:6px;'>{'الرقم الأكاديمي' if is_ar else 'Academic ID'}</th>"
        f"<th style='padding:6px;'>{'اسم الطالب' if is_ar else 'Student'}</th>"
        f"<th style='padding:6px;'>{'المقرر الدراسي' if is_ar else 'Course'}</th>"
        f"<th style='padding:6px;'>{'المحاضرات' if is_ar else 'Sessions'}</th>"
        f"<th style='padding:6px;'>{'الغياب' if is_ar else 'Absent'}</th>"
        f"<th style='padding:6px;'>{'بعذر' if is_ar else 'Excused'}</th>"
        f"<th style='padding:6px;'>{'النسبة %' if is_ar else 'Absence %'}</th>"
        f"<th style='padding:6px;'>{'الحالة (DN)' if is_ar else 'Status'}</th>"
        f"</tr></thead><tbody>{''.join(trs)}</tbody></table>"
    )
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="DEPRIVATION_DN_REPORT",
        title_en="Course Absence Warnings & Exam Deprivation (DN) Report",
        title_ar="كشف نسب الغياب والإنذارات والحرمان DN",
        subtitle_en=f"Warnings (15%+): {report['summary']['warning_15']} • Deprived (DN >=25%): {report['summary']['deprived_dn']}",
        subtitle_ar=f"إنذارات الغياب (15%+): {report['summary']['warning_15']} • حالات الحرمان (DN 25%+): {report['summary']['deprived_dn']}",
        locale=eff_locale,
        issued_to=tenant.branding_config.get("brand_name_ar" if is_ar else "brand_name_en", tenant.slug),
        document_no=f"DN-RPT-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
        body_html=body_html,
        include_signatures=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata=report["summary"],
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="deprivation_dn_report.pdf"'},
    )
