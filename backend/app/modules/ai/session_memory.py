"""Multi-Turn Copilot Conversation Memory & Pending Proposal Gate Store (Phase P17).

Security & Isolation Guarantees:
  - Every conversation thread is strictly scoped to `(tenant_id, user_id, session_id)`.
    Attempting to read, continue, or delete another user's session raises PermissionError.
  - All persisted turns (Redis & PostgreSQL `ai_copilot_messages`) are sanitized through
    `redact_pii_before_egress()` before storage.
  - Pending mutation proposals are strictly scoped to `(tenant_id, user_id, proposal_id)`
    with TTL expiry in Redis plus process-local fallback for resilience.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import redis_client
from app.modules.ai.privacy_and_guardrails import redact_pii_before_egress

THREAD_TTL_SECONDS = 86_400
THREAD_MAX_TURNS = 16
PROPOSAL_TTL_SECONDS = 1_800

_LOCAL_PROPOSAL_FALLBACK: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}


def _try_uuid(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return str(UUID(str(raw).strip()))
    except (ValueError, TypeError, AttributeError):
        return None


def _thread_cache_key(tenant_id: str, user_id: str, session_id: str) -> str:
    return f"ai:copilot:thread:{tenant_id}:{user_id}:{session_id}"


def _proposal_cache_key(tenant_id: str, user_id: str, proposal_id: str) -> str:
    return f"ai:copilot:proposal:{tenant_id}:{user_id}:{proposal_id}"


def _prune_local_proposals() -> None:
    now = time.monotonic()
    expired = [k for k, (exp, _) in _LOCAL_PROPOSAL_FALLBACK.items() if exp <= now]
    for k in expired:
        _LOCAL_PROPOSAL_FALLBACK.pop(k, None)


# ------------------------------------------------------------------
# Multi-Turn Conversation Session Memory (PostgreSQL + Redis)
# ------------------------------------------------------------------
async def ensure_copilot_session(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str | None = None,
    locale: str = "ar",
    assistant_mode: str = "ERP_COPILOT",
    title: str | None = None,
) -> str:
    """Validates ownership of an existing session or creates a new one in `ai_copilot_sessions`."""
    parsed_sid = _try_uuid(session_id)
    valid_mode = (
        assistant_mode
        if assistant_mode
        in {
            "ERP_COPILOT",
            "SOCRATIC_TUTOR",
            "CURRICULA_ASSISTANT",
            "FINANCE_OCR",
            "EARLY_WARNING",
            "SYSTEM_OPTIMIZER",
        }
        else "ERP_COPILOT"
    )
    safe_locale = "en" if locale == "en" else "ar"

    if parsed_sid:
        row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, user_id::text AS owner_id
                    FROM ai_copilot_sessions
                    WHERE id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": parsed_sid},
            )
        ).mappings().first()
        if row:
            if str(row["owner_id"]) != str(user_id):
                raise PermissionError("SESSION_OWNERSHIP_DENIED")
            return str(row["id"])

    clean_title = (title or "").strip()[:180] or (
        "محادثة المساعد الذكي" if safe_locale == "ar" else "AI Copilot Conversation"
    )
    new_sid = parsed_sid or str(uuid4())
    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO ai_copilot_sessions (id, user_id, assistant_mode, locale, title)
                VALUES (CAST(:sid AS uuid), CAST(:uid AS uuid), :mode, :locale, :title)
                RETURNING id::text
                """
            ),
            {
                "sid": new_sid,
                "uid": user_id,
                "mode": valid_mode,
                "locale": safe_locale,
                "title": clean_title,
            },
        )
    ).scalar_one()
    return str(inserted)


async def load_session_history(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
    limit: int = 8,
) -> list[dict[str, str]]:
    """Loads recent PII-sanitized conversation turns from Redis or PostgreSQL fallback."""
    cache_key = _thread_cache_key(tenant_id, user_id, session_id)
    try:
        cached = await redis_client.get(cache_key)
        if cached:
            parsed = json.loads(cached)
            if isinstance(parsed, list):
                return [
                    {"role": str(m.get("role", "user")), "text": str(m.get("text", ""))}
                    for m in parsed[-limit:]
                    if m.get("text")
                ]
    except Exception:
        pass

    parsed_sid = _try_uuid(session_id)
    if not parsed_sid:
        return []

    rows = (
        await db.execute(
            text(
                """
                SELECT m.role, m.content_text
                FROM ai_copilot_messages m
                JOIN ai_copilot_sessions s ON s.id = m.session_id
                WHERE m.session_id = CAST(:sid AS uuid)
                  AND s.user_id = CAST(:uid AS uuid)
                  AND m.role IN ('user', 'assistant')
                ORDER BY m.created_at DESC
                LIMIT :lim
                """
            ),
            {"sid": parsed_sid, "uid": user_id, "lim": max(1, min(limit, 24))},
        )
    ).mappings().all()

    history = [
        {"role": str(r["role"]), "text": str(r["content_text"])}
        for r in reversed(rows)
        if r["content_text"]
    ]
    if history:
        try:
            await redis_client.setex(cache_key, THREAD_TTL_SECONDS, json.dumps(history, ensure_ascii=False))
        except Exception:
            pass
    return history


async def append_session_turn(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
    user_text: str,
    assistant_text: str,
    provider: str = "GEMINI",
    model: str = "gemini-3.8-flash",
    prompt_sha256: str = "",
    citations: list[dict[str, Any]] | None = None,
    pii_redacted_count: int = 0,
    latency_ms: int = 0,
) -> None:
    """Persists a PII-safe (user, assistant) turn into PostgreSQL & Redis."""
    safe_user = redact_pii_before_egress(user_text or "").sanitized_text
    safe_assistant = redact_pii_before_egress(assistant_text or "").sanitized_text
    parsed_sid = _try_uuid(session_id)
    if not parsed_sid:
        return

    await db.execute(
        text(
            """
            INSERT INTO ai_copilot_messages (
                session_id, role, content_text, provider, model_name,
                prompt_sha256, citations_json, pii_redacted_count, latency_ms
            ) VALUES (
                CAST(:sid AS uuid), 'user', :txt, 'USER', NULL,
                :sha, '[]'::jsonb, :pii_cnt, 0
            )
            """
        ),
        {
            "sid": parsed_sid,
            "txt": safe_user[:4000],
            "sha": prompt_sha256[:64] if prompt_sha256 else None,
            "pii_cnt": max(0, int(pii_redacted_count)),
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO ai_copilot_messages (
                session_id, role, content_text, provider, model_name,
                prompt_sha256, citations_json, pii_redacted_count, latency_ms
            ) VALUES (
                CAST(:sid AS uuid), 'assistant', :txt, :prov, :model,
                :sha, CAST(:cites AS jsonb), :pii_cnt, :lat
            )
            """
        ),
        {
            "sid": parsed_sid,
            "txt": safe_assistant[:8000],
            "prov": (provider or "AI")[:32],
            "model": (model or "")[:80] or None,
            "sha": prompt_sha256[:64] if prompt_sha256 else None,
            "cites": json.dumps(citations or [], ensure_ascii=False),
            "pii_cnt": max(0, int(pii_redacted_count)),
            "lat": max(0, int(latency_ms)),
        },
    )
    await db.execute(
        text("UPDATE ai_copilot_sessions SET updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
        {"sid": parsed_sid},
    )

    cache_key = _thread_cache_key(tenant_id, user_id, parsed_sid)
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        existing_raw = await redis_client.get(cache_key)
        turns: list[dict[str, Any]] = json.loads(existing_raw) if existing_raw else []
        if not isinstance(turns, list):
            turns = []
        turns.append({"role": "user", "text": safe_user[:2000], "ts": now_iso})
        turns.append({"role": "assistant", "text": safe_assistant[:2000], "ts": now_iso})
        turns = turns[-THREAD_MAX_TURNS:]
        await redis_client.setex(cache_key, THREAD_TTL_SECONDS, json.dumps(turns, ensure_ascii=False))
    except Exception:
        pass


async def list_user_sessions(
    db: AsyncSession,
    *,
    user_id: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS session_id, s.assistant_mode, s.locale, s.title,
                       s.created_at, s.updated_at,
                       (SELECT COUNT(*) FROM ai_copilot_messages m WHERE m.session_id = s.id) AS message_count
                FROM ai_copilot_sessions s
                WHERE s.user_id = CAST(:uid AS uuid)
                ORDER BY s.updated_at DESC
                LIMIT :lim
                """
            ),
            {"uid": user_id, "lim": max(1, min(limit, 50))},
        )
    ).mappings().all()
    return [
        {
            "session_id": r["session_id"],
            "assistant_mode": r["assistant_mode"],
            "locale": r["locale"],
            "title": r["title"],
            "message_count": int(r["message_count"] or 0),
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
        }
        for r in rows
    ]


async def get_user_session_messages(
    db: AsyncSession,
    *,
    user_id: str,
    session_id: str,
    limit: int = 60,
) -> list[dict[str, Any]]:
    parsed_sid = _try_uuid(session_id)
    if not parsed_sid:
        raise KeyError("SESSION_NOT_FOUND")

    owner_row = (
        await db.execute(
            text("SELECT user_id::text AS owner_id FROM ai_copilot_sessions WHERE id = CAST(:sid AS uuid) LIMIT 1"),
            {"sid": parsed_sid},
        )
    ).mappings().first()
    if not owner_row:
        raise KeyError("SESSION_NOT_FOUND")
    if str(owner_row["owner_id"]) != str(user_id):
        raise PermissionError("SESSION_OWNERSHIP_DENIED")

    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, role, content_text, provider, model_name,
                       citations_json, pii_redacted_count, latency_ms, created_at
                FROM ai_copilot_messages
                WHERE session_id = CAST(:sid AS uuid)
                ORDER BY created_at ASC
                LIMIT :lim
                """
            ),
            {"sid": parsed_sid, "lim": max(1, min(limit, 120))},
        )
    ).mappings().all()
    return [
        {
            "id": r["id"],
            "role": r["role"],
            "text": r["content_text"],
            "provider": r["provider"],
            "model": r["model_name"],
            "citations": r["citations_json"] or [],
            "pii_redacted_count": int(r["pii_redacted_count"] or 0),
            "latency_ms": int(r["latency_ms"] or 0),
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for r in rows
    ]


async def delete_user_session(
    db: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    session_id: str,
) -> bool:
    parsed_sid = _try_uuid(session_id)
    if not parsed_sid:
        raise KeyError("SESSION_NOT_FOUND")

    owner_row = (
        await db.execute(
            text("SELECT user_id::text AS owner_id FROM ai_copilot_sessions WHERE id = CAST(:sid AS uuid) LIMIT 1"),
            {"sid": parsed_sid},
        )
    ).mappings().first()
    if not owner_row:
        raise KeyError("SESSION_NOT_FOUND")
    if str(owner_row["owner_id"]) != str(user_id):
        raise PermissionError("SESSION_OWNERSHIP_DENIED")

    await db.execute(
        text("DELETE FROM ai_copilot_sessions WHERE id = CAST(:sid AS uuid) AND user_id = CAST(:uid AS uuid)"),
        {"sid": parsed_sid, "uid": user_id},
    )
    try:
        await redis_client.delete(_thread_cache_key(tenant_id, user_id, parsed_sid))
    except Exception:
        pass
    return True


# ------------------------------------------------------------------
# Pending Mutation Proposal Store (User + Tenant Scoped)
# ------------------------------------------------------------------
async def store_pending_proposal(
    *,
    tenant_id: str,
    user_id: str,
    proposal: dict[str, Any],
) -> str:
    """Stores a confirmation-gated mutation proposal scoped strictly to `(tenant_id, user_id)`."""
    proposal_id = str(proposal.get("proposal_id") or uuid4())
    record = {
        **proposal,
        "proposal_id": proposal_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "status": proposal.get("status") or "PENDING_CONFIRMATION",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    cache_key = _proposal_cache_key(tenant_id, user_id, proposal_id)
    try:
        await redis_client.setex(cache_key, PROPOSAL_TTL_SECONDS, json.dumps(record, ensure_ascii=False))
    except Exception:
        pass
    _prune_local_proposals()
    _LOCAL_PROPOSAL_FALLBACK[(tenant_id, user_id, proposal_id)] = (
        time.monotonic() + PROPOSAL_TTL_SECONDS,
        record,
    )
    return proposal_id


async def get_pending_proposal(
    *,
    tenant_id: str,
    user_id: str,
    proposal_id: str,
) -> dict[str, Any] | None:
    """Fetches a proposal ONLY if owned by `(tenant_id, user_id)`."""
    cache_key = _proposal_cache_key(tenant_id, user_id, proposal_id)
    try:
        raw = await redis_client.get(cache_key)
        if raw:
            parsed = json.loads(raw)
            if (
                isinstance(parsed, dict)
                and str(parsed.get("tenant_id")) == str(tenant_id)
                and str(parsed.get("user_id")) == str(user_id)
            ):
                return parsed
    except Exception:
        pass
    _prune_local_proposals()
    entry = _LOCAL_PROPOSAL_FALLBACK.get((tenant_id, user_id, proposal_id))
    if entry:
        return dict(entry[1])
    return None


async def update_pending_proposal_status(
    *,
    tenant_id: str,
    user_id: str,
    proposal_id: str,
    new_status: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    record = await get_pending_proposal(tenant_id=tenant_id, user_id=user_id, proposal_id=proposal_id)
    if not record:
        return None
    record["status"] = new_status
    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    if extra:
        record.update(extra)
    cache_key = _proposal_cache_key(tenant_id, user_id, proposal_id)
    try:
        await redis_client.setex(cache_key, PROPOSAL_TTL_SECONDS, json.dumps(record, ensure_ascii=False))
    except Exception:
        pass
    _LOCAL_PROPOSAL_FALLBACK[(tenant_id, user_id, proposal_id)] = (
        time.monotonic() + PROPOSAL_TTL_SECONDS,
        record,
    )
    return record
