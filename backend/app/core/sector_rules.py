"""PRIVATE vs. PUBLIC Institution Sector Policy Engine (Master Enterprise Spec v2.0 — Section 10).

Centralizes sector-specific rules across Admissions, Finance, HR/Payroll, and Inventory/Operations:
- PRIVATE: Parent tuition/installments (`PARENT`), sibling discounts, entrance exams, local payroll GL,
           commercial store sales (books/uniforms).
- PUBLIC:  Free tuition default + Ministry capitation grants (`MINISTRY_GRANT`), geographic catchment
           zoning (`public_zoning_code`), civil-service payroll export (`export_civil_service_sheet`),
           free annual textbook custody loans (blocks commercial textbook sales).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from fastapi import HTTPException, status

VALID_SECTORS: Final[frozenset[str]] = frozenset({"PRIVATE", "PUBLIC"})


@dataclass(frozen=True, slots=True)
class SectorPolicy:
    institution_sector: str
    default_funding_source: str
    allow_parent_tuition_billing: bool
    allow_sibling_discount: bool
    require_public_zoning_code_on_enroll: bool
    allow_civil_service_export: bool
    allow_private_payroll_gl_posting: bool
    allow_commercial_textbook_sale: bool
    default_textbook_tx_type: str


PRIVATE_SECTOR_POLICY: Final[SectorPolicy] = SectorPolicy(
    institution_sector="PRIVATE",
    default_funding_source="PARENT",
    allow_parent_tuition_billing=True,
    allow_sibling_discount=True,
    require_public_zoning_code_on_enroll=False,
    allow_civil_service_export=False,
    allow_private_payroll_gl_posting=True,
    allow_commercial_textbook_sale=True,
    default_textbook_tx_type="STUDENT_SALE",
)

PUBLIC_SECTOR_POLICY: Final[SectorPolicy] = SectorPolicy(
    institution_sector="PUBLIC",
    default_funding_source="MINISTRY_GRANT",
    allow_parent_tuition_billing=False,
    allow_sibling_discount=False,
    require_public_zoning_code_on_enroll=True,
    allow_civil_service_export=True,
    allow_private_payroll_gl_posting=False,
    allow_commercial_textbook_sale=False,
    default_textbook_tx_type="FREE_ISSUE_CUSTODY",
)


def get_sector_policy(institution_sector: str) -> SectorPolicy:
    norm = (institution_sector or "").strip().upper()
    if norm == "PUBLIC":
        return PUBLIC_SECTOR_POLICY
    if norm == "PRIVATE":
        return PRIVATE_SECTOR_POLICY
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"[SECTOR_INVALID] Unsupported institution_sector '{institution_sector}'. Must be PRIVATE or PUBLIC.",
    )


def resolve_invoice_funding_source(
    institution_sector: str,
    requested_funding_source: str | None,
    *,
    gross_amount: Decimal = Decimal("0.00"),
    fee_category: str = "TUITION",
) -> str:
    """Enforces PRIVATE (PARENT) vs. PUBLIC (MINISTRY_GRANT) billing rules."""
    policy = get_sector_policy(institution_sector)
    effective = (requested_funding_source or policy.default_funding_source).strip().upper()
    if effective not in {"PARENT", "MINISTRY_GRANT", "SCHOLARSHIP"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[FIN_INVALID_FUNDING] Unsupported funding_source '{effective}'.",
        )
    if (
        policy.institution_sector == "PUBLIC"
        and effective == "PARENT"
        and fee_category.upper() == "TUITION"
        and gross_amount > Decimal("0.00")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "[PUBLIC_SECTOR_TUITION_FORBIDDEN] PUBLIC sector schools cannot bill parents "
                "for positive tuition fees; use funding_source='MINISTRY_GRANT' or amount=0.00."
            ),
        )
    return effective


def validate_admission_sector_rules(
    institution_sector: str,
    *,
    public_zoning_code: str | None,
    require_zoning_now: bool = False,
) -> str | None:
    """Validates public catchment zoning code rules for PUBLIC vs. PRIVATE admissions."""
    policy = get_sector_policy(institution_sector)
    cleaned = (public_zoning_code or "").strip() or None
    if policy.require_public_zoning_code_on_enroll and require_zoning_now and not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "[PUBLIC_ZONING_REQUIRED] PUBLIC sector enrollment requires a valid "
                "public_zoning_code (geographic catchment district)."
            ),
        )
    return cleaned


def validate_civil_service_export_allowed(institution_sector: str) -> None:
    policy = get_sector_policy(institution_sector)
    if not policy.allow_civil_service_export:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "[CIVIL_SERVICE_EXPORT_PUBLIC_ONLY] export_civil_service_sheet is reserved "
                "exclusively for PUBLIC sector institutions."
            ),
        )


def validate_textbook_inventory_sector_rule(
    institution_sector: str,
    *,
    item_category: str,
    tx_type: str,
) -> None:
    policy = get_sector_policy(institution_sector)
    if (
        not policy.allow_commercial_textbook_sale
        and item_category.upper() == "TEXTBOOK"
        and tx_type.upper() == "STUDENT_SALE"
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "[PUBLIC_TEXTBOOK_SALE_FORBIDDEN] PUBLIC sector schools distribute textbooks "
                "via FREE_ISSUE_CUSTODY rather than commercial STUDENT_SALE."
            ),
        )
