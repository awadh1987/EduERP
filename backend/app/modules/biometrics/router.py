"""Biometric Devices, Real-Time Webhooks (JSON & ZKTeco ADMS `/iclock/cdata`), and Offline USB Importer."""
from __future__ import annotations

import secrets
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, has_permission, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant, settings
from app.modules.biometrics.service import (
    ParsedPunch,
    hash_device_secret,
    ingest_and_reconcile_punches,
    normalize_punch_direction,
    normalize_verify_mode,
    parse_punch_file_bytes,
    parse_timestamp_flexible,
    parse_zkteco_attlog_text,
    reconcile_biometric_punches,
    verify_device_secret,
)

biometrics_router = APIRouter(prefix="/api/v1/biometrics", tags=["Biometrics & Attendance Terminals"])


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class BiometricDeviceCreate(BaseModel):
    campus_id: UUID | None = None
    device_code: str = Field(..., min_length=2, max_length=48)
    device_name: str = Field(..., min_length=2, max_length=160)
    vendor_protocol: Literal["ZKTECO_ADMS", "HIKVISION_ISAPI", "GENERIC_WEBHOOK", "USB_FILE_IMPORT"] = "ZKTECO_ADMS"
    location_type: Literal["MAIN_GATE", "STAFF_TERMINAL", "LECTURE_HALL", "LAB", "DORM_GATE"] = "MAIN_GATE"
    serial_number: str | None = Field(default=None, max_length=96)


class BiometricDevicePatch(BaseModel):
    device_name: str | None = Field(default=None, min_length=2, max_length=160)
    vendor_protocol: Literal["ZKTECO_ADMS", "HIKVISION_ISAPI", "GENERIC_WEBHOOK", "USB_FILE_IMPORT"] | None = None
    location_type: Literal["MAIN_GATE", "STAFF_TERMINAL", "LECTURE_HALL", "LAB", "DORM_GATE"] | None = None
    serial_number: str | None = Field(default=None, max_length=96)
    is_active: bool | None = None
    rotate_secret: bool = False


class WebhookPunchItem(BaseModel):
    biometric_enroll_id: str = Field(..., min_length=1, max_length=64)
    punch_timestamp: str | datetime
    punch_direction: Literal["IN", "OUT", "AUTO"] = "AUTO"
    verify_mode: Literal["FINGERPRINT", "FACE", "RFID_CARD", "PIN"] = "FINGERPRINT"


class WebhookPunchesPayload(BaseModel):
    device_code: str | None = Field(default=None, max_length=48)
    serial_number: str | None = Field(default=None, max_length=96)
    punches: list[WebhookPunchItem] = Field(..., min_length=1, max_length=2000)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def _assert_bio_perm(user: AuthenticatedUser, *candidates: str) -> None:
    if any(has_permission(user.permissions, p) for p in candidates):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Missing required permission (one of: {', '.join(candidates)}).",
    )


async def _authenticate_device(
    db: AsyncSession,
    *,
    raw_secret: str | None,
    device_code: str | None = None,
    serial_number: str | None = None,
) -> dict[str, Any]:
    """Authenticates an active biometric device via cryptographic secret hash (401 on failure)."""
    if not raw_secret or not raw_secret.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing biometric terminal authentication key (X-Device-Key / token).",
        )
    secret_hash = hash_device_secret(raw_secret)

    conds = ["is_active = TRUE"]
    params: dict[str, Any] = {}
    if device_code:
        conds.append("UPPER(device_code) = :dcode")
        params["dcode"] = device_code.strip().upper()
    if serial_number:
        conds.append("UPPER(serial_number) = :sn")
        params["sn"] = serial_number.strip().upper()

    if not device_code and not serial_number:
        conds.append("api_secret_hash = :shash")
        params["shash"] = secret_hash

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id, device_code, device_name,
                       vendor_protocol, location_type, serial_number, api_secret_hash
                FROM biometric_devices
                WHERE {' AND '.join(conds)}
                LIMIT 10
                """
            ),
            params,
        )
    ).mappings().all()

    matched: dict[str, Any] | None = None
    for row in rows:
        if verify_device_secret(raw_secret, row["api_secret_hash"]):
            matched = dict(row)
            break

    if not matched:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid biometric device credentials or inactive terminal.",
        )

    await db.execute(
        text("UPDATE biometric_devices SET last_heartbeat_at = NOW(), updated_at = NOW() WHERE id = CAST(:id AS uuid)"),
        {"id": matched["id"]},
    )
    return matched


def _device_urls(tenant: TenantContext, serial_number: str | None) -> tuple[str, str]:
    host = tenant.custom_domain or f"{tenant.slug}.{settings.BASE_DOMAIN}"
    base = f"https://{host}"
    webhook_url = f"{base}/api/v1/biometrics/webhook/punches"
    sn_part = serial_number or "<SERIAL_NUMBER>"
    adms_url = f"{base}/api/v1/biometrics/iclock/cdata?SN={sn_part}&token=<DEVICE_API_KEY>"
    return webhook_url, adms_url


# ------------------------------------------------------------------
# 1. Biometric Device Registry CRUD
# ------------------------------------------------------------------
@biometrics_router.get("/devices")
async def list_biometric_devices(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.campus_id::text AS campus_id,
                       d.device_code, d.device_name, d.vendor_protocol, d.location_type,
                       d.serial_number, d.last_heartbeat_at, d.is_active,
                       d.created_at, d.updated_at,
                       (SELECT COUNT(*)::int FROM biometric_raw_punches p WHERE p.device_id = d.id) AS total_punches
                FROM biometric_devices d
                ORDER BY d.is_active DESC, d.created_at DESC
                """
            )
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for k in ("last_heartbeat_at", "created_at", "updated_at"):
            if item.get(k) is not None and hasattr(item[k], "isoformat"):
                item[k] = item[k].isoformat()
        wh_url, adms_url = _device_urls(tenant, item.get("serial_number"))
        item["webhook_url"] = wh_url
        item["zkteco_adms_url"] = adms_url
        out.append(item)
    return out


@biometrics_router.post("/devices", status_code=status.HTTP_201_CREATED)
async def create_biometric_device(
    payload: BiometricDeviceCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_bio_perm(current_user, "biometrics.devices.write", "biometrics.*", "attendance.mark", "hr.attendance.write")

    eff_campus_id = str(payload.campus_id) if payload.campus_id else None
    if not eff_campus_id:
        eff_campus_id = (
            await db.execute(text("SELECT id::text FROM campuses WHERE is_active = TRUE ORDER BY code LIMIT 1"))
        ).scalar_one_or_none()

    raw_api_key = f"bio_{secrets.token_urlsafe(24)}"
    secret_hash = hash_device_secret(raw_api_key)
    code_clean = payload.device_code.strip().upper()
    sn_clean = payload.serial_number.strip().upper() if payload.serial_number and payload.serial_number.strip() else None

    try:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO biometric_devices (
                        campus_id, device_code, device_name, vendor_protocol,
                        location_type, serial_number, api_secret_hash, is_active
                    )
                    VALUES (
                        CAST(:cid AS uuid), :code, :name, :proto,
                        :loc, :sn, :shash, TRUE
                    )
                    RETURNING id::text AS id, campus_id::text AS campus_id, device_code, device_name,
                              vendor_protocol, location_type, serial_number, is_active, created_at
                    """
                ),
                {
                    "cid": eff_campus_id,
                    "code": code_clean,
                    "name": payload.device_name.strip(),
                    "proto": payload.vendor_protocol,
                    "loc": payload.location_type,
                    "sn": sn_clean,
                    "shash": secret_hash,
                },
            )
        ).mappings().one()
    except Exception as exc:
        await db.rollback()
        if "unique" in str(exc).lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A biometric device with this device_code or serial_number already exists.",
            ) from exc
        raise

    await db.commit()
    wh_url, adms_url = _device_urls(tenant, row["serial_number"])
    item = dict(row)
    if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
        item["created_at"] = item["created_at"].isoformat()
    item["device_api_key"] = raw_api_key  # Returned ONE TIME ONLY
    item["webhook_url"] = wh_url
    item["zkteco_adms_url"] = adms_url.replace("<DEVICE_API_KEY>", raw_api_key)
    return item


@biometrics_router.patch("/devices/{device_id}")
async def update_biometric_device(
    device_id: UUID,
    payload: BiometricDevicePatch,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_bio_perm(current_user, "biometrics.devices.write", "biometrics.*", "attendance.mark", "hr.attendance.write")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(device_id)}
    if payload.device_name is not None:
        sets.append("device_name = :dname")
        params["dname"] = payload.device_name.strip()
    if payload.vendor_protocol is not None:
        sets.append("vendor_protocol = :proto")
        params["proto"] = payload.vendor_protocol
    if payload.location_type is not None:
        sets.append("location_type = :loc")
        params["loc"] = payload.location_type
    if payload.serial_number is not None:
        sets.append("serial_number = :sn")
        params["sn"] = payload.serial_number.strip().upper() or None
    if payload.is_active is not None:
        sets.append("is_active = :act")
        params["act"] = payload.is_active

    rotated_key: str | None = None
    if payload.rotate_secret:
        rotated_key = f"bio_{secrets.token_urlsafe(24)}"
        sets.append("api_secret_hash = :shash")
        params["shash"] = hash_device_secret(rotated_key)

    row = (
        await db.execute(
            text(
                f"""
                UPDATE biometric_devices
                SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, campus_id::text AS campus_id, device_code, device_name,
                          vendor_protocol, location_type, serial_number, is_active, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Biometric device not found.")
    await db.commit()
    item = dict(row)
    if item.get("updated_at") is not None and hasattr(item["updated_at"], "isoformat"):
        item["updated_at"] = item["updated_at"].isoformat()
    wh_url, adms_url = _device_urls(tenant, item.get("serial_number"))
    item["webhook_url"] = wh_url
    item["zkteco_adms_url"] = adms_url
    if rotated_key:
        item["device_api_key"] = rotated_key
        item["zkteco_adms_url"] = adms_url.replace("<DEVICE_API_KEY>", rotated_key)
    return item


@biometrics_router.delete("/devices/{device_id}")
async def delete_biometric_device(
    device_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    _assert_bio_perm(current_user, "biometrics.devices.write", "biometrics.*", "attendance.mark", "hr.attendance.write")
    deleted = (
        await db.execute(
            text("DELETE FROM biometric_devices WHERE id = CAST(:id AS uuid) RETURNING id::text"),
            {"id": str(device_id)},
        )
    ).scalar_one_or_none()
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Biometric device not found.")
    await db.commit()
    return {"status": "deleted", "id": deleted}


# ------------------------------------------------------------------
# 2. Real-Time Terminal Push Endpoints (Device Secret Auth — No User JWT)
# ------------------------------------------------------------------
@biometrics_router.post("/webhook/punches")
async def ingest_biometric_webhook_punches(
    payload: WebhookPunchesPayload,
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    token: str | None = Query(default=None),
    _tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Real-time JSON punch webhook authenticated strictly via cryptographic device secret."""
    device = await _authenticate_device(
        db,
        raw_secret=x_device_key or token,
        device_code=payload.device_code,
        serial_number=payload.serial_number,
    )

    parsed: list[ParsedPunch] = []
    for item in payload.punches:
        try:
            parsed.append(
                ParsedPunch(
                    biometric_enroll_id=item.biometric_enroll_id.strip(),
                    punch_timestamp=parse_timestamp_flexible(item.punch_timestamp),
                    punch_direction=normalize_punch_direction(item.punch_direction),
                    verify_mode=normalize_verify_mode(item.verify_mode),
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    summary = await ingest_and_reconcile_punches(
        db,
        punches=parsed,
        device_id=device["id"],
        device_scope=device["device_code"],
    )
    await db.commit()
    return {
        "device_id": device["id"],
        "device_code": device["device_code"],
        **summary,
    }


@biometrics_router.get("/iclock/cdata")
async def zkteco_adms_handshake(
    SN: str = Query(..., min_length=2, max_length=96),
    token: str | None = Query(default=None),
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    _tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> PlainTextResponse:
    """ZKTeco ADMS heartbeat/handshake endpoint (`GET /api/v1/biometrics/iclock/cdata?SN=...&token=...`)."""
    await _authenticate_device(db, raw_secret=x_device_key or token, serial_number=SN)
    await db.commit()
    return PlainTextResponse("GET OPTION FROM: " + SN.strip().upper() + "\nStamp=0\nOpStamp=0\nTransFlag=1111111111\n")


@biometrics_router.post("/iclock/cdata")
async def zkteco_adms_push_cdata(
    request: Request,
    SN: str = Query(..., min_length=2, max_length=96),
    table: str = Query(default="ATTLOG"),
    token: str | None = Query(default=None),
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    _tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> Any:
    """ZKTeco ADMS tab-separated real-time punch push endpoint (`POST /api/v1/biometrics/iclock/cdata`)."""
    device = await _authenticate_device(db, raw_secret=x_device_key or token, serial_number=SN)
    raw_body = (await request.body()).decode("utf-8-sig", errors="replace")
    parsed = parse_zkteco_attlog_text(raw_body)
    summary = await ingest_and_reconcile_punches(
        db,
        punches=parsed,
        device_id=device["id"],
        device_scope=device["device_code"],
    )
    await db.commit()

    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept:
        return {
            "device_id": device["id"],
            "device_code": device["device_code"],
            "table": table,
            **summary,
        }
    return PlainTextResponse(f"OK: {summary['inserted_count']}")


# ------------------------------------------------------------------
# 3. Offline USB / File Punch Log Importer (`.dat`, `.csv`, `.xlsx`)
# ------------------------------------------------------------------
@biometrics_router.post("/punches/import-file")
async def import_biometric_punch_file(
    file: UploadFile = File(...),
    device_id: UUID | None = Form(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Parses ZKTeco `attlog.dat`, `.csv`, or `.xlsx` punch files with idempotent deduplication."""
    _assert_bio_perm(current_user, "biometrics.punches.write", "biometrics.*", "attendance.mark", "hr.attendance.write")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded punch file is empty.")
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Punch file exceeds 15 MB limit.")

    device_scope = "USB_IMPORT"
    eff_device_id: str | None = None
    if device_id is not None:
        dev = (
            await db.execute(
                text("SELECT id::text AS id, device_code FROM biometric_devices WHERE id = CAST(:id AS uuid)"),
                {"id": str(device_id)},
            )
        ).mappings().first()
        if not dev:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected biometric device not found.")
        eff_device_id = dev["id"]
        device_scope = dev["device_code"]

    try:
        parsed = parse_punch_file_bytes(raw_bytes, file.filename or "attlog.dat")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to parse biometric log file: {exc}",
        ) from exc

    summary = await ingest_and_reconcile_punches(
        db,
        punches=parsed,
        device_id=eff_device_id,
        device_scope=device_scope,
        recorded_by=current_user.user_id,
    )
    await db.commit()
    return {
        "filename": file.filename or "attlog.dat",
        "device_id": eff_device_id,
        **summary,
    }


# ------------------------------------------------------------------
# 4. Raw Punches Listing & Manual Reconciliation Trigger
# ------------------------------------------------------------------
@biometrics_router.get("/punches")
async def list_biometric_punches(
    person_type: Literal["STUDENT", "STAFF"] | None = Query(default=None),
    device_id: UUID | None = Query(default=None),
    punch_date: date | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.summary.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if person_type:
        conds.append("p.person_type = :ptype")
        params["ptype"] = person_type
    if device_id:
        conds.append("p.device_id = CAST(:did AS uuid)")
        params["did"] = str(device_id)
    if punch_date:
        conds.append("(p.punch_timestamp AT TIME ZONE 'UTC')::date = :pdate")
        params["pdate"] = punch_date

    rows = (
        await db.execute(
            text(
                f"""
                SELECT p.id::text AS id, p.device_id::text AS device_id,
                       d.device_code, d.device_name,
                       p.biometric_enroll_id, p.person_type,
                       p.student_id::text AS student_id, p.staff_id::text AS staff_id,
                       s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       s.admission_no,
                       u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en,
                       sp.employee_code,
                       p.punch_timestamp, p.punch_direction, p.verify_mode, p.created_at
                FROM biometric_raw_punches p
                LEFT JOIN biometric_devices d ON d.id = p.device_id
                LEFT JOIN students s ON s.id = p.student_id
                LEFT JOIN staff_profiles sp ON sp.id = p.staff_id
                LEFT JOIN users u ON u.id = sp.user_id
                WHERE {' AND '.join(conds)}
                ORDER BY p.punch_timestamp DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for k in ("punch_timestamp", "created_at"):
            if item.get(k) is not None and hasattr(item[k], "isoformat"):
                item[k] = item[k].isoformat()
        out.append(item)
    return out


@biometrics_router.post("/reconcile")
async def trigger_manual_reconciliation(
    attendance_date: date = Query(default_factory=date.today),
    current_user: AuthenticatedUser = Depends(require_permission("attendance.mark")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res = await reconcile_biometric_punches(
        db,
        target_date=attendance_date,
        recorded_by=current_user.user_id,
    )
    await db.commit()
    return {"attendance_date": attendance_date.isoformat(), **res}
