from __future__ import annotations

import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.grade_matrix import CANONICAL_23_GRADES, SEPARATED_35_GRADE_MATRIX

BILINGUAL_CHART_OF_ACCOUNTS = [
    ("1000", "Assets", "الأصول", "ASSET", None),
    ("1101", "Main Cash Box", "الصندوق الرئيسي", "ASSET", "1000"),
    ("1102", "Bank Current Accounts", "الحسابات البنكية الجارية", "ASSET", "1000"),
    ("1103", "Online Payment Gateway Clearing", "تسوية بوابات الدفع الإلكتروني", "ASSET", "1000"),
    ("1150", "Custodian / Collector Clearing", "عُهد المحصلين والوسطاء", "ASSET", "1000"),
    ("1200", "Student Tuition Receivable", "ذمم الرسوم الدراسية للطلاب", "ASSET", "1000"),
    ("1210", "Ministry Grants Receivable", "ذمم المنح والمخصصات الحكومية", "ASSET", "1000"),
    ("1300", "Books & Uniforms Inventory", "مخزون الكتب والزي المدرسي", "ASSET", "1000"),
    ("1500", "Fixed Assets - IT & Equipment", "أصول ثابتة — أجهزة ومعدات", "ASSET", "1000"),
    ("1590", "Accumulated Depreciation - Fixed Assets", "مجمع إهلاك الأصول الثابتة", "ASSET", "1000"),
    ("2000", "Liabilities", "الخصوم والالتزامات", "LIABILITY", None),
    ("2010", "Accounts Payable - Vendors", "الذمم الدائنة للموردين", "LIABILITY", "2000"),
    ("2100", "Unearned Tuition Revenue", "إيرادات رسوم دراسية مقدمة", "LIABILITY", "2000"),
    ("2150", "Salaries & Wages Payable", "الرواتب والأجور المستحقة", "LIABILITY", "2000"),
    ("2200", "Taxes & Zakat Payable", "ضرائب وزكاة مستحقة", "LIABILITY", "2000"),
    ("2300", "Student Security Deposits", "تأمينات مستردة للطلاب", "LIABILITY", "2000"),
    ("3000", "Equity & Capital", "حقوق الملكية ورأس المال", "EQUITY", None),
    ("3100", "Paid-in Partner Capital", "رأس المال المدفوع للشركاء", "EQUITY", "3000"),
    ("3110", "Shareholder Contributions & Retained Surplus", "مساهمات الشركاء والفائض المحتجز", "EQUITY", "3000"),
    ("4000", "Operating Revenue", "الإيرادات التشغيلية", "REVENUE", None),
    ("4100", "Tuition Fee Revenue", "إيرادات الرسوم الدراسية", "REVENUE", "4000"),
    ("4190", "Scholarships & Discounts Contra-Revenue", "خصومات ومنح دراسية (حساب مقابل للإيراد)", "REVENUE", "4000"),
    ("4200", "Transport & Bus Fee Revenue", "إيرادات النقل والحافلات", "REVENUE", "4000"),
    ("4300", "Books & Uniform Sales", "مبيعات الكتب والزي المدرسي", "REVENUE", "4000"),
    ("4400", "Government Capitation Grants", "المنح والدعم الحكومي", "REVENUE", "4000"),
    ("4410", "Foreign Exchange Gain", "أرباح فروق العملة", "REVENUE", "4000"),
    ("5000", "Operating Expenses", "المصروفات التشغيلية", "EXPENSE", None),
    ("5050", "Cost of Goods Sold (Books & Uniforms)", "تكلفة البضاعة المباعة (الكتب والزي)", "EXPENSE", "5000"),
    ("5100", "Scholarships & Sibling Discounts", "المنح الدراسية وخصومات الإخوة", "EXPENSE", "5000"),
    ("5110", "Bus Drivers Wages", "أجور سائقي الباصات", "EXPENSE", "5000"),
    ("5120", "Daily Laborers & Incentives", "أجور العمال اليوميين والحوافز", "EXPENSE", "5000"),
    ("5200", "Academic & Admin Salaries", "رواتب الكادر التعليمي والإداري", "EXPENSE", "5000"),
    ("5210", "Taxes, Zakat & Licensing", "الضرائب والزكاة والتراخيص", "EXPENSE", "5000"),
    ("5300", "Consumables & Stationery", "القرطاسية والمستلزمات الاستهلاكية", "EXPENSE", "5000"),
    ("5310", "Fleet Fuel & Maintenance", "وقود وصيانة الحافلات", "EXPENSE", "5000"),
    ("5400", "Utilities & Campus Maintenance", "الكهرباء والمياه وصيانة المباني", "EXPENSE", "5000"),
    ("5450", "Foreign Exchange Loss", "خسائر فروق العملة", "EXPENSE", "5000"),
    ("5500", "Depreciation Expense", "مصروف إهلاك الأصول الثابتة", "EXPENSE", "5000"),
]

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
            "approvals.read",
            "approvals.decide",
        ],
    ),
    "PRINCIPAL": (
        "Campus Principal / Dean",
        "مدير المدرسة / عميد الكلية",
        [
            "sis.*",
            "academics.*",
            "attendance.*",
            "behavior.*",
            "hr.attendance.read",
            "finance.approvals.*",
            "approvals.*",
            "reports.*",
        ],
    ),
    "REGISTRAR": (
        "Admissions & Registrar",
        "مسؤول القبول والتسجيل",
        ["sis.admissions.*", "sis.students.*", "sis.enrollments.*", "sis.transfers.*", "approvals.read", "approvals.decide"],
    ),
    "FINANCE_MANAGER": (
        "Finance Manager",
        "المدير المالي",
        [
            "finance.*",
            "approvals.read",
            "approvals.decide",
            "hr.payroll.read",
            "reports.finance.*",
        ],
    ),
    "ACCOUNTANT": (
        "Accountant / Bursar",
        "المحاسب / أمين الصندوق",
        [
            "finance.invoices.*",
            "finance.receipts.*",
            "finance.gl.*",
            "finance.scholarships.*",
            "finance.ap.*",
            "finance.assets.*",
            "finance.periods.*",
            "finance.approvals.*",
            "approvals.read",
            "approvals.decide",
            "hr.payroll.read",
        ],
    ),
    "HR_MANAGER": (
        "HR & Payroll Manager",
        "مدير الموارد البشرية والرواتب",
        ["hr.staff.*", "hr.leaves.*", "hr.attendance.*", "hr.payroll.*", "approvals.read", "approvals.decide"],
    ),
    "TEACHER": (
        "Teacher / Lecturer",
        "معلم / عضو هيئة تدريس",
        ["academics.timetable.read", "academics.lessons.*", "academics.marks.write", "lms.*", "attendance.mark", "behavior.log.create"],
    ),
    "TRANSPORT_MANAGER": (
        "Transport & Fleet Officer",
        "مشرف النقل والحافلات",
        ["operations.transport.*", "attendance.bus_boarding.*"],
    ),
    "LIBRARIAN_STORE": (
        "Librarian & Storekeeper",
        "أمين المكتبة والمخازن",
        ["operations.library.*", "operations.inventory.*"],
    ),
    "PARENT": (
        "Parent / Guardian",
        "ولي الأمر",
        ["portal.children.read", "portal.invoices.read", "portal.receipts.upload", "portal.messages.*"],
    ),
    "STUDENT": (
        "Student",
        "طالب",
        ["portal.self.read", "lms.assignments.submit", "lms.quizzes.attempt"],
    ),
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

        await conn.execute(
            text(
                """
                INSERT INTO school_branding_settings (campus_id, brand_name_en, brand_name_ar)
                VALUES (NULL, :name_en, :name_ar)
                ON CONFLICT DO NOTHING
                """
            ),
            {"name_en": name_en, "name_ar": name_ar},
        )

        code_to_id: dict[str, str] = {}
        for code, acc_en, acc_ar, acc_type, parent_code in BILINGUAL_CHART_OF_ACCOUNTS:
            parent_id = code_to_id.get(parent_code) if parent_code else None
            acc_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id)
                        VALUES (:code, :name_en, :name_ar, :account_type, :parent_id)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {
                        "code": code,
                        "name_en": acc_en,
                        "name_ar": acc_ar,
                        "account_type": acc_type,
                        "parent_id": parent_id,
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

        # Seed all 23 canonical grades/programs and 35 separated grade/section entries (Pre-0 -> PhD)
        grade_id_by_code: dict[str, str] = {}
        for g in CANONICAL_23_GRADES:
            gid = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO programs_or_grades (
                            campus_id, level_type, stage_code, code, name_en, name_ar, sequence_order
                        )
                        VALUES (
                            :campus_id, :level_type, :stage_code, :code, :name_en, :name_ar, :seq
                        )
                        ON CONFLICT (campus_id, code) DO UPDATE
                        SET stage_code = EXCLUDED.stage_code,
                            name_en = EXCLUDED.name_en,
                            name_ar = EXCLUDED.name_ar,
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
                        "seq": g.sequence_order,
                    },
                )
            ).scalar_one()
            grade_id_by_code[g.code] = gid

        for sec in SEPARATED_35_GRADE_MATRIX:
            await conn.execute(
                text(
                    """
                    INSERT INTO sections (
                        campus_id, program_grade_id, academic_year_id,
                        code, name_en, name_ar, gender_scope, capacity
                    )
                    VALUES (
                        :campus_id, :pg_id, :ay_id,
                        :code, :name_en, :name_ar, :gender_scope, :capacity
                    )
                    ON CONFLICT (campus_id, program_grade_id, academic_year_id, code) DO UPDATE
                    SET gender_scope = EXCLUDED.gender_scope,
                        name_en = EXCLUDED.name_en,
                        name_ar = EXCLUDED.name_ar
                    """
                ),
                {
                    "campus_id": campus_id,
                    "pg_id": grade_id_by_code[sec.grade_code],
                    "ay_id": ay_id,
                    "code": sec.section_code,
                    "name_en": sec.section_name_en,
                    "name_ar": sec.section_name_ar,
                    "gender_scope": sec.gender_scope,
                    "capacity": sec.default_capacity,
                },
            )

        if seed_lms and tenant_slug:
            term_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO academic_terms (
                            academic_year_id, code, name_en, name_ar, start_date, end_date
                        )
                        VALUES (
                            :ay_id, 'TERM-1', 'Term 1 (2026-2027)', 'الفصل الدراسي الأول (2026-2027)',
                            '2026-09-01', '2027-01-15'
                        )
                        ON CONFLICT (academic_year_id, code) DO UPDATE
                        SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {"ay_id": ay_id},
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

        # Seed default multi-stage Approval Engine workflows (Phase E8.2: PRIVATE & PUBLIC)
        from app.modules.approvals.seed_workflows import seed_default_approval_workflows_db

        await seed_default_approval_workflows_db(
            conn,
            institution_sector=institution_sector,
            campus_id=str(campus_id),
        )

        # Seed default bilingual Panoramic Motion & PowerPoint Slide Deck (Phase E9.1)
        if tenant_slug:
            import json as _json
            from app.modules.admin_cms.landing_motion_schema import (
                build_default_tenant_landing_motion_config,
            )

            default_deck = build_default_tenant_landing_motion_config(
                tenant_slug,
                institution_sector=institution_sector,
                school_name_en=name_en,
                school_name_ar=name_ar,
            )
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
                        SET landing_motion_config = CAST(:cfg AS jsonb),
                            updated_at = NOW()
                        WHERE id = CAST(:id AS uuid)
                          AND (landing_motion_config IS NULL OR landing_motion_config = '{}'::jsonb)
                        """
                    ),
                    {"id": existing_landing, "cfg": _json.dumps(default_deck, ensure_ascii=False)},
                )
            else:
                await conn.execute(
                    text(
                        """
                        INSERT INTO school_landing_pages (
                            campus_id, hero_title_en, hero_title_ar,
                            landing_motion_config, is_published
                        )
                        VALUES (
                            NULL, :hero_en, :hero_ar,
                            CAST(:cfg AS jsonb), TRUE
                        )
                        """
                    ),
                    {
                        "hero_en": name_en,
                        "hero_ar": name_ar,
                        "cfg": _json.dumps(default_deck, ensure_ascii=False),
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
