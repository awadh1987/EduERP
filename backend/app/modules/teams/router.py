"""Corporate & Ministry 'For Teams' Seat Licensing, Invites, Reassignment & Tax Invoice Router (Phase U4)."""
from __future__ import annotations

import csv
import io
import re
import secrets
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    AuthenticatedUser,
    create_access_token,
    create_refresh_token,
    get_current_user,
    hash_password,
    has_permission,
    load_user_rbac_context,
    should_use_secure_cookies,
    verify_password,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.credentials.service import enrich_credential_payload, load_institution_identity
from app.modules.documents.pdf_engine import render_corporate_team_invoice_pdf
from app.modules.finance.gl_service import quantize_money
from app.modules.teams.service import (
    MAX_TEAM_SEATS,
    MIN_TEAM_SEATS,
    VOLUME_PRICING_TIERS,
    calculate_volume_tier_price,
    generate_sequential_team_invoice_number,
    generate_team_license_code,
    post_team_license_journal_entry,
)

teams_router = APIRouter(prefix="/api/v1/teams", tags=["Corporate For Teams Licensing"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class TeamLicensePurchaseIn(BaseModel):
    organization_name: str = Field(..., min_length=2, max_length=220)
    tax_vat_number: str | None = Field(default=None, max_length=64)
    billing_email: str = Field(..., min_length=5, max_length=180)
    billing_address: str | None = Field(default=None, max_length=1000)
    purchased_seats: int = Field(..., ge=MIN_TEAM_SEATS, le=MAX_TEAM_SEATS)
    price_per_seat: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    vat_rate_percent: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("50.00"))
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    lifetime_access: bool = True


class PublicTeamCheckoutIn(TeamLicensePurchaseIn):
    manager_full_name: str = Field(..., min_length=2, max_length=200)
    manager_email: str = Field(..., min_length=5, max_length=180)
    manager_password: str = Field(..., min_length=8, max_length=128)


class TeamAddSeatsIn(BaseModel):
    additional_seats: int = Field(..., ge=1, le=5000)
    price_per_seat: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    vat_rate_percent: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("50.00"))


class TeamSeatMemberIn(BaseModel):
    member_name: str = Field(..., min_length=2, max_length=200)
    member_email: str = Field(..., min_length=5, max_length=180)


class TeamSeatsInviteIn(BaseModel):
    member_name: str | None = Field(default=None, min_length=2, max_length=200)
    member_email: str | None = Field(default=None, min_length=5, max_length=180)
    members: list[TeamSeatMemberIn] | None = None
    csv_text: str | None = None


class TeamSeatReleaseIn(BaseModel):
    release_reason: str | None = Field(default=None, max_length=240)


# ------------------------------------------------------------------
# Helpers: RBAC & Ownership
# ------------------------------------------------------------------
def _is_tenant_teams_admin(user: AuthenticatedUser) -> bool:
    return (
        has_permission(user.permissions, "*")
        or has_permission(user.permissions, "teams.licenses.write")
        or has_permission(user.permissions, "finance.gl.read")
        or has_permission(user.permissions, "finance.invoices.write")
    )


def _require_any_perm(*permission_codes: str):
    async def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        for perm in permission_codes:
            if has_permission(user.permissions, perm):
                return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission ({' or '.join(permission_codes)}).",
        )

    return _guard


async def _load_license_for_actor(
    db: AsyncSession,
    license_id: UUID,
    user: AuthenticatedUser,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, license_code, organization_name, tax_vat_number,
                       billing_email, billing_address,
                       manager_user_id::text AS manager_user_id,
                       purchased_seats,
                       price_per_seat::float AS price_per_seat,
                       subtotal_amount::float AS subtotal_amount,
                       vat_amount::float AS vat_amount,
                       total_amount::float AS total_amount,
                       currency_code, lifetime_access, invoice_number,
                       journal_entry_id::text AS journal_entry_id,
                       status, created_at, updated_at
                FROM corporate_team_licenses
                WHERE id = CAST(:lid AS uuid)
                """
            ),
            {"lid": str(license_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Corporate team license not found.")
    if row["manager_user_id"] != str(user.user_id) and not _is_tenant_teams_admin(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the license manager or a tenant administrator can access this team license.",
        )
    return dict(row)


async def _ensure_user_has_role(db: AsyncSession, user_id: str, role_code: str = "STUDENT") -> None:
    role_id = (
        await db.execute(
            text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"),
            {"rc": role_code},
        )
    ).scalar_one_or_none()
    if not role_id:
        return
    exists = (
        await db.execute(
            text(
                """
                SELECT 1 FROM user_role_assignments
                WHERE user_id = CAST(:uid AS uuid) AND role_id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": user_id, "rid": role_id},
        )
    ).scalar_one_or_none()
    if not exists:
        await db.execute(
            text(
                """
                INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), NULL)
                """
            ),
            {"uid": user_id, "rid": role_id},
        )


async def _provision_or_link_member_user(
    db: AsyncSession,
    *,
    member_name: str,
    member_email: str,
) -> tuple[str, bool, str | None]:
    """Finds existing tenant user by email (case-insensitive) or provisions a new learner account."""
    norm_email = member_email.strip().lower()
    existing = (
        await db.execute(
            text("SELECT id::text AS id FROM users WHERE LOWER(email) = :em LIMIT 1"),
            {"em": norm_email},
        )
    ).mappings().first()
    if existing:
        return existing["id"], False, None

    # Create unique username from email prefix
    base_uname = re.sub(r"[^a-z0-9_.-]", "", norm_email.split("@")[0])[:32] or "member"
    uname = base_uname
    for _ in range(10):
        taken = (
            await db.execute(text("SELECT 1 FROM users WHERE LOWER(username) = :u LIMIT 1"), {"u": uname.lower()})
        ).scalar_one_or_none()
        if not taken:
            break
        uname = f"{base_uname}_{secrets.token_hex(2)}"

    temp_password = f"Team#{secrets.token_hex(4)}Aa1"
    pwd_hash = hash_password(temp_password)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO users (
                    username, email, password_hash,
                    full_name_en, full_name_ar,
                    preferred_locale, is_active, must_change_password
                )
                VALUES (
                    :uname, :em, :pwd,
                    :name, :name,
                    'ar', TRUE, FALSE
                )
                RETURNING id::text AS id
                """
            ),
            {
                "uname": uname,
                "em": norm_email,
                "pwd": pwd_hash,
                "name": member_name.strip()[:200],
            },
        )
    ).mappings().one()
    await _ensure_user_has_role(db, row["id"], "STUDENT")
    return row["id"], True, temp_password


async def _execute_license_purchase(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    manager_user_id: str,
    payload: TeamLicensePurchaseIn,
    public_checkout: bool = False,
) -> dict[str, Any]:
    if not _EMAIL_RE.match(payload.billing_email.strip()):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid billing_email format.")

    tier = calculate_volume_tier_price(payload.purchased_seats)
    if public_checkout:
        # SCH-CRIT-003: Never trust client-supplied pricing or VAT on public self-service checkout.
        unit_price = quantize_money(tier["price_per_seat"])
        vat_rate = Decimal("0.00")
        initial_status = "PENDING_PAYMENT"
    else:
        unit_price = quantize_money(
            payload.price_per_seat if payload.price_per_seat is not None else tier["price_per_seat"]
        )
        vat_rate = Decimal(str(payload.vat_rate_percent or Decimal("0.00"))) / Decimal("100")
        initial_status = "ACTIVE"
    subtotal = quantize_money(unit_price * Decimal(payload.purchased_seats))
    vat_amount = quantize_money(subtotal * vat_rate)
    total_amount = quantize_money(subtotal + vat_amount)
    currency = (payload.currency_code or tenant.currency_code or "USD").strip().upper()

    license_code = generate_team_license_code()
    for _ in range(10):
        clash = (
            await db.execute(
                text("SELECT 1 FROM corporate_team_licenses WHERE license_code = :lc LIMIT 1"),
                {"lc": license_code},
            )
        ).scalar_one_or_none()
        if not clash:
            break
        license_code = generate_team_license_code()

    invoice_number = await generate_sequential_team_invoice_number(db)

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO corporate_team_licenses (
                    license_code, organization_name, tax_vat_number,
                    billing_email, billing_address, manager_user_id,
                    purchased_seats, price_per_seat, subtotal_amount,
                    vat_amount, total_amount, currency_code,
                    lifetime_access, invoice_number, status
                )
                VALUES (
                    :lcode, :org, :vat_no,
                    :b_email, :b_addr, CAST(:mgr AS uuid),
                    :seats, CAST(:unit AS numeric), CAST(:sub AS numeric),
                    CAST(:vat AS numeric), CAST(:tot AS numeric), :cur,
                    :lifetime, :inv_no, :initial_status
                )
                RETURNING id::text AS id, license_code, organization_name, tax_vat_number,
                          billing_email, billing_address,
                          manager_user_id::text AS manager_user_id,
                          purchased_seats,
                          price_per_seat::float AS price_per_seat,
                          subtotal_amount::float AS subtotal_amount,
                          vat_amount::float AS vat_amount,
                          total_amount::float AS total_amount,
                          currency_code, lifetime_access, invoice_number,
                          journal_entry_id::text AS journal_entry_id,
                          status, created_at, updated_at
                """
            ),
            {
                "lcode": license_code,
                "org": payload.organization_name.strip(),
                "vat_no": payload.tax_vat_number.strip() if payload.tax_vat_number else None,
                "b_email": payload.billing_email.strip().lower(),
                "b_addr": payload.billing_address.strip() if payload.billing_address else None,
                "mgr": manager_user_id,
                "seats": payload.purchased_seats,
                "unit": str(unit_price),
                "sub": str(subtotal),
                "vat": str(vat_amount),
                "tot": str(total_amount),
                "cur": currency,
                "lifetime": payload.lifetime_access,
                "inv_no": invoice_number,
                "initial_status": initial_status,
            },
        )
    ).mappings().one()

    lic_dict = dict(inserted)
    gl_entry: dict[str, Any] | None = None
    if not public_checkout:
        # Defer GL journal recognition until verified payment settlement for public checkouts.
        gl_entry = await post_team_license_journal_entry(
            db,
            tenant=tenant,
            license_id=UUID(lic_dict["id"]),
            license_code=license_code,
            invoice_number=invoice_number,
            organization_name=lic_dict["organization_name"],
            subtotal_amount=subtotal,
            vat_amount=vat_amount,
            total_amount=total_amount,
            currency_code=currency,
            created_by=manager_user_id,
            idempotency_key=f"team-license-purchase:{lic_dict['id']}",
        )
        if gl_entry is not None:
            await db.execute(
                text(
                    """
                    UPDATE corporate_team_licenses
                    SET journal_entry_id = CAST(:jeid AS uuid), updated_at = NOW()
                    WHERE id = CAST(:lid AS uuid)
                    """
                ),
                {"jeid": gl_entry["journal_entry_id"], "lid": lic_dict["id"]},
            )
            lic_dict["journal_entry_id"] = gl_entry["journal_entry_id"]

    return {
        "license": lic_dict,
        "journal_entry": gl_entry,
        "payment_required": public_checkout,
        "pricing_tier": {
            "tier_code": tier["tier_code"],
            "label_en": tier["label_en"],
            "label_ar": tier["label_ar"],
            "discount_pct": tier["discount_pct"],
        },
        "seat_summary": {
            "purchased_seats": lic_dict["purchased_seats"],
            "active_seats": 0,
            "invited_seats": 0,
            "released_seats": 0,
            "available_seats": lic_dict["purchased_seats"],
            "manager_consumes_seat": False,
        },
    }


# ------------------------------------------------------------------
# 1. Public `/for-teams` Pricing Catalog & Self-Service Checkout
# ------------------------------------------------------------------
@teams_router.get("/public/pricing")
async def public_teams_pricing(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Unauthenticated pricing tiers & included catalog stats for tenant `/for-teams` landing page."""
    institution = await load_institution_identity(db, tenant)
    course_cnt = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM lms_courses WHERE is_published = TRUE")
            )
        ).scalar_one()
        or 0
    )
    cefr_cnt = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM cefr_language_tests WHERE is_published = TRUE")
            )
        ).scalar_one()
        or 0
    )
    prog_cnt = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM stackable_credential_programs WHERE is_active = TRUE")
            )
        ).scalar_one()
        or 0
    )
    return {
        "tenant_slug": tenant.slug,
        "institution": institution,
        "currency_code": (tenant.currency_code or "USD").upper(),
        "min_seats": MIN_TEAM_SEATS,
        "max_seats": 500,
        "default_vat_rate_percent": 0.0,
        "manager_seat_free": True,
        "lifetime_access_default": True,
        "tiers": [
            {
                "tier_code": t["tier_code"],
                "min_seats": t["min_seats"],
                "max_seats": t["max_seats"],
                "price_per_seat": float(t["price_per_seat"]),
                "discount_pct": t["discount_pct"],
                "label_en": t["label_en"],
                "label_ar": t["label_ar"],
            }
            for t in VOLUME_PRICING_TIERS
        ],
        "included_catalog": {
            "published_courses": course_cnt,
            "published_cefr_tests": cefr_cnt,
            "stackable_programs": prog_cnt,
        },
    }


@teams_router.post("/public/checkout", status_code=status.HTTP_201_CREATED)
async def public_teams_checkout(
    payload: PublicTeamCheckoutIn,
    request: Request,
    response: Response,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Public `/for-teams` checkout: authenticates or registers a Team Manager account (consuming 0 seats),
    purchases the team license, posts the GL entry, and issues session cookies + access token.
    """
    norm_email = payload.manager_email.strip().lower()
    if not _EMAIL_RE.match(norm_email):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid manager_email format.")

    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, password_hash, is_active
                FROM users
                WHERE LOWER(email) = :em
                LIMIT 1
                """
            ),
            {"em": norm_email},
        )
    ).mappings().first()

    if existing:
        if not existing["is_active"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Manager account is inactive.")
        if not verify_password(payload.manager_password, existing["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="An account with this email already exists. Provide the valid password to purchase under it.",
            )
        manager_user_id = existing["id"]
    else:
        base_uname = re.sub(r"[^a-z0-9_.-]", "", norm_email.split("@")[0])[:32] or "team_mgr"
        uname = base_uname
        for _ in range(10):
            taken = (
                await db.execute(text("SELECT 1 FROM users WHERE LOWER(username) = :u LIMIT 1"), {"u": uname.lower()})
            ).scalar_one_or_none()
            if not taken:
                break
            uname = f"{base_uname}_{secrets.token_hex(2)}"
        created = (
            await db.execute(
                text(
                    """
                    INSERT INTO users (
                        username, email, password_hash,
                        full_name_en, full_name_ar,
                        preferred_locale, is_active, must_change_password
                    )
                    VALUES (:u, :em, :pwd, :name, :name, 'ar', TRUE, FALSE)
                    RETURNING id::text AS id
                    """
                ),
                {
                    "u": uname,
                    "em": norm_email,
                    "pwd": hash_password(payload.manager_password),
                    "name": payload.manager_full_name.strip()[:200],
                },
            )
        ).mappings().one()
        manager_user_id = created["id"]
        await _ensure_user_has_role(db, manager_user_id, "STUDENT")

    result = await _execute_license_purchase(
        db,
        tenant=tenant,
        manager_user_id=manager_user_id,
        payload=payload,
        public_checkout=True,
    )
    await db.commit()

    auth_user = await load_user_rbac_context(db, user_id=manager_user_id, tenant_id=tenant.tenant_id)
    roles = auth_user.roles if auth_user else ["STUDENT"]
    campus_ids = auth_user.campus_ids if auth_user else []
    access_token, _jti, _exp = create_access_token(
        user_id=manager_user_id,
        tenant_id=tenant.tenant_id,
        campus_ids=campus_ids,
        roles=roles,
    )
    refresh_token, _rjti, _rexp = create_refresh_token(
        user_id=manager_user_id,
        tenant_id=tenant.tenant_id,
        campus_ids=campus_ids,
        roles=roles,
    )
    secure_cookie = should_use_secure_cookies(request)
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=secure_cookie,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=secure_cookie,
        samesite="lax",
        path="/api/v1/auth",
    )

    return {
        **result,
        "access_token": access_token,
        "token_type": "bearer",
        "manager_user_id": manager_user_id,
        "redirect_url": "/portal?tab=my_team",
    }


# ------------------------------------------------------------------
# 2. Authenticated Purchase, Top-Up, Listing & Tax/VAT Invoice PDF
# ------------------------------------------------------------------
@teams_router.post("/licenses/purchase", status_code=status.HTTP_201_CREATED)
async def purchase_team_license(
    payload: TeamLicensePurchaseIn,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.licenses.write", "teams.licenses.read", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Purchases a corporate team seat license (>= 3 seats), posts balanced GL entry (DR 1102 / CR 4130 + VAT),
    and leaves the manager consuming 0 seats.
    """
    result = await _execute_license_purchase(
        db,
        tenant=tenant,
        manager_user_id=str(current_user.user_id),
        payload=payload,
    )
    await db.commit()
    return result


@teams_router.post("/licenses/{license_id}/add-seats")
async def add_team_license_seats(
    license_id: UUID,
    payload: TeamAddSeatsIn,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.licenses.write", "teams.licenses.read", "teams.seats.write", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Tops up an existing license with additional seats and posts an incremental balanced GL journal entry."""
    lic = await _load_license_for_actor(db, license_id, current_user)
    if lic["status"] != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Suspended license cannot add seats.")

    new_total_seats = int(lic["purchased_seats"]) + int(payload.additional_seats)
    if new_total_seats > MAX_TEAM_SEATS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Total seats cannot exceed {MAX_TEAM_SEATS}.",
        )

    tier = calculate_volume_tier_price(new_total_seats)
    unit_price = quantize_money(
        payload.price_per_seat
        if payload.price_per_seat is not None
        else (Decimal(str(lic["price_per_seat"])) if float(lic["price_per_seat"]) > 0 else tier["price_per_seat"])
    )
    add_sub = quantize_money(unit_price * Decimal(payload.additional_seats))
    vat_rate = Decimal(str(payload.vat_rate_percent or Decimal("0.00"))) / Decimal("100")
    add_vat = quantize_money(add_sub * vat_rate)
    add_tot = quantize_money(add_sub + add_vat)

    updated = (
        await db.execute(
            text(
                """
                UPDATE corporate_team_licenses
                SET purchased_seats = purchased_seats + :add_seats,
                    subtotal_amount = subtotal_amount + CAST(:add_sub AS numeric),
                    vat_amount = vat_amount + CAST(:add_vat AS numeric),
                    total_amount = total_amount + CAST(:add_tot AS numeric),
                    updated_at = NOW()
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, license_code, organization_name, tax_vat_number,
                          billing_email, billing_address,
                          manager_user_id::text AS manager_user_id,
                          purchased_seats,
                          price_per_seat::float AS price_per_seat,
                          subtotal_amount::float AS subtotal_amount,
                          vat_amount::float AS vat_amount,
                          total_amount::float AS total_amount,
                          currency_code, lifetime_access, invoice_number,
                          journal_entry_id::text AS journal_entry_id,
                          status, created_at, updated_at
                """
            ),
            {
                "lid": str(license_id),
                "add_seats": payload.additional_seats,
                "add_sub": str(add_sub),
                "add_vat": str(add_vat),
                "add_tot": str(add_tot),
            },
        )
    ).mappings().one()

    gl_entry = await post_team_license_journal_entry(
        db,
        tenant=tenant,
        license_id=license_id,
        license_code=lic["license_code"],
        invoice_number=lic["invoice_number"],
        organization_name=lic["organization_name"],
        subtotal_amount=add_sub,
        vat_amount=add_vat,
        total_amount=add_tot,
        currency_code=lic["currency_code"],
        created_by=current_user.user_id,
        idempotency_key=f"team-license-topup:{license_id}:{new_total_seats}",
        description_suffix=f"+{payload.additional_seats} seats top-up",
    )
    await db.commit()
    return {
        "license": dict(updated),
        "added_seats": payload.additional_seats,
        "topup_subtotal": float(add_sub),
        "topup_vat": float(add_vat),
        "topup_total": float(add_tot),
        "journal_entry": gl_entry,
    }


@teams_router.get("/licenses")
async def list_team_licenses(
    scope: str = Query(default="mine", pattern="^(mine|all)$"),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.licenses.read", "teams.licenses.write", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists corporate team licenses managed by the caller (or all tenant licenses for admins with scope=all)."""
    show_all = scope == "all" and _is_tenant_teams_admin(current_user)
    where_sql = "" if show_all else "WHERE l.manager_user_id = CAST(:uid AS uuid)"
    params = {} if show_all else {"uid": str(current_user.user_id)}

    rows = (
        await db.execute(
            text(
                f"""
                SELECT l.id::text AS id, l.license_code, l.organization_name, l.tax_vat_number,
                       l.billing_email, l.billing_address,
                       l.manager_user_id::text AS manager_user_id,
                       COALESCE(u.full_name_ar, u.full_name_en, u.username) AS manager_name_ar,
                       COALESCE(u.full_name_en, u.full_name_ar, u.username) AS manager_name_en,
                       u.email AS manager_email,
                       l.purchased_seats,
                       l.price_per_seat::float AS price_per_seat,
                       l.subtotal_amount::float AS subtotal_amount,
                       l.vat_amount::float AS vat_amount,
                       l.total_amount::float AS total_amount,
                       l.currency_code, l.lifetime_access, l.invoice_number,
                       l.journal_entry_id::text AS journal_entry_id,
                       l.status, l.created_at, l.updated_at,
                       (SELECT COUNT(*) FROM corporate_team_seat_assignments s WHERE s.license_id = l.id AND s.seat_status = 'ACTIVE')::int AS active_seats,
                       (SELECT COUNT(*) FROM corporate_team_seat_assignments s WHERE s.license_id = l.id AND s.seat_status = 'INVITED')::int AS invited_seats,
                       (SELECT COUNT(*) FROM corporate_team_seat_assignments s WHERE s.license_id = l.id AND s.seat_status = 'RELEASED')::int AS released_seats
                FROM corporate_team_licenses l
                JOIN users u ON u.id = l.manager_user_id
                {where_sql}
                ORDER BY l.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    licenses: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        used = int(item["active_seats"]) + int(item["invited_seats"])
        item["used_seats"] = used
        item["available_seats"] = max(0, int(item["purchased_seats"]) - used)
        item["invoice_pdf_url_ar"] = f"/api/v1/teams/licenses/{item['id']}/invoice-pdf?lang=ar"
        item["invoice_pdf_url_en"] = f"/api/v1/teams/licenses/{item['id']}/invoice-pdf?lang=en"
        licenses.append(item)
    return {"licenses": licenses}


@teams_router.get("/licenses/{license_id}/invoice-pdf")
async def download_team_license_invoice_pdf(
    license_id: UUID,
    lang: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.licenses.read", "teams.licenses.write", "portal.self.read", "finance.invoices.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders and downloads the branded Commercial Tax / VAT Invoice PDF for a corporate team license."""
    lic = await _load_license_for_actor(db, license_id, current_user)
    rendered = await render_corporate_team_invoice_pdf(
        db=db,
        tenant=tenant,
        license_row=lic,
        locale=lang,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Document-SHA256": rendered.sha256_hash,
            "Cache-Control": "no-store",
        },
    )


# ------------------------------------------------------------------
# 3. "My Team (`فريقي`)" Seat Invite (Single / Bulk CSV), Dashboard & Release
# ------------------------------------------------------------------
@teams_router.post("/licenses/{license_id}/seats/invite", status_code=status.HTTP_201_CREATED)
async def invite_team_seats(
    license_id: UUID,
    payload: TeamSeatsInviteIn,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.seats.write", "teams.licenses.write", "teams.licenses.read", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Invites one or more employees (JSON array or CSV `name,email`), enforcing available seat capacity
    (`ACTIVE + INVITED <= purchased_seats`) and provisioning/linking tenant learner accounts.
    """
    lic = await _load_license_for_actor(db, license_id, current_user)
    if lic["status"] != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="License is suspended.")

    candidates: list[tuple[str, str]] = []
    if payload.members:
        for m in payload.members:
            candidates.append((m.member_name.strip(), m.member_email.strip().lower()))
    if payload.member_name and payload.member_email:
        candidates.append((payload.member_name.strip(), payload.member_email.strip().lower()))
    if payload.csv_text and payload.csv_text.strip():
        reader = csv.reader(io.StringIO(payload.csv_text.strip()))
        for row_vals in reader:
            cleaned = [c.strip() for c in row_vals if c.strip()]
            if len(cleaned) < 2:
                continue
            name_val, email_val = cleaned[0], cleaned[1].lower()
            if email_val in ("email", "member_email", "البريد", "البريد الإلكتروني"):
                continue
            candidates.append((name_val, email_val))

    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide member_name + member_email, members list, or csv_text (`name,email`).",
        )

    # Deduplicate by email within request & validate email format
    deduped: list[tuple[str, str]] = []
    seen_emails: set[str] = set()
    for name_val, email_val in candidates:
        if not _EMAIL_RE.match(email_val):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid employee email address: '{email_val}'.",
            )
        if email_val not in seen_emails:
            seen_emails.add(email_val)
            deduped.append((name_val, email_val))

    # Lock license row to prevent concurrent over-allocation
    locked_lic = (
        await db.execute(
            text("SELECT purchased_seats FROM corporate_team_licenses WHERE id = CAST(:lid AS uuid) FOR UPDATE"),
            {"lid": str(license_id)},
        )
    ).mappings().one()
    purchased_seats = int(locked_lic["purchased_seats"])

    existing_active_rows = (
        await db.execute(
            text(
                """
                SELECT LOWER(member_email) AS em
                FROM corporate_team_seat_assignments
                WHERE license_id = CAST(:lid AS uuid)
                  AND seat_status IN ('INVITED', 'ACTIVE')
                """
            ),
            {"lid": str(license_id)},
        )
    ).mappings().all()
    existing_emails = {r["em"] for r in existing_active_rows}
    used_seats = len(existing_active_rows)
    available_seats = purchased_seats - used_seats

    for _nm, em in deduped:
        if em in existing_emails:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Employee '{em}' already holds an active or invited seat on this license.",
            )

    if len(deduped) > available_seats:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Insufficient available seats: requested {len(deduped)}, "
                f"available {max(0, available_seats)} of {purchased_seats} purchased seats. "
                "Release a seat or add more seats to continue."
            ),
        )

    created_assignments: list[dict[str, Any]] = []
    for name_val, email_val in deduped:
        member_uid, newly_provisioned, temp_password = await _provision_or_link_member_user(
            db, member_name=name_val, member_email=email_val
        )
        invite_tok = secrets.token_urlsafe(32)
        seat_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO corporate_team_seat_assignments (
                        license_id, member_name, member_email, member_user_id,
                        seat_status, invite_token, assigned_at
                    )
                    VALUES (
                        CAST(:lid AS uuid), :mname, :memail, CAST(:muid AS uuid),
                        'INVITED', :tok, NOW()
                    )
                    RETURNING id::text AS id, license_id::text AS license_id,
                              member_name, member_email, member_user_id::text AS member_user_id,
                              seat_status, invite_token, assigned_at, activated_at, released_at, release_reason
                    """
                ),
                {
                    "lid": str(license_id),
                    "mname": name_val[:200],
                    "memail": email_val[:180],
                    "muid": member_uid,
                    "tok": invite_tok,
                },
            )
        ).mappings().one()
        item = dict(seat_row)
        item["account_newly_provisioned"] = newly_provisioned
        if temp_password:
            item["temporary_password"] = temp_password
        created_assignments.append(item)

    await db.commit()

    new_used = used_seats + len(created_assignments)
    return {
        "invited": created_assignments,
        "invited_count": len(created_assignments),
        "seat_summary": {
            "purchased_seats": purchased_seats,
            "used_seats": new_used,
            "available_seats": max(0, purchased_seats - new_used),
        },
    }


@teams_router.get("/licenses/{license_id}/dashboard")
async def get_team_license_dashboard(
    license_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.seats.read", "teams.licenses.read", "teams.licenses.write", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns seat utilization KPIs and per-member live course progress, CEFR level & earned verifiable credentials."""
    lic = await _load_license_for_actor(db, license_id, current_user)
    institution = await load_institution_identity(db, tenant)

    seat_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, license_id::text AS license_id,
                       member_name, member_email,
                       member_user_id::text AS member_user_id,
                       seat_status, invite_token,
                       assigned_at, activated_at, released_at, release_reason
                FROM corporate_team_seat_assignments
                WHERE license_id = CAST(:lid AS uuid)
                ORDER BY
                    CASE seat_status WHEN 'ACTIVE' THEN 1 WHEN 'INVITED' THEN 2 ELSE 3 END,
                    assigned_at DESC
                """
            ),
            {"lid": str(license_id)},
        )
    ).mappings().all()

    member_uids = list({r["member_user_id"] for r in seat_rows if r.get("member_user_id")})

    progress_by_user: dict[str, dict[str, Any]] = {}
    cefr_by_user: dict[str, dict[str, Any]] = {}
    creds_by_user: dict[str, list[dict[str, Any]]] = {}

    if member_uids:
        prog_rows = (
            await db.execute(
                text(
                    """
                    SELECT user_id::text AS user_id,
                           COUNT(*)::int AS courses_started,
                           COUNT(*) FILTER (WHERE quiz_passed = TRUE)::int AS courses_completed,
                           ROUND(AVG(best_quiz_score) FILTER (WHERE best_quiz_score IS NOT NULL), 2)::float AS avg_quiz_score,
                           ROUND(AVG(progress_percent), 1)::float AS avg_progress_percent
                    FROM learner_chapter_progress
                    WHERE user_id = ANY(CAST(:uids AS uuid[]))
                    GROUP BY user_id
                    """
                ),
                {"uids": member_uids},
            )
        ).mappings().all()
        for pr in prog_rows:
            progress_by_user[pr["user_id"]] = dict(pr)

        cefr_rows = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT ON (user_id)
                           user_id::text AS user_id,
                           cefr_level,
                           total_score_100::float AS total_score_100,
                           completed_at
                    FROM cefr_test_attempts
                    WHERE user_id = ANY(CAST(:uids AS uuid[]))
                      AND status = 'COMPLETED'
                      AND cefr_level IS NOT NULL
                    ORDER BY user_id, total_score_100 DESC NULLS LAST, completed_at DESC NULLS LAST
                    """
                ),
                {"uids": member_uids},
            )
        ).mappings().all()
        for cr in cefr_rows:
            cefr_by_user[cr["user_id"]] = dict(cr)

        cred_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE user_id = ANY(CAST(:uids AS uuid[]))
                      AND revoked_at IS NULL
                    ORDER BY issued_at DESC
                    """
                ),
                {"uids": member_uids},
            )
        ).mappings().all()
        for vr in cred_rows:
            enriched = enrich_credential_payload(dict(vr), tenant=tenant, institution=institution)
            creds_by_user.setdefault(vr["user_id"], []).append(enriched)

    members_out: list[dict[str, Any]] = []
    active_cnt = 0
    invited_cnt = 0
    released_cnt = 0
    total_creds_earned = 0

    for sr in seat_rows:
        item = dict(sr)
        uid = item.get("member_user_id")
        prog = progress_by_user.get(uid, {}) if uid else {}
        cefr = cefr_by_user.get(uid) if uid else None
        creds = creds_by_user.get(uid, []) if uid else []

        # Auto-promote INVITED -> ACTIVE display hint if member already has learning activity
        effective_status = item["seat_status"]
        if effective_status == "INVITED" and (int(prog.get("courses_started") or 0) > 0 or cefr is not None or len(creds) > 0):
            await db.execute(
                text(
                    """
                    UPDATE corporate_team_seat_assignments
                    SET seat_status = 'ACTIVE', activated_at = COALESCE(activated_at, NOW())
                    WHERE id = CAST(:sid AS uuid) AND seat_status = 'INVITED'
                    """
                ),
                {"sid": item["id"]},
            )
            effective_status = "ACTIVE"
            item["seat_status"] = "ACTIVE"

        if effective_status == "ACTIVE":
            active_cnt += 1
        elif effective_status == "INVITED":
            invited_cnt += 1
        elif effective_status == "RELEASED":
            released_cnt += 1

        total_creds_earned += len(creds)
        item["courses_started"] = int(prog.get("courses_started") or 0)
        item["courses_completed"] = int(prog.get("courses_completed") or 0)
        item["avg_quiz_score"] = prog.get("avg_quiz_score")
        item["avg_progress_percent"] = float(prog.get("avg_progress_percent") or 0.0)
        item["cefr_level"] = cefr["cefr_level"] if cefr else None
        item["cefr_score_100"] = cefr["total_score_100"] if cefr else None
        item["credentials"] = creds
        item["credentials_count"] = len(creds)
        members_out.append(item)

    await db.commit()

    purchased = int(lic["purchased_seats"])
    used = active_cnt + invited_cnt
    lic["invoice_pdf_url_ar"] = f"/api/v1/teams/licenses/{lic['id']}/invoice-pdf?lang=ar"
    lic["invoice_pdf_url_en"] = f"/api/v1/teams/licenses/{lic['id']}/invoice-pdf?lang=en"

    return {
        "license": lic,
        "utilization": {
            "purchased_seats": purchased,
            "active_seats": active_cnt,
            "invited_seats": invited_cnt,
            "released_seats": released_cnt,
            "used_seats": used,
            "available_seats": max(0, purchased - used),
            "utilization_percent": round((used / purchased) * 100.0, 1) if purchased > 0 else 0.0,
            "total_credentials_earned": total_creds_earned,
        },
        "members": members_out,
    }


@teams_router.post("/licenses/{license_id}/seats/{assignment_id}/release")
async def release_team_seat(
    license_id: UUID,
    assignment_id: UUID,
    payload: TeamSeatReleaseIn | None = None,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("teams.seats.write", "teams.licenses.write", "teams.licenses.read", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Releases an invited or departed employee's seat (`seat_status = 'RELEASED'`), immediately freeing 1 seat
    for reassignment while preserving 100% of `issued_verifiable_credentials` earned by the departed employee.
    """
    lic = await _load_license_for_actor(db, license_id, current_user)
    seat = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, license_id::text AS license_id,
                       member_name, member_email, member_user_id::text AS member_user_id,
                       seat_status
                FROM corporate_team_seat_assignments
                WHERE id = CAST(:sid AS uuid)
                  AND license_id = CAST(:lid AS uuid)
                """
            ),
            {"sid": str(assignment_id), "lid": str(license_id)},
        )
    ).mappings().first()
    if not seat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team seat assignment not found.")
    if seat["seat_status"] == "RELEASED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Seat has already been released.")

    reason = (payload.release_reason or "").strip() if payload else None
    updated = (
        await db.execute(
            text(
                """
                UPDATE corporate_team_seat_assignments
                SET seat_status = 'RELEASED',
                    released_at = NOW(),
                    release_reason = :reason
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, license_id::text AS license_id,
                          member_name, member_email, member_user_id::text AS member_user_id,
                          seat_status, assigned_at, activated_at, released_at, release_reason
                """
            ),
            {"sid": str(assignment_id), "reason": reason or "Seat released for reassignment"},
        )
    ).mappings().one()

    preserved_creds_count = 0
    if seat.get("member_user_id"):
        preserved_creds_count = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM issued_verifiable_credentials
                        WHERE user_id = CAST(:uid AS uuid)
                          AND revoked_at IS NULL
                        """
                    ),
                    {"uid": seat["member_user_id"]},
                )
            ).scalar_one()
            or 0
        )

    used_now = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM corporate_team_seat_assignments
                    WHERE license_id = CAST(:lid AS uuid)
                      AND seat_status IN ('INVITED', 'ACTIVE')
                    """
                ),
                {"lid": str(license_id)},
            )
        ).scalar_one()
        or 0
    )
    await db.commit()

    return {
        "seat": dict(updated),
        "preserved_credentials_count": preserved_creds_count,
        "credentials_preserved": True,
        "seat_summary": {
            "purchased_seats": int(lic["purchased_seats"]),
            "used_seats": used_now,
            "available_seats": max(0, int(lic["purchased_seats"]) - used_now),
        },
    }
