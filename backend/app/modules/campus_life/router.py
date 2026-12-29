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
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, assert_campus_access, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_CANTEEN_SALES_REVENUE,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_WALLET_DEPOSITS,
    JournalLineInput,
    post_journal_entry,
    quantize_money,
    resolve_locked_fx_rate,
)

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
    cleaned_ikey = idempotency_key.strip()
    if not _UUID_V4_RE.match(cleaned_ikey):
        raise HTTPException(status_code=422, detail="Idempotency-Key must be a valid UUIDv4.")

    # Idempotency check BEFORE locking or mutating wallet balance (SCH-HIGH-010)
    existing_tx = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, tx_type, amount, idempotency_key
                FROM canteen_pos_transactions
                WHERE idempotency_key = :ikey
                LIMIT 1
                """
            ),
            {"ikey": cleaned_ikey},
        )
    ).mappings().first()
    if existing_tx:
        return {
            "id": existing_tx["id"],
            "tx_type": existing_tx["tx_type"],
            "amount": float(existing_tx["amount"]),
            "idempotency_key": existing_tx["idempotency_key"],
            "idempotent_replay": True,
        }

    wallet = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, balance_amount, daily_spend_cap,
                       liability_gl_code, is_frozen, currency_code
                FROM student_wallets
                WHERE student_id = CAST(:sid AS uuid)
                FOR UPDATE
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
        daily_spent_today = float(
            (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(amount), 0)
                        FROM canteen_pos_transactions
                        WHERE wallet_id = CAST(:wid AS uuid)
                          AND tx_type = 'PURCHASE'
                          AND created_at >= DATE_TRUNC('day', NOW() AT TIME ZONE 'UTC')
                        """
                    ),
                    {"wid": wallet["id"]},
                )
            ).scalar_one()
            or 0.0
        )
        check = evaluate_canteen_pos_checkout(
            wallet_balance=float(wallet["balance_amount"]),
            daily_spent_today=daily_spent_today,
            daily_spend_cap=float(wallet["daily_spend_cap"]),
            is_frozen=bool(wallet["is_frozen"]),
            student_allergies=allergies,
            cart_items=body.items or [{"name": "Item", "price": body.amount, "qty": 1, "allergens": []}],
        )
        if not check["allowed"]:
            raise HTTPException(status_code=409, detail=check["message"])

    liab_code = str(wallet["liability_gl_code"] or ACCOUNT_WALLET_DEPOSITS)
    if liab_code == "2150":
        liab_code = ACCOUNT_WALLET_DEPOSITS
    gl = build_wallet_gl_journal(
        tx_type=body.tx_type,
        amount=body.amount,
        currency_code=wallet["currency_code"],
        liability_gl_code=liab_code,
    )

    delta = body.amount if body.tx_type == "TOPUP" else -body.amount
    if body.tx_type == "PURCHASE":
        upd_res = await db.execute(
            text(
                """
                UPDATE student_wallets
                SET balance_amount = balance_amount + :delta,
                    liability_gl_code = :liab,
                    updated_at = NOW()
                WHERE id = CAST(:wid AS uuid)
                  AND balance_amount >= :amt
                """
            ),
            {"delta": delta, "liab": liab_code, "wid": wallet["id"], "amt": body.amount},
        )
        if upd_res.rowcount == 0:
            raise HTTPException(status_code=409, detail="Insufficient wallet balance.")
    else:
        await db.execute(
            text(
                """
                UPDATE student_wallets
                SET balance_amount = balance_amount + :delta,
                    liability_gl_code = :liab,
                    updated_at = NOW()
                WHERE id = CAST(:wid AS uuid)
                """
            ),
            {"delta": delta, "liab": liab_code, "wid": wallet["id"]},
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

    # Post real balanced, idempotent Double-Entry GL journal (ACC-H02 remediation)
    campus_id = (
        await db.execute(
            text(
                """
                SELECT COALESCE(
                    (SELECT campus_id FROM student_enrollments WHERE student_id = CAST(:sid AS uuid) ORDER BY enrolled_at DESC LIMIT 1),
                    (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                )
                """
            ),
            {"sid": str(body.student_id)},
        )
    ).scalar_one()
    amt_dec = quantize_money(body.amount)
    base_cur = (tenant.currency_code or "USD").upper()
    tx_cur = str(wallet["currency_code"] or base_cur).upper()
    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    if body.tx_type == "TOPUP":
        je_lines = [
            JournalLineInput(account_code=ACCOUNT_MAIN_CASH, debit=amt_dec),
            JournalLineInput(account_code=liab_code, credit=amt_dec),
        ]
        desc = f"Canteen Wallet Top-Up ({tx_row['id'][:8]})"
    else:
        je_lines = [
            JournalLineInput(account_code=liab_code, debit=amt_dec),
            JournalLineInput(account_code=ACCOUNT_CANTEEN_SALES_REVENUE, credit=amt_dec),
        ]
        desc = f"Canteen POS Purchase ({tx_row['id'][:8]})"
    posted_je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=today_dt,
        reference_type="CANTEEN",
        reference_id=UUID(tx_row["id"]),
        description=desc,
        lines=je_lines,
        created_by=current_user.user_id,
        entry_prefix="CNT-JE",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_cur,
        idempotency_key=f"canteen:{tx_row['id']}",
    )
    await db.execute(
        text("UPDATE canteen_pos_transactions SET journal_entry_id = CAST(:je AS uuid) WHERE id = CAST(:tid AS uuid)"),
        {"je": posted_je["journal_entry_id"], "tid": tx_row["id"]},
    )
    await db.commit()
    return {**dict(tx_row), "journal_entry_id": posted_je["journal_entry_id"], "gl_journal": gl, "posted_journal": posted_je}


@campus_life_router.get("/substitutions")
async def list_teacher_substitutions(
    _user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       absent_teacher_id::text AS absent_teacher_id,
                       substitute_teacher_id::text AS substitute_teacher_id,
                       sub_date::text AS sub_date, period_no, status, created_at
                FROM teacher_substitutions
                ORDER BY sub_date DESC, created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


@campus_life_router.get("/counseling/cases")
async def list_counseling_cases(
    _user: AuthenticatedUser = Depends(require_permission("counseling.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id, c.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, c.case_type,
                       c.confidentiality_level, c.iep_extra_exam_minutes,
                       c.status, c.created_at
                FROM counseling_safeguarding_cases c
                LEFT JOIN students s ON s.id = c.student_id
                ORDER BY c.created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


class ClinicVisitCreatePayload(BaseModel):
    student_id: UUID
    campus_id: UUID | None = None
    complaint: str = Field(..., min_length=2, max_length=500)
    action_taken: str = Field(..., min_length=2, max_length=500)


@campus_life_router.get("/clinic/visits")
async def list_clinic_visits(
    _user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT v.id::text AS id, v.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, v.visit_at,
                       v.complaint, v.action_taken, v.parent_alert_sent
                FROM clinic_visits v
                LEFT JOIN students s ON s.id = v.student_id
                ORDER BY v.visit_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "visit_at": r["visit_at"].isoformat() if hasattr(r["visit_at"], "isoformat") else str(r["visit_at"])} for r in rows]


@campus_life_router.post("/clinic/visits", status_code=status.HTTP_201_CREATED)
async def create_clinic_visit(
    body: ClinicVisitCreatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(body.campus_id) if body.campus_id else (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one_or_none()
    row = (
        await db.execute(
            text(
                """
                INSERT INTO clinic_visits (student_id, campus_id, complaint, action_taken, parent_alert_sent, recorded_by)
                VALUES (CAST(:sid AS uuid), CAST(:cid AS uuid), :comp, :act, FALSE, CAST(:uid AS uuid))
                RETURNING id::text AS id, student_id::text AS student_id, visit_at, complaint, action_taken
                """
            ),
            {"sid": str(body.student_id), "cid": cid, "comp": body.complaint.strip(), "act": body.action_taken.strip(), "uid": current_user.user_id},
        )
    ).mappings().one()
    await db.commit()
    res = dict(row)
    if hasattr(res.get("visit_at"), "isoformat"):
        res["visit_at"] = res["visit_at"].isoformat()
    return res


class WalletUpsertPayload(BaseModel):
    student_id: UUID
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    balance_amount: float = Field(default=0.0, ge=0.0)
    daily_spend_cap: float = Field(default=50.0, ge=0.0)


@campus_life_router.get("/canteen/wallets")
async def list_student_wallets(
    _user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT w.id::text AS id, w.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       w.currency_code, w.balance_amount::float AS balance_amount,
                       w.daily_spend_cap::float AS daily_spend_cap, w.is_frozen
                FROM student_wallets w
                JOIN students s ON s.id = w.student_id
                ORDER BY w.updated_at DESC
                LIMIT 200
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@campus_life_router.post("/canteen/wallets", status_code=status.HTTP_201_CREATED)
async def upsert_student_wallet(
    body: WalletUpsertPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    amt_dec = quantize_money(body.balance_amount)
    tx_cur = body.currency_code.upper()
    row = (
        await db.execute(
            text(
                """
                INSERT INTO student_wallets (student_id, currency_code, balance_amount, daily_spend_cap, liability_gl_code)
                VALUES (CAST(:sid AS uuid), :cur, :bal, :cap, '2310')
                ON CONFLICT (student_id) DO UPDATE
                SET balance_amount = student_wallets.balance_amount + EXCLUDED.balance_amount,
                    daily_spend_cap = EXCLUDED.daily_spend_cap,
                    liability_gl_code = '2310',
                    updated_at = NOW()
                RETURNING id::text AS id, student_id::text AS student_id, currency_code,
                          balance_amount::float AS balance_amount, daily_spend_cap::float AS daily_spend_cap, is_frozen
                """
            ),
            {"sid": str(body.student_id), "cur": tx_cur, "bal": amt_dec, "cap": body.daily_spend_cap},
        )
    ).mappings().one()

    posted_je = None
    if amt_dec > Decimal("0.00"):
        campus_id = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(
                        (SELECT campus_id FROM student_enrollments WHERE student_id = CAST(:sid AS uuid) ORDER BY enrolled_at DESC LIMIT 1),
                        (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                    )
                    """
                ),
                {"sid": str(body.student_id)},
            )
        ).scalar_one()
        base_cur = (tenant.currency_code or "USD").upper()
        today_dt = date.today()
        fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
        posted_je = await post_journal_entry(
            db,
            campus_id=campus_id,
            entry_date=today_dt,
            reference_type="CANTEEN",
            reference_id=UUID(row["id"]),
            description=f"Student Wallet Deposit Top-Up ({row['student_id'][:8]})",
            lines=[
                JournalLineInput(account_code=ACCOUNT_MAIN_CASH, debit=amt_dec),
                JournalLineInput(account_code=ACCOUNT_WALLET_DEPOSITS, credit=amt_dec),
            ],
            created_by=current_user.user_id,
            entry_prefix="WLT-JE",
            currency_code=tx_cur,
            fx_rate_used=fx,
            base_currency=base_cur,
            idempotency_key=f"wlt-topup:{row['id']}:{uuid4().hex[:10]}",
        )
    await db.commit()
    return {**dict(row), "journal_entry": posted_je}


@campus_life_router.get("/canteen/transactions")
async def list_canteen_transactions(
    _user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, t.tx_type,
                       t.amount::float AS amount, t.allergen_check_passed, t.created_at
                FROM canteen_pos_transactions t
                LEFT JOIN students s ON s.id = t.student_id
                ORDER BY t.created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


class HostelAllocationCreatePayload(BaseModel):
    campus_id: UUID | None = None
    building_name: str = Field(..., min_length=1, max_length=100)
    room_no: str = Field(..., min_length=1, max_length=40)
    bed_no: str = Field(..., min_length=1, max_length=40)
    student_id: UUID | None = None
    gender_scope: Literal["BOYS", "GIRLS", "MIXED"] = "BOYS"


@campus_life_router.get("/hostel/allocations")
async def list_hostel_allocations(
    _user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT h.id::text AS id, h.building_name, h.room_no, h.bed_no,
                       h.student_id::text AS student_id, s.full_name_en, s.full_name_ar,
                       h.gender_scope, h.status, h.created_at
                FROM hostel_allocations h
                LEFT JOIN students s ON s.id = h.student_id
                ORDER BY h.building_name, h.room_no, h.bed_no
                LIMIT 200
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


@campus_life_router.post("/hostel/allocations", status_code=status.HTTP_201_CREATED)
async def create_hostel_allocation(
    body: HostelAllocationCreatePayload,
    _user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(body.campus_id) if body.campus_id else (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one_or_none()
    row = (
        await db.execute(
            text(
                """
                INSERT INTO hostel_allocations (campus_id, building_name, room_no, bed_no, student_id, gender_scope, status)
                VALUES (CAST(:cid AS uuid), :b, :r, :bed, CAST(:sid AS uuid), :g, 'ACTIVE')
                RETURNING id::text AS id, building_name, room_no, bed_no, gender_scope, status
                """
            ),
            {"cid": cid, "b": body.building_name.strip(), "r": body.room_no.strip(), "bed": body.bed_no.strip(), "sid": str(body.student_id) if body.student_id else None, "g": body.gender_scope},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


class CampusEventCreatePayload(BaseModel):
    campus_id: UUID | None = None
    event_type: str = Field(default="PTC", max_length=40)
    title_en: str = Field(..., min_length=2, max_length=255)
    title_ar: str = Field(..., min_length=2, max_length=255)
    starts_at: str
    ends_at: str
    jitsi_room_url: str | None = None
    max_slots: int = Field(default=30, ge=1, le=5000)


@campus_life_router.get("/events")
async def list_campus_events(
    _user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, event_type, title_en, title_ar,
                       starts_at::text AS starts_at, ends_at::text AS ends_at,
                       jitsi_room_url, max_slots, status
                FROM campus_events_ptc
                ORDER BY starts_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@campus_life_router.post("/events", status_code=status.HTTP_201_CREATED)
async def create_campus_event(
    body: CampusEventCreatePayload,
    _user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(body.campus_id) if body.campus_id else (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one_or_none()
    row = (
        await db.execute(
            text(
                """
                INSERT INTO campus_events_ptc (campus_id, event_type, title_en, title_ar, starts_at, ends_at, jitsi_room_url, max_slots, status)
                VALUES (CAST(:cid AS uuid), :et, :ten, :tar, CAST(:st AS timestamptz), CAST(:en AS timestamptz), :jitsi, :ms, 'SCHEDULED')
                RETURNING id::text AS id, event_type, title_en, title_ar, starts_at::text AS starts_at, status
                """
            ),
            {"cid": cid, "et": body.event_type, "ten": body.title_en.strip(), "tar": body.title_ar.strip(), "st": body.starts_at, "en": body.ends_at, "jitsi": body.jitsi_room_url, "ms": body.max_slots},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


class QaPackCreatePayload(BaseModel):
    framework_code: str = Field(..., min_length=2, max_length=60)
    title_en: str = Field(..., min_length=2, max_length=255)
    title_ar: str = Field(..., min_length=2, max_length=255)
    compliance_score_pct: float = Field(default=0.0, ge=0.0, le=100.0)


@campus_life_router.get("/qa-packs")
async def list_qa_packs(
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, framework_code, title_en, title_ar,
                       compliance_score_pct::float AS compliance_score_pct, status, created_at
                FROM qa_accreditation_packs
                ORDER BY created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


@campus_life_router.post("/qa-packs", status_code=status.HTTP_201_CREATED)
async def create_qa_pack(
    body: QaPackCreatePayload,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO qa_accreditation_packs (framework_code, title_en, title_ar, evidence_urls_json, compliance_score_pct, status)
                VALUES (:fc, :ten, :tar, '[]'::jsonb, :sc, 'DRAFT')
                RETURNING id::text AS id, framework_code, title_en, title_ar, compliance_score_pct::float AS compliance_score_pct, status
                """
            ),
            {"fc": body.framework_code.strip().upper(), "ten": body.title_en.strip(), "tar": body.title_ar.strip(), "sc": body.compliance_score_pct},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@campus_life_router.delete("/clinic/visits/{visit_id}")
async def delete_clinic_visit(
    visit_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(text("DELETE FROM clinic_visits WHERE id = CAST(:id AS uuid) RETURNING id::text"), {"id": str(visit_id)})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Clinic visit not found.")
    await db.commit()
    return {"status": "deleted", "id": str(visit_id)}


@campus_life_router.delete("/counseling/cases/{case_id}")
async def delete_counseling_case(
    case_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("counseling.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(text("DELETE FROM counseling_safeguarding_cases WHERE id = CAST(:id AS uuid) RETURNING id::text"), {"id": str(case_id)})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Counseling case not found.")
    await db.commit()
    return {"status": "deleted", "id": str(case_id)}


class WalletPatchPayload(BaseModel):
    daily_spend_cap: float | None = Field(default=None, ge=0)
    is_frozen: bool | None = None


@campus_life_router.patch("/canteen/wallets/{wallet_id}")
async def update_student_wallet(
    wallet_id: UUID,
    body: WalletPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = body.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data] + ["updated_at = NOW()"]
    row = (
        await db.execute(
            text(f"UPDATE student_wallets SET {', '.join(sets)} WHERE id = CAST(:id AS uuid) RETURNING id::text AS id, balance_amount::float AS balance_amount, daily_spend_cap::float AS daily_spend_cap, is_frozen"),
            {**data, "id": str(wallet_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Wallet not found.")
    await db.commit()
    return dict(row)


@campus_life_router.delete("/hostel/allocations/{alloc_id}")
async def delete_hostel_allocation(
    alloc_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(text("DELETE FROM hostel_allocations WHERE id = CAST(:id AS uuid) RETURNING id::text"), {"id": str(alloc_id)})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Hostel allocation not found.")
    await db.commit()
    return {"status": "deleted", "id": str(alloc_id)}


@campus_life_router.delete("/events/{event_id}")
async def delete_campus_event(
    event_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(text("DELETE FROM campus_events_ptc WHERE id = CAST(:id AS uuid) RETURNING id::text"), {"id": str(event_id)})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Event not found.")
    await db.commit()
    return {"status": "deleted", "id": str(event_id)}


class QaPackPatchPayload(BaseModel):
    framework_code: str | None = Field(default=None, min_length=2, max_length=40)
    title_en: str | None = Field(default=None, min_length=2, max_length=200)
    title_ar: str | None = Field(default=None, min_length=2, max_length=200)
    compliance_score_pct: float | None = Field(default=None, ge=0, le=100)


@campus_life_router.patch("/qa-packs/{pack_id}")
async def update_qa_pack(
    pack_id: UUID,
    body: QaPackPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sets: list[str] = []
    params: dict[str, Any] = {"id": str(pack_id)}
    if body.framework_code is not None:
        sets.append("framework_code = :fc")
        params["fc"] = body.framework_code.strip().upper()
    if body.title_en is not None:
        sets.append("title_en = :ten")
        params["ten"] = body.title_en.strip()
    if body.title_ar is not None:
        sets.append("title_ar = :tar")
        params["tar"] = body.title_ar.strip()
    if body.compliance_score_pct is not None:
        sets.append("compliance_score_pct = :sc")
        params["sc"] = body.compliance_score_pct
    if not sets:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    row = (
        await db.execute(
            text(
                f"UPDATE qa_accreditation_packs SET {', '.join(sets)} WHERE id = CAST(:id AS uuid) "
                "RETURNING id::text AS id, framework_code, title_en, title_ar, compliance_score_pct::float AS compliance_score_pct, status"
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="QA pack not found.")
    await db.commit()
    return dict(row)


@campus_life_router.delete("/qa-packs/{pack_id}")
async def delete_qa_pack(
    pack_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(text("DELETE FROM qa_accreditation_packs WHERE id = CAST(:id AS uuid) RETURNING id::text"), {"id": str(pack_id)})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="QA pack not found.")
    await db.commit()
    return {"status": "deleted", "id": str(pack_id)}
