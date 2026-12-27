"""Approval SLA Monitoring, Escalation Engine & Bilingual Outbox/Webhook Emitter (Phase E8.2).

Stdlib-pure core helpers shared by `backend/app/worker.py` (Celery Beat periodic SLA monitor),
`backend/app/modules/approvals/router.py`, and deterministic unit tests:
  - Evaluates approaching & breached `due_at` deadlines on active `approval_instances`
  - Auto-escalates breached stages to `escalation_role_code` and emits immutable audit records
  - Renders bilingual (Arabic RTL + English LTR) `notification_outbox` messages for:
      * `APPROVAL_REQUIRED`
      * `APPROVAL_SLA_BREACH`
      * `APPROVAL_CHANGES_REQUESTED`
      * `APPROVAL_DECIDED`
  - Signs outbound `webhook_deliveries` payloads using HMAC-SHA256 (`sha256=<hex>`) over
    `<timestamp>.<canonical_json>` matching `webhooks_and_chat_service.verify_webhook_signature`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.modules.approvals.service import (
    ACTIVE_DECISION_STATUSES,
    ApprovalEngineService,
    ApprovalInstanceRecord,
    ApprovalWorkflowStepRecord,
)

APPROVAL_NOTIFICATION_EVENTS: tuple[str, ...] = (
    "APPROVAL_REQUIRED",
    "APPROVAL_SLA_BREACH",
    "APPROVAL_CHANGES_REQUESTED",
    "APPROVAL_DECIDED",
)


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def canonical_approval_webhook_body(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sign_approval_webhook_payload(secret: str, timestamp: int | str, raw_body: str) -> str:
    """Produces `sha256=<hex>` over `<timestamp>.<raw_body>` (matches Phase E1 webhook verification)."""
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.{raw_body}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def build_signed_approval_webhook_delivery(
    *,
    subscription_id: str,
    event_type: str,
    payload: dict[str, Any],
    signing_secret: str,
    now_ts: int | None = None,
) -> dict[str, Any]:
    if event_type not in APPROVAL_NOTIFICATION_EVENTS:
        raise ValueError(f"Unsupported approval webhook event_type: {event_type!r}")
    ts = int(time.time()) if now_ts is None else int(now_ts)
    raw_body = canonical_approval_webhook_body(payload)
    sig = sign_approval_webhook_payload(signing_secret, ts, raw_body)
    return {
        "id": str(uuid4()),
        "subscription_id": subscription_id,
        "event_type": event_type,
        "payload_json": payload,
        "raw_body": raw_body,
        "timestamp_header": str(ts),
        "signature_header": sig,
        "status": "PENDING",
    }


def build_bilingual_approval_notification(
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    instance_id: str,
    step_order: int,
    target_role: str | None = None,
    escalated_to_role: str | None = None,
    decision: str | None = None,
    due_at_iso: str | None = None,
    remarks_en: str | None = None,
    remarks_ar: str | None = None,
) -> dict[str, dict[str, str]]:
    """Generates paired Arabic (`ar`) and English (`en`) notification subjects & bodies."""
    if event_type not in APPROVAL_NOTIFICATION_EVENTS:
        raise ValueError(f"Unsupported approval notification event: {event_type!r}")

    if event_type == "APPROVAL_REQUIRED":
        return {
            "en": {
                "subject": f"[Action Required] Approval needed for {entity_type} ({entity_id})",
                "body": (
                    f"Approval instance {instance_id} (Stage {step_order}) awaits review by "
                    f"{target_role or 'assigned reviewer'}. Due by {due_at_iso or 'N/A'}."
                ),
            },
            "ar": {
                "subject": f"[مطلوب اعتماد] طلب موافقة لعملية {entity_type} ({entity_id})",
                "body": (
                    f"طلب الاعتماد رقم {instance_id} (المرحلة {step_order}) بانتظار مراجعة "
                    f"{target_role or 'المراجع المختص'}. الموعد النهائي: {due_at_iso or 'غير محدد'}."
                ),
            },
        }

    if event_type == "APPROVAL_SLA_BREACH":
        return {
            "en": {
                "subject": f"[SLA Breach Escalated] {entity_type} ({entity_id}) escalated to {escalated_to_role}",
                "body": (
                    f"Approval instance {instance_id} breached its SLA deadline ({due_at_iso}) at Stage {step_order} "
                    f"and has been auto-escalated to {escalated_to_role}."
                ),
            },
            "ar": {
                "subject": f"[تجاوز مهلة الاعتماد] تصعيد {entity_type} ({entity_id}) إلى {escalated_to_role}",
                "body": (
                    f"تجاوز طلب الاعتماد {instance_id} المهلة الزمنية ({due_at_iso}) في المرحلة {step_order} "
                    f"وتم تصعيده تلقائياً إلى {escalated_to_role}."
                ),
            },
        }

    if event_type == "APPROVAL_CHANGES_REQUESTED":
        return {
            "en": {
                "subject": f"[Changes Requested] Revise and resubmit {entity_type} ({entity_id})",
                "body": (
                    f"Reviewer requested changes on approval {instance_id} (Stage {step_order}). "
                    f"Remarks: {remarks_en or 'Please review and resubmit.'}"
                ),
            },
            "ar": {
                "subject": f"[مطلوب تعديلات] إعادة تعديل وإرسال {entity_type} ({entity_id})",
                "body": (
                    f"طلب المراجع تعديلات على طلب الاعتماد {instance_id} (المرحلة {step_order}). "
                    f"الملاحظات: {remarks_ar or 'يرجى المراجعة وإعادة الإرسال.'}"
                ),
            },
        }

    # APPROVAL_DECIDED
    final_dec = (decision or "DECIDED").upper()
    return {
        "en": {
            "subject": f"[Approval {final_dec}] {entity_type} ({entity_id})",
            "body": (
                f"Approval instance {instance_id} was marked {final_dec} at Stage {step_order}. "
                f"{remarks_en or ''}"
            ).strip(),
        },
        "ar": {
            "subject": f"[قرار الاعتماد: {final_dec}] {entity_type} ({entity_id})",
            "body": (
                f"تم اتخاذ قرار ({final_dec}) بشأن طلب الاعتماد {instance_id} في المرحلة {step_order}. "
                f"{remarks_ar or ''}"
            ).strip(),
        },
    }


def evaluate_approval_sla_state(
    due_at: datetime | None,
    *,
    now: datetime,
    warning_window_hours: int = 4,
) -> str:
    """Classifies an active approval deadline as HEALTHY, APPROACHING_DUE, or BREACHED."""
    if due_at is None:
        return "HEALTHY"
    now_utc = _utc(now)
    due_utc = _utc(due_at)
    if due_utc <= now_utc:
        return "BREACHED"
    if due_utc <= now_utc + timedelta(hours=max(1, int(warning_window_hours))):
        return "APPROACHING_DUE"
    return "HEALTHY"


def run_approval_sla_sweep_in_memory(
    service: ApprovalEngineService,
    *,
    now: datetime,
    warning_window_hours: int = 4,
    recipient_resolver: dict[str, str] | None = None,
    webhook_subscriptions: list[dict[str, Any]] | None = None,
    fallback_escalation_role: str = "PRINCIPAL",
) -> dict[str, Any]:
    """Deterministic SLA monitor & escalation sweep mirroring the Celery Beat worker task.

    - Auto-escalates breached active instances to `step.escalation_role_code` (or fallback)
    - Emits immutable audit entries
    - Enqueues bilingual (AR + EN) `notification_outbox` records
    - Enqueues signed HMAC-SHA256 `webhook_deliveries` records for subscribed webhooks
    """
    now_utc = _utc(now)
    now_ts = int(now_utc.timestamp())
    recipients = recipient_resolver or {}
    subs = webhook_subscriptions or []

    escalated: list[dict[str, Any]] = []
    approaching: list[dict[str, Any]] = []
    outbox_rows: list[dict[str, Any]] = []
    webhook_rows: list[dict[str, Any]] = []
    audit_entries: list[dict[str, Any]] = []

    for inst in service.instances.values():
        if inst.status not in ACTIVE_DECISION_STATUSES:
            continue

        sla_state = evaluate_approval_sla_state(
            inst.due_at,
            now=now_utc,
            warning_window_hours=warning_window_hours,
        )
        if sla_state == "HEALTHY":
            continue

        steps = service.get_applicable_steps(inst.workflow_id, inst.payload_snapshot_json)
        step: ApprovalWorkflowStepRecord | None = next(
            (s for s in steps if s.step_order == inst.current_step_order),
            None,
        )
        if step is None:
            continue

        due_iso = inst.due_at.isoformat() if inst.due_at else None

        if sla_state == "BREACHED":
            esc_role = step.escalation_role_code or fallback_escalation_role
            prior_role = step.target_role_code
            # Auto-escalate step target role and record immutable escalation audit event
            step.target_role_code = esc_role
            inst.updated_at = now_utc

            audit_record = {
                "action": "ESCALATE",
                "entity_table": "approval_instances",
                "entity_id": inst.id,
                "old_values": {"assigned_role_code": prior_role, "due_at": due_iso},
                "new_values": {
                    "escalated_to_role": esc_role,
                    "step_order": inst.current_step_order,
                    "escalated_at": now_utc.isoformat(),
                },
            }
            audit_entries.append(audit_record)
            escalated.append(
                {
                    "instance_id": inst.id,
                    "entity_type": inst.entity_type,
                    "entity_id": inst.entity_id,
                    "from_role": prior_role,
                    "escalated_to_role": esc_role,
                    "step_order": inst.current_step_order,
                }
            )

            bilingual = build_bilingual_approval_notification(
                event_type="APPROVAL_SLA_BREACH",
                entity_type=inst.entity_type,
                entity_id=inst.entity_id,
                instance_id=inst.id,
                step_order=inst.current_step_order,
                escalated_to_role=esc_role,
                due_at_iso=due_iso,
            )
            target_recipient = recipients.get(esc_role, f"{esc_role.lower()}@{service.tenant_slug}.edu.ye")
            for loc in ("ar", "en"):
                outbox_rows.append(
                    {
                        "event_type": "APPROVAL_SLA_BREACH",
                        "channel": "EMAIL",
                        "locale": loc,
                        "recipient": target_recipient,
                        "subject": bilingual[loc]["subject"],
                        "body": bilingual[loc]["body"],
                        "status": "QUEUED",
                    }
                )

            wh_payload = {
                "event_type": "APPROVAL_SLA_BREACH",
                "tenant_slug": service.tenant_slug,
                "instance_id": inst.id,
                "entity_type": inst.entity_type,
                "entity_id": inst.entity_id,
                "step_order": inst.current_step_order,
                "escalated_to_role": esc_role,
                "due_at": due_iso,
                "escalated_at": now_utc.isoformat(),
            }
            for sub in subs:
                if not sub.get("is_active", True):
                    continue
                subscribed = sub.get("subscribed_events") or []
                if "*" in subscribed or "APPROVAL_SLA_BREACH" in subscribed:
                    webhook_rows.append(
                        build_signed_approval_webhook_delivery(
                            subscription_id=str(sub["id"]),
                            event_type="APPROVAL_SLA_BREACH",
                            payload=wh_payload,
                            signing_secret=str(sub["secret"]),
                            now_ts=now_ts,
                        )
                    )

        elif sla_state == "APPROACHING_DUE":
            target_role = step.target_role_code or "REVIEWER"
            approaching.append(
                {
                    "instance_id": inst.id,
                    "entity_type": inst.entity_type,
                    "entity_id": inst.entity_id,
                    "target_role": target_role,
                    "due_at": due_iso,
                }
            )
            bilingual = build_bilingual_approval_notification(
                event_type="APPROVAL_REQUIRED",
                entity_type=inst.entity_type,
                entity_id=inst.entity_id,
                instance_id=inst.id,
                step_order=inst.current_step_order,
                target_role=target_role,
                due_at_iso=due_iso,
            )
            target_recipient = recipients.get(target_role, f"{target_role.lower()}@{service.tenant_slug}.edu.ye")
            for loc in ("ar", "en"):
                outbox_rows.append(
                    {
                        "event_type": "APPROVAL_REQUIRED",
                        "channel": "EMAIL",
                        "locale": loc,
                        "recipient": target_recipient,
                        "subject": bilingual[loc]["subject"],
                        "body": bilingual[loc]["body"],
                        "status": "QUEUED",
                    }
                )

    return {
        "tenant_slug": service.tenant_slug,
        "checked_at": now_utc.isoformat(),
        "escalated_count": len(escalated),
        "approaching_count": len(approaching),
        "escalated": escalated,
        "approaching": approaching,
        "outbox_rows": outbox_rows,
        "webhook_deliveries": webhook_rows,
        "audit_entries": audit_entries,
    }


async def enqueue_approval_event_db(
    db: Any,
    *,
    tenant_slug: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    instance_id: str,
    step_order: int,
    campus_id: str | None = None,
    target_role: str | None = None,
    escalated_to_role: str | None = None,
    decision: str | None = None,
    due_at_iso: str | None = None,
    remarks_en: str | None = None,
    remarks_ar: str | None = None,
    recipient_emails: list[str] | None = None,
) -> dict[str, int]:
    """Enqueues bilingual `notification_outbox` rows & signed HMAC-SHA256 `webhook_deliveries` in PostgreSQL."""
    from sqlalchemy import text
    from app.core.tenancy import decrypt_secret

    bilingual = build_bilingual_approval_notification(
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        instance_id=instance_id,
        step_order=step_order,
        target_role=target_role,
        escalated_to_role=escalated_to_role,
        decision=decision,
        due_at_iso=due_at_iso,
        remarks_en=remarks_en,
        remarks_ar=remarks_ar,
    )

    emails = list(recipient_emails or [])
    if not emails and (escalated_to_role or target_role):
        role_lookup = (escalated_to_role or target_role or "").strip().upper()
        user_rows = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT u.email
                    FROM users u
                    JOIN user_role_assignments ura ON ura.user_id = u.id
                    JOIN roles r ON r.id = ura.role_id
                    WHERE r.code = :role_code
                      AND u.is_active = TRUE
                      AND u.email IS NOT NULL
                      AND (:campus_id IS NULL OR ura.campus_id IS NULL OR ura.campus_id = CAST(:campus_id AS uuid))
                    LIMIT 25
                    """
                ),
                {"role_code": role_lookup, "campus_id": campus_id},
            )
        ).scalars().all()
        emails = [str(e) for e in user_rows if e]

    outbox_inserted = 0
    for email in emails:
        for loc in ("ar", "en"):
            await db.execute(
                text(
                    """
                    INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                    VALUES ('EMAIL', :recipient, :subject, :body, 'QUEUED')
                    """
                ),
                {
                    "recipient": email,
                    "subject": bilingual[loc]["subject"][:255],
                    "body": bilingual[loc]["body"],
                },
            )
            outbox_inserted += 1

    # Enqueue signed HMAC-SHA256 webhook deliveries for matching active subscriptions
    sub_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, secret_encrypted, subscribed_events
                FROM webhook_subscriptions
                WHERE is_active = TRUE
                  AND (:campus_id IS NULL OR campus_id IS NULL OR campus_id = CAST(:campus_id AS uuid))
                """
            ),
            {"campus_id": campus_id},
        )
    ).mappings().all()

    wh_payload = {
        "event_type": event_type,
        "tenant_slug": tenant_slug,
        "instance_id": instance_id,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "step_order": step_order,
        "target_role": target_role,
        "escalated_to_role": escalated_to_role,
        "decision": decision,
        "due_at": due_at_iso,
        "bilingual_summary": {"ar": bilingual["ar"]["subject"], "en": bilingual["en"]["subject"]},
    }

    webhooks_inserted = 0
    now_ts = int(time.time())
    for sub in sub_rows:
        subscribed = sub["subscribed_events"]
        if isinstance(subscribed, str):
            subscribed = json.loads(subscribed)
        if not isinstance(subscribed, list) or ("*" not in subscribed and event_type not in subscribed):
            continue
        secret_plain = decrypt_secret(sub["secret_encrypted"])
        delivery = build_signed_approval_webhook_delivery(
            subscription_id=sub["id"],
            event_type=event_type,
            payload=wh_payload,
            signing_secret=secret_plain,
            now_ts=now_ts,
        )
        await db.execute(
            text(
                """
                INSERT INTO webhook_deliveries (
                    subscription_id, event_type, payload_json,
                    signature_header, timestamp_header, status
                )
                VALUES (
                    CAST(:sub_id AS uuid), :event_type, CAST(:payload_json AS jsonb),
                    :signature_header, :timestamp_header, 'PENDING'
                )
                """
            ),
            {
                "sub_id": delivery["subscription_id"],
                "event_type": delivery["event_type"],
                "payload_json": delivery["raw_body"],
                "signature_header": delivery["signature_header"],
                "timestamp_header": delivery["timestamp_header"],
            },
        )
        webhooks_inserted += 1

    return {"outbox_queued": outbox_inserted, "webhooks_queued": webhooks_inserted}
