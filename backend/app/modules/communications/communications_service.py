"""Client-First Omnichannel Communications Service & Router (WhatsApp, SMS, Email, Push)."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, require_permission
from app.core.state_machines import validate_outbox_transition
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    encrypt_secret,
    get_tenant_db,
    resolve_tenant,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.communications.notification_engine import (
    OMNICHANNEL_DEFAULT_TEMPLATES,
    VALID_WHATSAPP_PROVIDERS,
    dispatch_tenant_outbox_now,
    get_masked_platform_notification_settings,
    load_platform_notification_settings,
    mask_secret,
    resolve_effective_tenant_smtp,
    resolve_effective_tenant_whatsapp,
    save_platform_notification_settings,
    send_smtp_message_sync,
    send_whatsapp_or_webhook_message,
    validate_outbound_http_url,
)

comms_router = APIRouter(prefix="/api/v1/communications", tags=["Omnichannel Communications"])
super_admin_notifications_router = APIRouter(
    prefix="/control/v1/super-admin/notification-settings",
    tags=["Platform Notification Providers"],
)
super_admin_notifications_v1_router = APIRouter(
    prefix="/api/v1/super-admin/notification-settings",
    tags=["Platform Notification Providers"],
)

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
                       api_key_encrypted, extra_config, is_active, updated_at
                FROM communication_channels
                ORDER BY channel ASC
                """
            )
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        has_key, key_masked = mask_secret(r["api_key_encrypted"])
        out.append(
            {
                "id": r["id"],
                "channel": r["channel"],
                "provider_name": r["provider_name"],
                "endpoint_url": r["endpoint_url"],
                "sender_id": r["sender_id"],
                "extra_config": r["extra_config"] or {},
                "is_active": bool(r["is_active"]),
                "updated_at": r["updated_at"],
                "has_api_key": has_key,
                "api_key_masked": key_masked,
            }
        )
    return out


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
    status_alias: str | None = Query(default=None, alias="status"),
    channel: str | None = Query(default=None),
    limit: int = 50,
    current_user: AuthenticatedUser = Depends(require_permission("comms.outbox.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_status = (status_filter or status_alias or "").strip().upper() or None
    eff_channel = (channel or "").strip().upper() or None
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": min(max(1, limit), 200)}
    if eff_status:
        if eff_status == "FAILED":
            conds.append("status IN ('FAILED', 'DEAD_LETTER')")
        else:
            conds.append("status = :st")
            params["st"] = eff_status
    if eff_channel:
        conds.append("channel = :ch")
        params["ch"] = eff_channel

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, channel, recipient, subject, body, status,
                       retry_count, provider_message_id, error_message,
                       metadata_json, scheduled_at, sent_at, created_at
                FROM notification_outbox
                WHERE {' AND '.join(conds)}
                ORDER BY created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@comms_router.get("/outbox/summary")
async def get_notification_outbox_summary(
    status_filter: str | None = Query(default=None, alias="status"),
    channel: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _user: AuthenticatedUser = Depends(require_permission("comms.outbox.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    counts_rows = (
        await db.execute(
            text("SELECT status, COUNT(*)::int AS cnt FROM notification_outbox GROUP BY status")
        )
    ).mappings().all()
    counts = {"SENT": 0, "DELIVERED": 0, "QUEUED": 0, "FAILED": 0, "DEAD_LETTER": 0}
    for r in counts_rows:
        counts[str(r["status"]).upper()] = int(r["cnt"])
    items = await list_notification_outbox(
        status_filter=status_filter,
        status_alias=None,
        channel=channel,
        limit=limit,
        current_user=_user,
        db=db,
    )
    return {"counts": counts, "items": items}


@comms_router.post("/outbox/{outbox_id}/retry")
async def retry_outbox_notification(
    outbox_id: UUID,
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("comms.outbox.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """1-click Retry for FAILED / DEAD_LETTER / QUEUED outbox notifications with immediate background dispatch."""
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
    curr = str(existing["status"]).upper()
    if curr in {"FAILED", "DEAD_LETTER", "QUEUED"}:
        next_status = validate_outbox_transition(curr, "QUEUED")
    else:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry notification already in state '{curr}'.",
        )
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
    background_tasks.add_task(dispatch_tenant_outbox_now, tenant.slug, 10)
    return {**dict(row), "dispatch_triggered": True}


class TenantWhatsAppProviderPayload(BaseModel):
    provider_name: Literal["NONE", "EVOLUTION_API", "META_CLOUD", "ULTRAMSG", "TWILIO", "WEBHOOK_HMAC"] = "NONE"
    endpoint_url: str | None = None
    sender_id: str | None = None
    api_token: str | None = None
    extra_config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    use_platform_fallback: bool = True


class TenantWhatsAppTestPayload(BaseModel):
    recipient: str = Field(..., min_length=6, max_length=120)
    message: str | None = Field(default=None, max_length=1000)


@comms_router.get("/providers")
async def get_tenant_omnichannel_providers(
    _user: AuthenticatedUser = Depends(require_permission("comms.channels.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns unified masked view of Tenant SMTP + WhatsApp/Webhook + Platform shared relay availability."""
    smtp_row = (
        await db.execute(
            text(
                """
                SELECT host, port, username, password_encrypted, from_email, from_name,
                       use_tls, use_ssl, is_enabled, last_tested_at, last_test_status, updated_at
                FROM tenant_smtp_settings
                WHERE singleton_key = 'default'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    wa_row = (
        await db.execute(
            text(
                """
                SELECT provider_name, endpoint_url, sender_id, api_key_encrypted,
                       extra_config, is_active, updated_at
                FROM communication_channels
                WHERE channel = 'WHATSAPP'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    eff_smtp = await resolve_effective_tenant_smtp(db)
    eff_wa = await resolve_effective_tenant_whatsapp(db)
    plat = await load_platform_notification_settings()

    has_smtp_pwd, smtp_pwd_masked = mask_secret(smtp_row["password_encrypted"] if smtp_row else None)
    has_wa_tok, wa_tok_masked = mask_secret(wa_row["api_key_encrypted"] if wa_row else None)
    wa_extra = dict(wa_row["extra_config"] or {}) if wa_row else {}

    return {
        "smtp": {
            "host": (smtp_row["host"] or "") if smtp_row else "",
            "port": int(smtp_row["port"] or 587) if smtp_row else 587,
            "username": (smtp_row["username"] or "") if smtp_row else "",
            "has_password": has_smtp_pwd,
            "password_masked": smtp_pwd_masked,
            "from_email": (smtp_row["from_email"] or "") if smtp_row else "",
            "from_name": (smtp_row["from_name"] or "") if smtp_row else "",
            "use_tls": bool(smtp_row["use_tls"]) if smtp_row else True,
            "use_ssl": bool(smtp_row["use_ssl"]) if smtp_row else False,
            "is_enabled": bool(smtp_row["is_enabled"]) if smtp_row else False,
            "last_test_status": smtp_row["last_test_status"] if smtp_row else None,
            "effective_source": eff_smtp["source"] if eff_smtp else "none",
            "platform_fallback_available": bool(plat["allow_tenant_fallback"] and plat["smtp"]),
        },
        "whatsapp": {
            "provider_name": str(wa_row["provider_name"] or "NONE").upper() if wa_row else "NONE",
            "endpoint_url": (wa_row["endpoint_url"] or "") if wa_row else "",
            "sender_id": (wa_row["sender_id"] or "") if wa_row else "",
            "has_secret": has_wa_tok,
            "secret_masked": wa_tok_masked,
            "extra_config": wa_extra,
            "is_active": bool(wa_row["is_active"]) if wa_row else False,
            "use_platform_fallback": bool(wa_extra.get("use_platform_fallback", True)),
            "effective_source": eff_wa["source"] if eff_wa else "none",
            "effective_provider": eff_wa["provider"] if eff_wa else "NONE",
            "platform_fallback_available": bool(plat["allow_tenant_fallback"] and plat["whatsapp"]),
        },
        "supported_providers": sorted(VALID_WHATSAPP_PROVIDERS),
    }


@comms_router.put("/providers/whatsapp")
async def update_tenant_whatsapp_provider(
    payload: TenantWhatsAppProviderPayload,
    _user: AuthenticatedUser = Depends(require_permission("comms.channels.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    endpoint_clean = (payload.endpoint_url or "").strip()
    if endpoint_clean:
        try:
            endpoint_clean = validate_outbound_http_url(endpoint_clean)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    existing = (
        await db.execute(
            text("SELECT api_key_encrypted FROM communication_channels WHERE channel = 'WHATSAPP' LIMIT 1")
        )
    ).mappings().first()
    tok_clean = (payload.api_token or "").strip()
    enc_tok = encrypt_secret(tok_clean) if tok_clean else (existing["api_key_encrypted"] if existing else None)

    extra = {**(payload.extra_config or {}), "use_platform_fallback": bool(payload.use_platform_fallback)}
    await db.execute(
        text(
            """
            INSERT INTO communication_channels
                (channel, provider_name, endpoint_url, sender_id, api_key_encrypted, extra_config, is_active, updated_at)
            VALUES
                ('WHATSAPP', :prov, :url, :sender, :tok, CAST(:extra AS jsonb), :active, NOW())
            ON CONFLICT (channel) DO UPDATE SET
                provider_name = EXCLUDED.provider_name,
                endpoint_url = EXCLUDED.endpoint_url,
                sender_id = EXCLUDED.sender_id,
                api_key_encrypted = EXCLUDED.api_key_encrypted,
                extra_config = EXCLUDED.extra_config,
                is_active = EXCLUDED.is_active,
                updated_at = NOW()
            """
        ),
        {
            "prov": payload.provider_name,
            "url": endpoint_clean or None,
            "sender": (payload.sender_id or "").strip() or None,
            "tok": enc_tok,
            "extra": json.dumps(extra, ensure_ascii=False),
            "active": bool(payload.is_active and payload.provider_name != "NONE"),
        },
    )
    await db.commit()
    return await get_tenant_omnichannel_providers(_user=_user, db=db)


@comms_router.post("/providers/test-whatsapp")
async def test_tenant_whatsapp_provider(
    payload: TenantWhatsAppTestPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("comms.channels.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cfg = await resolve_effective_tenant_whatsapp(db)
    if not cfg:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No WhatsApp or Webhook provider is configured for this institution or platform relay.",
        )
    brand_cfg = tenant.branding_config if isinstance(tenant.branding_config, dict) else {}
    inst_name = str(brand_cfg.get("brand_name_ar") or brand_cfg.get("brand_name_en") or tenant.slug)
    body = (
        payload.message.strip()
        if payload.message and payload.message.strip()
        else f"رسالة اختبار ناجحة من نظام الإشعارات في {inst_name} ({cfg['provider']})."
    )
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            provider_msg_id = await send_whatsapp_or_webhook_message(
                client,
                cfg,
                recipient=payload.recipient.strip(),
                body=body,
                subject=f"Test Notification — {inst_name}",
                event_code="TEST_NOTIFICATION",
                tenant_slug=tenant.slug,
            )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"WhatsApp/Webhook test failed ({cfg['provider']}): {str(exc)[:240]}",
        ) from exc

    return {
        "status": "sent",
        "provider": cfg["provider"],
        "source": cfg["source"],
        "recipient": payload.recipient.strip(),
        "provider_message_id": provider_msg_id,
    }


@comms_router.get("/templates/catalog")
async def list_bilingual_template_catalog(
    _user: AuthenticatedUser = Depends(require_permission("comms.templates.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Returns built-in bilingual event templates merged with any tenant-customized templates."""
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
    by_key = {(str(r["event_code"]).upper(), str(r["channel"]).upper()): dict(r) for r in rows}
    catalog: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for code, default_tpl in OMNICHANNEL_DEFAULT_TEMPLATES.items():
        for ch in ("EMAIL", "WHATSAPP"):
            key = (code, ch)
            seen_keys.add(key)
            if key in by_key:
                catalog.append({**by_key[key], "is_custom": True})
            else:
                catalog.append(
                    {
                        "id": None,
                        "event_code": code,
                        "channel": ch,
                        "subject_en": default_tpl["subject_en"],
                        "subject_ar": default_tpl["subject_ar"],
                        "body_en": default_tpl["body_en"],
                        "body_ar": default_tpl["body_ar"],
                        "is_active": True,
                        "updated_at": None,
                        "is_custom": False,
                    }
                )
    for key, r in by_key.items():
        if key not in seen_keys:
            catalog.append({**r, "is_custom": True})
    return catalog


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


# ------------------------------------------------------------------
# Control-Plane Platform Notification Providers (`/super-admin`)
# ------------------------------------------------------------------
class PlatformNotificationSettingsUpdatePayload(BaseModel):
    smtp_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "EduCloud ERP"
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    whatsapp_enabled: bool = False
    whatsapp_provider: Literal["NONE", "EVOLUTION_API", "META_CLOUD", "ULTRAMSG", "TWILIO", "WEBHOOK_HMAC"] = "NONE"
    whatsapp_endpoint_url: str | None = None
    whatsapp_sender_id: str | None = None
    whatsapp_api_token: str | None = None
    whatsapp_extra_config: dict[str, Any] = Field(default_factory=dict)
    webhook_enabled: bool = False
    webhook_url: str | None = None
    webhook_secret: str | None = None
    allow_tenant_fallback: bool = True


class PlatformSmtpTestPayload(BaseModel):
    recipient_email: str = Field(..., min_length=5, max_length=255)


class PlatformWhatsAppTestPayload(BaseModel):
    recipient: str = Field(..., min_length=5, max_length=120)
    message: str | None = Field(default=None, max_length=1000)


@super_admin_notifications_router.get("")
@super_admin_notifications_v1_router.get("")
async def get_platform_notification_settings_api(
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    return await get_masked_platform_notification_settings()


@super_admin_notifications_router.put("")
@super_admin_notifications_v1_router.put("")
async def update_platform_notification_settings_api(
    payload: PlatformNotificationSettingsUpdatePayload,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    try:
        return await save_platform_notification_settings(payload.model_dump(), actor_label=admin_label)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@super_admin_notifications_router.post("/test-smtp")
@super_admin_notifications_v1_router.post("/test-smtp")
async def test_platform_smtp_api(
    payload: PlatformSmtpTestPayload,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    loaded = await load_platform_notification_settings()
    smtp_cfg = loaded["smtp"]
    if not smtp_cfg:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Platform SMTP relay is not configured in Super Admin settings or .env.",
        )
    status_str = "OK"
    err_str: str | None = None
    msg_id = ""
    try:
        msg_id = await asyncio.to_thread(
            send_smtp_message_sync,
            smtp_cfg,
            recipient=payload.recipient_email.strip(),
            subject="EduCloud ERP Platform SMTP Test — اختبار البريد",
            body=(
                "هذه رسالة اختبار ناجحة من إعدادات البريد الإلكتروني للمنصة (EduCloud ERP).\n"
                "This is a successful Platform SMTP relay test from EduCloud ERP."
            ),
        )
    except Exception as exc:
        status_str = "FAILED"
        err_str = str(exc)[:300]

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE platform_notification_settings
                SET last_smtp_test_at = NOW(),
                    last_smtp_test_status = :st,
                    last_smtp_test_error = :err,
                    updated_at = NOW()
                WHERE singleton_key = 'default'
                """
            ),
            {"st": status_str, "err": err_str},
        )
        await ctrl_db.commit()

    if status_str != "OK":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Platform SMTP test failed: {err_str}",
        )
    return {
        "status": "sent",
        "source": smtp_cfg["source"],
        "recipient": payload.recipient_email.strip(),
        "provider_message_id": msg_id,
    }


@super_admin_notifications_router.post("/test-whatsapp")
@super_admin_notifications_v1_router.post("/test-whatsapp")
async def test_platform_whatsapp_webhook_api(
    payload: PlatformWhatsAppTestPayload,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    loaded = await load_platform_notification_settings()
    wa_cfg = loaded["whatsapp"]
    if not wa_cfg:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Platform WhatsApp / Webhook provider is not configured in Super Admin settings or .env.",
        )
    body = (
        payload.message.strip()
        if payload.message and payload.message.strip()
        else f"رسالة اختبار ناجحة من منصة EduCloud ERP عبر ({wa_cfg['provider']})."
    )
    status_str = "OK"
    err_str: str | None = None
    msg_id = ""
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            msg_id = await send_whatsapp_or_webhook_message(
                client,
                wa_cfg,
                recipient=payload.recipient.strip(),
                body=body,
                subject="EduCloud ERP Platform WhatsApp/Webhook Test",
                event_code="PLATFORM_TEST_NOTIFICATION",
                tenant_slug="platform",
            )
    except Exception as exc:
        status_str = "FAILED"
        err_str = str(exc)[:300]

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE platform_notification_settings
                SET last_whatsapp_test_at = NOW(),
                    last_whatsapp_test_status = :st,
                    last_whatsapp_test_error = :err,
                    updated_at = NOW()
                WHERE singleton_key = 'default'
                """
            ),
            {"st": status_str, "err": err_str},
        )
        await ctrl_db.commit()

    if status_str != "OK":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Platform WhatsApp/Webhook test failed ({wa_cfg['provider']}): {err_str}",
        )
    return {
        "status": "sent",
        "provider": wa_cfg["provider"],
        "source": wa_cfg["source"],
        "recipient": payload.recipient.strip(),
        "provider_message_id": msg_id,
    }


# Mount Signed Webhooks, In-App Messaging & Multi-Attachment External Share routes
from app.modules.communications.webhooks_and_chat_service import webhooks_chat_router  # noqa: E402

comms_router.include_router(webhooks_chat_router)

