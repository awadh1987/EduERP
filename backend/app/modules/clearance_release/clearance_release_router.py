"""Phase P12 — E2E Digital Multi-Department Clearance Engine & Official Document Release Gate.

Routers:
  - `clearance_release_router` (`/api/v1/clearance-release`): Authenticated tenant clearance
    stations, requests, live real-data probes (Finance GL, Library Loans/Fines, Campus Security
    Passes), department sign-off desk with audited waiver overrides, automatic Phase-P10 security
    pass & pickup escort revocation on completion, hard registrar document release gate (`HTTP 409
    CLEARANCE_INCOMPLETE`), and royal-stamped WeasyPrint RTL/LTR PDF generation.
  - `public_verify_document_router` (`/api/v1/public`): Zero-auth tamper-evident QR verification
    endpoint (`GET /api/v1/public/verify-document`) verifying HMAC-SHA256 signatures and returning
    minimalist `VALID` / `REVOKED` document authenticity metadata with zero PII/schema leakage.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.tenancy as tenancy_mod
from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import (
    TenantContext,
    decrypt_secret,
    get_tenant_db,
    get_tenant_sessionmaker,
    resolve_tenant,
    settings,
)
from app.modules.documents.pdf_engine import generate_qr_data_uri, render_branded_pdf

clearance_release_router = APIRouter(
    prefix="/api/v1/clearance-release",
    tags=["Digital Clearance & Official Document Release (P12)"],
)

public_verify_document_router = APIRouter(
    prefix="/api/v1/public",
    tags=["Public Official Document QR Verification (P12)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)
_OVERRIDE_ROLES: frozenset[str] = _ADMIN_ROLES | {"FINANCE_MANAGER"}
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_STATION_CODE_RE = re.compile(r"^[A-Z0-9_]{2,48}$")

ClearanceTypeLiteral = Literal[
    "GRADUATION",
    "TRANSFER_OUT",
    "WITHDRAWAL",
    "TERM_COMPLETION",
    "CERTIFICATE_RELEASE",
]
AutoProbeLiteral = Literal["NONE", "FINANCE_BALANCE", "LIBRARY_LOANS", "SECURITY_PASSES"]
SignoffDecisionLiteral = Literal["PENDING", "CLEARED", "HOLD_ACTIVE", "WAIVED_OVERRIDE"]
DocumentTypeLiteral = Literal[
    "OFFICIAL_TRANSCRIPT",
    "GRADUATION_CERTIFICATE",
    "TRANSFER_CERTIFICATE",
    "CLEARANCE_CERTIFICATE",
    "TRAINING_DIPLOMA",
]

ALL_CLEARANCE_TYPES: tuple[str, ...] = (
    "GRADUATION",
    "TRANSFER_OUT",
    "WITHDRAWAL",
    "TERM_COMPLETION",
    "CERTIFICATE_RELEASE",
)
REVOKE_SECURITY_CLEARANCE_TYPES: frozenset[str] = frozenset(
    {"GRADUATION", "TRANSFER_OUT", "WITHDRAWAL"}
)

DOCUMENT_TYPE_DEFAULTS: dict[str, tuple[str, str, str]] = {
    "OFFICIAL_TRANSCRIPT": (
        "كشف الدرجات الرسمي النهائي",
        "Official Final Academic Transcript",
        "TRN",
    ),
    "GRADUATION_CERTIFICATE": (
        "وثيقة وشهادة التخرج الرسمية",
        "Official Graduation Degree Certificate",
        "GRD",
    ),
    "TRANSFER_CERTIFICATE": (
        "شهادة الانتقال وإخلاء ملف الطالب",
        "Official School Transfer Certificate",
        "TRF",
    ),
    "CLEARANCE_CERTIFICATE": (
        "شهادة إخلاء الطرف الرسمية المعتمدة",
        "Official Multi-Department Clearance Certificate",
        "CLR",
    ),
    "TRAINING_DIPLOMA": (
        "شهادة إتمام البرنامج التدريبي المعتمدة",
        "Accredited Training Completion Diploma",
        "DIP",
    ),
}

CLEARANCE_TYPE_LABELS: dict[str, tuple[str, str]] = {
    "GRADUATION": ("إخلاء طرف تخرج", "Graduation Clearance"),
    "TRANSFER_OUT": ("إخلاء طرف وانتقال", "Transfer-Out Clearance"),
    "WITHDRAWAL": ("انسحاب / تأجيل قيد", "Withdrawal / Deferral Clearance"),
    "TERM_COMPLETION": ("إتمام مرحلة / فصل دراسي", "Term / Stage Completion Clearance"),
    "CERTIFICATE_RELEASE": ("إصدار وثيقة / شهادة رسمية", "Official Certificate Release Clearance"),
}


# ------------------------------------------------------------------
# Cryptographic HMAC-SHA256 Signing & URL Helpers
# ------------------------------------------------------------------
def _document_signing_secret() -> bytes:
    raw = (
        os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-document-qr-signing-key-replace-in-prod"
    )
    return raw.encode("utf-8")


def sign_official_document_serial(
    *,
    tenant_slug: str,
    certificate_serial: str,
    document_type: str,
) -> str:
    payload = (
        f"eduerp-official-doc-v1|{tenant_slug.strip().lower()}|"
        f"{certificate_serial.strip().upper()}|{document_type.strip().upper()}"
    ).encode("utf-8")
    return hmac.new(_document_signing_secret(), payload, hashlib.sha256).hexdigest()[:32]


def verify_official_document_signature(
    *,
    tenant_slug: str,
    certificate_serial: str,
    document_type: str,
    sig: str,
) -> bool:
    cleaned = (sig or "").strip().lower()
    if len(cleaned) != 32:
        return False
    expected = sign_official_document_serial(
        tenant_slug=tenant_slug,
        certificate_serial=certificate_serial,
        document_type=document_type,
    )
    return hmac.compare_digest(expected, cleaned)


def build_official_document_verify_url(
    *,
    tenant: TenantContext,
    certificate_serial: str,
    sig: str,
) -> str:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    if tenant.custom_domain and "." in tenant.custom_domain:
        host = tenant.custom_domain.strip().lower()
    else:
        host = f"{tenant.slug.strip().lower()}.{base_domain}"
    return (
        f"https://{host}/verify-document"
        f"?tenant={tenant.slug.strip().lower()}&serial={certificate_serial}&sig={sig}"
    )


# ------------------------------------------------------------------
# RBAC Guards
# ------------------------------------------------------------------
def _has_any_access(user: AuthenticatedUser, perms: tuple[str, ...]) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _ADMIN_ROLES:
        return True
    user_perms = user.permissions or []
    return any(has_permission(user_perms, p) for p in perms)


def _require_clearance_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        (
            "clearance.request",
            "clearance.signoff",
            "clearance.override",
            "registrar.documents.release",
            "sis.students.read",
            "documents.read",
        ),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'clearance.request' or 'clearance.signoff' is required.",
    )


def _require_clearance_request(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        ("clearance.request", "clearance.signoff", "clearance.override", "registrar.documents.release"),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'clearance.request' is required.",
    )


def _require_clearance_signoff(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        ("clearance.signoff", "clearance.override", "registrar.documents.release"),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'clearance.signoff' is required.",
    )


def _require_clearance_config(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("clearance.override", "registrar.documents.release")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'clearance.override' or 'registrar.documents.release' is required.",
    )


def _require_document_release(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("registrar.documents.release", "clearance.override")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'registrar.documents.release' is required.",
    )


def _can_waive_override(user: AuthenticatedUser) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _OVERRIDE_ROLES:
        return True
    return has_permission(user.permissions or [], "clearance.override")


# ------------------------------------------------------------------
# Sector-Adaptive Metadata & Station Bootstrap
# ------------------------------------------------------------------
def _sector_clearance_labels(institution_type: str | None) -> dict[str, Any]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "hub_title_ar": "إخلاء الطرف الجامعي وإصدار السجل الأكاديمي ووثائق التخرج",
            "hub_title_en": "University Graduation Clearance, Official Transcripts & Degree Release",
            "student_term_ar": "الطالب الجامعي",
            "student_term_en": "University Student",
            "recommended_clearance_types": [
                {"code": "GRADUATION", "ar": "إخلاء طرف خريج", "en": "Graduation Clearance"},
                {"code": "WITHDRAWAL", "ar": "انسحاب / تأجيل فصل", "en": "Semester Withdrawal / Deferral"},
                {"code": "TRANSFER_OUT", "ar": "تحويل لجامعة أخرى", "en": "University Transfer-Out"},
                {"code": "CERTIFICATE_RELEASE", "ar": "إصدار سجل أكاديمي ووثيقة تخرج", "en": "Transcript & Degree Release"},
            ],
            "recommended_document_types": [
                "OFFICIAL_TRANSCRIPT",
                "GRADUATION_CERTIFICATE",
                "CLEARANCE_CERTIFICATE",
                "TRANSFER_CERTIFICATE",
            ],
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "hub_title_ar": "إخلاء طرف الأطفال وإلغاء بطاقات الاستلام وشهادات الترفيع",
            "hub_title_en": "Child Withdrawal Clearance, Pickup Escort Deactivation & Stage Release",
            "student_term_ar": "الطفل",
            "student_term_en": "Child",
            "recommended_clearance_types": [
                {"code": "WITHDRAWAL", "ar": "إخلاء طرف وانسحاب طفل", "en": "Child Withdrawal Clearance"},
                {"code": "TERM_COMPLETION", "ar": "ترفيع مرحلة وإتمام الروضة", "en": "Stage Promotion & Completion"},
                {"code": "TRANSFER_OUT", "ar": "انتقال لروضة / مدرسة أخرى", "en": "Transfer to Another Nursery/School"},
            ],
            "recommended_document_types": [
                "TRANSFER_CERTIFICATE",
                "CLEARANCE_CERTIFICATE",
                "GRADUATION_CERTIFICATE",
            ],
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "hub_title_ar": "إخلاء طرف المتدربين وإصدار الشهادات التدريبية المعتمدة",
            "hub_title_en": "Trainee Clearance & Accredited Training Diploma Release",
            "student_term_ar": "المتدرب",
            "student_term_en": "Trainee",
            "recommended_clearance_types": [
                {"code": "CERTIFICATE_RELEASE", "ar": "إتمام الدورة وإصدار الشهادة المعتمدة", "en": "Course Completion & Accredited Diploma"},
                {"code": "GRADUATION", "ar": "تخرج دفعة تدريبية", "en": "Cohort Graduation Clearance"},
                {"code": "WITHDRAWAL", "ar": "انسحاب من البرنامج التدريبي", "en": "Program Withdrawal"},
            ],
            "recommended_document_types": [
                "TRAINING_DIPLOMA",
                "OFFICIAL_TRANSCRIPT",
                "CLEARANCE_CERTIFICATE",
            ],
        }
    return {
        "institution_type": inst,
        "hub_title_ar": "إخلاء الطرف وإصدار ملفات الانتقال وكشوف الدرجات والشهادات الرسمية",
        "hub_title_en": "School Transfer Clearance, Official Transcripts & Certificate Release",
        "student_term_ar": "الطالب",
        "student_term_en": "Student",
        "recommended_clearance_types": [
            {"code": "TRANSFER_OUT", "ar": "إخلاء طرف وانتقال طالب لمدرسة أخرى", "en": "Student Transfer File"},
            {"code": "TERM_COMPLETION", "ar": "إتمام المرحلة الدراسية", "en": "Final Year / Stage Completion"},
            {"code": "GRADUATION", "ar": "إخلاء طرف خريج ثانوية", "en": "High School Graduation"},
            {"code": "WITHDRAWAL", "ar": "سحب ملف / انسحاب", "en": "File Withdrawal"},
            {"code": "CERTIFICATE_RELEASE", "ar": "إصدار شهادة / كشف درجات رسمي", "en": "Official Certificate Release"},
        ],
        "recommended_document_types": [
            "TRANSFER_CERTIFICATE",
            "OFFICIAL_TRANSCRIPT",
            "GRADUATION_CERTIFICATE",
            "CLEARANCE_CERTIFICATE",
        ],
    }


def _default_stations_for_institution(institution_type: str | None) -> list[dict[str, Any]]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    all_t = list(ALL_CLEARANCE_TYPES)
    if inst == "COLLEGE_UNIVERSITY":
        return [
            {
                "station_code": "LIBRARY",
                "name_ar": "المكتبة الجامعية المركزية",
                "name_en": "Central University Library",
                "required_role_code": "LIBRARIAN_STORE",
                "auto_probe_type": "LIBRARY_LOANS",
                "applies_to_types": all_t,
                "sort_order": 10,
                "is_mandatory": True,
            },
            {
                "station_code": "LABS_CUSTODY",
                "name_ar": "عهد المعامل والكلية",
                "name_en": "Labs & Faculty Custody",
                "required_role_code": "ACADEMIC_COORDINATOR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 20,
                "is_mandatory": True,
            },
            {
                "station_code": "TRANSPORT_DORMS",
                "name_ar": "السكن الجامعي والمواصلات",
                "name_en": "Student Dorms & Housing",
                "required_role_code": "TRANSPORT_MANAGER",
                "auto_probe_type": "NONE",
                "applies_to_types": ["GRADUATION", "TRANSFER_OUT", "WITHDRAWAL"],
                "sort_order": 30,
                "is_mandatory": True,
            },
            {
                "station_code": "CAMPUS_SECURITY",
                "name_ar": "الأمن الجامعي والبطاقات الذكية",
                "name_en": "Campus Security & ID Cards",
                "required_role_code": "SUPER_ADMIN",
                "auto_probe_type": "SECURITY_PASSES",
                "applies_to_types": all_t,
                "sort_order": 40,
                "is_mandatory": True,
            },
            {
                "station_code": "FINANCE_GL",
                "name_ar": "الشؤون المالية والرسوم الجامعية",
                "name_en": "Student Finance & Tuition GL",
                "required_role_code": "FINANCE_MANAGER",
                "auto_probe_type": "FINANCE_BALANCE",
                "applies_to_types": all_t,
                "sort_order": 50,
                "is_mandatory": True,
            },
            {
                "station_code": "ACADEMIC_REGISTRAR",
                "name_ar": "عمادة القبول والتسجيل والمرشد الأكاديمي",
                "name_en": "Dean, Academic Advisor & Registrar",
                "required_role_code": "REGISTRAR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 60,
                "is_mandatory": True,
            },
        ]
    if inst == "KINDERGARTEN_NURSERY":
        return [
            {
                "station_code": "LABS_CUSTODY",
                "name_ar": "عهدة وممتلكات الطفل بالروضة",
                "name_en": "Nursery Custody & Belongings",
                "required_role_code": "ACADEMIC_COORDINATOR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 10,
                "is_mandatory": True,
            },
            {
                "station_code": "CAMPUS_SECURITY",
                "name_ar": "إلغاء بطاقات الاستلام والأمن",
                "name_en": "Pickup Escort Card Deactivation",
                "required_role_code": "SUPER_ADMIN",
                "auto_probe_type": "SECURITY_PASSES",
                "applies_to_types": ["TRANSFER_OUT", "WITHDRAWAL", "GRADUATION", "TERM_COMPLETION"],
                "sort_order": 20,
                "is_mandatory": True,
            },
            {
                "station_code": "FINANCE_GL",
                "name_ar": "تسوية اشتراكات ورسوم الروضة",
                "name_en": "Nursery Tuition Settlement",
                "required_role_code": "FINANCE_MANAGER",
                "auto_probe_type": "FINANCE_BALANCE",
                "applies_to_types": all_t,
                "sort_order": 30,
                "is_mandatory": True,
            },
            {
                "station_code": "ACADEMIC_REGISTRAR",
                "name_ar": "اعتماد مديرة الروضة والملف",
                "name_en": "Nursery Director Sign-Off",
                "required_role_code": "REGISTRAR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 40,
                "is_mandatory": True,
            },
        ]
    if inst == "TRAINING_INSTITUTE":
        return [
            {
                "station_code": "LABS_CUSTODY",
                "name_ar": "عهدة معامل التدريب والأجهزة",
                "name_en": "Training Lab & Equipment Custody",
                "required_role_code": "ACADEMIC_COORDINATOR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 10,
                "is_mandatory": True,
            },
            {
                "station_code": "CAMPUS_SECURITY",
                "name_ar": "بطاقة المتدرب وبوابات المعهد",
                "name_en": "Trainee Badge & Access Card",
                "required_role_code": "SUPER_ADMIN",
                "auto_probe_type": "SECURITY_PASSES",
                "applies_to_types": ["GRADUATION", "WITHDRAWAL", "TRANSFER_OUT"],
                "sort_order": 20,
                "is_mandatory": False,
            },
            {
                "station_code": "FINANCE_GL",
                "name_ar": "تسوية رسوم الدورة التدريبية",
                "name_en": "Course Fee Settlement",
                "required_role_code": "FINANCE_MANAGER",
                "auto_probe_type": "FINANCE_BALANCE",
                "applies_to_types": all_t,
                "sort_order": 30,
                "is_mandatory": True,
            },
            {
                "station_code": "ACADEMIC_REGISTRAR",
                "name_ar": "اعتماد المدير الأكاديمي وإصدار الشهادة",
                "name_en": "Academic Director & Registrar",
                "required_role_code": "REGISTRAR",
                "auto_probe_type": "NONE",
                "applies_to_types": all_t,
                "sort_order": 40,
                "is_mandatory": True,
            },
        ]
    return [
        {
            "station_code": "LIBRARY",
            "name_ar": "الكتب المدرسية والمكتبة",
            "name_en": "Textbooks & School Library",
            "required_role_code": "LIBRARIAN_STORE",
            "auto_probe_type": "LIBRARY_LOANS",
            "applies_to_types": all_t,
            "sort_order": 10,
            "is_mandatory": True,
        },
        {
            "station_code": "LABS_CUSTODY",
            "name_ar": "مختبر العلوم والحاسوب",
            "name_en": "Science & Computer Labs",
            "required_role_code": "ACADEMIC_COORDINATOR",
            "auto_probe_type": "NONE",
            "applies_to_types": all_t,
            "sort_order": 20,
            "is_mandatory": True,
        },
        {
            "station_code": "TRANSPORT_DORMS",
            "name_ar": "النقل المدرسي والحافلات",
            "name_en": "School Bus & Transport",
            "required_role_code": "TRANSPORT_MANAGER",
            "auto_probe_type": "NONE",
            "applies_to_types": ["TRANSFER_OUT", "WITHDRAWAL", "GRADUATION", "TERM_COMPLETION"],
            "sort_order": 30,
            "is_mandatory": True,
        },
        {
            "station_code": "CAMPUS_SECURITY",
            "name_ar": "الأمن والبطاقة المدرسية",
            "name_en": "Campus Security & Student ID",
            "required_role_code": "SUPER_ADMIN",
            "auto_probe_type": "SECURITY_PASSES",
            "applies_to_types": all_t,
            "sort_order": 40,
            "is_mandatory": True,
        },
        {
            "station_code": "FINANCE_GL",
            "name_ar": "المحاسبة والرسوم الدراسية",
            "name_en": "Tuition Finance & Billing",
            "required_role_code": "FINANCE_MANAGER",
            "auto_probe_type": "FINANCE_BALANCE",
            "applies_to_types": all_t,
            "sort_order": 50,
            "is_mandatory": True,
        },
        {
            "station_code": "ACADEMIC_REGISTRAR",
            "name_ar": "إدارة المدرسة وشؤون الطلاب والتسجيل",
            "name_en": "Principal & Student Registrar",
            "required_role_code": "REGISTRAR",
            "auto_probe_type": "NONE",
            "applies_to_types": all_t,
            "sort_order": 60,
            "is_mandatory": True,
        },
    ]


async def ensure_clearance_stations_seeded(
    db: AsyncSession,
    institution_type: str | None,
) -> None:
    existing = (await db.execute(text("SELECT COUNT(*)::int FROM clearance_workflow_stations"))).scalar_one()
    if existing and existing > 0:
        return
    for st in _default_stations_for_institution(institution_type):
        await db.execute(
            text(
                """
                INSERT INTO clearance_workflow_stations (
                    station_code, name_ar, name_en, required_role_code,
                    auto_probe_type, applies_to_types, sort_order, is_mandatory, is_active
                )
                VALUES (
                    :code, :ar, :en, :role_code,
                    :probe, CAST(:types AS jsonb), :sort_order, :is_mand, TRUE
                )
                ON CONFLICT (station_code) DO NOTHING
                """
            ),
            {
                "code": st["station_code"],
                "ar": st["name_ar"],
                "en": st["name_en"],
                "role_code": st["required_role_code"],
                "probe": st["auto_probe_type"],
                "types": json.dumps(st["applies_to_types"]),
                "sort_order": st["sort_order"],
                "is_mand": st["is_mandatory"],
            },
        )
    await db.commit()


# ------------------------------------------------------------------
# Live Real-Data Hold Probes (Finance GL, Library, Campus Security)
# ------------------------------------------------------------------
async def _probe_finance_balance(db: AsyncSession, student_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT
                    COALESCE(SUM(GREATEST(net_amount - paid_amount - COALESCE(credited_amount, 0), 0)), 0) AS outstanding_balance,
                    COUNT(*) FILTER (WHERE (net_amount - paid_amount - COALESCE(credited_amount, 0)) > 0)::int AS unpaid_invoices_count,
                    COUNT(*) FILTER (
                        WHERE (net_amount - paid_amount - COALESCE(credited_amount, 0)) > 0
                          AND (status = 'OVERDUE' OR due_date < CURRENT_DATE)
                    )::int AS overdue_invoices_count
                FROM student_invoices
                WHERE student_id = CAST(:sid AS uuid)
                  AND status NOT IN ('PAID', 'VOIDED', 'CANCELLED', 'DRAFT')
                """
            ),
            {"sid": student_id},
        )
    ).mappings().one()
    invoice_due = Decimal(str(row["outstanding_balance"] or "0")).quantize(Decimal("0.01"))
    unpaid_cnt = int(row["unpaid_invoices_count"] or 0)
    overdue_cnt = int(row["overdue_invoices_count"] or 0)

    # Phase P13: include unpaid transport assignment balances & unpaid dorm term fees
    transport_due = Decimal("0.00")
    dorm_due = Decimal("0.00")
    has_transport_assign = (
        await db.execute(text("SELECT to_regclass('public.transport_assignments') IS NOT NULL"))
    ).scalar_one()
    if has_transport_assign:
        t_val = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(balance_due), 0)
                    FROM transport_assignments
                    WHERE student_id = CAST(:sid AS uuid)
                      AND COALESCE(balance_due, 0) > 0
                    """
                ),
                {"sid": student_id},
            )
        ).scalar_one()
        transport_due = Decimal(str(t_val or "0")).quantize(Decimal("0.01"))

    has_dorm_alloc = (
        await db.execute(text("SELECT to_regclass('public.dorm_allocations') IS NOT NULL"))
    ).scalar_one()
    if has_dorm_alloc:
        d_val = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(fee_due), 0)
                    FROM dorm_allocations
                    WHERE student_id = CAST(:sid AS uuid)
                      AND COALESCE(fee_due, 0) > 0
                      AND COALESCE(fee_paid, FALSE) = FALSE
                    """
                ),
                {"sid": student_id},
            )
        ).scalar_one()
        dorm_due = Decimal(str(d_val or "0")).quantize(Decimal("0.01"))

    outstanding = (invoice_due + transport_due + dorm_due).quantize(Decimal("0.01"))
    if outstanding > Decimal("0.00"):
        extra_ar: list[str] = []
        extra_en: list[str] = []
        if transport_due > Decimal("0.00"):
            extra_ar.append(f"رسوم نقل {transport_due:,.2f}")
            extra_en.append(f"transport due {transport_due:,.2f}")
        if dorm_due > Decimal("0.00"):
            extra_ar.append(f"رسوم سكن {dorm_due:,.2f}")
            extra_en.append(f"dorm fee due {dorm_due:,.2f}")
        extra_ar_txt = (" + " + " و ".join(extra_ar)) if extra_ar else ""
        extra_en_txt = (" + " + ", ".join(extra_en)) if extra_en else ""
        detail_ar = (
            f"ذمة مالية غير مسددة بمبلغ {outstanding:,.2f} "
            f"({unpaid_cnt} فاتورة مفتوحة؛ منها {overdue_cnt} متأخرة{extra_ar_txt})."
        )
        detail_en = (
            f"Outstanding unpaid student balance of {outstanding:,.2f} "
            f"({unpaid_cnt} open invoice(s); {overdue_cnt} overdue{extra_en_txt})."
        )
        return {
            "blocked": True,
            "hold_amount": outstanding,
            "unpaid_invoices_count": unpaid_cnt,
            "overdue_invoices_count": overdue_cnt,
            "transport_due": float(transport_due),
            "dorm_due": float(dorm_due),
            "detail_ar": detail_ar,
            "detail_en": detail_en,
            "detail_combined": f"{detail_ar} | {detail_en}",
        }
    detail_ar = "رصيد الطالب المالي صفري (تم التحقق آلياً من دفتر الذمم والفواتير)."
    detail_en = "Zero outstanding balance verified automatically against Student Finance GL."
    return {
        "blocked": False,
        "hold_amount": Decimal("0.00"),
        "unpaid_invoices_count": 0,
        "overdue_invoices_count": 0,
        "transport_due": 0.0,
        "dorm_due": 0.0,
        "detail_ar": detail_ar,
        "detail_en": detail_en,
        "detail_combined": f"{detail_ar} | {detail_en}",
    }


async def _probe_library_loans(
    db: AsyncSession,
    student_id: str,
    student_user_id: str | None = None,
) -> dict[str, Any]:
    copy_loans_cnt = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int
                FROM library_copy_loans
                WHERE student_id = CAST(:sid AS uuid)
                  AND returned_at IS NULL
                  AND COALESCE(status, 'ACTIVE') NOT IN ('RETURNED', 'CANCELLED', 'VOIDED')
                """
            ),
            {"sid": student_id},
        )
    ).scalar_one()

    legacy_loans_cnt = 0
    if student_user_id:
        legacy_loans_cnt = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)::int
                    FROM library_loans
                    WHERE borrower_user_id = CAST(:uid AS uuid)
                      AND returned_at IS NULL
                    """
                ),
                {"uid": student_user_id},
            )
        ).scalar_one()

    fines_row = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*)::int AS unpaid_fines_count,
                    COALESCE(SUM(amount), 0) AS unpaid_fines_amount
                FROM library_fines
                WHERE student_id = CAST(:sid AS uuid)
                  AND collected_at IS NULL
                  AND COALESCE(status, 'POSTED') NOT IN ('PAID', 'COLLECTED', 'WAIVED', 'VOIDED')
                  AND COALESCE(amount, 0) > 0
                """
            ),
            {"sid": student_id},
        )
    ).mappings().one()

    # Phase P13: wire barcode library circulation loans & unpaid fines
    p13_loans_cnt = 0
    p13_fines_cnt = 0
    p13_fines_amt = Decimal("0.00")
    has_p13_circ = (
        await db.execute(text("SELECT to_regclass('public.library_circulation_loans') IS NOT NULL"))
    ).scalar_one()
    if has_p13_circ:
        p13_row = (
            await db.execute(
                text(
                    """
                    SELECT
                        COUNT(*) FILTER (
                            WHERE status IN ('ACTIVE', 'OVERDUE', 'LOST')
                               OR (returned_at IS NULL AND COALESCE(status, 'ACTIVE') <> 'RETURNED')
                        )::int AS active_loans,
                        COUNT(*) FILTER (
                            WHERE COALESCE(fine_amount, 0) > 0
                              AND COALESCE(fine_paid, FALSE) = FALSE
                        )::int AS unpaid_fines_cnt,
                        COALESCE(SUM(
                            CASE
                                WHEN COALESCE(fine_amount, 0) > 0 AND COALESCE(fine_paid, FALSE) = FALSE
                                THEN fine_amount
                                ELSE 0
                            END
                        ), 0) AS unpaid_fines_amt
                    FROM library_circulation_loans
                    WHERE student_id = CAST(:sid AS uuid)
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().one()
        p13_loans_cnt = int(p13_row["active_loans"] or 0)
        p13_fines_cnt = int(p13_row["unpaid_fines_cnt"] or 0)
        p13_fines_amt = Decimal(str(p13_row["unpaid_fines_amt"] or "0")).quantize(Decimal("0.01"))

    total_loans = int(copy_loans_cnt or 0) + int(legacy_loans_cnt or 0) + p13_loans_cnt
    unpaid_fines_cnt = int(fines_row["unpaid_fines_count"] or 0) + p13_fines_cnt
    unpaid_fines_amt = (
        Decimal(str(fines_row["unpaid_fines_amount"] or "0")).quantize(Decimal("0.01"))
        + p13_fines_amt
    ).quantize(Decimal("0.01"))

    if total_loans > 0 or unpaid_fines_amt > Decimal("0.00"):
        detail_ar = (
            f"عهدة مكتبية غير مُعادة: {total_loans} كتاب/نسخة مستعارة لم تُعد"
            + (f" + غرامات غير مسددة بمبلغ {unpaid_fines_amt:,.2f}." if unpaid_fines_amt > 0 else ".")
        )
        detail_en = (
            f"Unreturned library holdings: {total_loans} active loan(s)"
            + (f" + unpaid fines of {unpaid_fines_amt:,.2f}." if unpaid_fines_amt > 0 else ".")
        )
        return {
            "blocked": True,
            "unreturned_loans_count": total_loans,
            "unpaid_fines_count": unpaid_fines_cnt,
            "hold_amount": unpaid_fines_amt,
            "detail_ar": detail_ar,
            "detail_en": detail_en,
            "detail_combined": f"{detail_ar} | {detail_en}",
        }

    detail_ar = "لا توجد كتب مستعارة أو غرامات مكتبية غير مسددة (تم التحقق آلياً)."
    detail_en = "No unreturned library books or unpaid library fines (auto-verified)."
    return {
        "blocked": False,
        "unreturned_loans_count": 0,
        "unpaid_fines_count": 0,
        "hold_amount": Decimal("0.00"),
        "detail_ar": detail_ar,
        "detail_en": detail_en,
        "detail_combined": f"{detail_ar} | {detail_en}",
    }


async def _probe_security_passes(db: AsyncSession, student_id: str) -> dict[str, Any]:
    passes_cnt = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int
                FROM security_access_passes
                WHERE student_id = CAST(:sid AS uuid)
                  AND status = 'ACTIVE'
                  AND (valid_until IS NULL OR valid_until >= NOW())
                """
            ),
            {"sid": student_id},
        )
    ).scalar_one()

    escorts_cnt = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int
                FROM authorized_pickup_escorts
                WHERE student_id = CAST(:sid AS uuid)
                  AND is_active = TRUE
                """
            ),
            {"sid": student_id},
        )
    ).scalar_one()

    p_cnt = int(passes_cnt or 0)
    e_cnt = int(escorts_cnt or 0)
    if p_cnt > 0 or e_cnt > 0:
        detail_ar = (
            f"بطاقات نشطة قيد التسليم/الإلغاء الآلي: {p_cnt} بطاقة دخول/مركبة"
            + (f" و {e_cnt} بطاقة مفوّض استلام." if e_cnt > 0 else ".")
        )
        detail_en = (
            f"Active credentials pending revocation on completion: {p_cnt} access/vehicle pass(es)"
            + (f" & {e_cnt} authorized pickup escort(s)." if e_cnt > 0 else ".")
        )
    else:
        detail_ar = "لا توجد بطاقات دخول ذكية أو تصاريح مركبات نشطة (خالي من العهد الأمنية)."
        detail_en = "No active campus access passes or pickup escorts on file."

    return {
        "active_passes_count": p_cnt,
        "active_escorts_count": e_cnt,
        "has_active_credentials": (p_cnt + e_cnt) > 0,
        "detail_ar": detail_ar,
        "detail_en": detail_en,
        "detail_combined": f"{detail_ar} | {detail_en}",
    }


async def _probe_transport_dorm_custody(db: AsyncSession, student_id: str) -> dict[str, Any]:
    """Phase P13 live probe: detects unreturned dorm keys, active dorm stays, or unpaid dorm/transport dues."""
    active_dorms = 0
    unreturned_keys = 0
    dorm_fee_due = Decimal("0.00")
    transport_fee_due = Decimal("0.00")

    has_dorm_alloc = (
        await db.execute(text("SELECT to_regclass('public.dorm_allocations') IS NOT NULL"))
    ).scalar_one()
    if has_dorm_alloc:
        drow = (
            await db.execute(
                text(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE status = 'ACTIVE')::int AS active_dorms,
                        COUNT(*) FILTER (WHERE key_issued = TRUE AND key_returned = FALSE)::int AS unreturned_keys,
                        COALESCE(SUM(
                            CASE WHEN COALESCE(fee_due, 0) > 0 AND COALESCE(fee_paid, FALSE) = FALSE
                                 THEN fee_due ELSE 0 END
                        ), 0) AS dorm_fee_due
                    FROM dorm_allocations
                    WHERE student_id = CAST(:sid AS uuid)
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().one()
        active_dorms = int(drow["active_dorms"] or 0)
        unreturned_keys = int(drow["unreturned_keys"] or 0)
        dorm_fee_due = Decimal(str(drow["dorm_fee_due"] or "0")).quantize(Decimal("0.01"))

    has_transport_assign = (
        await db.execute(text("SELECT to_regclass('public.transport_assignments') IS NOT NULL"))
    ).scalar_one()
    if has_transport_assign:
        t_val = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(balance_due), 0)
                    FROM transport_assignments
                    WHERE student_id = CAST(:sid AS uuid)
                      AND COALESCE(balance_due, 0) > 0
                    """
                ),
                {"sid": student_id},
            )
        ).scalar_one()
        transport_fee_due = Decimal(str(t_val or "0")).quantize(Decimal("0.01"))

    total_due = (dorm_fee_due + transport_fee_due).quantize(Decimal("0.01"))
    blocked = active_dorms > 0 or unreturned_keys > 0 or total_due > Decimal("0.00")
    if blocked:
        parts_ar: list[str] = []
        parts_en: list[str] = []
        if active_dorms > 0:
            parts_ar.append(f"{active_dorms} إقامة سكن جامعي نشطة")
            parts_en.append(f"{active_dorms} active dorm allocation(s)")
        if unreturned_keys > 0:
            parts_ar.append(f"{unreturned_keys} مفتاح غرفة لم يُسلّم")
            parts_en.append(f"{unreturned_keys} unreturned dorm key(s)")
        if total_due > Decimal("0.00"):
            parts_ar.append(f"مستحقات نقل/سكن غير مسددة ({total_due:,.2f})")
            parts_en.append(f"unpaid transport/dorm fees ({total_due:,.2f})")
        detail_ar = "عهدة سكن/نقل معلقة: " + "، ".join(parts_ar) + "."
        detail_en = "Pending dorm/transport custody: " + ", ".join(parts_en) + "."
        return {
            "blocked": True,
            "active_dorm_allocations": active_dorms,
            "unreturned_keys_count": unreturned_keys,
            "hold_amount": total_due,
            "detail_ar": detail_ar,
            "detail_en": detail_en,
            "detail_combined": f"{detail_ar} | {detail_en}",
        }

    detail_ar = "لا توجد عهد مفاتيح سكن أو مستحقات نقل/سكن معلقة."
    detail_en = "No unreturned dorm keys or pending transport/dorm dues."
    return {
        "blocked": False,
        "active_dorm_allocations": 0,
        "unreturned_keys_count": 0,
        "hold_amount": Decimal("0.00"),
        "detail_ar": detail_ar,
        "detail_en": detail_en,
        "detail_combined": f"{detail_ar} | {detail_en}",
    }


async def _probe_lab_equipment_custody(db: AsyncSession, student_id: str) -> dict[str, Any]:
    """Phase P15 live probe: blocks LABS / LABS_CUSTODY clearance while student has unreturned
    or damaged-unsettled lab/equipment custody in `asset_custody_assignments`."""
    active_cnt = 0
    unsettled_cnt = 0
    unpaid_damage_due = Decimal("0.00")

    has_custody_tbl = (
        await db.execute(text("SELECT to_regclass('public.asset_custody_assignments') IS NOT NULL"))
    ).scalar_one()
    if has_custody_tbl:
        row = (
            await db.execute(
                text(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE status = 'ACTIVE')::int AS active_cnt,
                        COUNT(*) FILTER (
                            WHERE status = 'DAMAGED_UNSETTLED'
                               OR (COALESCE(damage_fee_due, 0) > 0 AND COALESCE(damage_fee_paid, FALSE) = FALSE)
                        )::int AS unsettled_cnt,
                        COALESCE(SUM(
                            CASE
                                WHEN COALESCE(damage_fee_due, 0) > 0 AND COALESCE(damage_fee_paid, FALSE) = FALSE
                                THEN damage_fee_due
                                ELSE 0
                            END
                        ), 0) AS unpaid_damage_due
                    FROM asset_custody_assignments
                    WHERE holder_type = 'STUDENT'
                      AND student_id = CAST(:sid AS uuid)
                      AND (
                          status IN ('ACTIVE', 'DAMAGED_UNSETTLED')
                          OR (COALESCE(damage_fee_due, 0) > 0 AND COALESCE(damage_fee_paid, FALSE) = FALSE)
                      )
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().one()
        active_cnt = int(row["active_cnt"] or 0)
        unsettled_cnt = int(row["unsettled_cnt"] or 0)
        unpaid_damage_due = Decimal(str(row["unpaid_damage_due"] or "0")).quantize(Decimal("0.01"))

    blocked = active_cnt > 0 or unsettled_cnt > 0 or unpaid_damage_due > Decimal("0.00")
    if blocked:
        parts_ar: list[str] = []
        parts_en: list[str] = []
        if active_cnt > 0:
            parts_ar.append(f"{active_cnt} جهاز/عهدة معملية غير مُعادة")
            parts_en.append(f"{active_cnt} unreturned lab equipment custody item(s)")
        if unsettled_cnt > 0 or unpaid_damage_due > Decimal("0.00"):
            parts_ar.append(f"رسوم تلفيات معملية غير مسددة ({unpaid_damage_due:,.2f})")
            parts_en.append(f"unsettled lab damage fee ({unpaid_damage_due:,.2f})")
        detail_ar = "عهدة معامل معلقة: " + "، ".join(parts_ar) + "."
        detail_en = "Pending lab equipment custody: " + ", ".join(parts_en) + "."
        return {
            "blocked": True,
            "active_custody_count": active_cnt,
            "unsettled_damage_count": unsettled_cnt,
            "hold_amount": unpaid_damage_due,
            "detail_ar": detail_ar,
            "detail_en": detail_en,
            "detail_combined": f"{detail_ar} | {detail_en}",
        }

    detail_ar = "لا توجد عهد معامل أو رسوم تلفيات أجهزة غير مسددة (تم التحقق آلياً)."
    detail_en = "No unreturned lab equipment custody or unsettled damage fees (auto-verified)."
    return {
        "blocked": False,
        "active_custody_count": 0,
        "unsettled_damage_count": 0,
        "hold_amount": Decimal("0.00"),
        "detail_ar": detail_ar,
        "detail_en": detail_en,
        "detail_combined": f"{detail_ar} | {detail_en}",
    }


async def _evaluate_and_finalize_request(
    db: AsyncSession,
    *,
    request_id: str,
    student_id: str,
    clearance_type: str,
    request_number: str,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Recomputes request status from mandatory sign-offs and automates P10 security revocation on completion."""
    signoffs = (
        await db.execute(
            text(
                """
                SELECT s.id::text, s.station_code, s.decision, st.is_mandatory
                FROM student_clearance_signoffs s
                JOIN clearance_workflow_stations st ON st.id = s.station_id
                WHERE s.clearance_request_id = CAST(:rid AS uuid)
                """
            ),
            {"rid": request_id},
        )
    ).mappings().all()

    mandatory = [s for s in signoffs if s["is_mandatory"]]
    any_hold = any(s["decision"] == "HOLD_ACTIVE" for s in signoffs)
    all_mandatory_done = bool(mandatory) and all(
        s["decision"] in ("CLEARED", "WAIVED_OVERRIDE") for s in mandatory
    )

    revoked_passes_count = 0
    deactivated_escorts_count = 0
    security_passes_revoked = False

    if any_hold:
        new_status = "ON_HOLD"
        await db.execute(
            text(
                """
                UPDATE student_clearance_requests
                SET status = 'ON_HOLD', updated_at = NOW()
                WHERE id = CAST(:rid AS uuid) AND status <> 'CANCELLED'
                """
            ),
            {"rid": request_id},
        )
    elif all_mandatory_done:
        new_status = "APPROVED_COMPLETED"
        if clearance_type in REVOKE_SECURITY_CLEARANCE_TYPES:
            rev_note = f"Auto-revoked upon {clearance_type} clearance {request_number}"
            res_passes = await db.execute(
                text(
                    """
                    UPDATE security_access_passes
                    SET status = 'SUSPENDED',
                        valid_until = LEAST(COALESCE(valid_until, NOW()), NOW()),
                        reason_notes = CASE
                            WHEN reason_notes IS NULL OR reason_notes = '' THEN :rev_note
                            ELSE reason_notes || ' | ' || :rev_note
                        END,
                        updated_at = NOW()
                    WHERE student_id = CAST(:sid AS uuid)
                      AND status = 'ACTIVE'
                    RETURNING id::text
                    """
                ),
                {"sid": student_id, "rev_note": rev_note},
            )
            revoked_passes_count = len(res_passes.all())

            res_escorts = await db.execute(
                text(
                    """
                    UPDATE authorized_pickup_escorts
                    SET is_active = FALSE, updated_at = NOW()
                    WHERE student_id = CAST(:sid AS uuid)
                      AND is_active = TRUE
                    RETURNING id::text
                    """
                ),
                {"sid": student_id},
            )
            deactivated_escorts_count = len(res_escorts.all())
            security_passes_revoked = True

        await db.execute(
            text(
                """
                UPDATE student_clearance_requests
                SET status = 'APPROVED_COMPLETED',
                    completed_at = COALESCE(completed_at, NOW()),
                    security_passes_revoked = CASE
                        WHEN :revoked_flag THEN TRUE
                        ELSE security_passes_revoked
                    END,
                    updated_at = NOW()
                WHERE id = CAST(:rid AS uuid) AND status <> 'CANCELLED'
                """
            ),
            {"rid": request_id, "revoked_flag": security_passes_revoked},
        )
    else:
        new_status = "PENDING_STATIONS"
        await db.execute(
            text(
                """
                UPDATE student_clearance_requests
                SET status = 'PENDING_STATIONS', updated_at = NOW()
                WHERE id = CAST(:rid AS uuid) AND status <> 'CANCELLED'
                """
            ),
            {"rid": request_id},
        )

    return {
        "status": new_status,
        "revoked_passes_count": revoked_passes_count,
        "deactivated_escorts_count": deactivated_escorts_count,
        "security_passes_revoked": security_passes_revoked,
    }


async def _fetch_enriched_request(db: AsyncSession, request_id: str) -> dict[str, Any] | None:
    req = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.request_number, r.student_id::text AS student_id,
                       r.clearance_type, r.target_destination, r.reason_notes, r.status,
                       r.finance_snapshot_due::float AS finance_snapshot_due,
                       r.security_passes_revoked,
                       r.requested_by_user_id::text AS requested_by_user_id,
                       r.completed_at, r.created_at, r.updated_at,
                       s.admission_no, s.full_name_ar AS student_name_ar,
                       s.full_name_en AS student_name_en, s.status AS student_status,
                       s.user_id::text AS student_user_id,
                       u.full_name_ar AS requested_by_name_ar,
                       u.full_name_en AS requested_by_name_en
                FROM student_clearance_requests r
                JOIN students s ON s.id = r.student_id
                LEFT JOIN users u ON u.id = r.requested_by_user_id
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": request_id},
        )
    ).mappings().first()
    if not req:
        return None

    signoff_rows = (
        await db.execute(
            text(
                """
                SELECT sg.id::text AS id,
                       sg.clearance_request_id::text AS clearance_request_id,
                       sg.station_id::text AS station_id,
                       sg.station_code,
                       st.name_ar AS station_name_ar,
                       st.name_en AS station_name_en,
                       st.required_role_code,
                       st.auto_probe_type,
                       st.is_mandatory,
                       st.sort_order,
                       sg.decision,
                       sg.auto_detected_hold_detail,
                       sg.hold_amount::float AS hold_amount,
                       sg.officer_notes,
                       sg.decided_by_user_id::text AS decided_by_user_id,
                       du.full_name_ar AS decided_by_name_ar,
                       du.full_name_en AS decided_by_name_en,
                       sg.decided_at,
                       sg.updated_at
                FROM student_clearance_signoffs sg
                JOIN clearance_workflow_stations st ON st.id = sg.station_id
                LEFT JOIN users du ON du.id = sg.decided_by_user_id
                WHERE sg.clearance_request_id = CAST(:rid AS uuid)
                ORDER BY st.sort_order ASC, sg.station_code ASC
                """
            ),
            {"rid": request_id},
        )
    ).mappings().all()

    docs_count = (
        await db.execute(
            text(
                """
                SELECT COUNT(*)::int
                FROM official_released_documents
                WHERE clearance_request_id = CAST(:rid AS uuid)
                """
            ),
            {"rid": request_id},
        )
    ).scalar_one()

    signoffs = [
        {
            **dict(sr),
            "decided_at": sr["decided_at"].isoformat() if sr["decided_at"] else None,
            "updated_at": sr["updated_at"].isoformat() if sr["updated_at"] else None,
        }
        for sr in signoff_rows
    ]
    mandatory_signoffs = [s for s in signoffs if s["is_mandatory"]]
    cleared_cnt = sum(1 for s in mandatory_signoffs if s["decision"] in ("CLEARED", "WAIVED_OVERRIDE"))
    hold_cnt = sum(1 for s in signoffs if s["decision"] == "HOLD_ACTIVE")
    pending_cnt = sum(1 for s in mandatory_signoffs if s["decision"] == "PENDING")

    return {
        **dict(req),
        "completed_at": req["completed_at"].isoformat() if req["completed_at"] else None,
        "created_at": req["created_at"].isoformat() if req["created_at"] else None,
        "updated_at": req["updated_at"].isoformat() if req["updated_at"] else None,
        "clearance_type_ar": CLEARANCE_TYPE_LABELS.get(req["clearance_type"], ("", ""))[0],
        "clearance_type_en": CLEARANCE_TYPE_LABELS.get(req["clearance_type"], ("", ""))[1],
        "signoffs": signoffs,
        "progress": {
            "total_stations": len(signoffs),
            "total_mandatory": len(mandatory_signoffs),
            "cleared_mandatory": cleared_cnt,
            "hold_count": hold_cnt,
            "pending_mandatory": pending_cnt,
            "percent": int(round((cleared_cnt / len(mandatory_signoffs)) * 100)) if mandatory_signoffs else 100,
            "is_ready_for_release": req["status"] == "APPROVED_COMPLETED",
        },
        "released_documents_count": int(docs_count or 0),
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class ClearanceStationCreateIn(BaseModel):
    station_code: str = Field(min_length=2, max_length=48)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    responsible_org_unit_id: UUID | None = None
    required_role_code: str | None = Field(default=None, max_length=64)
    auto_probe_type: AutoProbeLiteral = "NONE"
    applies_to_types: list[ClearanceTypeLiteral] = Field(
        default_factory=lambda: list(ALL_CLEARANCE_TYPES)  # type: ignore[arg-type]
    )
    sort_order: int = Field(default=50, ge=0, le=1000)
    is_mandatory: bool = True
    is_active: bool = True


class ClearanceStationPatchIn(BaseModel):
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    responsible_org_unit_id: UUID | None = None
    required_role_code: str | None = Field(default=None, max_length=64)
    auto_probe_type: AutoProbeLiteral | None = None
    applies_to_types: list[ClearanceTypeLiteral] | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)
    is_mandatory: bool | None = None
    is_active: bool | None = None


class ClearanceRequestCreateIn(BaseModel):
    student_id: UUID
    clearance_type: ClearanceTypeLiteral = "GRADUATION"
    target_destination: str | None = Field(default=None, max_length=255)
    reason_notes: str | None = Field(default=None, max_length=2000)


class StationDecisionIn(BaseModel):
    decision: SignoffDecisionLiteral
    officer_notes: str | None = Field(default=None, max_length=2000)
    hold_amount: Decimal | None = Field(default=None, ge=Decimal("0"))


class OfficialDocumentIssueIn(BaseModel):
    student_id: UUID
    clearance_request_id: UUID | None = None
    document_type: DocumentTypeLiteral = "OFFICIAL_TRANSCRIPT"
    title_ar: str | None = Field(default=None, max_length=240)
    title_en: str | None = Field(default=None, max_length=240)
    notes: str | None = Field(default=None, max_length=2000)
    academic_summary: dict[str, Any] = Field(default_factory=dict)


class OfficialDocumentRevokeIn(BaseModel):
    revoked_reason: str = Field(min_length=3, max_length=1000)


# ------------------------------------------------------------------
# 1. Overview & Lookups
# ------------------------------------------------------------------
@clearance_release_router.get("/overview")
async def get_clearance_overview(
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    await ensure_clearance_stations_seeded(db, tenant.institution_type)

    kpis = (
        await db.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*)::int FROM student_clearance_requests) AS total_requests,
                    (SELECT COUNT(*)::int FROM student_clearance_requests WHERE status = 'PENDING_STATIONS') AS pending_requests,
                    (SELECT COUNT(*)::int FROM student_clearance_requests WHERE status = 'ON_HOLD') AS on_hold_requests,
                    (SELECT COUNT(*)::int FROM student_clearance_requests WHERE status = 'APPROVED_COMPLETED') AS completed_requests,
                    (SELECT COUNT(*)::int FROM student_clearance_requests WHERE security_passes_revoked = TRUE) AS revoked_security_requests,
                    (SELECT COUNT(*)::int FROM official_released_documents WHERE status = 'VALID') AS valid_documents_count,
                    (SELECT COUNT(*)::int FROM official_released_documents WHERE status = 'REVOKED') AS revoked_documents_count,
                    (SELECT COUNT(*)::int FROM clearance_workflow_stations WHERE is_active = TRUE) AS active_stations_count
                """
            )
        )
    ).mappings().one()

    students = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, full_name_ar, full_name_en, status
                FROM students
                ORDER BY created_at DESC
                LIMIT 250
                """
            )
        )
    ).mappings().all()

    org_units = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_ar, name_en, unit_type
                FROM org_units
                WHERE is_active = TRUE
                ORDER BY sort_order ASC, code ASC
                LIMIT 100
                """
            )
        )
    ).mappings().all()

    stations = (
        await db.execute(
            text(
                """
                SELECT st.id::text AS id, st.station_code, st.name_ar, st.name_en,
                       st.responsible_org_unit_id::text AS responsible_org_unit_id,
                       st.required_role_code, st.auto_probe_type, st.applies_to_types,
                       st.sort_order, st.is_mandatory, st.is_active,
                       ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM clearance_workflow_stations st
                LEFT JOIN org_units ou ON ou.id = st.responsible_org_unit_id
                ORDER BY st.sort_order ASC, st.station_code ASC
                """
            )
        )
    ).mappings().all()

    return {
        "sector": _sector_clearance_labels(tenant.institution_type),
        "tenant_slug": tenant.slug,
        "kpis": dict(kpis),
        "stations": [dict(s) for s in stations],
        "students": [dict(s) for s in students],
        "org_units": [dict(o) for o in org_units],
    }


# ------------------------------------------------------------------
# 2. Workflow Stations Config CRUD
# ------------------------------------------------------------------
@clearance_release_router.get("/stations")
async def list_clearance_stations(
    include_inactive: bool = Query(default=True),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    await ensure_clearance_stations_seeded(db, tenant.institution_type)
    where_sql = "" if include_inactive else "WHERE st.is_active = TRUE"
    rows = (
        await db.execute(
            text(
                f"""
                SELECT st.id::text AS id, st.station_code, st.name_ar, st.name_en,
                       st.responsible_org_unit_id::text AS responsible_org_unit_id,
                       st.required_role_code, st.auto_probe_type, st.applies_to_types,
                       st.sort_order, st.is_mandatory, st.is_active,
                       ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en,
                       st.created_at, st.updated_at
                FROM clearance_workflow_stations st
                LEFT JOIN org_units ou ON ou.id = st.responsible_org_unit_id
                {where_sql}
                ORDER BY st.sort_order ASC, st.station_code ASC
                """
            )
        )
    ).mappings().all()
    return {
        "items": [
            {
                **dict(r),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ]
    }


@clearance_release_router.post("/stations", status_code=status.HTTP_201_CREATED)
async def create_or_upsert_clearance_station(
    payload: ClearanceStationCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_config),
) -> dict[str, Any]:
    code = payload.station_code.strip().upper()
    if not _STATION_CODE_RE.match(code):
        raise HTTPException(
            status_code=422,
            detail="station_code must be 2–48 uppercase letters, digits, or underscores.",
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO clearance_workflow_stations (
                    station_code, name_ar, name_en, responsible_org_unit_id,
                    required_role_code, auto_probe_type, applies_to_types,
                    sort_order, is_mandatory, is_active
                )
                VALUES (
                    :code, :ar, :en, CAST(:org_id AS uuid),
                    :role_code, :probe, CAST(:types AS jsonb),
                    :sort_order, :is_mand, :is_active
                )
                ON CONFLICT (station_code) DO UPDATE
                SET name_ar = EXCLUDED.name_ar,
                    name_en = EXCLUDED.name_en,
                    responsible_org_unit_id = EXCLUDED.responsible_org_unit_id,
                    required_role_code = EXCLUDED.required_role_code,
                    auto_probe_type = EXCLUDED.auto_probe_type,
                    applies_to_types = EXCLUDED.applies_to_types,
                    sort_order = EXCLUDED.sort_order,
                    is_mandatory = EXCLUDED.is_mandatory,
                    is_active = EXCLUDED.is_active,
                    updated_at = NOW()
                RETURNING id::text AS id, station_code, name_ar, name_en,
                          responsible_org_unit_id::text AS responsible_org_unit_id,
                          required_role_code, auto_probe_type, applies_to_types,
                          sort_order, is_mandatory, is_active
                """
            ),
            {
                "code": code,
                "ar": payload.name_ar.strip(),
                "en": payload.name_en.strip(),
                "org_id": str(payload.responsible_org_unit_id) if payload.responsible_org_unit_id else None,
                "role_code": payload.required_role_code.strip().upper() if payload.required_role_code else None,
                "probe": payload.auto_probe_type,
                "types": json.dumps(list(dict.fromkeys(payload.applies_to_types))),
                "sort_order": payload.sort_order,
                "is_mand": payload.is_mandatory,
                "is_active": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@clearance_release_router.patch("/stations/{station_id}")
async def patch_clearance_station(
    station_id: UUID,
    payload: ClearanceStationPatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_config),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text FROM clearance_workflow_stations WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(station_id)},
        )
    ).scalar_one_or_none()
    if not existing:
        raise HTTPException(status_code=404, detail="Clearance workflow station not found.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"sid": str(station_id)}
    data = payload.model_dump(exclude_unset=True)
    if "name_ar" in data and data["name_ar"] is not None:
        sets.append("name_ar = :name_ar")
        params["name_ar"] = data["name_ar"].strip()
    if "name_en" in data and data["name_en"] is not None:
        sets.append("name_en = :name_en")
        params["name_en"] = data["name_en"].strip()
    if "responsible_org_unit_id" in data:
        sets.append("responsible_org_unit_id = CAST(:org_id AS uuid)")
        params["org_id"] = str(data["responsible_org_unit_id"]) if data["responsible_org_unit_id"] else None
    if "required_role_code" in data:
        sets.append("required_role_code = :role_code")
        params["role_code"] = data["required_role_code"].strip().upper() if data["required_role_code"] else None
    if "auto_probe_type" in data and data["auto_probe_type"] is not None:
        sets.append("auto_probe_type = :probe")
        params["probe"] = data["auto_probe_type"]
    if "applies_to_types" in data and data["applies_to_types"] is not None:
        sets.append("applies_to_types = CAST(:types AS jsonb)")
        params["types"] = json.dumps(list(dict.fromkeys(data["applies_to_types"])))
    if "sort_order" in data and data["sort_order"] is not None:
        sets.append("sort_order = :sort_order")
        params["sort_order"] = data["sort_order"]
    if "is_mandatory" in data and data["is_mandatory"] is not None:
        sets.append("is_mandatory = :is_mand")
        params["is_mand"] = data["is_mandatory"]
    if "is_active" in data and data["is_active"] is not None:
        sets.append("is_active = :is_active")
        params["is_active"] = data["is_active"]

    row = (
        await db.execute(
            text(
                f"""
                UPDATE clearance_workflow_stations
                SET {", ".join(sets)}
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, station_code, name_ar, name_en,
                          responsible_org_unit_id::text AS responsible_org_unit_id,
                          required_role_code, auto_probe_type, applies_to_types,
                          sort_order, is_mandatory, is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


# ------------------------------------------------------------------
# 3. Clearance Requests Lifecycle & Live Auto-Probes
# ------------------------------------------------------------------
@clearance_release_router.get("/requests")
async def list_clearance_requests(
    status_filter: str | None = Query(default=None, alias="status"),
    clearance_type: str | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    await ensure_clearance_stations_seeded(db, tenant.institution_type)
    conds: list[str] = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter and status_filter.upper() != "ALL":
        conds.append("r.status = :st")
        params["st"] = status_filter.upper()
    if clearance_type and clearance_type.upper() != "ALL":
        conds.append("r.clearance_type = :ct")
        params["ct"] = clearance_type.upper()
    if student_id:
        conds.append("r.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if search and search.strip():
        conds.append(
            "(r.request_number ILIKE :q OR s.admission_no ILIKE :q OR s.full_name_ar ILIKE :q OR s.full_name_en ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    ids = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id
                FROM student_clearance_requests r
                JOIN students s ON s.id = r.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY r.created_at DESC
                LIMIT 120
                """
            ),
            params,
        )
    ).scalars().all()

    items = []
    for rid in ids:
        enriched = await _fetch_enriched_request(db, rid)
        if enriched:
            items.append(enriched)
    return {"items": items, "total": len(items)}


@clearance_release_router.post("/requests", status_code=status.HTTP_201_CREATED)
async def create_clearance_request(
    payload: ClearanceRequestCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clearance_request),
) -> dict[str, Any]:
    await ensure_clearance_stations_seeded(db, tenant.institution_type)

    student = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, user_id::text AS user_id, admission_no,
                       full_name_ar, full_name_en, status
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    stations = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, station_code, name_ar, name_en,
                       auto_probe_type, applies_to_types, is_mandatory, sort_order
                FROM clearance_workflow_stations
                WHERE is_active = TRUE
                ORDER BY sort_order ASC, station_code ASC
                """
            )
        )
    ).mappings().all()

    applicable = [
        st
        for st in stations
        if not st["applies_to_types"] or payload.clearance_type in (st["applies_to_types"] or [])
    ]
    if not applicable:
        applicable = list(stations)

    # Run real live probes against Finance GL, Library, Campus Security, Transport/Dorms, and Lab Custody
    fin_probe = await _probe_finance_balance(db, student["id"])
    lib_probe = await _probe_library_loans(db, student["id"], student["user_id"])
    sec_probe = await _probe_security_passes(db, student["id"])
    custody_probe = await _probe_transport_dorm_custody(db, student["id"])
    lab_probe = await _probe_lab_equipment_custody(db, student["id"])

    req_number = f"CLR-{datetime.now(timezone.utc).year}-{secrets.token_hex(3).upper()}"
    req_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_clearance_requests (
                    request_number, student_id, clearance_type, target_destination,
                    reason_notes, status, finance_snapshot_due, security_passes_revoked,
                    requested_by_user_id
                )
                VALUES (
                    :rno, CAST(:sid AS uuid), :ctype, :dest,
                    :notes, 'PENDING_STATIONS', :fin_due, FALSE,
                    CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, request_number
                """
            ),
            {
                "rno": req_number,
                "sid": student["id"],
                "ctype": payload.clearance_type,
                "dest": payload.target_destination.strip() if payload.target_destination else None,
                "notes": payload.reason_notes.strip() if payload.reason_notes else None,
                "fin_due": fin_probe["hold_amount"],
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    req_id = req_row["id"]

    for st in applicable:
        probe_type = st["auto_probe_type"]
        decision = "PENDING"
        hold_detail: str | None = None
        hold_amt = Decimal("0.00")
        decided_at_now = False

        if probe_type == "FINANCE_BALANCE":
            hold_detail = fin_probe["detail_combined"]
            hold_amt = fin_probe["hold_amount"]
            if fin_probe["blocked"]:
                decision = "HOLD_ACTIVE"
            else:
                decision = "CLEARED"
                decided_at_now = True
        elif probe_type == "LIBRARY_LOANS":
            hold_detail = lib_probe["detail_combined"]
            hold_amt = lib_probe["hold_amount"]
            if lib_probe["blocked"]:
                decision = "HOLD_ACTIVE"
            else:
                decision = "CLEARED"
                decided_at_now = True
        elif probe_type == "SECURITY_PASSES":
            hold_detail = sec_probe["detail_combined"]
            if sec_probe["has_active_credentials"]:
                decision = "PENDING"
            else:
                decision = "CLEARED"
                decided_at_now = True
        elif st["station_code"] == "TRANSPORT_DORMS" and custody_probe["blocked"]:
            hold_detail = custody_probe["detail_combined"]
            hold_amt = custody_probe["hold_amount"]
            decision = "HOLD_ACTIVE"
        elif st["station_code"] in ("LABS", "LABS_CUSTODY") and lab_probe["blocked"]:
            hold_detail = lab_probe["detail_combined"]
            hold_amt = lab_probe["hold_amount"]
            decision = "HOLD_ACTIVE"

        await db.execute(
            text(
                """
                INSERT INTO student_clearance_signoffs (
                    clearance_request_id, station_id, station_code, decision,
                    auto_detected_hold_detail, hold_amount,
                    decided_at
                )
                VALUES (
                    CAST(:rid AS uuid), CAST(:stid AS uuid), :scode, :dec,
                    :detail, :hamt,
                    CASE WHEN :auto_done THEN NOW() ELSE NULL END
                )
                """
            ),
            {
                "rid": req_id,
                "stid": st["id"],
                "scode": st["station_code"],
                "dec": decision,
                "detail": hold_detail,
                "hamt": hold_amt,
                "auto_done": decided_at_now,
            },
        )

    eval_res = await _evaluate_and_finalize_request(
        db,
        request_id=req_id,
        student_id=student["id"],
        clearance_type=payload.clearance_type,
        request_number=req_number,
        actor_user_id=user.user_id,
    )
    await db.commit()
    enriched = await _fetch_enriched_request(db, req_id)
    assert enriched is not None
    return {
        **enriched,
        "probes": {
            "finance": {**fin_probe, "hold_amount": float(fin_probe["hold_amount"])},
            "library": {**lib_probe, "hold_amount": float(lib_probe["hold_amount"])},
            "security": sec_probe,
            "transport_dorms": {**custody_probe, "hold_amount": float(custody_probe["hold_amount"])},
            "labs_custody": {**lab_probe, "hold_amount": float(lab_probe["hold_amount"])},
        },
        "automation": eval_res,
    }


@clearance_release_router.get("/requests/{request_id}")
async def get_clearance_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    enriched = await _fetch_enriched_request(db, str(request_id))
    if not enriched:
        raise HTTPException(status_code=404, detail="Clearance request not found.")
    return enriched


async def sync_open_clearance_holds_for_student(
    db: AsyncSession,
    student_id: str | UUID | None,
    *,
    actor_user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Re-evaluates live department holds on all open clearance requests for a student.

    Invoked automatically whenever tuition receipts, P13 library loans/fines,
    P13 transport/dorm settlements, or P15 lab equipment custody items are settled/returned.
    Does not call `db.commit()` so callers retain transaction atomicity.
    """
    if not student_id:
        return []
    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.student_clearance_requests') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return []

    sid_str = str(student_id)
    open_reqs = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.request_number, r.student_id::text AS student_id,
                       r.clearance_type, r.status, s.user_id::text AS student_user_id
                FROM student_clearance_requests r
                JOIN students s ON s.id = r.student_id
                WHERE r.student_id = CAST(:sid AS uuid)
                  AND r.status IN ('IN_PROGRESS', 'PENDING_STATIONS', 'ON_HOLD')
                ORDER BY r.created_at DESC
                """
            ),
            {"sid": sid_str},
        )
    ).mappings().all()
    if not open_reqs:
        return []

    student_user_id = open_reqs[0]["student_user_id"]
    fin_probe = await _probe_finance_balance(db, sid_str)
    lib_probe = await _probe_library_loans(db, sid_str, student_user_id)
    sec_probe = await _probe_security_passes(db, sid_str)
    custody_probe = await _probe_transport_dorm_custody(db, sid_str)
    lab_probe = await _probe_lab_equipment_custody(db, sid_str)

    results: list[dict[str, Any]] = []
    for req in open_reqs:
        await db.execute(
            text(
                """
                UPDATE student_clearance_requests
                SET finance_snapshot_due = :fin_due, updated_at = NOW()
                WHERE id = CAST(:rid AS uuid)
                """
            ),
            {"fin_due": fin_probe["hold_amount"], "rid": req["id"]},
        )
        signoffs = (
            await db.execute(
                text(
                    """
                    SELECT sg.id::text AS id, sg.station_code, sg.decision, st.auto_probe_type
                    FROM student_clearance_signoffs sg
                    JOIN clearance_workflow_stations st ON st.id = sg.station_id
                    WHERE sg.clearance_request_id = CAST(:rid AS uuid)
                    """
                ),
                {"rid": req["id"]},
            )
        ).mappings().all()

        for sg in signoffs:
            if sg["decision"] == "WAIVED_OVERRIDE":
                continue
            ptype = sg["auto_probe_type"]
            if ptype == "FINANCE_BALANCE":
                new_dec = "HOLD_ACTIVE" if fin_probe["blocked"] else "CLEARED"
                await db.execute(
                    text(
                        """
                        UPDATE student_clearance_signoffs
                        SET decision = :dec,
                            auto_detected_hold_detail = :det,
                            hold_amount = :hamt,
                            decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                            updated_at = NOW()
                        WHERE id = CAST(:sgid AS uuid)
                        """
                    ),
                    {
                        "dec": new_dec,
                        "is_cleared": new_dec == "CLEARED",
                        "det": fin_probe["detail_combined"],
                        "hamt": fin_probe["hold_amount"],
                        "sgid": sg["id"],
                    },
                )
            elif ptype == "LIBRARY_LOANS":
                new_dec = "HOLD_ACTIVE" if lib_probe["blocked"] else "CLEARED"
                await db.execute(
                    text(
                        """
                        UPDATE student_clearance_signoffs
                        SET decision = :dec,
                            auto_detected_hold_detail = :det,
                            hold_amount = :hamt,
                            decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                            updated_at = NOW()
                        WHERE id = CAST(:sgid AS uuid)
                        """
                    ),
                    {
                        "dec": new_dec,
                        "is_cleared": new_dec == "CLEARED",
                        "det": lib_probe["detail_combined"],
                        "hamt": lib_probe["hold_amount"],
                        "sgid": sg["id"],
                    },
                )
            elif ptype == "SECURITY_PASSES":
                new_dec = sg["decision"]
                if not sec_probe["has_active_credentials"] and sg["decision"] in ("PENDING", "HOLD_ACTIVE"):
                    new_dec = "CLEARED"
                await db.execute(
                    text(
                        """
                        UPDATE student_clearance_signoffs
                        SET decision = :dec,
                            auto_detected_hold_detail = :det,
                            decided_at = CASE WHEN :is_cleared AND decided_at IS NULL THEN NOW() ELSE decided_at END,
                            updated_at = NOW()
                        WHERE id = CAST(:sgid AS uuid)
                        """
                    ),
                    {
                        "dec": new_dec,
                        "is_cleared": new_dec == "CLEARED",
                        "det": sec_probe["detail_combined"],
                        "sgid": sg["id"],
                    },
                )
            elif sg["station_code"] == "TRANSPORT_DORMS":
                if custody_probe["blocked"]:
                    new_dec = "HOLD_ACTIVE"
                elif sg["decision"] == "HOLD_ACTIVE":
                    new_dec = "CLEARED"
                else:
                    new_dec = sg["decision"]
                await db.execute(
                    text(
                        """
                        UPDATE student_clearance_signoffs
                        SET decision = :dec,
                            auto_detected_hold_detail = :det,
                            hold_amount = :hamt,
                            decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                            updated_at = NOW()
                        WHERE id = CAST(:sgid AS uuid)
                        """
                    ),
                    {
                        "dec": new_dec,
                        "is_cleared": new_dec == "CLEARED",
                        "det": custody_probe["detail_combined"],
                        "hamt": custody_probe["hold_amount"],
                        "sgid": sg["id"],
                    },
                )
            elif sg["station_code"] in ("LABS", "LABS_CUSTODY"):
                if lab_probe["blocked"]:
                    new_dec = "HOLD_ACTIVE"
                elif sg["decision"] == "HOLD_ACTIVE":
                    new_dec = "CLEARED"
                else:
                    new_dec = sg["decision"]
                await db.execute(
                    text(
                        """
                        UPDATE student_clearance_signoffs
                        SET decision = :dec,
                            auto_detected_hold_detail = :det,
                            hold_amount = :hamt,
                            decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                            updated_at = NOW()
                        WHERE id = CAST(:sgid AS uuid)
                        """
                    ),
                    {
                        "dec": new_dec,
                        "is_cleared": new_dec == "CLEARED",
                        "det": lab_probe["detail_combined"],
                        "hamt": lab_probe["hold_amount"],
                        "sgid": sg["id"],
                    },
                )

        eval_res = await _evaluate_and_finalize_request(
            db,
            request_id=req["id"],
            student_id=req["student_id"],
            clearance_type=req["clearance_type"],
            request_number=req["request_number"],
            actor_user_id=actor_user_id,
        )
        results.append({"request_id": req["id"], "request_number": req["request_number"], **eval_res})

    return results


@clearance_release_router.post("/requests/{request_id}/reprobe")
async def reprobe_clearance_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clearance_signoff),
) -> dict[str, Any]:
    req = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.request_number, r.student_id::text AS student_id,
                       r.clearance_type, r.status, s.user_id::text AS student_user_id
                FROM student_clearance_requests r
                JOIN students s ON s.id = r.student_id
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(request_id)},
        )
    ).mappings().first()
    if not req:
        raise HTTPException(status_code=404, detail="Clearance request not found.")
    if req["status"] == "CANCELLED":
        raise HTTPException(status_code=409, detail="Cannot reprobe a cancelled clearance request.")

    fin_probe = await _probe_finance_balance(db, req["student_id"])
    lib_probe = await _probe_library_loans(db, req["student_id"], req["student_user_id"])
    sec_probe = await _probe_security_passes(db, req["student_id"])
    custody_probe = await _probe_transport_dorm_custody(db, req["student_id"])
    lab_probe = await _probe_lab_equipment_custody(db, req["student_id"])

    await db.execute(
        text(
            """
            UPDATE student_clearance_requests
            SET finance_snapshot_due = :fin_due, updated_at = NOW()
            WHERE id = CAST(:rid AS uuid)
            """
        ),
        {"fin_due": fin_probe["hold_amount"], "rid": req["id"]},
    )

    signoffs = (
        await db.execute(
            text(
                """
                SELECT sg.id::text AS id, sg.station_code, sg.decision, st.auto_probe_type
                FROM student_clearance_signoffs sg
                JOIN clearance_workflow_stations st ON st.id = sg.station_id
                WHERE sg.clearance_request_id = CAST(:rid AS uuid)
                """
            ),
            {"rid": req["id"]},
        )
    ).mappings().all()

    for sg in signoffs:
        if sg["decision"] == "WAIVED_OVERRIDE":
            continue
        ptype = sg["auto_probe_type"]
        if ptype == "FINANCE_BALANCE":
            new_dec = "HOLD_ACTIVE" if fin_probe["blocked"] else "CLEARED"
            await db.execute(
                text(
                    """
                    UPDATE student_clearance_signoffs
                    SET decision = :dec,
                        auto_detected_hold_detail = :det,
                        hold_amount = :hamt,
                        decided_at = CASE WHEN :is_cleared THEN NOW() ELSE NULL END,
                        updated_at = NOW()
                    WHERE id = CAST(:sgid AS uuid)
                    """
                ),
                {
                    "dec": new_dec,
                    "is_cleared": new_dec == "CLEARED",
                    "det": fin_probe["detail_combined"],
                    "hamt": fin_probe["hold_amount"],
                    "sgid": sg["id"],
                },
            )
        elif ptype == "LIBRARY_LOANS":
            new_dec = "HOLD_ACTIVE" if lib_probe["blocked"] else "CLEARED"
            await db.execute(
                text(
                    """
                    UPDATE student_clearance_signoffs
                    SET decision = :dec,
                        auto_detected_hold_detail = :det,
                        hold_amount = :hamt,
                        decided_at = CASE WHEN :is_cleared THEN NOW() ELSE NULL END,
                        updated_at = NOW()
                    WHERE id = CAST(:sgid AS uuid)
                    """
                ),
                {
                    "dec": new_dec,
                    "is_cleared": new_dec == "CLEARED",
                    "det": lib_probe["detail_combined"],
                    "hamt": lib_probe["hold_amount"],
                    "sgid": sg["id"],
                },
            )
        elif ptype == "SECURITY_PASSES":
            new_dec = sg["decision"]
            if not sec_probe["has_active_credentials"] and sg["decision"] == "PENDING":
                new_dec = "CLEARED"
            await db.execute(
                text(
                    """
                    UPDATE student_clearance_signoffs
                    SET decision = :dec,
                        auto_detected_hold_detail = :det,
                        decided_at = CASE WHEN :is_cleared AND decided_at IS NULL THEN NOW() ELSE decided_at END,
                        updated_at = NOW()
                    WHERE id = CAST(:sgid AS uuid)
                    """
                ),
                {
                    "dec": new_dec,
                    "is_cleared": new_dec == "CLEARED",
                    "det": sec_probe["detail_combined"],
                    "sgid": sg["id"],
                },
            )
        elif sg["station_code"] == "TRANSPORT_DORMS":
            if custody_probe["blocked"]:
                new_dec = "HOLD_ACTIVE"
            elif sg["decision"] == "HOLD_ACTIVE":
                new_dec = "CLEARED"
            else:
                new_dec = sg["decision"]
            await db.execute(
                text(
                    """
                    UPDATE student_clearance_signoffs
                    SET decision = :dec,
                        auto_detected_hold_detail = :det,
                        hold_amount = :hamt,
                        decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                        updated_at = NOW()
                    WHERE id = CAST(:sgid AS uuid)
                    """
                ),
                {
                    "dec": new_dec,
                    "is_cleared": new_dec == "CLEARED",
                    "det": custody_probe["detail_combined"],
                    "hamt": custody_probe["hold_amount"],
                    "sgid": sg["id"],
                },
            )
        elif sg["station_code"] in ("LABS", "LABS_CUSTODY"):
            if lab_probe["blocked"]:
                new_dec = "HOLD_ACTIVE"
            elif sg["decision"] == "HOLD_ACTIVE":
                new_dec = "CLEARED"
            else:
                new_dec = sg["decision"]
            await db.execute(
                text(
                    """
                    UPDATE student_clearance_signoffs
                    SET decision = :dec,
                        auto_detected_hold_detail = :det,
                        hold_amount = :hamt,
                        decided_at = CASE WHEN :is_cleared THEN COALESCE(decided_at, NOW()) ELSE NULL END,
                        updated_at = NOW()
                    WHERE id = CAST(:sgid AS uuid)
                    """
                ),
                {
                    "dec": new_dec,
                    "is_cleared": new_dec == "CLEARED",
                    "det": lab_probe["detail_combined"],
                    "hamt": lab_probe["hold_amount"],
                    "sgid": sg["id"],
                },
            )

    eval_res = await _evaluate_and_finalize_request(
        db,
        request_id=req["id"],
        student_id=req["student_id"],
        clearance_type=req["clearance_type"],
        request_number=req["request_number"],
        actor_user_id=user.user_id,
    )
    await db.commit()
    enriched = await _fetch_enriched_request(db, req["id"])
    assert enriched is not None
    return {
        **enriched,
        "probes": {
            "finance": {**fin_probe, "hold_amount": float(fin_probe["hold_amount"])},
            "library": {**lib_probe, "hold_amount": float(lib_probe["hold_amount"])},
            "security": sec_probe,
            "transport_dorms": {**custody_probe, "hold_amount": float(custody_probe["hold_amount"])},
            "labs_custody": {**lab_probe, "hold_amount": float(lab_probe["hold_amount"])},
        },
        "automation": eval_res,
    }


@clearance_release_router.post("/requests/{request_id}/cancel")
async def cancel_clearance_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_config),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE student_clearance_requests
                SET status = 'CANCELLED', updated_at = NOW()
                WHERE id = CAST(:rid AS uuid) AND status <> 'APPROVED_COMPLETED'
                RETURNING id::text AS id, status
                """
            ),
            {"rid": str(request_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(
            status_code=409,
            detail="Clearance request not found or already completed.",
        )
    await db.commit()
    return dict(row)


# ------------------------------------------------------------------
# 4. Department Sign-Off Desk & Hard Live Hold Guards
# ------------------------------------------------------------------
@clearance_release_router.get("/signoffs/queue")
async def get_department_signoff_queue(
    station_code: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    await ensure_clearance_stations_seeded(db, tenant.institution_type)
    conds: list[str] = ["r.status <> 'CANCELLED'"]
    params: dict[str, Any] = {}
    if station_code and station_code.upper() != "ALL":
        conds.append("sg.station_code = :scode")
        params["scode"] = station_code.upper()
    if decision and decision.upper() != "ALL":
        conds.append("sg.decision = :dec")
        params["dec"] = decision.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT sg.id::text AS id,
                       sg.clearance_request_id::text AS clearance_request_id,
                       r.request_number,
                       r.clearance_type,
                       r.status AS request_status,
                       r.student_id::text AS student_id,
                       s.admission_no,
                       s.full_name_ar AS student_name_ar,
                       s.full_name_en AS student_name_en,
                       sg.station_id::text AS station_id,
                       sg.station_code,
                       st.name_ar AS station_name_ar,
                       st.name_en AS station_name_en,
                       st.auto_probe_type,
                       st.required_role_code,
                       st.is_mandatory,
                       sg.decision,
                       sg.auto_detected_hold_detail,
                       sg.hold_amount::float AS hold_amount,
                       sg.officer_notes,
                       du.full_name_ar AS decided_by_name_ar,
                       du.full_name_en AS decided_by_name_en,
                       sg.decided_at,
                       sg.updated_at
                FROM student_clearance_signoffs sg
                JOIN student_clearance_requests r ON r.id = sg.clearance_request_id
                JOIN students s ON s.id = r.student_id
                JOIN clearance_workflow_stations st ON st.id = sg.station_id
                LEFT JOIN users du ON du.id = sg.decided_by_user_id
                WHERE {" AND ".join(conds)}
                ORDER BY
                    CASE sg.decision
                        WHEN 'HOLD_ACTIVE' THEN 1
                        WHEN 'PENDING' THEN 2
                        ELSE 3
                    END ASC,
                    r.created_at DESC,
                    st.sort_order ASC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "items": [
            {
                **dict(r),
                "clearance_type_ar": CLEARANCE_TYPE_LABELS.get(r["clearance_type"], ("", ""))[0],
                "clearance_type_en": CLEARANCE_TYPE_LABELS.get(r["clearance_type"], ("", ""))[1],
                "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in rows
        ]
    }


@clearance_release_router.post("/requests/{request_id}/stations/{station_code}/decide")
async def decide_clearance_station(
    request_id: UUID,
    station_code: str,
    payload: StationDecisionIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clearance_signoff),
) -> dict[str, Any]:
    clean_code = station_code.strip().upper()
    row = (
        await db.execute(
            text(
                """
                SELECT sg.id::text AS signoff_id, sg.station_code, sg.decision AS current_decision,
                       sg.hold_amount, sg.auto_detected_hold_detail,
                       st.auto_probe_type, st.name_ar AS station_name_ar, st.name_en AS station_name_en,
                       r.id::text AS request_id, r.request_number, r.student_id::text AS student_id,
                       r.clearance_type, r.status AS request_status,
                       s.user_id::text AS student_user_id
                FROM student_clearance_signoffs sg
                JOIN clearance_workflow_stations st ON st.id = sg.station_id
                JOIN student_clearance_requests r ON r.id = sg.clearance_request_id
                JOIN students s ON s.id = r.student_id
                WHERE sg.clearance_request_id = CAST(:rid AS uuid)
                  AND (
                      sg.station_code = :scode
                      OR (:scode = 'LABS' AND sg.station_code = 'LABS_CUSTODY')
                  )
                LIMIT 1
                """
            ),
            {"rid": str(request_id), "scode": clean_code},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(
            status_code=404,
            detail=f"Clearance station '{clean_code}' not found on request.",
        )
    if row["request_status"] == "CANCELLED":
        raise HTTPException(status_code=409, detail="Clearance request is cancelled.")

    notes_clean = (payload.officer_notes or "").strip()
    if payload.decision == "WAIVED_OVERRIDE":
        if not _can_waive_override(user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "OVERRIDE_FORBIDDEN",
                    "message_ar": "يتطلب الاستثناء الموثّق صلاحية الإدارة أو المدير المالي (clearance.override).",
                    "message_en": "Audited WAIVED_OVERRIDE requires SCHOOL_ADMIN / FINANCE_MANAGER ('clearance.override').",
                },
            )
        if len(notes_clean) < 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "WAIVER_REASON_REQUIRED",
                    "message_ar": "يجب إدخال سبب واضح وموثّق في ملاحظات المسؤول عند تطبيق استثناء (WAIVED_OVERRIDE).",
                    "message_en": "Mandatory audited reason (at least 5 characters) in officer_notes is required for WAIVED_OVERRIDE.",
                },
            )

    auto_detail = row["auto_detected_hold_detail"]
    hold_amt = (
        payload.hold_amount
        if payload.hold_amount is not None
        else Decimal(str(row["hold_amount"] or "0"))
    )

    # Hard Live Guard #1: FINANCE_BALANCE cannot be marked CLEARED while unpaid balance > 0
    if row["auto_probe_type"] == "FINANCE_BALANCE" or clean_code == "FINANCE_GL":
        fin_probe = await _probe_finance_balance(db, row["student_id"])
        auto_detail = fin_probe["detail_combined"]
        await db.execute(
            text(
                "UPDATE student_clearance_requests SET finance_snapshot_due = :due, updated_at = NOW() WHERE id = CAST(:rid AS uuid)"
            ),
            {"due": fin_probe["hold_amount"], "rid": row["request_id"]},
        )
        if payload.decision == "CLEARED" and fin_probe["blocked"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "FINANCE_HOLD_UNPAID",
                    "station_code": clean_code,
                    "outstanding_balance": float(fin_probe["hold_amount"]),
                    "unpaid_invoices_count": fin_probe["unpaid_invoices_count"],
                    "message_ar": f"لا يمكن إخلاء الذمة المالية: {fin_probe['detail_ar']} يجب السداد أو اعتماد استثناء مالي موثّق (WAIVED_OVERRIDE).",
                    "message_en": f"Cannot mark FINANCE_GL as CLEARED: {fin_probe['detail_en']} Settle invoices or record an audited WAIVED_OVERRIDE.",
                },
            )
        if payload.decision == "CLEARED":
            hold_amt = Decimal("0.00")
        elif payload.decision == "HOLD_ACTIVE" and payload.hold_amount is None:
            hold_amt = fin_probe["hold_amount"]

    # Hard Live Guard #2: LIBRARY_LOANS cannot be marked CLEARED while unreturned books or unpaid fines exist
    if row["auto_probe_type"] == "LIBRARY_LOANS" or clean_code == "LIBRARY":
        lib_probe = await _probe_library_loans(db, row["student_id"], row["student_user_id"])
        auto_detail = lib_probe["detail_combined"]
        if payload.decision == "CLEARED" and lib_probe["blocked"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LIBRARY_LOAN_UNRETURNED",
                    "station_code": clean_code,
                    "unreturned_loans_count": lib_probe["unreturned_loans_count"],
                    "unpaid_fines_amount": float(lib_probe["hold_amount"]),
                    "message_ar": f"لا يمكن إخلاء طرف المكتبة: {lib_probe['detail_ar']}",
                    "message_en": f"Cannot mark LIBRARY as CLEARED: {lib_probe['detail_en']}",
                },
            )
        if payload.decision == "CLEARED":
            hold_amt = Decimal("0.00")
        elif payload.decision == "HOLD_ACTIVE" and payload.hold_amount is None:
            hold_amt = lib_probe["hold_amount"]

    # Hard Live Guard #3: TRANSPORT_DORMS cannot be marked CLEARED while dorm keys are unreturned or dues unpaid
    if clean_code == "TRANSPORT_DORMS":
        custody_probe = await _probe_transport_dorm_custody(db, row["student_id"])
        auto_detail = custody_probe["detail_combined"]
        if payload.decision == "CLEARED" and custody_probe["blocked"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "DORM_OR_TRANSPORT_HOLD",
                    "station_code": clean_code,
                    "active_dorm_allocations": custody_probe["active_dorm_allocations"],
                    "unreturned_keys_count": custody_probe["unreturned_keys_count"],
                    "unpaid_amount": float(custody_probe["hold_amount"]),
                    "message_ar": f"لا يمكن إخلاء طرف السكن/النقل: {custody_probe['detail_ar']}",
                    "message_en": f"Cannot mark TRANSPORT_DORMS as CLEARED: {custody_probe['detail_en']}",
                },
            )
        if payload.decision == "CLEARED":
            hold_amt = Decimal("0.00")
        elif payload.decision == "HOLD_ACTIVE" and payload.hold_amount is None:
            hold_amt = custody_probe["hold_amount"]

    # Hard Live Guard #4 (Phase P15): LABS / LABS_CUSTODY cannot be marked CLEARED while lab equipment
    # is unreturned or has an unsettled damage fee in `asset_custody_assignments`.
    if clean_code in ("LABS", "LABS_CUSTODY"):
        lab_probe = await _probe_lab_equipment_custody(db, row["student_id"])
        auto_detail = lab_probe["detail_combined"]
        if payload.decision == "CLEARED" and lab_probe["blocked"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LAB_CUSTODY_UNRETURNED",
                    "station_code": clean_code,
                    "active_custody_count": lab_probe["active_custody_count"],
                    "unsettled_damage_count": lab_probe["unsettled_damage_count"],
                    "unpaid_damage_due": float(lab_probe["hold_amount"]),
                    "message_ar": f"لا يمكن إخلاء طرف المعامل: {lab_probe['detail_ar']}",
                    "message_en": f"Cannot mark {clean_code} as CLEARED: {lab_probe['detail_en']}",
                },
            )
        if payload.decision == "CLEARED":
            hold_amt = Decimal("0.00")
        elif payload.decision == "HOLD_ACTIVE" and payload.hold_amount is None:
            hold_amt = lab_probe["hold_amount"]

    if payload.decision == "CLEARED" and payload.hold_amount is None:
        hold_amt = Decimal("0.00")

    await db.execute(
        text(
            """
            UPDATE student_clearance_signoffs
            SET decision = :dec,
                auto_detected_hold_detail = :auto_det,
                hold_amount = :hamt,
                officer_notes = :notes,
                decided_by_user_id = CAST(:uid AS uuid),
                decided_at = CASE WHEN :is_pending THEN NULL ELSE NOW() END,
                updated_at = NOW()
            WHERE id = CAST(:sgid AS uuid)
            """
        ),
        {
            "dec": payload.decision,
            "is_pending": payload.decision == "PENDING",
            "auto_det": auto_detail,
            "hamt": hold_amt,
            "notes": notes_clean or None,
            "uid": user.user_id,
            "sgid": row["signoff_id"],
        },
    )

    eval_res = await _evaluate_and_finalize_request(
        db,
        request_id=row["request_id"],
        student_id=row["student_id"],
        clearance_type=row["clearance_type"],
        request_number=row["request_number"],
        actor_user_id=user.user_id,
    )
    await db.commit()

    enriched = await _fetch_enriched_request(db, row["request_id"])
    assert enriched is not None
    return {
        **enriched,
        "automation": eval_res,
    }


# ------------------------------------------------------------------
# 5. Hard Registrar Official Document Release Gate
# ------------------------------------------------------------------
@clearance_release_router.get("/documents")
async def list_official_released_documents(
    student_id: UUID | None = Query(default=None),
    document_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clearance_read),
) -> dict[str, Any]:
    conds: list[str] = ["1=1"]
    params: dict[str, Any] = {}
    if student_id:
        conds.append("d.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if document_type and document_type.upper() != "ALL":
        conds.append("d.document_type = :dtype")
        params["dtype"] = document_type.upper()
    if status_filter and status_filter.upper() != "ALL":
        conds.append("d.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT d.id::text AS id, d.certificate_serial, d.student_id::text AS student_id,
                       d.clearance_request_id::text AS clearance_request_id,
                       d.document_type, d.title_ar, d.title_en,
                       d.hmac_signature_hint, d.status, d.issued_by_user_id::text AS issued_by_user_id,
                       d.issued_at, d.revoked_reason, d.metadata_json,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       r.request_number, r.clearance_type, r.status AS clearance_status,
                       u.full_name_ar AS issued_by_name_ar, u.full_name_en AS issued_by_name_en
                FROM official_released_documents d
                JOIN students s ON s.id = d.student_id
                JOIN student_clearance_requests r ON r.id = d.clearance_request_id
                LEFT JOIN users u ON u.id = d.issued_by_user_id
                WHERE {" AND ".join(conds)}
                ORDER BY d.issued_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    items = []
    for r in rows:
        sig = sign_official_document_serial(
            tenant_slug=tenant.slug,
            certificate_serial=r["certificate_serial"],
            document_type=r["document_type"],
        )
        verify_url = build_official_document_verify_url(
            tenant=tenant,
            certificate_serial=r["certificate_serial"],
            sig=sig,
        )
        items.append(
            {
                **dict(r),
                "issued_at": r["issued_at"].isoformat() if r["issued_at"] else None,
                "verify_url": verify_url,
                "hmac_sig": sig,
            }
        )
    return {"items": items, "total": len(items)}


@clearance_release_router.post("/documents/issue", status_code=status.HTTP_201_CREATED)
async def issue_official_document(
    payload: OfficialDocumentIssueIn,
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_document_release),
) -> dict[str, Any]:
    student = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, full_name_ar, full_name_en
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    # Locate target clearance request (or latest non-cancelled request for this student)
    if payload.clearance_request_id:
        req_id = str(payload.clearance_request_id)
        enriched_req = await _fetch_enriched_request(db, req_id)
        if not enriched_req or enriched_req["student_id"] != student["id"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CLEARANCE_INCOMPLETE",
                    "blocking_stations": [],
                    "message_ar": "محجوب: طلب إخلاء الطرف المحدد غير موجود أو لا يخص هذا الطالب.",
                    "message_en": "Blocked: Specified clearance request not found for this student.",
                },
            )
    else:
        latest_req_id = (
            await db.execute(
                text(
                    """
                    SELECT id::text
                    FROM student_clearance_requests
                    WHERE student_id = CAST(:sid AS uuid)
                      AND status <> 'CANCELLED'
                    ORDER BY (status = 'APPROVED_COMPLETED') DESC, created_at DESC
                    LIMIT 1
                    """
                ),
                {"sid": student["id"]},
            )
        ).scalar_one_or_none()
        enriched_req = await _fetch_enriched_request(db, latest_req_id) if latest_req_id else None

    if not enriched_req:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CLEARANCE_INCOMPLETE",
                "clearance_request_id": None,
                "clearance_status": "MISSING",
                "blocking_stations": [
                    {
                        "station_code": "NO_CLEARANCE_REQUEST",
                        "name_ar": "لا يوجد طلب إخلاء طرف مفتوح ومكتمل للطالب",
                        "name_en": "No completed digital clearance request exists for this student",
                        "decision": "PENDING",
                        "hold_amount": 0.0,
                        "detail": "Create and complete a multi-department clearance request first.",
                    }
                ],
                "message_ar": "محجوب (CLEARANCE_INCOMPLETE): لا يمكن إصدار الوثيقة الرسمية لعدم وجود إخلاء طرف مكتمل ومعتمد للطالب.",
                "message_en": "Blocked (CLEARANCE_INCOMPLETE): Official document cannot be issued without an APPROVED_COMPLETED clearance request.",
            },
        )

    blocking_stations = [
        {
            "station_code": sg["station_code"],
            "name_ar": sg["station_name_ar"],
            "name_en": sg["station_name_en"],
            "decision": sg["decision"],
            "hold_amount": sg["hold_amount"],
            "detail": sg["auto_detected_hold_detail"] or sg["officer_notes"],
        }
        for sg in enriched_req["signoffs"]
        if sg["is_mandatory"] and sg["decision"] not in ("CLEARED", "WAIVED_OVERRIDE")
    ]

    if enriched_req["status"] != "APPROVED_COMPLETED" or blocking_stations:
        names_ar = "، ".join(b["name_ar"] for b in blocking_stations) or "جهات غير مستكملة"
        names_en = ", ".join(b["name_en"] for b in blocking_stations) or "incomplete departments"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CLEARANCE_INCOMPLETE",
                "clearance_request_id": enriched_req["id"],
                "request_number": enriched_req["request_number"],
                "clearance_status": enriched_req["status"],
                "blocking_stations": blocking_stations,
                "message_ar": f"محجوب (CLEARANCE_INCOMPLETE): لا يمكن إصدار الوثيقة الرسمية قبل استكمال إخلاء الطرف من: {names_ar}.",
                "message_en": f"Blocked (CLEARANCE_INCOMPLETE): Official document release is locked pending clearance from: {names_en}.",
            },
        )

    def_ar, def_en, short_code = DOCUMENT_TYPE_DEFAULTS[payload.document_type]
    title_ar = (payload.title_ar or "").strip() or def_ar
    title_en = (payload.title_en or "").strip() or def_en

    serial = (
        f"DOC-{short_code}-{datetime.now(timezone.utc).year}-"
        f"{secrets.token_hex(4).upper()}"
    )
    sig = sign_official_document_serial(
        tenant_slug=tenant.slug,
        certificate_serial=serial,
        document_type=payload.document_type,
    )
    verify_url = build_official_document_verify_url(
        tenant=tenant,
        certificate_serial=serial,
        sig=sig,
    )

    meta = {
        "clearance_request_number": enriched_req["request_number"],
        "clearance_type": enriched_req["clearance_type"],
        "target_destination": enriched_req.get("target_destination"),
        "notes": (payload.notes or "").strip() or None,
        "academic_summary": payload.academic_summary or {},
        "verify_url": verify_url,
    }

    doc_row = (
        await db.execute(
            text(
                """
                INSERT INTO official_released_documents (
                    certificate_serial, student_id, clearance_request_id,
                    document_type, title_ar, title_en, hmac_signature_hint,
                    status, issued_by_user_id, issued_at, metadata_json
                )
                VALUES (
                    :serial, CAST(:sid AS uuid), CAST(:rid AS uuid),
                    :dtype, :tar, :ten, :hint,
                    'VALID', CAST(:uid AS uuid), NOW(), CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id, certificate_serial, student_id::text AS student_id,
                          clearance_request_id::text AS clearance_request_id,
                          document_type, title_ar, title_en, hmac_signature_hint,
                          status, issued_by_user_id::text AS issued_by_user_id,
                          issued_at, revoked_reason, metadata_json
                """
            ),
            {
                "serial": serial,
                "sid": student["id"],
                "rid": enriched_req["id"],
                "dtype": payload.document_type,
                "tar": title_ar,
                "ten": title_en,
                "hint": sig[:16],
                "uid": user.user_id,
                "meta": json.dumps(meta, ensure_ascii=False),
            },
        )
    ).mappings().one()
    await db.commit()

    return {
        **dict(doc_row),
        "issued_at": doc_row["issued_at"].isoformat() if doc_row["issued_at"] else None,
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
        "admission_no": student["admission_no"],
        "request_number": enriched_req["request_number"],
        "hmac_sig": sig,
        "verify_url": verify_url,
    }


@clearance_release_router.post("/documents/{doc_id}/revoke")
async def revoke_official_document(
    doc_id: UUID,
    payload: OfficialDocumentRevokeIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_document_release),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE official_released_documents
                SET status = 'REVOKED',
                    revoked_reason = :reason,
                    updated_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING id::text AS id, certificate_serial, status, revoked_reason, updated_at
                """
            ),
            {"did": str(doc_id), "reason": payload.revoked_reason.strip()},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Official document not found.")
    await db.commit()
    return {
        **dict(row),
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


# ------------------------------------------------------------------
# 6. Royal-Stamped WeasyPrint RTL/LTR PDFs with Tamper-Evident QR
# ------------------------------------------------------------------
@clearance_release_router.get("/requests/{request_id}/clearance-form.pdf")
async def download_clearance_form_pdf(
    request_id: UUID,
    locale: str = Query(default="ar"),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clearance_read),
) -> Response:
    enriched = await _fetch_enriched_request(db, str(request_id))
    if not enriched:
        raise HTTPException(status_code=404, detail="Clearance request not found.")

    is_ar = (locale or "ar").lower().startswith("ar")
    decision_labels = {
        "CLEARED": ("مُخلى ومعتمد", "CLEARED"),
        "WAIVED_OVERRIDE": ("استثناء موثّق", "WAIVED OVERRIDE"),
        "HOLD_ACTIVE": ("محجوب بذمة / عهدة", "HOLD ACTIVE"),
        "PENDING": ("بانتظار التوقيع", "PENDING"),
    }
    status_labels = {
        "APPROVED_COMPLETED": ("مكتمل ومعتمد للإصدار", "APPROVED & COMPLETED"),
        "ON_HOLD": ("موقوف لوجود ذمم / عهد", "ON HOLD"),
        "PENDING_STATIONS": ("قيد استكمال التواقيع", "PENDING STATIONS"),
        "CANCELLED": ("ملغى", "CANCELLED"),
    }

    st_ar, st_en = status_labels.get(enriched["status"], (enriched["status"], enriched["status"]))
    key_values = [
        (
            "اسم الطالب" if is_ar else "Student Name",
            enriched["student_name_ar"] if is_ar else enriched["student_name_en"],
        ),
        ("الرقم الأكاديمي / القيد" if is_ar else "Admission / Student No", enriched["admission_no"]),
        (
            "نوع إخلاء الطرف" if is_ar else "Clearance Type",
            enriched["clearance_type_ar"] if is_ar else enriched["clearance_type_en"],
        ),
        ("الحالة العامة" if is_ar else "Overall Status", st_ar if is_ar else st_en),
        (
            "الذمة المالية وقت الفحص" if is_ar else "Finance Snapshot Due",
            f"{enriched['finance_snapshot_due']:,.2f} {tenant.currency_code}",
        ),
        (
            "حالة البطاقات الأمنية" if is_ar else "Campus Security Passes",
            (
                "تم إلغاء البطاقات آلياً" if is_ar else "Auto-Revoked on Completion"
            )
            if enriched["security_passes_revoked"]
            else ("نشطة / قيد المراجعة" if is_ar else "Active / Pending"),
        ),
    ]
    if enriched.get("target_destination"):
        key_values.append(
            ("الجهة المحوّل إليها" if is_ar else "Target Destination", enriched["target_destination"])
        )

    columns = (
        ["#", "الجهة / القسم", "القرار", "المبلغ / العهدة", "ملاحظات المسؤول والتدقيق", "الموقّع والتاريخ"]
        if is_ar
        else ["#", "Department / Station", "Decision", "Hold Amount", "Audit / Officer Notes", "Signed By & Date"]
    )
    rows = []
    for idx, sg in enumerate(enriched["signoffs"], start=1):
        d_ar, d_en = decision_labels.get(sg["decision"], (sg["decision"], sg["decision"]))
        actor = (
            (sg.get("decided_by_name_ar") if is_ar else sg.get("decided_by_name_en"))
            or ("تحقق آلي" if is_ar else "Auto-Probe")
        )
        ts = (sg.get("decided_at") or "")[:16].replace("T", " ")
        note_bits = [b for b in [sg.get("officer_notes"), sg.get("auto_detected_hold_detail")] if b]
        rows.append(
            [
                str(idx),
                sg["station_name_ar"] if is_ar else sg["station_name_en"],
                d_ar if is_ar else d_en,
                f"{sg['hold_amount']:,.2f}" if sg["hold_amount"] else "0.00",
                " — ".join(note_bits)[:180] if note_bits else "—",
                f"{actor} ({ts})" if ts else "—",
            ]
        )

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="CLEARANCE_FORM",
        title_en="Official Multi-Department Clearance Form",
        title_ar="استمارة إخلاء الطرف الإلكتروني المعتمدة",
        subtitle_en=f"Request No: {enriched['request_number']}",
        subtitle_ar=f"رقم الطلب: {enriched['request_number']}",
        issued_to=enriched["student_name_ar"] if is_ar else enriched["student_name_en"],
        document_no=enriched["request_number"],
        entity_id=enriched["id"],
        locale=locale,
        key_values=key_values,
        table_columns=columns,
        table_rows=rows,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="clearance-{enriched["request_number"]}.pdf"'
        },
    )


@clearance_release_router.get("/documents/{doc_id}/official.pdf")
async def download_official_released_document_pdf(
    doc_id: UUID,
    locale: str = Query(default="ar"),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clearance_read),
) -> Response:
    doc = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.certificate_serial, d.student_id::text AS student_id,
                       d.clearance_request_id::text AS clearance_request_id,
                       d.document_type, d.title_ar, d.title_en, d.status,
                       d.issued_at, d.revoked_reason, d.metadata_json,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       r.request_number, r.clearance_type, r.status AS clearance_status,
                       r.completed_at, r.target_destination
                FROM official_released_documents d
                JOIN students s ON s.id = d.student_id
                JOIN student_clearance_requests r ON r.id = d.clearance_request_id
                WHERE d.id = CAST(:did AS uuid)
                LIMIT 1
                """
            ),
            {"did": str(doc_id)},
        )
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Official released document not found.")

    if doc["clearance_status"] != "APPROVED_COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CLEARANCE_INCOMPLETE",
                "message_ar": "محجوب: إخلاء الطرف المرتبط بهذه الوثيقة غير مكتمل.",
                "message_en": "Blocked: Linked clearance request is not APPROVED_COMPLETED.",
            },
        )

    is_ar = (locale or "ar").lower().startswith("ar")
    sig = sign_official_document_serial(
        tenant_slug=tenant.slug,
        certificate_serial=doc["certificate_serial"],
        document_type=doc["document_type"],
    )
    verify_url = build_official_document_verify_url(
        tenant=tenant,
        certificate_serial=doc["certificate_serial"],
        sig=sig,
    )
    qr_uri = generate_qr_data_uri(verify_url, box_size=4, border=1)

    esc = html.escape
    meta = dict(doc["metadata_json"] or {})
    academic_summary = meta.get("academic_summary") or {}

    revoked_banner = ""
    if doc["status"] == "REVOKED":
        revoked_banner = (
            '<div style="border:2px solid #be123c;background:#fff1f2;color:#9f1239;'
            'padding:10px 14px;border-radius:8px;margin-bottom:14px;font-weight:700;">'
            + (
                f"⛔ هذه الوثيقة ملغاة رسمياً — السبب: {esc(str(doc['revoked_reason'] or ''))}"
                if is_ar
                else f"⛔ THIS DOCUMENT HAS BEEN OFFICIALLY REVOKED — Reason: {esc(str(doc['revoked_reason'] or ''))}"
            )
            + "</div>"
        )

    summary_rows_html = ""
    if isinstance(academic_summary, dict) and academic_summary:
        pairs = "".join(
            f"<tr><td style='padding:6px 10px;border:1px solid #e2e8f0;background:#f8fafc;font-weight:700;'>{esc(str(k))}</td>"
            f"<td style='padding:6px 10px;border:1px solid #e2e8f0;'>{esc(str(v))}</td></tr>"
            for k, v in academic_summary.items()
        )
        summary_rows_html = f"<table style='width:100%;border-collapse:collapse;margin:12px 0;font-size:11px;'>{pairs}</table>"

    cert_statement = (
        f"تشهد الإدارة والقبول والتسجيل بأن الطالب/المتدرب <strong>{esc(doc['student_name_ar'])}</strong> "
        f"(رقم القيد: <span dir='ltr'>{esc(doc['admission_no'])}</span>) قد استكمل كافة متطلبات إخلاء الطرف "
        f"المعتمدة برقم <strong>{esc(doc['request_number'])}</strong> دون أي ذمم مالية أو عهد متبقية، "
        f"وبناءً عليه أُصدرت له هذه الوثيقة الرسمية الموثّقة برمز التحقق الرقمي المشفّر (HMAC-SHA256)."
        if is_ar
        else f"The Office of the Registrar hereby certifies that <strong>{esc(doc['student_name_en'])}</strong> "
        f"(ID: {esc(doc['admission_no'])}) has duly completed all mandatory multi-department clearance "
        f"requirements under Clearance Ref <strong>{esc(doc['request_number'])}</strong> with zero "
        f"outstanding financial or custody holds. This tamper-evident official document is sealed with "
        f"an HMAC-SHA256 cryptographic QR signature."
    )

    body_html = (
        f"{revoked_banner}"
        '<div style="border:2px double #312e81;border-radius:12px;padding:16px 18px;background:#fafaff;margin-bottom:12px;">'
        f'<p style="font-size:12.5px;line-height:1.85;color:#0f172a;margin:0 0 10px 0;">{cert_statement}</p>'
        f"{summary_rows_html}"
        '<table role="presentation" style="width:100%;border-collapse:collapse;border-top:1px solid #cbd5e1;margin-top:10px;"><tr>'
        f'<td style="width:96px;padding-top:10px;vertical-align:middle;"><img src="{qr_uri}" alt="HMAC Verification QR" style="width:86px;height:86px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;padding:3px;display:block;" /></td>'
        '<td style="padding-top:10px;padding-inline:12px;vertical-align:middle;font-size:10px;color:#334155;line-height:1.55;">'
        f'<div style="font-weight:800;color:#1e1b4b;font-size:11px;">{"التحقق الفوري من أصالة الوثيقة (HMAC-SHA256)" if is_ar else "Tamper-Evident Cryptographic QR Verification"}</div>'
        f'<div><bdi dir="ltr" style="unicode-bidi:isolate;"><strong>Serial:</strong> {esc(doc["certificate_serial"])}</bdi></div>'
        f'<div><bdi dir="ltr" style="unicode-bidi:isolate;"><strong>HMAC-SHA256 Hint:</strong> {esc(sig[:16].upper())}</bdi></div>'
        f'<div style="word-break:break-all;color:#4338ca;"><bdi dir="ltr" style="unicode-bidi:isolate;">{esc(verify_url)}</bdi></div>'
        "</td></tr></table></div>"
    )

    key_values = [
        ("الرقم التسلسلي للوثيقة" if is_ar else "Certificate Serial", doc["certificate_serial"]),
        ("مرجع إخلاء الطرف" if is_ar else "Clearance Ref", doc["request_number"]),
        ("الطالب / المستفيد" if is_ar else "Recipient", doc["student_name_ar"] if is_ar else doc["student_name_en"]),
        ("رقم القيد" if is_ar else "Student ID", doc["admission_no"]),
        (
            "تاريخ الإصدار" if is_ar else "Issued Date",
            doc["issued_at"].strftime("%Y-%m-%d %H:%M UTC") if doc["issued_at"] else "",
        ),
        ("حالة الوثيقة" if is_ar else "Document Status", "سارية ومعتمدة" if (is_ar and doc["status"] == "VALID") else doc["status"]),
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type=doc["document_type"],
        title_en=doc["title_en"],
        title_ar=doc["title_ar"],
        subtitle_en=f"Official Sealed Document — Serial {doc['certificate_serial']}",
        subtitle_ar=f"وثيقة رسمية مختومة وموثّقة — رقم تسلسلي {doc['certificate_serial']}",
        issued_to=doc["student_name_ar"] if is_ar else doc["student_name_en"],
        document_no=doc["certificate_serial"],
        entity_id=doc["id"],
        locale=locale,
        key_values=key_values,
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=False,
        record_verification=False,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="official-{doc["certificate_serial"]}.pdf"'
        },
    )


# ------------------------------------------------------------------
# 7. Public Zero-Auth Tamper-Evident QR Verification Endpoint
# ------------------------------------------------------------------
async def _load_tenant_context_by_slug(slug: str) -> TenantContext | None:
    clean_slug = (slug or "").strip().lower()
    if not _SLUG_RE.match(clean_slug):
        return None
    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, institution_type, institution_sector,
                           status, db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           default_locale, currency_code, enabled_modules,
                           COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants
                    WHERE slug = :slug AND status = 'ACTIVE'
                    LIMIT 1
                    """
                ),
                {"slug": clean_slug},
            )
        ).mappings().first()
    if not row:
        return None
    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    db_uri = (
        f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
        f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
    )
    return TenantContext(
        tenant_id=row["id"],
        slug=row["slug"],
        custom_domain=row["custom_domain"],
        institution_type=row["institution_type"],
        institution_sector=row["institution_sector"],
        status=row["status"],
        db_uri=db_uri,
        db_ssl_mode=row["db_ssl_mode"],
        default_locale=row["default_locale"],
        currency_code=row["currency_code"],
        enabled_modules=row["enabled_modules"] or {},
        branding_config=row["branding_config"] or {},
        hide_platform_branding=bool(row["hide_platform_branding"]),
        workspace_policy_json=row["workspace_policy_json"] or {},
    )


@public_verify_document_router.get("/verify-document")
async def public_verify_official_document(
    request: Request,
    serial: str = Query(min_length=4, max_length=96),
    sig: str = Query(min_length=8, max_length=128),
    tenant_slug: str | None = Query(default=None),
    tenant: str | None = Query(default=None),
) -> dict[str, Any]:
    """Public read-only cryptographic QR verification endpoint (zero PII or DB schema leakage)."""
    resolved_slug = (tenant_slug or tenant or "").strip().lower()
    tenant_ctx: TenantContext | None = None
    if resolved_slug:
        tenant_ctx = await _load_tenant_context_by_slug(resolved_slug)
    else:
        try:
            tenant_ctx = await resolve_tenant(request)
        except HTTPException:
            tenant_ctx = None

    if tenant_ctx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "INVALID_OR_UNKNOWN_TENANT",
                "valid": False,
                "message_ar": "لم يتم العثور على المؤسسة التعليمية المرتبطة برابط التحقق.",
                "message_en": "Issuing institution could not be resolved.",
            },
        )

    clean_serial = serial.strip().upper()
    sm = get_tenant_sessionmaker(tenant_ctx)
    async with sm() as db:
        row = (
            await db.execute(
                text(
                    """
                    SELECT d.certificate_serial, d.document_type, d.title_ar, d.title_en,
                           d.status, d.issued_at, d.revoked_reason,
                           s.full_name_ar AS holder_name_ar,
                           s.full_name_en AS holder_name_en
                    FROM official_released_documents d
                    JOIN students s ON s.id = d.student_id
                    WHERE d.certificate_serial = :serial
                    LIMIT 1
                    """
                ),
                {"serial": clean_serial},
            )
        ).mappings().first()

        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "DOCUMENT_NOT_FOUND",
                    "valid": False,
                    "message_ar": "الوثيقة غير مسجلة في السجل الرسمي للمؤسسة.",
                    "message_en": "Document serial was not found in the official registry.",
                },
            )

        if not verify_official_document_signature(
            tenant_slug=tenant_ctx.slug,
            certificate_serial=row["certificate_serial"],
            document_type=row["document_type"],
            sig=sig,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "INVALID_SIGNATURE",
                    "valid": False,
                    "message_ar": "توقيع التحقق الرقمي غير صالح أو تم التلاعب بالوثيقة.",
                    "message_en": "Invalid cryptographic HMAC signature; document authenticity could not be verified.",
                },
            )

        brand = (
            await db.execute(
                text(
                    """
                    SELECT brand_name_ar, brand_name_en, logo_light_url
                    FROM school_branding_settings
                    WHERE campus_id IS NULL
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    is_valid = row["status"] == "VALID"
    inst_name_ar = (brand["brand_name_ar"] if brand else None) or tenant_ctx.slug
    inst_name_en = (brand["brand_name_en"] if brand else None) or tenant_ctx.slug
    raw_logo = (brand["logo_light_url"] if brand else None) or (tenant_ctx.branding_config or {}).get("logo_light_url")
    inst_logo_url = (
        str(raw_logo)
        if raw_logo and not str(raw_logo).endswith(("/default-school-logo.svg", "/logo-light.svg"))
        else "/brand/eduerp-logo.png"
    )

    return {
        "valid": is_valid,
        "status": row["status"],
        "certificate_serial": row["certificate_serial"],
        "document_type": row["document_type"],
        "title_ar": row["title_ar"],
        "title_en": row["title_en"],
        "holder_name_ar": row["holder_name_ar"],
        "holder_name_en": row["holder_name_en"],
        "institution_name_ar": inst_name_ar,
        "institution_name_en": inst_name_en,
        "institution_logo_url": inst_logo_url,
        "logo_light_url": inst_logo_url,
        "institution_type": normalize_institution_type(tenant_ctx.institution_type or "K12_SCHOOL"),
        "tenant_slug": tenant_ctx.slug,
        "issued_at": row["issued_at"].isoformat() if row["issued_at"] else None,
        "revoked_reason": row["revoked_reason"] if not is_valid else None,
    }
