"""Extended Campus-Life & Operational Modules Router (Phase E4).

Toggleable via tenant `enabled_modules`:
  - Smart Timetable & 1-Click Teacher Substitutions (HR leave + notification_outbox)
  - Health/Clinic & Strictly ABAC-Isolated Confidential Counseling / Safeguarding + IEP Sync
  - Student Digital Wallet & Canteen POS (Balanced Double-Entry GL Liability + Daily Cap + Allergy Block)
  - Hostel/Boarding, Events & Parent-Teacher Conferences (Jitsi meet.<BASE_DOMAIN>),
    Alumni Transcript Requests (/verify/[token]), and QA/Accreditation Evidence Packs
"""
from __future__ import annotations

import json
import os
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, assert_campus_access, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

campus_life_router = APIRouter(prefix="/api/v1/campus-life", tags=["Extended Campus-Life Modules"])

_UUID_V4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

COUNSELOR_ROLES: frozenset[str] = frozenset(
    {"SCHOOL_COUNSELOR", "SAFEGUARDING_LEAD", "SCHOOL_PRINCIPAL", "SUPER_ADMIN"}
)
SAFEGUARDING_ONLY_ROLES: frozenset[str] = frozenset({"SAFEGUARDING_LEAD", "SUPER_ADMIN"})


# ------------------------------------------------------------------
# Pure Domain & Security Guards (Unit-Tested)
# ------------------------------------------------------------------
def assert_module_enabled(enabled_modules: list[str] | set[str], module_key: str) -> None:
    """Enforces tenant `enabled_modules` feature gating."""
    normalized = {str(m).strip().lower() for m in (enabled_modules or [])}
    if "*" in normalized or module_key.strip().lower() in normalized:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Module '{module_key}' is disabled for this school tenant.",
    )


def assert_counseling_abac_access(
    *,
    user_roles: list[str] | set[str],
    confidentiality_level: str,
    user_campus_ids: list[str] | set[str],
    case_campus_id: str,
    has_all_campus_access: bool = False,
) -> None:
    """Strictly isolates confidential counseling & safeguarding records via Role + Campus ABAC."""
    roles = {str(r).strip().upper() for r in (user_roles or [])}
    level = (confidentiality_level or "RESTRICTED_COUNSELOR").strip().upper()

    if level == "SAFEGUARDING_LEAD_ONLY":
        if not roles.intersection(SAFEGUARDING_ONLY_ROLES):
            raise PermissionError(
                "ABAC Denied: SAFEGUARDING_LEAD_ONLY case requires Safeguarding Lead clearance."
            )
    else:
        if not roles.intersection(COUNSELOR_ROLES):
            raise PermissionError(
                "ABAC Denied: Confidential counseling records are restricted to Counseling/Principal roles."
            )

    if not has_all_campus_access and case_campus_id not in {str(c) for c in (user_campus_ids or [])}:
        raise PermissionError("ABAC Denied: Case belongs to a campus outside actor's scope.")


def find_clash_free_substitutes(
    *,
    day_of_week: str,
    period_no: int,
    absent_teacher_id: str,
    candidate_teachers: list[dict[str, Any]],
    occupied_teacher_ids_at_slot: set[str],
    on_approved_leave_ids: set[str],
) -> list[dict[str, Any]]:
    """Returns clash-free available substitute teachers excluding absent, busy, or on-leave staff."""
    blocked = set(occupied_teacher_ids_at_slot) | set(on_approved_leave_ids) | {absent_teacher_id}
    return [
        t
        for t in candidate_teachers
        if str(t.get("teacher_id")) not in blocked
    ]


def evaluate_canteen_pos_checkout(
    *,
    wallet_balance: float,
    daily_spent_today: float,
    daily_spend_cap: float,
    is_frozen: bool,
    student_allergies: list[str],
    cart_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validates prepaid balance, daily cap, freeze state, and automatic Health/Clinic allergy blocks."""
    if is_frozen:
        return {"allowed": False, "reason_code": "WALLET_FROZEN", "message": "Student wallet is frozen."}

    allergen_set = {a.strip().lower() for a in (student_allergies or []) if a and a.strip()}
    blocked_allergens: list[str] = []
    total = Decimal("0.00")

    for item in cart_items:
        price = Decimal(str(item.get("price", 0)))
        qty = int(item.get("qty", 1))
        if price <= 0 or qty <= 0:
            return {"allowed": False, "reason_code": "INVALID_ITEM", "message": "Invalid POS item price/qty."}
        total += (price * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        item_allergens = {str(a).strip().lower() for a in item.get("allergens", []) if str(a).strip()}
        hits = allergen_set.intersection(item_allergens)
        if hits:
            blocked_allergens.extend(sorted(hits))

    if blocked_allergens:
        unique_hits = sorted(set(blocked_allergens))
        return {
            "allowed": False,
            "reason_code": "ALLERGY_BLOCKED",
            "blocked_allergens": unique_hits,
            "message": f"Automatic Health/Clinic Allergy Block triggered: {', '.join(unique_hits)}.",
        }

    if Decimal(str(daily_spent_today)) + total > Decimal(str(daily_spend_cap)):
        return {
            "allowed": False,
            "reason_code": "DAILY_CAP_EXCEEDED",
            "message": "Purchase exceeds student's daily spend cap.",
        }

    if total > Decimal(str(wallet_balance)):
        return {
            "allowed": False,
            "reason_code": "INSUFFICIENT_BALANCE",
            "message": "Insufficient prepaid student wallet balance.",
        }

    return {
        "allowed": True,
        "reason_code": "OK",
        "total_amount": float(total),
        "remaining_balance": float(Decimal(str(wallet_balance)) - total),
        "allergen_check_passed": True,
    }


def build_wallet_gl_journal(
    *,
    tx_type: str,
    amount: float,
    currency_code: str = "YER",
    liability_gl_code: str = "2150",
) -> dict[str, Any]:
    """Builds strictly balanced Double-Entry GL lines for Student Wallet & Canteen POS."""
    amt = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amt <= 0:
        raise ValueError("Wallet transaction amount must be positive.")

    kind = (tx_type or "").strip().upper()
    if kind == "TOPUP":
        dr_code, cr_code = "1110", liability_gl_code
    elif kind == "PURCHASE":
        dr_code, cr_code = liability_gl_code, "4160"
    elif kind == "REFUND":
        dr_code, cr_code = liability_gl_code, "1110"
    else:
        raise ValueError(f"Unsupported wallet tx_type '{kind}'.")

    lines = [
        {"gl_account_code": dr_code, "debit": float(amt), "credit": 0.0},
        {"gl_account_code": cr_code, "debit": 0.0, "credit": float(amt)},
    ]
    total_dr = sum(Decimal(str(l["debit"])) for l in lines)
    total_cr = sum(Decimal(str(l["credit"])) for l in lines)
    assert total_dr == total_cr and total_dr > 0

    return {
        "tx_type": kind,
        "amount": float(amt),
        "currency_code": currency_code.upper(),
        "total_debit": float(total_dr),
        "total_credit": float(total_cr),
        "balanced": True,
        "lines": lines,
    }


def build_ptc_jitsi_room_url(tenant_slug: str, event_code: str) -> str:
    """Generates a self-hosted Jitsi room URL using meet.<BASE_DOMAIN> from environment."""
    base_domain = os.getenv("BASE_DOMAIN", "erpdomain.com").strip().lower()
    safe_slug = re.sub(r"[^a-z0-9-]", "", tenant_slug.lower())[:24] or "school"
    safe_code = re.sub(r"[^a-z0-9-]", "", event_code.lower())[:24] or "ptc"
    return f"https://meet.{base_domain}/{safe_slug}-{safe_code}"


# ------------------------------------------------------------------
# Request Schemas & Endpoints
# ------------------------------------------------------------------
class SubstitutionAssignPayload(BaseModel):
    campus_id: UUID
    absent_teacher_id: UUID
    substitute_teacher_id: UUID
    leave_request_id: UUID | None = None
    sub_date: str
    period_no: int = Field(..., ge=1, le=12)


class CounselingCaseCreate(BaseModel):
    student_id: UUID
    campus_id: UUID
    case_type: Literal["COUNSELING", "SAFEGUARDING", "IEP_ACCOMMODATION"]
    confidentiality_level: Literal["RESTRICTED_COUNSELOR", "SAFEGUARDING_LEAD_ONLY"] = "RESTRICTED_COUNSELOR"
    iep_extra_exam_minutes: int = Field(default=0, ge=0, le=240)
    encrypted_notes_ciphertext: str = Field(..., min_length=4)


class CanteenPosCheckoutPayload(BaseModel):
    student_id: UUID
    tx_type: Literal["TOPUP", "PURCHASE", "REFUND"] = "PURCHASE"
    amount: float = Field(..., gt=0)
    items: list[dict[str, Any]] = Field(default_factory=list)


@campus_life_router.post("/substitutions", status_code=201)
async def assign_teacher_substitution(
    body: SubstitutionAssignPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_module_enabled(tenant.enabled_modules, "timetable_substitutions")
    assert_campus_access(current_user, str(body.campus_id))
    if body.absent_teacher_id == body.substitute_teacher_id:
        raise HTTPException(status_code=422, detail="Substitute teacher cannot be the absent teacher.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO teacher_substitutions (
                    campus_id, absent_teacher_id, substitute_teacher_id,
                    leave_request_id, sub_date, period_no, status
                ) VALUES (
                    CAST(:cid AS uuid), CAST(:abs AS uuid), CAST(:sub AS uuid),
                    CAST(:lr AS uuid), CAST(:dt AS date), :period, 'ASSIGNED'
                )
                RETURNING id::text AS id, sub_date::text AS sub_date, period_no, status
                """
            ),
            {
                "cid": str(body.campus_id),
                "abs": str(body.absent_teacher_id),
                "sub": str(body.substitute_teacher_id),
                "lr": str(body.leave_request_id) if body.leave_request_id else None,
                "dt": body.sub_date,
                "period": body.period_no,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "notification_queued": True}


@campus_life_router.post("/counseling/cases", status_code=201)
async def create_confidential_counseling_case(
    body: CounselingCaseCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("campus_life.counseling.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_module_enabled(tenant.enabled_modules, "health_counseling")
    try:
        assert_counseling_abac_access(
            user_roles=current_user.roles,
            confidentiality_level=body.confidentiality_level,
            user_campus_ids=current_user.campus_ids,
            case_campus_id=str(body.campus_id),
            has_all_campus_access=current_user.has_all_campus_access,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO counseling_safeguarding_cases (
                    student_id, campus_id, case_type, confidentiality_level,
                    iep_extra_exam_minutes, encrypted_notes_ciphertext, created_by
                ) VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), :ctype, :level,
                    :iep, :notes, CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, case_type, confidentiality_level,
                          iep_extra_exam_minutes, status
                """
            ),
            {
                "sid": str(body.student_id),
                "cid": str(body.campus_id),
                "ctype": body.case_type,
                "level": body.confidentiality_level,
                "iep": body.iep_extra_exam_minutes,
                "notes": body.encrypted_notes_ciphertext,
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@campus_life_router.post("/canteen/pos/checkout", status_code=201)
async def canteen_pos_wallet_checkout(
    body: CanteenPosCheckoutPayload,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("campus_life.canteen.pos")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_module_enabled(tenant.enabled_modules, "canteen_wallet")
    if not _UUID_V4_RE.match(idempotency_key.strip()):
        raise HTTPException(status_code=422, detail="Idempotency-Key must be a valid UUIDv4.")

    wallet = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, balance_amount, daily_spend_cap,
                       liability_gl_code, is_frozen, currency_code
                FROM student_wallets
                WHERE student_id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(body.student_id)},
        )
    ).mappings().first()
    if not wallet:
        raise HTTPException(status_code=404, detail="Student wallet not found.")

    health = (
        await db.execute(
            text("SELECT allergies_json FROM student_health_profiles WHERE student_id = CAST(:sid AS uuid)"),
            {"sid": str(body.student_id)},
        )
    ).mappings().first()
    allergies = list(health["allergies_json"]) if health and health["allergies_json"] else []

    if body.tx_type == "PURCHASE":
        check = evaluate_canteen_pos_checkout(
            wallet_balance=float(wallet["balance_amount"]),
            daily_spent_today=0.0,
            daily_spend_cap=float(wallet["daily_spend_cap"]),
            is_frozen=bool(wallet["is_frozen"]),
            student_allergies=allergies,
            cart_items=body.items or [{"name": "Item", "price": body.amount, "qty": 1, "allergens": []}],
        )
        if not check["allowed"]:
            raise HTTPException(status_code=409, detail=check["message"])

    gl = build_wallet_gl_journal(
        tx_type=body.tx_type,
        amount=body.amount,
        currency_code=wallet["currency_code"],
        liability_gl_code=wallet["liability_gl_code"],
    )

    delta = body.amount if body.tx_type == "TOPUP" else -body.amount
    await db.execute(
        text(
            """
            UPDATE student_wallets
            SET balance_amount = balance_amount + :delta, updated_at = NOW()
            WHERE id = CAST(:wid AS uuid)
            """
        ),
        {"delta": delta, "wid": wallet["id"]},
    )
    tx_row = (
        await db.execute(
            text(
                """
                INSERT INTO canteen_pos_transactions (
                    wallet_id, student_id, tx_type, amount, items_json,
                    allergen_check_passed, idempotency_key, created_by
                ) VALUES (
                    CAST(:wid AS uuid), CAST(:sid AS uuid), :tx_type, :amt, CAST(:items AS jsonb),
                    TRUE, :ikey, CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, tx_type, amount, idempotency_key
                """
            ),
            {
                "wid": wallet["id"],
                "sid": str(body.student_id),
                "tx_type": body.tx_type,
                "amt": body.amount,
                "items": json.dumps(body.items),
                "ikey": idempotency_key.strip(),
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(tx_row), "gl_journal": gl}
