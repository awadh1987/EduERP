#!/usr/bin/env python3
"""
Campus Local Edge Sync Agent (`edge_agent.py`).

Runs on a campus LAN server (`EDGE_MODE=true`) when internet connectivity is intermittent:
1. Verifies the signed 14-day Offline License Lease JWT (`EDGE_LICENSE_LEASE_TOKEN` / `LICENSE_LEASE.json`)
   on startup and before every cycle. Halts offline operation if missing, invalid, or expired.
2. Renews the lease automatically via `POST /api/v1/edge-node/renew-lease` when online:
   if the tenant's cloud subscription becomes `EXPIRED`, `SUSPENDED`, or `PAST_DUE`, renewal
   returns `402` and `edge_agent.py` halts offline operation once the 14-day lease expires.
3. Reads unsynced rows from local `outbox_sync_events` (`synced_at IS NULL`) in seq_no order.
4. Pushes batches to Cloud `POST /api/v1/sync/push` authenticated via `X-Edge-Node-Id`,
   `X-Tenant-Slug`, `X-Edge-License-Lease`, and `Authorization: Bearer $EDGE_SYNC_TOKEN`.
5. Marks accepted / deduplicated local outbox rows as `synced_at = NOW()`.
6. Persists the updated `last_pulled_seq` watermark after receiving Cloud delta `server_events`.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

logger = logging.getLogger("eduerp.edge_agent")

EDGE_TENANT_DB_URL = os.getenv(
    "EDGE_TENANT_DB_URL",
    "postgresql+asyncpg://erp_admin@localhost:5432/tenant_local_edge",
)
CLOUD_SYNC_URL = os.getenv("CLOUD_SYNC_URL", "https://erpdomain.com/api/v1/sync/push")
EDGE_LEASE_RENEW_URL = os.getenv(
    "EDGE_LEASE_RENEW_URL",
    CLOUD_SYNC_URL.replace("/api/v1/sync/push", "/api/v1/edge-node/renew-lease")
    if "/api/v1/sync/push" in CLOUD_SYNC_URL
    else "https://erpdomain.com/api/v1/edge-node/renew-lease",
)
EDGE_TENANT_SLUG = os.getenv("EDGE_TENANT_SLUG", "sanaa-public-01")
EDGE_NODE_ID = os.getenv("EDGE_NODE_ID", "campus-01-edge")
EDGE_SYNC_TOKEN = os.getenv("EDGE_SYNC_TOKEN", "")
EDGE_LICENSE_LEASE_TOKEN = os.getenv("EDGE_LICENSE_LEASE_TOKEN", "")
EDGE_LICENSE_LEASE_FILE = Path(os.getenv("EDGE_LICENSE_LEASE_FILE", "./LICENSE_LEASE.json"))
EDGE_LEASE_MAX_SECONDS = 14 * 24 * 60 * 60
EDGE_LEASE_RENEW_INTERVAL_SECONDS = max(60, int(os.getenv("EDGE_LEASE_RENEW_INTERVAL_SECONDS", "3600")))
SYNC_BATCH_SIZE = max(1, min(500, int(os.getenv("EDGE_SYNC_BATCH_SIZE", "100"))))
SYNC_INTERVAL_SECONDS = max(5, int(os.getenv("EDGE_SYNC_INTERVAL_SECONDS", "30")))
STATE_FILE = Path(os.getenv("EDGE_SYNC_STATE_FILE", "/var/lib/eduerp/edge_sync_state.json"))


class EdgeLicenseLeaseError(RuntimeError):
    """Raised when the 14-day Campus Edge Offline License Lease is missing, invalid, or expired."""


def _b64url_decode_json(segment: str) -> dict[str, Any]:
    padded = segment + "=" * (-len(segment) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise EdgeLicenseLeaseError("JWT segment is not a JSON object.")
    return parsed


def _b64url_decode_bytes(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _verify_jwt_signature(
    *,
    header: dict[str, Any],
    signing_input: bytes,
    signature_b64: str,
    signing_secret: str | None = None,
    public_key_pem: str | None = None,
) -> None:
    """Cryptographically verifies an Edge License Lease JWT signature (SCH-CRIT-006).

    Fails closed when algorithm is unsupported, signature is invalid, or no matching
    verification key is configured. Rejects symmetric HMAC if only a public key is set
    to prevent algorithm-confusion attacks.
    """
    alg = str(header.get("alg") or "").upper()
    if alg in {"", "NONE"}:
        raise EdgeLicenseLeaseError("Unsigned JWT ('alg: none') is rejected.")
    try:
        provided_sig = _b64url_decode_bytes(signature_b64)
    except Exception as exc:
        raise EdgeLicenseLeaseError("Malformed base64url signature in EDGE_LICENSE_LEASE_TOKEN.") from exc
    if not provided_sig:
        raise EdgeLicenseLeaseError("Empty signature in EDGE_LICENSE_LEASE_TOKEN.")

    resolved_pub = (public_key_pem if public_key_pem is not None else os.getenv("EDGE_LICENSE_PUBLIC_KEY_PEM", "")).replace("\\n", "\n").strip()
    resolved_secret = (signing_secret if signing_secret is not None else os.getenv("EDGE_LICENSE_SIGNING_SECRET", "")).strip()

    if alg in {"HS256", "HS384", "HS512"}:
        if not resolved_secret and signing_secret is None and not resolved_pub:
            try:
                from app.core.edge_license import _get_edge_lease_signing_secret

                resolved_secret = _get_edge_lease_signing_secret()
            except Exception:
                resolved_secret = ""
        if not resolved_secret:
            raise EdgeLicenseLeaseError(
                "No HMAC signing secret configured to verify HS* EDGE_LICENSE_LEASE_TOKEN signature."
            )
        digest_map = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}
        expected_sig = hmac.new(resolved_secret.encode("utf-8"), signing_input, digest_map[alg]).digest()
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise EdgeLicenseLeaseError("EDGE_LICENSE_LEASE_TOKEN cryptographic signature verification failed.")
        return

    if alg in {"EDDSA", "RS256", "ES256"}:
        if not resolved_pub and public_key_pem is None:
            try:
                from app.core.edge_license import get_edge_lease_public_key_pem

                resolved_pub = get_edge_lease_public_key_pem()
            except Exception:
                resolved_pub = ""
        if not resolved_pub:
            raise EdgeLicenseLeaseError(
                "No public key PEM configured to verify asymmetric EDGE_LICENSE_LEASE_TOKEN signature."
            )
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa, utils

            pub_key = serialization.load_pem_public_key(resolved_pub.encode("utf-8"))
            if alg == "EDDSA":
                if not isinstance(pub_key, ed25519.Ed25519PublicKey):
                    raise EdgeLicenseLeaseError("Public key is not an Ed25519 key.")
                pub_key.verify(provided_sig, signing_input)
            elif alg == "RS256":
                if not isinstance(pub_key, rsa.RSAPublicKey):
                    raise EdgeLicenseLeaseError("Public key is not an RSA key.")
                pub_key.verify(provided_sig, signing_input, padding.PKCS1v15(), hashes.SHA256())
            elif alg == "ES256":
                if not isinstance(pub_key, ec.EllipticCurvePublicKey):
                    raise EdgeLicenseLeaseError("Public key is not an EC key.")
                if len(provided_sig) != 64:
                    raise EdgeLicenseLeaseError("Invalid ES256 raw R||S signature length.")
                r = int.from_bytes(provided_sig[:32], "big")
                s = int.from_bytes(provided_sig[32:], "big")
                der_sig = utils.encode_dss_signature(r, s)
                pub_key.verify(der_sig, signing_input, ec.ECDSA(hashes.SHA256()))
        except EdgeLicenseLeaseError:
            raise
        except Exception as exc:
            raise EdgeLicenseLeaseError("EDGE_LICENSE_LEASE_TOKEN cryptographic signature verification failed.") from exc
        return

    raise EdgeLicenseLeaseError("Unsupported JWT algorithm in EDGE_LICENSE_LEASE_TOKEN.")


def verify_offline_lease_token(
    token: str,
    *,
    expected_tenant_slug: str | None = None,
    now: datetime | None = None,
    signing_secret: str | None = None,
    public_key_pem: str | None = None,
) -> dict[str, Any]:
    """Validates `EDGE_LICENSE_LEASE_TOKEN` cryptographic signature, claims, 14-day cap, and expiry.

    Raises `EdgeLicenseLeaseError` if the lease is missing, unsigned/forged, malformed,
    non-ACTIVE, exceeds the 14-day cap, mismatches the configured tenant slug, or has expired.
    """
    cleaned = (token or "").strip()
    if not cleaned or cleaned.startswith("CHANGE_ME"):
        raise EdgeLicenseLeaseError(
            "EDGE_LICENSE_LEASE_TOKEN is missing. Provision a licensed Campus Edge Kit from your Institution Admin Dashboard."
        )

    parts = cleaned.split(".")
    if len(parts) != 3 or any(not p for p in parts):
        raise EdgeLicenseLeaseError("EDGE_LICENSE_LEASE_TOKEN is not a valid signed JWT.")

    try:
        header = _b64url_decode_json(parts[0])
        claims = _b64url_decode_json(parts[1])
    except Exception as exc:
        raise EdgeLicenseLeaseError("Unable to decode EDGE_LICENSE_LEASE_TOKEN payload.") from exc

    if str(header.get("alg") or "").upper() not in {"HS256", "HS384", "HS512", "EDDSA", "RS256", "ES256"}:
        raise EdgeLicenseLeaseError("Unsupported JWT algorithm in EDGE_LICENSE_LEASE_TOKEN.")

    _verify_jwt_signature(
        header=header,
        signing_input=f"{parts[0]}.{parts[1]}".encode("ascii"),
        signature_b64=parts[2],
        signing_secret=signing_secret,
        public_key_pem=public_key_pem,
    )

    if claims.get("token_type") != "edge_license_lease":
        raise EdgeLicenseLeaseError("Invalid token_type in EDGE_LICENSE_LEASE_TOKEN.")

    for req_key in ("tenant_id", "tenant_slug", "plan_code", "subscription_status", "kit_jti", "issued_at", "expires_at"):
        if not claims.get(req_key):
            raise EdgeLicenseLeaseError(f"EDGE_LICENSE_LEASE_TOKEN missing required claim '{req_key}'.")

    if str(claims.get("subscription_status") or "").upper() != "ACTIVE":
        raise EdgeLicenseLeaseError(
            f"Campus Edge lease subscription_status is '{claims.get('subscription_status')}' (expected ACTIVE)."
        )

    if expected_tenant_slug:
        exp_slug = expected_tenant_slug.strip().lower()
        tok_slug = str(claims.get("tenant_slug") or "").strip().lower()
        if exp_slug and tok_slug != exp_slug:
            raise EdgeLicenseLeaseError(
                f"License lease tenant_slug '{tok_slug}' does not match EDGE_TENANT_SLUG '{exp_slug}'."
            )

    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    try:
        issued_dt = datetime.fromisoformat(str(claims["issued_at"]))
        if issued_dt.tzinfo is None:
            issued_dt = issued_dt.replace(tzinfo=timezone.utc)
        expires_dt = datetime.fromisoformat(str(claims["expires_at"]))
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise EdgeLicenseLeaseError("Invalid issued_at / expires_at timestamp in license lease.") from exc

    exp_claim = claims.get("exp")
    if exp_claim is not None:
        try:
            exp_dt = datetime.fromtimestamp(int(exp_claim), tz=timezone.utc)
            if exp_dt < expires_dt:
                expires_dt = exp_dt
        except (TypeError, ValueError) as exc:
            raise EdgeLicenseLeaseError("Invalid exp claim in license lease.") from exc

    lease_span = (expires_dt - issued_dt).total_seconds()
    if lease_span <= 0 or lease_span > (EDGE_LEASE_MAX_SECONDS + 300):
        raise EdgeLicenseLeaseError(
            "EDGE_LICENSE_LEASE_TOKEN exceeds the maximum 14-day offline lease window."
        )

    if now_dt >= expires_dt:
        raise EdgeLicenseLeaseError(
            f"14-day Campus Edge offline license lease expired at {expires_dt.isoformat()}. "
            "Reconnect with an active paid subscription to renew via POST /api/v1/edge-node/renew-lease."
        )

    return {
        **claims,
        "remaining_seconds": int((expires_dt - now_dt).total_seconds()),
    }


def load_active_lease_token(
    *,
    lease_file: Path | None = None,
    env_token: str | None = None,
) -> str:
    """Loads the active lease token, preferring a fresher renewed token persisted in `LICENSE_LEASE.json`."""
    lf = lease_file if lease_file is not None else EDGE_LICENSE_LEASE_FILE
    candidates: list[str] = []

    if lf.is_file():
        try:
            data = json.loads(lf.read_text(encoding="utf-8"))
            file_tok = str(data.get("lease_token") or "").strip()
            if file_tok:
                candidates.append(file_tok)
        except (OSError, ValueError, TypeError):
            pass

    raw_env = (env_token if env_token is not None else os.getenv("EDGE_LICENSE_LEASE_TOKEN", EDGE_LICENSE_LEASE_TOKEN)).strip()
    if raw_env and not raw_env.startswith("CHANGE_ME"):
        candidates.append(raw_env)

    if not candidates:
        raise EdgeLicenseLeaseError(
            "No EDGE_LICENSE_LEASE_TOKEN found in LICENSE_LEASE.json or environment."
        )

    # Pick the candidate with the latest valid expiration timestamp
    best_tok: str | None = None
    best_exp: float = -1.0
    last_err: Exception | None = None
    for cand in candidates:
        try:
            claims = verify_offline_lease_token(cand, expected_tenant_slug=None)
            exp_ts = datetime.fromisoformat(str(claims["expires_at"])).timestamp()
            if exp_ts > best_exp:
                best_exp = exp_ts
                best_tok = cand
        except EdgeLicenseLeaseError as exc:
            last_err = exc

    if best_tok is not None:
        return best_tok
    if last_err is not None:
        raise last_err
    return candidates[0]


def persist_renewed_lease(
    renewed_payload: dict[str, Any],
    *,
    lease_file: Path | None = None,
) -> None:
    """Persists a renewed 14-day lease token into `LICENSE_LEASE.json`."""
    lf = lease_file if lease_file is not None else EDGE_LICENSE_LEASE_FILE
    lf.parent.mkdir(parents=True, exist_ok=True)
    lf.write_text(
        json.dumps(
            {
                "license_format": "eduerp-campus-edge-lease-v1",
                "tenant_id": renewed_payload.get("tenant_id"),
                "tenant_slug": renewed_payload.get("tenant_slug"),
                "plan_code": renewed_payload.get("plan_code"),
                "subscription_status": renewed_payload.get("subscription_status", "ACTIVE"),
                "kit_jti": renewed_payload.get("kit_jti"),
                "issued_by_email": renewed_payload.get("issued_by_email"),
                "issued_at": renewed_payload.get("issued_at"),
                "expires_at": renewed_payload.get("expires_at"),
                "lease_duration_days": int(renewed_payload.get("lease_duration_days", 14)),
                "lease_token": renewed_payload["lease_token"],
                "renewed_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


async def renew_lease_with_cloud(
    client: httpx.AsyncClient,
    current_token: str,
    *,
    renew_url: str | None = None,
    tenant_slug: str | None = None,
    edge_node_id: str | None = None,
    lease_file: Path | None = None,
) -> tuple[str | None, int]:
    """Attempts to renew the 14-day offline lease with Cloud `POST /api/v1/edge-node/renew-lease`.

    Returns `(new_token, http_status)`:
      - `200`: Lease renewed and persisted locally.
      - `402` / `403`: Cloud subscription expired/suspended/past_due — lease NOT extended.
      - `0`: Offline / network unreachable — caller continues only while local 14-day lease is valid.
    """
    url = renew_url or EDGE_LEASE_RENEW_URL
    slug = (tenant_slug or EDGE_TENANT_SLUG).strip().lower()
    node_id = (edge_node_id or EDGE_NODE_ID).strip()

    try:
        res = await client.post(
            url,
            json={
                "lease_token": current_token,
                "edge_node_id": node_id,
                "software_version": os.getenv("EDGE_SOFTWARE_VERSION", "2.8.0"),
            },
            headers={
                "X-Tenant-Slug": slug,
                "X-Edge-Node-Id": node_id,
                "X-Edge-License-Lease": current_token,
            },
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        logger.info("[EDGE LEASE] Cloud unreachable for lease renewal (offline mode): %s", exc)
        return None, 0

    if res.status_code == 200:
        data = res.json()
        new_token = str(data.get("lease_token") or "").strip()
        if new_token:
            verify_offline_lease_token(new_token, expected_tenant_slug=slug)
            persist_renewed_lease(data, lease_file=lease_file)
            logger.info(
                "[EDGE LEASE] Renewed 14-day offline lease (kit_jti=%s, expires_at=%s)",
                data.get("kit_jti"),
                data.get("expires_at"),
            )
            return new_token, 200
        return None, 500

    if res.status_code in (402, 403):
        logger.error(
            "[EDGE LEASE] Cloud REFUSED lease renewal (HTTP %d — subscription EXPIRED/SUSPENDED/PAST_DUE). "
            "Offline operation will halt automatically when the current 14-day lease expires.",
            res.status_code,
        )
        return None, res.status_code

    logger.warning("[EDGE LEASE] Unexpected lease renewal response: HTTP %d", res.status_code)
    return None, res.status_code


def _read_last_pulled_seq() -> int:
    if not STATE_FILE.is_file():
        return 0
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return max(0, int(data.get("last_pulled_seq", 0)))
    except (OSError, ValueError, TypeError):
        return 0


def _write_last_pulled_seq(seq_no: int) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(
            {
                "edge_node_id": EDGE_NODE_ID,
                "last_pulled_seq": int(seq_no),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


async def _apply_cloud_delta_events(
    session: AsyncSession,
    server_events: list[dict[str, Any]],
) -> int:
    """Applies pulled Cloud/peer delta events idempotently to the local Edge PostgreSQL database."""
    applied_count = 0
    for ev in server_events:
        event_id = str(ev.get("event_id") or "")
        entity_table = str(ev.get("entity_table") or "")
        entity_id = str(ev.get("entity_id") or "")
        origin = str(ev.get("origin_node_id") or "CLOUD")
        payload = ev.get("payload")
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not event_id or not entity_table or not isinstance(payload, dict):
            continue

        already = (
            await session.execute(
                text("SELECT 1 FROM processed_sync_events WHERE event_id = :eid LIMIT 1"),
                {"eid": event_id},
            )
        ).scalar_one_or_none()
        if already is not None:
            continue

        if entity_table == "payment_receipts":
            inserted = (
                await session.execute(
                    text(
                        """
                        INSERT INTO payment_receipts (
                            id, receipt_no, invoice_id, student_id, amount, payment_method,
                            external_reference, verification_status,
                            currency_code, fx_rate_used, base_currency_amount,
                            idempotency_key, origin_node_id
                        )
                        VALUES (
                            :id, :receipt_no, :invoice_id, :student_id, :amount, :payment_method,
                            :external_reference, :verification_status,
                            :currency_code, :fx_rate_used, :base_currency_amount,
                            :idempotency_key, :origin_node_id
                        )
                        ON CONFLICT DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "id": entity_id,
                        "receipt_no": str(payload.get("receipt_no") or f"CLD-{entity_id[:8]}"),
                        "invoice_id": str(payload["invoice_id"]),
                        "student_id": str(payload["student_id"]),
                        "amount": payload["amount"],
                        "payment_method": str(payload.get("payment_method") or "ONLINE_GATEWAY"),
                        "external_reference": payload.get("external_reference"),
                        "verification_status": str(payload.get("verification_status") or "VERIFIED"),
                        "currency_code": str(payload.get("currency_code") or "YER").upper(),
                        "fx_rate_used": payload.get("fx_rate_used", 1.0),
                        "base_currency_amount": payload.get("base_currency_amount", payload["amount"]),
                        "idempotency_key": str(payload.get("idempotency_key") or event_id),
                        "origin_node_id": origin,
                    },
                )
            ).scalar_one_or_none()
            if inserted is not None and str(payload.get("verification_status") or "VERIFIED") == "VERIFIED":
                delta_amt = payload.get("base_currency_amount", payload["amount"])
                await session.execute(
                    text(
                        """
                        UPDATE student_invoices
                        SET paid_amount = LEAST(net_amount, paid_amount + :amt),
                            status = CASE
                                WHEN paid_amount + :amt >= net_amount THEN 'PAID'
                                ELSE 'PARTIALLY_PAID'
                            END,
                            updated_at = NOW()
                        WHERE id = :iid
                        """
                    ),
                    {"amt": delta_amt, "iid": str(payload["invoice_id"])},
                )
        elif entity_table == "inventory_transactions":
            delta = int(payload.get("stock_delta", 0))
            inserted = (
                await session.execute(
                    text(
                        """
                        INSERT INTO inventory_transactions (
                            id, item_id, campus_id, tx_type, stock_delta, unit_price, notes
                        )
                        VALUES (:id, :item_id, :campus_id, :tx_type, :delta, :unit_price, :notes)
                        ON CONFLICT (id) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "id": entity_id,
                        "item_id": str(payload["item_id"]),
                        "campus_id": str(payload["campus_id"]),
                        "tx_type": str(payload["tx_type"]),
                        "delta": delta,
                        "unit_price": payload.get("unit_price", 0),
                        "notes": payload.get("notes"),
                    },
                )
            ).scalar_one_or_none()
            if inserted is not None:
                await session.execute(
                    text(
                        """
                        UPDATE inventory_items
                        SET quantity_on_hand = GREATEST(0, quantity_on_hand + :delta)
                        WHERE id = :iid
                        """
                    ),
                    {"delta": delta, "iid": str(payload["item_id"])},
                )
        elif entity_table == "student_attendance":
            await session.execute(
                text(
                    """
                    INSERT INTO student_attendance (
                        id, campus_id, student_id, section_id, attendance_date,
                        status, capture_method, notes
                    )
                    VALUES (
                        :id, :campus_id, :student_id, :section_id, :attendance_date,
                        :status, :capture_method, :notes
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        notes = COALESCE(EXCLUDED.notes, student_attendance.notes),
                        updated_at = NOW()
                    WHERE student_attendance.updated_at IS NULL
                       OR EXCLUDED.updated_at >= student_attendance.updated_at
                    """
                ),
                {
                    "id": entity_id,
                    "campus_id": str(payload["campus_id"]),
                    "student_id": str(payload["student_id"]),
                    "section_id": str(payload["section_id"]),
                    "attendance_date": str(payload["attendance_date"])[:10],
                    "status": str(payload["status"]).upper(),
                    "capture_method": str(payload.get("capture_method") or "MANUAL").upper(),
                    "notes": payload.get("notes"),
                },
            )

        await session.execute(
            text(
                """
                INSERT INTO processed_sync_events (event_id, edge_node_id, entity_table)
                VALUES (:eid, :origin, :tbl)
                ON CONFLICT (event_id) DO NOTHING
                """
            ),
            {"eid": event_id, "origin": origin, "tbl": entity_table},
        )
        applied_count += 1
    return applied_count


async def sync_once(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    lease_token: str | None = None,
) -> dict[str, Any]:
    """Executes one deterministic push/pull sync cycle with active 14-day license lease enforcement."""
    if not EDGE_SYNC_TOKEN:
        raise RuntimeError("EDGE_SYNC_TOKEN is required to authenticate with Cloud sync.")

    active_lease = (lease_token or load_active_lease_token()).strip()
    verify_offline_lease_token(active_lease, expected_tenant_slug=EDGE_TENANT_SLUG)

    rows = (
        await session.execute(
            text(
                """
                SELECT
                    id::text AS event_id,
                    seq_no,
                    entity_table,
                    entity_id::text AS entity_id,
                    operation,
                    payload,
                    created_at
                FROM outbox_sync_events
                WHERE synced_at IS NULL
                ORDER BY seq_no ASC
                LIMIT :batch_size
                """
            ),
            {"batch_size": SYNC_BATCH_SIZE},
        )
    ).mappings().all()

    last_pulled_seq = _read_last_pulled_seq()
    events_payload = [
        {
            "event_id": r["event_id"],
            "seq_no": int(r["seq_no"]),
            "entity_table": r["entity_table"],
            "entity_id": r["entity_id"],
            "operation": r["operation"],
            "timestamp": (
                r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"])
            ),
            "payload": r["payload"] if isinstance(r["payload"], dict) else json.loads(r["payload"]),
        }
        for r in rows
    ]

    request_body = {
        "edge_node_id": EDGE_NODE_ID,
        "last_pulled_seq": last_pulled_seq,
        "software_version": os.getenv("EDGE_SOFTWARE_VERSION", "2.8.0"),
        "events": events_payload,
    }

    response = await client.post(
        CLOUD_SYNC_URL,
        json=request_body,
        headers={
            "Authorization": f"Bearer {EDGE_SYNC_TOKEN}",
            "X-Edge-Node-Id": EDGE_NODE_ID,
            "X-Tenant-Slug": EDGE_TENANT_SLUG,
            "X-Edge-License-Lease": active_lease,
        },
        timeout=30.0,
    )
    if response.status_code == 402:
        logger.error(
            "[EDGE SYNC] Cloud sync push rejected (HTTP 402 Payment Required): %s",
            response.text[:300],
        )
        response.raise_for_status()
    response.raise_for_status()
    result: dict[str, Any] = response.json()

    rejected_events = list(result.get("rejected_events") or [])
    if rejected_events:
        quarantine_path = Path(os.getenv("EDGE_QUARANTINE_FILE", "/var/lib/school-erp/edge_quarantined_events.jsonl"))
        try:
            quarantine_path.parent.mkdir(parents=True, exist_ok=True)
            with quarantine_path.open("a", encoding="utf-8") as qf:
                ts_now = datetime.now(timezone.utc).isoformat()
                for rej in rejected_events:
                    qf.write(json.dumps({"quarantined_at": ts_now, "event": rej}, ensure_ascii=False) + "\n")
            os.chmod(quarantine_path, 0o600)
        except OSError as qexc:
            logger.error("[EDGE SYNC] Failed to write quarantined events file: %s", qexc)
        logger.warning("[EDGE SYNC] Quarantined %d rejected event(s) for operator review.", len(rejected_events))

    acknowledged_ids = list(
        set(result.get("accepted_event_ids", [])) | set(result.get("duplicate_event_ids", []))
    )
    if acknowledged_ids:
        await session.execute(
            text(
                """
                UPDATE outbox_sync_events
                SET synced_at = NOW()
                WHERE id = ANY(CAST(:event_ids AS uuid[]))
                """
            ),
            {"event_ids": acknowledged_ids},
        )

    server_events = result.get("server_events", [])
    applied_delta = await _apply_cloud_delta_events(session, server_events)

    if acknowledged_ids or applied_delta > 0:
        await session.commit()

    new_pulled_seq = int(result.get("new_last_pulled_seq", last_pulled_seq))
    if new_pulled_seq > last_pulled_seq:
        _write_last_pulled_seq(new_pulled_seq)

    logger.info(
        "[EDGE SYNC] pushed=%d accepted=%d duplicates=%d conflicts=%d pulled_delta=%d applied_delta=%d watermark=%d",
        len(events_payload),
        len(result.get("accepted_event_ids", [])),
        len(result.get("duplicate_event_ids", [])),
        len(result.get("conflicts_resolved", [])),
        len(server_events),
        applied_delta,
        new_pulled_seq,
    )
    return result


async def run_forever() -> None:
    # 1. Fail-fast startup verification of the 14-day Offline License Lease JWT
    active_lease_token = load_active_lease_token()
    claims = verify_offline_lease_token(active_lease_token, expected_tenant_slug=EDGE_TENANT_SLUG)
    logger.info(
        "[EDGE LEASE] Verified active lease for tenant=%s plan=%s kit_jti=%s expires_at=%s",
        claims["tenant_slug"],
        claims["plan_code"],
        claims["kit_jti"],
        claims["expires_at"],
    )

    engine = create_async_engine(
        EDGE_TENANT_DB_URL,
        pool_pre_ping=True,
        pool_size=3,
        connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
    )
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    last_renew_attempt = 0.0
    async with httpx.AsyncClient(follow_redirects=False) as client:
        try:
            while True:
                # 2. Enforce 14-day offline lease window on every iteration; halt immediately upon expiry
                verify_offline_lease_token(active_lease_token, expected_tenant_slug=EDGE_TENANT_SLUG)

                # 3. Attempt periodic cloud lease renewal via POST /api/v1/edge-node/renew-lease
                now_mono = time.monotonic()
                if last_renew_attempt == 0.0 or (now_mono - last_renew_attempt) >= EDGE_LEASE_RENEW_INTERVAL_SECONDS:
                    last_renew_attempt = now_mono
                    renewed_token, renew_status = await renew_lease_with_cloud(
                        client,
                        active_lease_token,
                        renew_url=EDGE_LEASE_RENEW_URL,
                        tenant_slug=EDGE_TENANT_SLUG,
                        edge_node_id=EDGE_NODE_ID,
                    )
                    if renewed_token and renew_status == 200:
                        active_lease_token = renewed_token
                    elif renew_status in (402, 403):
                        # Re-verify current lease immediately; once the 14-day lease expires, agent halts
                        verify_offline_lease_token(active_lease_token, expected_tenant_slug=EDGE_TENANT_SLUG)

                try:
                    async with session_maker() as session:
                        await sync_once(session, client, lease_token=active_lease_token)
                except EdgeLicenseLeaseError:
                    raise
                except Exception as exc:
                    logger.warning("[EDGE SYNC] Cycle deferred (offline or error): %s", exc)
                await asyncio.sleep(SYNC_INTERVAL_SECONDS)
        finally:
            await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(run_forever())
    except EdgeLicenseLeaseError as exc:
        logger.critical("[EDGE LEASE HALT] %s", exc)
        sys.exit(2)
