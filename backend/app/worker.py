"""Celery Background Worker for Multi-Tenant School & University ERP.

Handles asynchronous tenant-isolated workloads:
1. `process_all_tenants_notification_outbox` / `process_tenant_notification_outbox`:
   Dispatches queued `notification_outbox` rows via each school's own configured provider
   in `communication_channels` (WhatsApp Cloud API, local HTTP SMS gateway, SMTP Email,
   and FCM Push) with Fernet secret decryption, SSRF guardrails, `FOR UPDATE SKIP LOCKED`,
   and exponential retry backoff.
2. `generate_batch_report_cards`:
   Generates white-labeled Arabic RTL / English LTR WeasyPrint PDF report cards for all
   active students in a section/term, saves them under `MEDIA_ROOT/{slug}/report_cards/`,
   and records SHA-256 checksums in `media_assets`.
3. `trigger_offsite_backup_mirror`:
   Triggers off-site AWS S3 / Cloudflare R2 encrypted backup mirroring and GFS remote
   pruning via `offsite_s3_r2_sync.py`.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import smtplib
import sys
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from celery import Celery
from celery.schedules import crontab
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.state_machines import validate_outbox_transition
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    decrypt_secret,
    get_tenant_sessionmaker,
    settings,
)
from app.modules.academics.router import (
    MEDIA_ROOT,
    _compute_student_term_report_data,
    _jinja_env,
    _resolve_branding_asset_for_pdf,
    _safe_weasyprint_url_fetcher,
    _sanitize_hex_color,
)

# Ensure backend/ root is importable for sibling offsite_s3_r2_sync.py
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

logger = logging.getLogger("eduerp.worker")

MAX_OUTBOX_RETRIES = max(1, int(os.getenv("OUTBOX_MAX_RETRIES", "5")))
BASE_BACKOFF_SECONDS = max(10, int(os.getenv("OUTBOX_BASE_BACKOFF_SECONDS", "60")))
HTTP_TIMEOUT_SECONDS = float(os.getenv("OUTBOX_HTTP_TIMEOUT_SECONDS", "15.0"))
ALLOW_PRIVATE_SMS_GATEWAY = (
    os.getenv("ALLOW_PRIVATE_SMS_GATEWAY", "false").lower() == "true"
)
_SLUG_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]")


# ------------------------------------------------------------------
# Celery App & Beat Schedule
# ------------------------------------------------------------------
celery_app = Celery(
    "eduerp_worker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    beat_schedule={
        "dispatch-notification-outbox-every-30s": {
            "task": "app.worker.process_all_tenants_notification_outbox",
            "schedule": 30.0,
            "args": (50,),
        },
        "dispatch-signed-webhooks-every-30s": {
            "task": "app.worker.dispatch_all_tenants_webhook_deliveries",
            "schedule": 30.0,
            "args": (50,),
        },
        "scan-lms-reminders-every-15m": {
            "task": "app.worker.scan_and_enqueue_lms_reminders",
            "schedule": 900.0,
            "kwargs": {"live_window_minutes": 30, "assignment_due_hours": 24},
        },
        "monitor-approval-slas-every-10m": {
            "task": "app.worker.monitor_and_escalate_approval_slas",
            "schedule": 600.0,
            "kwargs": {"warning_window_hours": 4},
        },
        "nightly-offsite-s3-r2-sync": {
            "task": "app.worker.trigger_offsite_backup_mirror",
            "schedule": crontab(hour=3, minute=30),
            "kwargs": {"prune_remote": True, "dry_run": False},
        },
        "daily-saas-metering-renewal-and-dunning": {
            "task": "app.worker.run_daily_saas_metering_and_dunning",
            "schedule": crontab(hour=1, minute=15),
            "kwargs": {"past_due_grace_days": 7, "read_only_grace_days": 7},
        },
    },
)


_WORKER_LOOP: asyncio.AbstractEventLoop | None = None


def _run_async(coro):
    """Runs an async coroutine on a persistent event loop per Celery worker process."""
    global _WORKER_LOOP
    if _WORKER_LOOP is None or _WORKER_LOOP.is_closed():
        _WORKER_LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(_WORKER_LOOP)
    return _WORKER_LOOP.run_until_complete(coro)


# ------------------------------------------------------------------
# Outbound URL SSRF Validation & Backoff Helpers
# ------------------------------------------------------------------
def _validate_outbound_url(raw_url: str, *, allow_private_lan: bool = False) -> str:
    """Validates provider HTTP endpoints to prevent SSRF and metadata-endpoint access."""
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    allowed_schemes = {"https", "http"} if allow_private_lan else {"https"}
    if parsed.scheme not in allowed_schemes or not parsed.hostname:
        raise ValueError(f"Disallowed provider URL scheme or missing host: {parsed.scheme!r}")

    host = parsed.hostname.lower()
    # Always block cloud instance metadata addresses and localhost
    if host in {"169.254.169.254", "metadata.google.internal", "localhost", "127.0.0.1", "::1"}:
        raise ValueError("Blocked access to loopback or cloud metadata endpoint.")
    if not allow_private_lan and (host.endswith(".local") or host.endswith(".internal")):
        raise ValueError("Blocked internal hostname for cloud notification channel.")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked link-local or loopback IP address.")
        if not allow_private_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private IP address for outbound provider request.")
    except ValueError as exc:
        # Non-IP hostname is valid unless our explicit ValueError was raised above
        if "Blocked" in str(exc):
            raise

    return url


def _validate_smtp_host(raw_host: str, *, allow_private_lan: bool = False) -> str:
    """Validates SMTP hostnames to block loopback and cloud metadata targets."""
    host = (raw_host or "").strip()
    if host.startswith(("http://", "https://")):
        host = urlparse(host).hostname or ""
    host = host.lower().strip("[]")
    if not host or any(ch in host for ch in (" ", "/", "@", "\r", "\n")):
        raise ValueError("Invalid SMTP host configuration.")
    if host in {"169.254.169.254", "metadata.google.internal", "localhost", "127.0.0.1", "::1"}:
        raise ValueError("Blocked loopback or cloud metadata SMTP host.")
    if not allow_private_lan and (host.endswith(".local") or host.endswith(".internal")):
        raise ValueError("Blocked internal SMTP hostname.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked link-local or loopback SMTP IP address.")
        if not allow_private_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private SMTP IP address.")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise
    return host


def compute_retry_backoff_seconds(retry_count: int) -> int:
    """Deterministic exponential backoff capped at 60 minutes."""
    exponent = max(0, int(retry_count) - 1)
    return min(3600, BASE_BACKOFF_SECONDS * (2**exponent))


def classify_outbox_failure(
    current_retry_count: int,
    error: Exception | str,
    *,
    max_retries: int | None = None,
) -> dict[str, Any]:
    """Determines whether a failed outbox delivery retries with backoff or moves to DEAD_LETTER."""
    limit = max(1, int(max_retries if max_retries is not None else MAX_OUTBOX_RETRIES))
    next_retry = max(0, int(current_retry_count or 0)) + 1
    raw_err = (
        f"{type(error).__name__}: {str(error)[:400]}"
        if isinstance(error, Exception)
        else str(error)[:400]
    )
    if next_retry >= limit:
        return {
            "next_retry": next_retry,
            "next_status": "DEAD_LETTER",
            "dead_lettered": True,
            "retry_delay_seconds": 0,
            "error_message": f"[DEAD_LETTER after {next_retry} attempts] {raw_err}"[:500],
        }
    return {
        "next_retry": next_retry,
        "next_status": "QUEUED",
        "dead_lettered": False,
        "retry_delay_seconds": compute_retry_backoff_seconds(next_retry),
        "error_message": raw_err[:500],
    }


# ------------------------------------------------------------------
# Control Plane Tenant Resolution Helpers for Background Workers
# ------------------------------------------------------------------
async def _load_active_tenants(slug_filter: str | None = None) -> list[TenantContext]:
    """Fetches active tenant contexts directly from erp_control_plane."""
    async with ControlSessionLocal() as session:
        if slug_filter:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT id::text, slug, custom_domain, institution_type, institution_sector,
                               status, db_host, db_port, db_name, db_user, db_password_encrypted,
                               COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               default_locale, currency_code, enabled_modules,
                               COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM tenants
                        WHERE slug = :slug AND status = 'ACTIVE'
                        LIMIT 1
                        """
                    ),
                    {"slug": slug_filter.strip().lower()},
                )
            ).mappings().all()
        else:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT id::text, slug, custom_domain, institution_type, institution_sector,
                               status, db_host, db_port, db_name, db_user, db_password_encrypted,
                               COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               default_locale, currency_code, enabled_modules,
                               COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM tenants
                        WHERE status = 'ACTIVE'
                        ORDER BY slug ASC
                        """
                    )
                )
            ).mappings().all()

    tenants: list[TenantContext] = []
    for row in rows:
        plain_pwd = decrypt_secret(row["db_password_encrypted"])
        db_uri = (
            f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
            f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
        )
        tenants.append(
            TenantContext(
                tenant_id=row["id"],
                slug=row["slug"],
                custom_domain=row["custom_domain"],
                institution_type=row["institution_type"],
                institution_sector=row["institution_sector"],
                status=row["status"],
                db_uri=db_uri,
                db_ssl_mode=row["db_ssl_mode"],
                default_locale=row["default_locale"],
                currency_code=row["currency_code"],
                enabled_modules=row["enabled_modules"] or {},
                branding_config=row["branding_config"] or {},
                hide_platform_branding=bool(row["hide_platform_branding"]),
            )
        )
    return tenants


# ------------------------------------------------------------------
# Omnichannel Notification Dispatchers (WhatsApp / SMS / Email / Push)
# ------------------------------------------------------------------
def _parse_extra_config(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


async def _send_whatsapp(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    api_key: str,
    recipient: str,
    body: str,
) -> str:
    extra = _parse_extra_config(channel_cfg.get("extra_config"))
    sender_id = (channel_cfg.get("sender_id") or extra.get("phone_number_id") or "").strip()
    default_url = f"https://graph.facebook.com/v21.0/{sender_id}/messages" if sender_id else ""
    endpoint = _validate_outbound_url(channel_cfg.get("endpoint_url") or default_url)

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient.strip(),
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }
    resp = await client.post(
        endpoint,
        json=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    data = resp.json() if resp.content else {}
    messages = data.get("messages") or []
    if messages and isinstance(messages[0], dict) and messages[0].get("id"):
        return str(messages[0]["id"])
    return f"wa-{resp.status_code}"


async def _send_http_sms(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    api_key: str,
    recipient: str,
    body: str,
) -> str:
    extra = _parse_extra_config(channel_cfg.get("extra_config"))
    endpoint = _validate_outbound_url(
        channel_cfg.get("endpoint_url") or "",
        allow_private_lan=ALLOW_PRIVATE_SMS_GATEWAY,
    )
    auth_header = str(extra.get("auth_header") or "Authorization").strip()
    auth_prefix = str(extra.get("auth_prefix", "Bearer ")).strip()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers[auth_header] = f"{auth_prefix} {api_key}".strip() if auth_prefix else api_key

    payload = {
        "sender_id": channel_cfg.get("sender_id") or extra.get("sender_name") or "SchoolCloud",
        "to": recipient.strip(),
        "message": body,
        "unicode": True,
    }
    resp = await client.post(
        endpoint,
        json=payload,
        headers=headers,
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    return str(data.get("message_id") or data.get("id") or f"sms-{resp.status_code}")


def _send_smtp_email_sync(
    channel_cfg: dict[str, Any],
    api_key: str,
    recipient: str,
    subject: str | None,
    body: str,
) -> str:
    extra = _parse_extra_config(channel_cfg.get("extra_config"))
    raw_smtp_host = str(extra.get("smtp_host") or channel_cfg.get("endpoint_url") or "").strip()
    if not raw_smtp_host:
        raise ValueError("SMTP channel is missing smtp_host configuration.")
    smtp_host = _validate_smtp_host(raw_smtp_host, allow_private_lan=ALLOW_PRIVATE_SMS_GATEWAY)

    smtp_port = int(extra.get("smtp_port", 587))
    use_ssl = bool(extra.get("use_ssl", smtp_port == 465))
    username = str(extra.get("smtp_username") or channel_cfg.get("sender_id") or "").strip()
    sender = str(channel_cfg.get("sender_id") or username).strip()

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient.strip()
    msg["Subject"] = (subject or "School Notification").strip()
    msg.set_content(body, charset="utf-8")

    smtp_cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_cls(smtp_host, smtp_port, timeout=HTTP_TIMEOUT_SECONDS) as server:
        if not use_ssl:
            server.ehlo()
            server.starttls()
            server.ehlo()
        if username and api_key:
            server.login(username, api_key)
        server.send_message(msg)

    return f"smtp-{hashlib.sha256(f'{recipient}:{subject}:{body}'.encode('utf-8')).hexdigest()[:12]}"


async def _send_fcm_push(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    api_key: str,
    recipient: str,
    subject: str | None,
    body: str,
) -> str:
    extra = _parse_extra_config(channel_cfg.get("extra_config"))
    project_id = str(extra.get("fcm_project_id") or "").strip()
    default_url = (
        f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
        if project_id
        else ""
    )
    endpoint = _validate_outbound_url(channel_cfg.get("endpoint_url") or default_url)

    payload = {
        "message": {
            "token": recipient.strip(),
            "notification": {
                "title": (subject or "School Notification").strip(),
                "body": body,
            },
        }
    }
    resp = await client.post(
        endpoint,
        json=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    data = resp.json() if resp.content else {}
    return str(data.get("name") or f"fcm-{resp.status_code}")


async def _send_telegram(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    api_key: str,
    recipient: str,
    body: str,
    attachments: list[dict[str, Any]] | None = None,
) -> str:
    """Dispatches messages & multi-attachment media groups via Telegram Bot API."""
    if not api_key:
        raise ValueError("Telegram channel is missing bot token (api_key).")
    base_api = (channel_cfg.get("endpoint_url") or f"https://api.telegram.org/bot{api_key}").rstrip("/")
    safe_attachments = attachments or []
    if len(safe_attachments) > 1:
        endpoint = _validate_outbound_url(f"{base_api}/sendMediaGroup")
        media = [
            {
                "type": "photo"
                if str(a.get("category", "")).upper() == "IMAGE"
                else ("audio" if str(a.get("category", "")).upper() == "AUDIO" else "document"),
                "media": str(a.get("url", "")),
                "caption": body if idx == 0 else str(a.get("filename", "")),
            }
            for idx, a in enumerate(safe_attachments)
        ]
        payload: dict[str, Any] = {"chat_id": recipient.strip(), "media": media}
    elif len(safe_attachments) == 1:
        endpoint = _validate_outbound_url(f"{base_api}/sendDocument")
        payload = {
            "chat_id": recipient.strip(),
            "document": str(safe_attachments[0].get("url", "")),
            "caption": body,
        }
    else:
        endpoint = _validate_outbound_url(f"{base_api}/sendMessage")
        payload = {"chat_id": recipient.strip(), "text": body}

    resp = await client.post(endpoint, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
    resp.raise_for_status()
    data = resp.json() if resp.content else {}
    res = data.get("result")
    if isinstance(res, list) and res:
        return f"tg-{res[0].get('message_id', resp.status_code)}"
    if isinstance(res, dict):
        return f"tg-{res.get('message_id', resp.status_code)}"
    return f"tg-{resp.status_code}"


def _parse_attachments_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            return []
    return []


async def _dispatch_single_notification(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    row: dict[str, Any],
) -> str:
    encrypted = channel_cfg.get("api_key_encrypted") or ""
    api_key = decrypt_secret(encrypted) if encrypted else ""
    channel_type = str(row["channel"]).upper()
    attachments = _parse_attachments_list(row.get("attachments_json"))

    if channel_type == "WHATSAPP":
        return await _send_whatsapp(client, channel_cfg, api_key, row["recipient"], row["body"])
    if channel_type == "SMS":
        return await _send_http_sms(client, channel_cfg, api_key, row["recipient"], row["body"])
    if channel_type == "EMAIL":
        return await asyncio.to_thread(
            _send_smtp_email_sync,
            channel_cfg,
            api_key,
            row["recipient"],
            row.get("subject"),
            row["body"],
        )
    if channel_type == "PUSH":
        return await _send_fcm_push(
            client,
            channel_cfg,
            api_key,
            row["recipient"],
            row.get("subject"),
            row["body"],
        )
    if channel_type == "TELEGRAM":
        return await _send_telegram(
            client,
            channel_cfg,
            api_key,
            row["recipient"],
            row["body"],
            attachments=attachments,
        )
    raise ValueError(f"Unsupported notification channel: {channel_type}")


# Public hook for live dispatch & contract tests
dispatch_provider_notification = _dispatch_single_notification


async def _process_tenant_outbox_async(
    tenant: TenantContext, batch_size: int = 50
) -> dict[str, Any]:
    session_maker = get_tenant_sessionmaker(tenant)
    sent = 0
    retried = 0
    failed = 0
    dead_lettered = 0

    async with session_maker() as db:
        channel_rows = (
            await db.execute(
                text(
                    """
                    SELECT channel, provider_name, api_key_encrypted, sender_id,
                           endpoint_url, extra_config, is_active
                    FROM communication_channels
                    WHERE is_active = TRUE
                    """
                )
            )
        ).mappings().all()
        channels_by_type = {str(r["channel"]).upper(): dict(r) for r in channel_rows}

        queued_rows = (
            await db.execute(
                text(
                    """
                    SELECT id, channel, recipient, subject, body, status, retry_count
                    FROM notification_outbox
                    WHERE status = 'QUEUED'
                      AND scheduled_at <= NOW()
                    ORDER BY scheduled_at ASC, created_at ASC
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                    """
                ),
                {"batch_size": max(1, min(500, batch_size))},
            )
        ).mappings().all()

        if not queued_rows:
            return {
                "tenant_slug": tenant.slug,
                "processed": 0,
                "sent": 0,
                "retried": 0,
                "failed": 0,
                "dead_lettered": 0,
            }

        async with httpx.AsyncClient(follow_redirects=False) as client:
            for item in queued_rows:
                ch_type = str(item["channel"]).upper()
                ch_cfg = channels_by_type.get(ch_type)
                try:
                    if not ch_cfg:
                        raise RuntimeError(
                            f"No active communication_channels provider configured for {ch_type}."
                        )
                    provider_msg_id = await dispatch_provider_notification(client, ch_cfg, dict(item))
                    next_sent = validate_outbox_transition(item["status"], "SENT")
                    await db.execute(
                        text(
                            """
                            UPDATE notification_outbox
                            SET status = :st,
                                provider_message_id = :pmid,
                                error_message = NULL,
                                sent_at = NOW()
                            WHERE id = :id
                            """
                        ),
                        {"id": item["id"], "st": next_sent, "pmid": provider_msg_id[:255]},
                    )
                    sent += 1
                except Exception as exc:
                    transition = classify_outbox_failure(int(item["retry_count"] or 0), exc)
                    validated_fail_status = validate_outbox_transition(
                        item["status"], transition["next_status"]
                    )
                    if transition["dead_lettered"]:
                        validate_outbox_transition(item["status"], "DEAD_LETTER")
                        await db.execute(
                            text(
                                """
                                UPDATE notification_outbox
                                SET status = 'DEAD_LETTER',
                                    retry_count = :rc,
                                    error_message = :err
                                WHERE id = :id
                                """
                            ),
                            {
                                "id": item["id"],
                                "rc": transition["next_retry"],
                                "err": transition["error_message"],
                            },
                        )
                        logger.error(
                            "[OUTBOX DEAD_LETTER] tenant=%s outbox_id=%s channel=%s attempts=%d err=%s",
                            tenant.slug,
                            item["id"],
                            ch_type,
                            transition["next_retry"],
                            transition["error_message"],
                        )
                        failed += 1
                        dead_lettered += 1
                    else:
                        next_at = datetime.now(timezone.utc) + timedelta(
                            seconds=transition["retry_delay_seconds"]
                        )
                        await db.execute(
                            text(
                                """
                                UPDATE notification_outbox
                                SET status = :st,
                                    retry_count = :rc,
                                    error_message = :err,
                                    scheduled_at = :next_at
                                WHERE id = :id
                                """
                            ),
                            {
                                "id": item["id"],
                                "st": validated_fail_status,
                                "rc": transition["next_retry"],
                                "err": transition["error_message"],
                                "next_at": next_at,
                            },
                        )
                        retried += 1

        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "processed": len(queued_rows),
        "sent": sent,
        "retried": retried,
        "failed": failed,
        "dead_lettered": dead_lettered,
    }


@celery_app.task(name="app.worker.process_tenant_notification_outbox")
def process_tenant_notification_outbox(tenant_slug: str, batch_size: int = 50) -> dict[str, Any]:
    """Processes queued notifications for a single school tenant."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "processed": 0, "error": "Tenant not found or inactive."}
        return await _process_tenant_outbox_async(tenants[0], batch_size=batch_size)

    return _run_async(_run())


@celery_app.task(name="app.worker.process_all_tenants_notification_outbox")
def process_all_tenants_notification_outbox(batch_size: int = 50) -> dict[str, Any]:
    """Periodic task dispatching queued notifications across all active school tenants."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants()
        results: list[dict[str, Any]] = []
        total_sent = 0
        total_failed = 0
        total_dead_lettered = 0
        total_retried = 0
        for tenant in tenants:
            try:
                res = await _process_tenant_outbox_async(tenant, batch_size=batch_size)
                results.append(res)
                total_sent += res["sent"]
                total_failed += res["failed"]
                total_dead_lettered += res.get("dead_lettered", 0)
                total_retried += res["retried"]
            except Exception as exc:
                logger.exception("[OUTBOX] Failed processing tenant=%s: %s", tenant.slug, exc)
                results.append({"tenant_slug": tenant.slug, "error": str(exc)[:300]})
        return {
            "tenants_checked": len(tenants),
            "total_sent": total_sent,
            "total_retried": total_retried,
            "total_failed": total_failed,
            "total_dead_lettered": total_dead_lettered,
            "results": results,
        }

    return _run_async(_run())


# ------------------------------------------------------------------
# Batch Bilingual WeasyPrint PDF Report Card Generator
# ------------------------------------------------------------------
def _report_card_labels(is_ar: bool) -> dict[str, str]:
    if is_ar:
        return {
            "document_title": "كشف الدرجات الفصلي",
            "issued_on": "تاريخ الإصدار",
            "student_name": "اسم الطالب/ة",
            "admission_no": "الرقم الأكاديمي",
            "program_grade": "الصف / البرنامج",
            "section_roll": "الشعبة / الرقم",
            "subject_code": "الرمز",
            "subject_name": "المادة الدراسية",
            "credit_hours": "الساعات",
            "marks_obtained": "الدرجة",
            "max_marks": "العظمى",
            "percentage": "النسبة",
            "grade": "التقدير",
            "gpa": "المعدل",
            "overall_percentage": "النسبة الإجمالية",
            "term_gpa": "المعدل الفصلي",
            "total_credits": "إجمالي الساعات",
            "overall_grade": "التقدير العام",
            "registrar_signature": "توقيع شؤون الطلاب",
            "official_stamp": "الختم الرسمي للمؤسسة",
            "principal_signature": "توقيع المدير / العميد",
            "generated_electronically": "تم إصدار هذا الكشف إلكترونياً عبر سحابة التعليم المدرسي (School Education Cloud).",
            "page": "صفحة",
        }
    return {
        "document_title": "Academic Report Card",
        "issued_on": "Issued Date",
        "student_name": "Student Name",
        "admission_no": "Admission No",
        "program_grade": "Grade / Program",
        "section_roll": "Section / Roll",
        "subject_code": "Code",
        "subject_name": "Subject / Course",
        "credit_hours": "Credits",
        "marks_obtained": "Obtained",
        "max_marks": "Max",
        "percentage": "Percent",
        "grade": "Grade",
        "gpa": "GPA",
        "overall_percentage": "Overall Percentage",
        "term_gpa": "Term GPA",
        "total_credits": "Total Credits",
        "overall_grade": "Overall Grade",
        "registrar_signature": "Registrar Signature",
        "official_stamp": "Official School Stamp",
        "principal_signature": "Principal / Dean Signature",
        "generated_electronically": "Electronically generated academic transcript · Powered by School Education Cloud.",
        "page": "Page",
    }


async def _generate_batch_report_cards_async(
    tenant: TenantContext,
    section_id: UUID,
    term_id: UUID,
    lang: str,
    triggered_by: UUID | None,
) -> dict[str, Any]:
    from weasyprint import HTML

    session_maker = get_tenant_sessionmaker(tenant)
    is_ar = lang == "ar"
    safe_slug = _SLUG_SAFE_RE.sub("", tenant.slug) or "tenant"
    out_dir = (MEDIA_ROOT / safe_slug / "report_cards" / str(term_id)).resolve()
    if not out_dir.is_relative_to(MEDIA_ROOT):
        raise ValueError("Report card output directory escapes MEDIA_ROOT.")
    out_dir.mkdir(parents=True, exist_ok=True)

    generated: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    async with session_maker() as db:
        term_row = (
            await db.execute(
                text(
                    """
                    SELECT id, academic_year_id
                    FROM academic_terms
                    WHERE id = :tid
                    """
                ),
                {"tid": term_id},
            )
        ).mappings().first()
        if not term_row:
            raise ValueError(f"Academic term {term_id} not found in tenant {tenant.slug}.")

        student_rows = (
            await db.execute(
                text(
                    """
                    SELECT se.student_id, s.admission_no, s.campus_id
                    FROM student_enrollments se
                    JOIN students s ON s.id = se.student_id
                    WHERE se.section_id = :sid
                      AND se.academic_year_id = :yid
                      AND se.status = 'ACTIVE'
                    ORDER BY se.roll_number ASC NULLS LAST, s.admission_no ASC
                    """
                ),
                {"sid": section_id, "yid": term_row["academic_year_id"]},
            )
        ).mappings().all()

        template = _jinja_env.get_template("report_card_template.html")
        labels = _report_card_labels(is_ar)

        for st in student_rows:
            try:
                data = await _compute_student_term_report_data(db, student_id=str(st["student_id"]), term_id=str(term_id))
                branding_row = (
                    await db.execute(
                        text(
                            """
                            SELECT brand_name_en, brand_name_ar, logo_light_url,
                                   official_stamp_url, principal_signature_url,
                                   primary_color, secondary_color, accent_color,
                                   report_header_en, report_header_ar,
                                   report_footer_en, report_footer_ar,
                                   hide_platform_branding
                            FROM school_branding_settings
                            WHERE campus_id = :cid OR campus_id IS NULL
                            ORDER BY campus_id NULLS LAST
                            LIMIT 1
                            """
                        ),
                        {"cid": st["campus_id"]},
                    )
                ).mappings().first()

                branding_ctx = {
                    "brand_name": (
                        (branding_row["brand_name_ar"] if is_ar else branding_row["brand_name_en"])
                        if branding_row
                        else tenant.slug.upper()
                    ),
                    "logo_light_url": _resolve_branding_asset_for_pdf(
                        branding_row["logo_light_url"] if branding_row else None
                    ),
                    "official_stamp_url": _resolve_branding_asset_for_pdf(
                        branding_row["official_stamp_url"] if branding_row else None
                    ),
                    "principal_signature_url": _resolve_branding_asset_for_pdf(
                        branding_row["principal_signature_url"] if branding_row else None
                    ),
                    "primary_color": _sanitize_hex_color(
                        branding_row["primary_color"] if branding_row else None, "#1E3A8A"
                    ),
                    "secondary_color": _sanitize_hex_color(
                        branding_row["secondary_color"] if branding_row else None, "#0D9488"
                    ),
                    "accent_color": _sanitize_hex_color(
                        branding_row["accent_color"] if branding_row else None, "#D97706"
                    ),
                    "report_header": (
                        (branding_row["report_header_ar"] if is_ar else branding_row["report_header_en"])
                        if branding_row
                        else None
                    ),
                    "report_footer": (
                        (branding_row["report_footer_ar"] if is_ar else branding_row["report_footer_en"])
                        if branding_row
                        else None
                    ),
                    "hide_platform_branding": bool(
                        branding_row["hide_platform_branding"]
                        if branding_row
                        else tenant.hide_platform_branding
                    ),
                }

                student_ctx = {
                    "admission_no": data["student"]["admission_no"],
                    "full_name": data["student"]["full_name_ar"] if is_ar else data["student"]["full_name_en"],
                    "campus_name": (
                        (data["student"]["campus_name_ar"] if is_ar else data["student"]["campus_name_en"]) or ""
                    ),
                    "program_name": (
                        (data["student"]["program_name_ar"] if is_ar else data["student"]["program_name_en"]) or ""
                    ),
                    "section_name": (
                        data["student"]["section_name_ar"] if is_ar else data["student"]["section_name_en"]
                    ),
                    "roll_number": data["student"]["roll_number"],
                }
                term_ctx = {
                    "name": data["term"]["name_ar"] if is_ar else data["term"]["name_en"],
                    "academic_year_name": (
                        data["term"]["academic_year_ar"] if is_ar else data["term"]["academic_year_en"]
                    ),
                }
                subject_rows = [
                    {
                        **sub,
                        "subject_name": sub["subject_name_ar"] if is_ar else sub["subject_name_en"],
                    }
                    for sub in data["subjects"]
                ]

                rendered_html = template.render(
                    lang=lang,
                    branding=branding_ctx,
                    labels=labels,
                    student=student_ctx,
                    term=term_ctx,
                    subjects=subject_rows,
                    summary=data["summary"],
                    generated_date=date.today().isoformat(),
                )
                pdf_bytes = HTML(
                    string=rendered_html,
                    url_fetcher=_safe_weasyprint_url_fetcher,
                ).write_pdf()

                safe_adm = _SLUG_SAFE_RE.sub("", str(st["admission_no"])) or str(st["student_id"])
                filename = f"report-card-{safe_adm}-{lang}.pdf"
                target_path = (out_dir / filename).resolve()
                if not target_path.is_relative_to(out_dir):
                    raise ValueError("Blocked report card filename path traversal.")

                target_path.write_bytes(pdf_bytes)
                checksum = hashlib.sha256(pdf_bytes).hexdigest()
                public_url = f"/media/{safe_slug}/report_cards/{term_id}/{filename}"

                await db.execute(
                    text(
                        """
                        INSERT INTO media_assets (
                            folder, file_name, mime_type, size_bytes,
                            storage_key, public_url, checksum_sha256, uploaded_by
                        )
                        VALUES (
                            'report_cards', :file_name, 'application/pdf', :size_bytes,
                            :storage_key, :public_url, :checksum_sha256, :uploaded_by
                        )
                        """
                    ),
                    {
                        "file_name": filename,
                        "size_bytes": len(pdf_bytes),
                        "storage_key": target_path.relative_to(MEDIA_ROOT).as_posix(),
                        "public_url": public_url,
                        "checksum_sha256": checksum,
                        "uploaded_by": triggered_by,
                    },
                )
                generated.append(
                    {
                        "student_id": str(st["student_id"]),
                        "admission_no": st["admission_no"],
                        "public_url": public_url,
                        "size_bytes": len(pdf_bytes),
                        "checksum_sha256": checksum,
                    }
                )
            except Exception as exc:
                errors.append(
                    {"student_id": str(st["student_id"]), "error": str(exc)[:300]}
                )

        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "section_id": str(section_id),
        "term_id": str(term_id),
        "lang": lang,
        "generated_count": len(generated),
        "error_count": len(errors),
        "files": generated,
        "errors": errors,
    }


@celery_app.task(name="app.worker.generate_batch_report_cards")
def generate_batch_report_cards(
    tenant_slug: str,
    section_id: str,
    term_id: str,
    lang: str = "ar",
    triggered_by: str | None = None,
) -> dict[str, Any]:
    """Generates bilingual WeasyPrint PDF report cards for an entire classroom section."""
    safe_lang = "en" if str(lang).lower() == "en" else "ar"

    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "generated_count": 0, "error": "Tenant not found."}
        return await _generate_batch_report_cards_async(
            tenants[0],
            section_id=UUID(section_id),
            term_id=UUID(term_id),
            lang=safe_lang,
            triggered_by=UUID(triggered_by) if triggered_by else None,
        )

    return _run_async(_run())


# ------------------------------------------------------------------
# Off-Site S3 / Cloudflare R2 Encrypted Backup Mirroring
# ------------------------------------------------------------------
@celery_app.task(name="app.worker.trigger_offsite_backup_mirror")
def trigger_offsite_backup_mirror(
    prune_remote: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Mirrors local AES-256 encrypted backups to S3/R2 via offsite_s3_r2_sync.py."""
    from offsite_s3_r2_sync import sync_backups_to_offsite

    stats = sync_backups_to_offsite(prune_remote=prune_remote, dry_run=dry_run)
    logger.info("[WORKER OFFSITE MIRROR] %s", stats)
    return stats


# ------------------------------------------------------------------
# Online Learning Suite Notification Enqueueing & Reminder Scanners
# ------------------------------------------------------------------
async def _enqueue_lms_event_async(
    tenant: TenantContext,
    *,
    event_code: str,
    channel: str,
    recipient: str,
    locale: str,
    variables: dict[str, Any],
) -> dict[str, Any]:
    from app.modules.communications.communications_service import enqueue_lms_event_notification

    session_maker = get_tenant_sessionmaker(tenant)
    async with session_maker() as db:
        row = await enqueue_lms_event_notification(
            db,
            event_code=event_code,
            channel=channel,
            recipient=recipient,
            locale=locale,
            variables=variables,
        )
        await db.commit()
    return {"tenant_slug": tenant.slug, **row}


@celery_app.task(name="app.worker.enqueue_lms_notification_event")
def enqueue_lms_notification_event(
    tenant_slug: str,
    event_code: str,
    channel: str,
    recipient: str,
    locale: str = "ar",
    variables: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enqueues LIVE_CLASS_REMINDER, ASSIGNMENT_DUE, ASSESSMENT_GRADED, or CERTIFICATE_ISSUED into notification_outbox."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "queued": False, "error": "Tenant not found or inactive."}
        return await _enqueue_lms_event_async(
            tenants[0],
            event_code=event_code,
            channel=channel,
            recipient=recipient,
            locale=locale,
            variables=variables or {},
        )

    return _run_async(_run())


async def _scan_tenant_lms_reminders_async(
    tenant: TenantContext,
    *,
    live_window_minutes: int = 30,
    assignment_due_hours: int = 24,
) -> dict[str, Any]:
    from app.modules.communications.communications_service import enqueue_lms_event_notification

    session_maker = get_tenant_sessionmaker(tenant)
    live_queued = 0
    assignment_queued = 0

    async with session_maker() as db:
        upcoming_sessions = (
            await db.execute(
                text(
                    """
                    SELECT ls.id::text AS id, ls.title_ar, ls.title_en, ls.meeting_url,
                           ls.scheduled_start, u.email AS recipient_email
                    FROM lms_live_sessions ls
                    JOIN lms_courses c ON c.id = ls.course_id
                    JOIN student_enrollments se ON se.section_id = c.section_id AND se.status = 'ACTIVE'
                    JOIN students s ON s.id = se.student_id
                    JOIN users u ON u.id = s.user_id
                    WHERE ls.status = 'SCHEDULED'
                      AND ls.scheduled_start > NOW()
                      AND ls.scheduled_start <= NOW() + MAKE_INTERVAL(mins => :mins)
                      AND u.email IS NOT NULL
                    LIMIT 200
                    """
                ),
                {"mins": max(5, int(live_window_minutes))},
            )
        ).mappings().all()

        for sess in upcoming_sessions:
            await enqueue_lms_event_notification(
                db,
                event_code="LIVE_CLASS_REMINDER",
                channel="EMAIL",
                recipient=sess["recipient_email"],
                locale=tenant.default_locale or "ar",
                variables={
                    "session_title": sess["title_ar"] if tenant.default_locale == "ar" else sess["title_en"],
                    "scheduled_start": sess["scheduled_start"].isoformat(),
                    "launch_url": sess["meeting_url"],
                },
            )
            live_queued += 1

        due_assignments = (
            await db.execute(
                text(
                    """
                    SELECT a.id::text AS id, a.title_ar, a.title_en, a.due_at,
                           u.email AS recipient_email
                    FROM lms_assignments a
                    JOIN lms_courses c ON c.id = a.course_id
                    JOIN student_enrollments se ON se.section_id = c.section_id AND se.status = 'ACTIVE'
                    JOIN students s ON s.id = se.student_id
                    JOIN users u ON u.id = s.user_id
                    LEFT JOIN lms_assignment_submissions sub
                      ON sub.assignment_id = a.id AND sub.student_id = s.id AND sub.status IN ('SUBMITTED', 'GRADED', 'RESUBMITTED')
                    WHERE a.is_published = TRUE
                      AND sub.id IS NULL
                      AND a.due_at > NOW()
                      AND a.due_at <= NOW() + MAKE_INTERVAL(hours => :hrs)
                      AND u.email IS NOT NULL
                    LIMIT 200
                    """
                ),
                {"hrs": max(1, int(assignment_due_hours))},
            )
        ).mappings().all()

        for asgn in due_assignments:
            await enqueue_lms_event_notification(
                db,
                event_code="ASSIGNMENT_DUE",
                channel="EMAIL",
                recipient=asgn["recipient_email"],
                locale=tenant.default_locale or "ar",
                variables={
                    "assignment_title": asgn["title_ar"] if tenant.default_locale == "ar" else asgn["title_en"],
                    "due_at": asgn["due_at"].isoformat(),
                },
            )
            assignment_queued += 1

        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "live_reminders_queued": live_queued,
        "assignment_due_queued": assignment_queued,
    }


@celery_app.task(name="app.worker.scan_and_enqueue_lms_reminders")
def scan_and_enqueue_lms_reminders(
    live_window_minutes: int = 30,
    assignment_due_hours: int = 24,
) -> dict[str, Any]:
    """Periodic task scanning upcoming live classes and due assignments across active tenants."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants()
        results: list[dict[str, Any]] = []
        for tenant in tenants:
            try:
                results.append(
                    await _scan_tenant_lms_reminders_async(
                        tenant,
                        live_window_minutes=live_window_minutes,
                        assignment_due_hours=assignment_due_hours,
                    )
                )
            except Exception as exc:
                logger.exception("[LMS REMINDERS] Failed tenant=%s: %s", tenant.slug, exc)
                results.append({"tenant_slug": tenant.slug, "error": str(exc)[:300]})
        return {"tenants_scanned": len(tenants), "results": results}

    return _run_async(_run())


# ------------------------------------------------------------------
# Signed Outbound Webhook Delivery Worker (HMAC-SHA256 + Backoff + DLQ)
# ------------------------------------------------------------------
async def _dispatch_tenant_webhooks_async(
    tenant: TenantContext,
    batch_size: int = 50,
) -> dict[str, Any]:
    from app.modules.communications.webhooks_and_chat_service import (
        canonical_webhook_body,
        classify_webhook_delivery_failure,
        validate_webhook_target_url,
    )

    session_maker = get_tenant_sessionmaker(tenant)
    delivered = 0
    retrying = 0
    dead_lettered = 0

    async with session_maker() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT d.id::text AS id, d.event_type, d.payload_json,
                           d.signature_header, d.timestamp_header, d.attempt_count,
                           s.target_url, s.max_retries
                    FROM webhook_deliveries d
                    JOIN webhook_subscriptions s ON s.id = d.subscription_id
                    WHERE d.status IN ('PENDING', 'RETRYING')
                      AND d.next_attempt_at <= NOW()
                      AND s.is_active = TRUE
                    ORDER BY d.next_attempt_at ASC, d.created_at ASC
                    LIMIT :lim
                    FOR UPDATE OF d SKIP LOCKED
                    """
                ),
                {"lim": max(1, min(200, batch_size))},
            )
        ).mappings().all()

        if not rows:
            return {
                "tenant_slug": tenant.slug,
                "processed": 0,
                "delivered": 0,
                "retrying": 0,
                "dead_lettered": 0,
            }

        async with httpx.AsyncClient(follow_redirects=False) as client:
            for item in rows:
                http_code: int | None = None
                try:
                    safe_url = validate_webhook_target_url(item["target_url"])
                    payload_obj = (
                        item["payload_json"]
                        if isinstance(item["payload_json"], dict)
                        else json.loads(item["payload_json"])
                    )
                    raw_body = canonical_webhook_body(payload_obj)
                    resp = await client.post(
                        safe_url,
                        content=raw_body.encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "X-SchoolERP-Event": str(item["event_type"]),
                            "X-SchoolERP-Delivery": str(item["id"]),
                            "X-SchoolERP-Timestamp": str(item["timestamp_header"]),
                            "X-SchoolERP-Signature": str(item["signature_header"]),
                        },
                        timeout=HTTP_TIMEOUT_SECONDS,
                    )
                    http_code = resp.status_code
                    resp.raise_for_status()
                    await db.execute(
                        text(
                            """
                            UPDATE webhook_deliveries
                            SET status = 'DELIVERED',
                                attempt_count = attempt_count + 1,
                                http_status = :code,
                                response_excerpt = :excerpt,
                                error_message = NULL,
                                delivered_at = NOW()
                            WHERE id = CAST(:did AS uuid)
                            """
                        ),
                        {
                            "did": item["id"],
                            "code": http_code,
                            "excerpt": (resp.text or "")[:500],
                        },
                    )
                    delivered += 1
                except Exception as exc:
                    outcome = classify_webhook_delivery_failure(
                        int(item["attempt_count"] or 0),
                        int(item["max_retries"] or 5),
                        str(exc),
                        http_status=http_code,
                    )
                    if outcome["dead_lettered"]:
                        await db.execute(
                            text(
                                """
                                UPDATE webhook_deliveries
                                SET status = 'DEAD_LETTER',
                                    attempt_count = :ac,
                                    http_status = :code,
                                    error_message = :err
                                WHERE id = CAST(:did AS uuid)
                                """
                            ),
                            {
                                "did": item["id"],
                                "ac": outcome["attempt_count"],
                                "code": http_code,
                                "err": outcome["error_message"],
                            },
                        )
                        dead_lettered += 1
                    else:
                        next_at = datetime.now(timezone.utc) + timedelta(
                            seconds=outcome["retry_delay_seconds"]
                        )
                        await db.execute(
                            text(
                                """
                                UPDATE webhook_deliveries
                                SET status = 'RETRYING',
                                    attempt_count = :ac,
                                    http_status = :code,
                                    error_message = :err,
                                    next_attempt_at = :next_at
                                WHERE id = CAST(:did AS uuid)
                                """
                            ),
                            {
                                "did": item["id"],
                                "ac": outcome["attempt_count"],
                                "code": http_code,
                                "err": outcome["error_message"],
                                "next_at": next_at,
                            },
                        )
                        retrying += 1

        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "processed": len(rows),
        "delivered": delivered,
        "retrying": retrying,
        "dead_lettered": dead_lettered,
    }


@celery_app.task(name="app.worker.dispatch_tenant_webhook_deliveries")
def dispatch_tenant_webhook_deliveries(tenant_slug: str, batch_size: int = 50) -> dict[str, Any]:
    """Dispatches pending/retrying signed webhooks for a single tenant."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "processed": 0, "error": "Tenant not found or inactive."}
        return await _dispatch_tenant_webhooks_async(tenants[0], batch_size=batch_size)

    return _run_async(_run())


@celery_app.task(name="app.worker.dispatch_all_tenants_webhook_deliveries")
def dispatch_all_tenants_webhook_deliveries(batch_size: int = 50) -> dict[str, Any]:
    """Periodic task dispatching signed outbound webhooks across all active tenants."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants()
        results: list[dict[str, Any]] = []
        for tenant in tenants:
            try:
                results.append(await _dispatch_tenant_webhooks_async(tenant, batch_size=batch_size))
            except Exception as exc:
                logger.exception("[WEBHOOK WORKER] Failed tenant=%s: %s", tenant.slug, exc)
                results.append({"tenant_slug": tenant.slug, "error": str(exc)[:300]})
        return {"tenants_scanned": len(tenants), "results": results}

    return _run_async(_run())


# ------------------------------------------------------------------
# Approval Engine SLA Monitoring, Auto-Escalation & Bilingual Alerts (Phase E8.2)
# ------------------------------------------------------------------
async def _monitor_tenant_approval_slas_async(
    tenant: TenantContext,
    warning_window_hours: int = 4,
) -> dict[str, Any]:
    """Scans approaching & breached `due_at` deadlines on active `approval_instances`.

    - Breached deadlines auto-escalate to `escalation_role_code` (recording an immutable
      `audit_logs` entry) and enqueue bilingual `APPROVAL_SLA_BREACH` notifications into
      `notification_outbox` and signed HMAC-SHA256 `webhook_deliveries`.
    - Approaching deadlines enqueue bilingual `APPROVAL_REQUIRED` reminders.
    """
    from app.modules.approvals.sla_and_notifications import (
        enqueue_approval_event_db,
        evaluate_approval_sla_state,
    )

    session_maker = get_tenant_sessionmaker(tenant)
    now_utc = datetime.now(timezone.utc)
    fallback_role = (
        "MINISTRY_AUDITOR"
        if (tenant.institution_sector or "").strip().upper() == "PUBLIC"
        else "PRINCIPAL"
    )
    escalated_count = 0
    approaching_count = 0
    outbox_queued = 0
    webhooks_queued = 0

    async with session_maker() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT i.id::text AS id, i.workflow_id::text AS workflow_id,
                           i.entity_type, i.entity_id, i.campus_id::text AS campus_id,
                           i.status, i.current_step_order, i.resubmission_count, i.due_at,
                           s.id::text AS step_id, s.target_role_code,
                           s.escalation_role_code, s.sla_hours
                    FROM approval_instances i
                    JOIN approval_workflow_steps s
                      ON s.workflow_id = i.workflow_id AND s.step_order = i.current_step_order
                    WHERE i.status IN ('PENDING', 'IN_REVIEW')
                      AND i.due_at IS NOT NULL
                      AND i.due_at <= NOW() + MAKE_INTERVAL(hours => :warn_hrs)
                    ORDER BY i.due_at ASC
                    LIMIT 200
                    FOR UPDATE OF i SKIP LOCKED
                    """
                ),
                {"warn_hrs": max(1, int(warning_window_hours))},
            )
        ).mappings().all()

        for row in rows:
            sla_state = evaluate_approval_sla_state(
                row["due_at"],
                now=now_utc,
                warning_window_hours=warning_window_hours,
            )
            due_iso = row["due_at"].isoformat() if row["due_at"] else None

            if sla_state == "BREACHED":
                esc_role = (row["escalation_role_code"] or fallback_role).strip().upper()
                next_due = now_utc + timedelta(hours=max(1, int(row["sla_hours"] or 24)))

                # Record escalated reviewer assignment & extend next SLA window to prevent infinite storm
                await db.execute(
                    text(
                        """
                        INSERT INTO approval_step_tasks (
                            instance_id, step_id, step_order, cycle_number,
                            assigned_role_code, decision, remarks_en, remarks_ar, due_at
                        )
                        VALUES (
                            CAST(:iid AS uuid), CAST(:sid AS uuid), :step_order, :cycle_no,
                            :esc_role, 'PENDING',
                            'Auto-escalated due to SLA deadline breach.',
                            'تم التصعيد تلقائياً بسبب تجاوز المهلة الزمنية للاعتماد.',
                            :next_due
                        )
                        """
                    ),
                    {
                        "iid": row["id"],
                        "sid": row["step_id"],
                        "step_order": int(row["current_step_order"]),
                        "cycle_no": int(row["resubmission_count"] or 0) + 1,
                        "esc_role": esc_role,
                        "next_due": next_due,
                    },
                )
                await db.execute(
                    text(
                        """
                        UPDATE approval_instances
                        SET due_at = :next_due, updated_at = NOW()
                        WHERE id = CAST(:iid AS uuid)
                        """
                    ),
                    {"iid": row["id"], "next_due": next_due},
                )
                # Append immutable escalation audit log entry
                await db.execute(
                    text(
                        """
                        INSERT INTO audit_logs (action, entity_table, entity_id, old_values, new_values)
                        VALUES (
                            'ESCALATE',
                            'approval_instances',
                            CAST(:iid AS uuid),
                            CAST(:old_vals AS jsonb),
                            CAST(:new_vals AS jsonb)
                        )
                        """
                    ),
                    {
                        "iid": row["id"],
                        "old_vals": json.dumps(
                            {
                                "assigned_role_code": row["target_role_code"],
                                "due_at": due_iso,
                            }
                        ),
                        "new_vals": json.dumps(
                            {
                                "escalated_to_role": esc_role,
                                "step_order": int(row["current_step_order"]),
                                "next_due_at": next_due.isoformat(),
                            }
                        ),
                    },
                )

                enq = await enqueue_approval_event_db(
                    db,
                    tenant_slug=tenant.slug,
                    event_type="APPROVAL_SLA_BREACH",
                    entity_type=str(row["entity_type"]),
                    entity_id=str(row["entity_id"]),
                    instance_id=row["id"],
                    step_order=int(row["current_step_order"]),
                    campus_id=row["campus_id"],
                    escalated_to_role=esc_role,
                    due_at_iso=due_iso,
                )
                escalated_count += 1
                outbox_queued += enq["outbox_queued"]
                webhooks_queued += enq["webhooks_queued"]

            elif sla_state == "APPROACHING_DUE":
                enq = await enqueue_approval_event_db(
                    db,
                    tenant_slug=tenant.slug,
                    event_type="APPROVAL_REQUIRED",
                    entity_type=str(row["entity_type"]),
                    entity_id=str(row["entity_id"]),
                    instance_id=row["id"],
                    step_order=int(row["current_step_order"]),
                    campus_id=row["campus_id"],
                    target_role=row["target_role_code"],
                    due_at_iso=due_iso,
                )
                approaching_count += 1
                outbox_queued += enq["outbox_queued"]
                webhooks_queued += enq["webhooks_queued"]

        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "escalated": escalated_count,
        "approaching": approaching_count,
        "outbox_queued": outbox_queued,
        "webhooks_queued": webhooks_queued,
    }


@celery_app.task(name="app.worker.monitor_tenant_approval_slas")
def monitor_tenant_approval_slas(
    tenant_slug: str,
    warning_window_hours: int = 4,
) -> dict[str, Any]:
    """Monitors and escalates breached approval SLAs for a single tenant."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "escalated": 0, "error": "Tenant not found or inactive."}
        return await _monitor_tenant_approval_slas_async(
            tenants[0],
            warning_window_hours=warning_window_hours,
        )

    return _run_async(_run())


@celery_app.task(name="app.worker.monitor_and_escalate_approval_slas")
def monitor_and_escalate_approval_slas(warning_window_hours: int = 4) -> dict[str, Any]:
    """Periodic Celery Beat task scanning approval SLAs and escalating breaches across active tenants."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants()
        results: list[dict[str, Any]] = []
        for tenant in tenants:
            try:
                results.append(
                    await _monitor_tenant_approval_slas_async(
                        tenant,
                        warning_window_hours=warning_window_hours,
                    )
                )
            except Exception as exc:
                logger.exception("[APPROVAL SLA WORKER] Failed tenant=%s: %s", tenant.slug, exc)
                results.append({"tenant_slug": tenant.slug, "error": str(exc)[:300]})
        return {"tenants_scanned": len(tenants), "results": results}

    return _run_async(_run())


# ------------------------------------------------------------------
# Daily SaaS Usage Metering, Renewal Invoicing & Automated Dunning (Phase E10.1)
# ------------------------------------------------------------------
from app.modules.billing.service import evaluate_tenant_metering_and_dunning_cycle  # noqa: E402


async def _meter_and_dun_tenant_async(
    tenant: TenantContext,
    *,
    past_due_grace_days: int = 7,
    read_only_grace_days: int = 7,
) -> dict[str, Any]:
    """Snapshots active student/teacher counts per tenant DB, issues renewals, and advances dunning."""
    from app.core.billing_gate import invalidate_billing_entitlements_cache
    from app.modules.billing.service import DEFAULT_PLATFORM_VAT_NO

    now_utc = datetime.now(timezone.utc)

    # 1. Load subscription, plan, coupon, and any unpaid overdue invoice from Control Plane
    async with ControlSessionLocal() as ctrl_db:
        sub_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT t.name_en AS tenant_name_en, t.name_ar AS tenant_name_ar,
                           ts.id::text AS sub_id, ts.status, ts.current_period_start,
                           ts.current_period_end, ts.grace_ends_at, ts.auto_renew,
                           ts.coupon_id::text AS coupon_id,
                           COALESCE(ts.custom_overrides_json, '{}'::jsonb) AS custom_overrides_json,
                           p.id::text AS plan_id, p.code AS plan_code,
                           p.name_en AS plan_name_en, p.name_ar AS plan_name_ar,
                           p.billing_cycle, p.currency_code, p.base_price,
                           p.price_per_student, p.price_per_teacher,
                           p.included_students, p.included_teachers, p.allow_overage_billing
                    FROM tenants t
                    JOIN tenant_subscriptions ts ON ts.tenant_id = t.id
                    JOIN saas_plans p ON p.id = ts.plan_id
                    WHERE t.id = CAST(:tid AS uuid)
                      AND ts.status <> 'CANCELLED'
                    ORDER BY ts.updated_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()

        if not sub_row:
            return {"tenant_slug": tenant.slug, "skipped": True, "reason": "no_subscription"}

        coupon_row = None
        if sub_row["coupon_id"]:
            c_rec = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, discount_type, discount_value,
                               max_redemptions, redemptions_count, valid_until, is_active
                        FROM saas_coupons
                        WHERE id = CAST(:cid AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"cid": sub_row["coupon_id"]},
                )
            ).mappings().first()
            if c_rec:
                coupon_row = dict(c_rec)

        unpaid_inv = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, invoice_number, currency_code,
                           (total_amount - amount_paid) AS amount_due, due_date
                    FROM saas_invoices
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND status IN ('ISSUED', 'PARTIALLY_PAID', 'OVERDUE')
                    ORDER BY due_date ASC
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()

    # 2. Query isolated Tenant DB for metered counts (PgBouncer statement_cache_size=0)
    session_maker = get_tenant_sessionmaker(tenant)
    period_start = sub_row["current_period_start"] or now_utc.replace(day=1)
    admin_recipients: list[str] = []
    async with session_maker() as tdb:
        active_students = int(
            (await tdb.execute(text("SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'"))).scalar_one()
            or 0
        )
        active_teachers = int(
            (await tdb.execute(text("SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE"))).scalar_one()
            or 0
        )
        storage_mb = float(
            (
                await tdb.execute(
                    text("SELECT COALESCE(SUM(size_bytes), 0) / (1024.0 * 1024.0) FROM media_assets")
                )
            ).scalar_one()
            or 0.0
        )
        try:
            ai_tokens = int(
                (
                    await tdb.execute(
                        text(
                            """
                            SELECT COALESCE(SUM(tokens_in + tokens_out), 0)
                            FROM ai_audit_events
                            WHERE created_at >= :pstart
                            """
                        ),
                        {"pstart": period_start},
                    )
                ).scalar_one()
                or 0
            )
        except Exception:
            ai_tokens = 0

        admin_rows = (
            await tdb.execute(
                text(
                    """
                    SELECT DISTINCT u.email
                    FROM users u
                    JOIN user_role_assignments ura ON ura.user_id = u.id
                    JOIN roles r ON r.id = ura.role_id
                    WHERE u.is_active = TRUE
                      AND u.email IS NOT NULL
                      AND r.code IN ('SUPER_ADMIN', 'PRINCIPAL', 'ACCOUNTANT')
                    LIMIT 5
                    """
                )
            )
        ).scalars().all()
        admin_recipients = [str(e).strip() for e in admin_rows if e and str(e).strip()]

    if not admin_recipients and isinstance(tenant.branding_config, dict):
        support_email = tenant.branding_config.get("support_email")
        if support_email:
            admin_recipients.append(str(support_email).strip())

    # 3. Compute metering snapshot, renewal invoice & dunning state transition
    cycle = evaluate_tenant_metering_and_dunning_cycle(
        tenant_name_en=sub_row["tenant_name_en"],
        tenant_name_ar=sub_row["tenant_name_ar"],
        plan={
            "code": sub_row["plan_code"],
            "name_en": sub_row["plan_name_en"],
            "name_ar": sub_row["plan_name_ar"],
            "billing_cycle": sub_row["billing_cycle"],
            "currency_code": sub_row["currency_code"],
            "base_price": sub_row["base_price"],
            "price_per_student": sub_row["price_per_student"],
            "price_per_teacher": sub_row["price_per_teacher"],
            "included_students": sub_row["included_students"],
            "included_teachers": sub_row["included_teachers"],
            "allow_overage_billing": sub_row["allow_overage_billing"],
        },
        subscription={
            "id": sub_row["sub_id"],
            "status": sub_row["status"],
            "current_period_start": sub_row["current_period_start"],
            "current_period_end": sub_row["current_period_end"],
            "grace_ends_at": sub_row["grace_ends_at"],
            "auto_renew": sub_row["auto_renew"],
            "custom_overrides_json": sub_row["custom_overrides_json"],
        },
        usage_counts={
            "active_students_count": active_students,
            "active_teachers_count": active_teachers,
            "storage_used_mb": storage_mb,
            "ai_tokens_used": ai_tokens,
        },
        unpaid_overdue_invoice=dict(unpaid_inv) if unpaid_inv else None,
        coupon=coupon_row,
        now=now_utc,
        past_due_grace_days=past_due_grace_days,
        read_only_grace_days=read_only_grace_days,
    )

    snap = cycle["usage_snapshot"]
    renewal = cycle["renewal_invoice"]
    dunning = cycle["dunning"]

    # 4. Persist snapshot, renewal invoice, and dunning state transition in Control Plane
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_usage_snapshots (
                    tenant_id, subscription_id, snapshot_date,
                    active_students_count, active_teachers_count,
                    storage_used_mb, ai_tokens_used,
                    billable_overage_students, billable_overage_teachers,
                    calculated_overage_amount, currency_code
                )
                VALUES (
                    CAST(:tid AS uuid), CAST(:sid AS uuid), :sdate,
                    :stu, :tch, :storage_mb, :ai_tok,
                    :ov_stu, :ov_tch, :ov_amt, :cur
                )
                ON CONFLICT (tenant_id, snapshot_date)
                DO UPDATE SET
                    active_students_count = EXCLUDED.active_students_count,
                    active_teachers_count = EXCLUDED.active_teachers_count,
                    storage_used_mb = EXCLUDED.storage_used_mb,
                    ai_tokens_used = EXCLUDED.ai_tokens_used,
                    billable_overage_students = EXCLUDED.billable_overage_students,
                    billable_overage_teachers = EXCLUDED.billable_overage_teachers,
                    calculated_overage_amount = EXCLUDED.calculated_overage_amount
                """
            ),
            {
                "tid": tenant.tenant_id,
                "sid": sub_row["sub_id"],
                "sdate": now_utc.date(),
                "stu": snap["active_students_count"],
                "tch": snap["active_teachers_count"],
                "storage_mb": snap["storage_used_mb"],
                "ai_tok": snap["ai_tokens_used"],
                "ov_stu": snap["billable_overage_students"],
                "ov_tch": snap["billable_overage_teachers"],
                "ov_amt": snap["calculated_overage_amount"],
                "cur": snap["currency_code"],
            },
        )

        if renewal is not None:
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO saas_invoices (
                        invoice_number, tenant_id, subscription_id, plan_id, coupon_id,
                        invoice_type, status, currency_code,
                        billing_period_start, billing_period_end, due_date,
                        subtotal_amount, discount_amount, tax_rate_percent, vat_amount, total_amount,
                        line_items_json, seller_vat_number, qr_verification_digest, qr_payload_base64
                    )
                    VALUES (
                        :inv_no, CAST(:tid AS uuid), CAST(:sid AS uuid), CAST(:pid AS uuid), CAST(:cid AS uuid),
                        'RENEWAL', 'ISSUED', :cur,
                        :p_start, :p_end, :due_date,
                        :sub, :disc, :tax_rate, :vat, :tot,
                        CAST(:items AS jsonb), :seller_vat, :qr_digest, :qr_b64
                    )
                    """
                ),
                {
                    "inv_no": renewal["invoice_number"],
                    "tid": tenant.tenant_id,
                    "sid": sub_row["sub_id"],
                    "pid": sub_row["plan_id"],
                    "cid": sub_row["coupon_id"],
                    "cur": renewal["currency_code"],
                    "p_start": renewal["billing_period_start"],
                    "p_end": renewal["billing_period_end"],
                    "due_date": renewal["due_date"],
                    "sub": renewal["subtotal_amount"],
                    "disc": renewal["discount_amount"],
                    "tax_rate": renewal["tax_rate_percent"],
                    "vat": renewal["vat_amount"],
                    "tot": renewal["total_amount"],
                    "items": json.dumps(renewal["line_items_json"]),
                    "seller_vat": DEFAULT_PLATFORM_VAT_NO,
                    "qr_digest": renewal["qr_verification_digest"],
                    "qr_b64": renewal["qr_payload_base64"],
                },
            )

        if dunning["changed"]:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_subscriptions
                    SET status = :new_st,
                        billing_status = CASE
                            WHEN :new_st IN ('PAST_DUE', 'READ_ONLY_GRACE') THEN 'PAST_DUE'
                            WHEN :new_st = 'SUSPENDED' THEN 'EXPIRED'
                            ELSE :new_st
                        END,
                        grace_ends_at = :grace_ends_at,
                        last_dunning_stage = :stage,
                        last_dunning_at = NOW(),
                        updated_at = NOW()
                    WHERE id = CAST(:sid AS uuid)
                    """
                ),
                {
                    "new_st": dunning["new_status"],
                    "grace_ends_at": dunning["grace_ends_at"],
                    "stage": dunning["dunning_stage"],
                    "sid": sub_row["sub_id"],
                },
            )
            if unpaid_inv:
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE saas_invoices
                        SET status = 'OVERDUE', updated_at = NOW()
                        WHERE id = CAST(:iid AS uuid) AND status = 'ISSUED'
                        """
                    ),
                    {"iid": unpaid_inv["id"]},
                )
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_audit_logs (
                        actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                    )
                    VALUES (
                        'celery_billing_worker', CAST(:tid AS uuid), 'SUBSCRIPTION_DUNNING_TRANSITION',
                        'tenant_subscriptions', :sid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb)
                    )
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "sid": sub_row["sub_id"],
                    "old_vals": json.dumps({"status": dunning["previous_status"]}),
                    "new_vals": json.dumps(
                        {
                            "status": dunning["new_status"],
                            "grace_ends_at": dunning["grace_ends_at"].isoformat()
                            if dunning["grace_ends_at"]
                            else None,
                        }
                    ),
                },
            )
        await ctrl_db.commit()

    if dunning["changed"]:
        await invalidate_billing_entitlements_cache(
            tenant.tenant_id,
            slug=tenant.slug,
            custom_domain=tenant.custom_domain,
        )

    # 5. Enqueue bilingual dunning reminders into the tenant's isolated `notification_outbox`
    outbox_queued = 0
    if cycle["outbox_notifications"] and admin_recipients:
        async with session_maker() as tdb:
            for notif in cycle["outbox_notifications"]:
                for recipient in admin_recipients:
                    await tdb.execute(
                        text(
                            """
                            INSERT INTO notification_outbox (
                                channel, recipient, subject, body, status, scheduled_at
                            )
                            VALUES (:channel, :recipient, :subject, :body, 'QUEUED', NOW())
                            """
                        ),
                        {
                            "channel": notif["channel"],
                            "recipient": recipient,
                            "subject": notif["subject"],
                            "body": notif["body"],
                        },
                    )
                    outbox_queued += 1
            await tdb.commit()

    return {
        "tenant_slug": tenant.slug,
        "active_students_count": snap["active_students_count"],
        "active_teachers_count": snap["active_teachers_count"],
        "calculated_overage_amount": float(snap["calculated_overage_amount"]),
        "renewal_invoice_number": renewal["invoice_number"] if renewal else None,
        "dunning_changed": dunning["changed"],
        "new_subscription_status": dunning["new_status"],
        "outbox_queued": outbox_queued,
    }


@celery_app.task(name="app.worker.run_tenant_saas_metering_and_dunning")
def run_tenant_saas_metering_and_dunning(
    tenant_slug: str,
    past_due_grace_days: int = 7,
    read_only_grace_days: int = 7,
) -> dict[str, Any]:
    """Runs daily SaaS usage metering, renewal invoicing, and dunning for a single tenant."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants(slug_filter=tenant_slug)
        if not tenants:
            return {"tenant_slug": tenant_slug, "skipped": True, "error": "Tenant not found or inactive."}
        return await _meter_and_dun_tenant_async(
            tenants[0],
            past_due_grace_days=past_due_grace_days,
            read_only_grace_days=read_only_grace_days,
        )

    return _run_async(_run())


@celery_app.task(name="app.worker.run_daily_saas_metering_and_dunning")
def run_daily_saas_metering_and_dunning(
    past_due_grace_days: int = 7,
    read_only_grace_days: int = 7,
) -> dict[str, Any]:
    """Periodic Celery Beat task snapshotting usage, issuing renewal invoices, and advancing dunning."""
    async def _run() -> dict[str, Any]:
        tenants = await _load_active_tenants()
        results: list[dict[str, Any]] = []
        for tenant in tenants:
            try:
                results.append(
                    await _meter_and_dun_tenant_async(
                        tenant,
                        past_due_grace_days=past_due_grace_days,
                        read_only_grace_days=read_only_grace_days,
                    )
                )
            except Exception as exc:
                logger.exception("[SAAS BILLING WORKER] Failed tenant=%s: %s", tenant.slug, exc)
                results.append({"tenant_slug": tenant.slug, "error": str(exc)[:300]})
        return {"tenants_scanned": len(tenants), "results": results}

    return _run_async(_run())


# ------------------------------------------------------------------
# Async Public Tenant Self-Registration Provisioning Pipeline (Phase E10.2)
# ------------------------------------------------------------------
from app.modules.onboarding.service import (  # noqa: E402
    provision_self_registered_tenant_async as _provision_self_registered_tenant_async,
)
# ------------------------------------------------------------------
# Async Public Tenant Self-Registration Provisioning Pipeline (Phase E10.2)
# ------------------------------------------------------------------
async def _update_registration_progress(
    registration_token: str,
    *,
    status_val: str,
    progress_percent: int,
    current_step: str,
    tenant_id: str | None = None,
    subscription_status: str | None = None,
    live_url: str | None = None,
    dns_instructions: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenant_registrations
                SET status = :st,
                    progress_percent = :pct,
                    current_step = :step,
                    tenant_id = COALESCE(CAST(:tid AS uuid), tenant_id),
                    subscription_status = COALESCE(:sub_st, subscription_status),
                    live_url = COALESCE(:live_url, live_url),
                    dns_instructions_json = COALESCE(CAST(:dns_json AS jsonb), dns_instructions_json),
                    error_message = :err,
                    updated_at = NOW()
                WHERE registration_token = :token
                """
            ),
            {
                "st": status_val,
                "pct": max(0, min(100, int(progress_percent))),
                "step": current_step,
                "tid": tenant_id,
                "sub_st": subscription_status,
                "live_url": live_url,
                "dns_json": json.dumps(dns_instructions) if dns_instructions is not None else None,
                "err": error_message[:500] if error_message else None,
                "token": registration_token,
            },
        )
        await ctrl_db.commit()


@celery_app.task(name="app.worker.provision_self_registered_tenant")
def provision_self_registered_tenant(registration_token: str) -> dict[str, Any]:
    """Async Celery provisioning task for verified public self-registered school tenants."""
    return _run_async(_provision_self_registered_tenant_async(registration_token))




async def _seed_initial_school_super_admin(
    *,
    tenant_db_url: str,
    ssl_mode: str,
    admin_email: str,
    admin_phone: str | None,
    admin_full_name_en: str,
    admin_full_name_ar: str,
    admin_password_hash: str,
    default_locale: str,
) -> str:
    """Creates the initial school SUPER_ADMIN account inside the newly seeded tenant DB."""
    from sqlalchemy.ext.asyncio import create_async_engine

    connect_args: dict[str, Any] = {"statement_cache_size": 0, "prepared_statement_cache_size": 0}
    if ssl_mode in {"require", "verify-ca", "verify-full"}:
        connect_args["ssl"] = "require"

    engine = create_async_engine(tenant_db_url, connect_args=connect_args)
    try:
        async with engine.begin() as conn:
            username_base = re.sub(r"[^a-z0-9._-]", "", admin_email.split("@")[0].lower()) or "admin"
            username = username_base[:64]

            user_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, phone, password_hash,
                            full_name_en, full_name_ar, preferred_locale, is_active
                        )
                        VALUES (
                            :username, :email, :phone, :pwd_hash,
                            :name_en, :name_ar, :locale, TRUE
                        )
                        ON CONFLICT (email) DO UPDATE
                        SET full_name_en = EXCLUDED.full_name_en,
                            full_name_ar = EXCLUDED.full_name_ar,
                            is_active = TRUE
                        RETURNING id::text
                        """
                    ),
                    {
                        "username": username,
                        "email": admin_email,
                        "phone": admin_phone,
                        "pwd_hash": admin_password_hash,
                        "name_en": admin_full_name_en,
                        "name_ar": admin_full_name_ar,
                        "locale": default_locale,
                    },
                )
            ).scalar_one()

            role_id = (
                await conn.execute(text("SELECT id FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))
            ).scalar_one()

            existing_assign = (
                await conn.execute(
                    text(
                        """
                        SELECT 1 FROM user_role_assignments
                        WHERE user_id = CAST(:uid AS uuid)
                          AND role_id = :rid
                          AND campus_id IS NULL
                        LIMIT 1
                        """
                    ),
                    {"uid": user_id, "rid": role_id},
                )
            ).first()
            if not existing_assign:
                await conn.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:uid AS uuid), :rid, NULL)
                        """
                    ),
                    {"uid": user_id, "rid": role_id},
                )
        return str(user_id)
    finally:
        await engine.dispose()


async def _provision_self_registered_tenant_async(
    registration_token: str,
    *,
    provision_db_fn: Any | None = None,
    migrate_tenant_fn: Any | None = None,
    seed_tenant_fn: Any | None = None,
    seed_admin_fn: Any | None = None,
) -> dict[str, Any]:
    """End-to-end async provisioning orchestrator for self-registered tenants (Phase E10.2).

    Steps:
      1. Validate verified registration row & plan/coupon in Control Plane.
      2. Provision isolated PostgreSQL DB (managed cluster OR verified external PostgreSQL).
      3. Register tenant in `erp_control_plane.tenants` (`PROVISIONING`).
      4. Run `alembic_tenant` single-head migrations (`0015_tenant_landing_motion`) and log in `tenant_migrations`.
      5. Seed initial campus, branding, Chart of Accounts, RBAC roles, default approval workflows,
         and initial school `SUPER_ADMIN` user + Control Plane `global_user_directory`.
      6. Initialize `TRIALING` or `ACTIVE` subscription via E10.1 billing service.
      7. Generate DNS verification instructions if `custom_domain` was supplied, activate tenant,
         invalidate Redis `tenant:meta:*` caches, and return live `{slug}.edu-ye.online` URL.
    """
    import secrets as _secrets
    from urllib.parse import quote_plus as _quote_plus

    import asyncpg as _asyncpg

    from app.core.billing_gate import invalidate_billing_entitlements_cache
    from app.core.tenancy import encrypt_secret, invalidate_tenant_cache
    from app.modules.onboarding.service import (
        LATEST_TENANT_SCHEMA_VERSION,
        build_custom_domain_dns_instructions,
        build_initial_subscription_spec,
        build_tenant_live_url,
        decrypt_external_db_config_bundle,
        generate_domain_verification_token,
        get_platform_base_domain,
        probe_external_postgres_readiness,
    )
    from manage import _direct_pg_target, _run_alembic_upgrade_head
    from seed_tenant import seed_tenant_database

    # 1. Load registration, selected SaaS plan, and optional coupon
    async with ControlSessionLocal() as ctrl_db:
        reg = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, registration_token, school_name_en, school_name_ar,
                           slug, institution_sector, institution_type, default_locale, currency_code,
                           admin_full_name_en, admin_full_name_ar, admin_email, admin_phone,
                           admin_password_hash, saas_plan_code, coupon_code,
                           db_hosting_mode, external_db_config_encrypted,
                           custom_domain, custom_domain_verification_token,
                           status, verified_at, tenant_id::text AS tenant_id, live_url,
                           dns_instructions_json
                    FROM tenant_registrations
                    WHERE registration_token = :token
                    LIMIT 1
                    """
                ),
                {"token": registration_token},
            )
        ).mappings().first()

        if not reg:
            return {"status": "NOT_FOUND", "registration_token": registration_token}

        if reg["status"] == "COMPLETED" and reg["tenant_id"]:
            return {
                "status": "COMPLETED",
                "registration_token": registration_token,
                "tenant_id": reg["tenant_id"],
                "slug": reg["slug"],
                "live_url": reg["live_url"] or build_tenant_live_url(reg["slug"]),
                "dns_instructions": reg["dns_instructions_json"],
            }

        if not reg["verified_at"] and reg["status"] == "PENDING_VERIFICATION":
            return {
                "status": "PENDING_VERIFICATION",
                "registration_token": registration_token,
                "error": "Registration email OTP has not been verified yet.",
            }

        plan_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                           base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days,
                           COALESCE(included_modules_json, '{}'::jsonb) AS included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope
                    FROM saas_plans
                    WHERE UPPER(code) = :code AND is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"code": str(reg["saas_plan_code"]).upper()},
            )
        ).mappings().first()

        if not plan_row:
            await _update_registration_progress(
                registration_token,
                status_val="FAILED",
                progress_percent=100,
                current_step="PLAN_LOOKUP_FAILED",
                error_message=f"Selected SaaS plan '{reg['saas_plan_code']}' is unavailable.",
            )
            return {"status": "FAILED", "error": "Selected SaaS plan unavailable."}

        coupon_row = None
        if reg["coupon_code"]:
            c_rec = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, discount_type, discount_value,
                               max_redemptions, redemptions_count, valid_until, is_active
                        FROM saas_coupons
                        WHERE UPPER(code) = :code
                        LIMIT 1
                        """
                    ),
                    {"code": str(reg["coupon_code"]).upper()},
                )
            ).mappings().first()
            if c_rec:
                coupon_row = dict(c_rec)

    slug = str(reg["slug"]).strip().lower()
    base_domain = get_platform_base_domain()
    live_url = build_tenant_live_url(slug, base_domain=base_domain)
    custom_domain = reg["custom_domain"]
    domain_verify_token = reg["custom_domain_verification_token"]
    dns_instructions = reg["dns_instructions_json"]
    if custom_domain:
        if not domain_verify_token:
            domain_verify_token = generate_domain_verification_token()
        if not dns_instructions:
            dns_instructions = build_custom_domain_dns_instructions(
                custom_domain=custom_domain,
                slug=slug,
                verification_token=domain_verify_token,
                base_domain=base_domain,
            )

    try:
        # 2. Provision isolated PostgreSQL DB (MANAGED_CLUSTER vs EXTERNAL_POSTGRES)
        await _update_registration_progress(
            registration_token,
            status_val="PROVISIONING_DB",
            progress_percent=35,
            current_step="PROVISIONING_ISOLATED_DATABASE",
        )

        db_ca_cert_encrypted: str | None = None
        pool_size = 10
        max_overflow = 10

        if reg["db_hosting_mode"] == "EXTERNAL_POSTGRES":
            ext_cfg = decrypt_external_db_config_bundle(reg["external_db_config_encrypted"])
            if provision_db_fn is not None:
                await provision_db_fn(mode="EXTERNAL_POSTGRES", config=ext_cfg)
            else:
                await probe_external_postgres_readiness(
                    db_host=ext_cfg["db_host"],
                    db_port=int(ext_cfg["db_port"]),
                    db_name=ext_cfg["db_name"],
                    db_user=ext_cfg["db_user"],
                    db_password=ext_cfg["db_password"],
                    db_ssl_mode=ext_cfg["db_ssl_mode"],
                    ca_cert_pem=ext_cfg.get("ca_cert_pem"),
                    pool_size=int(ext_cfg.get("pool_size", 10)),
                    max_overflow=int(ext_cfg.get("max_overflow", 10)),
                    statement_cache_size=0,
                )
            db_provisioning_mode = "EXTERNAL_DEDICATED"
            db_host = ext_cfg["db_host"]
            db_port = int(ext_cfg["db_port"])
            db_name = ext_cfg["db_name"]
            db_user = ext_cfg["db_user"]
            db_password = ext_cfg["db_password"]
            db_ssl_mode = ext_cfg["db_ssl_mode"]
            pool_size = int(ext_cfg.get("pool_size", 10))
            max_overflow = int(ext_cfg.get("max_overflow", 10))
            if ext_cfg.get("ca_cert_pem"):
                db_ca_cert_encrypted = encrypt_secret(ext_cfg["ca_cert_pem"])
        else:
            safe_ident = slug.replace("-", "_")
            db_provisioning_mode = "MANAGED_CLUSTER"
            db_name = f"tenant_{safe_ident}"[:63]
            db_user = f"usr_{safe_ident}"[:63]
            db_password = _secrets.token_urlsafe(24)
            db_host = "pgbouncer"
            db_port = 6432
            db_ssl_mode = "prefer"

            if provision_db_fn is not None:
                await provision_db_fn(
                    mode="MANAGED_CLUSTER",
                    config={"db_name": db_name, "db_user": db_user, "db_password": db_password},
                )
            else:
                admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
                admin_conn = await _asyncpg.connect(
                    host=admin_parsed.hostname or "postgres",
                    port=admin_parsed.port or 5432,
                    database=(admin_parsed.path or "/postgres").lstrip("/") or "postgres",
                    user=admin_parsed.username or "erp_admin",
                    password=admin_parsed.password or "",
                    timeout=15.0,
                )
                try:
                    role_exists = await admin_conn.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = $1)", db_user
                    )
                    if not role_exists:
                        escaped_pwd = db_password.replace("'", "''")
                        await admin_conn.execute(
                            f"CREATE ROLE {db_user} WITH LOGIN PASSWORD '{escaped_pwd}'"
                        )
                    db_exists = await admin_conn.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname = $1)", db_name
                    )
                    if not db_exists:
                        await admin_conn.execute(f"CREATE DATABASE {db_name} OWNER {db_user}")
                finally:
                    await admin_conn.close()

        db_password_encrypted = encrypt_secret(db_password)
        plan_modules = dict(plan_row["included_modules_json"] or {})
        plan_modules["public_school_mode"] = reg["institution_sector"] == "PUBLIC"

        # 3. Create Control-Plane Tenant Record
        async with ControlSessionLocal() as ctrl_db:
            tenant_id = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, custom_domain, custom_domain_verification_token,
                            custom_domain_cname_target, custom_domain_status,
                            custom_domain_verified, custom_domain_tls_status,
                            name_en, name_ar, institution_type, institution_sector,
                            deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, db_ca_cert_encrypted, db_pool_size, db_max_overflow,
                            db_statement_cache_size, status, enabled_modules,
                            default_locale, currency_code, hide_platform_branding,
                            storage_quota_mb
                        )
                        VALUES (
                            :slug, :custom_domain, :dom_token,
                            :cname_target, :dom_status,
                            FALSE, :tls_status,
                            :name_en, :name_ar, :inst_type, :sector,
                            'CLOUD', :db_mode,
                            :db_host, :db_port, :db_name, :db_user, :db_pwd_enc,
                            :db_ssl, :db_ca_enc, :pool_size, :max_overflow,
                            0, 'PROVISIONING', CAST(:enabled_modules AS jsonb),
                            :locale, :currency, :hide_branding, :storage_quota
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": slug,
                        "custom_domain": custom_domain,
                        "dom_token": domain_verify_token,
                        "cname_target": f"{slug}.{base_domain}" if custom_domain else None,
                        "dom_status": "PENDING_DNS" if custom_domain else "NOT_CONFIGURED",
                        "tls_status": "PENDING" if custom_domain else "NOT_CONFIGURED",
                        "name_en": reg["school_name_en"],
                        "name_ar": reg["school_name_ar"],
                        "inst_type": reg["institution_type"],
                        "sector": reg["institution_sector"],
                        "db_mode": db_provisioning_mode,
                        "db_host": db_host,
                        "db_port": db_port,
                        "db_name": db_name,
                        "db_user": db_user,
                        "db_pwd_enc": db_password_encrypted,
                        "db_ssl": db_ssl_mode,
                        "db_ca_enc": db_ca_cert_encrypted,
                        "pool_size": pool_size,
                        "max_overflow": max_overflow,
                        "enabled_modules": json.dumps(plan_modules),
                        "locale": reg["default_locale"],
                        "currency": reg["currency_code"],
                        "hide_branding": bool(plan_row["hide_platform_branding"]),
                        "storage_quota": int(plan_row["storage_quota_mb"] or 5120),
                    },
                )
            ).scalar_one()
            await ctrl_db.commit()

        # 4. Run `alembic_tenant` to single head (`0015_tenant_landing_motion`)
        await _update_registration_progress(
            registration_token,
            status_val="MIGRATING_SCHEMA",
            progress_percent=55,
            current_step="RUNNING_ALEMBIC_TENANT_HEAD",
            tenant_id=tenant_id,
        )

        direct_host, direct_port = _direct_pg_target(db_host, db_port)
        direct_tenant_url = (
            f"postgresql+asyncpg://{_quote_plus(db_user)}:{_quote_plus(db_password)}"
            f"@{direct_host}:{direct_port}/{db_name}"
        )

        mig_started = asyncio.get_running_loop().time()
        if migrate_tenant_fn is not None:
            applied_rev = await migrate_tenant_fn(direct_tenant_url, db_ssl_mode)
        else:
            proc = await asyncio.to_thread(_run_alembic_upgrade_head, direct_tenant_url, db_ssl_mode)
            if proc.returncode != 0:
                err_txt = (proc.stderr or proc.stdout or "Alembic tenant upgrade failed").strip()
                raise RuntimeError(f"Tenant schema migration failed: {err_txt[:300]}")
            applied_rev = LATEST_TENANT_SCHEMA_VERSION
        mig_duration_ms = max(1, int((asyncio.get_running_loop().time() - mig_started) * 1000))

        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_migrations (
                        tenant_id, from_revision, to_revision, status, duration_ms, finished_at
                    )
                    VALUES (CAST(:tid AS uuid), NULL, :to_rev, 'SUCCEEDED', :dur, NOW())
                    """
                ),
                {"tid": tenant_id, "to_rev": applied_rev, "dur": mig_duration_ms},
            )
            await ctrl_db.execute(
                text("UPDATE tenants SET schema_version = :rev, updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                {"rev": applied_rev, "tid": tenant_id},
            )
            await ctrl_db.commit()

        # 5. Seed initial campus, RBAC roles, default approval workflows & initial SUPER_ADMIN
        await _update_registration_progress(
            registration_token,
            status_val="SEEDING_TENANT",
            progress_percent=72,
            current_step="SEEDING_CAMPUS_ADMIN_RBAC_WORKFLOWS",
            tenant_id=tenant_id,
        )

        if seed_tenant_fn is not None:
            await seed_tenant_fn(
                tenant_db_url=direct_tenant_url,
                institution_sector=reg["institution_sector"],
                institution_type=reg["institution_type"],
                name_en=reg["school_name_en"],
                name_ar=reg["school_name_ar"],
                tenant_slug=slug,
            )
        else:
            await seed_tenant_database(
                tenant_db_url=direct_tenant_url,
                institution_sector=reg["institution_sector"],
                institution_type=reg["institution_type"],
                name_en=reg["school_name_en"],
                name_ar=reg["school_name_ar"],
                tenant_slug=slug,
            )

        admin_seeder = seed_admin_fn or _seed_initial_school_super_admin
        await admin_seeder(
            tenant_db_url=direct_tenant_url,
            ssl_mode=db_ssl_mode,
            admin_email=reg["admin_email"],
            admin_phone=reg["admin_phone"],
            admin_full_name_en=reg["admin_full_name_en"],
            admin_full_name_ar=reg["admin_full_name_ar"],
            admin_password_hash=reg["admin_password_hash"],
            default_locale=reg["default_locale"],
        )

        # 6. Initialize E10.1 SaaS Subscription (`TRIALING` or `ACTIVE`) & Global Directory
        await _update_registration_progress(
            registration_token,
            status_val="INITIALIZING_BILLING",
            progress_percent=88,
            current_step="INITIALIZING_SAAS_SUBSCRIPTION",
            tenant_id=tenant_id,
        )

        sub_spec = build_initial_subscription_spec(
            plan=dict(plan_row),
            coupon=coupon_row,
        )
        async with ControlSessionLocal() as ctrl_db:
            sub_id = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenant_subscriptions (
                            tenant_id, plan_id, plan_code, max_students, max_campuses,
                            custom_domain_allowed, external_db_allowed, white_label_allowed,
                            valid_until, billing_status, status,
                            current_period_start, current_period_end,
                            auto_renew, coupon_id, custom_overrides_json
                        )
                        VALUES (
                            CAST(:tid AS uuid), CAST(:pid AS uuid), :pcode, :max_stu, 5,
                            :allow_dom, :allow_ext, :allow_wl,
                            :valid_until, :legacy_st, :st,
                            :p_start, :p_end,
                            TRUE, CAST(:cid AS uuid), '{}'::jsonb
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "tid": tenant_id,
                        "pid": plan_row["id"],
                        "pcode": plan_row["code"],
                        "max_stu": max(1, int(plan_row["included_students"] or 250)),
                        "allow_dom": bool(plan_row["allow_custom_domain"]),
                        "allow_ext": bool(plan_row["allow_external_db"]),
                        "allow_wl": bool(plan_row["hide_platform_branding"]),
                        "valid_until": sub_spec["valid_until"],
                        "legacy_st": sub_spec["legacy_billing_status"],
                        "st": sub_spec["status"],
                        "p_start": sub_spec["current_period_start"],
                        "p_end": sub_spec["current_period_end"],
                        "cid": coupon_row["id"] if coupon_row else None,
                    },
                )
            ).scalar_one()

            inv = sub_spec.get("invoice")
            if inv is not None:
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO saas_invoices (
                            invoice_number, tenant_id, subscription_id, plan_id, coupon_id,
                            invoice_type, status, currency_code,
                            billing_period_start, billing_period_end, due_date,
                            subtotal_amount, discount_amount, tax_rate_percent, vat_amount, total_amount,
                            line_items_json, seller_vat_number, qr_verification_digest, qr_payload_base64
                        )
                        VALUES (
                            :inv_no, CAST(:tid AS uuid), CAST(:sid AS uuid), CAST(:pid AS uuid), CAST(:cid AS uuid),
                            'NEW_SUBSCRIPTION', 'ISSUED', :cur,
                            :p_start, :p_end, :due_date,
                            :sub, :disc, :tax_rate, :vat, :tot,
                            CAST(:items AS jsonb), :seller_vat, :qr_digest, :qr_b64
                        )
                        """
                    ),
                    {
                        "inv_no": inv["invoice_number"],
                        "tid": tenant_id,
                        "sid": sub_id,
                        "pid": plan_row["id"],
                        "cid": coupon_row["id"] if coupon_row else None,
                        "cur": inv["currency_code"],
                        "p_start": inv["billing_period_start"],
                        "p_end": inv["billing_period_end"],
                        "due_date": inv["due_date"],
                        "sub": inv["subtotal_amount"],
                        "disc": inv["discount_amount"],
                        "tax_rate": inv["tax_rate_percent"],
                        "vat": inv["vat_amount"],
                        "tot": inv["total_amount"],
                        "items": json.dumps(inv["line_items_json"]),
                        "seller_vat": inv["seller_vat_number"],
                        "qr_digest": inv["qr_verification_digest"],
                        "qr_b64": inv["qr_payload_base64"],
                    },
                )

            if coupon_row:
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE saas_coupons
                        SET redemptions_count = redemptions_count + 1, updated_at = NOW()
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": coupon_row["id"]},
                )

            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO global_user_directory (identifier, tenant_id, role_summary)
                    VALUES (:ident, CAST(:tid AS uuid), 'SUPER_ADMIN')
                    ON CONFLICT (identifier, tenant_id) DO NOTHING
                    """
                ),
                {"ident": reg["admin_email"].lower(), "tid": tenant_id},
            )

            # 7. Activate Tenant & Record Immutable Control-Plane Audit Event
            await ctrl_db.execute(
                text("UPDATE tenants SET status = 'ACTIVE', updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                {"tid": tenant_id},
            )
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_audit_logs (
                        actor_label, tenant_id, action, resource_type, resource_id, new_values
                    )
                    VALUES (
                        'celery_onboarding_worker', CAST(:tid AS uuid), 'TENANT_SELF_PROVISIONED',
                        'tenants', :tid, CAST(:vals AS jsonb)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "vals": json.dumps(
                        {
                            "slug": slug,
                            "live_url": live_url,
                            "db_provisioning_mode": db_provisioning_mode,
                            "saas_plan_code": plan_row["code"],
                            "subscription_status": sub_spec["status"],
                            "custom_domain": custom_domain,
                            "schema_version": applied_rev,
                        }
                    ),
                },
            )
            await ctrl_db.commit()

        await _update_registration_progress(
            registration_token,
            status_val="COMPLETED",
            progress_percent=100,
            current_step="READY",
            tenant_id=tenant_id,
            subscription_status=sub_spec["status"],
            live_url=live_url,
            dns_instructions=dns_instructions,
        )

        await invalidate_tenant_cache(slug, custom_domain)
        await invalidate_billing_entitlements_cache(tenant_id, slug=slug, custom_domain=custom_domain)

        return {
            "status": "COMPLETED",
            "registration_token": registration_token,
            "tenant_id": tenant_id,
            "slug": slug,
            "live_url": live_url,
            "schema_version": applied_rev,
            "subscription_status": sub_spec["status"],
            "custom_domain": custom_domain,
            "dns_instructions": dns_instructions,
        }
    except Exception as exc:
        safe_err = re.sub(r"://[^@\s]+@", "://***:***@", str(exc))[:450]
        logger.exception("[ONBOARDING WORKER] Provisioning failed for token=%s: %s", registration_token, safe_err)
        await _update_registration_progress(
            registration_token,
            status_val="FAILED",
            progress_percent=100,
            current_step="PROVISIONING_FAILED",
            error_message=safe_err,
        )
        return {
            "status": "FAILED",
            "registration_token": registration_token,
            "slug": slug,
            "error": safe_err,
        }


@celery_app.task(name="app.worker.provision_self_registered_tenant")
def provision_self_registered_tenant(registration_token: str) -> dict[str, Any]:
    """Async Celery provisioning task for verified public self-registered school tenants."""
    return _run_async(_provision_self_registered_tenant_async(registration_token))



