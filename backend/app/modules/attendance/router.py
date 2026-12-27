"""Attendance & Behavior Router: Daily/Period Marking, QR/Mobile Check-In, Behavior Logs & ABSENCE_ALERT Outbox."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.communications.communications_service import (
    enqueue_templated_notification,
)

attendance_router = APIRouter(tags=["Attendance & Behavior"])


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class AttendanceEntryItem(BaseModel):
    student_id: UUID
    status: Literal["PRESENT", "ABSENT", "LATE", "EXCUSED"]
    check_in_method: Literal["MANUAL", "QR_SCAN", "BIOMETRIC", "MOBILE"] = "MANUAL"
    check_in_time: datetime | None = None


class BulkAttendancePayload(BaseModel):
    section_id: UUID
    attendance_date: date
    timetable_slot_id: UUID | None = None
    origin_node_id: str = Field(default="cloud", max_length=64)
    send_absence_alerts: bool = True
    entries: list[AttendanceEntryItem] = Field(..., min_length=1, max_length=500)


class QrCheckInPayload(BaseModel):
    qr_badge_token: str = Field(..., min_length=4, max_length=128)
    section_id: UUID | None = None
    timetable_slot_id: UUID | None = None
    attendance_date: date | None = None
    check_in_method: Literal["QR_SCAN", "MOBILE"] = "QR_SCAN"
    status: Literal["PRESENT", "LATE"] = "PRESENT"
    origin_node_id: str = Field(default="cloud", max_length=64)


class BehaviorLogCreate(BaseModel):
    student_id: UUID
    log_type: Literal["MERIT", "INFRACTION"]
    severity: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    points: int = Field(default=0, ge=-100, le=100)
    description_en: str = Field(..., min_length=3, max_length=1500)
    description_ar: str | None = Field(default=None, max_length=1500)
    notify_parent: bool = False


# ------------------------------------------------------------------
# Helpers: Upsert Attendance + Auto-Enqueue ABSENCE_ALERT
# ------------------------------------------------------------------
async def _upsert_attendance_row(
    db: AsyncSession,
    *,
    student_id: str,
    section_id: str,
    timetable_slot_id: str | None,
    attendance_date: date,
    att_status: str,
    check_in_method: str,
    check_in_time: datetime | None,
    recorded_by: str,
    origin_node_id: str,
) -> dict[str, Any]:
    """Upserts a daily (NULL slot) or period-wise attendance row without NULL-unique duplicates."""
    if timetable_slot_id:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_attendance (
                        student_id, section_id, timetable_slot_id, attendance_date,
                        status, check_in_method, check_in_time, recorded_by, origin_node_id
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:sec_id AS uuid), CAST(:slot_id AS uuid), :att_date,
                        :status, :method, :check_in_time, CAST(:rec_by AS uuid), :origin
                    )
                    ON CONFLICT (student_id, attendance_date, timetable_slot_id) DO UPDATE
                    SET status = EXCLUDED.status,
                        check_in_method = EXCLUDED.check_in_method,
                        check_in_time = COALESCE(EXCLUDED.check_in_time, student_attendance.check_in_time),
                        recorded_by = EXCLUDED.recorded_by,
                        updated_at = NOW()
                    RETURNING id::text AS id, student_id::text AS student_id, status,
                              check_in_method, alert_sent
                    """
                ),
                {
                    "sid": student_id,
                    "sec_id": section_id,
                    "slot_id": timetable_slot_id,
                    "att_date": attendance_date,
                    "status": att_status,
                    "method": check_in_method,
                    "check_in_time": check_in_time,
                    "rec_by": recorded_by,
                    "origin": origin_node_id,
                },
            )
        ).mappings().one()
        return dict(row)

    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id
                FROM student_attendance
                WHERE student_id = CAST(:sid AS uuid)
                  AND attendance_date = :att_date
                  AND timetable_slot_id IS NULL
                LIMIT 1
                """
            ),
            {"sid": student_id, "att_date": attendance_date},
        )
    ).mappings().first()

    if existing:
        row = (
            await db.execute(
                text(
                    """
                    UPDATE student_attendance
                    SET section_id = CAST(:sec_id AS uuid),
                        status = :status,
                        check_in_method = :method,
                        check_in_time = COALESCE(:check_in_time, check_in_time),
                        recorded_by = CAST(:rec_by AS uuid),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    RETURNING id::text AS id, student_id::text AS student_id, status,
                              check_in_method, alert_sent
                    """
                ),
                {
                    "id": existing["id"],
                    "sec_id": section_id,
                    "status": att_status,
                    "method": check_in_method,
                    "check_in_time": check_in_time,
                    "rec_by": recorded_by,
                },
            )
        ).mappings().one()
        return dict(row)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO student_attendance (
                    student_id, section_id, timetable_slot_id, attendance_date,
                    status, check_in_method, check_in_time, recorded_by, origin_node_id
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:sec_id AS uuid), NULL, :att_date,
                    :status, :method, :check_in_time, CAST(:rec_by AS uuid), :origin
                )
                RETURNING id::text AS id, student_id::text AS student_id, status,
                          check_in_method, alert_sent
                """
            ),
            {
                "sid": student_id,
                "sec_id": section_id,
                "att_date": attendance_date,
                "status": att_status,
                "method": check_in_method,
                "check_in_time": check_in_time,
                "rec_by": recorded_by,
                "origin": origin_node_id,
            },
        )
    ).mappings().one()
    return dict(row)


async def _enqueue_absence_alert_if_needed(
    db: AsyncSession,
    *,
    attendance_id: str,
    student_id: str,
    att_status: str,
    attendance_date: date,
    already_sent: bool,
    locale: str,
) -> dict[str, Any] | None:
    """Enqueues a templated ABSENCE_ALERT via communications_service for ABSENT/LATE students."""
    if att_status not in {"ABSENT", "LATE"} or already_sent:
        return None

    info = (
        await db.execute(
            text(
                """
                SELECT s.full_name_en, s.full_name_ar,
                       g.phone_whatsapp, g.phone_primary
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT g1.phone_whatsapp, g1.phone_primary
                    FROM student_guardians sg1
                    JOIN guardians g1 ON g1.id = sg1.guardian_id
                    WHERE sg1.student_id = s.id
                    ORDER BY sg1.is_financial_sponsor DESC
                    LIMIT 1
                ) g ON TRUE
                WHERE s.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": student_id},
        )
    ).mappings().first()

    if not info:
        return None

    recipient = info["phone_whatsapp"] or info["phone_primary"]
    if not recipient:
        return None

    channel = "WHATSAPP" if info["phone_whatsapp"] else "SMS"
    student_name = info["full_name_ar"] if locale == "ar" else info["full_name_en"]
    localized_status = (
        ("غائب" if att_status == "ABSENT" else "متأخر")
        if locale == "ar"
        else att_status.title()
    )

    try:
        outbox_entry = await enqueue_templated_notification(
            db,
            event_code="ABSENCE_ALERT",
            channel=channel,
            recipient=recipient,
            locale=locale,
            variables={
                "student_name": student_name,
                "attendance_status": localized_status,
                "date": attendance_date.isoformat(),
            },
        )
    except HTTPException:
        # Fallback to WHATSAPP template if SMS-specific template wasn't defined yet
        if channel != "WHATSAPP":
            outbox_entry = await enqueue_templated_notification(
                db,
                event_code="ABSENCE_ALERT",
                channel="WHATSAPP",
                recipient=recipient,
                locale=locale,
                variables={
                    "student_name": student_name,
                    "attendance_status": localized_status,
                    "date": attendance_date.isoformat(),
                },
            )
        else:
            raise

    await db.execute(
        text("UPDATE student_attendance SET alert_sent = TRUE WHERE id = CAST(:id AS uuid)"),
        {"id": attendance_id},
    )
    return outbox_entry


# ------------------------------------------------------------------
# 1. Bulk Daily / Period-Wise Attendance Marking
# ------------------------------------------------------------------
@attendance_router.post("/api/v1/attendance/bulk")
async def mark_attendance_bulk(
    payload: BulkAttendancePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Marks daily or period-wise attendance and auto-enqueues ABSENCE_ALERT notifications."""
    section_campus = (
        await db.execute(
            text(
                """
                SELECT pg.campus_id::text
                FROM sections sec
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE sec.id = CAST(:sec_id AS uuid)
                LIMIT 1
                """
            ),
            {"sec_id": str(payload.section_id)},
        )
    ).scalar_one_or_none()
    if not section_campus:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    assert_campus_access(current_user, section_campus)

    recorded: list[dict[str, Any]] = []
    alerts_queued: list[dict[str, Any]] = []
    locale = tenant.default_locale or "ar"

    for entry in payload.entries:
        check_in_ts = entry.check_in_time
        if check_in_ts is None and entry.status in {"PRESENT", "LATE"}:
            check_in_ts = datetime.now(timezone.utc)

        row = await _upsert_attendance_row(
            db,
            student_id=str(entry.student_id),
            section_id=str(payload.section_id),
            timetable_slot_id=str(payload.timetable_slot_id) if payload.timetable_slot_id else None,
            attendance_date=payload.attendance_date,
            att_status=entry.status,
            check_in_method=entry.check_in_method,
            check_in_time=check_in_ts,
            recorded_by=current_user.user_id,
            origin_node_id=payload.origin_node_id,
        )

        if payload.send_absence_alerts and entry.status in {"ABSENT", "LATE"}:
            alert = await _enqueue_absence_alert_if_needed(
                db,
                attendance_id=row["id"],
                student_id=row["student_id"],
                att_status=entry.status,
                attendance_date=payload.attendance_date,
                already_sent=bool(row["alert_sent"]),
                locale=locale,
            )
            if alert:
                row["alert_sent"] = True
                alerts_queued.append(alert)

        recorded.append(row)

    return {
        "section_id": str(payload.section_id),
        "attendance_date": payload.attendance_date.isoformat(),
        "recorded_count": len(recorded),
        "alerts_enqueued_count": len(alerts_queued),
        "records": recorded,
        "alerts_enqueued": alerts_queued,
    }


# ------------------------------------------------------------------
# 2. QR Badge & Mobile Check-In Endpoint
# ------------------------------------------------------------------
@attendance_router.post("/api/v1/attendance/qr-checkin")
async def qr_or_mobile_checkin(
    payload: QrCheckInPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Resolves a student by QR badge token and logs PRESENT or LATE check-in."""
    stu = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS student_id, s.admission_no, s.full_name_en, s.full_name_ar,
                       se.campus_id::text AS campus_id, se.section_id::text AS section_id
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id, section_id
                    FROM student_enrollments
                    WHERE student_id = s.id AND enrollment_status = 'ENROLLED'
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                WHERE s.qr_badge_token = :token AND s.status = 'ACTIVE'
                LIMIT 1
                """
            ),
            {"token": payload.qr_badge_token.strip()},
        )
    ).mappings().first()

    if not stu:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active student not found for the scanned QR badge token.",
        )

    target_section_id = str(payload.section_id) if payload.section_id else stu["section_id"]
    if not target_section_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student is not assigned to a section; provide section_id explicitly.",
        )

    if stu["campus_id"]:
        assert_campus_access(current_user, stu["campus_id"])

    att_date = payload.attendance_date or date.today()
    row = await _upsert_attendance_row(
        db,
        student_id=stu["student_id"],
        section_id=target_section_id,
        timetable_slot_id=str(payload.timetable_slot_id) if payload.timetable_slot_id else None,
        attendance_date=att_date,
        att_status=payload.status,
        check_in_method=payload.check_in_method,
        check_in_time=datetime.now(timezone.utc),
        recorded_by=current_user.user_id,
        origin_node_id=payload.origin_node_id,
    )

    alert = None
    if payload.status == "LATE":
        alert = await _enqueue_absence_alert_if_needed(
            db,
            attendance_id=row["id"],
            student_id=stu["student_id"],
            att_status="LATE",
            attendance_date=att_date,
            already_sent=bool(row["alert_sent"]),
            locale=tenant.default_locale or "ar",
        )
        if alert:
            row["alert_sent"] = True

    return {
        "attendance": row,
        "student": {
            "id": stu["student_id"],
            "admission_no": stu["admission_no"],
            "full_name_en": stu["full_name_en"],
            "full_name_ar": stu["full_name_ar"],
        },
        "alert_enqueued": alert,
    }


@attendance_router.get("/api/v1/attendance/section/{section_id}")
async def list_section_attendance(
    section_id: UUID,
    attendance_date: date = Query(...),
    timetable_slot_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns attendance register for a section on a given date (daily or specific period)."""
    sec_campus = (
        await db.execute(
            text(
                """
                SELECT pg.campus_id::text
                FROM sections sec
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE sec.id = CAST(:sec_id AS uuid)
                """
            ),
            {"sec_id": str(section_id)},
        )
    ).scalar_one_or_none()
    if not sec_campus:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    assert_campus_access(current_user, sec_campus)

    slot_filter = (
        "sa.timetable_slot_id = CAST(:slot_id AS uuid)"
        if timetable_slot_id
        else "sa.timetable_slot_id IS NULL"
    )
    params: dict[str, Any] = {"sec_id": str(section_id), "att_date": attendance_date}
    if timetable_slot_id:
        params["slot_id"] = str(timetable_slot_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT sa.id::text AS id, sa.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       sa.status, sa.check_in_method, sa.check_in_time, sa.alert_sent
                FROM student_attendance sa
                JOIN students s ON s.id = sa.student_id
                WHERE sa.section_id = CAST(:sec_id AS uuid)
                  AND sa.attendance_date = :att_date
                  AND {slot_filter}
                ORDER BY s.full_name_en ASC
                """
            ),
            params,
        )
    ).mappings().all()

    summary = {"PRESENT": 0, "ABSENT": 0, "LATE": 0, "EXCUSED": 0}
    for r in rows:
        if r["status"] in summary:
            summary[r["status"]] += 1

    return {
        "section_id": str(section_id),
        "attendance_date": attendance_date.isoformat(),
        "summary": summary,
        "records": [dict(r) for r in rows],
    }


# ------------------------------------------------------------------
# 3. Behavior Incident & Merit Logging
# ------------------------------------------------------------------
@attendance_router.post("/api/v1/behavior/logs", status_code=status.HTTP_201_CREATED)
async def create_behavior_log(
    payload: BehaviorLogCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("behavior.log.create")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Logs a student merit or disciplinary infraction and optionally notifies the guardian."""
    stu = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.full_name_en, s.full_name_ar,
                       se.campus_id::text AS campus_id,
                       g.phone_whatsapp, g.phone_primary
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id FROM student_enrollments
                    WHERE student_id = s.id ORDER BY enrolled_at DESC LIMIT 1
                ) se ON TRUE
                LEFT JOIN LATERAL (
                    SELECT g1.phone_whatsapp, g1.phone_primary
                    FROM student_guardians sg1
                    JOIN guardians g1 ON g1.id = sg1.guardian_id
                    WHERE sg1.student_id = s.id
                    ORDER BY sg1.is_financial_sponsor DESC
                    LIMIT 1
                ) g ON TRUE
                WHERE s.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()

    if not stu:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")
    if stu["campus_id"]:
        assert_campus_access(current_user, stu["campus_id"])

    should_notify = payload.notify_parent or (
        payload.log_type == "INFRACTION" and payload.severity == "HIGH"
    )
    parent_notified = False
    recipient = stu["phone_whatsapp"] or stu["phone_primary"]

    if should_notify and recipient:
        channel = "WHATSAPP" if stu["phone_whatsapp"] else "SMS"
        locale = tenant.default_locale or "ar"
        if locale == "ar":
            desc = payload.description_ar or payload.description_en
            msg = f"إشعار سلوكي ({payload.log_type}) للطالب/ة {stu['full_name_ar']}: {desc}"
        else:
            msg = f"Behavior Notice ({payload.log_type}) for {stu['full_name_en']}: {payload.description_en}"

        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (channel, recipient, body, status)
                VALUES (:channel, :recipient, :body, 'QUEUED')
                """
            ),
            {"channel": channel, "recipient": recipient, "body": msg},
        )
        parent_notified = True

    row = (
        await db.execute(
            text(
                """
                INSERT INTO behavior_logs (
                    student_id, recorded_by, log_type, severity, points,
                    description_en, description_ar, parent_notified
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:rec_by AS uuid), :log_type, :severity, :points,
                    :desc_en, :desc_ar, :parent_notified
                )
                RETURNING id::text AS id, student_id::text AS student_id, log_type, severity,
                          points, description_en, description_ar, parent_notified, created_at
                """
            ),
            {
                "sid": stu["id"],
                "rec_by": current_user.user_id,
                "log_type": payload.log_type,
                "severity": payload.severity,
                "points": payload.points,
                "desc_en": payload.description_en.strip(),
                "desc_ar": payload.description_ar.strip() if payload.description_ar else None,
                "parent_notified": parent_notified,
            },
        )
    ).mappings().one()
    return dict(row)


@attendance_router.get("/api/v1/behavior/logs")
async def list_behavior_logs(
    student_id: UUID | None = Query(default=None),
    log_type: Literal["MERIT", "INFRACTION"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(require_permission("behavior.log.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {"limit": limit}
    if student_id:
        where.append("b.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if log_type:
        where.append("b.log_type = :log_type")
        params["log_type"] = log_type
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append(
            """EXISTS (
                SELECT 1 FROM student_enrollments se
                WHERE se.student_id = b.student_id
                  AND se.campus_id = ANY(CAST(:allowed AS uuid[]))
            )"""
        )
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT b.id::text AS id, b.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       b.log_type, b.severity, b.points,
                       b.description_en, b.description_ar, b.parent_notified, b.created_at
                FROM behavior_logs b
                JOIN students s ON s.id = b.student_id
                WHERE {" AND ".join(where)}
                ORDER BY b.created_at DESC
                LIMIT :limit
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@attendance_router.get("/api/v1/attendance/daily")
async def list_daily_attendance(
    attendance_date: str | None = None,
    section_id: UUID | None = None,
    _user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if attendance_date:
        conds.append("sa.attendance_date = CAST(:dt AS date)")
        params["dt"] = attendance_date
    if section_id:
        conds.append("sa.section_id = CAST(:sec AS uuid)")
        params["sec"] = str(section_id)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT sa.id::text AS id, sa.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       sa.section_id::text AS section_id, sa.attendance_date::text AS attendance_date,
                       sa.status, sa.check_in_method, sa.updated_at
                FROM student_attendance sa
                JOIN students s ON s.id = sa.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY sa.attendance_date DESC, s.admission_no
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("updated_at"), "isoformat"):
            item["updated_at"] = item["updated_at"].isoformat()
        out.append(item)
    return out


class AttendanceStatusPatchPayload(BaseModel):
    status: Literal["PRESENT", "ABSENT", "LATE", "EXCUSED"]


@attendance_router.patch("/api/v1/attendance/{record_id}")
async def update_attendance_record(
    record_id: UUID,
    payload: AttendanceStatusPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("UPDATE student_attendance SET status = :st, updated_at = NOW() WHERE id = CAST(:id AS uuid) RETURNING id::text AS id, status"),
            {"st": payload.status, "id": str(record_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Attendance record not found.")
    await db.commit()
    return dict(row)


@attendance_router.delete("/api/v1/attendance/{record_id}")
async def delete_attendance_record(
    record_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM student_attendance WHERE id = CAST(:id AS uuid) RETURNING id::text"),
        {"id": str(record_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Attendance record not found.")
    await db.commit()
    return {"status": "deleted", "id": str(record_id)}


@attendance_router.delete("/api/v1/behavior/logs/{log_id}")
async def delete_behavior_log(
    log_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("behavior.log.create")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM behavior_logs WHERE id = CAST(:id AS uuid) RETURNING id::text"),
        {"id": str(log_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Behavior log not found.")
    await db.commit()
    return {"status": "deleted", "id": str(log_id)}
