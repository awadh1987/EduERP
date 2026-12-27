"""Explicit Domain State Machines (Master Enterprise Specification v2.0 — Section 6).

Enforces deterministic, ISO/IEC/IEEE 29148 traceable lifecycle transitions across:
1. Admission Application: INQUIRY -> APPLIED -> DOC_REVIEW -> EXAM -> ACCEPTED -> ENROLLED | REJECTED
2. Student Invoice:       DRAFT -> ISSUED -> PARTIALLY_PAID -> PAID | VOIDED (via approval_requests)
3. Payment Receipt:       PENDING_VERIFICATION -> VERIFIED (posts GL) | REJECTED
4. Maker-Checker:         PENDING -> APPROVED | REJECTED (blocks self-approval)
5. Notification Outbox:   QUEUED -> SENT -> DELIVERED | FAILED (backoff + DEAD_LETTER)
6. Tenant Lifecycle:      PROVISIONING -> ACTIVE -> SUSPENDED | ARCHIVED

All illegal state transitions raise HTTP 409 Conflict (or HTTP 400 Bad Request for unknown states)
with machine-readable error codes and bilingual-friendly detail messages.
"""
from __future__ import annotations

from typing import Final
from uuid import UUID

from fastapi import HTTPException, status

# ------------------------------------------------------------------
# 1. Admission Application State Machine
# ------------------------------------------------------------------
ADMISSION_STATES: Final[frozenset[str]] = frozenset(
    {"INQUIRY", "APPLIED", "DOC_REVIEW", "EXAM", "ACCEPTED", "ENROLLED", "REJECTED"}
)
ADMISSION_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "INQUIRY": frozenset({"APPLIED", "REJECTED"}),
    "APPLIED": frozenset({"DOC_REVIEW", "REJECTED"}),
    "DOC_REVIEW": frozenset({"EXAM", "REJECTED"}),
    "EXAM": frozenset({"ACCEPTED", "REJECTED"}),
    "ACCEPTED": frozenset({"ENROLLED", "REJECTED"}),
    "ENROLLED": frozenset(),
    "REJECTED": frozenset(),
}

# Public sector catchment-zoning admissions may skip entrance EXAM (DOC_REVIEW -> ACCEPTED)
PUBLIC_ADMISSION_EXTRA_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "DOC_REVIEW": frozenset({"ACCEPTED"}),
}


# ------------------------------------------------------------------
# 2. Student Invoice State Machine
# ------------------------------------------------------------------
INVOICE_STATES: Final[frozenset[str]] = frozenset(
    {"DRAFT", "ISSUED", "PARTIALLY_PAID", "PAID", "VOIDED"}
)
# Legacy status aliases preserved for backward compatibility with pre-v2.0 rows
INVOICE_STATUS_ALIASES: Final[dict[str, str]] = {
    "UNPAID": "ISSUED",
    "PARTIAL": "PARTIALLY_PAID",
    "OVERDUE": "ISSUED",
    "CANCELLED": "VOIDED",
}
INVOICE_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "DRAFT": frozenset({"ISSUED", "VOIDED"}),
    "ISSUED": frozenset({"PARTIALLY_PAID", "PAID", "VOIDED"}),
    "PARTIALLY_PAID": frozenset({"PARTIALLY_PAID", "PAID", "VOIDED"}),
    "PAID": frozenset(),
    "VOIDED": frozenset(),
}


# ------------------------------------------------------------------
# 3. Payment Receipt Verification State Machine
# ------------------------------------------------------------------
RECEIPT_STATES: Final[frozenset[str]] = frozenset(
    {"PENDING_VERIFICATION", "VERIFIED", "REJECTED"}
)
RECEIPT_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "PENDING_VERIFICATION": frozenset({"VERIFIED", "REJECTED"}),
    "VERIFIED": frozenset(),
    "REJECTED": frozenset(),
}


# ------------------------------------------------------------------
# 4. Maker-Checker Approval Request State Machine
# ------------------------------------------------------------------
APPROVAL_STATES: Final[frozenset[str]] = frozenset({"PENDING", "APPROVED", "REJECTED"})
APPROVAL_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "PENDING": frozenset({"APPROVED", "REJECTED"}),
    "APPROVED": frozenset(),
    "REJECTED": frozenset(),
}


# ------------------------------------------------------------------
# 5. Notification Outbox State Machine
# ------------------------------------------------------------------
OUTBOX_STATES: Final[frozenset[str]] = frozenset(
    {"QUEUED", "SENT", "DELIVERED", "FAILED", "DEAD_LETTER"}
)
OUTBOX_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "QUEUED": frozenset({"QUEUED", "SENT", "FAILED", "DEAD_LETTER"}),
    "SENT": frozenset({"DELIVERED", "FAILED"}),
    "DELIVERED": frozenset(),
    "FAILED": frozenset({"QUEUED", "DEAD_LETTER"}),
    "DEAD_LETTER": frozenset({"QUEUED"}),  # Explicit admin requeue only
}


# ------------------------------------------------------------------
# 6. Control-Plane Tenant Lifecycle State Machine
# ------------------------------------------------------------------
TENANT_STATES: Final[frozenset[str]] = frozenset(
    {"PROVISIONING", "ACTIVE", "SUSPENDED", "ARCHIVED"}
)
TENANT_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "PROVISIONING": frozenset({"ACTIVE", "ARCHIVED"}),
    "ACTIVE": frozenset({"SUSPENDED", "ARCHIVED"}),
    "SUSPENDED": frozenset({"ACTIVE", "ARCHIVED"}),
    "ARCHIVED": frozenset(),
}


def normalize_invoice_status(raw_status: str) -> str:
    """Normalizes legacy invoice status aliases (UNPAID/PARTIAL/CANCELLED) to v2.0 canonical states."""
    upper = (raw_status or "").strip().upper()
    return INVOICE_STATUS_ALIASES.get(upper, upper)


def _enforce_transition(
    *,
    domain: str,
    current_state: str,
    target_state: str,
    valid_states: frozenset[str],
    transitions: dict[str, frozenset[str]],
    extra_allowed: frozenset[str] = frozenset(),
) -> str:
    curr = (current_state or "").strip().upper()
    nxt = (target_state or "").strip().upper()
    if curr not in valid_states:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[{domain}_INVALID_STATE] Unknown current state '{current_state}'.",
        )
    if nxt not in valid_states:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[{domain}_INVALID_TARGET] Unknown target state '{target_state}'.",
        )
    allowed = transitions.get(curr, frozenset()) | extra_allowed
    if nxt not in allowed:
        allowed_list = ", ".join(sorted(allowed)) if allowed else "NONE (terminal state)"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"[{domain}_ILLEGAL_TRANSITION] Illegal transition '{curr}' -> '{nxt}'. "
                f"Allowed next states from '{curr}': {allowed_list}."
            ),
        )
    return nxt


def validate_admission_transition(
    current_state: str,
    target_state: str,
    *,
    institution_sector: str = "PRIVATE",
) -> str:
    curr = (current_state or "").strip().upper()
    extra = (
        PUBLIC_ADMISSION_EXTRA_TRANSITIONS.get(curr, frozenset())
        if (institution_sector or "").upper() == "PUBLIC"
        else frozenset()
    )
    return _enforce_transition(
        domain="ADMISSION",
        current_state=curr,
        target_state=target_state,
        valid_states=ADMISSION_STATES,
        transitions=ADMISSION_TRANSITIONS,
        extra_allowed=extra,
    )


def validate_invoice_transition(
    current_state: str,
    target_state: str,
    *,
    has_approved_void_request: bool = False,
) -> str:
    curr = normalize_invoice_status(current_state)
    nxt = normalize_invoice_status(target_state)
    result = _enforce_transition(
        domain="INVOICE",
        current_state=curr,
        target_state=nxt,
        valid_states=INVOICE_STATES,
        transitions=INVOICE_TRANSITIONS,
    )
    if result == "VOIDED" and curr != "DRAFT" and not has_approved_void_request:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "[INVOICE_VOID_APPROVAL_REQUIRED] Voiding an issued or partially paid invoice "
                "requires an APPROVED Maker-Checker approval_requests record."
            ),
        )
    return result


def validate_receipt_transition(current_state: str, target_state: str) -> str:
    return _enforce_transition(
        domain="RECEIPT",
        current_state=current_state,
        target_state=target_state,
        valid_states=RECEIPT_STATES,
        transitions=RECEIPT_TRANSITIONS,
    )


def validate_approval_transition(
    current_state: str,
    target_state: str,
    *,
    requested_by: str | UUID | None,
    reviewed_by: str | UUID | None,
) -> str:
    result = _enforce_transition(
        domain="APPROVAL",
        current_state=current_state,
        target_state=target_state,
        valid_states=APPROVAL_STATES,
        transitions=APPROVAL_TRANSITIONS,
    )
    if (
        requested_by is not None
        and reviewed_by is not None
        and str(requested_by).strip().lower() == str(reviewed_by).strip().lower()
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "[APPROVAL_SELF_APPROVAL_BLOCKED] Maker-Checker violation: "
                "the requester cannot approve or reject their own approval request."
            ),
        )
    return result


def validate_outbox_transition(current_state: str, target_state: str) -> str:
    return _enforce_transition(
        domain="OUTBOX",
        current_state=current_state,
        target_state=target_state,
        valid_states=OUTBOX_STATES,
        transitions=OUTBOX_TRANSITIONS,
    )


def validate_tenant_transition(current_state: str, target_state: str) -> str:
    return _enforce_transition(
        domain="TENANT",
        current_state=current_state,
        target_state=target_state,
        valid_states=TENANT_STATES,
        transitions=TENANT_TRANSITIONS,
    )


def validate_uuidv4_idempotency_key(raw_key: str | None, *, required: bool = False) -> str | None:
    """Enforces BR-007 UUIDv4 validation on external Idempotency-Key headers."""
    cleaned = (raw_key or "").strip()
    if not cleaned:
        if required:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="[BR-007] Idempotency-Key header (UUIDv4) is required for financial mutations.",
            )
        return None
    try:
        parsed = UUID(cleaned)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[BR-007] Invalid Idempotency-Key '{cleaned}': must be a valid UUIDv4.",
        ) from exc
    if parsed.version != 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[BR-007] Idempotency-Key '{cleaned}' must be UUID version 4 (got v{parsed.version}).",
        )
    return str(parsed)
