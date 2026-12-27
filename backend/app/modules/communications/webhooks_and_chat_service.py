"""
Omnichannel Communications: Signed Outbound Webhooks, In-App Messaging & External Sharing
=========================================================================================
Provides:
1. Signed Outbound Webhooks (`webhook_subscriptions`, `webhook_deliveries`) with:
   - HMAC-SHA256 signatures (`X-SchoolERP-Signature: sha256=<hex>`) over `<timestamp>.<raw_body>`
   - Constant-time verification (`hmac.compare_digest`) + replay-window protection
   - Strict HTTPS-only SSRF target URL validation
   - Exponential backoff retry calculation & Dead-Letter Queue (DLQ) replay
2. Campus- & Role-Scoped In-App Messaging (`chat_threads`, `chat_participants`, `chat_messages`):
   - RBAC + Campus ABAC + participant membership isolation
   - Teacher office-hour quiet rules (defers non-urgent parent/student messages outside office hours)
   - Read receipts (`last_read_at`) and validated multi-attachment links confined to `/media/<tenant>/`
3. Extended External Sharing Adapters (`WHATSAPP`, `EMAIL`, `SMS`, `PUSH`, `TELEGRAM`) supporting
   multiple attachments per message (PDF, images, audio, docs, archives).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import posixpath
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, assert_campus_access, require_permission
from app.core.tenancy import (
    TenantContext,
    decrypt_secret,
    encrypt_secret,
    get_tenant_db,
    resolve_tenant,
)

webhooks_chat_router = APIRouter()

# ------------------------------------------------------------------
# Constants & Safe Attachment Allowlist (Zero Script Execution)
# ------------------------------------------------------------------
ALLOWED_SHARE_CHANNELS = {"WHATSAPP", "SMS", "EMAIL", "PUSH", "TELEGRAM"}

SAFE_ATTACHMENT_EXTENSIONS: dict[str, str] = {
    # Images
    ".png": "IMAGE",
    ".jpg": "IMAGE",
    ".jpeg": "IMAGE",
    ".webp": "IMAGE",
    # PDF
    ".pdf": "PDF",
    # Documents
    ".docx": "DOCUMENT",
    ".xlsx": "DOCUMENT",
    ".pptx": "DOCUMENT",
    ".txt": "DOCUMENT",
    ".csv": "DOCUMENT",
    # Audio
    ".mp3": "AUDIO",
    ".m4a": "AUDIO",
    ".ogg": "AUDIO",
    ".wav": "AUDIO",
    # Video
    ".mp4": "VIDEO",
    ".webm": "VIDEO",
    # Archives
    ".zip": "ARCHIVE",
}

BLOCKED_ACTIVE_EXTENSIONS = {
    ".php",
    ".phtml",
    ".py",
    ".sh",
    ".bash",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".html",
    ".htm",
    ".svg",
    ".exe",
    ".bat",
    ".cmd",
    ".jsp",
    ".asp",
    ".aspx",
    ".cgi",
    ".pl",
    ".rb",
    ".dll",
    ".so",
}

MAX_CHAT_ATTACHMENTS = 5
MAX_CHAT_ATTACHMENTS_TOTAL_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_SHARE_ATTACHMENTS = 10
MAX_SHARE_ATTACHMENTS_TOTAL_BYTES = 50 * 1024 * 1024  # 50 MB

STAFF_BYPASS_ROLES = {
    "SUPER_ADMIN",
    "SCHOOL_ADMIN",
    "CAMPUS_PRINCIPAL",
    "TEACHER",
    "REGISTRAR",
    "ACCOUNTANT",
    "HR_MANAGER",
}

WEBHOOK_BACKOFF_SCHEDULE_SECONDS = (30, 120, 480, 1920, 3600)


# ------------------------------------------------------------------
# 1. Pure Webhook Security, Signing & Retry Helpers
# ------------------------------------------------------------------
def validate_webhook_target_url(url: str) -> str:
    """Enforces HTTPS-only public destinations and blocks localhost/private/link-local SSRF targets."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Webhook target_url is required.")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError("Webhook target_url must use https:// scheme.")
    if parsed.username or parsed.password:
        raise ValueError("Webhook target_url must not contain embedded credentials.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Webhook target_url must include a valid hostname.")
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal", "169.254.169.254"}:
        raise ValueError(f"Blocked internal/metadata webhook host: {host}")
    if host.endswith((".local", ".internal", ".localhost", ".lan", ".home.arpa")):
        raise ValueError(f"Blocked private DNS suffix for webhook host: {host}")
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise ValueError(f"Blocked non-public IP address for webhook target: {host}")
    return cleaned


def canonical_webhook_body(payload: dict[str, Any]) -> str:
    """Deterministic UTF-8 JSON serialization used for HMAC-SHA256 signing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sign_webhook_payload(secret: str, timestamp: int | str, raw_body: str) -> str:
    """Computes `sha256=<hex>` HMAC-SHA256 signature over `<timestamp>.<raw_body>`."""
    if not secret or len(secret) < 16:
        raise ValueError("Webhook signing secret must be at least 16 characters.")
    signing_input = f"{timestamp}.{raw_body}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    secret: str,
    timestamp: int | str,
    raw_body: str,
    signature_header: str,
    *,
    now_ts: int | None = None,
    max_skew_seconds: int = 300,
) -> bool:
    """Constant-time HMAC-SHA256 verification with replay-window check."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    try:
        ts_int = int(timestamp)
    except (TypeError, ValueError):
        return False
    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current_ts - ts_int) > max(1, int(max_skew_seconds)):
        return False
    expected = sign_webhook_payload(secret, ts_int, raw_body)
    return hmac.compare_digest(expected, signature_header.strip())


def compute_webhook_backoff_seconds(attempt_number: int) -> int:
    """Exponential retry backoff capped at 1 hour."""
    idx = max(0, min(int(attempt_number) - 1, len(WEBHOOK_BACKOFF_SCHEDULE_SECONDS) - 1))
    return WEBHOOK_BACKOFF_SCHEDULE_SECONDS[idx]


def classify_webhook_delivery_failure(
    current_attempt_count: int,
    max_retries: int,
    error_message: str,
    http_status: int | None = None,
) -> dict[str, Any]:
    """Determines whether a failed delivery retries with backoff or moves to DEAD_LETTER."""
    next_attempt = max(1, int(current_attempt_count) + 1)
    retry_limit = max(1, min(10, int(max_retries or 5)))
    # Non-retriable 4xx (except 408 timeout / 429 rate-limit) goes directly to DEAD_LETTER
    non_retriable_4xx = http_status is not None and 400 <= http_status < 500 and http_status not in (408, 429)
    if non_retriable_4xx or next_attempt >= retry_limit:
        return {
            "next_status": "DEAD_LETTER",
            "attempt_count": next_attempt,
            "retry_delay_seconds": 0,
            "dead_lettered": True,
            "error_message": str(error_message)[:1000],
        }
    delay = compute_webhook_backoff_seconds(next_attempt)
    return {
        "next_status": "RETRYING",
        "attempt_count": next_attempt,
        "retry_delay_seconds": delay,
        "dead_lettered": False,
        "error_message": str(error_message)[:1000],
    }


# ------------------------------------------------------------------
# 2. Pure Chat RBAC, Office-Hours Quiet Rules & Attachment Validators
# ------------------------------------------------------------------
def assert_chat_participant_access(
    user: AuthenticatedUser,
    thread_campus_id: str,
    participant_user_ids: Iterable[str],
) -> None:
    """Enforces campus ABAC and participant membership isolation on every chat thread action."""
    assert_campus_access(user, thread_campus_id)
    user_roles = {r.upper() for r in (user.roles or [])}
    if user_roles.intersection({"SUPER_ADMIN", "SCHOOL_ADMIN"}):
        return
    participant_set = {str(uid) for uid in participant_user_ids}
    if str(user.user_id) not in participant_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not a participant in this conversation thread.",
        )


def evaluate_office_hours_policy(
    office_hours: dict[str, Any] | None,
    now_dt: datetime,
    sender_roles: Iterable[str],
    *,
    is_urgent: bool = False,
) -> dict[str, Any]:
    """
    Evaluates teacher office-hour quiet rules for in-app messaging.
    - Teachers/admins can always deliver immediately.
    - Non-urgent parent/student messages sent outside configured office hours are deferred
      until the next office-hour opening (`queued_for_office_hours=True`, `release_at` in UTC).
    - Urgent parent/student messages deliver immediately only when `allow_urgent_override=True`.
    """
    roles_upper = {str(r).upper() for r in sender_roles}
    if roles_upper.intersection(STAFF_BYPASS_ROLES):
        return {
            "allowed_now": True,
            "queued_for_office_hours": False,
            "release_at": None,
            "notice_ar": None,
            "notice_en": None,
        }

    cfg = office_hours or {}
    if not cfg.get("enabled", True):
        return {
            "allowed_now": True,
            "queued_for_office_hours": False,
            "release_at": None,
            "notice_ar": None,
            "notice_en": None,
        }

    tz_name = str(cfg.get("timezone") or "Asia/Aden")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")

    aware_now = now_dt if now_dt.tzinfo is not None else now_dt.replace(tzinfo=timezone.utc)
    local_now = aware_now.astimezone(tz)

    start_hour = max(0, min(23, int(cfg.get("start_hour", 7))))
    end_hour = max(start_hour + 1, min(24, int(cfg.get("end_hour", 16))))
    allowed_days = [int(d) for d in cfg.get("days", [6, 0, 1, 2, 3])]  # Python weekday: 0=Mon..6=Sun (Yemen Sun-Thu)
    allow_urgent = bool(cfg.get("allow_urgent_override", True))

    in_working_day = local_now.weekday() in allowed_days
    in_working_hours = start_hour <= local_now.hour < end_hour

    if in_working_day and in_working_hours:
        return {
            "allowed_now": True,
            "queued_for_office_hours": False,
            "release_at": None,
            "notice_ar": None,
            "notice_en": None,
        }

    if is_urgent and allow_urgent:
        return {
            "allowed_now": True,
            "queued_for_office_hours": False,
            "release_at": None,
            "notice_ar": "تم إرسال الرسالة العاجلة فوراً بتجاوز ساعات الدوام.",
            "notice_en": "Urgent message delivered immediately via office-hours override.",
        }

    # Compute next office-hour opening timestamp
    candidate = local_now.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    if candidate <= local_now or candidate.weekday() not in allowed_days:
        for day_offset in range(0, 8):
            probe = (local_now + timedelta(days=day_offset)).replace(
                hour=start_hour, minute=0, second=0, microsecond=0
            )
            if probe > local_now and probe.weekday() in allowed_days:
                candidate = probe
                break

    release_utc = candidate.astimezone(timezone.utc)
    return {
        "allowed_now": False,
        "queued_for_office_hours": True,
        "release_at": release_utc,
        "notice_ar": (
            f"تم استلام رسالتك خارج ساعات العمل المكتبي للمعلم ({start_hour:02d}:00–{end_hour:02d}:00). "
            "سيتم إشعار المعلم تلقائياً مع بداية الدوام التالي."
        ),
        "notice_en": (
            f"Your message was received outside teacher office hours ({start_hour:02d}:00–{end_hour:02d}:00). "
            "It will be delivered automatically at the next office-hour opening."
        ),
    }


def validate_message_attachments(
    attachments: list[dict[str, Any]],
    tenant_slug: str,
    *,
    max_count: int = MAX_CHAT_ATTACHMENTS,
    max_total_bytes: int = MAX_CHAT_ATTACHMENTS_TOTAL_BYTES,
) -> list[dict[str, Any]]:
    """
    Validates multi-attachment lists for chat & external sharing:
    - Enforces attachment count and total size caps
    - Confines every URL strictly to `/media/<tenant_slug>/...` (no path traversal, no external links)
    - Rejects blocked/script extensions and requires safe allowlisted extensions
    """
    if len(attachments) > max_count:
        raise ValueError(f"Maximum {max_count} attachments allowed per message.")

    normalized_slug = tenant_slug.strip().lower()
    expected_prefix = f"/media/{normalized_slug}/"
    total_bytes = 0
    sanitized: list[dict[str, Any]] = []

    for item in attachments:
        filename = str(item.get("filename") or "").strip()
        url = str(item.get("url") or "").strip()
        size_bytes = int(item.get("size_bytes") or 0)
        mime_type = str(item.get("mime_type") or "application/octet-stream").strip()

        if not filename or not url:
            raise ValueError("Each attachment must include filename and url.")
        if size_bytes < 0:
            raise ValueError("Attachment size_bytes must be non-negative.")

        # Block traversal and non-tenant paths
        if ".." in url or "\\" in url or "\x00" in url:
            raise ValueError("Invalid attachment path: directory traversal rejected.")
        normalized_url = posixpath.normpath(url)
        if not normalized_url.startswith(expected_prefix):
            raise ValueError(
                f"Attachment URL must be confined to tenant media path ({expected_prefix})."
            )

        ext = os.path.splitext(filename.lower())[1]
        url_ext = os.path.splitext(normalized_url.lower())[1]
        if ext in BLOCKED_ACTIVE_EXTENSIONS or url_ext in BLOCKED_ACTIVE_EXTENSIONS:
            raise ValueError(f"Executable or script attachment blocked: {ext or url_ext}")
        if ext not in SAFE_ATTACHMENT_EXTENSIONS:
            raise ValueError(f"Unsupported attachment extension: {ext or '(none)'}")

        total_bytes += size_bytes
        if total_bytes > max_total_bytes:
            raise ValueError(
                f"Total attachment size exceeds {max_total_bytes // (1024 * 1024)} MB limit."
            )

        sanitized.append(
            {
                "asset_id": item.get("asset_id"),
                "filename": os.path.basename(filename),
                "url": normalized_url,
                "mime_type": mime_type,
                "size_bytes": size_bytes,
                "category": SAFE_ATTACHMENT_EXTENSIONS[ext],
            }
        )

    return sanitized


# ------------------------------------------------------------------
# 3. Extended External Sharing Adapters (Multi-Attachment)
# ------------------------------------------------------------------
def build_external_share_payload(
    *,
    channel: str,
    recipient: str,
    body: str,
    attachments: list[dict[str, Any]],
    tenant_slug: str,
    locale: str = "ar",
    subject: str | None = None,
    template_name: str | None = None,
    thread_ref: str | None = None,
    public_base_url: str = "",
) -> dict[str, Any]:
    """
    Constructs channel-specific outbound payloads supporting multiple attachments
    (PDF, images, audio, docs, archives) across WhatsApp, Email, SMS, FCM Push, and Telegram.
    """
    ch = channel.strip().upper()
    if ch not in ALLOWED_SHARE_CHANNELS:
        raise ValueError(f"Unsupported sharing channel: {ch}")

    safe_attachments = validate_message_attachments(
        attachments,
        tenant_slug,
        max_count=MAX_SHARE_ATTACHMENTS,
        max_total_bytes=MAX_SHARE_ATTACHMENTS_TOTAL_BYTES,
    )
    base = public_base_url.rstrip("/")

    def _abs_url(rel: str) -> str:
        return f"{base}{rel}" if base else rel

    if ch == "WHATSAPP":
        media_links = [_abs_url(a["url"]) for a in safe_attachments]
        share_text = body
        if media_links:
            header = "المرفقات:" if locale == "ar" else "Attachments:"
            share_text = f"{body}\n\n{header}\n" + "\n".join(
                f"- {a['filename']}: {_abs_url(a['url'])}" for a in safe_attachments
            )
        click_to_share_url = (
            f"https://wa.me/{''.join(c for c in recipient if c.isdigit())}"
            f"?text={urllib.parse.quote(share_text)}"
        )
        return {
            "channel": "WHATSAPP",
            "mode": "TEMPLATE" if template_name else "TEXT_WITH_MEDIA",
            "template_name": template_name,
            "recipient": recipient.strip(),
            "body": share_text,
            "attachments": safe_attachments,
            "click_to_share_url": click_to_share_url,
            "api_messages": [
                {
                    "messaging_product": "whatsapp",
                    "to": recipient.strip(),
                    "type": "document" if a["category"] in {"PDF", "DOCUMENT", "ARCHIVE"} else (
                        "image" if a["category"] == "IMAGE" else (
                            "audio" if a["category"] == "AUDIO" else "video"
                        )
                    ),
                    "link": _abs_url(a["url"]),
                    "filename": a["filename"],
                }
                for a in safe_attachments
            ],
        }

    if ch == "TELEGRAM":
        media_group = [
            {
                "type": "photo"
                if a["category"] == "IMAGE"
                else (
                    "audio"
                    if a["category"] == "AUDIO"
                    else ("video" if a["category"] == "VIDEO" else "document")
                ),
                "media": _abs_url(a["url"]),
                "caption": body if idx == 0 else a["filename"],
            }
            for idx, a in enumerate(safe_attachments)
        ]
        return {
            "channel": "TELEGRAM",
            "chat_id": recipient.strip(),
            "method": "sendMediaGroup" if len(media_group) > 1 else (
                "sendDocument" if len(media_group) == 1 else "sendMessage"
            ),
            "body": body,
            "media_group": media_group,
            "attachments": safe_attachments,
        }

    if ch == "EMAIL":
        headers = {}
        if thread_ref:
            clean_ref = thread_ref.strip().replace("\r", "").replace("\n", "")
            headers["In-Reply-To"] = clean_ref
            headers["References"] = clean_ref
        return {
            "channel": "EMAIL",
            "to": recipient.strip(),
            "subject": (subject or ("إشعار مدرسي" if locale == "ar" else "School Notification")).strip(),
            "body": body,
            "thread_ref": thread_ref,
            "headers": headers,
            "attachments": safe_attachments,
        }

    if ch == "PUSH":
        return {
            "channel": "PUSH",
            "token": recipient.strip(),
            "title": (subject or ("إشعار مدرسي" if locale == "ar" else "School Notification")).strip(),
            "body": body,
            "data": {
                "attachment_count": str(len(safe_attachments)),
                "primary_attachment": _abs_url(safe_attachments[0]["url"]) if safe_attachments else "",
                "thread_ref": thread_ref or "",
            },
            "attachments": safe_attachments,
        }

    # SMS
    sms_text = body
    if safe_attachments:
        sms_text = f"{body} ({len(safe_attachments)} file(s): {_abs_url(safe_attachments[0]['url'])})"
    return {
        "channel": "SMS",
        "to": recipient.strip(),
        "body": sms_text,
        "attachments": safe_attachments,
    }


# ------------------------------------------------------------------
# 4. Pydantic Request Schemas
# ------------------------------------------------------------------
class WebhookSubscriptionCreatePayload(BaseModel):
    campus_id: str | None = None
    name: str = Field(..., min_length=2, max_length=160)
    target_url: str = Field(..., min_length=12, max_length=1000)
    signing_secret: str = Field(..., min_length=16, max_length=256)
    subscribed_events: list[str] = Field(default_factory=lambda: ["invoice.paid", "attendance.absent"])
    max_retries: int = Field(default=5, ge=1, le=10)
    is_active: bool = True


class WebhookDispatchPayload(BaseModel):
    event_type: str = Field(..., min_length=2, max_length=100)
    payload: dict[str, Any] = Field(default_factory=dict)


class AttachmentLinkPayload(BaseModel):
    asset_id: str | None = None
    filename: str = Field(..., min_length=1, max_length=255)
    url: str = Field(..., min_length=5, max_length=1000)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    size_bytes: int = Field(default=0, ge=0)


class ChatThreadCreatePayload(BaseModel):
    campus_id: str
    thread_type: Literal["DIRECT", "CLASS_GROUP", "SUPPORT", "ANNOUNCEMENT"] = "DIRECT"
    subject_ar: str = Field(..., min_length=2, max_length=220)
    subject_en: str = Field(..., min_length=2, max_length=220)
    section_id: str | None = None
    participant_user_ids: list[str] = Field(default_factory=list)
    office_hours: dict[str, Any] | None = None


class ChatMessageCreatePayload(BaseModel):
    body: str = Field(..., min_length=1, max_length=4000)
    attachments: list[AttachmentLinkPayload] = Field(default_factory=list)
    is_urgent: bool = False


class ExternalSharePayload(BaseModel):
    channel: Literal["WHATSAPP", "SMS", "EMAIL", "PUSH", "TELEGRAM"]
    recipient: str = Field(..., min_length=2, max_length=255)
    locale: Literal["ar", "en"] = "ar"
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(..., min_length=1, max_length=4000)
    template_name: str | None = Field(default=None, max_length=120)
    thread_ref: str | None = Field(default=None, max_length=160)
    attachments: list[AttachmentLinkPayload] = Field(default_factory=list)


# ------------------------------------------------------------------
# 5. Signed Outbound Webhooks Endpoints
# ------------------------------------------------------------------
@webhooks_chat_router.post(
    "/webhooks",
    summary="Create a signed outbound webhook subscription (HTTPS + SSRF guarded + encrypted secret)",
)
async def create_webhook_subscription(
    payload: WebhookSubscriptionCreatePayload,
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.manage")),
):
    if payload.campus_id:
        assert_campus_access(current_user, payload.campus_id)
    try:
        safe_url = validate_webhook_target_url(payload.target_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    encrypted_secret = encrypt_secret(payload.signing_secret)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO webhook_subscriptions (
                    campus_id, name, target_url, secret_encrypted,
                    subscribed_events, is_active, max_retries, created_by
                )
                VALUES (
                    CAST(:cid AS uuid), :name, :url, :sec,
                    CAST(:events AS jsonb), :active, :max_retries, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, name,
                          target_url, subscribed_events, is_active, max_retries, created_at
                """
            ),
            {
                "cid": payload.campus_id,
                "name": payload.name.strip(),
                "url": safe_url,
                "sec": encrypted_secret,
                "events": json.dumps(payload.subscribed_events),
                "active": payload.is_active,
                "max_retries": payload.max_retries,
                "uid": current_user.user_id,
            },
        )
    ).mappings().first()
    await db.commit()
    return {"subscription": dict(row), "secret_stored": True}


@webhooks_chat_router.get(
    "/webhooks",
    summary="List outbound webhook subscriptions (never exposes plaintext secret)",
)
async def list_webhook_subscriptions(
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, name,
                       target_url, subscribed_events, is_active, max_retries,
                       created_at, updated_at
                FROM webhook_subscriptions
                ORDER BY created_at DESC
                """
            )
        )
    ).mappings().all()
    items = []
    for r in rows:
        if r["campus_id"]:
            try:
                assert_campus_access(current_user, r["campus_id"])
            except HTTPException:
                continue
        items.append(dict(r))
    return {"subscriptions": items}


@webhooks_chat_router.post(
    "/webhooks/{subscription_id}/dispatch",
    summary="Sign and enqueue an outbound webhook delivery (HMAC-SHA256)",
)
async def dispatch_webhook_event(
    subscription_id: str,
    payload: WebhookDispatchPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.send")),
):
    sub = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, target_url,
                       secret_encrypted, is_active, max_retries
                FROM webhook_subscriptions
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": subscription_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=404, detail="Webhook subscription not found.")
    if sub["campus_id"]:
        assert_campus_access(current_user, sub["campus_id"])
    if not sub["is_active"]:
        raise HTTPException(status_code=400, detail="Webhook subscription is disabled.")

    secret = decrypt_secret(sub["secret_encrypted"])
    ts = int(time.time())
    envelope = {
        "event_type": payload.event_type,
        "tenant_slug": tenant.slug,
        "timestamp": ts,
        "data": payload.payload,
    }
    raw_body = canonical_webhook_body(envelope)
    sig = sign_webhook_payload(secret, ts, raw_body)

    delivery = (
        await db.execute(
            text(
                """
                INSERT INTO webhook_deliveries (
                    subscription_id, event_type, payload_json,
                    signature_header, timestamp_header, status, next_attempt_at
                )
                VALUES (
                    CAST(:sid AS uuid), :etype, CAST(:body AS jsonb),
                    :sig, :ts, 'PENDING', NOW()
                )
                RETURNING id::text AS id, subscription_id::text AS subscription_id,
                          event_type, signature_header, timestamp_header, status, created_at
                """
            ),
            {
                "sid": subscription_id,
                "etype": payload.event_type,
                "body": raw_body,
                "sig": sig,
                "ts": str(ts),
            },
        )
    ).mappings().first()
    await db.commit()
    return {"delivery": dict(delivery)}


@webhooks_chat_router.get(
    "/webhooks/deliveries",
    summary="List webhook deliveries with optional status filter (PENDING, RETRYING, DELIVERED, DEAD_LETTER)",
)
async def list_webhook_deliveries(
    delivery_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    if delivery_status:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT d.id::text AS id, d.subscription_id::text AS subscription_id,
                           s.name AS subscription_name, s.target_url, s.campus_id::text AS campus_id,
                           d.event_type, d.signature_header, d.timestamp_header,
                           d.status, d.attempt_count, d.http_status, d.error_message,
                           d.next_attempt_at, d.delivered_at, d.created_at
                    FROM webhook_deliveries d
                    JOIN webhook_subscriptions s ON s.id = d.subscription_id
                    WHERE d.status = :st
                    ORDER BY d.created_at DESC
                    LIMIT :lim
                    """
                ),
                {"st": delivery_status.upper(), "lim": limit},
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT d.id::text AS id, d.subscription_id::text AS subscription_id,
                           s.name AS subscription_name, s.target_url, s.campus_id::text AS campus_id,
                           d.event_type, d.signature_header, d.timestamp_header,
                           d.status, d.attempt_count, d.http_status, d.error_message,
                           d.next_attempt_at, d.delivered_at, d.created_at
                    FROM webhook_deliveries d
                    JOIN webhook_subscriptions s ON s.id = d.subscription_id
                    ORDER BY d.created_at DESC
                    LIMIT :lim
                    """
                ),
                {"lim": limit},
            )
        ).mappings().all()

    items = []
    for r in rows:
        if r["campus_id"]:
            try:
                assert_campus_access(current_user, r["campus_id"])
            except HTTPException:
                continue
        items.append(dict(r))
    return {"deliveries": items}


@webhooks_chat_router.post(
    "/webhooks/deliveries/{delivery_id}/replay",
    summary="Replay a DEAD_LETTER webhook delivery with a fresh HMAC-SHA256 signature",
)
async def replay_dead_letter_webhook(
    delivery_id: str,
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.manage")),
):
    row = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.status, d.payload_json,
                       s.secret_encrypted, s.campus_id::text AS campus_id
                FROM webhook_deliveries d
                JOIN webhook_subscriptions s ON s.id = d.subscription_id
                WHERE d.id = CAST(:did AS uuid)
                """
            ),
            {"did": delivery_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Webhook delivery not found.")
    if row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    if row["status"] != "DEAD_LETTER":
        raise HTTPException(
            status_code=400,
            detail=f"Only DEAD_LETTER deliveries can be replayed (current status: {row['status']}).",
        )

    secret = decrypt_secret(row["secret_encrypted"])
    ts = int(time.time())
    payload_obj = row["payload_json"] if isinstance(row["payload_json"], dict) else json.loads(row["payload_json"])
    raw_body = canonical_webhook_body(payload_obj)
    fresh_sig = sign_webhook_payload(secret, ts, raw_body)

    updated = (
        await db.execute(
            text(
                """
                UPDATE webhook_deliveries
                SET status = 'PENDING',
                    attempt_count = 0,
                    signature_header = :sig,
                    timestamp_header = :ts,
                    error_message = NULL,
                    http_status = NULL,
                    next_attempt_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING id::text AS id, status, signature_header, timestamp_header, next_attempt_at
                """
            ),
            {"did": delivery_id, "sig": fresh_sig, "ts": str(ts)},
        )
    ).mappings().first()
    await db.commit()
    return {"replayed": True, "delivery": dict(updated)}


# ------------------------------------------------------------------
# 6. Campus-Scoped In-App Messaging Endpoints
# ------------------------------------------------------------------
@webhooks_chat_router.post(
    "/chat/threads",
    summary="Create a campus-scoped in-app chat thread with optional teacher office-hour rules",
)
async def create_chat_thread(
    payload: ChatThreadCreatePayload,
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    assert_campus_access(current_user, payload.campus_id)

    office_hours_cfg = payload.office_hours or {
        "enabled": True,
        "start_hour": 7,
        "end_hour": 16,
        "days": [6, 0, 1, 2, 3],
        "timezone": "Asia/Aden",
        "allow_urgent_override": True,
    }

    thread = (
        await db.execute(
            text(
                """
                INSERT INTO chat_threads (
                    campus_id, thread_type, subject_ar, subject_en,
                    section_id, office_hours_json, created_by
                )
                VALUES (
                    CAST(:cid AS uuid), :ttype, :sar, :sen,
                    CAST(:sec AS uuid), CAST(:oh AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, thread_type,
                          subject_ar, subject_en, office_hours_json, is_locked, created_at
                """
            ),
            {
                "cid": payload.campus_id,
                "ttype": payload.thread_type,
                "sar": payload.subject_ar.strip(),
                "sen": payload.subject_en.strip(),
                "sec": payload.section_id,
                "oh": json.dumps(office_hours_cfg),
                "uid": current_user.user_id,
            },
        )
    ).mappings().first()

    all_participants = list(dict.fromkeys([current_user.user_id, *payload.participant_user_ids]))
    for pid in all_participants:
        role_label = "OWNER" if pid == current_user.user_id else "MEMBER"
        await db.execute(
            text(
                """
                INSERT INTO chat_participants (thread_id, user_id, participant_role, last_read_at)
                VALUES (CAST(:tid AS uuid), CAST(:uid AS uuid), :role, NOW())
                ON CONFLICT (thread_id, user_id) DO NOTHING
                """
            ),
            {"tid": thread["id"], "uid": pid, "role": role_label},
        )
    await db.commit()
    return {"thread": dict(thread), "participant_count": len(all_participants)}


@webhooks_chat_router.get(
    "/chat/threads",
    summary="List campus-scoped chat threads for the authenticated participant with unread counts",
)
async def list_chat_threads(
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    rows = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.campus_id::text AS campus_id, t.thread_type,
                       t.subject_ar, t.subject_en, t.office_hours_json, t.is_locked,
                       t.last_message_at, p.last_read_at,
                       (
                           SELECT COUNT(*)
                           FROM chat_messages m
                           WHERE m.thread_id = t.id
                             AND m.sender_user_id <> CAST(:uid AS uuid)
                             AND (p.last_read_at IS NULL OR m.created_at > p.last_read_at)
                       ) AS unread_count
                FROM chat_threads t
                JOIN chat_participants p ON p.thread_id = t.id AND p.user_id = CAST(:uid AS uuid)
                ORDER BY t.last_message_at DESC
                LIMIT 100
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().all()

    items = []
    for r in rows:
        try:
            assert_campus_access(current_user, r["campus_id"])
            items.append(dict(r))
        except HTTPException:
            continue
    return {"threads": items}


@webhooks_chat_router.post(
    "/chat/threads/{thread_id}/messages",
    summary="Post a message with multi-attachments & teacher office-hour quiet-rule evaluation",
)
async def post_chat_message(
    thread_id: str,
    payload: ChatMessageCreatePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    thread = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       office_hours_json, is_locked
                FROM chat_threads
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"tid": thread_id},
        )
    ).mappings().first()
    if not thread:
        raise HTTPException(status_code=404, detail="Chat thread not found.")
    if thread["is_locked"]:
        raise HTTPException(status_code=403, detail="Chat thread is locked.")

    p_rows = (
        await db.execute(
            text("SELECT user_id::text AS user_id FROM chat_participants WHERE thread_id = CAST(:tid AS uuid)"),
            {"tid": thread_id},
        )
    ).mappings().all()
    assert_chat_participant_access(current_user, thread["campus_id"], [r["user_id"] for r in p_rows])

    try:
        safe_attachments = validate_message_attachments(
            [a.model_dump() for a in payload.attachments],
            tenant.slug,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    office_hours = (
        thread["office_hours_json"]
        if isinstance(thread["office_hours_json"], dict)
        else json.loads(thread["office_hours_json"] or "{}")
    )
    policy = evaluate_office_hours_policy(
        office_hours,
        datetime.now(timezone.utc),
        current_user.roles,
        is_urgent=payload.is_urgent,
    )

    msg = (
        await db.execute(
            text(
                """
                INSERT INTO chat_messages (
                    thread_id, sender_user_id, body, attachments_json,
                    is_urgent, queued_for_office_hours, release_at
                )
                VALUES (
                    CAST(:tid AS uuid), CAST(:uid AS uuid), :body, CAST(:att AS jsonb),
                    :urgent, :queued, :rel
                )
                RETURNING id::text AS id, thread_id::text AS thread_id,
                          sender_user_id::text AS sender_user_id, body,
                          attachments_json, is_urgent, queued_for_office_hours,
                          release_at, created_at
                """
            ),
            {
                "tid": thread_id,
                "uid": current_user.user_id,
                "body": payload.body.strip(),
                "att": json.dumps(safe_attachments),
                "urgent": payload.is_urgent,
                "queued": policy["queued_for_office_hours"],
                "rel": policy["release_at"],
            },
        )
    ).mappings().first()

    await db.execute(
        text("UPDATE chat_threads SET last_message_at = NOW() WHERE id = CAST(:tid AS uuid)"),
        {"tid": thread_id},
    )
    await db.execute(
        text(
            """
            UPDATE chat_participants
            SET last_read_at = NOW()
            WHERE thread_id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
            """
        ),
        {"tid": thread_id, "uid": current_user.user_id},
    )
    await db.commit()
    return {"message": dict(msg), "office_hours_policy": policy}


@webhooks_chat_router.get(
    "/chat/threads/{thread_id}/messages",
    summary="Read messages and participant read receipts for an authorized thread",
)
async def get_chat_messages(
    thread_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    thread = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id FROM chat_threads WHERE id = CAST(:tid AS uuid)"),
            {"tid": thread_id},
        )
    ).mappings().first()
    if not thread:
        raise HTTPException(status_code=404, detail="Chat thread not found.")

    participants = (
        await db.execute(
            text(
                """
                SELECT user_id::text AS user_id, participant_role, last_read_at
                FROM chat_participants
                WHERE thread_id = CAST(:tid AS uuid)
                """
            ),
            {"tid": thread_id},
        )
    ).mappings().all()
    assert_chat_participant_access(current_user, thread["campus_id"], [p["user_id"] for p in participants])

    messages = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, thread_id::text AS thread_id,
                       sender_user_id::text AS sender_user_id, body,
                       attachments_json, is_urgent, queued_for_office_hours,
                       release_at, created_at
                FROM chat_messages
                WHERE thread_id = CAST(:tid AS uuid)
                ORDER BY created_at ASC
                LIMIT :lim
                """
            ),
            {"tid": thread_id, "lim": limit},
        )
    ).mappings().all()
    return {
        "thread_id": thread_id,
        "messages": [dict(m) for m in messages],
        "read_receipts": [dict(p) for p in participants],
    }


@webhooks_chat_router.post(
    "/chat/threads/{thread_id}/read",
    summary="Record a read receipt for the authenticated participant",
)
async def mark_chat_thread_read(
    thread_id: str,
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    thread = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id FROM chat_threads WHERE id = CAST(:tid AS uuid)"),
            {"tid": thread_id},
        )
    ).mappings().first()
    if not thread:
        raise HTTPException(status_code=404, detail="Chat thread not found.")

    participants = (
        await db.execute(
            text("SELECT user_id::text AS user_id FROM chat_participants WHERE thread_id = CAST(:tid AS uuid)"),
            {"tid": thread_id},
        )
    ).mappings().all()
    assert_chat_participant_access(current_user, thread["campus_id"], [p["user_id"] for p in participants])

    row = (
        await db.execute(
            text(
                """
                UPDATE chat_participants
                SET last_read_at = NOW()
                WHERE thread_id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                RETURNING user_id::text AS user_id, last_read_at
                """
            ),
            {"tid": thread_id, "uid": current_user.user_id},
        )
    ).mappings().first()
    await db.commit()
    return {"thread_id": thread_id, "read_receipt": dict(row) if row else None}


# ------------------------------------------------------------------
# 7. External Multi-Attachment Sharing Endpoint
# ------------------------------------------------------------------
@webhooks_chat_router.post(
    "/share",
    summary="Enqueue an omnichannel multi-attachment share (WhatsApp, Email, SMS, Push, Telegram)",
)
async def enqueue_external_share(
    payload: ExternalSharePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.send")),
):
    try:
        adapter_payload = build_external_share_payload(
            channel=payload.channel,
            recipient=payload.recipient,
            body=payload.body,
            attachments=[a.model_dump() for a in payload.attachments],
            tenant_slug=tenant.slug,
            locale=payload.locale,
            subject=payload.subject,
            template_name=payload.template_name,
            thread_ref=payload.thread_ref,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (
                    channel, recipient, subject, body, status,
                    attachments_json, thread_ref, metadata_json
                )
                VALUES (
                    :ch, :rec, :sub, :body, 'QUEUED',
                    CAST(:att AS jsonb), :tref, CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id, channel, recipient, status, created_at
                """
            ),
            {
                "ch": payload.channel,
                "rec": payload.recipient.strip(),
                "sub": payload.subject,
                "body": adapter_payload["body"],
                "att": json.dumps(adapter_payload["attachments"]),
                "tref": payload.thread_ref,
                "meta": json.dumps(
                    {
                        "template_name": payload.template_name,
                        "locale": payload.locale,
                        "sent_by": current_user.user_id,
                    }
                ),
            },
        )
    ).mappings().first()
    await db.commit()
    return {
        "outbox": dict(row),
        "adapter_preview": adapter_payload,
    }
