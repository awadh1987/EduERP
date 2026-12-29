"""Core business logic, security guardrails, SSRF protection, HMAC signing,
quota row-locking, tabular parsing, and CAQAY / MoE census calculators for Phase P18.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import secrets
import socket
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, status
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import decrypt_secret, encrypt_secret

MAX_TABULAR_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_TABULAR_ROWS = 5_000
REPLAY_WINDOW_SECONDS = 300
OUTBOUND_TIMEOUT_SECONDS = 10.0

YEMEN_GOVERNORATES: list[dict[str, str]] = [
    {"code": "SANAA_CAPITAL", "name_ar": "أمانة العاصمة صنعاء", "name_en": "Sana'a Capital Secretariat"},
    {"code": "SANAA", "name_ar": "محافظة صنعاء", "name_en": "Sana'a Governorate"},
    {"code": "ADEN", "name_ar": "عدن", "name_en": "Aden"},
    {"code": "TAIZ", "name_ar": "تعز", "name_en": "Taiz"},
    {"code": "HODEIDAH", "name_ar": "الحديدة", "name_en": "Al Hudaydah"},
    {"code": "IBB", "name_ar": "إب", "name_en": "Ibb"},
    {"code": "HADRAMOUT", "name_ar": "حضرموت", "name_en": "Hadramout"},
    {"code": "DHAMAR", "name_ar": "ذمار", "name_en": "Dhamar"},
    {"code": "MARIB", "name_ar": "مأرب", "name_en": "Marib"},
    {"code": "LAHJ", "name_ar": "لحج", "name_en": "Lahj"},
    {"code": "ABYAN", "name_ar": "أبين", "name_en": "Abyan"},
    {"code": "SHABWAH", "name_ar": "شبوة", "name_en": "Shabwah"},
    {"code": "AL_MUKALLA", "name_ar": "المكلا (ساحل حضرموت)", "name_en": "Al Mukalla"},
    {"code": "AMRAN", "name_ar": "عمران", "name_en": "Amran"},
    {"code": "HAJJAH", "name_ar": "حجة", "name_en": "Hajjah"},
    {"code": "AL_BAYDA", "name_ar": "البيضاء", "name_en": "Al Bayda"},
    {"code": "AL_MAHRAH", "name_ar": "المهرة", "name_en": "Al Mahrah"},
    {"code": "SOCOTRA", "name_ar": "سقطرى", "name_en": "Socotra"},
]

_HEADER_ALIASES: dict[str, str] = {
    # OAS & student identity
    "oas_coordination_no": "oas_coordination_no",
    "رقم التنسيق": "oas_coordination_no",
    "رقم التنسيق الموحد": "oas_coordination_no",
    "oas_no": "oas_coordination_no",
    "coordination_no": "oas_coordination_no",
    "full_name_ar": "full_name_ar",
    "الاسم الرباعي": "full_name_ar",
    "الاسم الكامل": "full_name_ar",
    "اسم الطالب": "full_name_ar",
    "first_name_ar": "first_name_ar",
    "الاسم الأول": "first_name_ar",
    "father_name_ar": "father_name_ar",
    "اسم الأب": "father_name_ar",
    "grandfather_name_ar": "grandfather_name_ar",
    "اسم الجد": "grandfather_name_ar",
    "family_name_ar": "family_name_ar",
    "اسم العائلة": "family_name_ar",
    "title_surname_ar": "title_surname_ar",
    "اللقب": "title_surname_ar",
    "full_name_en": "full_name_en",
    "national_id": "national_id_or_birth_cert_no",
    "national_id_or_birth_cert_no": "national_id_or_birth_cert_no",
    "رقم الهوية": "national_id_or_birth_cert_no",
    "رقم البطاقة": "national_id_or_birth_cert_no",
    "رقم شهادة الميلاد": "national_id_or_birth_cert_no",
    "secondary_seat_no": "secondary_or_basic_seat_no",
    "secondary_or_basic_seat_no": "secondary_or_basic_seat_no",
    "high_school_seat_no": "secondary_or_basic_seat_no",
    "رقم جلوس الثانوية": "secondary_or_basic_seat_no",
    "secondary_psn_pin": "secondary_psn_pin",
    "psn": "secondary_psn_pin",
    "الرقم السري": "secondary_psn_pin",
    "secondary_graduation_year": "secondary_graduation_year",
    "سنة التخرج": "secondary_graduation_year",
    "secondary_stream": "secondary_stream",
    "high_school_stream": "secondary_stream",
    "القسم": "secondary_stream",
    "التخصص الثانوي": "secondary_stream",
    "secondary_percentage": "secondary_percentage",
    "high_school_percentage": "secondary_percentage",
    "المعدل": "secondary_percentage",
    "النسبة": "secondary_percentage",
    "ministry_program_code": "ministry_program_code",
    "program_code": "ministry_program_code",
    "رمز التخصص": "ministry_program_code",
    "كود التخصص": "ministry_program_code",
    "admission_channel": "admission_channel",
    "قناة القبول": "admission_channel",
    "phone": "phone",
    "رقم الهاتف": "phone",
    "email": "email",
    "البريد الإلكتروني": "email",
    "gender": "gender",
    "الجنس": "gender",
    # Graduation attestation & MoE seat numbers
    "student_id": "student_id",
    "admission_no": "admission_no",
    "الرقم الأكاديمي": "admission_no",
    "رقم القيد": "admission_no",
    "ministry_graduation_attestation_no": "ministry_graduation_attestation_no",
    "attestation_no": "ministry_graduation_attestation_no",
    "رقم التصديق الوزاري": "ministry_graduation_attestation_no",
    "رقم التصديق": "ministry_graduation_attestation_no",
    "attested_at": "attested_at",
    "grade9_or_12_candidate_seat_no": "grade9_or_12_candidate_seat_no",
    "seat_no": "grade9_or_12_candidate_seat_no",
    "رقم الجلوس": "grade9_or_12_candidate_seat_no",
    "رقم الجلوس الوزاري": "grade9_or_12_candidate_seat_no",
    "ministry_final_exam_score": "ministry_final_exam_score",
    "final_exam_score": "ministry_final_exam_score",
    "درجة الاختبار الوزاري": "ministry_final_exam_score",
    "ministry_exam_grade_level": "ministry_exam_grade_level",
}

_STREAM_ALIASES: dict[str, str] = {
    "SCIENTIFIC": "SCIENTIFIC",
    "SCI": "SCIENTIFIC",
    "علمي": "SCIENTIFIC",
    "القسم العلمي": "SCIENTIFIC",
    "LITERARY": "LITERARY",
    "LIT": "LITERARY",
    "أدبي": "LITERARY",
    "ادبي": "LITERARY",
    "القسم الأدبي": "LITERARY",
    "TECHNICAL": "TECHNICAL",
    "TECH": "TECHNICAL",
    "تقني": "TECHNICAL",
    "مهني": "TECHNICAL",
}

_CHANNEL_ALIASES: dict[str, str] = {
    "OAS_GENERAL": "OAS_GENERAL",
    "تنسيق عام": "OAS_GENERAL",
    "MOHESR_SCHOLARSHIP": "MOHESR_SCHOLARSHIP",
    "منحة وزارة": "MOHESR_SCHOLARSHIP",
    "منحة": "MOHESR_SCHOLARSHIP",
    "SCHOLARSHIP": "MOHESR_SCHOLARSHIP",
    "PARALLEL_PRIVATE": "PARALLEL_PRIVATE",
    "موازي": "PARALLEL_PRIVATE",
    "نفقة خاصة": "PARALLEL_PRIVATE",
    "MOE_ZONING": "MOE_ZONING",
    "TRANSFER_EQUIVALENCY": "TRANSFER_EQUIVALENCY",
}


# ------------------------------------------------------------------
# Spreadsheet Formula Injection Neutralization & Parsing
# ------------------------------------------------------------------
def sanitize_spreadsheet_cell(val: Any) -> str:
    """Neutralizes spreadsheet formula injection (CWE-1236) on exports."""
    if val is None:
        return ""
    raw = str(val)
    if raw and raw[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + raw
    return raw


def neutralize_imported_text(val: Any) -> str:
    """Strips dangerous leading formula prefixes cleanly and keeps plain safe text."""
    if val is None:
        return ""
    raw = str(val).strip()
    if raw and raw[0] in ("=", "+", "@", "\t", "\r"):
        # Neutralize formula execution while flagging raw content for audit
        return "'" + raw
    return raw


def normalize_stream(val: Any) -> str:
    cleaned = str(val or "").strip()
    return _STREAM_ALIASES.get(cleaned.upper()) or _STREAM_ALIASES.get(cleaned) or cleaned.upper()


def normalize_channel(val: Any) -> str:
    cleaned = str(val or "").strip()
    return _CHANNEL_ALIASES.get(cleaned.upper()) or _CHANNEL_ALIASES.get(cleaned) or "OAS_GENERAL"


def _normalize_header(h: Any) -> str:
    key = str(h or "").strip().lstrip("\ufeff")
    low = key.lower().replace(" ", "_")
    return _HEADER_ALIASES.get(key) or _HEADER_ALIASES.get(low) or low


def parse_uploaded_tabular_file(content: bytes, filename: str) -> tuple[list[dict[str, Any]], int]:
    """Parses `.xlsx` or `.csv` uploads with strict 10 MB & 5,000-row caps.

    Returns (rows, neutralized_formula_count).
    """
    if len(content) > MAX_TABULAR_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds the 10 MB safety limit.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    ext = (filename or "").lower().rsplit(".", 1)[-1]
    raw_rows: list[list[Any]] = []
    if ext in {"xlsx", "xlsm"}:
        try:
            wb = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
            ws = wb.active
            for idx, r in enumerate(ws.iter_rows(values_only=True)):
                if idx > MAX_TABULAR_ROWS + 1:
                    wb.close()
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"File exceeds maximum allowed {MAX_TABULAR_ROWS} data rows.",
                    )
                raw_rows.append(list(r))
            wb.close()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid XLSX file: {exc}",
            ) from exc
    elif ext == "csv":
        try:
            text_data = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text_data = content.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text_data))
        for idx, r in enumerate(reader):
            if idx > MAX_TABULAR_ROWS + 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"CSV file exceeds maximum allowed {MAX_TABULAR_ROWS} data rows.",
                )
            raw_rows.append(r)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .xlsx and .csv files are accepted.",
        )

    if len(raw_rows) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must contain a header row and at least one data row.",
        )

    headers = [_normalize_header(h) for h in raw_rows[0]]
    parsed: list[dict[str, Any]] = []
    neutralized = 0

    for row in raw_rows[1:]:
        if all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        item: dict[str, Any] = {}
        for i, h in enumerate(headers):
            if not h:
                continue
            val = row[i] if i < len(row) else None
            if isinstance(val, str) and val.strip() and val.strip()[0] in ("=", "+", "@", "\t", "\r"):
                neutralized += 1
                item[h] = neutralize_imported_text(val)
            else:
                item[h] = val.strip() if isinstance(val, str) else val
        parsed.append(item)
        if len(parsed) > MAX_TABULAR_ROWS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File exceeds maximum allowed {MAX_TABULAR_ROWS} data rows.",
            )

    return parsed, neutralized


# ------------------------------------------------------------------
# Secret Masking, API Key Hashing, HMAC-SHA256 Signing & Replay Guard
# ------------------------------------------------------------------
def mask_secret_hint(raw_or_encrypted: str | None, *, is_encrypted: bool = False) -> str | None:
    if not raw_or_encrypted:
        return None
    raw = raw_or_encrypted
    if is_encrypted:
        try:
            raw = decrypt_secret(raw_or_encrypted)
        except Exception:
            return "••••••••"
    if len(raw) <= 6:
        return "••••••"
    return f"{raw[:3]}{'•' * min(10, len(raw) - 6)}{raw[-3:]}"


def sha256_hex(data: bytes | str) -> str:
    b = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(b).hexdigest()


def generate_ministry_api_credentials() -> tuple[str, str, str, str]:
    """Returns (raw_api_key, api_key_prefix, api_key_sha256, raw_hmac_secret)."""
    raw_key = f"min_{secrets.token_urlsafe(24)}"
    prefix = raw_key[:12]
    key_hash = sha256_hex(raw_key)
    raw_secret = secrets.token_hex(32)
    return raw_key, prefix, key_hash, raw_secret


def sign_ministry_payload(
    *,
    hmac_secret: str,
    timestamp: str,
    method: str,
    path: str,
    body_bytes: bytes,
) -> str:
    body_hash = sha256_hex(body_bytes or b"")
    canonical = f"{timestamp}.{method.upper()}.{path}.{body_hash}".encode("utf-8")
    digest = hmac.new(hmac_secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_ministry_signature(
    *,
    hmac_secret: str,
    timestamp: str | None,
    signature: str | None,
    method: str,
    path: str,
    body_bytes: bytes,
    max_skew_seconds: int = REPLAY_WINDOW_SECONDS,
) -> tuple[bool, str | None]:
    if not timestamp or not signature:
        return False, "Missing X-Ministry-Timestamp or X-Ministry-Signature header."
    try:
        ts_int = int(str(timestamp).strip())
    except ValueError:
        return False, "Invalid X-Ministry-Timestamp header (expected Unix epoch seconds)."
    now_ts = int(time.time())
    if abs(now_ts - ts_int) > max_skew_seconds:
        return False, f"Timestamp outside allowed replay window (±{max_skew_seconds}s)."
    expected = sign_ministry_payload(
        hmac_secret=hmac_secret,
        timestamp=str(ts_int),
        method=method,
        path=path,
        body_bytes=body_bytes,
    )
    if not hmac.compare_digest(expected, str(signature).strip()):
        return False, "Invalid HMAC signature."
    return True, None


# ------------------------------------------------------------------
# Outbound SSRF Guard & Signed DIRECT_API Dispatcher
# ------------------------------------------------------------------
def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_loopback: bool) -> bool:
    if ip_obj.is_loopback:
        return not allow_loopback
    if (
        ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True
    return False


def validate_outbound_ministry_url(url: str) -> str:
    """Validates an outbound Ministry API URL against SSRF, link-local, RFC1918 & non-HTTPS rules."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="api_base_url is empty.",
        )
    parsed = urlparse(cleaned)
    allow_test_loopback = os.getenv("MINISTRY_ALLOW_TEST_LOOPBACK", "0").strip() == "1"
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower()

    if not host:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="api_base_url must include a valid hostname.",
        )
    if host in {"metadata.google.internal", "metadata", "169.254.169.254"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Blocked metadata endpoint host '{host}'.",
        )
    if scheme != "https":
        is_loop_host = host in {"127.0.0.1", "localhost", "::1"}
        if not (allow_test_loopback and scheme == "http" and is_loop_host):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Outbound Ministry API URL must use HTTPS.",
            )

    # Check literal IP first
    try:
        ip_literal = ipaddress.ip_address(host)
        if _is_blocked_ip(ip_literal, allow_loopback=allow_test_loopback):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Blocked outbound IP address '{host}' (SSRF protection).",
            )
        return cleaned.rstrip("/")
    except ValueError:
        pass

    # DNS resolve all records and verify every resolved IP is allowed
    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not resolve hostname '{host}': {exc}",
        ) from exc

    if not infos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Hostname '{host}' resolved to no IP addresses.",
        )
    for info in infos:
        addr_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if _is_blocked_ip(ip_obj, allow_loopback=allow_test_loopback):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Hostname '{host}' resolves to blocked internal IP '{addr_str}' (SSRF protection).",
            )

    return cleaned.rstrip("/")


async def dispatch_signed_direct_api(
    *,
    base_url: str,
    endpoint_path: str,
    payload: dict[str, Any],
    hmac_secret: str,
    api_credentials: str | None = None,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Performs an SSRF-guarded, redirect-disabled, HMAC-signed HTTPS POST with retries."""
    safe_base = validate_outbound_ministry_url(base_url)
    rel_path = "/" + (endpoint_path or "/ingest").lstrip("/")
    target_url = safe_base + rel_path
    body_bytes = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")

    attempts = 0
    last_err: str | None = None
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(OUTBOUND_TIMEOUT_SECONDS),
        follow_redirects=False,
    ) as client:
        while attempts <= max_retries:
            attempts += 1
            ts = str(int(time.time()))
            sig = sign_ministry_payload(
                hmac_secret=hmac_secret,
                timestamp=ts,
                method="POST",
                path=rel_path,
                body_bytes=body_bytes,
            )
            headers = {
                "Content-Type": "application/json",
                "X-Ministry-Timestamp": ts,
                "X-Ministry-Signature": sig,
            }
            if api_credentials:
                headers["Authorization"] = f"Bearer {api_credentials}"
            try:
                resp = await client.post(target_url, content=body_bytes, headers=headers)
                if 200 <= resp.status_code < 300:
                    try:
                        resp_json = resp.json()
                    except Exception:
                        resp_json = {"text": resp.text[:1000]}
                    return {
                        "ok": True,
                        "status_code": resp.status_code,
                        "attempts": attempts,
                        "response": resp_json,
                    }
                last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                if 300 <= resp.status_code < 500 and resp.status_code != 429:
                    # Do not follow redirects or retry client 4xx errors
                    break
            except Exception as exc:
                last_err = str(exc)[:300]
            if attempts <= max_retries:
                # Tiny bounded backoff in async loop (0.1s, 0.2s)
                import asyncio
                await asyncio.sleep(0.1 * (2 ** (attempts - 1)))

    return {
        "ok": False,
        "status_code": None,
        "attempts": attempts,
        "error": last_err or "Unknown dispatch failure.",
    }


# ------------------------------------------------------------------
# Helpers: Arabic Name Splitting, Profile & Academic Year Resolution
# ------------------------------------------------------------------
def split_arabic_four_part_name(full_name: str | None) -> dict[str, str | None]:
    parts = [p.strip() for p in str(full_name or "").split() if p.strip()]
    return {
        "first_name_ar": parts[0] if len(parts) >= 1 else None,
        "father_name_ar": parts[1] if len(parts) >= 2 else None,
        "grandfather_name_ar": parts[2] if len(parts) >= 3 else None,
        "family_name_ar": parts[3] if len(parts) >= 4 else (parts[-1] if len(parts) == 3 else None),
        "title_surname_ar": " ".join(parts[4:]) if len(parts) >= 5 else None,
    }


def is_four_part_name_complete(rec: dict[str, Any]) -> bool:
    if all((rec.get(k) or "").strip() for k in ("first_name_ar", "father_name_ar", "grandfather_name_ar", "family_name_ar")):
        return True
    full = str(rec.get("full_name_ar") or "").strip()
    return len([p for p in full.split() if p]) >= 4


async def get_current_academic_year_id(db: AsyncSession, explicit_id: str | None = None) -> str | None:
    if explicit_id:
        return explicit_id
    return (
        await db.execute(
            text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC NULLS LAST LIMIT 1")
        )
    ).scalar_one_or_none()


async def load_ministry_profile(db: AsyncSession, *, include_secrets: bool = False) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, ministry_authority, statistical_institution_code,
                       license_number, license_issue_date, license_expiry_date,
                       governorate_code, governorate_name_ar, governorate_name_en,
                       directorate_code, directorate_name_ar, directorate_name_en,
                       accreditation_status, sync_transport_mode, api_base_url,
                       api_credentials_encrypted, hmac_secret_encrypted,
                       enforce_ministry_seat_quota, notes,
                       updated_by_user_id::text AS updated_by_user_id,
                       created_at, updated_at
                FROM ministry_institution_profiles
                ORDER BY created_at ASC
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    if not row:
        return None
    d = dict(row)
    exp = d.get("license_expiry_date")
    days_left: int | None = None
    if isinstance(exp, date):
        days_left = (exp - date.today()).days
    d["license_issue_date"] = d["license_issue_date"].isoformat() if d.get("license_issue_date") else None
    d["license_expiry_date"] = exp.isoformat() if exp else None
    d["license_days_remaining"] = days_left
    d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
    d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
    has_creds = bool(d.get("api_credentials_encrypted"))
    has_hmac = bool(d.get("hmac_secret_encrypted"))
    d["has_api_credentials"] = has_creds
    d["has_hmac_secret"] = has_hmac
    d["api_credentials_masked"] = mask_secret_hint(d.get("api_credentials_encrypted"), is_encrypted=True) if has_creds else None
    d["hmac_secret_masked"] = mask_secret_hint(d.get("hmac_secret_encrypted"), is_encrypted=True) if has_hmac else None
    if include_secrets:
        d["_api_credentials_raw"] = decrypt_secret(d["api_credentials_encrypted"]) if has_creds else None
        d["_hmac_secret_raw"] = decrypt_secret(d["hmac_secret_encrypted"]) if has_hmac else None
    d.pop("api_credentials_encrypted", None)
    d.pop("hmac_secret_encrypted", None)
    return d


async def write_ministry_audit(
    db: AsyncSession,
    *,
    actor_user_id: str | None,
    action: str,
    entity_table: str,
    entity_id: str | None,
    new_values: dict[str, Any],
    actor_ip: str | None = None,
) -> None:
    try:
        await db.execute(
            text(
                """
                INSERT INTO audit_logs (actor_user_id, actor_ip, action, entity_table, entity_id, new_values)
                VALUES (
                    CAST(:uid AS uuid),
                    CAST(:ip AS inet),
                    :action,
                    :tbl,
                    CAST(:eid AS uuid),
                    CAST(:newv AS jsonb)
                )
                """
            ),
            {
                "uid": actor_user_id,
                "ip": actor_ip,
                "action": action,
                "tbl": entity_table,
                "eid": entity_id,
                "newv": json.dumps(new_values, ensure_ascii=False, default=str),
            },
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to write ministry audit log (action=%s): %s", action, exc)


# ------------------------------------------------------------------
# Row-Locked Ministry Seat Quota & Eligibility Gate
# ------------------------------------------------------------------
async def check_and_lock_ministry_quota(
    db: AsyncSession,
    *,
    academic_year_id: str | None,
    specialization_id: str | None = None,
    program_grade_id: str | None = None,
    admission_channel: str = "OAS_GENERAL",
    high_school_percentage: Decimal | float | None = None,
    high_school_stream: str | None = None,
    requested_seats: int = 1,
    lock_row: bool = True,
) -> dict[str, Any]:
    """Transactionally checks & locks a ministry_program_quotas row and live seat counts.

    Used by both OAS nomination batch import and `higher_ed` student provisioning so
    concurrent admissions can never exceed `approved_seat_capacity`.
    """
    profile = await load_ministry_profile(db, include_secrets=False)
    enforce = bool(profile["enforce_ministry_seat_quota"]) if profile else False

    if not academic_year_id or (not specialization_id and not program_grade_id):
        return {"has_quota": False, "ok": True, "enforce": enforce, "errors": []}

    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.ministry_program_quotas') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return {"has_quota": False, "ok": True, "enforce": False, "errors": []}

    for_update = " FOR UPDATE" if lock_row else ""
    quota = None
    if specialization_id:
        quota = (
            await db.execute(
                text(
                    f"""
                    SELECT id::text AS id, academic_year_id::text AS academic_year_id,
                           specialization_id::text AS specialization_id,
                           program_grade_id::text AS program_grade_id,
                           ministry_program_code, approved_seat_capacity,
                           ministry_scholarship_seats, min_high_school_average,
                           allowed_secondary_streams_json, caqay_accreditation_ref,
                           caqay_nars_mapped
                    FROM ministry_program_quotas
                    WHERE academic_year_id = CAST(:ay AS uuid)
                      AND specialization_id = CAST(:sid AS uuid)
                    LIMIT 1{for_update}
                    """
                ),
                {"ay": academic_year_id, "sid": specialization_id},
            )
        ).mappings().first()
    if not quota and program_grade_id:
        quota = (
            await db.execute(
                text(
                    f"""
                    SELECT id::text AS id, academic_year_id::text AS academic_year_id,
                           specialization_id::text AS specialization_id,
                           program_grade_id::text AS program_grade_id,
                           ministry_program_code, approved_seat_capacity,
                           ministry_scholarship_seats, min_high_school_average,
                           allowed_secondary_streams_json, caqay_accreditation_ref,
                           caqay_nars_mapped
                    FROM ministry_program_quotas
                    WHERE academic_year_id = CAST(:ay AS uuid)
                      AND program_grade_id = CAST(:pg AS uuid)
                    LIMIT 1{for_update}
                    """
                ),
                {"ay": academic_year_id, "pg": program_grade_id},
            )
        ).mappings().first()

    if not quota:
        return {"has_quota": False, "ok": True, "enforce": enforce, "errors": []}

    eff_pg_id = program_grade_id or quota["program_grade_id"]
    if not eff_pg_id and quota["specialization_id"]:
        eff_pg_id = (
            await db.execute(
                text("SELECT program_grade_id::text FROM university_specializations WHERE id = CAST(:sid AS uuid)"),
                {"sid": quota["specialization_id"]},
            )
        ).scalar_one_or_none()

    enrolled_count = 0
    scholarship_used = 0
    if eff_pg_id:
        enrolled_count = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(DISTINCT se.student_id)
                        FROM student_enrollments se
                        JOIN students s ON s.id = se.student_id
                        WHERE se.academic_year_id = CAST(:ay AS uuid)
                          AND se.program_grade_id = CAST(:pg AS uuid)
                          AND se.enrollment_status IN ('ENROLLED', 'PROMOTED', 'GRADUATED')
                          AND s.status = 'ACTIVE'
                        """
                    ),
                    {"ay": academic_year_id, "pg": eff_pg_id},
                )
            ).scalar_one()
            or 0
        )
        scholarship_used = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(DISTINCT se.student_id)
                        FROM student_enrollments se
                        JOIN ministry_student_records msr ON msr.student_id = se.student_id
                        WHERE se.academic_year_id = CAST(:ay AS uuid)
                          AND se.program_grade_id = CAST(:pg AS uuid)
                          AND se.enrollment_status IN ('ENROLLED', 'PROMOTED', 'GRADUATED')
                          AND msr.admission_channel = 'MOHESR_SCHOLARSHIP'
                        """
                    ),
                    {"ay": academic_year_id, "pg": eff_pg_id},
                )
            ).scalar_one()
            or 0
        )

    approved = int(quota["approved_seat_capacity"] or 0)
    schol_cap = int(quota["ministry_scholarship_seats"] or 0)
    remaining = max(0, approved - enrolled_count)
    errors: list[dict[str, str]] = []

    if approved > 0 and enrolled_count + requested_seats > approved:
        errors.append(
            {
                "code": "MINISTRY_SEAT_QUOTA_EXCEEDED",
                "message_en": f"Seat capacity exceeded for program {quota['ministry_program_code']} ({enrolled_count}/{approved} filled).",
                "message_ar": f"تم تجاوز الطاقة الاستيعابية المعتمدة للتخصص {quota['ministry_program_code']} ({enrolled_count}/{approved}).",
            }
        )
    if admission_channel == "MOHESR_SCHOLARSHIP" and schol_cap >= 0 and scholarship_used + requested_seats > schol_cap:
        errors.append(
            {
                "code": "MINISTRY_SCHOLARSHIP_QUOTA_EXCEEDED",
                "message_en": f"Scholarship seat allocation exceeded ({scholarship_used}/{schol_cap}).",
                "message_ar": f"تم تجاوز مقاعد المنح الوزارية المعتمدة ({scholarship_used}/{schol_cap}).",
            }
        )
    if high_school_percentage is not None:
        try:
            pct_dec = Decimal(str(high_school_percentage))
            min_avg = Decimal(str(quota["min_high_school_average"]))
            if pct_dec < min_avg:
                errors.append(
                    {
                        "code": "BELOW_MIN_AVERAGE",
                        "message_en": f"Secondary average {pct_dec}% is below required minimum {min_avg}%.",
                        "message_ar": f"معدل الثانوية {pct_dec}% أقل من الحد الأدنى المطلوب {min_avg}%.",
                    }
                )
        except InvalidOperation:
            errors.append(
                {
                    "code": "INVALID_AVERAGE",
                    "message_en": "Invalid secondary percentage.",
                    "message_ar": "معدل الثانوية غير صالح.",
                }
            )
    if high_school_stream:
        allowed_raw = quota["allowed_secondary_streams_json"] or []
        allowed_streams = [str(s).upper() for s in allowed_raw] if isinstance(allowed_raw, list) else []
        norm_stream = normalize_stream(high_school_stream)
        if allowed_streams and norm_stream not in allowed_streams:
            errors.append(
                {
                    "code": "STREAM_NOT_ALLOWED",
                    "message_en": f"Secondary stream '{norm_stream}' is not allowed for {quota['ministry_program_code']} (allowed: {', '.join(allowed_streams)}).",
                    "message_ar": f"المسار الثانوي '{norm_stream}' غير مقبول للتخصص {quota['ministry_program_code']}.",
                }
            )

    return {
        "has_quota": True,
        "ok": len(errors) == 0,
        "enforce": enforce,
        "quota_id": quota["id"],
        "ministry_program_code": quota["ministry_program_code"],
        "approved_seat_capacity": approved,
        "enrolled_count": enrolled_count,
        "remaining_seats": remaining,
        "ministry_scholarship_seats": schol_cap,
        "scholarship_used": scholarship_used,
        "min_high_school_average": float(quota["min_high_school_average"]),
        "allowed_secondary_streams": quota["allowed_secondary_streams_json"] or [],
        "errors": errors,
    }


# ------------------------------------------------------------------
# Live CAQAY Accreditation Readiness Calculator (Higher-Ed)
# ------------------------------------------------------------------
async def compute_caqay_readiness(db: AsyncSession, academic_year_id: str | None = None) -> dict[str, Any]:
    ay_id = await get_current_academic_year_id(db, academic_year_id)
    active_students = int(
        (await db.execute(text("SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'"))).scalar_one() or 0
    )
    active_faculty = int(
        (await db.execute(text("SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE"))).scalar_one() or 0
    )
    phd_count = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) FROM staff_profiles
                    WHERE is_active = TRUE
                      AND (
                        COALESCE(UPPER(academic_rank), '') ~ '(PROF|PHD|DOCTOR)'
                        OR COALESCE(qualifications_json::text, '') ~* '(phd|doctor|دكتوراه)'
                      )
                    """
                )
            )
        ).scalar_one()
        or 0
    )
    masters_count = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) FROM staff_profiles
                    WHERE is_active = TRUE
                      AND COALESCE(qualifications_json::text, '') ~* '(master|msc|ماجستير)'
                    """
                )
            )
        ).scalar_one()
        or 0
    )
    # Also inspect hr_staff_contracts academic_rank if populated
    try:
        contract_phd = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM hr_staff_contracts
                        WHERE status = 'ACTIVE'
                          AND COALESCE(UPPER(academic_rank), '') ~ '(PROF|ASSISTANT_PROF|ASSOC_PROF|DOCTOR)'
                        """
                    )
                )
            ).scalar_one()
            or 0
        )
        phd_count = max(phd_count, contract_phd)
    except Exception as exc:
        logging.getLogger(__name__).debug("Optional hr_staff_contracts PhD lookup skipped: %s", exc)

    # Facility seats & labs from P10
    room_stats = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int AS total_rooms,
                       COALESCE(SUM(seating_capacity), 0)::int AS total_seats,
                       COALESCE(SUM(CASE WHEN UPPER(room_type) IN ('LAB','COMPUTER_LAB','SCIENCE_LAB','WORKSHOP') THEN 1 ELSE 0 END), 0)::int AS lab_count,
                       COALESCE(SUM(CASE WHEN UPPER(room_type) IN ('LECTURE_HALL','AUDITORIUM','CLASSROOM') THEN seating_capacity ELSE 0 END), 0)::int AS lecture_seats
                FROM facility_rooms
                WHERE is_active = TRUE
                """
            )
        )
    ).mappings().first() or {}

    total_seats = int(room_stats.get("total_seats") or 0)
    lab_count = int(room_stats.get("lab_count") or 0)
    total_rooms = int(room_stats.get("total_rooms") or 0)

    # Lab equipment from P15
    lab_assets = 0
    try:
        lab_assets = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM facility_fixed_assets
                        WHERE category IN ('LAB_EQUIPMENT', 'IT_AUDIOVISUAL')
                          AND condition_status <> 'RETIRED'
                        """
                    )
                )
            ).scalar_one()
            or 0
        )
    except Exception as exc:
        logging.getLogger(__name__).debug("Optional facility_fixed_assets lab lookup skipped: %s", exc)

    # Curricula & NARS learning outcomes coverage
    total_specs = int(
        (await db.execute(text("SELECT COUNT(*) FROM university_specializations"))).scalar_one() or 0
    )
    mapped_quotas = 0
    if ay_id:
        mapped_quotas = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM ministry_program_quotas
                        WHERE academic_year_id = CAST(:ay AS uuid)
                          AND caqay_nars_mapped = TRUE
                        """
                    ),
                    {"ay": ay_id},
                )
            ).scalar_one()
            or 0
        )
    curricula_total = int(
        (await db.execute(text("SELECT COUNT(*) FROM curricula WHERE COALESCE(is_active, TRUE) = TRUE"))).scalar_one()
        or 0
    )
    outcomes_total = int(
        (await db.execute(text("SELECT COUNT(*) FROM learning_outcomes"))).scalar_one() or 0
    )
    nars_outcomes = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) FROM learning_outcomes
                    WHERE ministry_required = TRUE OR COALESCE(standard_code, '') <> ''
                    """
                )
            )
        ).scalar_one()
        or 0
    )

    sfr = round(active_students / active_faculty, 2) if active_faculty > 0 else float(active_students)
    seat_ratio = round(total_seats / active_students, 2) if active_students > 0 else (1.0 if total_seats > 0 else 0.0)
    nars_completeness_pct = (
        round((mapped_quotas / total_specs) * 100.0, 1)
        if total_specs > 0
        else (100.0 if nars_outcomes > 0 else 0.0)
    )
    if outcomes_total > 0 and nars_outcomes > 0:
        outcome_cov_pct = round((nars_outcomes / outcomes_total) * 100.0, 1)
    else:
        outcome_cov_pct = 0.0

    # Composite readiness score (0-100)
    sfr_score = 100.0 if (active_faculty > 0 and sfr <= 25) else (70.0 if (active_faculty > 0 and sfr <= 40) else (30.0 if active_faculty > 0 else 0.0))
    seat_score = 100.0 if seat_ratio >= 1.0 else round(min(100.0, seat_ratio * 100.0), 1)
    nars_score = max(nars_completeness_pct, outcome_cov_pct)
    lab_score = 100.0 if (lab_count > 0 and lab_assets > 0) else (60.0 if (lab_count > 0 or lab_assets > 0) else 25.0)
    overall_score = round((sfr_score * 0.30) + (seat_score * 0.25) + (nars_score * 0.25) + (lab_score * 0.20), 1)

    gaps: list[dict[str, str]] = []
    if active_faculty == 0:
        gaps.append({
            "code": "NO_FACULTY_RECORDS",
            "severity": "HIGH",
            "message_en": "No active faculty/staff profiles registered.",
            "message_ar": "لا توجد سجلات لأعضاء هيئة التدريس النشطين.",
        })
    elif sfr > 30:
        gaps.append({
            "code": "HIGH_SFR",
            "severity": "MEDIUM",
            "message_en": f"Student-to-faculty ratio ({sfr}:1) exceeds recommended CAQAY benchmark (25:1).",
            "message_ar": f"نسبة الطلاب إلى أعضاء هيئة التدريس ({sfr}:1) تتجاوز المعيار الموصى به (25:1).",
        })
    if total_seats < active_students:
        gaps.append({
            "code": "INSUFFICIENT_SEATS",
            "severity": "HIGH",
            "message_en": f"Facility seating ({total_seats}) is below active students ({active_students}).",
            "message_ar": f"السعة المقعدية للقاعات ({total_seats}) أقل من عدد الطلاب النشطين ({active_students}).",
        })
    if lab_count == 0:
        gaps.append({
            "code": "NO_LABS",
            "severity": "MEDIUM",
            "message_en": "No active laboratories registered in Facilities module (P10).",
            "message_ar": "لا توجد معامل أو مختبرات مسجلة في وحدة القاعات والمرافق.",
        })
    if nars_score < 80:
        gaps.append({
            "code": "NARS_INCOMPLETE",
            "severity": "MEDIUM",
            "message_en": f"Program specification / NARS learning outcome mapping is at {nars_score}%.",
            "message_ar": f"نسبة ربط مواصفات البرامج ومخرجات التعلم (NARS) تبلغ {nars_score}% فقط.",
        })

    return {
        "academic_year_id": ay_id,
        "overall_readiness_pct": overall_score,
        "active_students": active_students,
        "active_faculty": active_faculty,
        "phd_faculty_count": phd_count,
        "masters_faculty_count": masters_count,
        "student_to_faculty_ratio": sfr,
        "total_rooms": total_rooms,
        "total_facility_seats": total_seats,
        "facility_seat_ratio": seat_ratio,
        "lab_count": lab_count,
        "lab_equipment_count": lab_assets,
        "specializations_count": total_specs,
        "caqay_nars_mapped_programs": mapped_quotas,
        "curricula_count": curricula_total,
        "learning_outcomes_count": outcomes_total,
        "nars_outcomes_count": nars_outcomes,
        "nars_completeness_pct": nars_completeness_pct,
        "outcome_coverage_pct": outcome_cov_pct,
        "gaps": gaps,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ------------------------------------------------------------------
# Live MoE Annual Educational Statistical Census Calculator (K-12)
# ------------------------------------------------------------------
async def compute_moe_annual_census(db: AsyncSession, academic_year_id: str | None = None) -> dict[str, Any]:
    ay_id = await get_current_academic_year_id(db, academic_year_id)
    enrollment_by_grade = (
        await db.execute(
            text(
                """
                SELECT pg.id::text AS program_grade_id, pg.code AS grade_code,
                       pg.name_ar AS grade_name_ar, pg.name_en AS grade_name_en,
                       pg.stage_code,
                       COUNT(DISTINCT CASE WHEN UPPER(COALESCE(s.gender,'MALE')) = 'MALE' THEN s.id END)::int AS male_count,
                       COUNT(DISTINCT CASE WHEN UPPER(COALESCE(s.gender,'MALE')) = 'FEMALE' THEN s.id END)::int AS female_count,
                       COUNT(DISTINCT s.id)::int AS total_students
                FROM programs_or_grades pg
                LEFT JOIN student_enrollments se
                  ON se.program_grade_id = pg.id
                 AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                 AND (CAST(:ay AS uuid) IS NULL OR se.academic_year_id = CAST(:ay AS uuid))
                LEFT JOIN students s ON s.id = se.student_id AND s.status = 'ACTIVE'
                GROUP BY pg.id, pg.code, pg.name_ar, pg.name_en, pg.stage_code, pg.sequence_order
                ORDER BY pg.sequence_order ASC, pg.code ASC
                """
            ),
            {"ay": ay_id},
        )
    ).mappings().all()

    total_students = sum(int(r["total_students"] or 0) for r in enrollment_by_grade)
    total_male = sum(int(r["male_count"] or 0) for r in enrollment_by_grade)
    total_female = sum(int(r["female_count"] or 0) for r in enrollment_by_grade)

    room_summary = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int AS total_rooms,
                       COALESCE(SUM(CASE WHEN UPPER(room_type) IN ('CLASSROOM','LECTURE_HALL') THEN 1 ELSE 0 END), 0)::int AS classrooms,
                       COALESCE(SUM(seating_capacity), 0)::int AS total_seats
                FROM facility_rooms
                WHERE is_active = TRUE
                """
            )
        )
    ).mappings().first() or {}
    classrooms = int(room_summary.get("classrooms") or 0)
    classroom_density = round(total_students / classrooms, 2) if classrooms > 0 else 0.0

    staff_summary = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int AS total_staff,
                       COALESCE(SUM(CASE WHEN UPPER(COALESCE(contract_type,'')) IN ('FULL_TIME','PERMANENT','CIVIL_SERVICE') THEN 1 ELSE 0 END), 0)::int AS permanent_staff,
                       COALESCE(SUM(CASE WHEN UPPER(COALESCE(contract_type,'')) IN ('PART_TIME','CONTRACT','VISITING','HOURLY') THEN 1 ELSE 0 END), 0)::int AS contract_staff
                FROM staff_profiles
                WHERE is_active = TRUE
                """
            )
        )
    ).mappings().first() or {}

    textbook_distributed = 0
    try:
        textbook_distributed = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(ABS(m.quantity)), 0)::int
                        FROM campus_store_movements m
                        JOIN campus_store_items i ON i.id = m.item_id
                        WHERE i.item_category = 'TEXTBOOK'
                          AND m.movement_type = 'ISSUE_SALE'
                        """
                    )
                )
            ).scalar_one()
            or 0
        )
    except Exception as exc:
        logging.getLogger(__name__).debug("Optional campus_store_movements textbook lookup skipped: %s", exc)

    return {
        "academic_year_id": ay_id,
        "total_students": total_students,
        "total_male": total_male,
        "total_female": total_female,
        "enrollment_by_grade": [dict(r) for r in enrollment_by_grade],
        "facilities": {
            "total_rooms": int(room_summary.get("total_rooms") or 0),
            "classrooms": classrooms,
            "total_seats": int(room_summary.get("total_seats") or 0),
            "classroom_density": classroom_density,
        },
        "staffing": {
            "total_staff": int(staff_summary.get("total_staff") or 0),
            "permanent_staff": int(staff_summary.get("permanent_staff") or 0),
            "contract_staff": int(staff_summary.get("contract_staff") or 0),
        },
        "textbooks_distributed": textbook_distributed,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
