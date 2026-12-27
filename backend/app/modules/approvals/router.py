"""FastAPI Router for Enterprise Multi-Stage Approval Engine (/api/v1/approvals/*) — Phase E8.1.

Enforces:
  - Database-per-Tenant isolation (`resolve_tenant`, `get_tenant_db`, PgBouncer `statement_cache_size=0`)
  - Wildcard RBAC (`require_permission`) + Campus ABAC (`assert_campus_access`)
  - PostgreSQL audit actor binding (`get_current_user` -> `set_pg_audit_actor`)
  - Strict Segregation of Duties (HTTP 403 when maker or delegator == maker)
  - Tamper-evident `payload_sha256` verification prior to final execution (HTTP 409)
  - UUIDv4 `Idempotency-Key` enforcement on approve / reject / request-changes
  - Strict attachment confinement under `/media/{tenant_slug}/approvals/`
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.approvals.service import (
    ACTIVE_DECISION_STATUSES,
    APPROVAL_INSTANCE_STATUSES,
    CANCELLABLE_STATUSES,
    MAX_APPROVAL_ATTACHMENT_BYTES,
    ApprovalEngineError,
    compute_payload_sha256,
    evaluate_step_condition,
    store_approval_attachment,
    validate_approval_attachment_url,
    validate_entity_type,
    validate_execution_mode,
    validate_idempotency_key,
    validate_sector_scope,
    verify_payload_integrity,
)
from app.modules.approvals.sla_and_notifications import enqueue_approval_event_db
from app.modules.approvals.wiring import execute_approved_entity_db

approvals_router = APIRouter(prefix="/api/v1/approvals", tags=["Enterprise Approval Engine"])
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))


def _raise_http(exc: ApprovalEngineError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.detail},
    ) from exc


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    return {}


def _is_approval_admin(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in user.roles}
    return bool(roles & {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL"}) or has_permission(
        user.permissions, "approvals.workflows.manage"
    )


# ------------------------------------------------------------------
# Request Payloads
# ------------------------------------------------------------------
class WorkflowCreatePayload(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name_en: str = Field(..., min_length=2, max_length=180)
    name_ar: str = Field(..., min_length=2, max_length=180)
    description_en: str | None = Field(default=None, max_length=2000)
    description_ar: str | None = Field(default=None, max_length=2000)
    entity_type: str = Field(..., min_length=3, max_length=48)
    campus_id: UUID | None = None
    sector_scope: Literal["ALL", "PRIVATE", "PUBLIC"] = "ALL"


class WorkflowUpdatePayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    description_en: str | None = Field(default=None, max_length=2000)
    description_ar: str | None = Field(default=None, max_length=2000)
    sector_scope: Literal["ALL", "PRIVATE", "PUBLIC"] | None = None
    is_active: bool | None = None


class WorkflowStepCreatePayload(BaseModel):
    step_order: int = Field(..., ge=1, le=50)
    step_name_en: str = Field(..., min_length=2, max_length=160)
    step_name_ar: str = Field(..., min_length=2, max_length=160)
    execution_mode: Literal["SEQUENTIAL", "PARALLEL_QUORUM"] = "SEQUENTIAL"
    required_approvals: int = Field(default=1, ge=1, le=20)
    target_role_code: str | None = Field(default=None, max_length=64)
    target_user_id: UUID | None = None
    sla_hours: int = Field(default=24, ge=1, le=8760)
    escalation_role_code: str | None = Field(default=None, max_length=64)
    condition_json: dict[str, Any] = Field(default_factory=dict)
    allow_delegation: bool = True


class WorkflowStepUpdatePayload(BaseModel):
    step_name_en: str | None = Field(default=None, min_length=2, max_length=160)
    step_name_ar: str | None = Field(default=None, min_length=2, max_length=160)
    execution_mode: Literal["SEQUENTIAL", "PARALLEL_QUORUM"] | None = None
    required_approvals: int | None = Field(default=None, ge=1, le=20)
    target_role_code: str | None = Field(default=None, max_length=64)
    target_user_id: UUID | None = None
    sla_hours: int | None = Field(default=None, ge=1, le=8760)
    escalation_role_code: str | None = Field(default=None, max_length=64)
    condition_json: dict[str, Any] | None = None
    allow_delegation: bool | None = None


class DelegationCreatePayload(BaseModel):
    delegator_user_id: UUID | None = None
    delegate_user_id: UUID
    workflow_id: UUID | None = None
    campus_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    reason_en: str | None = Field(default=None, max_length=500)
    reason_ar: str | None = Field(default=None, max_length=500)


class InstanceSubmitPayload(BaseModel):
    entity_type: str = Field(..., min_length=3, max_length=48)
    entity_id: str = Field(..., min_length=1, max_length=120)
    campus_id: UUID | None = None
    workflow_id: UUID | None = None
    payload_snapshot_json: dict[str, Any] = Field(default_factory=dict)


class InstanceDecisionPayload(BaseModel):
    remarks_en: str | None = Field(default=None, max_length=2000)
    remarks_ar: str | None = Field(default=None, max_length=2000)
    attachment_urls: list[str] = Field(default_factory=list, max_length=10)
    live_payload_snapshot: dict[str, Any] | None = None


class InstanceResubmitPayload(BaseModel):
    payload_snapshot_json: dict[str, Any]


# ------------------------------------------------------------------
# 1. Workflow & Step CRUD Endpoints
# ------------------------------------------------------------------
@approvals_router.get("/workflows")
async def list_workflows(
    entity_type: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    active_only: bool = Query(default=True),
    current_user: AuthenticatedUser = Depends(require_permission("approvals.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    where_clauses = ["1=1"]
    params: dict[str, Any] = {}
    if entity_type:
        try:
            params["entity_type"] = validate_entity_type(entity_type)
        except ApprovalEngineError as exc:
            _raise_http(exc)
        where_clauses.append("entity_type = :entity_type")
    if active_only:
        where_clauses.append("is_active = TRUE")
    if campus_id is not None:
        params["campus_id"] = str(campus_id)
        where_clauses.append("(campus_id IS NULL OR campus_id = CAST(:campus_id AS uuid))")
    elif not current_user.has_all_campus_access:
        params["allowed_campuses"] = [str(cid) for cid in current_user.campus_ids]
        where_clauses.append("(campus_id IS NULL OR campus_id::text = ANY(:allowed_campuses))")

    wf_rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, code, name_en, name_ar, description_en, description_ar,
                       entity_type, campus_id::text AS campus_id, sector_scope, is_active,
                       version, created_by::text AS created_by, created_at, updated_at
                FROM approval_workflows
                WHERE {' AND '.join(where_clauses)}
                ORDER BY entity_type ASC, code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    wf_ids = [r["id"] for r in wf_rows]
    steps_by_wf: dict[str, list[dict[str, Any]]] = {wid: [] for wid in wf_ids}
    if wf_ids:
        step_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, workflow_id::text AS workflow_id, step_order,
                           step_name_en, step_name_ar, execution_mode, required_approvals,
                           target_role_code, target_user_id::text AS target_user_id,
                           sla_hours, escalation_role_code, condition_json, allow_delegation
                    FROM approval_workflow_steps
                    WHERE workflow_id::text = ANY(:wf_ids)
                    ORDER BY workflow_id, step_order ASC
                    """
                ),
                {"wf_ids": wf_ids},
            )
        ).mappings().all()
        for step in step_rows:
            steps_by_wf[step["workflow_id"]].append(dict(step))

    items = [{**dict(r), "steps": steps_by_wf.get(r["id"], [])} for r in wf_rows]
    return {"items": items, "total": len(items)}


@approvals_router.post("/workflows", status_code=status.HTTP_201_CREATED)
async def create_workflow(
    payload: WorkflowCreatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)
    try:
        entity_type = validate_entity_type(payload.entity_type)
        sector_scope = validate_sector_scope(payload.sector_scope)
    except ApprovalEngineError as exc:
        _raise_http(exc)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_workflows (
                    code, name_en, name_ar, description_en, description_ar,
                    entity_type, campus_id, sector_scope, created_by
                )
                VALUES (
                    :code, :name_en, :name_ar, :description_en, :description_ar,
                    :entity_type, CAST(:campus_id AS uuid), :sector_scope, CAST(:created_by AS uuid)
                )
                RETURNING id::text AS id, code, name_en, name_ar, entity_type,
                          campus_id::text AS campus_id, sector_scope, is_active, version, created_at
                """
            ),
            {
                "code": payload.code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "description_en": payload.description_en,
                "description_ar": payload.description_ar,
                "entity_type": entity_type,
                "campus_id": str(payload.campus_id) if payload.campus_id else None,
                "sector_scope": sector_scope,
                "created_by": current_user.user_id,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(row)


@approvals_router.patch("/workflows/{workflow_id}")
async def update_workflow(
    workflow_id: UUID,
    payload: WorkflowUpdatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id FROM approval_workflows WHERE id = CAST(:id AS uuid)"
            ),
            {"id": str(workflow_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval workflow not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    row = (
        await db.execute(
            text(
                """
                UPDATE approval_workflows
                SET name_en = COALESCE(:name_en, name_en),
                    name_ar = COALESCE(:name_ar, name_ar),
                    description_en = COALESCE(:description_en, description_en),
                    description_ar = COALESCE(:description_ar, description_ar),
                    sector_scope = COALESCE(:sector_scope, sector_scope),
                    is_active = COALESCE(:is_active, is_active),
                    version = version + 1,
                    updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, code, name_en, name_ar, entity_type,
                          campus_id::text AS campus_id, sector_scope, is_active, version, updated_at
                """
            ),
            {
                "id": str(workflow_id),
                "name_en": payload.name_en.strip() if payload.name_en else None,
                "name_ar": payload.name_ar.strip() if payload.name_ar else None,
                "description_en": payload.description_en,
                "description_ar": payload.description_ar,
                "sector_scope": payload.sector_scope,
                "is_active": payload.is_active,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(row)


@approvals_router.delete("/workflows/{workflow_id}")
async def deactivate_workflow(
    workflow_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id FROM approval_workflows WHERE id = CAST(:id AS uuid)"
            ),
            {"id": str(workflow_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval workflow not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    await db.execute(
        text(
            "UPDATE approval_workflows SET is_active = FALSE, updated_at = NOW() WHERE id = CAST(:id AS uuid)"
        ),
        {"id": str(workflow_id)},
    )
    await db.commit()
    return {"id": str(workflow_id), "is_active": False}


@approvals_router.post("/workflows/{workflow_id}/steps", status_code=status.HTTP_201_CREATED)
async def add_workflow_step(
    workflow_id: UUID,
    payload: WorkflowStepCreatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    wf = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id FROM approval_workflows WHERE id = CAST(:id AS uuid)"),
            {"id": str(workflow_id)},
        )
    ).mappings().first()
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval workflow not found.")
    if wf["campus_id"]:
        assert_campus_access(current_user, wf["campus_id"])
    if not payload.target_role_code and not payload.target_user_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Step must specify target_role_code or target_user_id.",
        )

    try:
        mode, req_approvals = validate_execution_mode(payload.execution_mode, payload.required_approvals)
        evaluate_step_condition(payload.condition_json, {})
    except ApprovalEngineError as exc:
        _raise_http(exc)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_workflow_steps (
                    workflow_id, step_order, step_name_en, step_name_ar,
                    execution_mode, required_approvals, target_role_code, target_user_id,
                    sla_hours, escalation_role_code, condition_json, allow_delegation
                )
                VALUES (
                    CAST(:workflow_id AS uuid), :step_order, :step_name_en, :step_name_ar,
                    :execution_mode, :required_approvals, :target_role_code, CAST(:target_user_id AS uuid),
                    :sla_hours, :escalation_role_code, CAST(:condition_json AS jsonb), :allow_delegation
                )
                RETURNING id::text AS id, workflow_id::text AS workflow_id, step_order,
                          step_name_en, step_name_ar, execution_mode, required_approvals,
                          target_role_code, target_user_id::text AS target_user_id,
                          sla_hours, escalation_role_code, condition_json, allow_delegation
                """
            ),
            {
                "workflow_id": str(workflow_id),
                "step_order": payload.step_order,
                "step_name_en": payload.step_name_en.strip(),
                "step_name_ar": payload.step_name_ar.strip(),
                "execution_mode": mode,
                "required_approvals": req_approvals,
                "target_role_code": payload.target_role_code.strip().upper() if payload.target_role_code else None,
                "target_user_id": str(payload.target_user_id) if payload.target_user_id else None,
                "sla_hours": payload.sla_hours,
                "escalation_role_code": (
                    payload.escalation_role_code.strip().upper() if payload.escalation_role_code else None
                ),
                "condition_json": json.dumps(payload.condition_json),
                "allow_delegation": payload.allow_delegation,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(row)


@approvals_router.patch("/workflows/{workflow_id}/steps/{step_id}")
async def update_workflow_step(
    workflow_id: UUID,
    step_id: UUID,
    payload: WorkflowStepUpdatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.execution_mode, s.required_approvals,
                       w.campus_id::text AS campus_id
                FROM approval_workflow_steps s
                JOIN approval_workflows w ON w.id = s.workflow_id
                WHERE s.id = CAST(:step_id AS uuid) AND s.workflow_id = CAST(:workflow_id AS uuid)
                """
            ),
            {"step_id": str(step_id), "workflow_id": str(workflow_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow step not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    next_mode = payload.execution_mode or existing["execution_mode"]
    next_req = payload.required_approvals if payload.required_approvals is not None else existing["required_approvals"]
    try:
        next_mode, next_req = validate_execution_mode(next_mode, int(next_req))
        if payload.condition_json is not None:
            evaluate_step_condition(payload.condition_json, {})
    except ApprovalEngineError as exc:
        _raise_http(exc)

    row = (
        await db.execute(
            text(
                """
                UPDATE approval_workflow_steps
                SET step_name_en = COALESCE(:step_name_en, step_name_en),
                    step_name_ar = COALESCE(:step_name_ar, step_name_ar),
                    execution_mode = :execution_mode,
                    required_approvals = :required_approvals,
                    target_role_code = COALESCE(:target_role_code, target_role_code),
                    target_user_id = COALESCE(CAST(:target_user_id AS uuid), target_user_id),
                    sla_hours = COALESCE(:sla_hours, sla_hours),
                    escalation_role_code = COALESCE(:escalation_role_code, escalation_role_code),
                    condition_json = COALESCE(CAST(:condition_json AS jsonb), condition_json),
                    allow_delegation = COALESCE(:allow_delegation, allow_delegation),
                    updated_at = NOW()
                WHERE id = CAST(:step_id AS uuid) AND workflow_id = CAST(:workflow_id AS uuid)
                RETURNING id::text AS id, workflow_id::text AS workflow_id, step_order,
                          step_name_en, step_name_ar, execution_mode, required_approvals,
                          target_role_code, target_user_id::text AS target_user_id,
                          sla_hours, escalation_role_code, condition_json, allow_delegation
                """
            ),
            {
                "step_id": str(step_id),
                "workflow_id": str(workflow_id),
                "step_name_en": payload.step_name_en.strip() if payload.step_name_en else None,
                "step_name_ar": payload.step_name_ar.strip() if payload.step_name_ar else None,
                "execution_mode": next_mode,
                "required_approvals": next_req,
                "target_role_code": payload.target_role_code.strip().upper() if payload.target_role_code else None,
                "target_user_id": str(payload.target_user_id) if payload.target_user_id else None,
                "sla_hours": payload.sla_hours,
                "escalation_role_code": (
                    payload.escalation_role_code.strip().upper() if payload.escalation_role_code else None
                ),
                "condition_json": json.dumps(payload.condition_json) if payload.condition_json is not None else None,
                "allow_delegation": payload.allow_delegation,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(row)


@approvals_router.delete("/workflows/{workflow_id}/steps/{step_id}")
async def delete_workflow_step(
    workflow_id: UUID,
    step_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("approvals.workflows.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, w.campus_id::text AS campus_id
                FROM approval_workflow_steps s
                JOIN approval_workflows w ON w.id = s.workflow_id
                WHERE s.id = CAST(:step_id AS uuid) AND s.workflow_id = CAST(:workflow_id AS uuid)
                """
            ),
            {"step_id": str(step_id), "workflow_id": str(workflow_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow step not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    await db.execute(
        text("DELETE FROM approval_workflow_steps WHERE id = CAST(:step_id AS uuid)"),
        {"step_id": str(step_id)},
    )
    await db.commit()
    return {"deleted": True, "step_id": str(step_id)}


# ------------------------------------------------------------------
# 2. Out-of-Office Delegation CRUD Endpoints
# ------------------------------------------------------------------
@approvals_router.get("/delegations")
async def list_delegations(
    active_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    clauses = ["1=1"]
    params: dict[str, Any] = {"uid": current_user.user_id}
    if not _is_approval_admin(current_user):
        clauses.append("(delegator_user_id = CAST(:uid AS uuid) OR delegate_user_id = CAST(:uid AS uuid))")
    if active_only:
        clauses.append("is_active = TRUE AND starts_at <= NOW() AND ends_at > NOW()")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, delegator_user_id::text AS delegator_user_id,
                       delegate_user_id::text AS delegate_user_id,
                       workflow_id::text AS workflow_id, campus_id::text AS campus_id,
                       starts_at, ends_at, reason_en, reason_ar, is_active, created_at
                FROM approval_delegations
                WHERE {' AND '.join(clauses)}
                ORDER BY starts_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return {"items": [dict(r) for r in rows], "total": len(rows)}


@approvals_router.post("/delegations", status_code=status.HTTP_201_CREATED)
async def create_delegation(
    payload: DelegationCreatePayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    delegator_id = str(payload.delegator_user_id or current_user.user_id)
    if delegator_id != current_user.user_id and not _is_approval_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can create approval delegations on behalf of another user.",
        )
    if delegator_id == str(payload.delegate_user_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A user cannot delegate approval authority to themselves.",
        )
    if payload.ends_at <= payload.starts_at:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Delegation ends_at must be strictly after starts_at.",
        )
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_delegations (
                    delegator_user_id, delegate_user_id, workflow_id, campus_id,
                    starts_at, ends_at, reason_en, reason_ar, created_by
                )
                VALUES (
                    CAST(:delegator_user_id AS uuid), CAST(:delegate_user_id AS uuid),
                    CAST(:workflow_id AS uuid), CAST(:campus_id AS uuid),
                    :starts_at, :ends_at, :reason_en, :reason_ar, CAST(:created_by AS uuid)
                )
                RETURNING id::text AS id, delegator_user_id::text AS delegator_user_id,
                          delegate_user_id::text AS delegate_user_id,
                          workflow_id::text AS workflow_id, campus_id::text AS campus_id,
                          starts_at, ends_at, reason_en, reason_ar, is_active, created_at
                """
            ),
            {
                "delegator_user_id": delegator_id,
                "delegate_user_id": str(payload.delegate_user_id),
                "workflow_id": str(payload.workflow_id) if payload.workflow_id else None,
                "campus_id": str(payload.campus_id) if payload.campus_id else None,
                "starts_at": payload.starts_at,
                "ends_at": payload.ends_at,
                "reason_en": payload.reason_en,
                "reason_ar": payload.reason_ar,
                "created_by": current_user.user_id,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(row)


@approvals_router.patch("/delegations/{delegation_id}/revoke")
async def revoke_delegation(
    delegation_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id::text AS id, delegator_user_id::text AS delegator_user_id FROM approval_delegations WHERE id = CAST(:id AS uuid)"
            ),
            {"id": str(delegation_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delegation not found.")
    if existing["delegator_user_id"] != current_user.user_id and not _is_approval_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the delegator or an administrator can revoke this delegation.",
        )

    await db.execute(
        text("UPDATE approval_delegations SET is_active = FALSE, updated_at = NOW() WHERE id = CAST(:id AS uuid)"),
        {"id": str(delegation_id)},
    )
    await db.commit()
    return {"id": str(delegation_id), "is_active": False}


@approvals_router.delete("/delegations/{delegation_id}")
async def delete_delegation(
    delegation_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id::text AS id, delegator_user_id::text AS delegator_user_id FROM approval_delegations WHERE id = CAST(:id AS uuid)"
            ),
            {"id": str(delegation_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delegation not found.")
    if existing["delegator_user_id"] != current_user.user_id and not _is_approval_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the delegator or an administrator can delete this delegation.",
        )

    await db.execute(
        text("DELETE FROM approval_delegations WHERE id = CAST(:id AS uuid)"),
        {"id": str(delegation_id)},
    )
    await db.commit()
    return {"deleted": True, "id": str(delegation_id)}


# ------------------------------------------------------------------
# 3. Approval Instance Submission, Listing & Inspection
# ------------------------------------------------------------------
@approvals_router.get("/instances")
async def list_instances(
    status_filter: str | None = Query(default=None, alias="status"),
    entity_type: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    mine_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    clauses = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter:
        norm_status = status_filter.strip().upper()
        if norm_status not in APPROVAL_INSTANCE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unsupported approval status filter: {norm_status}",
            )
        params["status"] = norm_status
        clauses.append("status = :status")
    if entity_type:
        try:
            params["entity_type"] = validate_entity_type(entity_type)
        except ApprovalEngineError as exc:
            _raise_http(exc)
        clauses.append("entity_type = :entity_type")
    if mine_only:
        params["maker_user_id"] = current_user.user_id
        clauses.append("maker_user_id = CAST(:maker_user_id AS uuid)")
    if campus_id is not None:
        params["campus_id"] = str(campus_id)
        clauses.append("campus_id = CAST(:campus_id AS uuid)")
    elif not current_user.has_all_campus_access:
        params["allowed_campuses"] = [str(cid) for cid in current_user.campus_ids]
        clauses.append("(campus_id IS NULL OR campus_id::text = ANY(:allowed_campuses))")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                       campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                       status, payload_snapshot_json, payload_sha256, current_step_order,
                       resubmission_count, due_at, executed_at, created_at, updated_at
                FROM approval_instances
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return {"items": [dict(r) for r in rows], "total": len(rows)}


@approvals_router.get("/instances/{instance_id}")
async def get_instance_detail(
    instance_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    instance = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                       campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                       status, payload_snapshot_json, payload_sha256, current_step_order,
                       resubmission_count, due_at, executed_at, execution_result_json,
                       created_at, updated_at
                FROM approval_instances
                WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval instance not found.")
    if instance["campus_id"]:
        assert_campus_access(current_user, instance["campus_id"])

    tasks = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, step_id::text AS step_id, step_order, cycle_number,
                       assigned_role_code, assigned_user_id::text AS assigned_user_id,
                       acted_by_user_id::text AS acted_by_user_id,
                       delegated_from_user_id::text AS delegated_from_user_id,
                       decision, remarks_en, remarks_ar, attachment_urls_json,
                       idempotency_key, decided_at, due_at, created_at
                FROM approval_step_tasks
                WHERE instance_id = CAST(:id AS uuid)
                ORDER BY cycle_number ASC, step_order ASC, created_at ASC
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().all()

    return {**dict(instance), "tasks": [dict(t) for t in tasks]}


@approvals_router.post("/instances", status_code=status.HTTP_201_CREATED)
async def submit_instance(
    payload: InstanceSubmitPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)

    try:
        entity_type = validate_entity_type(payload.entity_type)
        payload_hash = compute_payload_sha256(payload.payload_snapshot_json)
    except ApprovalEngineError as exc:
        _raise_http(exc)

    sector = (tenant.institution_sector or "PRIVATE").strip().upper()
    if payload.workflow_id:
        wf = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, entity_type
                    FROM approval_workflows
                    WHERE id = CAST(:wf_id AS uuid) AND is_active = TRUE
                    """
                ),
                {"wf_id": str(payload.workflow_id)},
            )
        ).mappings().first()
    else:
        wf = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, entity_type
                    FROM approval_workflows
                    WHERE entity_type = :entity_type
                      AND is_active = TRUE
                      AND (campus_id IS NULL OR campus_id = CAST(:campus_id AS uuid))
                      AND (sector_scope = 'ALL' OR sector_scope = :sector)
                    ORDER BY (campus_id IS NOT NULL) DESC, (sector_scope <> 'ALL') DESC, version DESC
                    LIMIT 1
                    """
                ),
                {
                    "entity_type": entity_type,
                    "campus_id": str(payload.campus_id) if payload.campus_id else None,
                    "sector": sector,
                },
            )
        ).mappings().first()

    if not wf:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No active approval workflow configured for entity_type '{entity_type}'.",
        )
    if wf["entity_type"] != entity_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Selected workflow entity_type does not match submission entity_type.",
        )

    steps = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, step_order, execution_mode, required_approvals,
                       target_role_code, target_user_id::text AS target_user_id,
                       sla_hours, condition_json, allow_delegation
                FROM approval_workflow_steps
                WHERE workflow_id = CAST(:wf_id AS uuid)
                ORDER BY step_order ASC
                """
            ),
            {"wf_id": wf["id"]},
        )
    ).mappings().all()

    applicable_steps = [
        dict(s)
        for s in steps
        if evaluate_step_condition(_parse_json_obj(s["condition_json"]), payload.payload_snapshot_json)
    ]
    if not applicable_steps:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Workflow has no applicable steps matching the submitted payload conditions.",
        )

    first_step = applicable_steps[0]
    due_at = datetime.now(timezone.utc) + timedelta(hours=int(first_step["sla_hours"]))

    row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_instances (
                    workflow_id, entity_type, entity_id, campus_id, maker_user_id,
                    status, payload_snapshot_json, payload_sha256, current_step_order, due_at
                )
                VALUES (
                    CAST(:workflow_id AS uuid), :entity_type, :entity_id,
                    CAST(:campus_id AS uuid), CAST(:maker_user_id AS uuid),
                    'PENDING', CAST(:payload_snapshot_json AS jsonb), :payload_sha256,
                    :current_step_order, :due_at
                )
                RETURNING id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                          campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                          status, payload_snapshot_json, payload_sha256, current_step_order,
                          resubmission_count, due_at, executed_at, created_at
                """
            ),
            {
                "workflow_id": wf["id"],
                "entity_type": entity_type,
                "entity_id": payload.entity_id.strip(),
                "campus_id": str(payload.campus_id) if payload.campus_id else None,
                "maker_user_id": current_user.user_id,
                "payload_snapshot_json": json.dumps(payload.payload_snapshot_json),
                "payload_sha256": payload_hash,
                "current_step_order": int(first_step["step_order"]),
                "due_at": due_at,
            },
        )
    ).mappings().first()
    await enqueue_approval_event_db(
        db,
        tenant_slug=tenant.slug,
        event_type="APPROVAL_REQUIRED",
        entity_type=entity_type,
        entity_id=payload.entity_id.strip(),
        instance_id=row["id"],
        step_order=int(first_step["step_order"]),
        campus_id=str(payload.campus_id) if payload.campus_id else None,
        target_role=first_step["target_role_code"],
        due_at_iso=due_at.isoformat(),
    )
    await db.commit()
    return dict(row)


# ------------------------------------------------------------------
# 4. Shared Transactional Decision Handler (Approve / Reject / Request Changes)
# ------------------------------------------------------------------
async def _apply_decision(
    *,
    instance_id: UUID,
    decision: Literal["APPROVED", "REJECTED", "CHANGES_REQUESTED"],
    payload: InstanceDecisionPayload,
    idempotency_key: str | None,
    tenant: TenantContext,
    current_user: AuthenticatedUser,
    db: AsyncSession,
) -> dict[str, Any]:
    try:
        clean_idem_key = validate_idempotency_key(idempotency_key)
        validated_attachments = [
            validate_approval_attachment_url(url, tenant_slug=tenant.slug)
            for url in payload.attachment_urls
        ]
    except ApprovalEngineError as exc:
        _raise_http(exc)

    # Row-level lock prevents parallel quorum race conditions
    instance = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                       campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                       status, payload_snapshot_json, payload_sha256, current_step_order,
                       resubmission_count, due_at, executed_at
                FROM approval_instances
                WHERE id = CAST(:id AS uuid)
                FOR UPDATE
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval instance not found.")

    # 1. Idempotent replay check FIRST
    existing_task = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, step_order, cycle_number, decision,
                       acted_by_user_id::text AS acted_by_user_id,
                       delegated_from_user_id::text AS delegated_from_user_id,
                       remarks_en, remarks_ar, attachment_urls_json, idempotency_key, decided_at
                FROM approval_step_tasks
                WHERE instance_id = CAST(:instance_id AS uuid) AND idempotency_key = :idem_key
                LIMIT 1
                """
            ),
            {"instance_id": str(instance_id), "idem_key": clean_idem_key},
        )
    ).mappings().first()
    if existing_task:
        return {
            "instance": dict(instance),
            "task": dict(existing_task),
            "idempotent_replay": True,
            "executed_now": False,
        }

    # 2. Enforce active state
    if instance["status"] not in ACTIVE_DECISION_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot apply '{decision}' to approval instance in status '{instance['status']}'.",
        )

    # 3. Unconditional Segregation of Duties (SoD)
    if str(current_user.user_id) == str(instance["maker_user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Segregation of Duties violation: maker cannot approve, reject, or review their own submission.",
        )

    # 4. Campus ABAC
    if instance["campus_id"]:
        assert_campus_access(current_user, instance["campus_id"])

    snapshot = _parse_json_obj(instance["payload_snapshot_json"])
    steps = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, step_order, execution_mode, required_approvals,
                       target_role_code, target_user_id::text AS target_user_id,
                       sla_hours, condition_json, allow_delegation
                FROM approval_workflow_steps
                WHERE workflow_id = CAST(:wf_id AS uuid)
                ORDER BY step_order ASC
                """
            ),
            {"wf_id": instance["workflow_id"]},
        )
    ).mappings().all()

    applicable_steps = [
        dict(s)
        for s in steps
        if evaluate_step_condition(_parse_json_obj(s["condition_json"]), snapshot)
    ]
    current_step = next(
        (s for s in applicable_steps if int(s["step_order"]) == int(instance["current_step_order"])),
        None,
    )
    if not current_step:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active approval stage could not be resolved for this instance.",
        )

    # 5. Direct reviewer, SLA-escalated role, or time-bounded delegation authorization
    actor_roles = {r.strip().upper() for r in current_user.roles}
    current_cycle = int(instance["resubmission_count"]) + 1
    direct_ok = (
        (current_step["target_user_id"] and str(current_step["target_user_id"]) == str(current_user.user_id))
        or (current_step["target_role_code"] and current_step["target_role_code"].upper() in actor_roles)
    )
    if not direct_ok and actor_roles:
        esc_match = (
            await db.execute(
                text(
                    """
                    SELECT 1 FROM approval_step_tasks
                    WHERE instance_id = CAST(:iid AS uuid)
                      AND cycle_number = :cycle_no
                      AND step_order = :step_order
                      AND decision = 'PENDING'
                      AND UPPER(assigned_role_code) = ANY(:actor_roles)
                    LIMIT 1
                    """
                ),
                {
                    "iid": str(instance_id),
                    "cycle_no": current_cycle,
                    "step_order": int(current_step["step_order"]),
                    "actor_roles": list(actor_roles),
                },
            )
        ).first()
        if esc_match:
            direct_ok = True
    delegated_from_user_id: str | None = None

    if not direct_ok:
        if not current_step["allow_delegation"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Actor is not authorized for this approval stage and delegation is disabled.",
            )
        deleg_rows = (
            await db.execute(
                text(
                    """
                    SELECT d.delegator_user_id::text AS delegator_user_id,
                           ARRAY_REMOVE(ARRAY_AGG(DISTINCT r.code), NULL) AS delegator_roles
                    FROM approval_delegations d
                    LEFT JOIN user_role_assignments ura ON ura.user_id = d.delegator_user_id
                    LEFT JOIN roles r ON r.id = ura.role_id
                    WHERE d.delegate_user_id = CAST(:actor_id AS uuid)
                      AND d.is_active = TRUE
                      AND d.starts_at <= NOW()
                      AND d.ends_at > NOW()
                      AND (d.workflow_id IS NULL OR d.workflow_id = CAST(:wf_id AS uuid))
                      AND (d.campus_id IS NULL OR d.campus_id = CAST(:campus_id AS uuid))
                    GROUP BY d.delegator_user_id
                    """
                ),
                {
                    "actor_id": current_user.user_id,
                    "wf_id": instance["workflow_id"],
                    "campus_id": instance["campus_id"],
                },
            )
        ).mappings().all()

        matched_delegator: str | None = None
        for drow in deleg_rows:
            d_uid = drow["delegator_user_id"]
            d_roles = {str(rc).upper() for rc in (drow["delegator_roles"] or [])}
            if (
                (current_step["target_user_id"] and str(current_step["target_user_id"]) == d_uid)
                or (current_step["target_role_code"] and current_step["target_role_code"].upper() in d_roles)
            ):
                matched_delegator = d_uid
                break

        if not matched_delegator:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Actor lacks required role, direct assignment, or active non-expired delegation.",
            )
        if matched_delegator == str(instance["maker_user_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Segregation of Duties violation: cannot act as delegate for the maker's own request.",
            )
        delegated_from_user_id = matched_delegator

    current_cycle = int(instance["resubmission_count"]) + 1

    # 6. Prevent duplicate approval by the same reviewer in the same step/cycle
    dup_actor = (
        await db.execute(
            text(
                """
                SELECT 1 FROM approval_step_tasks
                WHERE instance_id = CAST(:instance_id AS uuid)
                  AND cycle_number = :cycle_number
                  AND step_order = :step_order
                  AND acted_by_user_id = CAST(:actor_id AS uuid)
                  AND decision IN ('APPROVED', 'REJECTED', 'CHANGES_REQUESTED')
                LIMIT 1
                """
            ),
            {
                "instance_id": str(instance_id),
                "cycle_number": current_cycle,
                "step_order": int(current_step["step_order"]),
                "actor_id": current_user.user_id,
            },
        )
    ).first()
    if dup_actor:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This reviewer has already recorded a decision on the current approval stage.",
        )

    prior_approvals = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) FROM approval_step_tasks
                    WHERE instance_id = CAST(:instance_id AS uuid)
                      AND cycle_number = :cycle_number
                      AND step_order = :step_order
                      AND decision = 'APPROVED'
                    """
                ),
                {
                    "instance_id": str(instance_id),
                    "cycle_number": current_cycle,
                    "step_order": int(current_step["step_order"]),
                },
            )
        ).scalar_one()
    )

    will_complete_step = decision == "APPROVED" and (prior_approvals + 1) >= int(current_step["required_approvals"])
    next_step = next(
        (s for s in applicable_steps if int(s["step_order"]) > int(current_step["step_order"])),
        None,
    )
    is_final_execution = will_complete_step and next_step is None

    # 7. Tamper-evident payload SHA-256 verification BEFORE final execution
    if is_final_execution:
        live_record = payload.live_payload_snapshot if payload.live_payload_snapshot is not None else snapshot
        try:
            verify_payload_integrity(str(instance["payload_sha256"]), live_record)
        except ApprovalEngineError as exc:
            _raise_http(exc)

    now_utc = datetime.now(timezone.utc)
    task_row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_step_tasks (
                    instance_id, step_id, step_order, cycle_number,
                    assigned_role_code, assigned_user_id, acted_by_user_id,
                    delegated_from_user_id, decision, remarks_en, remarks_ar,
                    attachment_urls_json, idempotency_key, decided_at, due_at
                )
                VALUES (
                    CAST(:instance_id AS uuid), CAST(:step_id AS uuid), :step_order, :cycle_number,
                    :assigned_role_code, CAST(:assigned_user_id AS uuid), CAST(:acted_by_user_id AS uuid),
                    CAST(:delegated_from_user_id AS uuid), :decision, :remarks_en, :remarks_ar,
                    CAST(:attachment_urls_json AS jsonb), :idempotency_key, :decided_at, :due_at
                )
                RETURNING id::text AS id, step_order, cycle_number, decision,
                          acted_by_user_id::text AS acted_by_user_id,
                          delegated_from_user_id::text AS delegated_from_user_id,
                          remarks_en, remarks_ar, attachment_urls_json, idempotency_key, decided_at
                """
            ),
            {
                "instance_id": str(instance_id),
                "step_id": current_step["id"],
                "step_order": int(current_step["step_order"]),
                "cycle_number": current_cycle,
                "assigned_role_code": current_step["target_role_code"],
                "assigned_user_id": current_step["target_user_id"],
                "acted_by_user_id": current_user.user_id,
                "delegated_from_user_id": delegated_from_user_id,
                "decision": decision,
                "remarks_en": payload.remarks_en,
                "remarks_ar": payload.remarks_ar,
                "attachment_urls_json": json.dumps(validated_attachments),
                "idempotency_key": clean_idem_key,
                "decided_at": now_utc,
                "due_at": instance["due_at"],
            },
        )
    ).mappings().first()

    next_status = instance["status"]
    next_step_order = int(instance["current_step_order"])
    next_due_at = instance["due_at"]
    executed_at = instance["executed_at"]
    executed_now = False

    if decision == "REJECTED":
        next_status = "REJECTED"
    elif decision == "CHANGES_REQUESTED":
        next_status = "CHANGES_REQUESTED"
    elif decision == "APPROVED":
        if not will_complete_step:
            next_status = "IN_REVIEW"
        elif next_step is not None:
            next_status = "IN_REVIEW"
            next_step_order = int(next_step["step_order"])
            next_due_at = now_utc + timedelta(hours=int(next_step["sla_hours"]))
        else:
            next_status = "APPROVED"
            executed_at = now_utc
            executed_now = True

    exec_result_payload: dict[str, Any] = {
        "status": "EXECUTED",
        "verified_sha256": instance["payload_sha256"],
    }
    if executed_now:
        try:
            exec_result_payload = await execute_approved_entity_db(
                db,
                entity_type=str(instance["entity_type"]),
                entity_id=str(instance["entity_id"]),
                payload=snapshot,
                approval_instance_id=str(instance_id),
                approved_by_user_id=current_user.user_id,
                payload_sha256=str(instance["payload_sha256"]),
                campus_id=instance["campus_id"],
                maker_user_id=str(instance["maker_user_id"]),
                base_currency=(tenant.currency_code or "YER").upper(),
            )
        except ApprovalEngineError as exc:
            _raise_http(exc)

    updated_instance = (
        await db.execute(
            text(
                """
                UPDATE approval_instances
                SET status = :status,
                    current_step_order = :current_step_order,
                    due_at = :due_at,
                    executed_at = :executed_at,
                    execution_result_json = CASE
                        WHEN :executed_now THEN CAST(:exec_result AS jsonb)
                        ELSE execution_result_json
                    END,
                    updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                          campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                          status, payload_sha256, current_step_order, resubmission_count,
                          due_at, executed_at, execution_result_json, updated_at
                """
            ),
            {
                "id": str(instance_id),
                "status": next_status,
                "current_step_order": next_step_order,
                "due_at": next_due_at,
                "executed_at": executed_at,
                "executed_now": executed_now,
                "exec_result": json.dumps(exec_result_payload),
            },
        )
    ).mappings().first()

    # Emit bilingual outbox & signed HMAC-SHA256 webhook lifecycle events
    if decision == "CHANGES_REQUESTED":
        await enqueue_approval_event_db(
            db,
            tenant_slug=tenant.slug,
            event_type="APPROVAL_CHANGES_REQUESTED",
            entity_type=str(instance["entity_type"]),
            entity_id=str(instance["entity_id"]),
            instance_id=str(instance_id),
            step_order=int(current_step["step_order"]),
            campus_id=instance["campus_id"],
            remarks_en=payload.remarks_en,
            remarks_ar=payload.remarks_ar,
        )
    elif decision == "APPROVED" and will_complete_step and next_step is not None:
        await enqueue_approval_event_db(
            db,
            tenant_slug=tenant.slug,
            event_type="APPROVAL_REQUIRED",
            entity_type=str(instance["entity_type"]),
            entity_id=str(instance["entity_id"]),
            instance_id=str(instance_id),
            step_order=int(next_step["step_order"]),
            campus_id=instance["campus_id"],
            target_role=next_step["target_role_code"],
            due_at_iso=next_due_at.isoformat() if next_due_at else None,
        )
    elif next_status in {"APPROVED", "REJECTED"}:
        await enqueue_approval_event_db(
            db,
            tenant_slug=tenant.slug,
            event_type="APPROVAL_DECIDED",
            entity_type=str(instance["entity_type"]),
            entity_id=str(instance["entity_id"]),
            instance_id=str(instance_id),
            step_order=int(current_step["step_order"]),
            campus_id=instance["campus_id"],
            decision=next_status,
            remarks_en=payload.remarks_en,
            remarks_ar=payload.remarks_ar,
        )

    await db.commit()

    return {
        "instance": dict(updated_instance),
        "task": dict(task_row),
        "idempotent_replay": False,
        "executed_now": executed_now,
    }


@approvals_router.post("/instances/{instance_id}/approve")
async def approve_instance(
    instance_id: UUID,
    payload: InstanceDecisionPayload,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _apply_decision(
        instance_id=instance_id,
        decision="APPROVED",
        payload=payload,
        idempotency_key=idempotency_key,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )


@approvals_router.post("/instances/{instance_id}/reject")
async def reject_instance(
    instance_id: UUID,
    payload: InstanceDecisionPayload,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _apply_decision(
        instance_id=instance_id,
        decision="REJECTED",
        payload=payload,
        idempotency_key=idempotency_key,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )


@approvals_router.post("/instances/{instance_id}/request-changes")
async def request_changes_on_instance(
    instance_id: UUID,
    payload: InstanceDecisionPayload,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _apply_decision(
        instance_id=instance_id,
        decision="CHANGES_REQUESTED",
        payload=payload,
        idempotency_key=idempotency_key,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )


@approvals_router.post("/instances/{instance_id}/resubmit")
async def resubmit_instance(
    instance_id: UUID,
    payload: InstanceResubmitPayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    instance = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, workflow_id::text AS workflow_id,
                       campus_id::text AS campus_id, maker_user_id::text AS maker_user_id,
                       status, resubmission_count
                FROM approval_instances
                WHERE id = CAST(:id AS uuid)
                FOR UPDATE
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval instance not found.")
    if instance["status"] != "CHANGES_REQUESTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot resubmit approval instance in status '{instance['status']}'.",
        )
    if str(instance["maker_user_id"]) != str(current_user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the original maker can revise and resubmit a CHANGES_REQUESTED instance.",
        )
    if instance["campus_id"]:
        assert_campus_access(current_user, instance["campus_id"])

    try:
        new_sha256 = compute_payload_sha256(payload.payload_snapshot_json)
    except ApprovalEngineError as exc:
        _raise_http(exc)

    steps = (
        await db.execute(
            text(
                """
                SELECT step_order, sla_hours, condition_json
                FROM approval_workflow_steps
                WHERE workflow_id = CAST(:wf_id AS uuid)
                ORDER BY step_order ASC
                """
            ),
            {"wf_id": instance["workflow_id"]},
        )
    ).mappings().all()

    applicable = [
        dict(s)
        for s in steps
        if evaluate_step_condition(_parse_json_obj(s["condition_json"]), payload.payload_snapshot_json)
    ]
    if not applicable:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Revised payload does not match any workflow stage.",
        )

    first_step = applicable[0]
    due_at = datetime.now(timezone.utc) + timedelta(hours=int(first_step["sla_hours"]))
    updated = (
        await db.execute(
            text(
                """
                UPDATE approval_instances
                SET status = 'PENDING',
                    payload_snapshot_json = CAST(:payload_snapshot_json AS jsonb),
                    payload_sha256 = :payload_sha256,
                    current_step_order = :current_step_order,
                    resubmission_count = resubmission_count + 1,
                    due_at = :due_at,
                    executed_at = NULL,
                    updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, workflow_id::text AS workflow_id, entity_type, entity_id,
                          status, payload_snapshot_json, payload_sha256, current_step_order,
                          resubmission_count, due_at, updated_at
                """
            ),
            {
                "id": str(instance_id),
                "payload_snapshot_json": json.dumps(payload.payload_snapshot_json),
                "payload_sha256": new_sha256,
                "current_step_order": int(first_step["step_order"]),
                "due_at": due_at,
            },
        )
    ).mappings().first()
    await db.commit()
    return dict(updated)


@approvals_router.post("/instances/{instance_id}/cancel")
async def cancel_instance(
    instance_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    instance = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       maker_user_id::text AS maker_user_id, status
                FROM approval_instances
                WHERE id = CAST(:id AS uuid)
                FOR UPDATE
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval instance not found.")
    if instance["status"] not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel approval instance in terminal status '{instance['status']}'.",
        )
    if str(instance["maker_user_id"]) != str(current_user.user_id) and not _is_approval_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the maker or an administrator can cancel this approval instance.",
        )
    if instance["campus_id"]:
        assert_campus_access(current_user, instance["campus_id"])

    updated = (
        await db.execute(
            text(
                """
                UPDATE approval_instances
                SET status = 'CANCELLED', updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, status, updated_at
                """
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    await db.commit()
    return dict(updated)


@approvals_router.post("/instances/{instance_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_approval_attachment(
    instance_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    instance = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id FROM approval_instances WHERE id = CAST(:id AS uuid)"
            ),
            {"id": str(instance_id)},
        )
    ).mappings().first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval instance not found.")
    if instance["campus_id"]:
        assert_campus_access(current_user, instance["campus_id"])

    raw_bytes = await file.read(MAX_APPROVAL_ATTACHMENT_BYTES + 1)
    try:
        public_url, stored_path, sha256_hex = store_approval_attachment(
            MEDIA_ROOT,
            tenant_slug=tenant.slug,
            instance_id=str(instance_id),
            raw_bytes=raw_bytes,
            content_type=file.content_type or "application/octet-stream",
        )
    except ApprovalEngineError as exc:
        _raise_http(exc)

    return {
        "instance_id": str(instance_id),
        "attachment_url": public_url,
        "sha256": sha256_hex,
        "size_bytes": stored_path.stat().st_size,
    }
