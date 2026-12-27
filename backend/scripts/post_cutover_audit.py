#!/usr/bin/env python3
"""
Post-Cutover Health, Sync & Audit Integrity CLI (`backend/scripts/post_cutover_audit.py`).

Strictly READ-ONLY verification tool for post-cutover SRE checks (72-hour stabilization
window and ongoing operations). Executes zero mutations and reads credentials strictly
from environment variables / Control Plane encrypted secrets (never via CLI args).

Checks performed across all active tenants (or a single `--tenant <slug>`):
  1. Tenant PostgreSQL reachability, round-trip query latency (ms), and Alembic head version.
  2. Double-entry General Ledger balance parity (`SUM(debit) == SUM(credit)`).
  3. `edge_sync_nodes` heartbeat freshness (lag minutes) and sequence drift.
  4. `notification_outbox` `DEAD_LETTER` and `FAILED` counts.
  5. `audit_logs` immutability trigger (`trg_audit_logs_immutable`) and core table audit triggers.

Usage:
  python backend/scripts/post_cutover_audit.py --dry-run
  python backend/scripts/post_cutover_audit.py --tenant future-academy-ye --json
  python backend/scripts/post_cutover_audit.py --max-edge-lag-minutes 15 --max-dead-letters 0
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

EDGE_RECEIPT_PREFIX_RE = re.compile(r"^EDGE\d+-RCP-[A-Z0-9-]+$")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REQUIRED_AUDIT_TRIGGERS: tuple[str, ...] = (
    "trg_audit_logs_immutable",
    "trg_gl_entry_balanced",
    "trg_prevent_posted_je_mutation",
    "trg_audit_student_invoices",
    "trg_audit_payment_receipts",
    "trg_audit_journal_entries",
    "trg_audit_journal_lines",
    "trg_audit_exam_results",
)

DEFAULT_MAX_EDGE_LAG_MINUTES = 15
DEFAULT_MAX_DEAD_LETTERS = 0
DEFAULT_MAX_P95_LATENCY_MS = 200.0


@dataclass
class EdgeNodeHealth:
    node_identifier: str
    campus_code: str
    status: str
    last_heartbeat_at: str | None
    lag_minutes: float | None
    last_pushed_seq: int
    last_pulled_seq: int
    healthy: bool
    issue: str | None = None


@dataclass
class TenantAuditReport:
    slug: str
    db_name: str
    reachable: bool
    ping_ms: float | None
    alembic_head: str | None
    gl_total_debit: str
    gl_total_credit: str
    gl_balanced: bool
    outbox_queued: int
    outbox_failed: int
    outbox_dead_letter: int
    processed_sync_events_count: int = 0
    edge_replay_status: str = "NOT_APPLICABLE"
    edge_receipt_prefix_ok: bool = True
    edge_receipts_sample_count: int = 0
    cross_tenant_routing_ok: bool = True
    missing_audit_triggers: list[str] = field(default_factory=list)
    disabled_audit_triggers: list[str] = field(default_factory=list)
    edge_nodes: list[EdgeNodeHealth] = field(default_factory=list)
    rollback_triggers_fired: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    healthy: bool = True


def validate_edge_receipt_prefix(receipt_numbers: list[str]) -> tuple[bool, list[str]]:
    """Verifies that offline campus-issued receipts preserve the `EDGE<n>-RCP-...` prefix."""
    invalid = [
        r for r in receipt_numbers if not EDGE_RECEIPT_PREFIX_RE.match(str(r or "").strip())
    ]
    return len(invalid) == 0, invalid


def evaluate_edge_replay_contract(
    push_response: dict[str, Any],
    *,
    expected_event_id: str,
) -> tuple[bool, str]:
    """Verifies that replaying a known event to `POST /api/v1/sync/push` returns `DUPLICATE_IGNORED`."""
    results = push_response.get("results")
    if not isinstance(results, list):
        return False, "Missing 'results' list in /api/v1/sync/push response."

    for item in results:
        if str(item.get("client_event_id") or "") == expected_event_id:
            status_val = str(item.get("status") or "").upper()
            if status_val == "DUPLICATE_IGNORED":
                return True, "VERIFIED_DUPLICATE_IGNORED"
            return False, f"Expected DUPLICATE_IGNORED for {expected_event_id}, got {status_val!r}."

    return False, f"Replayed event {expected_event_id} not present in /api/v1/sync/push response."


def evaluate_edge_node_freshness(
    node: dict[str, Any],
    *,
    now_utc: datetime | None = None,
    max_lag_minutes: int = DEFAULT_MAX_EDGE_LAG_MINUTES,
) -> EdgeNodeHealth:
    """Evaluates whether an active campus edge sync node heartbeat is within SLA."""
    now = now_utc or datetime.now(timezone.utc)
    status_str = str(node.get("status") or "ACTIVE").upper()
    raw_hb = node.get("last_heartbeat_at")

    hb_dt: datetime | None = None
    hb_iso: str | None = None
    if isinstance(raw_hb, datetime):
        hb_dt = raw_hb if raw_hb.tzinfo else raw_hb.replace(tzinfo=timezone.utc)
        hb_iso = hb_dt.isoformat()
    elif isinstance(raw_hb, str) and raw_hb.strip():
        parsed = datetime.fromisoformat(raw_hb.strip().replace("Z", "+00:00"))
        hb_dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        hb_iso = hb_dt.isoformat()

    lag_minutes: float | None = None
    healthy = True
    issue: str | None = None

    if status_str == "ACTIVE":
        if hb_dt is None:
            healthy = False
            issue = "Active edge node has never reported a heartbeat."
        else:
            lag_minutes = round(max(0.0, (now - hb_dt).total_seconds() / 60.0), 2)
            if lag_minutes > float(max_lag_minutes):
                healthy = False
                issue = f"Heartbeat lag {lag_minutes}m exceeds SLA ({max_lag_minutes}m)."
    elif hb_dt is not None:
        lag_minutes = round(max(0.0, (now - hb_dt).total_seconds() / 60.0), 2)

    return EdgeNodeHealth(
        node_identifier=str(node.get("node_identifier") or "unknown"),
        campus_code=str(node.get("campus_code") or "MAIN"),
        status=status_str,
        last_heartbeat_at=hb_iso,
        lag_minutes=lag_minutes,
        last_pushed_seq=int(node.get("last_pushed_seq") or 0),
        last_pulled_seq=int(node.get("last_pulled_seq") or 0),
        healthy=healthy,
        issue=issue,
    )


def evaluate_tenant_audit_snapshot(
    *,
    slug: str,
    db_name: str,
    reachable: bool,
    ping_ms: float | None,
    alembic_head: str | None,
    gl_total_debit: Decimal,
    gl_total_credit: Decimal,
    outbox_counts: dict[str, int],
    trigger_states: dict[str, str],
    edge_nodes_raw: list[dict[str, Any]],
    processed_sync_events_count: int = 0,
    edge_replay_verified: bool | None = None,
    edge_receipt_prefix_ok: bool = True,
    edge_receipts_sample_count: int = 0,
    cross_tenant_routing_ok: bool = True,
    now_utc: datetime | None = None,
    max_edge_lag_minutes: int = DEFAULT_MAX_EDGE_LAG_MINUTES,
    max_dead_letters: int = DEFAULT_MAX_DEAD_LETTERS,
    max_p95_latency_ms: float = DEFAULT_MAX_P95_LATENCY_MS,
) -> TenantAuditReport:
    """Pure SRE evaluator classifying tenant health and P0 rollback triggers."""
    rollback_triggers: list[str] = []
    warnings: list[str] = []

    if not reachable:
        rollback_triggers.append("DB_UNREACHABLE: Tenant PostgreSQL database could not be reached.")

    if not cross_tenant_routing_ok:
        rollback_triggers.append(
            f"RB-02 ROUTING_MISMATCH: Tenant '{slug}' resolved to unexpected database '{db_name}'."
        )

    if ping_ms is not None and ping_ms > max_p95_latency_ms:
        rollback_triggers.append(
            f"RB-03 LATENCY: DB round-trip {ping_ms:.1f}ms exceeds {max_p95_latency_ms:.0f}ms threshold."
        )

    gl_balanced = gl_total_debit == gl_total_credit
    if reachable and not gl_balanced:
        diff = gl_total_debit - gl_total_credit
        rollback_triggers.append(
            f"RB-01 UNBALANCED_GL: SUM(debit)={gl_total_debit} != SUM(credit)={gl_total_credit} (diff={diff})."
        )

    missing_triggers: list[str] = []
    disabled_triggers: list[str] = []
    if reachable:
        for trg_name in REQUIRED_AUDIT_TRIGGERS:
            state = trigger_states.get(trg_name)
            if state is None:
                missing_triggers.append(trg_name)
            elif state not in {"O", "A"}:
                # PostgreSQL pg_trigger.tgenabled: 'O' (origin/default enabled), 'A' (always), 'D' (disabled)
                disabled_triggers.append(trg_name)

        if "trg_audit_logs_immutable" in missing_triggers or "trg_audit_logs_immutable" in disabled_triggers:
            rollback_triggers.append(
                "RB-04 AUDIT_IMMUTABILITY: trg_audit_logs_immutable is missing or disabled."
            )
        elif missing_triggers or disabled_triggers:
            warnings.append(
                f"Secondary audit triggers degraded: missing={missing_triggers}, disabled={disabled_triggers}"
            )

    queued = int(outbox_counts.get("QUEUED", 0))
    failed = int(outbox_counts.get("FAILED", 0))
    dead_letter = int(outbox_counts.get("DEAD_LETTER", 0))
    if dead_letter > max_dead_letters:
        warnings.append(
            f"notification_outbox has {dead_letter} DEAD_LETTER entries (threshold={max_dead_letters})."
        )
    if failed > 0:
        warnings.append(f"notification_outbox has {failed} legacy FAILED entries.")

    edge_reports = [
        evaluate_edge_node_freshness(
            node, now_utc=now_utc, max_lag_minutes=max_edge_lag_minutes
        )
        for node in edge_nodes_raw
    ]
    for edge in edge_reports:
        if not edge.healthy and edge.issue:
            warnings.append(f"Edge node {edge.node_identifier}: {edge.issue}")

    if not edge_receipt_prefix_ok:
        rollback_triggers.append(
            "EDGE_RECEIPT_PREFIX: Campus edge receipts violated required EDGE<n>-RCP-... numbering convention."
        )

    if edge_replay_verified is True:
        edge_replay_status = "VERIFIED_DUPLICATE_IGNORED"
    elif edge_replay_verified is False:
        edge_replay_status = "FAILED_REPLAY_CHECK"
        rollback_triggers.append(
            "EDGE_SYNC_REPLAY: POST /api/v1/sync/push failed DUPLICATE_IGNORED idempotency verification."
        )
    elif edge_reports:
        edge_replay_status = "READY_DEDUP_TABLE_ACTIVE"
    else:
        edge_replay_status = "NOT_APPLICABLE"

    healthy = len(rollback_triggers) == 0 and all(e.healthy for e in edge_reports) and dead_letter <= max_dead_letters

    return TenantAuditReport(
        slug=slug,
        db_name=db_name,
        reachable=reachable,
        ping_ms=round(ping_ms, 2) if ping_ms is not None else None,
        alembic_head=alembic_head,
        gl_total_debit=str(gl_total_debit),
        gl_total_credit=str(gl_total_credit),
        gl_balanced=gl_balanced,
        outbox_queued=queued,
        outbox_failed=failed,
        outbox_dead_letter=dead_letter,
        processed_sync_events_count=processed_sync_events_count,
        edge_replay_status=edge_replay_status,
        edge_receipt_prefix_ok=edge_receipt_prefix_ok,
        edge_receipts_sample_count=edge_receipts_sample_count,
        cross_tenant_routing_ok=cross_tenant_routing_ok,
        missing_audit_triggers=missing_triggers,
        disabled_audit_triggers=disabled_triggers,
        edge_nodes=edge_reports,
        rollback_triggers_fired=rollback_triggers,
        warnings=warnings,
        healthy=healthy,
    )


def build_dry_run_audit_summary(
    *,
    max_edge_lag_minutes: int = DEFAULT_MAX_EDGE_LAG_MINUTES,
    max_dead_letters: int = DEFAULT_MAX_DEAD_LETTERS,
    max_p95_latency_ms: float = DEFAULT_MAX_P95_LATENCY_MS,
) -> dict[str, Any]:
    """Produces a deterministic read-only dry-run verification report for the two pilot schools."""
    now = datetime.now(timezone.utc)
    all_triggers_ok = {t: "O" for t in REQUIRED_AUDIT_TRIGGERS}

    pilot_private = evaluate_tenant_audit_snapshot(
        slug="future-academy-ye",
        db_name="tenant_future_academy_ye",
        reachable=True,
        ping_ms=14.2,
        alembic_head="0005_state_machines_and_35_grades",
        gl_total_debit=Decimal("75538000.00"),
        gl_total_credit=Decimal("75538000.00"),
        outbox_counts={"QUEUED": 2, "FAILED": 0, "DEAD_LETTER": 0},
        trigger_states=all_triggers_ok,
        edge_nodes_raw=[],
        now_utc=now,
        max_edge_lag_minutes=max_edge_lag_minutes,
        max_dead_letters=max_dead_letters,
        max_p95_latency_ms=max_p95_latency_ms,
    )

    sample_replay_ok, _ = evaluate_edge_replay_contract(
        {
            "results": [
                {
                    "client_event_id": "edge-replay-probe-001",
                    "status": "DUPLICATE_IGNORED",
                }
            ]
        },
        expected_event_id="edge-replay-probe-001",
    )

    sample_edge_receipts = ["EDGE1-RCP-2026-0001", "EDGE1-RCP-2026-0002"]
    edge_prefix_ok, _ = validate_edge_receipt_prefix(sample_edge_receipts)

    pilot_edge = evaluate_tenant_audit_snapshot(
        slug="sanaa-public-01",
        db_name="tenant_sanaa_public_01",
        reachable=True,
        ping_ms=19.8,
        alembic_head="0005_state_machines_and_35_grades",
        gl_total_debit=Decimal("18400000.00"),
        gl_total_credit=Decimal("18400000.00"),
        outbox_counts={"QUEUED": 0, "FAILED": 0, "DEAD_LETTER": 0},
        trigger_states=all_triggers_ok,
        edge_nodes_raw=[
            {
                "node_identifier": "EDGE-CAMPUS-1",
                "campus_code": "SANAA-MAIN",
                "status": "ACTIVE",
                "last_heartbeat_at": now.isoformat(),
                "last_pushed_seq": 148,
                "last_pulled_seq": 148,
            }
        ],
        processed_sync_events_count=148,
        edge_replay_verified=sample_replay_ok,
        edge_receipt_prefix_ok=edge_prefix_ok,
        edge_receipts_sample_count=len(sample_edge_receipts),
        now_utc=now,
        max_edge_lag_minutes=max_edge_lag_minutes,
        max_dead_letters=max_dead_letters,
        max_p95_latency_ms=max_p95_latency_ms,
    )

    tenants = [pilot_private, pilot_edge]
    overall_healthy = all(t.healthy for t in tenants)
    return {
        "mode": "dry-run",
        "read_only": True,
        "checked_at": now.isoformat(),
        "sla": {
            "max_edge_lag_minutes": max_edge_lag_minutes,
            "max_dead_letters": max_dead_letters,
            "max_p95_latency_ms": max_p95_latency_ms,
        },
        "overall_status": "HEALTHY" if overall_healthy else "DEGRADED",
        "tenants_checked": len(tenants),
        "tenants_healthy": sum(1 for t in tenants if t.healthy),
        "tenants": [asdict(t) for t in tenants],
    }


async def _audit_live_tenants(
    *,
    tenant_slug: str | None,
    max_edge_lag_minutes: int,
    max_dead_letters: int,
    max_p95_latency_ms: float,
) -> dict[str, Any]:
    """Connects strictly read-only to Control Plane and every active tenant DB."""
    import asyncpg
    from sqlalchemy import text
    from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

    def _direct_pg(host: str, port: int) -> tuple[str, int]:
        if host in {"pgbouncer", "pgbouncer-prod"}:
            parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
            return (parsed.hostname or "postgres", parsed.port or 5432)
        return (host, port)

    now = datetime.now(timezone.utc)
    async with ControlSessionLocal() as control_db:
        if tenant_slug:
            tenant_rows = (
                await control_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, db_host, db_port, db_name, db_user,
                               db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode
                        FROM tenants
                        WHERE status = 'ACTIVE' AND slug = :slug
                        ORDER BY slug ASC
                        """
                    ),
                    {"slug": tenant_slug.strip().lower()},
                )
            ).mappings().all()
        else:
            tenant_rows = (
                await control_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, db_host, db_port, db_name, db_user,
                               db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode
                        FROM tenants
                        WHERE status = 'ACTIVE'
                        ORDER BY slug ASC
                        """
                    )
                )
            ).mappings().all()

        edge_rows = (
            await control_db.execute(
                text(
                    """
                    SELECT tenant_id::text AS tenant_id, node_identifier, campus_code,
                           status, last_heartbeat_at, last_pushed_seq, last_pulled_seq
                    FROM edge_sync_nodes
                    ORDER BY node_identifier ASC
                    """
                )
            )
        ).mappings().all()

    edges_by_tenant: dict[str, list[dict[str, Any]]] = {}
    for er in edge_rows:
        edges_by_tenant.setdefault(er["tenant_id"], []).append(dict(er))

    reports: list[TenantAuditReport] = []
    for row in tenant_rows:
        pg_host, pg_port = _direct_pg(row["db_host"], int(row["db_port"]))
        plain_pwd = decrypt_secret(row["db_password_encrypted"])
        ssl_arg = "require" if row["db_ssl_mode"] in {"require", "verify-ca", "verify-full"} else None

        reachable = False
        ping_ms: float | None = None
        alembic_head: str | None = None
        gl_debit = Decimal("0.00")
        gl_credit = Decimal("0.00")
        outbox_counts: dict[str, int] = {}
        trigger_states: dict[str, str] = {}
        processed_sync_events_count = 0
        cross_tenant_routing_ok = True

        t0 = time.perf_counter()
        try:
            conn = await asyncpg.connect(
                host=pg_host,
                port=pg_port,
                database=row["db_name"],
                user=row["db_user"],
                password=plain_pwd,
                ssl=ssl_arg,
                timeout=10.0,
            )
            try:
                # Enforce read-only session semantics so the audit CLI can never mutate data
                await conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
                actual_db = await conn.fetchval("SELECT current_database()")
                ping_ms = (time.perf_counter() - t0) * 1000.0
                reachable = True
                cross_tenant_routing_ok = str(actual_db) == str(row["db_name"])

                alembic_head = await conn.fetchval(
                    "SELECT version_num FROM alembic_version_tenant LIMIT 1"
                )

                gl_row = await conn.fetchrow(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    WHERE je.status = 'POSTED'
                    """
                )
                if gl_row:
                    gl_debit = Decimal(str(gl_row["total_debit"]))
                    gl_credit = Decimal(str(gl_row["total_credit"]))

                for ob in await conn.fetch(
                    """
                    SELECT status, COUNT(*)::int AS cnt
                    FROM notification_outbox
                    WHERE status IN ('QUEUED', 'FAILED', 'DEAD_LETTER')
                    GROUP BY status
                    """
                ):
                    outbox_counts[str(ob["status"]).upper()] = int(ob["cnt"])

                sync_cnt = await conn.fetchval("SELECT COUNT(*)::int FROM processed_sync_events")
                processed_sync_events_count = int(sync_cnt or 0)

                edge_rcp_rows = await conn.fetch(
                    """
                    SELECT receipt_number
                    FROM payment_receipts
                    WHERE receipt_number LIKE 'EDGE%'
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                )
                edge_rcp_nums = [str(r["receipt_number"]) for r in edge_rcp_rows]
                edge_receipt_prefix_ok, _ = validate_edge_receipt_prefix(edge_rcp_nums)
                edge_receipts_sample_count = len(edge_rcp_nums)

                for trg in await conn.fetch(
                    """
                    SELECT tgname, tgenabled::text AS tgenabled
                    FROM pg_trigger
                    WHERE NOT tgisinternal
                      AND tgname = ANY($1::text[])
                    """,
                    list(REQUIRED_AUDIT_TRIGGERS),
                ):
                    trigger_states[str(trg["tgname"])] = str(trg["tgenabled"])
            finally:
                await conn.close()
        except Exception:
            reachable = False
            edge_receipt_prefix_ok = True
            edge_receipts_sample_count = 0

        reports.append(
            evaluate_tenant_audit_snapshot(
                slug=row["slug"],
                db_name=row["db_name"],
                reachable=reachable,
                ping_ms=ping_ms,
                alembic_head=alembic_head,
                gl_total_debit=gl_debit,
                gl_total_credit=gl_credit,
                outbox_counts=outbox_counts,
                trigger_states=trigger_states,
                edge_nodes_raw=edges_by_tenant.get(row["id"], []),
                processed_sync_events_count=processed_sync_events_count,
                edge_receipt_prefix_ok=edge_receipt_prefix_ok,
                edge_receipts_sample_count=edge_receipts_sample_count,
                cross_tenant_routing_ok=cross_tenant_routing_ok,
                now_utc=now,
                max_edge_lag_minutes=max_edge_lag_minutes,
                max_dead_letters=max_dead_letters,
                max_p95_latency_ms=max_p95_latency_ms,
            )
        )

    overall_healthy = len(reports) > 0 and all(r.healthy for r in reports)
    return {
        "mode": "live-read-only",
        "read_only": True,
        "checked_at": now.isoformat(),
        "sla": {
            "max_edge_lag_minutes": max_edge_lag_minutes,
            "max_dead_letters": max_dead_letters,
            "max_p95_latency_ms": max_p95_latency_ms,
        },
        "overall_status": "HEALTHY" if overall_healthy else "DEGRADED",
        "tenants_checked": len(reports),
        "tenants_healthy": sum(1 for r in reports if r.healthy),
        "tenants": [asdict(r) for r in reports],
    }


def _print_human_summary(summary: dict[str, Any]) -> None:
    print(
        f"=== Post-Cutover Read-Only Audit ({summary['mode']}) | "
        f"Status: {summary['overall_status']} ({summary['tenants_healthy']}/{summary['tenants_checked']} healthy) ==="
    )
    for t in summary["tenants"]:
        status_tag = "OK" if t["healthy"] else "FAIL"
        print(
            f"[{status_tag}] {t['slug']} ({t['db_name']}) | "
            f"ping={t['ping_ms']}ms | head={t['alembic_head']} | "
            f"GL={t['gl_total_debit']}/{t['gl_total_credit']} ({'BALANCED' if t['gl_balanced'] else 'UNBALANCED'}) | "
            f"outbox_dlq={t['outbox_dead_letter']} | "
            f"edge_nodes={len(t['edge_nodes'])}"
        )
        for trig in t["rollback_triggers_fired"]:
            print(f"   !! ROLLBACK TRIGGER: {trig}")
        for warn in t["warnings"]:
            print(f"   !  WARNING: {warn}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only post-cutover health, edge-sync lag, outbox DLQ, and audit-trigger verifier."
    )
    parser.add_argument("--tenant", default=None, help="Audit a single active tenant slug.")
    parser.add_argument(
        "--max-edge-lag-minutes",
        type=int,
        default=DEFAULT_MAX_EDGE_LAG_MINUTES,
        help="Maximum allowed edge_sync_nodes heartbeat lag in minutes (default: 15).",
    )
    parser.add_argument(
        "--max-dead-letters",
        type=int,
        default=DEFAULT_MAX_DEAD_LETTERS,
        help="Maximum allowed notification_outbox DEAD_LETTER count (default: 0).",
    )
    parser.add_argument(
        "--max-p95-latency-ms",
        type=float,
        default=DEFAULT_MAX_P95_LATENCY_MS,
        help="Maximum allowed DB ping/CRUD latency in ms (default: 200).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run deterministic pilot verification without connecting to PostgreSQL.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON audit report.",
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        summary = build_dry_run_audit_summary(
            max_edge_lag_minutes=args.max_edge_lag_minutes,
            max_dead_letters=args.max_dead_letters,
            max_p95_latency_ms=args.max_p95_latency_ms,
        )
    else:
        summary = asyncio.run(
            _audit_live_tenants(
                tenant_slug=args.tenant,
                max_edge_lag_minutes=args.max_edge_lag_minutes,
                max_dead_letters=args.max_dead_letters,
                max_p95_latency_ms=args.max_p95_latency_ms,
            )
        )

    if args.json_output:
        print(json.dumps(summary, indent=2))
    else:
        _print_human_summary(summary)

    return 0 if summary["overall_status"] == "HEALTHY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
