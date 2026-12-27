"""Client-First Omnichannel Communications Service & Router (WhatsApp, SMS, Email, Push)."""
from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, require_permission
from app.core.state_machines import validate_outbox_transition
from app.core.tenancy import encrypt_secret, get_tenant_db

comms_router = APIRouter(prefix="/api/v1/communications", tags=["Omnichannel Communications"])

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_ALLOW_PRIVATE_SMS = os.getenv("ALLOW_PRIVATE_SMS_GATEWAY", "false").lower() == "true"


def render_template(template_text: str, variables: dict[str, Any]) -> str:
    """Safely substitutes {{variable}} placeholders without eval."""
    return _PLACEHOLDER_RE.sub(
        lambda m: str(variables.get(m.group(1), m.group(0))),
        template_text,
    )


def validate_channel_endpoint_url(
    raw_url: str | None,
    channel: str,
    *,
    allow_private_sms: bool | None = None,
) -> str | None:
    """Validates communication provider endpoint URLs against SSRF and metadata-endpoint abuse."""
    if not raw_url or not raw_url.strip():
        return None
    url = raw_url.strip()
    ch = channel.upper()
    allow_lan = (
        _ALLOW_PRIVATE_SMS if allow_private_sms is None else allow_private_sms
    ) and ch == "SMS"

    # EMAIL channels may store a bare SMTP hostname (e.g. smtp.school.org)
    if ch == "EMAIL" and "://" not in url:
        host = url.lower().strip("[]")
        if not host or any(c in host for c in (" ", "/", "@", "\r", "\n")):
            raise ValueError("Invalid SMTP hostname.")
    else:
        parsed = urlparse(url)
        allowed_schemes = {"https", "http"} if allow_lan else {"https"}
        if parsed.scheme not in allowed_schemes or not parsed.hostname:
            raise ValueError(f"Channel {ch} requires a valid {'HTTPS/HTTP' if allow_lan else 'HTTPS'} endpoint URL.")
        host = parsed.hostname.lower()

    if host in {"169.254.169.254", "metadata.google.internal", "localhost", "127.0.0.1", "::1"}:
        raise ValueError("Blocked loopback or cloud metadata endpoint.")
    if not allow_lan and (host.endswith(".local") or host.endswith(".internal")):
        raise ValueError("Blocked internal hostname for notification provider.")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked loopback or link-local IP address.")
        if not allow_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private IP address for notification provider.")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise

    return url


class ChannelConfigPayload(BaseModel):
    channel: str = Field(pattern="^(WHATSAPP|SMS|EMAIL|PUSH|TELEGRAM)$")
    provider_name: str = Field(min_length=2, max_length=60)
    endpoint_url: str | None = None
    sender_id: str | None = None
    api_key: str | None = None
    extra_config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class TemplateUpsertPayload(BaseModel):
    event_code: str = Field(min_length=2, max_length=60)
    channel: str = Field(pattern="^(WHATSAPP|SMS|EMAIL|PUSH|TELEGRAM)$")
    subject_en: str | None = None
    subject_ar: str | None = None
    body_en: str = Field(min_length=1)
    body_ar: str = Field(min_length=1)
    is_active: bool = True


class EnqueueNotificationPayload(BaseModel):
    event_code: str
    channel: str = Field(pattern="^(WHATSAPP|SMS|EMAIL|PUSH|TELEGRAM)$")
    recipient: str = Field(min_length=3, max_length=255)
    locale: str = Field(default="ar", pattern="^(ar|en)$")
    variables: dict[str, Any] = Field(default_factory=dict)


async def enqueue_templated_notification(
    db: AsyncSession,
    *,
    event_code: str,
    channel: str,
    recipient: str,
    locale: str = "ar",
    variables: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolves a bilingual template and inserts an offline-safe outbox entry."""
    tpl = (
        await db.execute(
            text(
                """
                SELECT subject_en, subject_ar, body_en, body_ar
                FROM communication_templates
                WHERE event_code = :event_code
                  AND channel = :channel
                  AND is_active = TRUE
                LIMIT 1
                """
            ),
            {"event_code": event_code, "channel": channel},
        )
    ).mappings().first()

    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active template '{event_code}' for channel '{channel}' not found.",
        )

    vars_map = variables or {}
    raw_subject = tpl["subject_ar"] if locale == "ar" else tpl["subject_en"]
    raw_body = tpl["body_ar"] if locale == "ar" else tpl["body_en"]

    rendered_subject = render_template(raw_subject, vars_map) if raw_subject else None
    rendered_body = render_template(raw_body, vars_map)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                VALUES (:channel, :recipient, :subject, :body, 'QUEUED')
                RETURNING id::text, channel, recipient, status, created_at
                """
            ),
            {
                "channel": channel,
                "recipient": recipient,
                "subject": rendered_subject,
                "body": rendered_body,
            },
        )
    ).mappings().one()
    return dict(row)


LMS_DEFAULT_NOTIFICATION_TEMPLATES: dict[str, dict[str, str]] = {
    "LIVE_CLASS_REMINDER": {
        "subject_ar": "تذكير: حصة مباشرة قريبة — {{session_title}}",
        "subject_en": "Reminder: Upcoming Live Class — {{session_title}}",
        "body_ar": "تبدأ الحصة المباشرة ({{session_title}}) في {{scheduled_start}}. رابط الدخول: {{launch_url}}",
        "body_en": "Your live class ({{session_title}}) starts at {{scheduled_start}}. Join link: {{launch_url}}",
    },
    "ASSIGNMENT_DUE": {
        "subject_ar": "تذكير بموعد تسليم الواجب: {{assignment_title}}",
        "subject_en": "Assignment Due Soon: {{assignment_title}}",
        "body_ar": "يرجى تسليم الواجب ({{assignment_title}}) قبل الموعد النهائي {{due_at}}.",
        "body_en": "Please submit assignment ({{assignment_title}}) before the deadline {{due_at}}.",
    },
    "ASSESSMENT_GRADED": {
        "subject_ar": "تم تصحيح التقييم: {{assessment_title}}",
        "subject_en": "Assessment Graded: {{assessment_title}}",
        "body_ar": "تم اعتماد درجتك في ({{assessment_title}}): {{score}} من {{max_score}}.",
        "body_en": "Your grade for ({{assessment_title}}) is posted: {{score}} / {{max_score}}.",
    },
    "CERTIFICATE_ISSUED": {
        "subject_ar": "تهانينا! صدرت شهادتك لمساق {{course_title}}",
        "subject_en": "Congratulations! Certificate Issued for {{course_title}}",
        "body_ar": "تم إصدار الشهادة رقم {{certificate_no}} لمساق {{course_title}}. رمز التحقق: {{verification_token}}",
        "body_en": "Certificate {{certificate_no}} for {{course_title}} has been issued. Verification token: {{verification_token}}",
    },
}


def render_lms_notification(
    event_code: str,
    locale: str = "ar",
    variables: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Renders bilingual subject and body for supported LMS outbox notification events."""
    code = (event_code or "").strip().upper()
    tpl = LMS_DEFAULT_NOTIFICATION_TEMPLATES.get(code)
    if not tpl:
        raise ValueError(
            f"Unsupported LMS notification event_code '{event_code}'. "
            f"Allowed: {', '.join(sorted(LMS_DEFAULT_NOTIFICATION_TEMPLATES))}."
        )
    vars_map = variables or {}
    lang = "en" if str(locale).lower().startswith("en") else "ar"
    subject = render_template(tpl[f"subject_{lang}"], vars_map)
    body = render_template(tpl[f"body_{lang}"], vars_map)
    return subject, body


async def enqueue_lms_event_notification(
    db: AsyncSession,
    *,
    event_code: str,
    channel: str,
    recipient: str,
    locale: str = "ar",
    variables: dict[str, Any] | None = None,
    scheduled_at: Any = None,
) -> dict[str, Any]:
    """Enqueues an LMS notification into `notification_outbox` using tenant template or bilingual default."""
    code = (event_code or "").strip().upper()
    if code not in LMS_DEFAULT_NOTIFICATION_TEMPLATES:
        raise ValueError(f"Unsupported LMS notification event_code: {event_code!r}")

    tpl = (
        await db.execute(
            text(
                """
                SELECT subject_en, subject_ar, body_en, body_ar
                FROM communication_templates
                WHERE event_code = :event_code
                  AND channel = :channel
                  AND is_active = TRUE
                LIMIT 1
                """
            ),
            {"event_code": code, "channel": channel.upper()},
        )
    ).mappings().first()

    vars_map = variables or {}
    if tpl:
        lang = "en" if str(locale).lower().startswith("en") else "ar"
        raw_subject = tpl[f"subject_{lang}"] or ""
        raw_body = tpl[f"body_{lang}"]
        rendered_subject = render_template(raw_subject, vars_map) if raw_subject else None
        rendered_body = render_template(raw_body, vars_map)
    else:
        rendered_subject, rendered_body = render_lms_notification(code, locale=locale, variables=vars_map)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (
                    channel, recipient, subject, body, status, scheduled_at
                )
                VALUES (
                    :channel, :recipient, :subject, :body, 'QUEUED', COALESCE(:sched, NOW())
                )
                RETURNING id::text, channel, recipient, subject, status, scheduled_at, created_at
                """
            ),
            {
                "channel": channel.upper(),
                "recipient": recipient.strip(),
                "subject": rendered_subject,
                "body": rendered_body,
                "sched": scheduled_at,
            },
        )
    ).mappings().one()
    return {**dict(row), "event_code": code}


@comms_router.get("/channels")
async def list_communication_channels(
    current_user: AuthenticatedUser = Depends(require_permission("comms.channels.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text, channel, provider_name, endpoint_url, sender_id,
                       extra_config, is_active, updated_at,
                       (api_key_encrypted IS NOT NULL) AS has_api_key
                FROM communication_channels
                ORDER BY channel ASC
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@comms_router.put("/channels")
async def upsert_communication_channel(
    payload: ChannelConfigPayload,
    current_user: AuthenticatedUser = Depends(require_permission("comms.channels.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        validated_url = validate_channel_endpoint_url(payload.endpoint_url, payload.channel)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    encrypted_key = encrypt_secret(payload.api_key) if payload.api_key else None
    row = (
        await db.execute(
            text(
                """
                INSERT INTO communication_channels
                    (channel, provider_name, endpoint_url, sender_id, api_key_encrypted, extra_config, is_active)
                VALUES
                    (:channel, :provider_name, :endpoint_url, :sender_id, :api_key_encrypted, CAST(:extra_config AS jsonb), :is_active)
                ON CONFLICT (channel) DO UPDATE
                SET provider_name = EXCLUDED.provider_name,
                    endpoint_url = EXCLUDED.endpoint_url,
                    sender_id = EXCLUDED.sender_id,
                    api_key_encrypted = COALESCE(EXCLUDED.api_key_encrypted, communication_channels.api_key_encrypted),
                    extra_config = EXCLUDED.extra_config,
                    is_active = EXCLUDED.is_active,
                    updated_at = NOW()
                RETURNING id::text, channel, provider_name, sender_id, is_active, updated_at
                """
            ),
            {
                "channel": payload.channel,
                "provider_name": payload.provider_name,
                "endpoint_url": validated_url,
                "sender_id": payload.sender_id,
                "api_key_encrypted": encrypted_key,
                "extra_config": json.dumps(payload.extra_config),
                "is_active": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@comms_router.get("/templates")
async def list_templates(
    current_user: AuthenticatedUser = Depends(require_permission("comms.templates.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text, event_code, channel, subject_en, subject_ar,
                       body_en, body_ar, is_active, updated_at
                FROM communication_templates
                ORDER BY event_code ASC, channel ASC
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@comms_router.put("/templates")
async def upsert_template(
    payload: TemplateUpsertPayload,
    current_user: AuthenticatedUser = Depends(require_permission("comms.templates.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO communication_templates
                    (event_code, channel, subject_en, subject_ar, body_en, body_ar, is_active)
                VALUES
                    (:event_code, :channel, :subject_en, :subject_ar, :body_en, :body_ar, :is_active)
                ON CONFLICT (event_code, channel) DO UPDATE
                SET subject_en = EXCLUDED.subject_en,
                    subject_ar = EXCLUDED.subject_ar,
                    body_en = EXCLUDED.body_en,
                    body_ar = EXCLUDED.body_ar,
                    is_active = EXCLUDED.is_active,
                    updated_at = NOW()
                RETURNING id::text, event_code, channel, is_active, updated_at
                """
            ),
            payload.model_dump(),
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@comms_router.post("/outbox/enqueue")
async def enqueue_notification(
    payload: EnqueueNotificationPayload,
    current_user: AuthenticatedUser = Depends(require_permission("comms.outbox.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    result = await enqueue_templated_notification(
        db,
        event_code=payload.event_code,
        channel=payload.channel,
        recipient=payload.recipient,
        locale=payload.locale,
        variables=payload.variables,
    )
    await db.commit()
    return result


@comms_router.post("/outbox/{outbox_id}/requeue")
async def requeue_dead_letter_notification(
    outbox_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("comms.outbox.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Requeues a DEAD_LETTER or FAILED notification back into the active worker queue."""
    existing = (
        await db.execute(
            text("SELECT id, status FROM notification_outbox WHERE id = :id FOR UPDATE"),
            {"id": outbox_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification outbox entry not found.",
        )
    next_status = validate_outbox_transition(existing["status"], "QUEUED")
    row = (
        await db.execute(
            text(
                """
                UPDATE notification_outbox
                SET status = :st,
                    retry_count = 0,
                    error_message = NULL,
                    scheduled_at = NOW()
                WHERE id = :id
                RETURNING id::text, channel, recipient, status, retry_count, scheduled_at
                """
            ),
            {"id": outbox_id, "st": next_status},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@comms_router.post("/outbox/{outbox_id}/delivered")
async def mark_notification_delivered(
    outbox_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("comms.outbox.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a SENT outbox notification to DELIVERED upon provider delivery receipt."""
    existing = (
        await db.execute(
            text("SELECT id, status FROM notification_outbox WHERE id = :id FOR UPDATE"),
            {"id": outbox_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification outbox entry not found.",
        )
    next_status = validate_outbox_transition(existing["status"], "DELIVERED")
    row = (
        await db.execute(
            text(
                """
                UPDATE notification_outbox
                SET status = :st,
                    delivered_at = NOW()
                WHERE id = :id
                RETURNING id::text, channel, recipient, status, sent_at, delivered_at
                """
            ),
            {"id": outbox_id, "st": next_status},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@comms_router.get("/outbox")
async def list_notification_outbox(
    status_filter: str | None = None,
    limit: int = 50,
    current_user: AuthenticatedUser = Depends(require_permission("comms.outbox.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if status_filter:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, channel, recipient, subject, status,
                           retry_count, provider_message_id, error_message,
                           scheduled_at, sent_at, created_at
                    FROM notification_outbox
                    WHERE status = :st
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"st": status_filter.upper(), "lim": min(limit, 200)},
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, channel, recipient, subject, status,
                           retry_count, provider_message_id, error_message,
                           scheduled_at, sent_at, created_at
                    FROM notification_outbox
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"lim": min(limit, 200)},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@comms_router.delete("/templates/{template_id}")
async def delete_communication_template(
    template_id: str,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM communication_templates WHERE id = CAST(:tid AS uuid) RETURNING id::text"),
        {"tid": template_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Template not found.")
    await db.commit()
    return {"status": "deleted", "template_id": template_id}


# Mount Signed Webhooks, In-App Messaging & Multi-Attachment External Share routes
from app.modules.communications.webhooks_and_chat_service import webhooks_chat_router  # noqa: E402

comms_router.include_router(webhooks_chat_router)

