from __future__ import annotations

import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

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
    ("2000", "Liabilities", "الخصوم والالتزامات", "LIABILITY", None),
    ("2100", "Unearned Tuition & Payroll Liabilities", "إيرادات مقدمة والتزامات الرواتب", "LIABILITY", "2000"),
    ("2200", "Taxes & Zakat Payable", "ضرائب وزكاة مستحقة", "LIABILITY", "2000"),
    ("2300", "Student Security Deposits", "تأمينات مستردة للطلاب", "LIABILITY", "2000"),
    ("3000", "Equity & Capital", "حقوق الملكية ورأس المال", "EQUITY", None),
    ("3100", "Paid-in Partner Capital", "رأس المال المدفوع للشركاء", "EQUITY", "3000"),
    ("3110", "Shareholder Contributions & Retained Surplus", "مساهمات الشركاء والفائض المحتجز", "EQUITY", "3000"),
    ("4000", "Operating Revenue", "الإيرادات التشغيلية", "REVENUE", None),
    ("4100", "Tuition Fee Revenue", "إيرادات الرسوم الدراسية", "REVENUE", "4000"),
    ("4200", "Transport & Bus Fee Revenue", "إيرادات النقل والحافلات", "REVENUE", "4000"),
    ("4300", "Books & Uniform Sales", "مبيعات الكتب والزي المدرسي", "REVENUE", "4000"),
    ("4400", "Government Capitation Grants", "المنح والدعم الحكومي", "REVENUE", "4000"),
    ("5000", "Operating Expenses", "المصروفات التشغيلية", "EXPENSE", None),
    ("5100", "Scholarships & Sibling Discounts", "المنح الدراسية وخصومات الإخوة", "EXPENSE", "5000"),
    ("5110", "Bus Drivers Wages", "أجور سائقي الباصات", "EXPENSE", "5000"),
    ("5120", "Daily Laborers & Incentives", "أجور العمال اليوميين والحوافز", "EXPENSE", "5000"),
    ("5200", "Academic & Admin Salaries", "رواتب الكادر التعليمي والإداري", "EXPENSE", "5000"),
    ("5210", "Taxes, Zakat & Licensing", "الضرائب والزكاة والتراخيص", "EXPENSE", "5000"),
    ("5300", "Consumables & Stationery", "القرطاسية والمستلزمات الاستهلاكية", "EXPENSE", "5000"),
    ("5310", "Fleet Fuel & Maintenance", "وقود وصيانة الحافلات", "EXPENSE", "5000"),
    ("5400", "Utilities & Campus Maintenance", "الكهرباء والمياه وصيانة المباني", "EXPENSE", "5000"),
]

DEFAULT_ROLES_AND_PERMISSIONS: dict[str, tuple[str, str, list[str]]] = {
    "SUPER_ADMIN": ("Institution Super Admin", "مدير النظام العام للمؤسسة", ["*"]),
    "MINISTRY_AUDITOR": (
        "Ministry / District Auditor",
        "مراقب الوزارة / المنطقة التعليمية",
        ["reports.compliance.read", "sis.students.read", "attendance.summary.read", "finance.grants.read"],
    ),
    "PRINCIPAL": (
        "Campus Principal / Dean",
        "مدير المدرسة / عميد الكلية",
        ["sis.*", "academics.*", "attendance.*", "behavior.*", "hr.attendance.read", "reports.*"],
    ),
    "REGISTRAR": (
        "Admissions & Registrar",
        "مسؤول القبول والتسجيل",
        ["sis.admissions.*", "sis.students.*", "sis.enrollments.*", "sis.transfers.*"],
    ),
    "ACCOUNTANT": (
        "Accountant / Bursar",
        "المحاسب / أمين الصندوق",
        ["finance.invoices.*", "finance.receipts.*", "finance.gl.*", "finance.scholarships.*", "hr.payroll.read"],
    ),
    "HR_MANAGER": (
        "HR & Payroll Manager",
        "مدير الموارد البشرية والرواتب",
        ["hr.staff.*", "hr.leaves.*", "hr.attendance.*", "hr.payroll.*"],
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
) -> None:
    engine = create_async_engine(tenant_db_url)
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

        await conn.execute(
            text(
                """
                INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                VALUES ('2026-2027', 'Academic Year 2026-2027', 'العام الدراسي 2026-2027', '2026-09-01', '2027-06-30', TRUE)
                ON CONFLICT (code) DO NOTHING
                """
            )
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
