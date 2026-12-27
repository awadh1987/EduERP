"""Enterprise Multi-Stage Approval Engine Service & Security Safeguards (Phase E8.1).

Zero-DB stdlib core shared by `approvals/router.py` (PostgreSQL async execution) and
deterministic unit tests:
  - Configurable multi-stage workflows across 12 ERP entity types
  - Declarative threshold condition evaluation (safe operator whitelist, zero eval/exec)
  - SEQUENTIAL and PARALLEL_QUORUM step completion tracking
  - Unconditional Segregation of Duties (SoD) blocking self-approval (HTTP 403)
  - Tamper-evident canonical SHA-256 payload verification prior to final execution (HTTP 409)
  - Return-to-Maker (`CHANGES_REQUESTED`) revision & resubmission loop resetting step chain
  - Time-bounded out-of-office delegations scoped by workflow & campus
  - Strict media path confinement under `/media/{tenant_slug}/approvals/`
  - Idempotent decision recording keyed by UUIDv4 `Idempotency-Key`
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

# ------------------------------------------------------------------
# Canonical Constants & Enumerations
# ------------------------------------------------------------------
APPROVAL_ENTITY_TYPES: tuple[str, ...] = (
    "FEE_DISCOUNT",
    "RECEIPT_VOID",
    "BANK_RECEIPT_VERIFY",
    "MANUAL_JOURNAL",
    "PAYROLL_RUN",
    "GRADE_PUBLISH",
    "CURRICULUM_SIGN_OFF",
    "REMOTE_EXAM_ADJUDICATION",
    "STAFF_LEAVE",
    "ADMISSION_OVERRIDE",
    "DOCUMENT_SIGN",
    "AI_MUTATION_PROPOSAL",
)

APPROVAL_INSTANCE_STATUSES: tuple[str, ...] = (
    "PENDING",
    "IN_REVIEW",
    "CHANGES_REQUESTED",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
    "EXPIRED",
)

ACTIVE_DECISION_STATUSES: frozenset[str] = frozenset({"PENDING", "IN_REVIEW"})
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PENDING", "IN_REVIEW", "CHANGES_REQUESTED"})

STEP_EXECUTION_MODES: tuple[str, ...] = ("SEQUENTIAL", "PARALLEL_QUORUM")

TASK_DECISIONS: tuple[str, ...] = (
    "PENDING",
    "APPROVED",
    "REJECTED",
    "CHANGES_REQUESTED",
    "SKIPPED",
    "EXPIRED",
)

SECTOR_SCOPES: tuple[str, ...] = ("ALL", "PRIVATE", "PUBLIC", "NON_PROFIT")

MAX_APPROVAL_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB

ATTACHMENT_MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

_TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_INSTANCE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{3,63}$")
_UUID4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_SUPPORTED_CONDITION_OPS: frozenset[str] = frozenset(
    {">", "gt", ">=", "gte", "<", "lt", "<=", "lte", "==", "eq", "!=", "ne", "in", "not_in"}
)


# ------------------------------------------------------------------
# Structured Domain Error (Maps Cleanly to HTTP Status Codes)
# ------------------------------------------------------------------
class ApprovalEngineError(Exception):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------
# Data Records
# ------------------------------------------------------------------
@dataclass(slots=True)
class ApprovalActor:
    user_id: str
    roles: list[str] = field(default_factory=list)
    campus_ids: list[str] = field(default_factory=list)
    has_all_campus_access: bool = False
    delegator_roles_by_user_id: dict[str, list[str]] = field(default_factory=dict)


@dataclass(slots=True)
class ApprovalWorkflowRecord:
    id: str
    code: str
    name_en: str
    name_ar: str
    entity_type: str
    campus_id: str | None = None
    sector_scope: str = "ALL"
    description_en: str | None = None
    description_ar: str | None = None
    is_active: bool = True
    version: int = 1
    created_by: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class ApprovalWorkflowStepRecord:
    id: str
    workflow_id: str
    step_order: int
    step_name_en: str
    step_name_ar: str
    execution_mode: str = "SEQUENTIAL"
    required_approvals: int = 1
    target_role_code: str | None = None
    target_user_id: str | None = None
    sla_hours: int = 24
    escalation_role_code: str | None = None
    condition_json: dict[str, Any] = field(default_factory=dict)
    allow_delegation: bool = True


@dataclass(slots=True)
class ApprovalDelegationRecord:
    id: str
    delegator_user_id: str
    delegate_user_id: str
    starts_at: datetime
    ends_at: datetime
    workflow_id: str | None = None
    campus_id: str | None = None
    reason_en: str | None = None
    reason_ar: str | None = None
    is_active: bool = True
    delegator_roles: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ApprovalInstanceRecord:
    id: str
    workflow_id: str
    entity_type: str
    entity_id: str
    maker_user_id: str
    campus_id: str | None
    status: str
    payload_snapshot_json: dict[str, Any]
    payload_sha256: str
    current_step_order: int
    resubmission_count: int = 0
    due_at: datetime | None = None
    executed_at: datetime | None = None
    execution_result_json: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class ApprovalStepTaskRecord:
    id: str
    instance_id: str
    step_id: str | None
    step_order: int
    cycle_number: int
    assigned_role_code: str | None
    assigned_user_id: str | None
    acted_by_user_id: str | None = None
    delegated_from_user_id: str | None = None
    decision: str = "PENDING"
    remarks_en: str | None = None
    remarks_ar: str | None = None
    attachment_urls_json: list[str] = field(default_factory=list)
    idempotency_key: str | None = None
    decided_at: datetime | None = None
    due_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# ------------------------------------------------------------------
# Pure Validation, Hashing, Condition & Confinement Helpers
# ------------------------------------------------------------------
def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _canonicalize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _canonicalize_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonicalize_value(item) for item in value]
    if isinstance(value, Decimal):
        normalized = value.normalize()
        return format(normalized, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def compute_payload_sha256(payload: dict[str, Any]) -> str:
    """Computes a deterministic canonical SHA-256 hex digest of an approval payload snapshot."""
    if not isinstance(payload, dict):
        raise ApprovalEngineError(422, "INVALID_PAYLOAD", "Approval payload snapshot must be a JSON object.")
    canonical = json.dumps(
        _canonicalize_value(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_payload_integrity(expected_sha256: str, live_payload: dict[str, Any]) -> str:
    """Recomputes SHA-256 against the live target record and raises HTTP 409 on any tamper mismatch."""
    if not expected_sha256 or len(expected_sha256.strip()) != 64:
        raise ApprovalEngineError(409, "INVALID_STORED_HASH", "Stored approval payload hash is invalid.")
    actual_sha256 = compute_payload_sha256(live_payload)
    if not hmac.compare_digest(expected_sha256.strip().lower(), actual_sha256.lower()):
        raise ApprovalEngineError(
            409,
            "PAYLOAD_TAMPERED",
            "Target record was modified after approval submission (payload_sha256 mismatch). "
            "Execution blocked; maker must resubmit a fresh approval request.",
        )
    return actual_sha256


def validate_entity_type(entity_type: str) -> str:
    cleaned = (entity_type or "").strip().upper()
    if cleaned not in APPROVAL_ENTITY_TYPES:
        raise ApprovalEngineError(
            422,
            "UNSUPPORTED_ENTITY_TYPE",
            f"Unsupported approval entity_type '{cleaned}'. Allowed: {', '.join(APPROVAL_ENTITY_TYPES)}.",
        )
    return cleaned


def validate_sector_scope(sector_scope: str) -> str:
    cleaned = (sector_scope or "ALL").strip().upper()
    if cleaned not in SECTOR_SCOPES:
        raise ApprovalEngineError(
            422,
            "INVALID_SECTOR_SCOPE",
            f"Unsupported sector_scope '{cleaned}'. Allowed: ALL, PRIVATE, PUBLIC, NON_PROFIT.",
        )
    return cleaned


def validate_execution_mode(execution_mode: str, required_approvals: int) -> tuple[str, int]:
    cleaned = (execution_mode or "SEQUENTIAL").strip().upper()
    if cleaned not in STEP_EXECUTION_MODES:
        raise ApprovalEngineError(
            422,
            "INVALID_EXECUTION_MODE",
            f"Unsupported execution_mode '{cleaned}'. Allowed: SEQUENTIAL, PARALLEL_QUORUM.",
        )
    if not isinstance(required_approvals, int) or required_approvals < 1:
        raise ApprovalEngineError(
            422,
            "INVALID_REQUIRED_APPROVALS",
            "required_approvals must be an integer >= 1.",
        )
    if cleaned == "SEQUENTIAL" and required_approvals != 1:
        raise ApprovalEngineError(
            422,
            "SEQUENTIAL_QUORUM_MISMATCH",
            "SEQUENTIAL steps must have required_approvals == 1; use PARALLEL_QUORUM for multi-reviewer quorum.",
        )
    return cleaned, required_approvals


def validate_idempotency_key(idempotency_key: str | None) -> str:
    cleaned = (idempotency_key or "").strip()
    if not cleaned or not _UUID4_RE.match(cleaned):
        raise ApprovalEngineError(
            400,
            "INVALID_IDEMPOTENCY_KEY",
            "Idempotency-Key header must be a valid UUIDv4 on approval decision mutations.",
        )
    return cleaned.lower()


def validate_tenant_slug(tenant_slug: str) -> str:
    slug = (tenant_slug or "").strip().lower()
    if not slug or not _TENANT_SLUG_RE.match(slug):
        raise ApprovalEngineError(
            400,
            "INVALID_TENANT_SLUG",
            f"Invalid tenant slug for approval media confinement: {tenant_slug!r}.",
        )
    return slug


def validate_approval_attachment_url(url: str, *, tenant_slug: str) -> str:
    """Strictly confines attachment URLs to `/media/{tenant_slug}/approvals/...` without traversal."""
    slug = validate_tenant_slug(tenant_slug)
    cleaned = (url or "").strip()
    expected_prefix = f"/media/{slug}/approvals/"
    if (
        not cleaned
        or not cleaned.startswith(expected_prefix)
        or ".." in cleaned
        or "\\" in cleaned
        or "//" in cleaned
        or "\x00" in cleaned
        or "?" in cleaned
        or "#" in cleaned
    ):
        raise ApprovalEngineError(
            400,
            "ATTACHMENT_PATH_CONFINEMENT_VIOLATION",
            f"Approval attachment URL must be strictly confined to '{expected_prefix}'.",
        )
    remainder = cleaned[len(expected_prefix) :]
    if not remainder or remainder.startswith("/") or any(part in {"", ".", ".."} for part in remainder.split("/")):
        raise ApprovalEngineError(
            400,
            "ATTACHMENT_PATH_CONFINEMENT_VIOLATION",
            f"Approval attachment path contains invalid segments under '{expected_prefix}'.",
        )
    return cleaned


def _verify_attachment_magic_bytes(raw_bytes: bytes, content_type: str) -> None:
    if content_type == "application/pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ApprovalEngineError(400, "INVALID_FILE_SIGNATURE", "Uploaded file is not a valid PDF document.")
    elif content_type == "image/png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ApprovalEngineError(400, "INVALID_FILE_SIGNATURE", "Uploaded file is not a valid PNG image.")
    elif content_type in {"image/jpeg", "image/jpg"}:
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ApprovalEngineError(400, "INVALID_FILE_SIGNATURE", "Uploaded file is not a valid JPEG image.")
    elif content_type == "image/webp":
        if not (len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"):
            raise ApprovalEngineError(400, "INVALID_FILE_SIGNATURE", "Uploaded file is not a valid WebP image.")


def store_approval_attachment(
    media_root: Path,
    *,
    tenant_slug: str,
    instance_id: str,
    raw_bytes: bytes,
    content_type: str,
) -> tuple[str, Path, str]:
    """Stores an approval attachment strictly inside `<media_root>/{tenant_slug}/approvals/{instance_id}/`."""
    slug = validate_tenant_slug(tenant_slug)
    clean_instance_id = (str(instance_id) if instance_id is not None else "").strip()
    if (
        not clean_instance_id
        or ".." in clean_instance_id
        or "/" in clean_instance_id
        or "\\" in clean_instance_id
        or not _INSTANCE_ID_RE.match(clean_instance_id)
    ):
        raise ApprovalEngineError(400, "INVALID_INSTANCE_ID", "Invalid approval instance identifier for media storage.")

    mime = (content_type or "").split(";")[0].strip().lower()
    if mime not in ATTACHMENT_MIME_TO_EXT:
        raise ApprovalEngineError(
            400,
            "UNSUPPORTED_MEDIA_TYPE",
            f"Unsupported approval attachment type '{mime}'. Allowed: PDF, PNG, JPEG, WebP.",
        )
    if not raw_bytes or len(raw_bytes) > MAX_APPROVAL_ATTACHMENT_BYTES:
        raise ApprovalEngineError(
            400,
            "INVALID_FILE_SIZE",
            f"Approval attachment must be between 1 byte and {MAX_APPROVAL_ATTACHMENT_BYTES // (1024 * 1024)} MB.",
        )
    _verify_attachment_magic_bytes(raw_bytes, mime)

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    ext = ATTACHMENT_MIME_TO_EXT[mime]
    filename = f"evidence-{sha256_hex[:16]}{ext}"

    root_resolved = media_root.resolve()
    tenant_approvals_dir = (root_resolved / slug / "approvals").resolve()
    if not tenant_approvals_dir.is_relative_to(root_resolved):
        raise ApprovalEngineError(400, "ATTACHMENT_PATH_CONFINEMENT_VIOLATION", "Media root traversal blocked.")

    target_dir = (tenant_approvals_dir / clean_instance_id).resolve()
    if not target_dir.is_relative_to(tenant_approvals_dir):
        raise ApprovalEngineError(400, "ATTACHMENT_PATH_CONFINEMENT_VIOLATION", "Instance media traversal blocked.")

    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = (target_dir / filename).resolve()
    if not target_file.is_relative_to(target_dir):
        raise ApprovalEngineError(400, "ATTACHMENT_PATH_CONFINEMENT_VIOLATION", "Attachment path escape blocked.")

    tmp_file = target_dir / f".{filename}.{os.getpid()}.tmp"
    tmp_file.write_bytes(raw_bytes)
    os.replace(tmp_file, target_file)

    public_url = validate_approval_attachment_url(
        f"/media/{slug}/approvals/{clean_instance_id}/{filename}",
        tenant_slug=slug,
    )
    return public_url, target_file, sha256_hex


# ------------------------------------------------------------------
# Safe Declarative Step Condition Evaluator
# ------------------------------------------------------------------
def _resolve_dotted_field(payload: dict[str, Any], field_path: str) -> tuple[bool, Any]:
    current: Any = payload
    for segment in field_path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        else:
            return False, None
    return True, current


def _to_decimal(val: Any) -> Decimal | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _compare_operator(actual: Any, op: str, expected: Any) -> bool:
    if op not in _SUPPORTED_CONDITION_OPS:
        raise ApprovalEngineError(422, "UNSUPPORTED_CONDITION_OPERATOR", f"Unsupported condition operator: {op!r}")

    if op in {"in", "not_in"}:
        if not isinstance(expected, (list, tuple, set)):
            raise ApprovalEngineError(422, "INVALID_CONDITION_VALUE", f"Operator '{op}' requires a list value.")
        matched = actual in expected
        return matched if op == "in" else not matched

    if op in {"==", "eq", "!=", "ne"}:
        dec_a, dec_b = _to_decimal(actual), _to_decimal(expected)
        equal = (dec_a == dec_b) if (dec_a is not None and dec_b is not None) else (actual == expected)
        return equal if op in {"==", "eq"} else not equal

    dec_a, dec_b = _to_decimal(actual), _to_decimal(expected)
    if dec_a is None or dec_b is None:
        return False
    if op in {">", "gt"}:
        return dec_a > dec_b
    if op in {">=", "gte"}:
        return dec_a >= dec_b
    if op in {"<", "lt"}:
        return dec_a < dec_b
    if op in {"<=", "lte"}:
        return dec_a <= dec_b
    return False


def evaluate_step_condition(condition_json: dict[str, Any] | None, payload: dict[str, Any]) -> bool:
    """Evaluates declarative threshold conditions (`condition_json`) safely without eval/exec.

    Supported formats:
      - `{}` or `None` -> True (unconditional stage)
      - `{"field": "amount", "op": ">", "value": 50000}`
      - `{"all": [cond1, cond2]}` / `{"any": [cond1, cond2]}`
      - Shorthand map: `{"discount_percent": {">": 20}, "currency": {"==": "USD"}}`
    """
    if not condition_json:
        return True
    if not isinstance(condition_json, dict):
        raise ApprovalEngineError(422, "INVALID_CONDITION_JSON", "condition_json must be a JSON object.")

    if "all" in condition_json:
        clauses = condition_json["all"]
        if not isinstance(clauses, list):
            raise ApprovalEngineError(422, "INVALID_CONDITION_JSON", "'all' must be a list of conditions.")
        return all(evaluate_step_condition(clause, payload) for clause in clauses)

    if "any" in condition_json:
        clauses = condition_json["any"]
        if not isinstance(clauses, list):
            raise ApprovalEngineError(422, "INVALID_CONDITION_JSON", "'any' must be a list of conditions.")
        return any(evaluate_step_condition(clause, payload) for clause in clauses)

    if "field" in condition_json and "op" in condition_json:
        field_name = str(condition_json["field"]).strip()
        op = str(condition_json["op"]).strip()
        found, actual = _resolve_dotted_field(payload, field_name)
        if not found:
            return False
        return _compare_operator(actual, op, condition_json.get("value"))

    # Shorthand dict: {"amount": {">": 50000}, "discount_percent": {"gte": 20}}
    for field_name, expr in condition_json.items():
        found, actual = _resolve_dotted_field(payload, str(field_name))
        if not found:
            return False
        if isinstance(expr, dict):
            for op, expected in expr.items():
                if not _compare_operator(actual, str(op), expected):
                    return False
        else:
            if not _compare_operator(actual, "==", expr):
                return False
    return True


# ------------------------------------------------------------------
# Core Multi-Stage Approval Engine Service
# ------------------------------------------------------------------
class ApprovalEngineService:
    """Stateful, deterministic core engine enforcing SoD, tamper verification,
    conditional routing, parallel quorum, delegations, return-to-maker, and idempotency.
    """

    def __init__(self, *, tenant_slug: str = "default-school") -> None:
        self.tenant_slug = validate_tenant_slug(tenant_slug)
        self.workflows: dict[str, ApprovalWorkflowRecord] = {}
        self.steps_by_workflow: dict[str, list[ApprovalWorkflowStepRecord]] = {}
        self.delegations: dict[str, ApprovalDelegationRecord] = {}
        self.instances: dict[str, ApprovalInstanceRecord] = {}
        self.tasks_by_instance: dict[str, list[ApprovalStepTaskRecord]] = {}
        self.execution_log: list[dict[str, Any]] = []

    # --------------------------------------------------------------
    # Workflow & Step CRUD
    # --------------------------------------------------------------
    def create_workflow(
        self,
        *,
        code: str,
        name_en: str,
        name_ar: str,
        entity_type: str,
        campus_id: str | None = None,
        sector_scope: str = "ALL",
        description_en: str | None = None,
        description_ar: str | None = None,
        created_by: str | None = None,
        workflow_id: str | None = None,
    ) -> ApprovalWorkflowRecord:
        clean_code = (code or "").strip().upper()
        if not clean_code or len(clean_code) > 64:
            raise ApprovalEngineError(422, "INVALID_WORKFLOW_CODE", "Workflow code must be 1..64 characters.")
        if any(w.code == clean_code for w in self.workflows.values()):
            raise ApprovalEngineError(409, "DUPLICATE_WORKFLOW_CODE", f"Workflow code '{clean_code}' already exists.")

        wf = ApprovalWorkflowRecord(
            id=workflow_id or str(uuid4()),
            code=clean_code,
            name_en=name_en.strip(),
            name_ar=name_ar.strip(),
            entity_type=validate_entity_type(entity_type),
            campus_id=campus_id,
            sector_scope=validate_sector_scope(sector_scope),
            description_en=description_en,
            description_ar=description_ar,
            created_by=created_by,
        )
        self.workflows[wf.id] = wf
        self.steps_by_workflow[wf.id] = []
        return wf

    def add_workflow_step(
        self,
        *,
        workflow_id: str,
        step_order: int,
        step_name_en: str,
        step_name_ar: str,
        execution_mode: str = "SEQUENTIAL",
        required_approvals: int = 1,
        target_role_code: str | None = None,
        target_user_id: str | None = None,
        sla_hours: int = 24,
        escalation_role_code: str | None = None,
        condition_json: dict[str, Any] | None = None,
        allow_delegation: bool = True,
        step_id: str | None = None,
    ) -> ApprovalWorkflowStepRecord:
        if workflow_id not in self.workflows:
            raise ApprovalEngineError(404, "WORKFLOW_NOT_FOUND", "Approval workflow not found.")
        if step_order < 1:
            raise ApprovalEngineError(422, "INVALID_STEP_ORDER", "step_order must be >= 1.")
        if not target_role_code and not target_user_id:
            raise ApprovalEngineError(
                422,
                "MISSING_STEP_TARGET",
                "Each approval step must specify either target_role_code or target_user_id.",
            )
        if sla_hours < 1 or sla_hours > 8760:
            raise ApprovalEngineError(422, "INVALID_SLA_HOURS", "sla_hours must be between 1 and 8760.")

        mode, req_count = validate_execution_mode(execution_mode, required_approvals)
        cond = dict(condition_json or {})
        # Validate condition syntax eagerly on step registration
        evaluate_step_condition(cond, {})

        existing_steps = self.steps_by_workflow[workflow_id]
        if any(s.step_order == step_order for s in existing_steps):
            raise ApprovalEngineError(
                409,
                "DUPLICATE_STEP_ORDER",
                f"Workflow already has a step with step_order={step_order}.",
            )

        step = ApprovalWorkflowStepRecord(
            id=step_id or str(uuid4()),
            workflow_id=workflow_id,
            step_order=step_order,
            step_name_en=step_name_en.strip(),
            step_name_ar=step_name_ar.strip(),
            execution_mode=mode,
            required_approvals=req_count,
            target_role_code=target_role_code.strip().upper() if target_role_code else None,
            target_user_id=target_user_id,
            sla_hours=sla_hours,
            escalation_role_code=escalation_role_code.strip().upper() if escalation_role_code else None,
            condition_json=cond,
            allow_delegation=allow_delegation,
        )
        existing_steps.append(step)
        existing_steps.sort(key=lambda s: s.step_order)
        return step

    # --------------------------------------------------------------
    # Delegation CRUD & Active Window Resolution
    # --------------------------------------------------------------
    def create_delegation(
        self,
        *,
        delegator_user_id: str,
        delegate_user_id: str,
        starts_at: datetime,
        ends_at: datetime,
        workflow_id: str | None = None,
        campus_id: str | None = None,
        reason_en: str | None = None,
        reason_ar: str | None = None,
        delegator_roles: list[str] | None = None,
        delegation_id: str | None = None,
    ) -> ApprovalDelegationRecord:
        if delegator_user_id == delegate_user_id:
            raise ApprovalEngineError(
                422,
                "SELF_DELEGATION_FORBIDDEN",
                "A user cannot delegate approval authority to themselves.",
            )
        start_utc = _normalize_utc(starts_at)
        end_utc = _normalize_utc(ends_at)
        if end_utc <= start_utc:
            raise ApprovalEngineError(
                422,
                "INVALID_DELEGATION_WINDOW",
                "Delegation ends_at must be strictly after starts_at.",
            )
        if workflow_id is not None and workflow_id not in self.workflows:
            raise ApprovalEngineError(404, "WORKFLOW_NOT_FOUND", "Referenced delegation workflow not found.")

        record = ApprovalDelegationRecord(
            id=delegation_id or str(uuid4()),
            delegator_user_id=delegator_user_id,
            delegate_user_id=delegate_user_id,
            workflow_id=workflow_id,
            campus_id=campus_id,
            starts_at=start_utc,
            ends_at=end_utc,
            reason_en=reason_en,
            reason_ar=reason_ar,
            is_active=True,
            delegator_roles=[r.strip().upper() for r in (delegator_roles or [])],
        )
        self.delegations[record.id] = record
        return record

    def revoke_delegation(self, delegation_id: str) -> ApprovalDelegationRecord:
        record = self.delegations.get(delegation_id)
        if not record:
            raise ApprovalEngineError(404, "DELEGATION_NOT_FOUND", "Delegation not found.")
        record.is_active = False
        return record

    def find_active_delegation_for_step(
        self,
        *,
        actor: ApprovalActor,
        instance: ApprovalInstanceRecord,
        step: ApprovalWorkflowStepRecord,
        now: datetime,
    ) -> tuple[ApprovalDelegationRecord | None, bool]:
        """Returns `(matching_active_delegation, found_expired_or_inactive_match)`."""
        now_utc = _normalize_utc(now)
        found_expired = False

        for deleg in self.delegations.values():
            if deleg.delegate_user_id != actor.user_id:
                continue
            if deleg.workflow_id is not None and deleg.workflow_id != instance.workflow_id:
                continue
            if deleg.campus_id is not None and deleg.campus_id != instance.campus_id:
                continue

            # Check if delegator is authorized for this step
            delegator_roles = set(deleg.delegator_roles) | set(
                r.upper() for r in actor.delegator_roles_by_user_id.get(deleg.delegator_user_id, [])
            )
            delegator_matches_step = (
                (step.target_user_id is not None and step.target_user_id == deleg.delegator_user_id)
                or (step.target_role_code is not None and step.target_role_code in delegator_roles)
            )
            if not delegator_matches_step:
                continue

            if not deleg.is_active or not (deleg.starts_at <= now_utc < deleg.ends_at):
                found_expired = True
                continue

            return deleg, False

        return None, found_expired

    # --------------------------------------------------------------
    # Workflow Resolution & Applicable Steps
    # --------------------------------------------------------------
    def resolve_workflow(
        self,
        *,
        entity_type: str,
        campus_id: str | None = None,
        sector: str = "ALL",
        workflow_id: str | None = None,
    ) -> ApprovalWorkflowRecord:
        et = validate_entity_type(entity_type)
        sec = validate_sector_scope(sector)

        if workflow_id:
            wf = self.workflows.get(workflow_id)
            if not wf or not wf.is_active:
                raise ApprovalEngineError(404, "WORKFLOW_NOT_FOUND", "Active approval workflow not found.")
            if wf.entity_type != et:
                raise ApprovalEngineError(422, "WORKFLOW_ENTITY_MISMATCH", "Workflow entity_type does not match request.")
            return wf

        candidates = [
            wf
            for wf in self.workflows.values()
            if wf.is_active
            and wf.entity_type == et
            and (wf.campus_id is None or wf.campus_id == campus_id)
            and (wf.sector_scope == "ALL" or wf.sector_scope == sec)
        ]
        if not candidates:
            raise ApprovalEngineError(
                404,
                "NO_MATCHING_WORKFLOW",
                f"No active approval workflow configured for entity_type '{et}'.",
            )
        # Prefer most specific match: campus-specific + sector-specific first
        candidates.sort(
            key=lambda w: (
                1 if w.campus_id is not None else 0,
                1 if w.sector_scope != "ALL" else 0,
                w.version,
            ),
            reverse=True,
        )
        return candidates[0]

    def get_applicable_steps(
        self,
        workflow_id: str,
        payload_snapshot: dict[str, Any],
    ) -> list[ApprovalWorkflowStepRecord]:
        steps = self.steps_by_workflow.get(workflow_id, [])
        return [s for s in steps if evaluate_step_condition(s.condition_json, payload_snapshot)]

    # --------------------------------------------------------------
    # Submit Approval Instance
    # --------------------------------------------------------------
    def submit_instance(
        self,
        *,
        entity_type: str,
        entity_id: str,
        maker_user_id: str,
        payload_snapshot: dict[str, Any],
        campus_id: str | None = None,
        sector: str = "ALL",
        workflow_id: str | None = None,
        now: datetime | None = None,
    ) -> ApprovalInstanceRecord:
        now_utc = _normalize_utc(now or datetime.now(timezone.utc))
        wf = self.resolve_workflow(
            entity_type=entity_type,
            campus_id=campus_id,
            sector=sector,
            workflow_id=workflow_id,
        )
        applicable_steps = self.get_applicable_steps(wf.id, payload_snapshot)
        if not applicable_steps:
            raise ApprovalEngineError(
                422,
                "NO_APPLICABLE_WORKFLOW_STEPS",
                "Workflow has no matching steps for the submitted payload conditions.",
            )

        payload_copy = json.loads(json.dumps(_canonicalize_value(payload_snapshot)))
        payload_hash = compute_payload_sha256(payload_copy)
        first_step = applicable_steps[0]

        instance = ApprovalInstanceRecord(
            id=str(uuid4()),
            workflow_id=wf.id,
            entity_type=wf.entity_type,
            entity_id=str(entity_id).strip(),
            maker_user_id=maker_user_id,
            campus_id=campus_id,
            status="PENDING",
            payload_snapshot_json=payload_copy,
            payload_sha256=payload_hash,
            current_step_order=first_step.step_order,
            resubmission_count=0,
            due_at=now_utc + timedelta(hours=first_step.sla_hours),
            created_at=now_utc,
            updated_at=now_utc,
        )
        self.instances[instance.id] = instance
        self.tasks_by_instance[instance.id] = []
        return instance

    # --------------------------------------------------------------
    # Decision Core (Approve / Reject / Request Changes)
    # --------------------------------------------------------------
    def decide_instance(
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
        on_execute: Callable[[ApprovalInstanceRecord], dict[str, Any]] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        now_utc = _normalize_utc(now or datetime.now(timezone.utc))
        norm_decision = (decision or "").strip().upper()
        if norm_decision not in {"APPROVED", "REJECTED", "CHANGES_REQUESTED"}:
            raise ApprovalEngineError(422, "INVALID_DECISION", f"Unsupported approval decision '{norm_decision}'.")

        clean_idem_key = validate_idempotency_key(idempotency_key)

        instance = self.instances.get(instance_id)
        if not instance:
            raise ApprovalEngineError(404, "INSTANCE_NOT_FOUND", "Approval instance not found.")

        tasks = self.tasks_by_instance.setdefault(instance.id, [])

        # 1. Idempotency replay check FIRST (safe for double-clicks / network retries)
        for existing in tasks:
            if existing.idempotency_key == clean_idem_key:
                return {
                    "instance": instance,
                    "task": existing,
                    "idempotent_replay": True,
                    "executed_now": False,
                }

        # 2. Enforce active review state
        if instance.status not in ACTIVE_DECISION_STATUSES:
            raise ApprovalEngineError(
                409,
                "INSTANCE_NOT_DECIDABLE",
                f"Cannot apply '{norm_decision}' to approval instance in status '{instance.status}'.",
            )

        # 3. Unconditional Segregation of Duties (SoD) — Maker can NEVER decide own submission
        if actor.user_id == instance.maker_user_id:
            raise ApprovalEngineError(
                403,
                "SOD_SELF_APPROVAL_FORBIDDEN",
                "Segregation of Duties violation: the maker who submitted this request cannot approve, reject, or review it.",
            )

        # 4. Campus ABAC isolation
        if instance.campus_id and not actor.has_all_campus_access:
            allowed = {str(cid).strip().lower() for cid in actor.campus_ids}
            if str(instance.campus_id).strip().lower() not in allowed:
                raise ApprovalEngineError(
                    403,
                    "CAMPUS_ACCESS_DENIED",
                    "Actor does not have campus scope access for this approval instance.",
                )

        # 5. Strict Attachment URL confinement under /media/{tenant_slug}/approvals/
        validated_attachments = [
            validate_approval_attachment_url(url, tenant_slug=self.tenant_slug)
            for url in (attachment_urls or [])
        ]

        # 6. Resolve current applicable step
        applicable_steps = self.get_applicable_steps(instance.workflow_id, instance.payload_snapshot_json)
        current_step = next(
            (s for s in applicable_steps if s.step_order == instance.current_step_order),
            None,
        )
        if not current_step:
            raise ApprovalEngineError(409, "STEP_NOT_FOUND", "Current approval step could not be resolved.")

        # 7. Authorize reviewer directly or via active non-expired delegation
        actor_roles = {r.strip().upper() for r in actor.roles}
        direct_authorized = (
            (current_step.target_user_id is not None and current_step.target_user_id == actor.user_id)
            or (current_step.target_role_code is not None and current_step.target_role_code in actor_roles)
        )

        delegated_from_user_id: str | None = None
        if not direct_authorized:
            if not current_step.allow_delegation:
                raise ApprovalEngineError(
                    403,
                    "REVIEWER_NOT_AUTHORIZED",
                    "Actor is not authorized for this approval stage and delegation is disabled.",
                )
            active_deleg, found_expired = self.find_active_delegation_for_step(
                actor=actor,
                instance=instance,
                step=current_step,
                now=now_utc,
            )
            if active_deleg is None:
                if found_expired:
                    raise ApprovalEngineError(
                        403,
                        "DELEGATION_EXPIRED_OR_INACTIVE",
                        "Delegation for this approval stage is expired, not yet active, or revoked.",
                    )
                raise ApprovalEngineError(
                    403,
                    "REVIEWER_NOT_AUTHORIZED",
                    "Actor does not hold the required role, assignment, or active delegation for this stage.",
                )
            # SoD check on delegator as well: maker cannot delegate away approval of their own submission!
            if active_deleg.delegator_user_id == instance.maker_user_id:
                raise ApprovalEngineError(
                    403,
                    "SOD_DELEGATED_SELF_APPROVAL_FORBIDDEN",
                    "Segregation of Duties violation: a delegate cannot approve a request submitted by their delegator.",
                )
            delegated_from_user_id = active_deleg.delegator_user_id

        current_cycle = instance.resubmission_count + 1

        # 8. Block duplicate decision by the same actor in the same step & cycle (protects parallel quorum)
        already_acted = any(
            t.cycle_number == current_cycle
            and t.step_order == current_step.step_order
            and t.acted_by_user_id == actor.user_id
            and t.decision in {"APPROVED", "REJECTED", "CHANGES_REQUESTED"}
            for t in tasks
        )
        if already_acted:
            raise ApprovalEngineError(
                409,
                "DUPLICATE_REVIEWER_DECISION",
                "This reviewer has already recorded a decision for the current approval stage.",
            )

        # 9. Determine if this approval completes the FINAL stage -> enforce payload tamper verification BEFORE mutating!
        prior_approvals_count = sum(
            1
            for t in tasks
            if t.cycle_number == current_cycle
            and t.step_order == current_step.step_order
            and t.decision == "APPROVED"
        )
        will_complete_step = (
            norm_decision == "APPROVED" and (prior_approvals_count + 1) >= current_step.required_approvals
        )
        next_step = next(
            (s for s in applicable_steps if s.step_order > current_step.step_order),
            None,
        )
        is_final_execution = will_complete_step and next_step is None

        if is_final_execution:
            payload_to_verify = (
                live_payload if live_payload is not None else instance.payload_snapshot_json
            )
            verify_payload_integrity(instance.payload_sha256, payload_to_verify)

        # 10. Record immutable task decision
        task = ApprovalStepTaskRecord(
            id=str(uuid4()),
            instance_id=instance.id,
            step_id=current_step.id,
            step_order=current_step.step_order,
            cycle_number=current_cycle,
            assigned_role_code=current_step.target_role_code,
            assigned_user_id=current_step.target_user_id,
            acted_by_user_id=actor.user_id,
            delegated_from_user_id=delegated_from_user_id,
            decision=norm_decision,
            remarks_en=remarks_en,
            remarks_ar=remarks_ar,
            attachment_urls_json=validated_attachments,
            idempotency_key=clean_idem_key,
            decided_at=now_utc,
            due_at=instance.due_at,
            created_at=now_utc,
        )
        tasks.append(task)

        executed_now = False
        if norm_decision == "REJECTED":
            instance.status = "REJECTED"
        elif norm_decision == "CHANGES_REQUESTED":
            instance.status = "CHANGES_REQUESTED"
        elif norm_decision == "APPROVED":
            if not will_complete_step:
                # Parallel quorum still needs additional distinct approvers
                instance.status = "IN_REVIEW"
            elif next_step is not None:
                instance.current_step_order = next_step.step_order
                instance.status = "IN_REVIEW"
                instance.due_at = now_utc + timedelta(hours=next_step.sla_hours)
            else:
                instance.status = "APPROVED"
                instance.executed_at = now_utc
                executed_now = True
                exec_res = on_execute(instance) if on_execute else {"status": "EXECUTED"}
                instance.execution_result_json = exec_res
                self.execution_log.append(
                    {
                        "instance_id": instance.id,
                        "entity_type": instance.entity_type,
                        "entity_id": instance.entity_id,
                        "executed_at": now_utc.isoformat(),
                        "payload_sha256": instance.payload_sha256,
                        "idempotency_key": clean_idem_key,
                    }
                )

        instance.updated_at = now_utc
        return {
            "instance": instance,
            "task": task,
            "idempotent_replay": False,
            "executed_now": executed_now,
        }

    # --------------------------------------------------------------
    # Return-to-Maker Resubmission & Cancellation
    # --------------------------------------------------------------
    def resubmit_instance(
        self,
        *,
        instance_id: str,
        actor: ApprovalActor,
        revised_payload: dict[str, Any],
        now: datetime | None = None,
    ) -> ApprovalInstanceRecord:
        now_utc = _normalize_utc(now or datetime.now(timezone.utc))
        instance = self.instances.get(instance_id)
        if not instance:
            raise ApprovalEngineError(404, "INSTANCE_NOT_FOUND", "Approval instance not found.")
        if instance.status != "CHANGES_REQUESTED":
            raise ApprovalEngineError(
                409,
                "RESUBMISSION_NOT_ALLOWED",
                f"Only instances in CHANGES_REQUESTED status can be resubmitted (current: '{instance.status}').",
            )
        if actor.user_id != instance.maker_user_id:
            raise ApprovalEngineError(
                403,
                "MAKER_ONLY_RESUBMISSION",
                "Only the original maker can revise and resubmit a CHANGES_REQUESTED approval instance.",
            )

        payload_copy = json.loads(json.dumps(_canonicalize_value(revised_payload)))
        applicable_steps = self.get_applicable_steps(instance.workflow_id, payload_copy)
        if not applicable_steps:
            raise ApprovalEngineError(
                422,
                "NO_APPLICABLE_WORKFLOW_STEPS",
                "Revised payload does not match any step in the approval workflow.",
            )

        first_step = applicable_steps[0]
        instance.payload_snapshot_json = payload_copy
        instance.payload_sha256 = compute_payload_sha256(payload_copy)
        instance.resubmission_count += 1
        instance.current_step_order = first_step.step_order
        instance.status = "PENDING"
        instance.due_at = now_utc + timedelta(hours=first_step.sla_hours)
        instance.executed_at = None
        instance.updated_at = now_utc
        return instance

    def cancel_instance(
        self,
        *,
        instance_id: str,
        actor: ApprovalActor,
        now: datetime | None = None,
    ) -> ApprovalInstanceRecord:
        now_utc = _normalize_utc(now or datetime.now(timezone.utc))
        instance = self.instances.get(instance_id)
        if not instance:
            raise ApprovalEngineError(404, "INSTANCE_NOT_FOUND", "Approval instance not found.")
        if instance.status not in CANCELLABLE_STATUSES:
            raise ApprovalEngineError(
                409,
                "CANCELLATION_NOT_ALLOWED",
                f"Cannot cancel approval instance in terminal status '{instance.status}'.",
            )
        actor_roles = {r.strip().upper() for r in actor.roles}
        is_admin = bool(actor_roles & {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL"})
        if actor.user_id != instance.maker_user_id and not is_admin:
            raise ApprovalEngineError(
                403,
                "CANCEL_FORBIDDEN",
                "Only the maker or an administrator can cancel an active approval instance.",
            )
        if instance.campus_id and not actor.has_all_campus_access:
            allowed = {str(cid).strip().lower() for cid in actor.campus_ids}
            if str(instance.campus_id).strip().lower() not in allowed:
                raise ApprovalEngineError(403, "CAMPUS_ACCESS_DENIED", "Actor cannot cancel another campus's instance.")

        instance.status = "CANCELLED"
        instance.updated_at = now_utc
        return instance
