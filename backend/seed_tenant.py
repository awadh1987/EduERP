from __future__ import annotations

import asyncio
from datetime import date
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.grade_matrix import (
    get_institution_starter_framework,
    get_institution_starter_programs,
    get_institution_starter_sections,
    get_institution_starter_terms,
)
from app.core.sector_rules import (
    get_sector_coa_accounts,
    get_sector_institution_policy,
    normalize_institution_type,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_TENANT_SLUG_SAFE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")

_FALLBACK_SCHOOL_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40" fill="none">
  <rect width="40" height="40" rx="10" fill="url(#g)"/>
  <path d="M20 9L8 15l12 6 12-6-12-6zm-8 9.2v6.3c0 2.5 3.6 4.5 8 4.5s8-2 8-4.5v-6.3l-8 4-8-4z" fill="#fff"/>
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="40" y2="40" gradientUnits="userSpaceOnUse">
      <stop stop-color="#1E3A8A"/>
      <stop offset="1" stop-color="#0D9488"/>
    </linearGradient>
  </defs>
</svg>
"""


def _resolve_media_root(media_root: Path | None = None) -> Path:
    if media_root is not None:
        return Path(media_root)
    env_root = (os.getenv("MEDIA_ROOT") or "").strip()
    if env_root:
        return Path(env_root)
    repo_media = _REPO_ROOT / "media"
    if repo_media.exists():
        return repo_media
    return Path("/app/media")


def _first_existing_path(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def seed_tenant_media_assets(
    tenant_slug: str,
    *,
    institution_sector: str = "PRIVATE",
    media_root: Path | None = None,
    media_base_url: str | None = None,
) -> dict[str, Any]:
    """Seeds real default logo, favicon, and panoramic landing images for a tenant under MEDIA_ROOT.

    Files are strictly confined to `{MEDIA_ROOT}/{slug}/branding/` and `{MEDIA_ROOT}/{slug}/landing/`.
    Existing non-empty customized files are never overwritten.
    """
    slug = (tenant_slug or "").strip().lower()
    if not _TENANT_SLUG_SAFE_RE.fullmatch(slug) or slug == "platform":
        raise ValueError(f"Invalid tenant_slug for media seeding: {tenant_slug!r}")

    root = _resolve_media_root(media_root)
    base_url = (media_base_url or os.getenv("MEDIA_BASE_URL", "/media")).rstrip("/")

    branding_dir = (root / slug / "branding").resolve()
    landing_dir = (root / slug / "landing").resolve()
    root_resolved = root.resolve()
    branding_dir.mkdir(parents=True, exist_ok=True)
    landing_dir.mkdir(parents=True, exist_ok=True)
    if not branding_dir.is_relative_to(root_resolved) or not landing_dir.is_relative_to(root_resolved):
        raise ValueError("Seeded tenant media directories escaped MEDIA_ROOT boundary.")

    logo_source = _first_existing_path(
        [
            _REPO_ROOT / "frontend" / "public" / "assets" / "default-school-logo.svg",
            root / "platform" / "branding" / "logo-light.svg",
        ]
    )
    for filename in ("default-school-logo.svg", "default-favicon.svg"):
        dest = branding_dir / filename
        if not dest.exists() or dest.stat().st_size == 0:
            if logo_source is not None:
                shutil.copyfile(logo_source, dest)
            else:
                dest.write_text(_FALLBACK_SCHOOL_LOGO_SVG, encoding="utf-8")

    # Seed raster icons (.ico, 32x32 .png, 180x180 apple-touch-icon.png) for browsers & chat scrapers
    raster_icon_templates: dict[str, list[Path]] = {
        "favicon.ico": [
            _REPO_ROOT / "frontend" / "public" / "assets" / "favicon.ico",
            root / "platform" / "branding" / "favicon.ico",
            _REPO_ROOT / "frontend" / "public" / "favicon.ico",
        ],
        "favicon-32x32.png": [
            _REPO_ROOT / "frontend" / "public" / "assets" / "favicon-32x32.png",
            root / "platform" / "branding" / "favicon-32x32.png",
        ],
        "apple-touch-icon.png": [
            _REPO_ROOT / "frontend" / "public" / "assets" / "apple-touch-icon.png",
            root / "platform" / "branding" / "apple-touch-icon.png",
        ],
    }
    for filename, candidates in raster_icon_templates.items():
        dest = branding_dir / filename
        if not dest.exists() or dest.stat().st_size == 0:
            src = _first_existing_path(candidates)
            if src is not None:
                shutil.copyfile(src, dest)

    src_images = _REPO_ROOT / "src" / "assets" / "images"
    platform_landing = root / "platform" / "landing"

    slide_templates: dict[str, list[Path]] = {
        "campus-panorama.jpg": [
            src_images / "school_campus_hero_1798129782778.jpg",
            platform_landing / "platform-campus-edge-panorama.jpg",
            platform_landing / "platform-multitenant-panorama.jpg",
        ],
        "stem-lab.jpg": [
            src_images / "stem_lab_program_1798129785223.jpg",
            platform_landing / "platform-ai-copilot-panorama.jpg",
        ],
        "science-labs.jpg": [
            src_images / "stem_lab_program_1798129785223.jpg",
            platform_landing / "platform-ai-copilot-panorama.jpg",
        ],
        "admissions-welcome.jpg": [
            src_images / "platform_online_learning_panorama_1798329587372.jpg",
            platform_landing / "platform-online-learning-panorama.jpg",
        ],
        "library-hall.jpg": [
            src_images / "school_library_hall_1798129786036.jpg",
            platform_landing / "platform-multitenant-panorama.jpg",
        ],
    }

    target_slides = (
        ("campus-panorama.jpg", "science-labs.jpg", "library-hall.jpg")
        if (institution_sector or "").upper() == "PUBLIC"
        else ("campus-panorama.jpg", "stem-lab.jpg", "admissions-welcome.jpg", "library-hall.jpg")
    )

    seeded_slides: list[str] = []
    for filename in target_slides:
        dest = landing_dir / filename
        if not dest.exists() or dest.stat().st_size == 0:
            src = _first_existing_path(slide_templates[filename])
            if src is not None:
                shutil.copyfile(src, dest)
        if dest.exists() and dest.stat().st_size > 0:
            seeded_slides.append(f"{base_url}/{slug}/landing/{filename}")

    # Seed optimized 1200x630 (<300KB) Open Graph / WhatsApp preview JPEG
    og_dest = branding_dir / "og-image.jpg"
    if not og_dest.exists() or og_dest.stat().st_size == 0:
        og_src = _first_existing_path(
            [
                _REPO_ROOT / "frontend" / "public" / "assets" / "og-school-default.jpg",
                root / "platform" / "branding" / "og-image.jpg",
            ]
        )
        if og_src is not None:
            shutil.copyfile(og_src, og_dest)
        else:
            hero_src = landing_dir / "campus-panorama.jpg"
            if hero_src.is_file() and hero_src.stat().st_size > 0:
                try:
                    from PIL import Image, ImageOps

                    with Image.open(hero_src) as im:
                        fitted = ImageOps.fit(
                            im.convert("RGB"),
                            (1200, 630),
                            method=Image.Resampling.LANCZOS,
                            centering=(0.5, 0.45),
                        )
                        fitted.save(
                            og_dest,
                            format="JPEG",
                            quality=82,
                            optimize=True,
                            progressive=True,
                        )
                except Exception:
                    shutil.copyfile(hero_src, og_dest)

    return {
        "logo_light_url": f"{base_url}/{slug}/branding/default-school-logo.svg",
        "favicon_url": f"{base_url}/{slug}/branding/default-favicon.svg",
        "favicon_ico_url": f"{base_url}/{slug}/branding/favicon.ico",
        "favicon_png_url": f"{base_url}/{slug}/branding/favicon-32x32.png",
        "apple_touch_icon_url": f"{base_url}/{slug}/branding/apple-touch-icon.png",
        "og_image_url": f"{base_url}/{slug}/branding/og-image.jpg",
        "landing_urls": seeded_slides,
    }


def build_default_tenant_branding_config(
    *,
    name_en: str,
    name_ar: str,
    tenant_slug: str | None = None,
    hide_platform_branding: bool = False,
    media_base_url: str | None = None,
) -> dict[str, Any]:
    """Returns canonical initial branding payload synced across tenant DB and Control Plane."""
    base_url = (media_base_url or os.getenv("MEDIA_BASE_URL", "/media")).rstrip("/")
    slug = (tenant_slug or "").strip().lower()
    if slug and _TENANT_SLUG_SAFE_RE.fullmatch(slug) and slug != "platform":
        logo_url = f"{base_url}/{slug}/branding/default-school-logo.svg"
        favicon_url = f"{base_url}/{slug}/branding/default-favicon.svg"
        apple_touch_icon_url = f"{base_url}/{slug}/branding/apple-touch-icon.png"
        og_image_url = f"{base_url}/{slug}/branding/og-image.jpg"
    else:
        logo_url = "/assets/default-school-logo.svg"
        favicon_url = "/assets/default-school-logo.svg"
        apple_touch_icon_url = "/assets/apple-touch-icon.png"
        og_image_url = "/assets/og-school-default.jpg"

    return {
        "brand_name_en": name_en,
        "brand_name_ar": name_ar,
        "logo_light_url": logo_url,
        "favicon_url": favicon_url,
        "apple_touch_icon_url": apple_touch_icon_url,
        "og_image_url": og_image_url,
        "primary_color": "#1E3A8A",
        "secondary_color": "#0D9488",
        "accent_color": "#D97706",
        "hide_platform_branding": bool(hide_platform_branding),
    }

BILINGUAL_CHART_OF_ACCOUNTS = [
    ("1000", "Assets", "الأصول", "ASSET", None),
    ("1101", "Main Cash Box", "الصندوق الرئيسي", "ASSET", "1000"),
    ("1102", "Bank Current Accounts", "الحسابات البنكية الجارية", "ASSET", "1000"),
    ("1103", "Online Payment Gateway Clearing", "تسوية بوابات الدفع الإلكتروني", "ASSET", "1000"),
    ("1104", "Petty Cash Imprest Funds", "الصندوق النثري والعُهد النثرية", "ASSET", "1000"),
    ("1105", "Cheques Under Collection (PDC Receivable)", "شيكات تحت التحصيل", "ASSET", "1000"),
    ("1150", "Custodian / Collector Clearing", "عُهد المحصلين والوسطاء", "ASSET", "1000"),
    ("1200", "Student Tuition Receivable", "ذمم الرسوم الدراسية للطلاب", "ASSET", "1000"),
    ("1210", "Ministry Grants Receivable", "ذمم المنح والمخصصات الحكومية", "ASSET", "1000"),
    ("1300", "Books & Uniforms Inventory", "مخزون الكتب والزي المدرسي", "ASSET", "1000"),
    ("1500", "Fixed Assets - IT & Equipment", "أصول ثابتة — أجهزة ومعدات", "ASSET", "1000"),
    ("1590", "Accumulated Depreciation - Fixed Assets", "مجمع إهلاك الأصول الثابتة", "ASSET", "1000"),
    ("2000", "Liabilities", "الخصوم والالتزامات", "LIABILITY", None),
    ("2010", "Accounts Payable - Vendors", "الذمم الدائنة للموردين", "LIABILITY", "2000"),
    ("2020", "Post-Dated Cheques Payable", "شيكات مؤجلة الدفع", "LIABILITY", "2000"),
    ("2100", "Unearned Tuition Revenue", "إيرادات رسوم دراسية مقدمة", "LIABILITY", "2000"),
    ("2120", "Accrued Salaries Payable", "الرواتب والأجور المستحقة", "LIABILITY", "2000"),
    ("2150", "Salaries & Wages Payable", "الرواتب والأجور المستحقة", "LIABILITY", "2000"),
    ("2200", "Taxes & Zakat Payable", "ضرائب وزكاة مستحقة", "LIABILITY", "2000"),
    ("2300", "Student Security Deposits", "تأمينات مستردة للطلاب", "LIABILITY", "2000"),
    ("2310", "Student Wallet Deposits", "ودائع محافظ الطلاب", "LIABILITY", "2000"),
    ("2320", "Unallocated Customer Receipts (Suspense)", "مقبوضات غير مخصصة (حساب معلق)", "LIABILITY", "2000"),
    ("3000", "Equity & Capital", "حقوق الملكية ورأس المال", "EQUITY", None),
    ("3100", "Paid-in Partner Capital", "رأس المال المدفوع للشركاء", "EQUITY", "3000"),
    ("3110", "Shareholder Contributions & Retained Surplus", "مساهمات الشركاء والفائض المحتجز", "EQUITY", "3000"),
    ("3200", "Retained Earnings", "الأرباح المحتجزة", "EQUITY", "3000"),
    ("4000", "Operating Revenue", "الإيرادات التشغيلية", "REVENUE", None),
    ("4100", "Tuition Fee Revenue", "إيرادات الرسوم الدراسية", "REVENUE", "4000"),
    ("4130", "Corporate Training & Team Seat Revenue", "إيرادات تدريب المؤسسات ومقاعد الفرق", "REVENUE", "4000"),
    ("4190", "Scholarships & Discounts Contra-Revenue", "خصومات ومنح دراسية (حساب مقابل للإيراد)", "REVENUE", "4000"),
    ("4200", "Transport & Bus Fee Revenue", "إيرادات النقل والحافلات", "REVENUE", "4000"),
    ("4300", "Books & Uniform Sales", "مبيعات الكتب والزي المدرسي", "REVENUE", "4000"),
    ("4150", "Library Fines Revenue", "إيرادات غرامات المكتبة", "REVENUE", "4000"),
    ("4160", "Canteen Sales Revenue", "إيرادات مبيعات المقصف", "REVENUE", "4000"),
    ("4400", "Government Capitation Grants", "المنح والدعم الحكومي", "REVENUE", "4000"),
    ("4410", "Foreign Exchange Gain", "أرباح فروق العملة", "REVENUE", "4000"),
    ("4420", "Gain on Disposal of Fixed Assets", "أرباح استبعاد الأصول الثابتة", "REVENUE", "4000"),
    ("5000", "Operating Expenses", "المصروفات التشغيلية", "EXPENSE", None),
    ("5050", "Cost of Goods Sold (Books & Uniforms)", "تكلفة البضاعة المباعة (الكتب والزي)", "EXPENSE", "5000"),
    ("5100", "Scholarships & Sibling Discounts", "المنح الدراسية وخصومات الإخوة", "EXPENSE", "5000"),
    ("5110", "Bus Drivers Wages", "أجور سائقي الباصات", "EXPENSE", "5000"),
    ("5120", "Daily Laborers & Incentives", "أجور العمال اليوميين والحوافز", "EXPENSE", "5000"),
    ("5200", "Academic & Admin Salaries", "رواتب الكادر التعليمي والإداري", "EXPENSE", "5000"),
    ("5205", "Allowances & Overload Teaching Expense", "مصروف البدلات والساعات الإضافية", "EXPENSE", "5000"),
    ("5210", "Taxes, Zakat & Licensing", "الضرائب والزكاة والتراخيص", "EXPENSE", "5000"),
    ("5300", "Consumables & Stationery", "القرطاسية والمستلزمات الاستهلاكية", "EXPENSE", "5000"),
    ("5310", "Fleet Fuel & Maintenance", "وقود وصيانة الحافلات", "EXPENSE", "5000"),
    ("5400", "Utilities & Campus Maintenance", "الكهرباء والمياه وصيانة المباني", "EXPENSE", "5000"),
    ("5450", "Foreign Exchange Loss", "خسائر فروق العملة", "EXPENSE", "5000"),
    ("5460", "Loss on Disposal of Fixed Assets", "خسائر استبعاد الأصول الثابتة", "EXPENSE", "5000"),
    ("5500", "Depreciation Expense", "مصروف إهلاك الأصول الثابتة", "EXPENSE", "5000"),
]

# Header (summary) accounts never accept postings; control accounts never accept manual journals
# (docs/accounting-audit ACC-H07 / ACC-C05).
NON_POSTING_HEADER_ACCOUNTS: frozenset[str] = frozenset({"1000", "2000", "3000", "4000", "5000"})
CONTROL_ACCOUNT_CODES: frozenset[str] = frozenset(
    {"1101", "1102", "1103", "1150", "1200", "1210", "2010", "2150", "2310", "2320"}
)

DEFAULT_ROLES_AND_PERMISSIONS: dict[str, tuple[str, str, list[str]]] = {
    "SUPER_ADMIN": ("Institution Super Admin", "مدير النظام العام للمؤسسة", ["*"]),
    "MINISTRY_AUDITOR": (
        "Ministry / District Auditor",
        "مراقب الوزارة / المنطقة التعليمية",
        [
            "reports.compliance.read",
            "sis.students.read",
            "attendance.summary.read",
            "finance.grants.read",
            "tenant.settings.read",
            "approvals.read",
            "approvals.decide",
            "ai.copilot.use",
        ],
    ),
    "PRINCIPAL": (
        "Campus Principal / Dean",
        "مدير المدرسة / عميد الكلية",
        [
            "ai.copilot.use",
            "sis.*",
            "academics.*",
            "remote_exams.*",
            "academics:exams:read",
            "academics:exams:write",
            "academics:exams:approve",
            "lms.*",
            "attendance.*",
            "behavior.*",
            "documents.*",
            "hr.attendance.read",
            "finance.approvals.*",
            "approvals.*",
            "reports.*",
            "operations.library.*",
            "operations.inventory.*",
            "library.read",
            "tenant.settings.read",
            "finance.grants.read",
            "finance.budgets.*",
            "finance.capex_recovery.*",
            "higher_ed.catalog.read",
            "higher_ed.catalog.write",
            "higher_ed.admissions.read",
            "higher_ed.admissions.write",
            "higher_ed.admissions.provision",
            "higher_ed.student_affairs.read",
            "higher_ed.student_affairs.write",
            "higher_ed.student_affairs.decide",
            "credentials.programs.read",
            "credentials.programs.write",
            "credentials.issue.read",
            "credentials.issue.write",
            "credentials.issue.revoke",
            "credentials.my.read",
            "cefr.tests.read",
            "cefr.tests.write",
            "cefr.attempts.read",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "cefr.attempts.write",
            "teams.licenses.read",
            "teams.licenses.write",
            "teams.seats.read",
            "teams.seats.write",
            "biometrics.*",
            "biometrics.devices.read",
            "biometrics.devices.write",
            "biometrics.punches.read",
            "biometrics.punches.write",
            "attendance.lectures.*",
            "attendance.lectures.read",
            "attendance.lectures.write",
            "hr.payroll_biometrics.*",
            "hr.payroll_biometrics.read",
            "hr.payroll_biometrics.write",
            "hr.payroll_biometrics.post",
            "hr.contracts.manage",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "users.read",
            "users.create",
            "users.update",
            "users.reset_password",
            "roles.assign",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "security.incidents.manage",
            "timetable.manage",
            "timetable.view",
            "exams.seating.manage",
            "clearance.request",
            "clearance.signoff",
            "clearance.override",
            "registrar.documents.release",
            "hr.contracts.manage",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "assets.manage",
            "assets.custody.manage",
            "store.inventory.manage",
            "maintenance.tickets.report",
            "maintenance.tickets.manage",
            "ministry.profile.read",
            "ministry.profile.manage",
            "ministry.quotas.manage",
            "ministry.batches.manage",
            "ministry.gateway.manage",
            "ministry.attestation.manage",
            "ministry.exams.manage",
            "ministry.census.export",
        ],
    ),
    "REGISTRAR": (
        "Admissions & Registrar",
        "مسؤول القبول والتسجيل",
        [
            "ai.copilot.use",
            "sis.admissions.*",
            "sis.students.*",
            "sis.enrollments.*",
            "sis.transfers.*",
            "documents.*",
            "approvals.read",
            "approvals.decide",
            "higher_ed.catalog.read",
            "higher_ed.catalog.write",
            "higher_ed.admissions.read",
            "higher_ed.admissions.write",
            "higher_ed.admissions.provision",
            "higher_ed.student_affairs.read",
            "higher_ed.student_affairs.write",
            "higher_ed.student_affairs.decide",
            "credentials.programs.read",
            "credentials.programs.write",
            "credentials.issue.read",
            "credentials.issue.write",
            "credentials.issue.revoke",
            "credentials.my.read",
            "cefr.tests.read",
            "cefr.tests.write",
            "cefr.attempts.read",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "timetable.manage",
            "timetable.view",
            "exams.seating.manage",
            "clearance.request",
            "clearance.signoff",
            "registrar.documents.release",
            "cefr.attempts.write",
            "teams.licenses.read",
            "teams.licenses.write",
            "teams.seats.read",
            "teams.seats.write",
            "biometrics.devices.read",
            "biometrics.punches.read",
            "attendance.lectures.read",
            "attendance.lectures.write",
            "users.read",
            "users.create",
            "users.reset_password",
            "assets.custody.manage",
            "maintenance.tickets.report",
            "ministry.profile.read",
            "ministry.quotas.manage",
            "ministry.batches.manage",
            "ministry.attestation.manage",
            "ministry.exams.manage",
            "ministry.census.export",
        ],
    ),
    "FINANCE_MANAGER": (
        "Finance Manager",
        "المدير المالي",
        [
            "ai.copilot.use",
            "finance.*",
            "finance.grants.read",
            "finance.grants.write",
            "finance.budgets.*",
            "finance.capex_recovery.*",
            "tenant.settings.read",
            "approvals.read",
            "approvals.decide",
            "hr.payroll.read",
            "hr.payroll_biometrics.read",
            "hr.payroll_biometrics.write",
            "hr.payroll_biometrics.post",
            "hr.contracts.manage",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "reports.finance.*",
            "higher_ed.admissions.read",
            "higher_ed.student_affairs.read",
            "teams.licenses.read",
            "teams.licenses.write",
            "teams.seats.read",
            "users.read",
            "clearance.signoff",
            "clearance.override",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "assets.manage",
            "store.inventory.manage",
            "maintenance.tickets.report",
        ],
    ),
    "ACCOUNTANT": (
        "Accountant / Bursar",
        "المحاسب / أمين الصندوق",
        [
            "ai.copilot.use",
            "finance.invoices.*",
            "finance.receipts.*",
            "finance.gl.*",
            "finance.scholarships.*",
            "finance.ap.*",
            "finance.assets.*",
            "finance.periods.*",
            "finance.approvals.*",
            "finance.grants.read",
            "finance.grants.write",
            "finance.budgets.*",
            "finance.capex_recovery.*",
            "approvals.read",
            "approvals.decide",
            "hr.payroll.read",
            "hr.payroll_biometrics.read",
            "hr.payroll_biometrics.post",
            "higher_ed.admissions.read",
            "higher_ed.student_affairs.read",
            "teams.licenses.read",
            "teams.licenses.write",
            "teams.seats.read",
            "clearance.signoff",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "assets.manage",
            "store.inventory.manage",
        ],
    ),
    "HR_MANAGER": (
        "HR & Payroll Manager",
        "مدير الموارد البشرية والرواتب",
        [
            "ai.copilot.use",
            "hr.staff.*",
            "hr.leaves.*",
            "hr.attendance.*",
            "hr.payroll.*",
            "hr.payroll_biometrics.*",
            "hr.payroll_biometrics.read",
            "hr.payroll_biometrics.write",
            "hr.payroll_biometrics.post",
            "hr.contracts.manage",
            "hr.workload.view",
            "hr.payroll.manage",
            "hr.payroll.post_gl",
            "biometrics.*",
            "biometrics.devices.read",
            "biometrics.devices.write",
            "biometrics.punches.read",
            "biometrics.punches.write",
            "documents.*",
            "approvals.read",
            "approvals.decide",
            "users.read",
            "users.create",
            "users.update",
            "users.reset_password",
            "roles.assign",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "security.incidents.manage",
            "ministry.profile.read",
            "ministry.census.export",
        ],
    ),
    "TEACHER": (
        "Teacher / Lecturer",
        "معلم / عضو هيئة تدريس",
        [
            "ai.copilot.use",
            "academics.timetable.read",
            "academics.curricula.read",
            "academics.structure.read",
            "academics.lessons.*",
            "academics.marks.write",
            "academics.gradebook.read",
            "academics.gradebook.write",
            "academics.reports.read",
            "academics:exams:read",
            "academics:exams:write",
            "remote_exams.read",
            "remote_exams.write",
            "lms.*",
            "attendance.mark",
            "attendance.lectures.read",
            "attendance.lectures.write",
            "behavior.log.create",
            "operations.library.read",
            "library.read",
            "portal.library.read",
            "portal.library.reserve",
            "higher_ed.catalog.read",
            "credentials.programs.read",
            "credentials.issue.read",
            "credentials.my.read",
            "cefr.tests.read",
            "cefr.attempts.read",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "timetable.view",
            "hr.workload.view",
            "cefr.attempts.write",
            "teams.licenses.read",
            "maintenance.tickets.report",
        ],
    ),
    "TRANSPORT_MANAGER": (
        "Transport & Fleet Officer",
        "مشرف النقل والحافلات",
        [
            "ai.copilot.use",
            "operations.transport.*",
            "attendance.bus_boarding.*",
            "clearance.signoff",
            "maintenance.tickets.report",
            "maintenance.tickets.manage",
        ],
    ),
    "LIBRARIAN_STORE": (
        "Librarian & Storekeeper",
        "أمين المكتبة والمخازن",
        [
            "ai.copilot.use",
            "operations.library.*",
            "operations.inventory.*",
            "library.read",
            "clearance.signoff",
            "assets.custody.manage",
            "store.inventory.manage",
            "maintenance.tickets.report",
        ],
    ),
    "PARENT": (
        "Parent / Guardian",
        "ولي الأمر",
        [
            "ai.copilot.use",
            "portal.children.read",
            "attendance.lectures.read",
            "portal.invoices.read",
            "portal.receipts.upload",
            "portal.documents.read",
            "portal.documents.upload",
            "portal.messages.*",
            "lms.courses.read",
            "lms.live.join",
            "lms.videos.read",
            "academics.gradebook.portal.read",
            "remote_exams.portal.read",
            "portal.library.read",
            "portal.library.reserve",
            "portal.textbooks.read",
            "credentials.programs.read",
            "credentials.my.read",
            "cefr.tests.read",
            "cefr.attempts.read",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "timetable.view",
            "clearance.request",
            "cefr.attempts.write",
            "teams.licenses.read",
            "teams.seats.read",
            "teams.seats.write",
        ],
    ),
    "STUDENT": (
        "Student",
        "طالب",
        [
            "ai.copilot.use",
            "portal.self.read",
            "attendance.lectures.read",
            "portal.documents.read",
            "portal.documents.upload",
            "lms.courses.read",
            "lms.live.join",
            "lms.videos.read",
            "lms.assignments.submit",
            "lms.quizzes.attempt",
            "academics:exams:take",
            "remote_exams.take",
            "academics.gradebook.portal.read",
            "portal.library.read",
            "portal.library.reserve",
            "portal.textbooks.read",
            "portal.student_affairs.read",
            "portal.student_affairs.write",
            "credentials.programs.read",
            "credentials.my.read",
            "cefr.tests.read",
            "cefr.attempts.read",
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "timetable.view",
            "clearance.request",
            "cefr.attempts.write",
            "teams.licenses.read",
            "teams.seats.read",
            "teams.seats.write",
            "maintenance.tickets.report",
        ],
    ),
}

DEFAULT_DOCUMENT_CHECKLISTS: list[tuple[str, str, str, str, bool]] = [
    ("STUDENT", "BIRTH_CERT", "Birth Certificate", "شهادة الميلاد", True),
    ("STUDENT", "ID_PASSPORT", "Student National ID / Passport", "الهوية الوطنية أو جواز السفر للطالب", True),
    ("STUDENT", "OTHER", "Personal Passport Photo", "صورة شخصية حديثة", True),
    ("STUDENT", "MEDICAL", "Medical Fitness & Vaccination Record", "البطاقة الصحية وسجل التطعيم", False),
    ("ADMISSION", "BIRTH_CERT", "Applicant Birth Certificate", "شهادة ميلاد المتقدم", True),
    ("ADMISSION", "TRANSCRIPT", "Previous School Transcript / Transfer", "الشهادة المدرسية السابقة / وثيقة الانتقال", True),
    ("STAFF", "ID_PASSPORT", "National ID / Passport Copy", "صورة البطاقة الشخصية / جواز السفر", True),
    ("STAFF", "CERTIFICATE", "Academic Degree & Qualification", "المؤهل العلمي والشهادات الأكاديمية", True),
    ("STAFF", "CONTRACT", "Signed Employment Contract", "عقد العمل الموقع", True),
]


def _institution_seed_copy(institution_type: str) -> dict[str, Any]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "principal_title_en": "University President / Dean",
            "principal_title_ar": "رئيس الجامعة / العميد",
            "library_name_en": "University Central & Digital Library",
            "library_name_ar": "المكتبة الجامعية المركزية والرقمية",
            "library_desc_en": "Academic references, research journals, and digital university eBooks.",
            "library_desc_ar": "المجموعة الرئيسية للمكتبة الجامعية والمراجع الأكاديمية والكتب الرقمية.",
            "transport_cc_en": "University Transport Fleet",
            "transport_cc_ar": "أسطول النقل الجامعي",
            "admission_transcript_en": "High School Certificate / Academic Transcript",
            "admission_transcript_ar": "شهادة الثانوية العامة / كشف الدرجات الأكاديمي",
            "hero_subtitle_en": "Accredited higher education with credit-hour advising, digital research library, and unified student self-service.",
            "hero_subtitle_ar": "تعليم جامعي معتمد بنظام الساعات المعتمدة مع بوابة خدمة ذاتية للطالب ومكتبة بحثية رقمية متكاملة.",
            "about_en_tpl": "{name_en} offers accredited undergraduate and foundation programs, modern laboratories, and an integrated digital university portal.",
            "about_ar_tpl": "تقدم {name_ar} برامج بكالوريوس وبرامج تحضيرية معتمدة ومختبرات علمية حديثة عبر بوابة جامعية رقمية متكاملة.",
            "landing_sections": [
                {
                    "type": "PROGRAMS",
                    "title_en": "Faculties & Academic Programs",
                    "title_ar": "الكليات والبرامج والتخصصات الأكاديمية",
                    "items": [
                        {
                            "title_en": "B.Sc. Computer Science & Engineering",
                            "title_ar": "بكالوريوس علوم الحاسوب والهندسة",
                            "description_en": "Credit-hour engineering, software systems, AI labs, and capstone research.",
                            "description_ar": "برامج معتمدة بالساعات المعتمدة في هندسة البرمجيات والذكاء الاصطناعي والمختبرات التطبيقية.",
                            "badge": "B.Sc.",
                        },
                        {
                            "title_en": "B.B.A. Business Administration",
                            "title_ar": "بكالوريوس إدارة الأعمال والمالية",
                            "description_en": "Modern management, accounting, entrepreneurship, and applied case studies.",
                            "description_ar": "مسارات متقدمة في الإدارة والمحاسبة وريادة الأعمال والتدريب الميداني.",
                            "badge": "B.B.A.",
                        },
                        {
                            "title_en": "Foundation Year & Academic Advising",
                            "title_ar": "السنة التحضيرية والإرشاد الأكاديمي",
                            "description_en": "Academic English, quantitative reasoning, and guided major selection.",
                            "description_ar": "تأهيل أكاديمي متكامل في اللغة الإنجليزية والمهارات الكمية والتوجيه التخصصي.",
                            "badge": "PREP",
                        },
                    ],
                },
                {
                    "type": "STATS",
                    "title_en": "University at a Glance",
                    "title_ar": "الجامعة بالأرقام",
                    "items": [
                        {
                            "title_en": "Credit-Hour System",
                            "title_ar": "نظام الساعات المعتمدة",
                            "description_en": "Flexible semester registration, academic transcripts, and GPA tracking.",
                            "description_ar": "تسجيل فصلي مرن وسجلات أكاديمية معتمدة وحساب تلقائي للمعدل التراكمي.",
                        },
                        {
                            "title_en": "Accredited Faculty & Labs",
                            "title_ar": "هيئة تدريس ومختبرات متطورة",
                            "description_en": "Modern lecture halls, digital library, and online learning studio.",
                            "description_ar": "قاعات محاضرات ذكية ومكتبة رقمية واستوديو تعليم إلكتروني متكامل.",
                        },
                        {
                            "title_en": "Student Self-Service Portal",
                            "title_ar": "بوابة الخدمة الذاتية للطالب الجامعي",
                            "description_en": "Online course registration, transcripts, tuition ledger, and exams.",
                            "description_ar": "تسجيل المقررات وكشوف الدرجات والرسوم الجامعية والاختبارات الإلكترونية.",
                        },
                    ],
                },
            ],
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "principal_title_en": "Institute Director",
            "principal_title_ar": "مدير المعهد",
            "library_name_en": "Training Resources & Digital Library",
            "library_name_ar": "مكتبة الحقائب التدريبية والرقمية",
            "library_desc_en": "Training manuals, vocational references, and certification prep materials.",
            "library_desc_ar": "الحقائب التدريبية والمراجع المهنية ومواد التحضير للشهادات الاحترافية.",
            "transport_cc_en": "Institute Logistics & Transport",
            "transport_cc_ar": "النقل واللوجستيات التدريبية",
            "admission_transcript_en": "Previous Qualification / Training Certificate",
            "admission_transcript_ar": "المؤهل السابق / شهادة التدريب",
            "hero_subtitle_en": "Applied vocational diplomas, coding bootcamps, and language programs with certified trainers.",
            "hero_subtitle_ar": "دبلومات مهنية وتقنية ومعسكرات تدريبية وبرامج لغات بإشراف نخبة من المدربين المعتمدين.",
            "about_en_tpl": "{name_en} delivers hands-on training cohorts, lab workshops, and recognized professional certifications.",
            "about_ar_tpl": "يقدم {name_ar} برامج تدريبية تطبيقية وورش عمل عملية وشهادات مهنية معتمدة.",
            "landing_sections": [
                {
                    "type": "PROGRAMS",
                    "title_en": "Training Programs & Diplomas",
                    "title_ar": "البرامج والدورات التدريبية",
                    "items": [
                        {
                            "title_en": "Professional English Diploma",
                            "title_ar": "دبلوم اللغة الإنجليزية الاحترافي",
                            "description_en": "Interactive speaking labs, business communication, and placement tracks.",
                            "description_ar": "مختبرات محادثة تفاعلية ومهارات التواصل المهني بمستويات معتمدة.",
                            "badge": "DIPLOMA",
                        },
                        {
                            "title_en": "Coding & IT Bootcamp",
                            "title_ar": "معسكر البرمجة وتقنية المعلومات",
                            "description_en": "Project-based software engineering, networking, and cybersecurity tracks.",
                            "description_ar": "تدريب عملي قائم على المشاريع في البرمجة والشبكات وأمن المعلومات.",
                            "badge": "BOOTCAMP",
                        },
                        {
                            "title_en": "Professional Management Certificate",
                            "title_ar": "شهادة الإدارة الاحترافية",
                            "description_en": "Applied project management, finance literacy, and workplace leadership.",
                            "description_ar": "إدارة المشاريع والمهارات القيادية والتخطيط التشغيلي لسوق العمل.",
                            "badge": "CERT",
                        },
                    ],
                },
            ],
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "principal_title_en": "Kindergarten Director",
            "principal_title_ar": "مديرة الروضة",
            "library_name_en": "Early Childhood Stories & Activity Library",
            "library_name_ar": "مكتبة القصص والأنشطة المبكرة",
            "library_desc_en": "Illustrated storybooks, sensory learning kits, and early reading resources.",
            "library_desc_ar": "قصص مصورة وأنشطة حسية ووسائل تعليمية للطفولة المبكرة.",
            "transport_cc_en": "Kindergarten Safe Transport",
            "transport_cc_ar": "النقل الآمن للروضة",
            "admission_transcript_en": "Vaccination & Health Clearance Card",
            "admission_transcript_ar": "بطاقة التطعيمات والخلو الصحي",
            "hero_subtitle_en": "Nurturing early childhood care with daily parent care logs, safe rooms, and playful discovery.",
            "hero_subtitle_ar": "رعاية تربوية آمنة للطفولة المبكرة مع سجل رعاية يومي لولي الأمر وأنشطة تعليمية تفاعلية.",
            "about_en_tpl": "{name_en} provides a warm, joyful early years environment for infants, toddlers, and kindergarten learners.",
            "about_ar_tpl": "توفر {name_ar} بيئة تربوية آمنة ومحفزة للحضانة والتمهيدي ورياض الأطفال مع متابعة يومية للأسر.",
            "landing_sections": [
                {
                    "type": "PROGRAMS",
                    "title_en": "Early Childhood Rooms",
                    "title_ar": "فئات الروضة والحضانة",
                    "items": [
                        {
                            "title_en": "Infant & Toddler Care",
                            "title_ar": "الحضانة والتمهيدي المبكر",
                            "description_en": "Daily meals, nap tracking, and verified authorized pickup.",
                            "description_ar": "متابعة يومية للوجبات والقيلولة والتحقق الآمن من الاستلام.",
                            "badge": "CARE",
                        },
                        {
                            "title_en": "Kindergarten 1 & 2 (KG1–KG2)",
                            "title_ar": "روضة أولى وثانية (KG1–KG2)",
                            "description_en": "Bilingual phonics, creative play, and primary school readiness.",
                            "description_ar": "تأسيس ممتع للغة العربية والإنجليزية والأرقام والأنشطة الإبداعية.",
                            "badge": "KG",
                        },
                    ],
                },
            ],
        }
    return {
        "principal_title_en": "Group Executive Director" if inst == "MULTI_CAMPUS_GROUP" else "School Principal",
        "principal_title_ar": "المدير العام للمجموعة" if inst == "MULTI_CAMPUS_GROUP" else "مدير المدرسة",
        "library_name_en": "Central & Digital Library",
        "library_name_ar": "المكتبة المركزية والمكتبة الرقمية",
        "library_desc_en": "Primary school library & digital eBook collection.",
        "library_desc_ar": "المجموعة الرئيسية للمكتبة المدرسية والكتب الرقمية.",
        "transport_cc_en": "School Transport Fleet",
        "transport_cc_ar": "أسطول النقل المدرسي",
        "admission_transcript_en": "Previous School Transcript / Transfer",
        "admission_transcript_ar": "الشهادة المدرسية السابقة / وثيقة الانتقال",
        "hero_subtitle_en": "Accredited bilingual education with integrated parent communication, transparent tuition tracking, and digital campus safety.",
        "hero_subtitle_ar": "تعليم معتمد ثنائي اللغة مع تواصل مباشر لأولياء الأمور وشفافية كاملة في الحضور والدرجات والرسوم.",
        "about_en_tpl": "{name_en} delivers structured modern curricula, science and computer labs, and a unified digital portal for students, parents, and educators.",
        "about_ar_tpl": "تقدم {name_ar} مناهج تعليمية متطورة ومختبرات علمية وحاسوبية حديثة مع بوابة رقمية موحدة للطلاب وأولياء الأمور والكادر التعليمي.",
        "landing_sections": [
            {
                "type": "PROGRAMS",
                "title_en": "Academic Stages & Programs",
                "title_ar": "المراحل والبرامج الدراسية",
                "items": [
                    {
                        "title_en": "Primary & Elementary (Grades 1–6)",
                        "title_ar": "المرحلة الابتدائية (الصفوف 1–6)",
                        "description_en": "Foundational Arabic literacy, English immersion, and interactive numeracy.",
                        "description_ar": "تأسيس متكامل في اللغة العربية والإنجليزية والرياضيات التفاعلية.",
                        "badge": "K-12",
                    },
                    {
                        "title_en": "Preparatory & Middle School (Grades 7–9)",
                        "title_ar": "المرحلة الإعدادية (الصفوف 7–9)",
                        "description_en": "Inquiry-driven STEM labs, robotics, and bilingual academic coaching.",
                        "description_ar": "مختبرات علوم وروبوتات وتوجيه أكاديمي متقدم.",
                        "badge": "STEM",
                    },
                    {
                        "title_en": "High School & Honors Track (Grades 10–12)",
                        "title_ar": "المرحلة الثانوية ومسار التفوق (الصفوف 10–12)",
                        "description_en": "University readiness, exam preparation, and career counseling.",
                        "description_ar": "تأهيل جامعي واختبارات دولية وإرشاد مهني متكامل.",
                        "badge": "HONORS",
                    },
                ],
            },
            {
                "type": "STATS",
                "title_en": "Institution at a Glance",
                "title_ar": "المؤسسة بالأرقام",
                "items": [
                    {
                        "title_en": "Modern Bilingual Campus",
                        "title_ar": "حرم تعليمي حديث ثنائي اللغة",
                        "description_en": "Dedicated classrooms, science laboratories, and digital library.",
                        "description_ar": "فصول دراسية حديثة ومختبرات علمية ومكتبة رقمية متكاملة.",
                    },
                    {
                        "title_en": "Accredited Academic Tracks",
                        "title_ar": "مسارات أكاديمية معتمدة",
                        "description_en": "Structured assessments and QR-verified bilingual report cards.",
                        "description_ar": "تقييمات منهجية وكشوف درجات ثنائية اللغة موثّقة برمز QR.",
                    },
                    {
                        "title_en": "100% Digital Parent Portal",
                        "title_ar": "بوابة إلكترونية متكاملة لأولياء الأمور",
                        "description_en": "Real-time attendance updates, tuition tracking, and online admissions.",
                        "description_ar": "متابعة فورية للحضور والرسوم الدراسية والقبول الإلكتروني.",
                    },
                ],
            },
        ],
    }


async def seed_tenant_database(
    tenant_db_url: str,
    institution_sector: str,
    institution_type: str,
    name_en: str,
    name_ar: str,
    *,
    tenant_slug: str | None = None,
    seed_lms: bool = False,
) -> None:
    canonical_inst_type = normalize_institution_type(institution_type or "K12_SCHOOL")
    inst_copy = _institution_seed_copy(canonical_inst_type)
    seeded_media: dict[str, Any] | None = None
    if tenant_slug:
        seeded_media = seed_tenant_media_assets(
            tenant_slug,
            institution_sector=institution_sector,
        )

    branding_defaults = build_default_tenant_branding_config(
        name_en=name_en,
        name_ar=name_ar,
        tenant_slug=tenant_slug,
    )
    if seeded_media:
        branding_defaults["logo_light_url"] = seeded_media["logo_light_url"]
        branding_defaults["favicon_url"] = seeded_media["favicon_url"]
        branding_defaults["apple_touch_icon_url"] = seeded_media["apple_touch_icon_url"]

    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO campuses (code, name_en, name_ar)
                VALUES ('MAIN', :name_en, :name_ar)
                ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                """
            ),
            {"name_en": f"{name_en} - Main Campus", "name_ar": f"{name_ar} - الفرع الرئيسي"},
        )

        existing_brand = (
            await conn.execute(
                text(
                    """
                    SELECT id::text, logo_light_url, favicon_url
                    FROM school_branding_settings
                    WHERE campus_id IS NULL
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
        if not existing_brand:
            await conn.execute(
                text(
                    """
                    INSERT INTO school_branding_settings (
                        campus_id, brand_name_en, brand_name_ar,
                        logo_light_url, favicon_url, apple_touch_icon_url
                    )
                    VALUES (
                        NULL, :name_en, :name_ar,
                        :logo_light_url, :favicon_url, :apple_touch_icon_url
                    )
                    """
                ),
                {
                    "name_en": name_en,
                    "name_ar": name_ar,
                    "logo_light_url": branding_defaults["logo_light_url"],
                    "favicon_url": branding_defaults["favicon_url"],
                    "apple_touch_icon_url": branding_defaults["apple_touch_icon_url"],
                },
            )
        elif existing_brand["favicon_url"] == "/assets/default-favicon.ico":
            await conn.execute(
                text(
                    """
                    UPDATE school_branding_settings
                    SET logo_light_url = CASE
                            WHEN logo_light_url = '/assets/default-school-logo.svg' THEN :logo_light_url
                            ELSE logo_light_url
                        END,
                        favicon_url = :favicon_url,
                        apple_touch_icon_url = COALESCE(apple_touch_icon_url, :apple_touch_icon_url),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_brand["id"],
                    "logo_light_url": branding_defaults["logo_light_url"],
                    "favicon_url": branding_defaults["favicon_url"],
                    "apple_touch_icon_url": branding_defaults["apple_touch_icon_url"],
                },
            )

        # Seed default Document & Print Branding row (Phase A — Migration 0021)
        has_doc_branding_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL")
            )
        ).scalar_one()
        if has_doc_branding_tbl:
            existing_doc_brand = (
                await conn.execute(
                    text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
                )
            ).scalar_one_or_none()
            if not existing_doc_brand:
                await conn.execute(
                    text(
                        """
                        INSERT INTO tenant_document_branding (
                            campus_id,
                            principal_title_en,
                            principal_title_ar,
                            accountant_title_en,
                            accountant_title_ar,
                            footer_note_en,
                            footer_note_ar,
                            watermark_enabled,
                            paper_size
                        )
                        VALUES (
                            NULL,
                            :principal_en,
                            :principal_ar,
                            'Chief Accountant',
                            'المحاسب المالي',
                            :footer_en,
                            :footer_ar,
                            FALSE,
                            'A4'
                        )
                        """
                    ),
                    {
                        "principal_en": inst_copy["principal_title_en"],
                        "principal_ar": inst_copy["principal_title_ar"],
                        "footer_en": f"Official institutional document issued by {name_en}. Verify authenticity by scanning the QR code.",
                        "footer_ar": f"وثيقة رسمية صادرة عن {name_ar}. يمكن التحقق من صحتها بمسح رمز الاستجابة السريعة (QR).",
                    },
                )

        code_to_id: dict[str, str] = {}
        coa_entries = list(BILINGUAL_CHART_OF_ACCOUNTS) + list(
            get_sector_coa_accounts(institution_sector)
        )
        for code, acc_en, acc_ar, acc_type, parent_code in coa_entries:
            parent_id = code_to_id.get(parent_code) if parent_code else None
            acc_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO gl_accounts (
                            code, name_en, name_ar, account_type, parent_id,
                            allow_posting, is_control_account
                        )
                        VALUES (
                            :code, :name_en, :name_ar, :account_type, :parent_id,
                            :allow_posting, :is_control
                        )
                        ON CONFLICT (code) DO UPDATE SET
                            name_en = EXCLUDED.name_en,
                            parent_id = COALESCE(gl_accounts.parent_id, EXCLUDED.parent_id),
                            allow_posting = EXCLUDED.allow_posting,
                            is_control_account = EXCLUDED.is_control_account
                        RETURNING id::text
                        """
                    ),
                    {
                        "code": code,
                        "name_en": acc_en,
                        "name_ar": acc_ar,
                        "account_type": acc_type,
                        "parent_id": parent_id,
                        "allow_posting": code not in NON_POSTING_HEADER_ACCOUNTS,
                        "is_control": code in CONTROL_ACCOUNT_CODES,
                    },
                )
            ).scalar_one()
            code_to_id[code] = acc_id

        for role_code, (role_en, role_ar, perms) in DEFAULT_ROLES_AND_PERMISSIONS.items():
            role_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO roles (code, name_en, name_ar, is_system)
                        VALUES (:code, :name_en, :name_ar, TRUE)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id
                        """
                    ),
                    {"code": role_code, "name_en": role_en, "name_ar": role_ar},
                )
            ).scalar_one()

            for perm in perms:
                await conn.execute(
                    text(
                        """
                        INSERT INTO role_permissions (role_id, permission_code)
                        VALUES (:role_id, :perm)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"role_id": role_id, "perm": perm},
                )

        campus_id = (
            await conn.execute(
                text(
                    """
                    SELECT id FROM campuses WHERE code = 'MAIN' LIMIT 1
                    """
                )
            )
        ).scalar_one()

        ay_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                    VALUES ('2026-2027', 'Academic Year 2026-2027', 'العام الدراسي 2026-2027', '2026-09-01', '2027-06-30', TRUE)
                    ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                    RETURNING id
                    """
                )
            )
        ).scalar_one()

        # Monthly OPEN fiscal periods covering the academic year (Sep -> Aug); GL posting is
        # rejected for dates without an OPEN period (docs/accounting-audit ACC-H06).
        await conn.execute(
            text("SELECT gl_ensure_monthly_fiscal_periods(CAST(:ay AS uuid), DATE '2026-09-01', 12)"),
            {"ay": str(ay_id)},
        )

        # Seed default cost centers (Academic, Administration, Transport, Facilities)
        await conn.execute(
            text(
                """
                INSERT INTO cost_centers (code, name_en, name_ar, campus_id, center_type)
                VALUES
                    ('CC-ACAD', 'Academic & Teaching Programs', 'البرامج الأكاديمية والتعليمية', CAST(:cid AS uuid), 'PROGRAM'),
                    ('CC-ADMIN', 'General Administration', 'الإدارة العامة والمالية', CAST(:cid AS uuid), 'ADMIN'),
                    ('CC-TRANS', :trans_en, :trans_ar, CAST(:cid AS uuid), 'TRANSPORT'),
                    ('CC-FAC', 'Campus Facilities & Labs', 'المرافق والمختبرات والصيانة', CAST(:cid AS uuid), 'FACILITIES')
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {
                "cid": str(campus_id),
                "trans_en": inst_copy["transport_cc_en"],
                "trans_ar": inst_copy["transport_cc_ar"],
            },
        )

        # Seed Sector × Institution Workspace Settings (Phase S1 — Migration 0027)
        has_ws_settings_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.institution_workspace_settings') IS NOT NULL")
            )
        ).scalar_one()
        if has_ws_settings_tbl:
            existing_ws = (
                await conn.execute(
                    text("SELECT id::text FROM institution_workspace_settings LIMIT 1")
                )
            ).scalar_one_or_none()
            if not existing_ws:
                policy = get_sector_institution_policy(institution_type, institution_sector)
                await conn.execute(
                    text(
                        """
                        INSERT INTO institution_workspace_settings (
                            institution_type, sector_type, accounting_mode,
                            equity_module_mode, budget_enforcement, tuition_billing_mode,
                            portal_mode, enabled_modules_json, allow_late_fees,
                            default_grading_scale_code
                        )
                        VALUES (
                            :inst_type, :sector_type, :acc_mode,
                            :eq_mode, :budget_enf, :tuition_mode,
                            :portal_mode, CAST(:mods AS jsonb), :allow_late,
                            :grading_code
                        )
                        """
                    ),
                    {
                        "inst_type": policy.institution_type,
                        "sector_type": policy.sector_type,
                        "acc_mode": policy.accounting_mode,
                        "eq_mode": policy.equity_module_mode,
                        "budget_enf": policy.budget_enforcement,
                        "tuition_mode": policy.tuition_billing_mode,
                        "portal_mode": policy.portal_mode,
                        "mods": json.dumps(policy.default_enabled_modules),
                        "allow_late": policy.allow_commercial_late_fees,
                        "grading_code": policy.default_grading_scale_code,
                    },
                )

        # Seed default Grading Scale (Education Upgrade Phase 3 — Migration 0025)
        has_grading_scales_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.grading_scales') IS NOT NULL")
            )
        ).scalar_one()
        if has_grading_scales_tbl:
            await conn.execute(
                text(
                    """
                    INSERT INTO grading_scales (code, name_en, name_ar, is_default, bands_json)
                    VALUES (
                        'STANDARD_4_0',
                        'Standard 4.0 GPA Scale',
                        'مقياس التقديرات القياسي (4.0)',
                        TRUE,
                        CAST(:bands AS jsonb)
                    )
                    ON CONFLICT (code) DO NOTHING
                    """
                ),
                {
                    "bands": json.dumps(
                        [
                            {"letter": "A+", "min_pct": 95, "max_pct": 100, "gpa": 4.00, "label_en": "Distinction", "label_ar": "ممتاز مرتفع"},
                            {"letter": "A", "min_pct": 90, "max_pct": 94.99, "gpa": 3.75, "label_en": "Excellent", "label_ar": "ممتاز"},
                            {"letter": "B+", "min_pct": 85, "max_pct": 89.99, "gpa": 3.50, "label_en": "Very Good High", "label_ar": "جيد جداً مرتفع"},
                            {"letter": "B", "min_pct": 80, "max_pct": 84.99, "gpa": 3.00, "label_en": "Very Good", "label_ar": "جيد جداً"},
                            {"letter": "C+", "min_pct": 75, "max_pct": 79.99, "gpa": 2.50, "label_en": "Good High", "label_ar": "جيد مرتفع"},
                            {"letter": "C", "min_pct": 70, "max_pct": 74.99, "gpa": 2.00, "label_en": "Good", "label_ar": "جيد"},
                            {"letter": "D", "min_pct": 60, "max_pct": 69.99, "gpa": 1.00, "label_en": "Pass", "label_ar": "مقبول"},
                            {"letter": "F", "min_pct": 0, "max_pct": 59.99, "gpa": 0.00, "label_en": "Fail", "label_ar": "راسب"},
                        ],
                        ensure_ascii=False,
                    )
                },
            )

        # Seed default Main Library Collection (Education Upgrade Phase 4 — Migration 0026)
        has_lib_col_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.library_collections') IS NOT NULL")
            )
        ).scalar_one()
        if has_lib_col_tbl:
            has_p4_col = (
                await conn.execute(
                    text(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_name = 'library_collections' AND column_name = 'loan_days_default'
                        )
                        """
                    )
                )
            ).scalar_one()
            if has_p4_col:
                await conn.execute(
                    text(
                        """
                        INSERT INTO library_collections (
                            code, scope_type, campus_id, name_ar, name_en,
                            description_ar, description_en,
                            loan_days_default, daily_fine_amount, max_loans_per_student, is_digital_enabled
                        )
                        VALUES (
                            'MAIN-LIB', 'TENANT', CAST(:cid AS uuid),
                            :lib_name_ar,
                            :lib_name_en,
                            :lib_desc_ar,
                            :lib_desc_en,
                            14, 1.00, 3, TRUE
                        )
                        ON CONFLICT (code) DO NOTHING
                        """
                    ),
                    {
                        "cid": str(campus_id),
                        "lib_name_ar": inst_copy["library_name_ar"],
                        "lib_name_en": inst_copy["library_name_en"],
                        "lib_desc_ar": inst_copy["library_desc_ar"],
                        "lib_desc_en": inst_copy["library_desc_en"],
                    },
                )

        # Seed default multi-part installment plan templates (Annual / 3-Term / 10-Month)
        await conn.execute(
            text(
                """
                INSERT INTO installment_plan_templates (
                    campus_id, academic_year_id, code, name_en, name_ar, plan_type,
                    parts_count, late_fee_amount, late_fee_grace_days, schedule_spec_json, is_default
                )
                VALUES
                    (
                        CAST(:cid AS uuid), CAST(:ay AS uuid), 'PLAN-ANNUAL-1',
                        'Annual Lump Sum (1 Payment)', 'دفعة سنوية كاملة (قسط واحد)', 'ANNUAL',
                        1, 0.00, 14, CAST(:spec_annual AS jsonb), FALSE
                    ),
                    (
                        CAST(:cid AS uuid), CAST(:ay AS uuid), 'PLAN-TERMLY-3',
                        '3-Term Installment Plan (40% / 30% / 30%)', 'خطة 3 أقساط فصلية (40% / 30% / 30%)', 'TERMLY',
                        3, 25.00, 7, CAST(:spec_termly AS jsonb), TRUE
                    ),
                    (
                        CAST(:cid AS uuid), CAST(:ay AS uuid), 'PLAN-MONTHLY-10',
                        '10 Monthly Installments', 'خطة 10 أقساط شهرية', 'MONTHLY',
                        10, 10.00, 5, CAST(:spec_monthly AS jsonb), FALSE
                    )
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {
                "cid": str(campus_id),
                "ay": str(ay_id),
                "spec_annual": json.dumps([{"part_no": 1, "label_en": "Annual Tuition", "label_ar": "الرسوم السنوية الكاملة", "percentage": 100, "offset_days": 0}]),
                "spec_termly": json.dumps([
                    {"part_no": 1, "label_en": "Term 1 Installment", "label_ar": "قسط الفصل الأول", "percentage": 40, "offset_days": 0},
                    {"part_no": 2, "label_en": "Term 2 Installment", "label_ar": "قسط الفصل الثاني", "percentage": 30, "offset_days": 90},
                    {"part_no": 3, "label_en": "Term 3 Installment", "label_ar": "قسط الفصل الثالث", "percentage": 30, "offset_days": 180},
                ]),
                "spec_monthly": json.dumps([
                    {"part_no": i, "label_en": f"Month {i}", "label_ar": f"القسط الشهري {i}", "percentage": 10, "offset_days": 30 * (i - 1)}
                    for i in range(1, 11)
                ]),
            },
        )

        # Seed institution-isolated starter programs/grades and sections (zero cross-institution leakage)
        starter_programs = get_institution_starter_programs(canonical_inst_type)
        starter_sections = get_institution_starter_sections(canonical_inst_type)
        grade_id_by_code: dict[str, str] = {}
        for g in starter_programs:
            gid = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO programs_or_grades (
                            campus_id, level_type, stage_code, code, name_en, name_ar,
                            required_credit_hours, sequence_order
                        )
                        VALUES (
                            :campus_id, :level_type, :stage_code, :code, :name_en, :name_ar,
                            :required_credit_hours, :seq
                        )
                        ON CONFLICT (campus_id, code) DO UPDATE
                        SET level_type = EXCLUDED.level_type,
                            stage_code = EXCLUDED.stage_code,
                            name_en = EXCLUDED.name_en,
                            name_ar = EXCLUDED.name_ar,
                            required_credit_hours = COALESCE(EXCLUDED.required_credit_hours, programs_or_grades.required_credit_hours),
                            sequence_order = EXCLUDED.sequence_order
                        RETURNING id
                        """
                    ),
                    {
                        "campus_id": campus_id,
                        "level_type": g.level_type,
                        "stage_code": g.stage_code,
                        "code": g.code,
                        "name_en": g.name_en,
                        "name_ar": g.name_ar,
                        "required_credit_hours": g.required_credit_hours,
                        "seq": g.sequence_order,
                    },
                )
            ).scalar_one()
            grade_id_by_code[g.code] = gid

        for sec in starter_sections:
            pg_id = grade_id_by_code[sec.grade_code]
            existing_sec_id = (
                await conn.execute(
                    text(
                        """
                        SELECT id FROM sections
                        WHERE program_grade_id = :pg_id
                          AND academic_year_id = :ay_id
                          AND section_code = :section_code
                        LIMIT 1
                        """
                    ),
                    {
                        "pg_id": pg_id,
                        "ay_id": ay_id,
                        "section_code": sec.section_code,
                    },
                )
            ).scalar_one_or_none()
            if existing_sec_id:
                await conn.execute(
                    text(
                        """
                        UPDATE sections
                        SET gender_scope = :gender_scope,
                            name_en = :name_en,
                            name_ar = :name_ar,
                            capacity = :capacity
                        WHERE id = :sid
                        """
                    ),
                    {
                        "sid": existing_sec_id,
                        "gender_scope": sec.gender_scope,
                        "name_en": sec.section_name_en,
                        "name_ar": sec.section_name_ar,
                        "capacity": sec.default_capacity,
                    },
                )
            else:
                await conn.execute(
                    text(
                        """
                        INSERT INTO sections (
                            program_grade_id, academic_year_id,
                            section_code, name_en, name_ar, gender_scope, capacity
                        )
                        VALUES (
                            :pg_id, :ay_id,
                            :section_code, :name_en, :name_ar, :gender_scope, :capacity
                        )
                        """
                    ),
                    {
                        "pg_id": pg_id,
                        "ay_id": ay_id,
                        "section_code": sec.section_code,
                        "name_en": sec.section_name_en,
                        "name_ar": sec.section_name_ar,
                        "gender_scope": sec.gender_scope,
                        "capacity": sec.default_capacity,
                    },
                )

        # Seed institution-appropriate academic terms / semesters / training cycles idempotently
        first_term_id: str | None = None
        for term_def in get_institution_starter_terms(canonical_inst_type):
            existing_tid = (
                await conn.execute(
                    text(
                        """
                        SELECT id::text FROM academic_terms
                        WHERE academic_year_id = CAST(:ay_id AS uuid)
                          AND name_en = :name_en
                        LIMIT 1
                        """
                    ),
                    {"ay_id": str(ay_id), "name_en": term_def["name_en"]},
                )
            ).scalar_one_or_none()
            if existing_tid:
                tid_str = existing_tid
            else:
                tid_str = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO academic_terms (
                                academic_year_id, name_en, name_ar,
                                start_date, end_date, weight_percent
                            )
                            VALUES (
                                CAST(:ay_id AS uuid), :name_en, :name_ar,
                                :start_date, :end_date, :weight
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "ay_id": str(ay_id),
                            "name_en": term_def["name_en"],
                            "name_ar": term_def["name_ar"],
                            "start_date": date.fromisoformat(str(term_def["start_date"])),
                            "end_date": date.fromisoformat(str(term_def["end_date"])),
                            "weight": term_def["weight_percent"],
                        },
                    )
                ).scalar_one()
            if first_term_id is None:
                first_term_id = tid_str

        if seed_lms and tenant_slug:
            term_id = first_term_id
            if not term_id:
                term_id = (
                    await conn.execute(
                        text(
                            """
                            SELECT id::text FROM academic_terms
                            WHERE academic_year_id = CAST(:ay_id AS uuid)
                            ORDER BY start_date ASC
                            LIMIT 1
                            """
                        ),
                        {"ay_id": str(ay_id)},
                    )
                ).scalar_one()

            teacher_id = (
                await conn.execute(
                    text("SELECT id::text FROM users ORDER BY created_at ASC LIMIT 1")
                )
            ).scalar_one_or_none()
            if teacher_id:
                from app.modules.lms.seed_lms import seed_online_learning_suite

                await seed_online_learning_suite(
                    conn,
                    tenant_slug=tenant_slug,
                    campus_id=str(campus_id),
                    academic_term_id=str(term_id),
                    teacher_id=str(teacher_id),
                    grade_id_by_code={k: str(v) for k, v in grade_id_by_code.items()},
                )

        # Seed Yemeni University Faculties & Specializations (Phase U1) for COLLEGE_UNIVERSITY
        if canonical_inst_type == "COLLEGE_UNIVERSITY":
            from app.modules.higher_ed.catalog_seed import seed_yemeni_university_catalog

            await seed_yemeni_university_catalog(
                conn,
                campus_id=str(campus_id),
                academic_year_id=str(ay_id),
            )

        # Seed default multi-stage Approval Engine workflows (Phase E8.2: PRIVATE & PUBLIC)
        from app.modules.approvals.seed_workflows import seed_default_approval_workflows_db

        await seed_default_approval_workflows_db(
            conn,
            institution_sector=institution_sector,
            campus_id=str(campus_id),
        )

        # Seed default required-document checklists (Phase C: Migration 0022)
        has_checklists_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.document_requirement_checklists')")
            )
        ).scalar_one_or_none()
        if has_checklists_tbl:
            for target_role, cat, t_en, t_ar, is_mandatory in DEFAULT_DOCUMENT_CHECKLISTS:
                eff_en = inst_copy["admission_transcript_en"] if (target_role == "ADMISSION" and cat == "TRANSCRIPT") else t_en
                eff_ar = inst_copy["admission_transcript_ar"] if (target_role == "ADMISSION" and cat == "TRANSCRIPT") else t_ar
                await conn.execute(
                    text(
                        """
                        INSERT INTO document_requirement_checklists (
                            target_role, stage_or_grade_id, category, title_en, title_ar, is_mandatory, is_active
                        )
                        SELECT CAST(:role AS varchar(20)), NULL, CAST(:cat AS varchar(30)),
                               CAST(:ten AS varchar(200)), CAST(:tar AS varchar(200)), :mand, TRUE
                        WHERE NOT EXISTS (
                            SELECT 1 FROM document_requirement_checklists existing
                            WHERE existing.target_role = CAST(:role AS varchar(20))
                              AND existing.stage_or_grade_id IS NULL
                              AND existing.category = CAST(:cat AS varchar(30))
                              AND existing.title_en = CAST(:ten AS varchar(200))
                        )
                        """
                    ),
                    {
                        "role": target_role,
                        "cat": cat,
                        "ten": eff_en,
                        "tar": eff_ar,
                        "mand": is_mandatory,
                    },
                )

        # Seed institution-appropriate default Curriculum Framework idempotently
        has_fw_tbl = (
            await conn.execute(
                text("SELECT to_regclass('public.curriculum_frameworks')")
            )
        ).scalar_one_or_none()
        if has_fw_tbl:
            fw_def = get_institution_starter_framework(canonical_inst_type)
            await conn.execute(
                text(
                    """
                    INSERT INTO curriculum_frameworks (
                        code, framework_type, name_en, name_ar,
                        authority_name, description_en, description_ar, is_default, is_active
                    )
                    SELECT CAST(:code AS varchar(40)),
                           CAST(:fw_type AS varchar(24)),
                           CAST(:name_en AS varchar(180)),
                           CAST(:name_ar AS varchar(180)),
                           CAST(:authority AS varchar(180)),
                           :desc_en,
                           :desc_ar,
                           TRUE, TRUE
                    WHERE NOT EXISTS (
                        SELECT 1 FROM curriculum_frameworks WHERE code = CAST(:code AS varchar(40))
                    )
                    """
                ),
                {
                    "code": fw_def["code"],
                    "fw_type": fw_def["framework_type"],
                    "name_en": fw_def["name_en"],
                    "name_ar": fw_def["name_ar"],
                    "authority": fw_def["authority_name"],
                    "desc_en": fw_def["description_en"],
                    "desc_ar": fw_def["description_ar"],
                },
            )

        # Seed default bilingual Panoramic Motion & PowerPoint Slide Deck (Phase E9.1)
        if tenant_slug:
            from app.modules.admin_cms.landing_motion_schema import (
                build_default_tenant_landing_motion_config,
            )

            default_deck = build_default_tenant_landing_motion_config(
                tenant_slug,
                institution_sector=institution_sector,
                school_name_en=name_en,
                school_name_ar=name_ar,
            )
            default_sections = inst_copy["landing_sections"]
            default_contact = {
                "email": f"admissions@{tenant_slug}.{os.getenv('BASE_DOMAIN', 'edu-ye.online')}",
                "address_en": f"{name_en} — Main Campus",
                "address_ar": f"{name_ar} — الفرع الرئيسي",
            }
            hero_subtitle_en = inst_copy["hero_subtitle_en"]
            hero_subtitle_ar = inst_copy["hero_subtitle_ar"]
            about_en = inst_copy["about_en_tpl"].format(name_en=name_en, name_ar=name_ar)
            about_ar = inst_copy["about_ar_tpl"].format(name_en=name_en, name_ar=name_ar)
            existing_landing = (
                await conn.execute(
                    text("SELECT id::text FROM school_landing_pages WHERE campus_id IS NULL LIMIT 1")
                )
            ).scalar_one_or_none()
            if existing_landing:
                await conn.execute(
                    text(
                        """
                        UPDATE school_landing_pages
                        SET landing_motion_config = CASE
                                WHEN landing_motion_config IS NULL OR landing_motion_config = '{}'::jsonb
                                THEN CAST(:cfg AS jsonb)
                                ELSE landing_motion_config
                            END,
                            hero_subtitle_en = COALESCE(hero_subtitle_en, :sub_en),
                            hero_subtitle_ar = COALESCE(hero_subtitle_ar, :sub_ar),
                            about_en = COALESCE(about_en, :about_en),
                            about_ar = COALESCE(about_ar, :about_ar),
                            sections_json = CASE
                                WHEN sections_json IS NULL OR sections_json = '[]'::jsonb
                                THEN CAST(:sections AS jsonb)
                                ELSE sections_json
                            END,
                            contact_json = CASE
                                WHEN contact_json IS NULL OR contact_json = '{}'::jsonb
                                THEN CAST(:contact AS jsonb)
                                ELSE contact_json
                            END,
                            updated_at = NOW()
                        WHERE id = CAST(:id AS uuid)
                        """
                    ),
                    {
                        "id": existing_landing,
                        "cfg": json.dumps(default_deck, ensure_ascii=False),
                        "sub_en": hero_subtitle_en,
                        "sub_ar": hero_subtitle_ar,
                        "about_en": about_en,
                        "about_ar": about_ar,
                        "sections": json.dumps(default_sections, ensure_ascii=False),
                        "contact": json.dumps(default_contact, ensure_ascii=False),
                    },
                )
            else:
                await conn.execute(
                    text(
                        """
                        INSERT INTO school_landing_pages (
                            campus_id, hero_title_en, hero_title_ar,
                            hero_subtitle_en, hero_subtitle_ar,
                            about_en, about_ar, admissions_open,
                            sections_json, contact_json,
                            landing_motion_config, is_published
                        )
                        VALUES (
                            NULL, :hero_en, :hero_ar,
                            :sub_en, :sub_ar,
                            :about_en, :about_ar, TRUE,
                            CAST(:sections AS jsonb), CAST(:contact AS jsonb),
                            CAST(:cfg AS jsonb), TRUE
                        )
                        """
                    ),
                    {
                        "hero_en": name_en,
                        "hero_ar": name_ar,
                        "sub_en": hero_subtitle_en,
                        "sub_ar": hero_subtitle_ar,
                        "about_en": about_en,
                        "about_ar": about_ar,
                        "sections": json.dumps(default_sections, ensure_ascii=False),
                        "contact": json.dumps(default_contact, ensure_ascii=False),
                        "cfg": json.dumps(default_deck, ensure_ascii=False),
                    },
                )

        # Seed sector-adaptive Digital Clearance Workflow Stations (Phase P12, Migration 0041)
        has_clearance_stations = (
            await conn.execute(
                text("SELECT to_regclass('public.clearance_workflow_stations') IS NOT NULL")
            )
        ).scalar_one()
        if has_clearance_stations:
            norm_inst = normalize_institution_type(institution_type or "K12_SCHOOL")
            all_types = [
                "GRADUATION",
                "TRANSFER_OUT",
                "WITHDRAWAL",
                "TERM_COMPLETION",
                "CERTIFICATE_RELEASE",
            ]
            if norm_inst == "COLLEGE_UNIVERSITY":
                default_stations = [
                    ("LIBRARY", "المكتبة الجامعية المركزية", "Central University Library", "LIBRARIAN_STORE", "LIBRARY_LOANS", all_types, 10, True),
                    ("LABS_CUSTODY", "عهد المعامل والكلية", "Labs & Faculty Custody", "ACADEMIC_COORDINATOR", "NONE", all_types, 20, True),
                    ("TRANSPORT_DORMS", "السكن الجامعي والمواصلات", "Student Dorms & Housing", "TRANSPORT_MANAGER", "NONE", ["GRADUATION", "TRANSFER_OUT", "WITHDRAWAL"], 30, True),
                    ("CAMPUS_SECURITY", "الأمن الجامعي والبطاقات الذكية", "Campus Security & ID Cards", "SUPER_ADMIN", "SECURITY_PASSES", all_types, 40, True),
                    ("FINANCE_GL", "الشؤون المالية والرسوم الجامعية", "Student Finance & Tuition GL", "FINANCE_MANAGER", "FINANCE_BALANCE", all_types, 50, True),
                    ("ACADEMIC_REGISTRAR", "عمادة القبول والتسجيل والمرشد الأكاديمي", "Dean, Academic Advisor & Registrar", "REGISTRAR", "NONE", all_types, 60, True),
                ]
            elif norm_inst == "KINDERGARTEN_NURSERY":
                default_stations = [
                    ("LABS_CUSTODY", "عهدة وممتلكات الطفل بالروضة", "Nursery Custody & Belongings", "ACADEMIC_COORDINATOR", "NONE", all_types, 10, True),
                    ("CAMPUS_SECURITY", "إلغاء بطاقات الاستلام والأمن", "Pickup Escort Card Deactivation", "SUPER_ADMIN", "SECURITY_PASSES", ["TRANSFER_OUT", "WITHDRAWAL", "GRADUATION", "TERM_COMPLETION"], 20, True),
                    ("FINANCE_GL", "تسوية اشتراكات ورسوم الروضة", "Nursery Tuition Settlement", "FINANCE_MANAGER", "FINANCE_BALANCE", all_types, 30, True),
                    ("ACADEMIC_REGISTRAR", "اعتماد مديرة الروضة والملف", "Nursery Director Sign-Off", "REGISTRAR", "NONE", all_types, 40, True),
                ]
            elif norm_inst == "TRAINING_INSTITUTE":
                default_stations = [
                    ("LABS_CUSTODY", "عهدة معامل التدريب والأجهزة", "Training Lab & Equipment Custody", "ACADEMIC_COORDINATOR", "NONE", all_types, 10, True),
                    ("CAMPUS_SECURITY", "بطاقة المتدرب وبوابات المعهد", "Trainee Badge & Access Card", "SUPER_ADMIN", "SECURITY_PASSES", ["GRADUATION", "WITHDRAWAL", "TRANSFER_OUT"], 20, False),
                    ("FINANCE_GL", "تسوية رسوم الدورة التدريبية", "Course Fee Settlement", "FINANCE_MANAGER", "FINANCE_BALANCE", all_types, 30, True),
                    ("ACADEMIC_REGISTRAR", "اعتماد المدير الأكاديمي وإصدار الشهادة", "Academic Director & Registrar", "REGISTRAR", "NONE", all_types, 40, True),
                ]
            else:
                default_stations = [
                    ("LIBRARY", "الكتب المدرسية والمكتبة", "Textbooks & School Library", "LIBRARIAN_STORE", "LIBRARY_LOANS", all_types, 10, True),
                    ("LABS_CUSTODY", "مختبر العلوم والحاسوب", "Science & Computer Labs", "ACADEMIC_COORDINATOR", "NONE", all_types, 20, True),
                    ("TRANSPORT_DORMS", "النقل المدرسي والحافلات", "School Bus & Transport", "TRANSPORT_MANAGER", "NONE", ["TRANSFER_OUT", "WITHDRAWAL", "GRADUATION", "TERM_COMPLETION"], 30, True),
                    ("CAMPUS_SECURITY", "الأمن والبطاقة المدرسية", "Campus Security & Student ID", "SUPER_ADMIN", "SECURITY_PASSES", all_types, 40, True),
                    ("FINANCE_GL", "المحاسبة والرسوم الدراسية", "Tuition Finance & Billing", "FINANCE_MANAGER", "FINANCE_BALANCE", all_types, 50, True),
                    ("ACADEMIC_REGISTRAR", "إدارة المدرسة وشؤون الطلاب والتسجيل", "Principal & Student Registrar", "REGISTRAR", "NONE", all_types, 60, True),
                ]

            for st_code, st_ar, st_en, st_role, st_probe, st_types, st_sort, st_mand in default_stations:
                await conn.execute(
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
                        "code": st_code,
                        "ar": st_ar,
                        "en": st_en,
                        "role_code": st_role,
                        "probe": st_probe,
                        "types": json.dumps(st_types),
                        "sort_order": st_sort,
                        "is_mand": st_mand,
                    },
                )

        # Seed sector-adaptive Phase-P13 Campus Services (Transport, Barcode Library, Dorms, Clinic)
        has_p13_barcodes = (
            await conn.execute(
                text("SELECT to_regclass('public.library_barcodes') IS NOT NULL")
            )
        ).scalar_one()
        if has_p13_barcodes:
            norm_inst = normalize_institution_type(institution_type or "K12_SCHOOL")

            # 1. Realistic Transport Routes
            if norm_inst == "COLLEGE_UNIVERSITY":
                p13_routes = [
                    ("BUS-UNI-01", "خط الحرم الجامعي — الستين وحده", "Campus Shuttle — Al-Sitteen & Hadda", "YE-UNI-401", "أ. محمد العولقي", "+967-771-400101", 45, 12000, ["جولة حدة", "الستين الجنوبي", "بوابة الجامعة الرئيسية"]),
                    ("BUS-UNI-02", "خط السكن الطلابي — كلية الطب والهندسة", "Dormitory Loop — Medical & Engineering", "YE-UNI-402", "أ. سالم الحضرمي", "+967-771-400102", 36, 10000, ["سكن الطلاب", "كلية الطب", "كلية الهندسة"]),
                ]
            elif norm_inst == "KINDERGARTEN_NURSERY":
                p13_routes = [
                    ("BUS-KG-01", "حافلة الأمان الصباحية — حدة", "Safe Escort Bus — Hadda Zone", "YE-KG-101", "أ. خالد المقطري", "+967-772-100201", 18, 15000, ["حي حدة", "جولة المصباحي", "بوابة الروضة"]),
                ]
            elif norm_inst == "TRAINING_INSTITUTE":
                p13_routes = [
                    ("BUS-TRN-01", "نقل المتدربين المسائي — المركز الرئيسي", "Evening Trainee Shuttle — Main Center", "YE-TRN-201", "أ. فؤاد السقاف", "+967-773-200301", 28, 8000, ["الزبيري", "التحرير", "مقر المعهد"]),
                ]
            else:
                p13_routes = [
                    ("BUS-SCH-01", "حافلة المدرسة — خط حدة والأصبحي", "School Bus — Hadda & Al-Asbahi", "YE-SCH-301", "أ. عبدالله الشرعبي", "+967-770-300401", 32, 14000, ["الأصبحي", "حي حدة", "المدرسة الرئيسية"]),
                    ("BUS-SCH-02", "حافلة المدرسة — خط الصافية والزبيري", "School Bus — Al-Safiyah & Al-Zubairi", "YE-SCH-302", "أ. يحيى الدبعي", "+967-770-300402", 30, 14000, ["الصافية", "شارع الزبيري", "المدرسة الرئيسية"]),
                ]

            for r_code, r_ar, r_en, plate, drv_name, drv_phone, cap, fee, stops in p13_routes:
                await conn.execute(
                    text(
                        """
                        INSERT INTO transport_routes (
                            campus_id, route_code, name_ar, name_en, vehicle_plate,
                            seat_capacity, capacity, driver_name, driver_phone,
                            monthly_fee, stops_json, is_active
                        )
                        VALUES (
                            CAST(:cid AS uuid), :code, :ar, :en, :plate,
                            :cap, :cap, :dname, :dphone,
                            :fee, CAST(:stops AS jsonb), TRUE
                        )
                        ON CONFLICT (route_code) DO NOTHING
                        """
                    ),
                    {
                        "cid": str(campus_id),
                        "code": r_code,
                        "ar": r_ar,
                        "en": r_en,
                        "plate": plate,
                        "cap": cap,
                        "dname": drv_name,
                        "dphone": drv_phone,
                        "fee": fee,
                        "stops": json.dumps(stops, ensure_ascii=False),
                    },
                )

            # 2. Realistic Library Barcodes
            if norm_inst == "COLLEGE_UNIVERSITY":
                p13_barcodes = [
                    ("BC-UNI-0001", "مقدمة في الخوارزميات وهياكل البيانات", "Introduction to Algorithms (CLRS)", "QA76.9.A43"),
                    ("BC-UNI-0002", "علم التشريح السريري المعتمد", "Clinically Oriented Anatomy", "QM23.2.M66"),
                    ("BC-UNI-0003", "مبادئ المحاسبة المالية المتقدمة", "Advanced Financial Accounting", "HF5636.H69"),
                ]
            elif norm_inst == "KINDERGARTEN_NURSERY":
                p13_barcodes = [
                    ("BC-KG-0001", "قصص الحروف والألوان المصورة", "Illustrated Alphabet & Colors Stories", "PZ7.A12"),
                    ("BC-KG-0002", "رحلة الأرقام الممتعة للطفولة المبكرة", "Fun Numbers Picture Book", "QA113.F86"),
                ]
            elif norm_inst == "TRAINING_INSTITUTE":
                p13_barcodes = [
                    ("BC-TRN-0001", "الدليل العملي لشبكات سيسكو CCNA", "CCNA Practical Networking Lab Guide", "TK5105.5.C36"),
                    ("BC-TRN-0002", "مهارات المحادثة الإنجليزية للأعمال (B2)", "Business English Fluency B2 Manual", "PE1115.B87"),
                ]
            else:
                p13_barcodes = [
                    ("BC-SCH-0001", "موسوعة العلوم الحديثة للمرحلة الثانوية", "Modern High School Science Encyclopedia", "Q121.M63"),
                    ("BC-SCH-0002", "أطلس الجغرافيا والتاريخ العربي", "Atlas of Arab Geography & History", "G1019.A72"),
                    ("BC-SCH-0003", "أساسيات البرمجة والروبوتات للناشئة", "Robotics & Coding Fundamentals", "TJ211.R63"),
                ]

            for bc, t_ar, t_en, call_no in p13_barcodes:
                await conn.execute(
                    text(
                        """
                        INSERT INTO library_barcodes (barcode, title_ar, title_en, call_number, status)
                        VALUES (:bc, :ar, :en, :call_no, 'AVAILABLE')
                        ON CONFLICT (barcode) DO NOTHING
                        """
                    ),
                    {"bc": bc, "ar": t_ar, "en": t_en, "call_no": call_no},
                )

            # 3. University Dorm Rooms (only for COLLEGE_UNIVERSITY)
            if norm_inst == "COLLEGE_UNIVERSITY":
                bldg_id = (
                    await conn.execute(
                        text("SELECT id::text FROM facility_buildings ORDER BY created_at ASC LIMIT 1")
                    )
                ).scalar_one_or_none()
                p13_dorms = [
                    ("DORM-M-101", "سكن الطلاب — جناح A غرفة 101", "Men's Dorm Wing A — Room 101", "MALE_ONLY", 2, 45000),
                    ("DORM-M-102", "سكن الطلاب — جناح A غرفة 102", "Men's Dorm Wing A — Room 102", "MALE_ONLY", 3, 38000),
                    ("DORM-F-201", "سكن الطالبات — جناح B غرفة 201", "Women's Dorm Wing B — Room 201", "FEMALE_ONLY", 2, 45000),
                ]
                for d_code, d_ar, d_en, gpol, bcap, tfee in p13_dorms:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO dorm_rooms (
                                building_id, room_code, name_ar, name_en,
                                gender_policy, bed_capacity, occupied_beds, term_fee, status
                            )
                            VALUES (
                                CAST(:bid AS uuid), :code, :ar, :en,
                                :gpol, :bcap, 0, :tfee, 'OPEN'
                            )
                            ON CONFLICT (room_code) DO NOTHING
                            """
                        ),
                        {
                            "bid": bldg_id,
                            "code": d_code,
                            "ar": d_ar,
                            "en": d_en,
                            "gpol": gpol,
                            "bcap": bcap,
                            "tfee": tfee,
                        },
                    )

        # Seed sector-adaptive Phase-P14 Academic HR & Staff Contracts
        has_p14_contracts = (
            await conn.execute(
                text("SELECT to_regclass('public.hr_staff_contracts') IS NOT NULL")
            )
        ).scalar_one()
        if has_p14_contracts:
            norm_inst = normalize_institution_type(institution_type or "K12_SCHOOL")
            existing_contracts_cnt = int(
                (await conn.execute(text("SELECT COUNT(*)::int FROM hr_staff_contracts"))).scalar_one() or 0
            )
            if existing_contracts_cnt == 0:
                first_org_id = (
                    await conn.execute(
                        text("SELECT id::text FROM org_units ORDER BY created_at ASC LIMIT 1")
                    )
                ).scalar_one_or_none()
                # Prefer an instructor actively assigned to Phase-P11 timetable slots
                primary_uid = (
                    await conn.execute(
                        text(
                            """
                            SELECT instructor_user_id::text
                            FROM timetable_schedule_slots
                            WHERE instructor_user_id IS NOT NULL AND status = 'ACTIVE'
                            LIMIT 1
                            """
                        )
                    )
                ).scalar_one_or_none()
                if not primary_uid:
                    primary_uid = (
                        await conn.execute(
                            text("SELECT id::text FROM users WHERE is_active = TRUE ORDER BY created_at ASC LIMIT 1")
                        )
                    ).scalar_one_or_none()

                if primary_uid:
                    if norm_inst == "COLLEGE_UNIVERSITY":
                        ft_spec = ("CNT-FAC-001", "FACULTY", "ASST_PROFESSOR", 350000, 45000, 25000, 12, 0, 8500, 5.0, 6.0)
                        vis_spec = ("CNT-VIS-002", "FACULTY", "LECTURER", 0, 0, 15000, 0, 9500, 0, 5.0, 0.0)
                    elif norm_inst == "KINDERGARTEN_NURSERY":
                        ft_spec = ("CNT-KG-001", "CAREGIVER", "LEAD_EDUCATOR", 160000, 15000, 15000, 18, 0, 3500, 2.5, 6.0)
                        vis_spec = ("CNT-KG-VIS-002", "CAREGIVER", "ACTIVITY_SPECIALIST", 0, 0, 10000, 0, 4000, 0, 0.0, 0.0)
                    elif norm_inst == "TRAINING_INSTITUTE":
                        ft_spec = ("CNT-TRN-001", "TRAINER", "SENIOR_TRAINER", 240000, 25000, 20000, 15, 0, 6500, 5.0, 6.0)
                        vis_spec = ("CNT-TRN-VIS-002", "TRAINER", "VISITING_TRAINER", 0, 0, 10000, 0, 7500, 0, 5.0, 0.0)
                    else:
                        ft_spec = ("CNT-TCH-001", "TEACHER", "SENIOR_TEACHER", 210000, 20000, 15000, 18, 0, 4500, 3.0, 6.0)
                        vis_spec = ("CNT-TCH-VIS-002", "TEACHER", "VISITING_TEACHER", 0, 0, 10000, 0, 5000, 0, 0.0, 0.0)

                    await conn.execute(
                        text(
                            """
                            INSERT INTO hr_staff_contracts (
                                contract_number, user_id, org_unit_id,
                                employment_category, academic_rank, contract_type,
                                currency_code, base_monthly_salary, housing_allowance,
                                transport_allowance, weekly_quorum_hours,
                                hourly_rate, overload_hourly_rate,
                                tax_deduction_pct, social_insurance_pct,
                                start_date, status
                            )
                            VALUES (
                                :cnum, CAST(:uid AS uuid), CAST(:oid AS uuid),
                                :cat, :rank, 'FULL_TIME_SALARIED',
                                'YER', :base, :house, :trans, :quorum,
                                :hrate, :orate, :tax, :soc,
                                CURRENT_DATE, 'ACTIVE'
                            )
                            ON CONFLICT (contract_number) DO NOTHING
                            """
                        ),
                        {
                            "cnum": ft_spec[0],
                            "uid": primary_uid,
                            "oid": first_org_id,
                            "cat": ft_spec[1],
                            "rank": ft_spec[2],
                            "base": ft_spec[3],
                            "house": ft_spec[4],
                            "trans": ft_spec[5],
                            "quorum": ft_spec[6],
                            "hrate": ft_spec[7],
                            "orate": ft_spec[8],
                            "tax": ft_spec[9],
                            "soc": ft_spec[10],
                        },
                    )

                    second_uid = (
                        await conn.execute(
                            text(
                                """
                                SELECT id::text FROM users
                                WHERE is_active = TRUE AND id <> CAST(:pid AS uuid)
                                ORDER BY created_at ASC
                                LIMIT 1
                                """
                            ),
                            {"pid": primary_uid},
                        )
                    ).scalar_one_or_none()
                    if second_uid:
                        await conn.execute(
                            text(
                                """
                                INSERT INTO hr_staff_contracts (
                                    contract_number, user_id, org_unit_id,
                                    employment_category, academic_rank, contract_type,
                                    currency_code, base_monthly_salary, housing_allowance,
                                    transport_allowance, weekly_quorum_hours,
                                    hourly_rate, overload_hourly_rate,
                                    tax_deduction_pct, social_insurance_pct,
                                    start_date, status
                                )
                                VALUES (
                                    :cnum, CAST(:uid AS uuid), CAST(:oid AS uuid),
                                    :cat, :rank, 'VISITING_HOURLY',
                                    'YER', :base, :house, :trans, :quorum,
                                    :hrate, :orate, :tax, :soc,
                                    CURRENT_DATE, 'ACTIVE'
                                )
                                ON CONFLICT (contract_number) DO NOTHING
                                """
                            ),
                            {
                                "cnum": vis_spec[0],
                                "uid": second_uid,
                                "oid": first_org_id,
                                "cat": vis_spec[1],
                                "rank": vis_spec[2],
                                "base": vis_spec[3],
                                "house": vis_spec[4],
                                "trans": vis_spec[5],
                                "quorum": vis_spec[6],
                                "hrate": vis_spec[7],
                                "orate": vis_spec[8],
                                "tax": vis_spec[9],
                                "soc": vis_spec[10],
                            },
                        )

        # ------------------------------------------------------------------
        # Phase P15: Seed Facility Fixed Assets, Store SKUs & Sample QR Maintenance Tickets
        # ------------------------------------------------------------------
        has_p15_assets = (
            await conn.execute(
                text("SELECT to_regclass('public.facility_fixed_assets') IS NOT NULL")
            )
        ).scalar_one()
        if has_p15_assets:
            existing_assets_cnt = (
                await conn.execute(text("SELECT COUNT(*)::int FROM facility_fixed_assets"))
            ).scalar_one()
            if int(existing_assets_cnt or 0) == 0:
                first_room_id = (
                    await conn.execute(
                        text(
                            """
                            SELECT id::text FROM facility_rooms
                            WHERE is_active = TRUE
                            ORDER BY (room_type IN ('SCIENCE_LAB', 'COMPUTER_LAB')) DESC, created_at ASC
                            LIMIT 1
                            """
                        )
                    )
                ).scalar_one_or_none()
                second_room_id = (
                    await conn.execute(
                        text(
                            """
                            SELECT id::text FROM facility_rooms
                            WHERE is_active = TRUE AND id::text <> COALESCE(:fid, '')
                            ORDER BY created_at ASC
                            LIMIT 1
                            """
                        ),
                        {"fid": first_room_id or ""},
                    )
                ).scalar_one_or_none() or first_room_id

                norm_inst_p15 = normalize_institution_type(institution_type or "K12_SCHOOL")
                if norm_inst_p15 == "COLLEGE_UNIVERSITY":
                    asset_rows = [
                        ("AST-LAB-001", "SN-MIC-9001", "مجهر ضوئي بحثي متقدم", "Advanced Research Optical Microscope", "LAB_EQUIPMENT", first_room_id, "2025-09-01", 850000, 50000, 60, True),
                        ("AST-LAB-002", "SN-OSC-4420", "جهاز راسم إشارة رقمي للمعامل", "Digital Storage Oscilloscope 200MHz", "LAB_EQUIPMENT", first_room_id, "2025-10-15", 620000, 40000, 60, True),
                        ("AST-AV-003", "SN-PRJ-7712", "جهاز عرض ليزري لقاعة المحاضرات", "Lecture Hall Laser Projector 4K", "IT_AUDIOVISUAL", second_room_id, "2026-01-10", 480000, 30000, 48, False),
                    ]
                    store_rows = [
                        ("BK-CS101", "المرجع الجامعي: هياكل البيانات والخوارزميات", "University Textbook: Data Structures & Algorithms", "TEXTBOOK", 12500, 45, 10),
                        ("LAB-GLV-M", "قفازات ومعطف مختبر جامعي", "University Lab Coat & Safety Gloves Kit", "LAB_CONSUMABLE", 6500, 30, 8),
                        ("SPR-PRJ-LMP", "مصباح احتياطي لجهاز العرض الليزري", "Replacement Laser Projector Lamp Module", "MAINTENANCE_SPARE", 35000, 6, 4),
                    ]
                    ticket_spec = ("MNT-2026-0001", "PROJECTOR", "HIGH", "ضعف إضاءة جهاز العرض في قاعة المحاضرات", "تم الإبلاغ عبر مسح رمز QR المثبت على باب القاعة.")
                elif norm_inst_p15 == "KINDERGARTEN_NURSERY":
                    asset_rows = [
                        ("AST-KG-001", "SN-KG-101", "طقم مونتيسوري التعليمي الحسي", "Montessori Sensory Learning Kit", "SAFETY_MEDICAL", first_room_id, "2025-09-01", 180000, 10000, 36, True),
                        ("AST-KG-002", "SN-KG-102", "جهاز تنقية هواء لغرفة الأطفال", "HEPA Nursery Room Air Purifier", "HVAC_ELECTRICAL", second_room_id, "2026-01-05", 220000, 20000, 48, False),
                    ]
                    store_rows = [
                        ("UNI-KG-S", "الزي اليومي لرياض الأطفال (مقاس صغير)", "Nursery Daily Uniform Set (Small)", "UNIFORM", 8000, 40, 10),
                        ("KIT-KG-ART", "حقيبة الأنشطة والألوان الآمنة للأطفال", "Child-Safe Early Learning & Art Kit", "STATIONERY", 4500, 55, 12),
                    ]
                    ticket_spec = ("MNT-2026-0001", "AC_HVAC", "MEDIUM", "فحص تكييف وتنقية هواء قاعة الروضة", "بلاغ صيانة وقائية عبر رمز QR للقاعة.")
                elif norm_inst_p15 == "TRAINING_INSTITUTE":
                    asset_rows = [
                        ("AST-TRN-001", "SN-WRK-301", "حقيبة فحص الشبكات والألياف الضوئية", "Fiber & Network Diagnostics Toolkit", "LAB_EQUIPMENT", first_room_id, "2025-11-01", 450000, 30000, 48, True),
                        ("AST-TRN-002", "SN-TRN-502", "شاشة عرض تفاعلية لقاعة التدريب", "Interactive Smart Display 75-inch", "IT_AUDIOVISUAL", second_room_id, "2026-01-15", 720000, 50000, 60, False),
                    ]
                    store_rows = [
                        ("MAN-IT-01", "الحقيبة التدريبية المعتمدة لهندسة الشبكات", "Accredited Networking Workshop Manual", "TEXTBOOK", 9000, 35, 10),
                        ("SPR-HDMI-01", "كابل عرض HDMI احتياطي للقاعات", "High-Speed HDMI 2.1 Training Hall Cable", "MAINTENANCE_SPARE", 4500, 12, 5),
                    ]
                    ticket_spec = ("MNT-2026-0001", "IT_NETWORK", "HIGH", "انقطاع منفذ الشبكة في معمل التدريب", "تم الإبلاغ عبر مسح رمز QR الخاص بالقاعة.")
                else:
                    asset_rows = [
                        ("AST-SCH-001", "SN-SCI-3011", "مجهر مختبر العلوم المدرسي", "School Science Lab Binocular Microscope", "LAB_EQUIPMENT", first_room_id, "2025-09-01", 320000, 20000, 60, True),
                        ("AST-SCH-002", "SN-KIT-2044", "حقيبة تجارب الروبوتات والبرمجة", "STEM Robotics & Electronics Lab Kit", "LAB_EQUIPMENT", first_room_id, "2025-10-01", 260000, 20000, 48, True),
                        ("AST-SCH-003", "SN-PRJ-8820", "بروجكتر الفصل الذكي", "Smart Classroom Interactive Projector", "IT_AUDIOVISUAL", second_room_id, "2026-01-01", 390000, 30000, 48, False),
                    ]
                    store_rows = [
                        ("TB-SCI-G10", "كتاب العلوم المتكاملة — الصف العاشر", "Integrated Science Textbook — Grade 10", "TEXTBOOK", 4500, 80, 15),
                        ("UNI-SCH-M", "الزي المدرسي الرسمي (مقاس متوسط)", "Official School Uniform Set (Medium)", "UNIFORM", 11000, 50, 12),
                        ("SPR-AC-CAP", "مكثف تكييف احتياطي للفصول", "Classroom Split-AC Replacement Capacitor", "MAINTENANCE_SPARE", 7500, 8, 4),
                    ]
                    ticket_spec = ("MNT-2026-0001", "AC_HVAC", "MEDIUM", "تنظيف فلاتر التكييف في الفصل الدراسي", "تم فتح البلاغ عبر مسح رمز QR الخاص بالغرفة.")

                from datetime import date as _date

                seeded_first_asset_id: str | None = None
                for tag, serial, n_ar, n_en, cat, rid, pdate, cost, salvage, life_m, elig in asset_rows:
                    aid = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO facility_fixed_assets (
                                    asset_tag, serial_number, name_ar, name_en, category,
                                    room_id, purchase_date, purchase_cost, salvage_value,
                                    useful_life_months, condition_status, custody_eligible
                                )
                                VALUES (
                                    :tag, :serial, :ar, :en, :cat,
                                    CAST(:rid AS uuid), :pdate, :cost, :salvage,
                                    :life_m, 'OPERATIONAL', :elig
                                )
                                ON CONFLICT (asset_tag) DO NOTHING
                                RETURNING id::text
                                """
                            ),
                            {
                                "tag": tag,
                                "serial": serial,
                                "ar": n_ar,
                                "en": n_en,
                                "cat": cat,
                                "rid": rid,
                                "pdate": _date.fromisoformat(pdate) if pdate else None,
                                "cost": cost,
                                "salvage": salvage,
                                "life_m": life_m,
                                "elig": elig,
                            },
                        )
                    ).scalar_one_or_none()
                    if aid and seeded_first_asset_id is None:
                        seeded_first_asset_id = aid

                for sku, s_ar, s_en, s_cat, u_price, qty, reorder in store_rows:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO campus_store_items (
                                sku, name_ar, name_en, item_category,
                                unit_price, stock_on_hand, reorder_threshold, is_active
                            )
                            VALUES (
                                :sku, :ar, :en, :cat,
                                :price, :qty, :reorder, TRUE
                            )
                            ON CONFLICT (sku) DO NOTHING
                            """
                        ),
                        {
                            "sku": sku,
                            "ar": s_ar,
                            "en": s_en,
                            "cat": s_cat,
                            "price": u_price,
                            "qty": qty,
                            "reorder": reorder,
                        },
                    )

                if second_room_id:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO room_maintenance_tickets (
                                ticket_number, room_id, asset_id, issue_category,
                                priority, title, description, reported_via_qr,
                                reporter_name, status
                            )
                            VALUES (
                                :tno, CAST(:rid AS uuid), CAST(:aid AS uuid), :icat,
                                :prio, :title, :desc, TRUE,
                                'Campus Facilities Inspector', 'OPEN'
                            )
                            ON CONFLICT (ticket_number) DO NOTHING
                            """
                        ),
                        {
                            "tno": ticket_spec[0],
                            "rid": second_room_id,
                            "aid": seeded_first_asset_id,
                            "icat": ticket_spec[1],
                            "prio": ticket_spec[2],
                            "title": ticket_spec[3],
                            "desc": ticket_spec[4],
                        },
                    )

    await engine.dispose()


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python seed_tenant.py <postgresql+asyncpg://...>")
        sys.exit(1)
    asyncio.run(
        seed_tenant_database(
            tenant_db_url=sys.argv[1],
            institution_sector="PRIVATE",
            institution_type="K12",
            name_en="Demo School",
            name_ar="مدرسة تجريبية",
        )
    )
