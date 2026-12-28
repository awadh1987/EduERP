"""Canonical 2D Sector × Institution Policy Engine (Phase S1 — Single Source of Truth).

Centralizes deterministic institutional and sector policies across Admissions, Finance/GL,
Budgets, HR/Payroll, Inventory/Operations, Workspace Feature Toggles, and Portals for every
`(institution_type, sector_type)` pair:

Supported Sectors (`sector_type` / `institution_sector`):
  - `PRIVATE`:     IFRS Commercial accounting, Shareholders Equity (`3100/3110`), advisory budget
                   warnings, commercial tuition & late fees, local payroll GL, commercial store sales.
  - `PUBLIC`:      IPSAS Public Budget accounting, Government Appropriations (`4115`), strict
                   encumbrance budget blocking (`422 BUDGET_EXCEEDED`), statutory/subsidized tuition,
                   no commercial late fees, catchment zoning, civil-service payroll export, free
                   textbook custody loans.
  - `NON_PROFIT`:  Non-Profit Fund accounting, Endowments & Donor Funds (`3115/4125`), fund-restricted
                   budget controls, donor-sponsored / subsidized billing, no commercial late fees.

Supported Institution Types (`institution_type`):
  - `K12_SCHOOL`           (legacy alias: `K12`)
  - `COLLEGE_UNIVERSITY`   (legacy alias: `COLLEGE`)
  - `MULTI_CAMPUS_GROUP`   (legacy alias: `MULTI_CAMPUS`)
  - `TRAINING_INSTITUTE`
  - `KINDERGARTEN_NURSERY`
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from fastapi import HTTPException, status

# ------------------------------------------------------------------
# Canonical Taxonomies & Backward-Compatible Aliases
# ------------------------------------------------------------------
VALID_SECTORS: Final[frozenset[str]] = frozenset({"PRIVATE", "PUBLIC", "NON_PROFIT"})

SECTOR_TYPE_ALIASES: Final[dict[str, str]] = {
    "PUBLIC_GOVERNMENT": "PUBLIC",
    "GOVERNMENT": "PUBLIC",
    "CHARITY_WAQF": "NON_PROFIT",
    "CHARITY": "NON_PROFIT",
    "WAQF": "NON_PROFIT",
    "INTERNATIONAL": "PRIVATE",
}

CANONICAL_INSTITUTION_TYPES: Final[tuple[str, ...]] = (
    "K12_SCHOOL",
    "COLLEGE_UNIVERSITY",
    "MULTI_CAMPUS_GROUP",
    "TRAINING_INSTITUTE",
    "KINDERGARTEN_NURSERY",
)

LEGACY_INSTITUTION_TYPE_ALIASES: Final[dict[str, str]] = {
    "K12": "K12_SCHOOL",
    "COLLEGE": "COLLEGE_UNIVERSITY",
    "MULTI_CAMPUS": "MULTI_CAMPUS_GROUP",
}

ALLOWED_INSTITUTION_TYPES: Final[frozenset[str]] = frozenset(
    {*CANONICAL_INSTITUTION_TYPES, *LEGACY_INSTITUTION_TYPE_ALIASES.keys()}
)

ACCOUNTING_MODES: Final[frozenset[str]] = frozenset(
    {"IFRS_COMMERCIAL", "IPSAS_PUBLIC_BUDGET", "NON_PROFIT_FUND"}
)
EQUITY_MODULE_MODES: Final[frozenset[str]] = frozenset(
    {"SHAREHOLDERS_EQUITY", "GOVERNMENT_APPROPRIATIONS", "ENDOWMENTS_AND_DONORS"}
)
BUDGET_ENFORCEMENT_MODES: Final[frozenset[str]] = frozenset(
    {"ADVISORY", "STRICT_ENCUMBRANCE_BLOCK", "FUND_RESTRICTED"}
)
TUITION_BILLING_MODES: Final[frozenset[str]] = frozenset(
    {
        "COMMERCIAL_INSTALLMENTS",
        "STATUTORY_AND_SUBSIDY",
        "CREDIT_HOUR_AND_PROGRAM",
        "COHORT_PER_COURSE",
        "MONTHLY_SUBSCRIPTION",
    }
)
PORTAL_MODES: Final[frozenset[str]] = frozenset(
    {
        "PARENT_AND_STUDENT",
        "STUDENT_SELF_SERVICE",
        "TRAINEE_PORTAL",
        "PARENT_CARE_LOG",
    }
)

WORKSPACE_MODULE_KEYS: Final[tuple[str, ...]] = (
    "shareholders_equity",
    "government_appropriations",
    "donor_funds",
    "credit_hour_registration",
    "higher_ed_admissions",
    "stackable_credentials",
    "cefr_language_tests",
    "corporate_team_licenses",
    "biometric_attendance",
    "nursery_care_log",
    "transport",
    "canteen_wallet",
    "hostel",
    "textbook_kits",
    "library",
    "lms",
    "remote_exams",
    "group_consolidation",
)

# Bilingual Chart of Accounts extensions seeded for PUBLIC & NON_PROFIT tenants
SECTOR_SPECIFIC_COA_ACCOUNTS: Final[dict[str, tuple[tuple[str, str, str, str, str], ...]]] = {
    "PUBLIC": (
        ("4115", "Government Appropriations / Grants", "المخصصات والمنح الحكومية", "REVENUE", "4000"),
        ("3115", "Endowment & Restricted Fund Balances", "الأوقاف وأرصدة الصناديق المقيدة", "EQUITY", "3000"),
        ("4125", "Donor Sponsored Tuition", "رسوم دراسية ممولة من المانحين", "REVENUE", "4000"),
    ),
    "NON_PROFIT": (
        ("4115", "Government Appropriations / Grants", "المخصصات والمنح الحكومية", "REVENUE", "4000"),
        ("3115", "Endowment & Restricted Fund Balances", "الأوقاف وأرصدة الصناديق المقيدة", "EQUITY", "3000"),
        ("4125", "Donor Sponsored Tuition", "رسوم دراسية ممولة من المانحين", "REVENUE", "4000"),
    ),
    "PRIVATE": (),
}

SECTOR_CATALOG: Final[tuple[dict[str, Any], ...]] = (
    {
        "code": "PRIVATE",
        "label_ar": "خاص / استثماري (Private)",
        "label_en": "Private / Commercial",
        "short_ar": "خاص / استثماري",
        "short_en": "Private",
        "description_ar": "محاسبة تجارية (IFRS)، حقوق الشركاء والمساهمين، أقساط مرنة وتنبيهات ميزانية استشارية.",
        "description_en": "IFRS commercial accounting, shareholders equity, commercial tuition installments & advisory budgets.",
        "accounting_mode": "IFRS_COMMERCIAL",
        "equity_module_mode": "SHAREHOLDERS_EQUITY",
        "budget_enforcement": "ADVISORY",
    },
    {
        "code": "PUBLIC",
        "label_ar": "حكومي / عام (Public)",
        "label_en": "Public / Government",
        "short_ar": "حكومي / عام",
        "short_en": "Public",
        "description_ar": "معايير القطاع العام (IPSAS)، مخصصات ومنح حكومية، منع صارم لتجاوز الميزانية، وإعفاء من غرامات التأخير.",
        "description_en": "IPSAS public-sector budget accounting, government appropriations, strict encumbrance blocks & statutory subsidies.",
        "accounting_mode": "IPSAS_PUBLIC_BUDGET",
        "equity_module_mode": "GOVERNMENT_APPROPRIATIONS",
        "budget_enforcement": "STRICT_ENCUMBRANCE_BLOCK",
    },
    {
        "code": "NON_PROFIT",
        "label_ar": "أهلي / وقفي / خيري (Non-Profit)",
        "label_en": "Non-Profit / Endowment / Charity",
        "short_ar": "أهلي / وقفي / خيري",
        "short_en": "Non-Profit",
        "description_ar": "محاسبة الصناديق والمنح، الأوقاف والمانحين، رقابة الصناديق المقيدة والمنح الطلابية.",
        "description_en": "Non-profit fund accounting, endowments & donor grants, fund-restricted budgets & sponsored tuition.",
        "accounting_mode": "NON_PROFIT_FUND",
        "equity_module_mode": "ENDOWMENTS_AND_DONORS",
        "budget_enforcement": "FUND_RESTRICTED",
    },
)


def normalize_institution_type(institution_type: str | None) -> str:
    """Normalizes canonical & legacy institution types (defaults invalid/empty only when explicitly needed)."""
    raw = (institution_type or "").strip().upper()
    if raw in LEGACY_INSTITUTION_TYPE_ALIASES:
        return LEGACY_INSTITUTION_TYPE_ALIASES[raw]
    if raw in CANONICAL_INSTITUTION_TYPES:
        return raw
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=(
            f"[INSTITUTION_TYPE_INVALID] Unsupported institution_type '{institution_type}'. "
            f"Allowed: {', '.join(CANONICAL_INSTITUTION_TYPES)}."
        ),
    )


def normalize_sector_type(sector_type: str | None) -> str:
    """Normalizes and validates sector_type (`PRIVATE`, `PUBLIC`, `NON_PROFIT`) including friendly aliases."""
    raw = (sector_type or "").strip().upper()
    if raw in SECTOR_TYPE_ALIASES:
        return SECTOR_TYPE_ALIASES[raw]
    if raw in VALID_SECTORS:
        return raw
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=(
            f"[SECTOR_INVALID] Unsupported institution_sector '{sector_type}'. "
            "Must be PRIVATE, PUBLIC, or NON_PROFIT."
        ),
    )


def get_sector_catalog() -> list[dict[str, Any]]:
    return [dict(item) for item in SECTOR_CATALOG]


# ------------------------------------------------------------------
# 1. Legacy 1D SectorPolicy (100% Backward-Compatible + NON_PROFIT)
# ------------------------------------------------------------------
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

NON_PROFIT_SECTOR_POLICY: Final[SectorPolicy] = SectorPolicy(
    institution_sector="NON_PROFIT",
    default_funding_source="SCHOLARSHIP",
    allow_parent_tuition_billing=True,
    allow_sibling_discount=True,
    require_public_zoning_code_on_enroll=False,
    allow_civil_service_export=False,
    allow_private_payroll_gl_posting=True,
    allow_commercial_textbook_sale=True,
    default_textbook_tx_type="FREE_ISSUE_CUSTODY",
)


def get_sector_policy(institution_sector: str) -> SectorPolicy:
    norm = normalize_sector_type(institution_sector)
    if norm == "PUBLIC":
        return PUBLIC_SECTOR_POLICY
    if norm == "NON_PROFIT":
        return NON_PROFIT_SECTOR_POLICY
    return PRIVATE_SECTOR_POLICY


# ------------------------------------------------------------------
# 2. Canonical 2D Sector × Institution Policy Matrix (Phase S1)
# ------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class InstitutionSectorPolicy:
    institution_type: str
    sector_type: str
    accounting_mode: str
    equity_module_mode: str
    budget_enforcement: str
    tuition_billing_mode: str
    allow_commercial_late_fees: bool
    portal_mode: str
    default_grading_scale_code: str
    default_enabled_modules: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        return {
            "institution_type": self.institution_type,
            "sector_type": self.sector_type,
            "accounting_mode": self.accounting_mode,
            "equity_module_mode": self.equity_module_mode,
            "budget_enforcement": self.budget_enforcement,
            "tuition_billing_mode": self.tuition_billing_mode,
            "allow_commercial_late_fees": self.allow_commercial_late_fees,
            "portal_mode": self.portal_mode,
            "default_grading_scale_code": self.default_grading_scale_code,
            "default_enabled_modules": dict(self.default_enabled_modules),
        }


def _build_policy_for_pair(institution_type: str, sector_type: str) -> InstitutionSectorPolicy:
    # Sector-governed financial & governance axes
    if sector_type == "PUBLIC":
        accounting_mode = "IPSAS_PUBLIC_BUDGET"
        equity_module_mode = "GOVERNMENT_APPROPRIATIONS"
        budget_enforcement = "STRICT_ENCUMBRANCE_BLOCK"
        allow_commercial_late_fees = False
    elif sector_type == "NON_PROFIT":
        accounting_mode = "NON_PROFIT_FUND"
        equity_module_mode = "ENDOWMENTS_AND_DONORS"
        budget_enforcement = "FUND_RESTRICTED"
        allow_commercial_late_fees = False
    else:
        accounting_mode = "IFRS_COMMERCIAL"
        equity_module_mode = "SHAREHOLDERS_EQUITY"
        budget_enforcement = "ADVISORY"
        allow_commercial_late_fees = True

    # Institution-governed academic, billing & portal axes
    if institution_type == "COLLEGE_UNIVERSITY":
        portal_mode = "STUDENT_SELF_SERVICE"
        non_public_billing = "CREDIT_HOUR_AND_PROGRAM"
    elif institution_type == "TRAINING_INSTITUTE":
        portal_mode = "TRAINEE_PORTAL"
        non_public_billing = "COHORT_PER_COURSE"
    elif institution_type == "KINDERGARTEN_NURSERY":
        portal_mode = "PARENT_CARE_LOG"
        non_public_billing = "MONTHLY_SUBSCRIPTION"
    else:
        # K12_SCHOOL & MULTI_CAMPUS_GROUP
        portal_mode = "PARENT_AND_STUDENT"
        non_public_billing = "COMMERCIAL_INSTALLMENTS"

    tuition_billing_mode = (
        "STATUTORY_AND_SUBSIDY" if sector_type == "PUBLIC" else non_public_billing
    )

    # Exact deterministic default_enabled_modules matrix
    is_k12 = institution_type == "K12_SCHOOL"
    is_college = institution_type == "COLLEGE_UNIVERSITY"
    is_group = institution_type == "MULTI_CAMPUS_GROUP"
    is_training = institution_type == "TRAINING_INSTITUTE"
    is_kg = institution_type == "KINDERGARTEN_NURSERY"

    default_modules: dict[str, bool] = {
        "shareholders_equity": sector_type == "PRIVATE",
        "government_appropriations": sector_type == "PUBLIC",
        "donor_funds": sector_type == "NON_PROFIT",
        "credit_hour_registration": is_college,
        "higher_ed_admissions": is_college,
        "stackable_credentials": is_college or is_training or is_group,
        "cefr_language_tests": not is_kg,
        "corporate_team_licenses": is_college or is_training or is_group,
        "biometric_attendance": True,
        "nursery_care_log": is_kg,
        "transport": is_k12 or is_group or is_kg,
        "canteen_wallet": is_k12 or is_group or is_college,
        "hostel": is_college or is_group,
        "textbook_kits": is_k12 or is_group or is_kg,
        "library": not is_kg,
        "lms": not is_kg,
        "remote_exams": not is_kg,
        "group_consolidation": is_group,
    }

    return InstitutionSectorPolicy(
        institution_type=institution_type,
        sector_type=sector_type,
        accounting_mode=accounting_mode,
        equity_module_mode=equity_module_mode,
        budget_enforcement=budget_enforcement,
        tuition_billing_mode=tuition_billing_mode,
        allow_commercial_late_fees=allow_commercial_late_fees,
        portal_mode=portal_mode,
        default_grading_scale_code="STANDARD_4_0",
        default_enabled_modules=default_modules,
    )


SECTOR_INSTITUTION_POLICY_MATRIX: Final[dict[tuple[str, str], InstitutionSectorPolicy]] = {
    (inst, sec): _build_policy_for_pair(inst, sec)
    for inst in CANONICAL_INSTITUTION_TYPES
    for sec in ("PRIVATE", "PUBLIC", "NON_PROFIT")
}


def get_sector_institution_policy(
    institution_type: str | None,
    sector_type: str | None,
) -> InstitutionSectorPolicy:
    """Returns the canonical deterministic policy preset for any `(institution_type, sector_type)` pair."""
    norm_inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    norm_sec = normalize_sector_type(sector_type or "PRIVATE")
    return SECTOR_INSTITUTION_POLICY_MATRIX[(norm_inst, norm_sec)]


def get_sector_institution_policy_matrix() -> dict[str, dict[str, dict[str, Any]]]:
    """Nested `{institution_type: {sector_type: policy_dict}}` map for onboarding & UI previews."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for inst in CANONICAL_INSTITUTION_TYPES:
        out[inst] = {}
        for sec in ("PRIVATE", "PUBLIC", "NON_PROFIT"):
            out[inst][sec] = SECTOR_INSTITUTION_POLICY_MATRIX[(inst, sec)].to_dict()
    return out


def get_sector_coa_accounts(sector_type: str | None) -> tuple[tuple[str, str, str, str, str], ...]:
    """Returns additional sector-specific Chart of Accounts entries for seeding."""
    norm_sec = normalize_sector_type(sector_type or "PRIVATE")
    return SECTOR_SPECIFIC_COA_ACCOUNTS.get(norm_sec, ())


def merge_effective_enabled_modules(
    institution_type: str | None,
    sector_type: str | None,
    *,
    plan_modules: dict[str, Any] | None = None,
    workspace_modules: dict[str, Any] | None = None,
    super_admin_overrides: dict[str, Any] | None = None,
) -> dict[str, bool]:
    """Computes effective enabled modules by layering policy defaults -> plan caps -> workspace -> super-admin overrides."""
    policy = get_sector_institution_policy(institution_type, sector_type)
    merged: dict[str, bool] = {
        "hr": True,
        "inventory": True,
        "campus_life": True,
        "public_school_mode": policy.sector_type == "PUBLIC",
        **policy.default_enabled_modules,
    }

    if isinstance(plan_modules, dict):
        for k, v in plan_modules.items():
            key = str(k)
            if key in merged:
                # Plan exclusion (False) caps defaults; plan True preserves policy default for specialized modules
                if not bool(v):
                    merged[key] = False
            else:
                merged[key] = bool(v)

    if isinstance(workspace_modules, dict):
        for k, v in workspace_modules.items():
            merged[str(k)] = bool(v)

    if isinstance(super_admin_overrides, dict):
        override_mods = super_admin_overrides.get("enabled_modules") or super_admin_overrides.get(
            "enabled_modules_json"
        )
        if isinstance(override_mods, dict):
            for k, v in override_mods.items():
                merged[str(k)] = bool(v)

    merged["public_school_mode"] = policy.sector_type == "PUBLIC"
    return merged


# ------------------------------------------------------------------
# 3. Domain Enforcement Helpers (Backward-Compatible + NON_PROFIT)
# ------------------------------------------------------------------
def resolve_invoice_funding_source(
    institution_sector: str,
    requested_funding_source: str | None,
    *,
    gross_amount: Decimal = Decimal("0.00"),
    fee_category: str = "TUITION",
) -> str:
    """Enforces PRIVATE (PARENT), PUBLIC (MINISTRY_GRANT), and NON_PROFIT (SCHOLARSHIP/DONOR) billing rules."""
    policy = get_sector_policy(institution_sector)
    effective = (requested_funding_source or policy.default_funding_source).strip().upper()
    if effective not in {"PARENT", "MINISTRY_GRANT", "SCHOLARSHIP", "DONOR_SPONSORED", "ENDOWMENT"}:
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
    """Validates public catchment zoning code rules for PUBLIC vs. PRIVATE/NON_PROFIT admissions."""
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
