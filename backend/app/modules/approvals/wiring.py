"""Unified Cross-Module Maker-Checker Approval Wiring & Atomic Execution Hooks (Phase E8.2).

Routes sensitive state changes across all 12 ERP entity types through `ApprovalEngineService`
so final state transitions execute atomically ONLY after multi-stage workflow completion
(with `payload_sha256` verification, SoD enforcement, and `Idempotency-Key` protection):

  - Finance:
      * FEE_DISCOUNT            (discount > threshold -> balanced contra-revenue GL entry)
      * RECEIPT_VOID            (receipt/invoice void -> balanced GL reversal)
      * BANK_RECEIPT_VERIFY     (bank slip verification -> balanced bank-to-receivable GL entry)
      * MANUAL_JOURNAL          (manual GL journal -> balanced Dr == Cr posting)
      * PAYROLL_RUN             (monthly payroll run -> balanced salary expense/payable GL entry)
  - Academics, Curricula & Remote Exams:
      * GRADE_PUBLISH           (term gradebook / report-card batch publication)
      * CURRICULUM_SIGN_OFF     (curriculum / unit official approval)
      * REMOTE_EXAM_ADJUDICATION(flagged proctoring incident adjudication)
  - HR, Admissions & Documents:
      * STAFF_LEAVE             (multi-level staff leave approval & balance deduction)
      * ADMISSION_OVERRIDE      (capacity / age / zoning override -> application acceptance)
      * DOCUMENT_SIGN           (official document_records cryptographic signing & issuance)
  - AI Copilot (Phase E5):
      * AI_MUTATION_PROPOSAL    (all Gemini / Ollama proposed ERP mutations queued for human sign-off)
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.modules.approvals.service import (
    APPROVAL_ENTITY_TYPES,
    ApprovalActor,
    ApprovalEngineError,
    ApprovalEngineService,
    ApprovalInstanceRecord,
)

TWO_PLACES = Decimal("0.01")

FINANCE_ENTITY_TYPES: frozenset[str] = frozenset(
    {
        "FEE_DISCOUNT",
        "RECEIPT_VOID",
        "BANK_RECEIPT_VERIFY",
        "MANUAL_JOURNAL",
        "PAYROLL_RUN",
    }
)
ACADEMIC_ENTITY_TYPES: frozenset[str] = frozenset(
    {"GRADE_PUBLISH", "CURRICULUM_SIGN_OFF", "REMOTE_EXAM_ADJUDICATION"}
)
OPERATIONS_ENTITY_TYPES: frozenset[str] = frozenset(
    {"STAFF_LEAVE", "ADMISSION_OVERRIDE", "DOCUMENT_SIGN"}
)
AI_ENTITY_TYPES: frozenset[str] = frozenset({"AI_MUTATION_PROPOSAL"})

DEFAULT_FEE_DISCOUNT_APPROVAL_THRESHOLD_PCT = Decimal("10.00")


def _qmoney(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ApprovalEngineError(422, "INVALID_MONETARY_AMOUNT", f"Invalid monetary amount: {value!r}") from exc


def validate_balanced_gl_lines(lines: list[dict[str, Any]]) -> tuple[Decimal, Decimal]:
    """Enforces double-entry GL balance invariant (SUM(debit) == SUM(credit) > 0, >= 2 lines)."""
    if not isinstance(lines, list) or len(lines) < 2:
        raise ApprovalEngineError(
            422,
            "GL_INSUFFICIENT_LINES",
            "Double-entry journal requires at least 2 balanced lines.",
        )

    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")

    for idx, line in enumerate(lines, start=1):
        account_code = str(line.get("account_code") or "").strip()
        if not account_code:
            raise ApprovalEngineError(422, "GL_MISSING_ACCOUNT", f"Journal line #{idx} is missing account_code.")
        dr = _qmoney(line.get("debit", 0))
        cr = _qmoney(line.get("credit", 0))
        if dr < Decimal("0.00") or cr < Decimal("0.00"):
            raise ApprovalEngineError(422, "GL_NEGATIVE_AMOUNT", f"Journal line #{idx} cannot have negative amounts.")
        if dr > Decimal("0.00") and cr > Decimal("0.00"):
            raise ApprovalEngineError(
                422,
                "GL_BOTH_DR_AND_CR",
                f"Journal line #{idx} cannot carry both debit and credit simultaneously.",
            )
        if dr == Decimal("0.00") and cr == Decimal("0.00"):
            raise ApprovalEngineError(
                422,
                "GL_ZERO_LINE",
                f"Journal line #{idx} must have either a positive debit or positive credit.",
            )
        total_debit += dr
        total_credit += cr

    total_debit = total_debit.quantize(TWO_PLACES)
    total_credit = total_credit.quantize(TWO_PLACES)
    if total_debit <= Decimal("0.00") or total_debit != total_credit:
        raise ApprovalEngineError(
            422,
            "GL_UNBALANCED_ENTRY",
            f"Unbalanced GL journal blocked: total_debit={total_debit} != total_credit={total_credit}.",
        )
    return total_debit, total_credit


def build_financial_gl_lines_for_approval(
    entity_type: str,
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    """Constructs and validates balanced double-entry GL lines for approved financial actions."""
    et = entity_type.strip().upper()

    if et == "FEE_DISCOUNT":
        amount = _qmoney(payload.get("discount_amount", payload.get("amount", 0)))
        if amount <= Decimal("0.00"):
            raise ApprovalEngineError(422, "INVALID_DISCOUNT_AMOUNT", "discount_amount must be > 0.")
        lines = [
            {"account_code": "4190", "debit": str(amount), "credit": "0.00", "memo": "Fee discount contra-revenue"},
            {"account_code": "1200", "debit": "0.00", "credit": str(amount), "memo": "Tuition receivable reduction"},
        ]
    elif et == "RECEIPT_VOID":
        amount = _qmoney(payload.get("amount", 0))
        asset_acc = str(payload.get("asset_account_code") or "1101").strip()
        if amount <= Decimal("0.00"):
            raise ApprovalEngineError(422, "INVALID_VOID_AMOUNT", "Void amount must be > 0.")
        lines = [
            {"account_code": "1200", "debit": str(amount), "credit": "0.00", "memo": "Reinstate student receivable on void"},
            {"account_code": asset_acc, "debit": "0.00", "credit": str(amount), "memo": "Reverse cash/bank receipt"},
        ]
    elif et == "BANK_RECEIPT_VERIFY":
        amount = _qmoney(payload.get("amount", 0))
        if amount <= Decimal("0.00"):
            raise ApprovalEngineError(422, "INVALID_RECEIPT_AMOUNT", "Bank receipt amount must be > 0.")
        lines = [
            {"account_code": "1102", "debit": str(amount), "credit": "0.00", "memo": "Verified bank transfer inflow"},
            {"account_code": "1200", "debit": "0.00", "credit": str(amount), "memo": "Settle student tuition receivable"},
        ]
    elif et == "MANUAL_JOURNAL":
        raw_lines = payload.get("lines")
        if not isinstance(raw_lines, list):
            raise ApprovalEngineError(422, "MISSING_JOURNAL_LINES", "MANUAL_JOURNAL requires balanced 'lines'.")
        lines = raw_lines
    elif et == "PAYROLL_RUN":
        gross_pay = _qmoney(payload.get("gross_pay", payload.get("total_net_pay", 0)))
        tax_withheld = _qmoney(payload.get("tax_withheld", 0))
        net_pay = _qmoney(payload.get("total_net_pay", gross_pay - tax_withheld))
        if gross_pay <= Decimal("0.00") or net_pay < Decimal("0.00") or tax_withheld < Decimal("0.00"):
            raise ApprovalEngineError(422, "INVALID_PAYROLL_AMOUNTS", "Payroll amounts must be positive and consistent.")
        if (net_pay + tax_withheld) != gross_pay:
            raise ApprovalEngineError(
                422,
                "PAYROLL_IMBALANCE",
                f"Payroll gross_pay ({gross_pay}) must equal total_net_pay ({net_pay}) + tax_withheld ({tax_withheld}).",
            )
        lines = [
            {"account_code": "5200", "debit": str(gross_pay), "credit": "0.00", "memo": "Academic & admin salaries expense"},
            {"account_code": "2150", "debit": "0.00", "credit": str(net_pay), "memo": "Salaries & wages payable"},
        ]
        if tax_withheld > Decimal("0.00"):
            lines.append(
                {"account_code": "2200", "debit": "0.00", "credit": str(tax_withheld), "memo": "Taxes & zakat payable"}
            )
    else:
        raise ApprovalEngineError(422, "NOT_FINANCIAL_ENTITY", f"{et} is not a financial GL entity.")

    validate_balanced_gl_lines(lines)
    return lines


@dataclass(slots=True)
class CrossModuleDomainState:
    """In-memory deterministic state store mirroring live ERP tables for unified E2E execution & tests."""

    posted_journals: list[dict[str, Any]] = field(default_factory=list)
    invoices: dict[str, dict[str, Any]] = field(default_factory=dict)
    bank_receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    payroll_runs: dict[str, dict[str, Any]] = field(default_factory=dict)
    grade_batches: dict[str, dict[str, Any]] = field(default_factory=dict)
    curricula_units: dict[str, dict[str, Any]] = field(default_factory=dict)
    proctoring_incidents: dict[str, dict[str, Any]] = field(default_factory=dict)
    staff_leaves: dict[str, dict[str, Any]] = field(default_factory=dict)
    admissions: dict[str, dict[str, Any]] = field(default_factory=dict)
    document_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    ai_proposed_actions: dict[str, dict[str, Any]] = field(default_factory=dict)

    def total_gl_debits_and_credits(self) -> tuple[Decimal, Decimal]:
        dr = Decimal("0.00")
        cr = Decimal("0.00")
        for je in self.posted_journals:
            for ln in je["lines"]:
                dr += _qmoney(ln.get("debit", 0))
                cr += _qmoney(ln.get("credit", 0))
        return dr.quantize(TWO_PLACES), cr.quantize(TWO_PLACES)


class UnifiedApprovalDispatcher:
    """Routes all 12 ERP module Maker-Checker actions through `ApprovalEngineService`
    and executes atomic domain mutations + balanced GL entries ONLY upon final approval.
    """

    def __init__(
        self,
        service: ApprovalEngineService,
        domain_state: CrossModuleDomainState | None = None,
    ) -> None:
        self.service = service
        self.state = domain_state or CrossModuleDomainState()

    def requires_fee_discount_approval(
        self,
        discount_percent: Decimal | float | int,
        threshold_pct: Decimal = DEFAULT_FEE_DISCOUNT_APPROVAL_THRESHOLD_PCT,
    ) -> bool:
        return _qmoney(discount_percent) > _qmoney(threshold_pct)

    def submit_module_action(
        self,
        *,
        entity_type: str,
        entity_id: str,
        maker_user_id: str,
        payload: dict[str, Any],
        campus_id: str | None = None,
        sector: str = "PRIVATE",
        workflow_id: str | None = None,
        now: datetime | None = None,
    ) -> ApprovalInstanceRecord:
        et = entity_type.strip().upper()
        if et not in APPROVAL_ENTITY_TYPES:
            raise ApprovalEngineError(422, "UNSUPPORTED_ENTITY_TYPE", f"Unsupported entity_type: {et}")

        # Eagerly validate GL balance on submission for financial actions so invalid drafts fail fast
        if et in FINANCE_ENTITY_TYPES:
            build_financial_gl_lines_for_approval(et, payload)

        instance = self.service.submit_instance(
            entity_type=et,
            entity_id=entity_id,
            maker_user_id=maker_user_id,
            payload_snapshot=payload,
            campus_id=campus_id,
            sector=sector,
            workflow_id=workflow_id,
            now=now,
        )

        # Record PENDING_APPROVAL linkage on AI proposed actions so autonomous execution stays blocked
        if et == "AI_MUTATION_PROPOSAL":
            self.state.ai_proposed_actions[entity_id] = {
                **payload,
                "status": "PENDING_APPROVAL",
                "approval_instance_id": instance.id,
            }
        return instance

    def decide_and_execute(
        self,
        *,
        instance_id: str,
        actor: ApprovalActor,
        decision: str,
        idempotency_key: str,
        remarks_en: str | None = None,
        remarks_ar: str | None = None,
        attachment_urls: list[str] | None = None,
        live_payload: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return self.service.decide_instance(
            instance_id=instance_id,
            actor=actor,
            decision=decision,
            idempotency_key=idempotency_key,
            remarks_en=remarks_en,
            remarks_ar=remarks_ar,
            attachment_urls=attachment_urls,
            live_payload=live_payload,
            on_execute=self._execute_atomically,
            now=now,
        )

    def _execute_atomically(self, instance: ApprovalInstanceRecord) -> dict[str, Any]:
        et = instance.entity_type
        eid = instance.entity_id
        payload = instance.payload_snapshot_json
        now_iso = (instance.executed_at or datetime.now(timezone.utc)).isoformat()

        if et in FINANCE_ENTITY_TYPES:
            lines = build_financial_gl_lines_for_approval(et, payload)
            total_dr, total_cr = validate_balanced_gl_lines(lines)
            je_entry = {
                "reference_type": et,
                "reference_id": eid,
                "approval_instance_id": instance.id,
                "payload_sha256": instance.payload_sha256,
                "lines": lines,
                "total_debit": str(total_dr),
                "total_credit": str(total_cr),
                "status": "POSTED",
                "posted_at": now_iso,
            }
            self.state.posted_journals.append(je_entry)

            if et == "FEE_DISCOUNT":
                inv = self.state.invoices.setdefault(eid, {"id": eid, "status": "ISSUED", "discount_applied": "0.00"})
                inv["discount_applied"] = str(_qmoney(payload.get("discount_amount", payload.get("amount", 0))))
                inv["discount_percent"] = str(payload.get("discount_percent", 0))
                inv["approval_instance_id"] = instance.id
            elif et == "RECEIPT_VOID":
                inv = self.state.invoices.setdefault(eid, {"id": eid, "status": "ISSUED"})
                inv["status"] = "VOIDED"
                inv["void_approval_instance_id"] = instance.id
            elif et == "BANK_RECEIPT_VERIFY":
                rec = self.state.bank_receipts.setdefault(eid, {"id": eid})
                rec["status"] = "VERIFIED"
                rec["amount"] = str(_qmoney(payload.get("amount", 0)))
                rec["approval_instance_id"] = instance.id
            elif et == "PAYROLL_RUN":
                pr = self.state.payroll_runs.setdefault(eid, {"id": eid})
                pr["status"] = "APPROVED"
                pr["gross_pay"] = str(_qmoney(payload.get("gross_pay", payload.get("total_net_pay", 0))))
                pr["approval_instance_id"] = instance.id

            return {
                "domain": "FINANCE",
                "entity_type": et,
                "entity_id": eid,
                "gl_posted": True,
                "total_debit": str(total_dr),
                "total_credit": str(total_cr),
                "executed_at": now_iso,
            }

        if et == "GRADE_PUBLISH":
            self.state.grade_batches[eid] = {
                **payload,
                "status": "PUBLISHED",
                "published_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {"domain": "ACADEMICS", "entity_type": et, "entity_id": eid, "status": "PUBLISHED"}

        if et == "CURRICULUM_SIGN_OFF":
            self.state.curricula_units[eid] = {
                **payload,
                "approval_status": "APPROVED",
                "approved_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {"domain": "CURRICULA", "entity_type": et, "entity_id": eid, "approval_status": "APPROVED"}

        if et == "REMOTE_EXAM_ADJUDICATION":
            ruling = str(payload.get("ruling") or "CLEARED").strip().upper()
            self.state.proctoring_incidents[eid] = {
                **payload,
                "adjudication_status": ruling,
                "adjudicated_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {"domain": "REMOTE_EXAMS", "entity_type": et, "entity_id": eid, "adjudication_status": ruling}

        if et == "STAFF_LEAVE":
            days = int(payload.get("days", 1))
            prior_balance = int(payload.get("leave_balance_before", 21))
            self.state.staff_leaves[eid] = {
                **payload,
                "status": "APPROVED",
                "leave_balance_after": max(0, prior_balance - days),
                "approved_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {
                "domain": "HR",
                "entity_type": et,
                "entity_id": eid,
                "status": "APPROVED",
                "leave_balance_after": max(0, prior_balance - days),
            }

        if et == "ADMISSION_OVERRIDE":
            self.state.admissions[eid] = {
                **payload,
                "status": "ACCEPTED",
                "override_approved": True,
                "approved_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {"domain": "SIS", "entity_type": et, "entity_id": eid, "status": "ACCEPTED"}

        if et == "DOCUMENT_SIGN":
            sig_hash = hashlib.sha256(
                f"{eid}:{instance.payload_sha256}:{now_iso}".encode("utf-8")
            ).hexdigest()
            self.state.document_records[eid] = {
                **payload,
                "status": "ISSUED",
                "signature_sha256": sig_hash,
                "issued_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {
                "domain": "DOCUMENTS",
                "entity_type": et,
                "entity_id": eid,
                "status": "ISSUED",
                "signature_sha256": sig_hash,
            }

        if et == "AI_MUTATION_PROPOSAL":
            self.state.ai_proposed_actions[eid] = {
                **payload,
                "status": "EXECUTED",
                "executed_at": now_iso,
                "approval_instance_id": instance.id,
            }
            return {"domain": "AI", "entity_type": et, "entity_id": eid, "status": "EXECUTED"}

        raise ApprovalEngineError(422, "UNHANDLED_ENTITY_TYPE", f"No execution handler for entity_type: {et}")


def _try_uuid(value: Any) -> Any:
    from uuid import UUID

    if value is None:
        return None
    try:
        return UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError):
        return None


_APPROVAL_ENTITY_TO_REF_TYPE: dict[str, str] = {
    "MANUAL_JOURNAL": "MANUAL",
    "PAYROLL_RUN": "PAYROLL",
    "RECEIPT_VOID": "REVERSAL",
    "BANK_RECEIPT_VERIFY": "PAYMENT",
    "FEE_DISCOUNT": "INVOICE",
}


async def execute_approved_entity_db(
    db: Any,
    *,
    entity_type: str,
    entity_id: str,
    payload: dict[str, Any],
    approval_instance_id: str,
    approved_by_user_id: str,
    payload_sha256: str,
    campus_id: str | None = None,
    maker_user_id: str | None = None,
    base_currency: str = "YER",
) -> dict[str, Any]:
    """Transactional PostgreSQL hook invoked by `approvals/router.py` upon final approval completion.

    Atomically posts balanced double-entry GL journals (`SUM(debit) == SUM(credit)`) with an
    idempotency key (`approval:<instance_id>`) so approved financial actions can never double-post
    or silently succeed without hitting the General Ledger (docs/accounting-audit ACC-C03).
    """
    from datetime import date as _date
    from uuid import UUID

    from fastapi import HTTPException
    from sqlalchemy import text

    from app.modules.finance.gl_service import (
        JournalLineInput,
        post_journal_entry,
        quantize_fx,
        quantize_money,
    )

    et = entity_type.strip().upper()
    result: dict[str, Any] = {
        "status": "EXECUTED",
        "entity_type": et,
        "entity_id": entity_id,
        "verified_sha256": payload_sha256,
    }

    if et in FINANCE_ENTITY_TYPES:
        lines = build_financial_gl_lines_for_approval(et, payload)
        total_dr, total_cr = validate_balanced_gl_lines(lines)

        eff_campus_raw = campus_id or payload.get("campus_id")
        if not eff_campus_raw:
            eff_campus_raw = (
                await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one_or_none()
        eff_campus_uuid = _try_uuid(eff_campus_raw)
        if eff_campus_uuid is None:
            raise ApprovalEngineError(
                422,
                "MISSING_CAMPUS_ID",
                "Cannot post approved financial GL entry without a valid campus_id.",
            )

        raw_date = payload.get("entry_date")
        entry_dt = _date.fromisoformat(str(raw_date)[:10]) if raw_date else _date.today()
        norm_base = (base_currency or "YER").strip().upper()
        tx_currency = str(payload.get("currency_code") or norm_base).strip().upper()
        raw_fx = payload.get("fx_rate_used")
        fx_rate = quantize_fx(raw_fx) if raw_fx is not None else None
        ref_type = _APPROVAL_ENTITY_TO_REF_TYPE.get(et, "MANUAL")
        adj_type = str(payload.get("adjustment_type") or "STANDARD").strip().upper()
        if adj_type not in {"STANDARD", "OPENING_BALANCE", "SYSTEM_ADJUSTMENT"}:
            adj_type = "STANDARD"

        jl_inputs = [
            JournalLineInput(
                account_code=str(ln["account_code"]).strip(),
                debit=quantize_money(ln.get("debit", 0)),
                credit=quantize_money(ln.get("credit", 0)),
            )
            for ln in lines
        ]

        idem_key = f"approval:{approval_instance_id}"
        description = str(
            payload.get("description")
            or f"Approved {et} ({entity_id}) via approval instance {approval_instance_id}"
        ).strip()

        try:
            je = await post_journal_entry(
                db,
                campus_id=eff_campus_uuid,
                entry_date=entry_dt,
                reference_type=ref_type,  # type: ignore[arg-type]
                reference_id=_try_uuid(entity_id),
                description=description,
                lines=jl_inputs,
                created_by=_try_uuid(maker_user_id or payload.get("maker_user_id")),
                approved_by=_try_uuid(approved_by_user_id),
                entry_prefix="APR-JE",
                currency_code=tx_currency,
                fx_rate_used=fx_rate,
                base_currency=norm_base,
                idempotency_key=idem_key,
                adjustment_type=adj_type,
                block_control_accounts=(et == "MANUAL_JOURNAL" and adj_type == "STANDARD"),
            )
        except HTTPException as exc:
            raise ApprovalEngineError(exc.status_code, "GL_POSTING_FAILED", str(exc.detail)) from exc

        result["gl_balanced"] = True
        result["gl_posted"] = True
        result["journal_entry_id"] = je["journal_entry_id"]
        result["entry_no"] = je["entry_no"]
        result["idempotency_key"] = idem_key
        result["idempotent_replay"] = bool(je.get("idempotent_replay", False))
        result["total_debit"] = str(total_dr)
        result["total_credit"] = str(total_cr)
        result["gl_lines_count"] = len(lines)

    elif et == "CURRICULUM_SIGN_OFF":
        await db.execute(
            text(
                """
                UPDATE curricula
                SET approval_status = 'APPROVED', updated_at = NOW()
                WHERE id::text = :eid
                """
            ),
            {"eid": entity_id},
        )
        result["approval_status"] = "APPROVED"

    elif et == "DOCUMENT_SIGN":
        await db.execute(
            text(
                """
                UPDATE document_records
                SET status = 'ISSUED', updated_at = NOW()
                WHERE id::text = :eid
                """
            ),
            {"eid": entity_id},
        )
        result["document_status"] = "ISSUED"

    elif et == "AI_MUTATION_PROPOSAL":
        await db.execute(
            text(
                """
                UPDATE ai_proposed_actions
                SET status = 'APPROVED',
                    approval_request_id = CAST(:aid AS uuid),
                    reviewed_by = CAST(:uid AS uuid),
                    reviewed_at = NOW()
                WHERE id::text = :eid
                """
            ),
            {"eid": entity_id, "aid": approval_instance_id, "uid": approved_by_user_id},
        )
        result["ai_action_status"] = "APPROVED"

    # Append immutable cross-module execution audit trail entry
    await db.execute(
        text(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_table, new_values)
            VALUES (
                CAST(:actor_id AS uuid),
                'APPROVE_EXEC',
                :entity_table,
                CAST(:new_values AS jsonb)
            )
            """
        ),
        {
            "actor_id": approved_by_user_id,
            "entity_table": f"approval_exec:{et.lower()}",
            "new_values": json.dumps(
                {
                    "approval_instance_id": approval_instance_id,
                    "entity_type": et,
                    "entity_id": entity_id,
                    "payload_sha256": payload_sha256,
                    "result": result,
                }
            ),
        },
    )
    return result
