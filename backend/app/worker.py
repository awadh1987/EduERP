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

from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    decrypt_secret,
    get_tenant_sessionmaker,
    settings,
)
from app.modules.academics.router import (
    MEDIA_ROOT,
    _compute_student_term_summary,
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
        "nightly-offsite-s3-r2-sync": {
            "task": "app.worker.trigger_offsite_backup_mirror",
            "schedule": crontab(hour=3, minute=30),
            "kwargs": {"prune_remote": True, "dry_run": False},
        },
    },
)


def _run_async(coro):
    """Runs an async coroutine safely inside a synchronous Celery worker process."""
    return asyncio.run(coro)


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
        "sender_id": channel_cfg.get("sender_id") or extra.get("sender_name") or "EduERP",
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


async def _dispatch_single_notification(
    client: httpx.AsyncClient,
    channel_cfg: dict[str, Any],
    row: dict[str, Any],
) -> str:
    encrypted = channel_cfg.get("api_key_encrypted") or ""
    api_key = decrypt_secret(encrypted) if encrypted else ""
    channel_type = str(row["channel"]).upper()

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
                    SELECT id, channel, recipient, subject, body, retry_count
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
                    await db.execute(
                        text(
                            """
                            UPDATE notification_outbox
                            SET status = 'SENT',
                                provider_message_id = :pmid,
                                error_message = NULL,
                                sent_at = NOW()
                            WHERE id = :id
                            """
                        ),
                        {"id": item["id"], "pmid": provider_msg_id[:255]},
                    )
                    sent += 1
                except Exception as exc:
                    transition = classify_outbox_failure(int(item["retry_count"] or 0), exc)
                    if transition["dead_lettered"]:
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
                                SET status = 'QUEUED',
                                    retry_count = :rc,
                                    error_message = :err,
                                    scheduled_at = :next_at
                                WHERE id = :id
                                """
                            ),
                            {
                                "id": item["id"],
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
            "generated_electronically": "تم إصدار هذا الكشف إلكترونياً عبر نظام إدارة المؤسسة التعليمية.",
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
        "generated_electronically": "Electronically generated academic transcript.",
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
                data = await _compute_student_term_summary(db, st["student_id"], term_id)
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
