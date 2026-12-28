"""Unified Omnichannel Notification Engine (Platform & Tenant SMTP + WhatsApp / HMAC Webhook).

Supports:
- Platform Control-Plane Notification Settings (`erp_control_plane.platform_notification_settings`)
  with transparent fallback to `.env` (`SMTP_*`, `WHATSAPP_*`, `NOTIFICATION_WEBHOOK_*`).
- Tenant-level SMTP (`tenant_smtp_settings`) & WhatsApp / Outbound Webhook (`communication_channels`)
  with optional fallback to the Platform shared relay when permitted.
- 5 WhatsApp / Webhook providers:
  1. `EVOLUTION_API`   — Self-hosted Evolution API (`POST {endpoint}/message/sendText/{instance}`)
  2. `META_CLOUD`      — Meta WhatsApp Cloud API (`POST https://graph.facebook.com/v21.0/{phone_id}/messages`)
  3. `ULTRAMSG`        — UltraMsg WhatsApp Gateway (`POST {endpoint}/messages/chat`)
  4. `TWILIO`          — Twilio Programmable WhatsApp (`POST https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json`)
  5. `WEBHOOK_HMAC`    — Custom HMAC-SHA256 Signed JSON Webhook (`X-EduERP-Signature: sha256=<hex>`)
- Fernet encryption at rest for every secret; GET endpoints NEVER leak plaintext secrets
  (only `has_*` booleans and `*_masked` previews).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import smtplib
import time
from email.message import EmailMessage
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    decrypt_secret,
    encrypt_secret,
    get_tenant_sessionmaker,
    settings,
)

logger = logging.getLogger("eduerp.notifications")

HTTP_TIMEOUT_SECONDS = float(os.getenv("OUTBOX_HTTP_TIMEOUT_SECONDS", "15.0"))
ALLOW_PRIVATE_PROVIDERS = (
    os.getenv("ALLOW_PRIVATE_NOTIFICATION_ENDPOINTS", "false").lower() == "true"
    or os.getenv("ALLOW_PRIVATE_SMS_GATEWAY", "false").lower() == "true"
)
VALID_WHATSAPP_PROVIDERS = frozenset(
    {"NONE", "EVOLUTION_API", "META_CLOUD", "ULTRAMSG", "TWILIO", "WEBHOOK_HMAC"}
)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


# ------------------------------------------------------------------
# 1. Secret Masking, Template Rendering & HMAC-SHA256 Webhook Signing
# ------------------------------------------------------------------
def mask_secret(encrypted_or_plain: str | None, *, is_encrypted: bool = True) -> tuple[bool, str | None]:
    """Returns `(has_secret, masked_preview)` without EVER returning plaintext."""
    if not encrypted_or_plain or not str(encrypted_or_plain).strip():
        return False, None
    raw = str(encrypted_or_plain).strip()
    if is_encrypted:
        try:
            plain = decrypt_secret(raw)
        except Exception:
            return True, "••••••••"
    else:
        plain = raw
    if not plain:
        return False, None
    if len(plain) <= 6:
        return True, "••••••••"
    return True, f"••••••••{plain[-4:]}"


def render_notification_template(template_text: str, variables: dict[str, Any]) -> str:
    """Safely renders `{{variable}}` placeholders without eval."""
    return _PLACEHOLDER_RE.sub(
        lambda m: str(variables.get(m.group(1), m.group(0))),
        template_text or "",
    )


def canonical_eduerp_webhook_body(payload: dict[str, Any]) -> str:
    """Deterministic UTF-8 JSON serialization for `X-EduERP-Signature` HMAC signing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sign_eduerp_webhook_payload(secret: str, timestamp: int | str, raw_body: str) -> str:
    """Computes `sha256=<hex>` HMAC-SHA256 signature over `<timestamp>.<raw_body>`."""
    clean_secret = (secret or "").strip()
    if not clean_secret:
        raise ValueError("Webhook HMAC signing secret is required.")
    signing_input = f"{timestamp}.{raw_body}".encode("utf-8")
    digest = hmac.new(clean_secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_eduerp_webhook_signature(
    secret: str,
    timestamp: int | str,
    raw_body: str,
    signature_header: str,
    *,
    now_ts: int | None = None,
    max_skew_seconds: int = 300,
) -> bool:
    """Constant-time verification of `X-EduERP-Signature` with replay window."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    try:
        ts_int = int(timestamp)
    except (TypeError, ValueError):
        return False
    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current_ts - ts_int) > max(1, int(max_skew_seconds)):
        return False
    expected = sign_eduerp_webhook_payload(secret, ts_int, raw_body)
    return hmac.compare_digest(expected, signature_header.strip())


def build_signed_webhook_request(
    *,
    secret: str,
    event_code: str,
    tenant_slug: str,
    recipient: str,
    subject: str | None,
    body: str,
    metadata: dict[str, Any] | None = None,
    timestamp: int | None = None,
) -> tuple[str, dict[str, str]]:
    """Constructs canonical JSON body + signed headers (`X-EduERP-Signature`, `X-EduERP-Timestamp`)."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    envelope = {
        "event": event_code,
        "tenant_slug": tenant_slug,
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "metadata": metadata or {},
        "timestamp": ts,
    }
    raw_body = canonical_eduerp_webhook_body(envelope)
    sig = sign_eduerp_webhook_payload(secret, ts, raw_body)
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-EduERP-Signature": sig,
        "X-EduERP-Timestamp": str(ts),
        "X-EduERP-Event": event_code,
        "X-EduERP-Tenant": tenant_slug,
    }
    return raw_body, headers


def validate_outbound_http_url(raw_url: str, *, allow_private_lan: bool = False) -> str:
    """SSRF-safe URL validator blocking loopback, link-local, metadata, and non-HTTPS (unless LAN allowed)."""
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    allowed_schemes = {"https", "http"} if allow_private_lan else {"https"}
    if parsed.scheme.lower() not in allowed_schemes or not parsed.hostname:
        raise ValueError(
            f"Endpoint URL must use {'https:// or http://' if allow_private_lan else 'https://'} with a valid host."
        )
    host = parsed.hostname.lower()
    if host in {"169.254.169.254", "metadata.google.internal", "localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        raise ValueError("Blocked loopback or cloud metadata endpoint URL.")
    if not allow_private_lan and (host.endswith(".local") or host.endswith(".internal")):
        raise ValueError("Blocked internal hostname for notification provider.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked loopback or link-local IP address.")
        if not allow_private_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private IP address for outbound provider.")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise
    return url


def validate_smtp_hostname(raw_host: str, *, allow_private_lan: bool = False) -> str:
    host = (raw_host or "").strip()
    if host.startswith(("http://", "https://")):
        host = urlparse(host).hostname or ""
    host = host.lower().strip("[]")
    if not host or any(ch in host for ch in (" ", "/", "@", "\r", "\n", ":")):
        raise ValueError("Invalid SMTP hostname.")
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "169.254.169.254", "metadata.google.internal"}:
        raise ValueError("Blocked loopback or cloud metadata SMTP host.")
    if not allow_private_lan and (host.endswith(".local") or host.endswith(".internal")):
        raise ValueError("Blocked internal SMTP hostname.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked loopback or link-local SMTP IP address.")
        if not allow_private_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private SMTP IP address.")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise
    return host


def _normalize_phone_digits(raw: str) -> str:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 9 and digits.startswith("7"):
        digits = f"967{digits}"
    return digits


def _parse_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


# ------------------------------------------------------------------
# 2. Default Bilingual Event Templates
# ------------------------------------------------------------------
OMNICHANNEL_DEFAULT_TEMPLATES: dict[str, dict[str, str]] = {
    "ADMISSION_SUBMITTED": {
        "subject_ar": "تم استلام طلب القبول رقم {{application_no}} — {{institution_name}}",
        "subject_en": "Admission Application Received {{application_no}} — {{institution_name}}",
        "body_ar": (
            "مرحباً {{student_name}}،\n"
            "تم استلام طلب القبول الخاص بك في {{institution_name}} بنجاح.\n"
            "رقم الطلب المرجعي: {{application_no}}\n"
            "رابط متابعة حالة الطلب: {{tracking_url}}"
        ),
        "body_en": (
            "Hello {{student_name}},\n"
            "Your admission application to {{institution_name}} has been received.\n"
            "Reference No: {{application_no}}\n"
            "Track application status: {{tracking_url}}"
        ),
    },
    "ADMISSION_PROVISIONED": {
        "subject_ar": "تهانينا! تم قبولك وإصدار الرقم الأكاديمي — {{institution_name}}",
        "subject_en": "Congratulations! Admission Approved & Academic ID Issued — {{institution_name}}",
        "body_ar": (
            "تهانينا {{student_name}}،\n"
            "تم اعتماد قبولك في {{institution_name}} (رقم الطلب: {{application_no}}).\n"
            "الرقم الأكاديمي / الدخول: {{academic_no}}\n"
            "رابط تفعيل الحساب والدخول للبوابة: {{tracking_url}}"
        ),
        "body_en": (
            "Congratulations {{student_name}},\n"
            "Your admission to {{institution_name}} (Application {{application_no}}) is approved.\n"
            "Academic ID / Username: {{academic_no}}\n"
            "Portal login & activation link: {{tracking_url}}"
        ),
    },
    "PASSWORD_RESET_OR_INVITE": {
        "subject_ar": "رابط تفعيل / استعادة كلمة المرور — {{institution_name}}",
        "subject_en": "Account Activation / Password Reset Link — {{institution_name}}",
        "body_ar": (
            "مرحباً {{student_name}}،\n"
            "استخدم الرابط التالي لتعيين أو استعادة كلمة المرور الخاصة بحسابك في {{institution_name}}:\n"
            "{{tracking_url}}"
        ),
        "body_en": (
            "Hello {{student_name}},\n"
            "Use the link below to activate your account or reset your password at {{institution_name}}:\n"
            "{{tracking_url}}"
        ),
    },
    "TUITION_PAYMENT_APPROVED": {
        "subject_ar": "تم اعتماد سداد الرسوم وإصدار السند رقم {{receipt_no}} — {{institution_name}}",
        "subject_en": "Tuition Payment Approved & Receipt {{receipt_no}} Issued — {{institution_name}}",
        "body_ar": (
            "مرحباً {{student_name}}،\n"
            "تمت مراجعة واعتماد دفعة الرسوم الدراسية بنجاح في {{institution_name}}.\n"
            "رقم السند الرسمي: {{receipt_no}}\n"
            "المبلغ المعتمد: {{amount}}\n"
            "تحميل السند الرسمي برمز QR: {{tracking_url}}"
        ),
        "body_en": (
            "Hello {{student_name}},\n"
            "Your tuition payment at {{institution_name}} has been verified and posted.\n"
            "Official Receipt No: {{receipt_no}}\n"
            "Approved Amount: {{amount}}\n"
            "Download QR Official Receipt: {{tracking_url}}"
        ),
    },
    "ATTENDANCE_WARNING_15": {
        "subject_ar": "إنذار غياب (15%+) في مقرر {{course_name}} — {{institution_name}}",
        "subject_en": "Attendance Warning (15%+) in {{course_name}} — {{institution_name}}",
        "body_ar": (
            "تنبيه أكاديمي للطالب/ة {{student_name}} في {{institution_name}}:\n"
            "بلغت نسبة الغياب في مقرر ({{course_name}}) {{absence_pct}}% (تجاوزت حد الإنذار 15%).\n"
            "يرجى الالتزام بالحضور لتجنب الحرمان من دخول الاختبار النهائي."
        ),
        "body_en": (
            "Academic attendance notice for {{student_name}} at {{institution_name}}:\n"
            "Your absence rate in {{course_name}} has reached {{absence_pct}}% (15%+ warning threshold).\n"
            "Please attend regularly to avoid final exam deprivation (DN)."
        ),
    },
    "ATTENDANCE_DEPRIVED_DN": {
        "subject_ar": "إشعار حرمان من الامتحان (DN — 25%+) في مقرر {{course_name}} — {{institution_name}}",
        "subject_en": "Exam Deprivation Notice (DN — 25%+) in {{course_name}} — {{institution_name}}",
        "body_ar": (
            "إشعار أكاديمي هام للطالب/ة {{student_name}} في {{institution_name}}:\n"
            "بلغت نسبة الغياب في مقرر ({{course_name}}) {{absence_pct}}% وتم تسجيل حالة الحرمان (DN).\n"
            "يرجى مراجعة شؤون الطلاب والعمادة فوراً في حال وجود عذر رسمي."
        ),
        "body_en": (
            "Important academic notice for {{student_name}} at {{institution_name}}:\n"
            "Your absence rate in {{course_name}} reached {{absence_pct}}%, triggering Deprived (DN) status.\n"
            "Contact Student Affairs immediately if you hold an official excuse."
        ),
    },
    "SAAS_SUBSCRIPTION_APPROVED": {
        "subject_ar": "تم اعتماد سداد اشتراك المنصة {{receipt_no}} — {{institution_name}}",
        "subject_en": "SaaS Subscription Payment Approved {{receipt_no}} — {{institution_name}}",
        "body_ar": (
            "مرحباً فريق {{institution_name}}،\n"
            "تم اعتماد دفعة اشتراك المنصة السحابية بنجاح.\n"
            "رقم الفاتورة / المرجع: {{receipt_no}}\n"
            "المبلغ المعتمد: {{amount}}\n"
            "الحساب مفعّل بالكامل."
        ),
        "body_en": (
            "Hello {{institution_name}} team,\n"
            "Your EduCloud ERP SaaS subscription payment has been approved.\n"
            "Invoice / Reference: {{receipt_no}}\n"
            "Approved Amount: {{amount}}\n"
            "Your institutional workspace is fully active."
        ),
    },
}


# ------------------------------------------------------------------
# 3. Control-Plane Platform Notification Settings (DB + .env fallback)
# ------------------------------------------------------------------
async def load_platform_notification_settings() -> dict[str, Any]:
    """Loads decrypted Platform Notification Settings from Control Plane DB with `.env` fallback."""
    row: dict[str, Any] = {}
    try:
        async with ControlSessionLocal() as ctrl_db:
            res = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT smtp_enabled, smtp_host, smtp_port, smtp_username, smtp_password_encrypted,
                               smtp_from_email, smtp_from_name, smtp_use_tls, smtp_use_ssl,
                               whatsapp_enabled, whatsapp_provider, whatsapp_endpoint_url,
                               whatsapp_sender_id, whatsapp_api_token_encrypted, whatsapp_extra_config,
                               webhook_enabled, webhook_url, webhook_secret_encrypted,
                               allow_tenant_fallback,
                               last_smtp_test_at, last_smtp_test_status, last_smtp_test_error,
                               last_whatsapp_test_at, last_whatsapp_test_status, last_whatsapp_test_error,
                               updated_at
                        FROM platform_notification_settings
                        WHERE singleton_key = 'default'
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
            if res:
                row = dict(res)
    except Exception as exc:
        logger.debug("platform_notification_settings lookup fallback to .env: %s", exc)

    # Effective SMTP: DB if enabled & host present, else .env
    smtp_cfg: dict[str, Any] | None = None
    if row.get("smtp_enabled") and (row.get("smtp_host") or "").strip():
        pwd = ""
        if row.get("smtp_password_encrypted"):
            try:
                pwd = decrypt_secret(row["smtp_password_encrypted"])
            except Exception:
                pwd = ""
        smtp_cfg = {
            "source": "platform_db",
            "host": str(row["smtp_host"]).strip(),
            "port": int(row.get("smtp_port") or 587),
            "username": str(row.get("smtp_username") or "").strip(),
            "password": pwd,
            "from_email": str(row.get("smtp_from_email") or row.get("smtp_username") or "noreply@edu-ye.online").strip(),
            "from_name": str(row.get("smtp_from_name") or "EduCloud ERP").strip(),
            "use_tls": bool(row.get("smtp_use_tls", True)),
            "use_ssl": bool(row.get("smtp_use_ssl", False)),
        }
    else:
        env_host = (os.getenv("SMTP_HOST") or settings.SMTP_HOST or "").strip()
        if env_host:
            env_port = int(os.getenv("SMTP_PORT") or settings.SMTP_PORT or 587)
            env_user = (os.getenv("SMTP_USERNAME") or settings.SMTP_USERNAME or "").strip()
            env_pass = (os.getenv("SMTP_PASSWORD") or settings.SMTP_PASSWORD or "").strip()
            env_from = (os.getenv("SMTP_FROM_EMAIL") or settings.SMTP_FROM_EMAIL or env_user or "noreply@edu-ye.online").strip()
            env_name = (os.getenv("SMTP_FROM_NAME") or settings.SMTP_FROM_NAME or "EduCloud ERP").strip()
            smtp_cfg = {
                "source": "platform_env",
                "host": env_host,
                "port": env_port,
                "username": env_user,
                "password": env_pass,
                "from_email": env_from,
                "from_name": env_name,
                "use_tls": bool(settings.SMTP_USE_TLS),
                "use_ssl": bool(settings.SMTP_USE_SSL or env_port == 465),
            }

    # Effective WhatsApp / Webhook: DB if enabled, else .env
    wa_cfg: dict[str, Any] | None = None
    db_wa_provider = str(row.get("whatsapp_provider") or "NONE").upper()
    if row.get("whatsapp_enabled") and db_wa_provider != "NONE":
        token = ""
        if row.get("whatsapp_api_token_encrypted"):
            try:
                token = decrypt_secret(row["whatsapp_api_token_encrypted"])
            except Exception:
                token = ""
        wh_secret = ""
        if row.get("webhook_secret_encrypted"):
            try:
                wh_secret = decrypt_secret(row["webhook_secret_encrypted"])
            except Exception:
                wh_secret = ""
        wa_cfg = {
            "source": "platform_db",
            "provider": db_wa_provider,
            "endpoint_url": str(row.get("whatsapp_endpoint_url") or row.get("webhook_url") or "").strip(),
            "sender_id": str(row.get("whatsapp_sender_id") or "").strip(),
            "api_token": token,
            "webhook_secret": wh_secret or token,
            "extra_config": _parse_json_dict(row.get("whatsapp_extra_config")),
        }
    elif row.get("webhook_enabled") and (row.get("webhook_url") or "").strip():
        wh_secret = ""
        if row.get("webhook_secret_encrypted"):
            try:
                wh_secret = decrypt_secret(row["webhook_secret_encrypted"])
            except Exception:
                wh_secret = ""
        wa_cfg = {
            "source": "platform_db",
            "provider": "WEBHOOK_HMAC",
            "endpoint_url": str(row["webhook_url"]).strip(),
            "sender_id": "",
            "api_token": wh_secret,
            "webhook_secret": wh_secret,
            "extra_config": _parse_json_dict(row.get("whatsapp_extra_config")),
        }
    else:
        env_wa_provider = (os.getenv("WHATSAPP_PROVIDER") or settings.WHATSAPP_PROVIDER or "NONE").strip().upper()
        env_wa_endpoint = (os.getenv("WHATSAPP_ENDPOINT_URL") or settings.WHATSAPP_ENDPOINT_URL or "").strip()
        env_wa_token = (os.getenv("WHATSAPP_API_TOKEN") or settings.WHATSAPP_API_TOKEN or "").strip()
        env_wa_sender = (os.getenv("WHATSAPP_SENDER_ID") or settings.WHATSAPP_SENDER_ID or "").strip()
        env_wh_url = (os.getenv("NOTIFICATION_WEBHOOK_URL") or settings.NOTIFICATION_WEBHOOK_URL or "").strip()
        env_wh_secret = (os.getenv("NOTIFICATION_WEBHOOK_SECRET") or settings.NOTIFICATION_WEBHOOK_SECRET or "").strip()
        if env_wa_provider != "NONE" and (env_wa_endpoint or env_wa_sender):
            wa_cfg = {
                "source": "platform_env",
                "provider": env_wa_provider,
                "endpoint_url": env_wa_endpoint,
                "sender_id": env_wa_sender,
                "api_token": env_wa_token,
                "webhook_secret": env_wh_secret or env_wa_token,
                "extra_config": {},
            }
        elif env_wh_url and env_wh_secret:
            wa_cfg = {
                "source": "platform_env",
                "provider": "WEBHOOK_HMAC",
                "endpoint_url": env_wh_url,
                "sender_id": "",
                "api_token": env_wh_secret,
                "webhook_secret": env_wh_secret,
                "extra_config": {},
            }

    return {
        "raw": row,
        "smtp": smtp_cfg,
        "whatsapp": wa_cfg,
        "allow_tenant_fallback": bool(row.get("allow_tenant_fallback", True)),
    }


async def get_masked_platform_notification_settings() -> dict[str, Any]:
    """Returns Platform Notification Settings with ALL secrets masked (never plaintext)."""
    loaded = await load_platform_notification_settings()
    row = loaded["raw"]
    has_smtp_pwd, smtp_pwd_masked = mask_secret(row.get("smtp_password_encrypted"))
    has_wa_tok, wa_tok_masked = mask_secret(row.get("whatsapp_api_token_encrypted"))
    has_wh_sec, wh_sec_masked = mask_secret(row.get("webhook_secret_encrypted"))

    def _iso(v: Any) -> str | None:
        return v.isoformat() if hasattr(v, "isoformat") else None

    return {
        "smtp_enabled": bool(row.get("smtp_enabled", False)),
        "smtp_host": row.get("smtp_host") or "",
        "smtp_port": int(row.get("smtp_port") or 587),
        "smtp_username": row.get("smtp_username") or "",
        "has_smtp_password": has_smtp_pwd,
        "smtp_password_masked": smtp_pwd_masked,
        "smtp_from_email": row.get("smtp_from_email") or "",
        "smtp_from_name": row.get("smtp_from_name") or "EduCloud ERP",
        "smtp_use_tls": bool(row.get("smtp_use_tls", True)),
        "smtp_use_ssl": bool(row.get("smtp_use_ssl", False)),
        "effective_smtp_source": loaded["smtp"]["source"] if loaded["smtp"] else "none",
        "whatsapp_enabled": bool(row.get("whatsapp_enabled", False)),
        "whatsapp_provider": str(row.get("whatsapp_provider") or "NONE").upper(),
        "whatsapp_endpoint_url": row.get("whatsapp_endpoint_url") or "",
        "whatsapp_sender_id": row.get("whatsapp_sender_id") or "",
        "has_whatsapp_api_token": has_wa_tok,
        "whatsapp_api_token_masked": wa_tok_masked,
        "whatsapp_extra_config": _parse_json_dict(row.get("whatsapp_extra_config")),
        "webhook_enabled": bool(row.get("webhook_enabled", False)),
        "webhook_url": row.get("webhook_url") or "",
        "has_webhook_secret": has_wh_sec,
        "webhook_secret_masked": wh_sec_masked,
        "effective_whatsapp_source": loaded["whatsapp"]["source"] if loaded["whatsapp"] else "none",
        "allow_tenant_fallback": bool(row.get("allow_tenant_fallback", True)),
        "last_smtp_test_at": _iso(row.get("last_smtp_test_at")),
        "last_smtp_test_status": row.get("last_smtp_test_status"),
        "last_smtp_test_error": row.get("last_smtp_test_error"),
        "last_whatsapp_test_at": _iso(row.get("last_whatsapp_test_at")),
        "last_whatsapp_test_status": row.get("last_whatsapp_test_status"),
        "last_whatsapp_test_error": row.get("last_whatsapp_test_error"),
        "updated_at": _iso(row.get("updated_at")),
    }


async def save_platform_notification_settings(
    payload: dict[str, Any],
    *,
    actor_label: str,
) -> dict[str, Any]:
    """Validates, Fernet-encrypts secrets, and persists Platform Notification Settings."""
    smtp_host = str(payload.get("smtp_host") or "").strip()
    smtp_enabled = bool(payload.get("smtp_enabled", False))
    if smtp_enabled or smtp_host:
        smtp_host = validate_smtp_hostname(smtp_host, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)

    wa_provider = str(payload.get("whatsapp_provider") or "NONE").strip().upper()
    if wa_provider not in VALID_WHATSAPP_PROVIDERS:
        raise ValueError(f"Unsupported WhatsApp/Webhook provider: {wa_provider}")
    wa_enabled = bool(payload.get("whatsapp_enabled", False))
    wa_endpoint = str(payload.get("whatsapp_endpoint_url") or "").strip()
    if wa_endpoint:
        wa_endpoint = validate_outbound_http_url(wa_endpoint, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)

    wh_enabled = bool(payload.get("webhook_enabled", False))
    wh_url = str(payload.get("webhook_url") or "").strip()
    if wh_enabled or wh_url:
        wh_url = validate_outbound_http_url(wh_url, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)

    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT smtp_password_encrypted, whatsapp_api_token_encrypted, webhook_secret_encrypted
                    FROM platform_notification_settings
                    WHERE singleton_key = 'default'
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

        new_smtp_pwd = (payload.get("smtp_password") or "").strip()
        smtp_pwd_enc = (
            encrypt_secret(new_smtp_pwd)
            if new_smtp_pwd
            else (existing["smtp_password_encrypted"] if existing else None)
        )

        new_wa_tok = (payload.get("whatsapp_api_token") or "").strip()
        wa_tok_enc = (
            encrypt_secret(new_wa_tok)
            if new_wa_tok
            else (existing["whatsapp_api_token_encrypted"] if existing else None)
        )

        new_wh_sec = (payload.get("webhook_secret") or "").strip()
        wh_sec_enc = (
            encrypt_secret(new_wh_sec)
            if new_wh_sec
            else (existing["webhook_secret_encrypted"] if existing else None)
        )

        extra_cfg = payload.get("whatsapp_extra_config")
        if not isinstance(extra_cfg, dict):
            extra_cfg = {}

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_notification_settings (
                    singleton_key,
                    smtp_enabled, smtp_host, smtp_port, smtp_username, smtp_password_encrypted,
                    smtp_from_email, smtp_from_name, smtp_use_tls, smtp_use_ssl,
                    whatsapp_enabled, whatsapp_provider, whatsapp_endpoint_url,
                    whatsapp_sender_id, whatsapp_api_token_encrypted, whatsapp_extra_config,
                    webhook_enabled, webhook_url, webhook_secret_encrypted,
                    allow_tenant_fallback, updated_by, updated_at
                )
                VALUES (
                    'default',
                    :smtp_enabled, :smtp_host, :smtp_port, :smtp_username, :smtp_pwd_enc,
                    :smtp_from_email, :smtp_from_name, :smtp_use_tls, :smtp_use_ssl,
                    :wa_enabled, :wa_provider, :wa_endpoint,
                    :wa_sender, :wa_tok_enc, CAST(:wa_extra AS jsonb),
                    :wh_enabled, :wh_url, :wh_sec_enc,
                    :allow_fallback, :actor, NOW()
                )
                ON CONFLICT (singleton_key) DO UPDATE SET
                    smtp_enabled = EXCLUDED.smtp_enabled,
                    smtp_host = EXCLUDED.smtp_host,
                    smtp_port = EXCLUDED.smtp_port,
                    smtp_username = EXCLUDED.smtp_username,
                    smtp_password_encrypted = EXCLUDED.smtp_password_encrypted,
                    smtp_from_email = EXCLUDED.smtp_from_email,
                    smtp_from_name = EXCLUDED.smtp_from_name,
                    smtp_use_tls = EXCLUDED.smtp_use_tls,
                    smtp_use_ssl = EXCLUDED.smtp_use_ssl,
                    whatsapp_enabled = EXCLUDED.whatsapp_enabled,
                    whatsapp_provider = EXCLUDED.whatsapp_provider,
                    whatsapp_endpoint_url = EXCLUDED.whatsapp_endpoint_url,
                    whatsapp_sender_id = EXCLUDED.whatsapp_sender_id,
                    whatsapp_api_token_encrypted = EXCLUDED.whatsapp_api_token_encrypted,
                    whatsapp_extra_config = EXCLUDED.whatsapp_extra_config,
                    webhook_enabled = EXCLUDED.webhook_enabled,
                    webhook_url = EXCLUDED.webhook_url,
                    webhook_secret_encrypted = EXCLUDED.webhook_secret_encrypted,
                    allow_tenant_fallback = EXCLUDED.allow_tenant_fallback,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {
                "smtp_enabled": smtp_enabled and bool(smtp_host),
                "smtp_host": smtp_host,
                "smtp_port": int(payload.get("smtp_port") or 587),
                "smtp_username": (payload.get("smtp_username") or "").strip() or None,
                "smtp_pwd_enc": smtp_pwd_enc,
                "smtp_from_email": (payload.get("smtp_from_email") or "").strip() or None,
                "smtp_from_name": (payload.get("smtp_from_name") or "EduCloud ERP").strip(),
                "smtp_use_tls": bool(payload.get("smtp_use_tls", True)),
                "smtp_use_ssl": bool(payload.get("smtp_use_ssl", False)),
                "wa_enabled": wa_enabled and wa_provider != "NONE",
                "wa_provider": wa_provider,
                "wa_endpoint": wa_endpoint or None,
                "wa_sender": (payload.get("whatsapp_sender_id") or "").strip() or None,
                "wa_tok_enc": wa_tok_enc,
                "wa_extra": json.dumps(extra_cfg, ensure_ascii=False),
                "wh_enabled": wh_enabled and bool(wh_url),
                "wh_url": wh_url or None,
                "wh_sec_enc": wh_sec_enc,
                "allow_fallback": bool(payload.get("allow_tenant_fallback", True)),
                "actor": actor_label[:180],
            },
        )
        await ctrl_db.commit()

    return await get_masked_platform_notification_settings()


# ------------------------------------------------------------------
# 4. Live Provider Adapters (SMTP, Evolution, Meta Cloud, UltraMsg, Twilio, HMAC Webhook)
# ------------------------------------------------------------------
def send_smtp_message_sync(
    cfg: dict[str, Any],
    *,
    recipient: str,
    subject: str | None,
    body: str,
) -> str:
    host = validate_smtp_hostname(str(cfg.get("host") or ""), allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
    port = int(cfg.get("port") or 587)
    use_ssl = bool(cfg.get("use_ssl", port == 465))
    use_tls = bool(cfg.get("use_tls", not use_ssl))
    username = str(cfg.get("username") or "").strip()
    password = str(cfg.get("password") or "")
    from_email = str(cfg.get("from_email") or username or "noreply@edu-ye.online").strip()
    from_name = str(cfg.get("from_name") or "").strip()

    msg = EmailMessage()
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = recipient.strip()
    msg["Subject"] = (subject or "EduCloud ERP Notification").strip()
    msg.set_content(body, charset="utf-8")

    smtp_cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_cls(host, port, timeout=HTTP_TIMEOUT_SECONDS) as server:
        if not use_ssl and use_tls:
            server.ehlo()
            server.starttls()
            server.ehlo()
        if username and password:
            server.login(username, password)
        server.send_message(msg)

    digest = hashlib.sha256(f"{recipient}:{subject}:{body}".encode("utf-8")).hexdigest()[:12]
    return f"smtp-{digest}"


async def send_whatsapp_or_webhook_message(
    client: httpx.AsyncClient,
    cfg: dict[str, Any],
    *,
    recipient: str,
    body: str,
    subject: str | None = None,
    event_code: str = "NOTIFICATION",
    tenant_slug: str = "platform",
    metadata: dict[str, Any] | None = None,
) -> str:
    """Dispatches via Evolution API, Meta Cloud API, UltraMsg, Twilio, or Custom HMAC-SHA256 Webhook."""
    provider = str(cfg.get("provider") or "META_CLOUD").strip().upper()
    endpoint_raw = str(cfg.get("endpoint_url") or "").strip()
    sender_id = str(cfg.get("sender_id") or "").strip()
    api_token = str(cfg.get("api_token") or "").strip()
    webhook_secret = str(cfg.get("webhook_secret") or api_token).strip()
    extra = _parse_json_dict(cfg.get("extra_config"))

    if provider == "EVOLUTION_API":
        instance = str(extra.get("instance_name") or sender_id or "default").strip()
        base = endpoint_raw.rstrip("/")
        if not base:
            raise ValueError("Evolution API requires endpoint_url (e.g. https://evo.example.com).")
        url = (
            base
            if "/message/sendText/" in base
            else f"{base}/message/sendText/{instance}"
        )
        safe_url = validate_outbound_http_url(url, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
        resp = await client.post(
            safe_url,
            json={"number": _normalize_phone_digits(recipient), "text": body},
            headers={"apikey": api_token, "Content-Type": "application/json"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        data = resp.json() if resp.content else {}
        key_obj = data.get("key") if isinstance(data, dict) else {}
        msg_id = key_obj.get("id") if isinstance(key_obj, dict) else None
        return str(msg_id or f"evo-{resp.status_code}")

    if provider == "ULTRAMSG":
        base = endpoint_raw.rstrip("/")
        if not base:
            instance = str(extra.get("instance_id") or sender_id).strip()
            if not instance:
                raise ValueError("UltraMsg requires endpoint_url or instance_id.")
            base = f"https://api.ultramsg.com/{instance}"
        url = base if base.endswith("/messages/chat") else f"{base}/messages/chat"
        safe_url = validate_outbound_http_url(url, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
        resp = await client.post(
            safe_url,
            json={"token": api_token, "to": _normalize_phone_digits(recipient), "body": body},
            headers={"Content-Type": "application/json"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        data = resp.json() if resp.content else {}
        return str((data.get("id") if isinstance(data, dict) else None) or f"umsg-{resp.status_code}")

    if provider == "TWILIO":
        account_sid = str(extra.get("account_sid") or sender_id).strip()
        from_whatsapp = str(extra.get("from_number") or sender_id).strip()
        if not account_sid or not api_token:
            raise ValueError("Twilio WhatsApp requires account_sid (extra_config/sender_id) and auth token.")
        url = endpoint_raw or f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
        safe_url = validate_outbound_http_url(url, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
        from_val = from_whatsapp if from_whatsapp.startswith("whatsapp:") else f"whatsapp:+{_normalize_phone_digits(from_whatsapp)}"
        to_val = recipient if recipient.startswith("whatsapp:") else f"whatsapp:+{_normalize_phone_digits(recipient)}"
        resp = await client.post(
            safe_url,
            data={"From": from_val, "To": to_val, "Body": body},
            auth=(account_sid, api_token),
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        data = resp.json() if resp.content else {}
        return str((data.get("sid") if isinstance(data, dict) else None) or f"twilio-{resp.status_code}")

    if provider == "WEBHOOK_HMAC":
        if not endpoint_raw:
            raise ValueError("Custom Signed Webhook requires webhook_url / endpoint_url.")
        if not webhook_secret:
            raise ValueError("Custom Signed Webhook requires an HMAC signing secret.")
        safe_url = validate_outbound_http_url(endpoint_raw, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
        raw_body, headers = build_signed_webhook_request(
            secret=webhook_secret,
            event_code=event_code,
            tenant_slug=tenant_slug,
            recipient=recipient,
            subject=subject,
            body=body,
            metadata=metadata,
        )
        resp = await client.post(
            safe_url,
            content=raw_body.encode("utf-8"),
            headers=headers,
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return f"wh-{resp.status_code}-{headers['X-EduERP-Timestamp']}"

    # Default: META_CLOUD (WhatsApp Cloud API)
    phone_id = str(sender_id or extra.get("phone_number_id") or "").strip()
    default_url = f"https://graph.facebook.com/v21.0/{phone_id}/messages" if phone_id else ""
    safe_url = validate_outbound_http_url(endpoint_raw or default_url, allow_private_lan=ALLOW_PRIVATE_PROVIDERS)
    resp = await client.post(
        safe_url,
        json={
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": _normalize_phone_digits(recipient) or recipient.strip(),
            "type": "text",
            "text": {"preview_url": False, "body": body},
        },
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        },
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    data = resp.json() if resp.content else {}
    msgs = data.get("messages") if isinstance(data, dict) else None
    if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict) and msgs[0].get("id"):
        return str(msgs[0]["id"])
    return f"wa-{resp.status_code}"


# ------------------------------------------------------------------
# 5. Tenant Effective Provider Resolution (Tenant DB + Platform Fallback)
# ------------------------------------------------------------------
async def resolve_effective_tenant_smtp(db: AsyncSession) -> dict[str, Any] | None:
    """Resolves Tenant SMTP (`tenant_smtp_settings` -> `communication_channels(EMAIL)` -> Platform relay)."""
    row = (
        await db.execute(
            text(
                """
                SELECT host, port, username, password_encrypted, from_email, from_name,
                       use_tls, use_ssl, is_enabled
                FROM tenant_smtp_settings
                WHERE singleton_key = 'default'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if row and row["is_enabled"] and (row["host"] or "").strip():
        pwd = ""
        if row["password_encrypted"]:
            try:
                pwd = decrypt_secret(row["password_encrypted"])
            except Exception:
                pwd = ""
        return {
            "source": "tenant",
            "host": str(row["host"]).strip(),
            "port": int(row["port"] or 587),
            "username": str(row["username"] or "").strip(),
            "password": pwd,
            "from_email": str(row["from_email"] or row["username"] or "").strip(),
            "from_name": str(row["from_name"] or "").strip(),
            "use_tls": bool(row["use_tls"]),
            "use_ssl": bool(row["use_ssl"]),
        }

    # Check communication_channels(EMAIL)
    ch = (
        await db.execute(
            text(
                """
                SELECT endpoint_url, sender_id, api_key_encrypted, extra_config, is_active
                FROM communication_channels
                WHERE channel = 'EMAIL'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    use_platform_fallback = True
    if ch:
        extra = _parse_json_dict(ch["extra_config"])
        use_platform_fallback = bool(extra.get("use_platform_fallback", True))
        if ch["is_active"] and (extra.get("smtp_host") or ch["endpoint_url"]):
            pwd = ""
            if ch["api_key_encrypted"]:
                try:
                    pwd = decrypt_secret(ch["api_key_encrypted"])
                except Exception:
                    pwd = ""
            return {
                "source": "tenant_channel",
                "host": str(extra.get("smtp_host") or ch["endpoint_url"]).strip(),
                "port": int(extra.get("smtp_port") or 587),
                "username": str(extra.get("smtp_username") or ch["sender_id"] or "").strip(),
                "password": pwd,
                "from_email": str(ch["sender_id"] or extra.get("smtp_username") or "").strip(),
                "from_name": str(extra.get("from_name") or "").strip(),
                "use_tls": bool(extra.get("use_tls", True)),
                "use_ssl": bool(extra.get("use_ssl", False)),
            }

    if use_platform_fallback:
        plat = await load_platform_notification_settings()
        if plat["allow_tenant_fallback"] and plat["smtp"]:
            return {**plat["smtp"], "source": "platform"}

    return None


async def resolve_effective_tenant_whatsapp(db: AsyncSession) -> dict[str, Any] | None:
    """Resolves Tenant WhatsApp/Webhook (`communication_channels(WHATSAPP)` -> Platform relay)."""
    ch = (
        await db.execute(
            text(
                """
                SELECT provider_name, endpoint_url, sender_id, api_key_encrypted, extra_config, is_active
                FROM communication_channels
                WHERE channel = 'WHATSAPP'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    use_platform_fallback = True
    if ch:
        extra = _parse_json_dict(ch["extra_config"])
        use_platform_fallback = bool(extra.get("use_platform_fallback", True))
        prov = str(ch["provider_name"] or "META_CLOUD").strip().upper()
        if prov == "META_WHATSAPP":
            prov = "META_CLOUD"
        if ch["is_active"] and prov != "NONE" and (ch["endpoint_url"] or ch["sender_id"]):
            tok = ""
            if ch["api_key_encrypted"]:
                try:
                    tok = decrypt_secret(ch["api_key_encrypted"])
                except Exception:
                    tok = ""
            return {
                "source": "tenant",
                "provider": prov,
                "endpoint_url": str(ch["endpoint_url"] or "").strip(),
                "sender_id": str(ch["sender_id"] or "").strip(),
                "api_token": tok,
                "webhook_secret": tok,
                "extra_config": extra,
            }

    if use_platform_fallback:
        plat = await load_platform_notification_settings()
        if plat["allow_tenant_fallback"] and plat["whatsapp"]:
            return {**plat["whatsapp"], "source": "platform"}

    return None


# ------------------------------------------------------------------
# 6. Event Enqueue + Non-Blocking Background Dispatch Trigger
# ------------------------------------------------------------------
async def _resolve_template_for_event(
    db: AsyncSession,
    *,
    event_code: str,
    channel: str,
    locale: str,
    variables: dict[str, Any],
) -> tuple[str | None, str]:
    code = event_code.strip().upper()
    ch = channel.strip().upper()
    lang = "en" if str(locale or "ar").lower().startswith("en") else "ar"

    tpl = (
        await db.execute(
            text(
                """
                SELECT subject_en, subject_ar, body_en, body_ar
                FROM communication_templates
                WHERE event_code = :code
                  AND channel = :ch
                  AND is_active = TRUE
                LIMIT 1
                """
            ),
            {"code": code, "ch": ch},
        )
    ).mappings().first()

    if tpl:
        raw_sub = tpl["subject_en"] if lang == "en" else tpl["subject_ar"]
        raw_body = tpl["body_en"] if lang == "en" else tpl["body_ar"]
        return (
            render_notification_template(raw_sub, variables) if raw_sub else None,
            render_notification_template(raw_body, variables),
        )

    default_tpl = OMNICHANNEL_DEFAULT_TEMPLATES.get(code)
    if default_tpl:
        sub = render_notification_template(default_tpl[f"subject_{lang}"], variables)
        body = render_notification_template(default_tpl[f"body_{lang}"], variables)
        return sub, body

    fallback_body = str(variables.get("message") or f"{code}: {variables.get('institution_name', '')}")
    return str(variables.get("subject") or code), fallback_body


async def dispatch_tenant_outbox_now(tenant_slug: str, batch_size: int = 20) -> dict[str, Any]:
    """Non-blocking helper invoked via FastAPI BackgroundTasks for prompt outbox delivery."""
    try:
        from app.worker import _load_active_tenants, _process_tenant_outbox_async

        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "processed": 0}
        return await _process_tenant_outbox_async(tenants[0], batch_size=batch_size)
    except Exception as exc:
        logger.warning("[OUTBOX BG DISPATCH] tenant=%s deferred to Celery worker: %s", tenant_slug, exc)
        return {"tenant_slug": tenant_slug, "processed": 0, "error": str(exc)[:240]}


async def enqueue_domain_event_notifications(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    event_code: str,
    email: str | None = None,
    phone: str | None = None,
    locale: str | None = None,
    variables: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    background_tasks: BackgroundTasks | None = None,
    channels: list[Literal["EMAIL", "WHATSAPP", "SMS"]] | None = None,
) -> list[dict[str, Any]]:
    """Enqueues EMAIL and/or WHATSAPP notifications into `notification_outbox` and optionally triggers prompt delivery."""
    brand_cfg = tenant.branding_config if isinstance(tenant.branding_config, dict) else {}
    lang = "en" if str(locale or tenant.default_locale or "ar").lower().startswith("en") else "ar"
    inst_name = str(
        brand_cfg.get("brand_name_en" if lang == "en" else "brand_name_ar")
        or brand_cfg.get("brand_name_ar")
        or brand_cfg.get("brand_name_en")
        or tenant.slug
    )

    vars_map: dict[str, Any] = {
        "institution_name": inst_name,
        **(variables or {}),
    }
    meta_map: dict[str, Any] = {
        "event_code": event_code.strip().upper(),
        "tenant_slug": tenant.slug,
        **(metadata or {}),
    }

    target_channels: list[tuple[str, str]] = []
    allowed = set(channels) if channels else {"EMAIL", "WHATSAPP"}
    if "EMAIL" in allowed and email and "@" in email:
        target_channels.append(("EMAIL", email.strip()))
    if "WHATSAPP" in allowed and phone and len(_normalize_phone_digits(phone)) >= 6:
        target_channels.append(("WHATSAPP", phone.strip()))
    elif "SMS" in allowed and phone and len(_normalize_phone_digits(phone)) >= 6:
        target_channels.append(("SMS", phone.strip()))

    queued: list[dict[str, Any]] = []
    for ch, recipient in target_channels:
        sub, body = await _resolve_template_for_event(
            db,
            event_code=event_code,
            channel=ch,
            locale=lang,
            variables=vars_map,
        )
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO notification_outbox (
                        channel, recipient, subject, body, status, metadata_json
                    )
                    VALUES (
                        :ch, :rcpt, :sub, :body, 'QUEUED', CAST(:meta AS jsonb)
                    )
                    RETURNING id::text AS id, channel, recipient, subject, status, created_at
                    """
                ),
                {
                    "ch": ch,
                    "rcpt": recipient,
                    "sub": sub,
                    "body": body,
                    "meta": json.dumps(meta_map, ensure_ascii=False),
                },
            )
        ).mappings().one()
        queued.append(dict(row))

    if queued and background_tasks is not None:
        background_tasks.add_task(dispatch_tenant_outbox_now, tenant.slug, 20)

    return queued
