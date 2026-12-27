"""Schema-Driven Bulk Import & Export Module Adapters (Phase A — 13 Core ERP Modules).

Defines live-DB-aware schemas, bilingual Arabic/English header auto-mapping, live Excel dropdown
lookup loaders, row-by-row constraint validation (`CREATE` / `UPDATE` / `ERROR`), atomic commit
executors (PostgreSQL upserts & balanced multi-line GL journals), and campus-scoped export queries
for all 13 Phase A modules:
  1. students_and_guardians
  2. admissions
  3. hr_staff
  4. academics_structure
  5. attendance
  6. gradebook_marks
  7. coa_accounts
  8. journal_entries
  9. fee_structures
  10. student_tuition_assignments
  11. vendors
  12. library_books
  13. inventory_items
"""
from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, hash_password

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE_RE = re.compile(r"^[A-Za-z0-9_.\-/]{1,60}$")


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    key: str
    label_en: str
    label_ar: str
    required: bool = False
    lookup_key: str | None = None
    enum_values: tuple[str, ...] | None = None
    aliases: tuple[str, ...] = ()
    example_1: str = ""
    example_2: str = ""


@dataclass(frozen=True, slots=True)
class ModuleAdapterSpec:
    module_key: str
    title_en: str
    title_ar: str
    category_en: str
    category_ar: str
    supports_zip_media: bool
    columns: tuple[ColumnSpec, ...]
    read_permission: str = "admin.import_export.read"
    write_permission: str = "admin.import_export.write"


# ------------------------------------------------------------------
# Canonical 13 Phase A Module Specifications
# ------------------------------------------------------------------
MODULE_SPECS: dict[str, ModuleAdapterSpec] = {
    "students_and_guardians": ModuleAdapterSpec(
        module_key="students_and_guardians",
        title_en="Students & Guardians",
        title_ar="الطلاب وأولياء الأمور",
        category_en="Student Information (SIS)",
        category_ar="شؤون الطلاب",
        supports_zip_media=True,
        columns=(
            ColumnSpec("admission_no", "Admission No", "رقم القيد", True, aliases=("student_code", "student_no", "رقم الطالب"), example_1="STD-2026-001", example_2="STD-2026-002"),
            ColumnSpec("full_name_en", "Student Name (EN)", "اسم الطالب (إنجليزي)", True, aliases=("student_name_en", "name_en"), example_1="Tariq Saleh Al-Harbi", example_2="Laila Mansour Al-Sharabi"),
            ColumnSpec("full_name_ar", "Student Name (AR)", "اسم الطالب (عربي)", True, aliases=("student_name_ar", "name_ar"), example_1="طارق صالح الحربي", example_2="ليلى منصور الشرعبي"),
            ColumnSpec("date_of_birth", "Date of Birth", "تاريخ الميلاد", True, aliases=("dob",), example_1="2014-05-12", example_2="2015-08-24"),
            ColumnSpec("gender", "Gender", "الجنس", True, enum_values=("MALE", "FEMALE"), example_1="MALE", example_2="FEMALE"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", False, lookup_key="campuses", aliases=("campus", "الفرع"), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("academic_year_code", "Academic Year", "السنة الدراسية", False, lookup_key="academic_years", aliases=("academic_year", "year_code"), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("grade_code", "Grade Code", "رمز الصف", False, lookup_key="grades", aliases=("program_grade_code", "grade", "الصف"), example_1="G1", example_2="G2"),
            ColumnSpec("section_code", "Section Code", "رمز الشعبة", False, lookup_key="sections", aliases=("section", "الشعبة"), example_1="G1-B", example_2="G2-G"),
            ColumnSpec("national_id", "National ID", "رقم الهوية", False, example_1="NID-100045", example_2="NID-100046"),
            ColumnSpec("status", "Status", "الحالة", False, enum_values=("ACTIVE", "TRANSFERRED", "GRADUATED", "WITHDRAWN"), example_1="ACTIVE", example_2="ACTIVE"),
            ColumnSpec("guardian_name_en", "Guardian Name (EN)", "اسم ولي الأمر (إنجليزي)", False, aliases=("parent_name_en",), example_1="Saleh Al-Harbi", example_2="Mansour Al-Sharabi"),
            ColumnSpec("guardian_name_ar", "Guardian Name (AR)", "اسم ولي الأمر (عربي)", False, aliases=("parent_name_ar",), example_1="صالح الحربي", example_2="منصور الشرعبي"),
            ColumnSpec("guardian_phone", "Guardian Phone", "هاتف ولي الأمر", False, aliases=("phone", "phone_primary"), example_1="+967771234561", example_2="+967771234562"),
            ColumnSpec("relationship", "Relationship", "صلة القرابة", False, enum_values=("FATHER", "MOTHER", "GUARDIAN", "BROTHER", "SISTER"), example_1="FATHER", example_2="FATHER"),
        ),
    ),
    "admissions": ModuleAdapterSpec(
        module_key="admissions",
        title_en="Admission Applications",
        title_ar="طلبات القبول والتسجيل",
        category_en="Student Information (SIS)",
        category_ar="شؤون الطلاب",
        supports_zip_media=False,
        columns=(
            ColumnSpec("application_no", "Application No", "رقم الطلب", True, aliases=("ref_no", "app_no"), example_1="APP-2026-101", example_2="APP-2026-102"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("academic_year_code", "Academic Year", "السنة الدراسية", True, lookup_key="academic_years", aliases=("academic_year",), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("grade_code", "Target Grade", "الصف المستهدف", True, lookup_key="grades", aliases=("target_grade",), example_1="G1", example_2="G3"),
            ColumnSpec("student_name_en", "Applicant Name (EN)", "اسم المتقدم (إنجليزي)", True, example_1="Yousef Nasser", example_2="Huda Karim"),
            ColumnSpec("student_name_ar", "Applicant Name (AR)", "اسم المتقدم (عربي)", True, example_1="يوسف ناصر", example_2="هدى كريم"),
            ColumnSpec("date_of_birth", "Date of Birth", "تاريخ الميلاد", True, example_1="2016-03-10", example_2="2014-11-20"),
            ColumnSpec("gender", "Gender", "الجنس", True, enum_values=("MALE", "FEMALE"), example_1="MALE", example_2="FEMALE"),
            ColumnSpec("status", "Status", "الحالة", False, enum_values=("INQUIRY", "APPLIED", "DOC_REVIEW", "EXAM", "ACCEPTED", "REJECTED", "ENROLLED"), example_1="APPLIED", example_2="DOC_REVIEW"),
            ColumnSpec("guardian_name", "Guardian Name", "اسم ولي الأمر", False, example_1="Nasser Ali", example_2="Karim Saeed"),
            ColumnSpec("guardian_phone", "Guardian Phone", "هاتف ولي الأمر", False, example_1="+967770001122", example_2="+967770001133"),
        ),
    ),
    "hr_staff": ModuleAdapterSpec(
        module_key="hr_staff",
        title_en="HR & Staff Directory",
        title_ar="الموارد البشرية والكادر الوظيفي",
        category_en="HR & Payroll",
        category_ar="الموارد البشرية",
        supports_zip_media=True,
        columns=(
            ColumnSpec("employee_code", "Employee Code", "الرقم الوظيفي", True, aliases=("employee_no", "staff_code"), example_1="EMP-2026-01", example_2="EMP-2026-02"),
            ColumnSpec("username", "Username", "اسم المستخدم", True, example_1="t.ahmed", example_2="t.nadia"),
            ColumnSpec("email", "Email", "البريد الإلكتروني", True, example_1="ahmed.staff@school.edu", example_2="nadia.staff@school.edu"),
            ColumnSpec("full_name_en", "Full Name (EN)", "الاسم الكامل (إنجليزي)", True, example_1="Ahmed Khaled", example_2="Nadia Omar"),
            ColumnSpec("full_name_ar", "Full Name (AR)", "الاسم الكامل (عربي)", True, example_1="أحمد خالد", example_2="نادية عمر"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("designation_en", "Designation (EN)", "المسمى الوظيفي (إنجليزي)", True, example_1="Mathematics Teacher", example_2="Science Teacher"),
            ColumnSpec("designation_ar", "Designation (AR)", "المسمى الوظيفي (عربي)", True, example_1="معلم رياضيات", example_2="معلمة علوم"),
            ColumnSpec("contract_type", "Contract Type", "نوع العقد", True, enum_values=("FULL_TIME", "PART_TIME", "ADJUNCT", "CIVIL_SERVICE"), example_1="FULL_TIME", example_2="FULL_TIME"),
            ColumnSpec("basic_salary", "Basic Salary", "الراتب الأساسي", True, example_1="650.00", example_2="620.00"),
            ColumnSpec("hire_date", "Hire Date", "تاريخ التعيين", True, example_1="2026-08-15", example_2="2026-08-20"),
            ColumnSpec("phone", "Phone", "الهاتف", False, example_1="+967771112233", example_2="+967771112244"),
            ColumnSpec("bank_iban", "Bank IBAN", "رقم الحساب البنكي", False, example_1="YE00BANK0001001", example_2="YE00BANK0001002"),
        ),
    ),
    "academics_structure": ModuleAdapterSpec(
        module_key="academics_structure",
        title_en="Academics Structure (Grades/Sections/Subjects)",
        title_ar="الهيكل الأكاديمي (الصفوف / الشعب / المواد)",
        category_en="Academics",
        category_ar="الشؤون الأكاديمية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("record_type", "Record Type", "نوع السجل", True, enum_values=("GRADE", "SECTION", "SUBJECT"), example_1="SECTION", example_2="SUBJECT"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("academic_year_code", "Academic Year", "السنة الدراسية", False, lookup_key="academic_years", aliases=("academic_year",), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("grade_code", "Grade Code", "رمز الصف", True, lookup_key="grades", example_1="G1", example_2="G1"),
            ColumnSpec("code", "Item Code", "الرمز", True, aliases=("section_code", "subject_code"), example_1="G1-C", example_2="MATH-101"),
            ColumnSpec("name_en", "Name (EN)", "الاسم (إنجليزي)", True, example_1="Grade 1 Section C", example_2="Mathematics 101"),
            ColumnSpec("name_ar", "Name (AR)", "الاسم (عربي)", True, example_1="الصف الأول - شعبة ج", example_2="الرياضيات 101"),
            ColumnSpec("level_type", "Level Type", "نوع المرحلة", False, enum_values=("K12_GRADE", "COLLEGE_PROGRAM", "UNIVERSITY_PROGRAM", "TRAINING_PROGRAM", "EARLY_CHILDHOOD"), example_1="K12_GRADE", example_2="K12_GRADE"),
            ColumnSpec("gender_scope", "Gender Scope", "نطاق الجنس", False, enum_values=("MALE", "FEMALE", "MIXED"), example_1="MIXED", example_2="MIXED"),
            ColumnSpec("capacity_or_credits", "Capacity / Credits", "السعة / الساعات", False, aliases=("capacity", "credit_hours"), example_1="30", example_2="3.0"),
        ),
    ),
    "attendance": ModuleAdapterSpec(
        module_key="attendance",
        title_en="Student Attendance",
        title_ar="حضور وغياب الطلاب",
        category_en="Academics",
        category_ar="الشؤون الأكاديمية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("admission_no", "Student Admission No", "رقم قيد الطالب", True, aliases=("student_code", "student_no"), example_1="STD-2026-001", example_2="STD-2026-002"),
            ColumnSpec("section_code", "Section Code", "رمز الشعبة", True, lookup_key="sections", aliases=("section",), example_1="G1-B", example_2="G2-G"),
            ColumnSpec("attendance_date", "Attendance Date", "تاريخ الحضور", True, aliases=("date",), example_1="2026-10-05", example_2="2026-10-05"),
            ColumnSpec("status", "Status", "حالة الحضور", True, enum_values=("PRESENT", "ABSENT", "LATE", "EXCUSED"), example_1="PRESENT", example_2="LATE"),
            ColumnSpec("check_in_method", "Check-in Method", "طريقة التحضير", False, enum_values=("MANUAL", "QR_SCAN", "BIOMETRIC", "MOBILE"), example_1="MANUAL", example_2="QR_SCAN"),
        ),
    ),
    "gradebook_marks": ModuleAdapterSpec(
        module_key="gradebook_marks",
        title_en="Gradebook & Exam Marks",
        title_ar="سجل الدرجات والاختبارات",
        category_en="Academics",
        category_ar="الشؤون الأكاديمية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("admission_no", "Student Admission No", "رقم قيد الطالب", True, aliases=("student_code", "student_no"), example_1="STD-2026-001", example_2="STD-2026-002"),
            ColumnSpec("subject_code", "Subject Code", "رمز المادة", True, aliases=("subject",), example_1="MATH-101", example_2="MATH-101"),
            ColumnSpec("exam_title", "Exam Title", "عنوان الاختبار", True, aliases=("exam", "exam_name"), example_1="Midterm Exam", example_2="Midterm Exam"),
            ColumnSpec("marks_obtained", "Marks Obtained", "الدرجة المكتسبة", True, aliases=("score", "marks"), example_1="92.5", example_2="86.0"),
            ColumnSpec("max_marks", "Max Marks", "الدرجة العظمى", False, example_1="100", example_2="100"),
            ColumnSpec("grade_letter", "Grade Letter", "التقدير", False, example_1="A", example_2="B+"),
            ColumnSpec("remarks", "Remarks", "ملاحظات", False, example_1="Excellent progress", example_2="Good participation"),
        ),
    ),
    "coa_accounts": ModuleAdapterSpec(
        module_key="coa_accounts",
        title_en="Chart of Accounts (CoA)",
        title_ar="دليل الحسابات (CoA)",
        category_en="Finance & Accounting",
        category_ar="المالية والمحاسبة",
        supports_zip_media=False,
        columns=(
            ColumnSpec("code", "Account Code", "رقم الحساب", True, aliases=("account_code", "gl_code"), example_1="5320", example_2="4350"),
            ColumnSpec("name_en", "Account Name (EN)", "اسم الحساب (إنجليزي)", True, example_1="Laboratory Supplies Expense", example_2="Activity Club Revenue"),
            ColumnSpec("name_ar", "Account Name (AR)", "اسم الحساب (عربي)", True, example_1="مصروف مستلزمات المختبر", example_2="إيرادات الأنشطة المدرسية"),
            ColumnSpec("account_type", "Account Type", "نوع الحساب", True, enum_values=("ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"), example_1="EXPENSE", example_2="REVENUE"),
            ColumnSpec("parent_code", "Parent Account Code", "الحساب الرئيسي", False, lookup_key="coa_accounts", example_1="5000", example_2="4000"),
            ColumnSpec("allow_posting", "Allow Posting", "يقبل الترحيل", False, enum_values=("TRUE", "FALSE"), example_1="TRUE", example_2="TRUE"),
            ColumnSpec("is_control_account", "Control Account", "حساب رقابي", False, enum_values=("TRUE", "FALSE"), example_1="FALSE", example_2="FALSE"),
        ),
    ),
    "journal_entries": ModuleAdapterSpec(
        module_key="journal_entries",
        title_en="Journal Entries (Multi-Line Balanced)",
        title_ar="قيود اليومية (متوازنة متعددة السطور)",
        category_en="Finance & Accounting",
        category_ar="المالية والمحاسبة",
        supports_zip_media=False,
        columns=(
            ColumnSpec("entry_ref", "Entry Group Ref", "مرجع القيد", True, aliases=("entry_no", "journal_ref"), example_1="JV-BULK-001", example_2="JV-BULK-001"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("entry_date", "Entry Date", "تاريخ القيد", True, aliases=("date",), example_1="2026-10-10", example_2="2026-10-10"),
            ColumnSpec("description", "Description", "البيان", True, example_1="Stationery cash purchase", example_2="Stationery cash purchase"),
            ColumnSpec("account_code", "GL Account Code", "رقم الحساب", True, lookup_key="coa_accounts", aliases=("gl_code", "code"), example_1="5300", example_2="1104"),
            ColumnSpec("debit", "Debit", "مدين", True, aliases=("dr",), example_1="250.00", example_2="0.00"),
            ColumnSpec("credit", "Credit", "دائن", True, aliases=("cr",), example_1="0.00", example_2="250.00"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="USD", example_2="USD"),
        ),
    ),
    "fee_structures": ModuleAdapterSpec(
        module_key="fee_structures",
        title_en="Fee Structures & Pricing",
        title_ar="هياكل الرسوم والتسعير",
        category_en="Finance & Tuition",
        category_ar="الرسوم الدراسية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("academic_year_code", "Academic Year", "السنة الدراسية", True, lookup_key="academic_years", aliases=("academic_year",), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("grade_code", "Grade Code", "رمز الصف", False, lookup_key="grades", example_1="G1", example_2="G2"),
            ColumnSpec("fee_category", "Fee Category", "فئة الرسوم", True, enum_values=("TUITION", "REGISTRATION", "TRANSPORT", "BOOKS", "UNIFORM", "ACTIVITY", "MINISTRY_CAPITATION"), example_1="TUITION", example_2="BOOKS"),
            ColumnSpec("name_en", "Fee Name (EN)", "اسم الرسوم (إنجليزي)", True, example_1="Grade 1 Annual Tuition", example_2="Grade 2 Textbooks Bundle"),
            ColumnSpec("name_ar", "Fee Name (AR)", "اسم الرسوم (عربي)", True, example_1="الرسوم الدراسية للصف الأول", example_2="حزمة كتب الصف الثاني"),
            ColumnSpec("amount", "Amount", "المبلغ", True, example_1="1200.00", example_2="150.00"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="USD", example_2="USD"),
            ColumnSpec("revenue_account_code", "Revenue Account", "حساب الإيراد", False, lookup_key="coa_accounts", example_1="4100", example_2="4300"),
            ColumnSpec("is_mandatory", "Mandatory", "إلزامي", False, enum_values=("TRUE", "FALSE"), example_1="TRUE", example_2="TRUE"),
        ),
    ),
    "student_tuition_assignments": ModuleAdapterSpec(
        module_key="student_tuition_assignments",
        title_en="Student Tuition Assignments",
        title_ar="تخصيص الرسوم والأقساط للطلاب",
        category_en="Finance & Tuition",
        category_ar="الرسوم الدراسية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("admission_no", "Student Admission No", "رقم قيد الطالب", True, aliases=("student_code", "student_no"), example_1="STD-2026-001", example_2="STD-2026-002"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("academic_year_code", "Academic Year", "السنة الدراسية", True, lookup_key="academic_years", aliases=("academic_year",), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("grade_code", "Grade Code", "رمز الصف", False, lookup_key="grades", example_1="G1", example_2="G2"),
            ColumnSpec("installment_plan_code", "Fee Plan Code", "خطة الأقساط", False, lookup_key="fee_plans", aliases=("plan_code",), example_1="PLAN-TERMLY-3", example_2="PLAN-ANNUAL-1"),
            ColumnSpec("gross_amount", "Gross Amount", "المبلغ الإجمالي", True, example_1="1200.00", example_2="1350.00"),
            ColumnSpec("discount_amount", "Discount Amount", "مبلغ الخصم", False, example_1="100.00", example_2="0.00"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="USD", example_2="USD"),
            ColumnSpec("notes", "Notes", "ملاحظات", False, example_1="Sibling discount applied", example_2="Standard annual rate"),
        ),
    ),
    "vendors": ModuleAdapterSpec(
        module_key="vendors",
        title_en="Vendors & Suppliers (AP)",
        title_ar="الموردون والذمم الدائنة",
        category_en="Finance & Procurement",
        category_ar="المالية والمشتريات",
        supports_zip_media=False,
        columns=(
            ColumnSpec("vendor_code", "Vendor Code", "رمز المورد", True, aliases=("code",), example_1="VND-101", example_2="VND-102"),
            ColumnSpec("name_en", "Vendor Name (EN)", "اسم المورد (إنجليزي)", True, example_1="National Stationery Supply", example_2="Modern Lab Equipment Co"),
            ColumnSpec("name_ar", "Vendor Name (AR)", "اسم المورد (عربي)", True, example_1="الوطنية للقرطاسية والتوريدات", example_2="شركة معدات المختبرات الحديثة"),
            ColumnSpec("tax_id", "Tax ID", "الرقم الضريبي", False, example_1="TAX-90011", example_2="TAX-90022"),
            ColumnSpec("phone", "Phone", "الهاتف", False, example_1="+9671200100", example_2="+9671200200"),
            ColumnSpec("email", "Email", "البريد الإلكتروني", False, example_1="billing@stationery.example", example_2="sales@labequip.example"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="USD", example_2="USD"),
            ColumnSpec("payment_terms_days", "Payment Terms (Days)", "مهلة السداد (أيام)", False, example_1="30", example_2="45"),
        ),
    ),
    "library_books": ModuleAdapterSpec(
        module_key="library_books",
        title_en="Library Books & Catalog",
        title_ar="كتب وفهرس المكتبة",
        category_en="Library & Operations",
        category_ar="المكتبة والعمليات",
        supports_zip_media=False,
        columns=(
            ColumnSpec("collection_code", "Collection Code", "رمز المجموعة", False, lookup_key="library_collections", example_1="GEN-LIB", example_2="SCI-LIB"),
            ColumnSpec("ddc_code", "DDC / Call No", "تصنيف ديوي", True, aliases=("call_no",), example_1="510.1", example_2="892.7"),
            ColumnSpec("isbn", "ISBN", "الرقم الدولي ISBN", False, example_1="978-0-13-110362-7", example_2="978-0-20-163361-0"),
            ColumnSpec("title_en", "Title (EN)", "العنوان (إنجليزي)", True, example_1="Foundations of Algebra", example_2="Classical Arabic Literature"),
            ColumnSpec("title_ar", "Title (AR)", "العنوان (عربي)", True, example_1="أساسيات الجبر والرياضيات", example_2="الأدب العربي الكلاسيكي"),
            ColumnSpec("author_name", "Author", "المؤلف", True, aliases=("author",), example_1="Dr. H. Al-Kindi", example_2="Prof. A. Al-Jubouri"),
            ColumnSpec("media_type", "Media Type", "نوع الوسيط", False, enum_values=("PRINT", "EBOOK_PDF", "EPUB", "AUDIO", "VIDEO"), example_1="PRINT", example_2="PRINT"),
        ),
    ),
    "inventory_items": ModuleAdapterSpec(
        module_key="inventory_items",
        title_en="Inventory & Store Items",
        title_ar="المخزون والمستودعات",
        category_en="Library & Operations",
        category_ar="المكتبة والعمليات",
        supports_zip_media=False,
        columns=(
            ColumnSpec("sku", "SKU", "رمز الصنف", True, aliases=("item_code", "code"), example_1="INV-UNI-001", example_2="INV-STA-002"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("item_category", "Category", "الفئة", True, enum_values=("UNIFORM", "TEXTBOOK", "LIBRARY_BOOK", "LAB_ASSET", "STATIONERY"), example_1="UNIFORM", example_2="STATIONERY"),
            ColumnSpec("name_en", "Item Name (EN)", "اسم الصنف (إنجليزي)", True, example_1="School Uniform Shirt (M)", example_2="Whiteboard Markers Pack"),
            ColumnSpec("name_ar", "Item Name (AR)", "اسم الصنف (عربي)", True, example_1="قميص الزي المدرسي (متوسط)", example_2="علبة أقلام سبورة"),
            ColumnSpec("quantity_on_hand", "Quantity On Hand", "الكمية المتوفرة", True, aliases=("qty", "quantity"), example_1="120", example_2="45"),
            ColumnSpec("reorder_level", "Reorder Level", "حد إعادة الطلب", False, example_1="20", example_2="10"),
            ColumnSpec("unit_price", "Unit Price", "سعر البيع", True, example_1="18.00", example_2="5.50"),
            ColumnSpec("unit_cost", "Unit Cost", "سعر التكلفة", False, example_1="11.00", example_2="3.25"),
            ColumnSpec("isbn", "ISBN (Optional)", "ISBN (اختياري)", False, example_1="", example_2=""),
        ),
    ),
    "budget_lines": ModuleAdapterSpec(
        module_key="budget_lines",
        title_en="Annual Budget Lines (12-Month Jan-Dec)",
        title_ar="بنود الموازنة السنوية (12 شهراً)",
        category_en="Finance & Budgeting",
        category_ar="المالية والموازنة التقديرية",
        supports_zip_media=False,
        columns=(
            ColumnSpec("fiscal_year_label", "Fiscal Year", "السنة المالية", True, aliases=("fiscal_year", "academic_year_code"), example_1="2026-2027", example_2="2026-2027"),
            ColumnSpec("budget_category", "Budget Category", "فئة الموازنة", True, enum_values=("REVENUE_TUITION", "PROCUREMENT_CAPEX", "PAYROLL_WAGES", "OPERATING_EXPENSES"), aliases=("category",), example_1="REVENUE_TUITION", example_2="OPERATING_EXPENSES"),
            ColumnSpec("gl_code", "GL Account Code", "رقم الحساب", True, lookup_key="coa_accounts", aliases=("account_code",), example_1="4100", example_2="5300"),
            ColumnSpec("line_name_ar", "Line Name (AR)", "اسم البند (عربي)", True, aliases=("line_description_ar", "name_ar"), example_1="الرسوم الدراسية — الصف الأول", example_2="الكهرباء والمياه والديزل"),
            ColumnSpec("line_name_en", "Line Name (EN)", "اسم البند (إنجليزي)", True, aliases=("line_description_en", "name_en"), example_1="Grade 1 Tuition Forecast", example_2="Electricity, Water & Diesel"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", False, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("grade_code", "Grade Code", "رمز الصف", False, lookup_key="grades", aliases=("program_grade_code", "program_code"), example_1="G1", example_2=""),
            ColumnSpec("gender_segment", "Gender Segment", "نطاق الجنس", False, enum_values=("ALL", "MALE", "FEMALE"), example_1="ALL", example_2="ALL"),
            ColumnSpec("planned_headcount", "Planned Headcount", "عدد الطلاب / المستفيدين", False, aliases=("headcount",), example_1="60", example_2=""),
            ColumnSpec("rate_mode", "Rate Mode", "نمط الاحتساب", False, enum_values=("DIRECT_AMOUNT", "PER_STUDENT_MONTHLY"), example_1="PER_STUDENT_MONTHLY", example_2="DIRECT_AMOUNT"),
            ColumnSpec("m1", "Jan (M1)", "يناير", False, aliases=("يناير", "jan"), example_1="25000", example_2="500000"),
            ColumnSpec("m2", "Feb (M2)", "فبراير", False, aliases=("فبراير", "feb"), example_1="25000", example_2="500000"),
            ColumnSpec("m3", "Mar (M3)", "مارس", False, aliases=("مارس", "mar"), example_1="25000", example_2="500000"),
            ColumnSpec("m4", "Apr (M4)", "أبريل", False, aliases=("أبريل", "apr"), example_1="25000", example_2="500000"),
            ColumnSpec("m5", "May (M5)", "مايو", False, aliases=("مايو", "may"), example_1="25000", example_2="500000"),
            ColumnSpec("m6", "Jun (M6)", "يونيو", False, aliases=("يونيو", "jun"), example_1="0", example_2="500000"),
            ColumnSpec("m7", "Jul (M7)", "يوليو", False, aliases=("يوليو", "jul"), example_1="0", example_2="500000"),
            ColumnSpec("m8", "Aug (M8)", "أغسطس", False, aliases=("أغسطس", "aug"), example_1="0", example_2="500000"),
            ColumnSpec("m9", "Sep (M9)", "سبتمبر", False, aliases=("سبتمبر", "sep"), example_1="25000", example_2="500000"),
            ColumnSpec("m10", "Oct (M10)", "أكتوبر", False, aliases=("أكتوبر", "oct"), example_1="25000", example_2="500000"),
            ColumnSpec("m11", "Nov (M11)", "نوفمبر", False, aliases=("نوفمبر", "nov"), example_1="25000", example_2="500000"),
            ColumnSpec("m12", "Dec (M12)", "ديسمبر", False, aliases=("ديسمبر", "dec"), example_1="25000", example_2="500000"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="YER", example_2="YER"),
            ColumnSpec("fx_rate_to_usd", "FX Rate to USD", "سعر الصرف للدولار", False, example_1="530.0000", example_2="530.0000"),
            ColumnSpec("notes", "Notes", "ملاحظات", False, example_1="", example_2=""),
        ),
    ),
    "fixed_assets": ModuleAdapterSpec(
        module_key="fixed_assets",
        title_en="Fixed Assets Register (IAS 16)",
        title_ar="سجل الأصول الثابتة والإهلاك",
        category_en="Finance & Assets",
        category_ar="المالية والأصول الثابتة",
        supports_zip_media=False,
        columns=(
            ColumnSpec("asset_tag", "Asset Tag", "رمز الأصل", True, aliases=("code", "asset_code"), example_1="FA-2026-001", example_2="FA-2026-002"),
            ColumnSpec("campus_code", "Campus Code", "رمز الفرع", True, lookup_key="campuses", aliases=("campus",), example_1="MAIN", example_2="MAIN"),
            ColumnSpec("name_en", "Asset Name (EN)", "اسم الأصل (إنجليزي)", True, example_1="Smart Classroom Interactive Board", example_2="Computer Lab Workstation Set"),
            ColumnSpec("name_ar", "Asset Name (AR)", "اسم الأصل (عربي)", True, example_1="سبورة ذكية تفاعلية", example_2="أجهزة معمل الحاسوب"),
            ColumnSpec("category", "Asset Category", "فئة الأصل", True, example_1="IT_EQUIPMENT", example_2="FURNITURE"),
            ColumnSpec("acquisition_date", "Acquisition Date", "تاريخ الاستحواذ", True, aliases=("purchase_date",), example_1="2026-09-01", example_2="2026-09-15"),
            ColumnSpec("acquisition_cost", "Acquisition Cost", "تكلفة الاستحواذ", True, aliases=("cost",), example_1="4500.00", example_2="8200.00"),
            ColumnSpec("residual_value", "Residual Value", "القيمة التخريدية", False, example_1="250.00", example_2="500.00"),
            ColumnSpec("useful_life_months", "Useful Life (Months)", "العمر الإنتاجي (أشهر)", True, aliases=("life_months",), example_1="60", example_2="60"),
            ColumnSpec("currency_code", "Currency", "العملة", False, enum_values=("YER", "USD", "SAR", "AED", "EUR"), example_1="USD", example_2="USD"),
            ColumnSpec("asset_gl_code", "Asset GL Code", "حساب الأصل", False, lookup_key="coa_accounts", example_1="1500", example_2="1500"),
            ColumnSpec("accum_depr_gl_code", "Accum. Depr GL", "حساب مجمع الإهلاك", False, lookup_key="coa_accounts", example_1="1590", example_2="1590"),
            ColumnSpec("depr_expense_gl_code", "Depr. Expense GL", "حساب مصروف الإهلاك", False, lookup_key="coa_accounts", example_1="5500", example_2="5500"),
            ColumnSpec("status", "Status", "الحالة", False, enum_values=("ACTIVE", "FULLY_DEPRECIATED", "DISPOSED"), example_1="ACTIVE", example_2="ACTIVE"),
        ),
    ),
}

MODULE_KEY_ALIASES: dict[str, str] = {
    "gl_accounts": "coa_accounts",
    "vendors_ap": "vendors",
    "employees": "hr_staff",
    "hr_employees": "hr_staff",
    "budgets": "budget_lines",
}


def resolve_canonical_module_key(module_key: str) -> str:
    key = (module_key or "").strip().lower()
    return MODULE_KEY_ALIASES.get(key, key)


def get_module_spec(
    module_key: str,
    institution_type: str | None = None,
) -> ModuleAdapterSpec:
    key = resolve_canonical_module_key(module_key)
    if key not in MODULE_SPECS:
        raise ValueError(f"Unsupported module_key '{module_key}'. Allowed: {sorted(MODULE_SPECS.keys())}")
    base_spec = MODULE_SPECS[key]
    if not institution_type:
        return base_spec
    return adapt_module_spec_for_institution(base_spec, institution_type)


def adapt_module_spec_for_institution(
    spec: ModuleAdapterSpec,
    institution_type: str | None,
) -> ModuleAdapterSpec:
    """Adapts bulk import/export titles, column headers, aliases & sample rows to `institution_type`."""
    try:
        inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    except Exception:
        inst = "K12_SCHOOL"
    if inst in {"K12_SCHOOL", "MULTI_CAMPUS_GROUP"}:
        return spec

    if inst == "COLLEGE_UNIVERSITY":
        title_overrides: dict[str, tuple[str, str]] = {
            "students_and_guardians": ("University Students & Emergency Contacts", "الطلاب الجامعيون وجهات الاتصال"),
            "academics_structure": ("Academic Structure (Programs / Cohorts / Courses)", "الهيكل الجامعي (التخصصات / المجموعات / المقررات)"),
            "attendance": ("Lecture & Course Attendance", "حضور المحاضرات والمقررات"),
            "gradebook_marks": ("Academic Gradebook & Semester Marks", "سجل الدرجات والمقررات الفصلية"),
            "hr_staff": ("Faculty & University Staff Directory", "أعضاء هيئة التدريس والكادر الجامعي"),
            "fee_structures": ("University Tuition & Credit-Hour Fees", "هياكل الرسوم الجامعية والساعات المعتمدة"),
            "student_tuition_assignments": ("Student Tuition & Credit-Hour Billing", "تخصيص الرسوم الجامعية للطلاب"),
            "library_books": ("University Library & Academic References", "المكتبة الجامعية والمراجع العلمية"),
            "inventory_items": ("University Labs & Inventory Items", "مختبرات ومستودعات الجامعة"),
            "budget_lines": ("University Annual Master Budget Lines", "بنود الموازنة التقديرية السنوية للجامعة"),
            "fixed_assets": ("University Fixed Assets & Labs Register", "الأصول الثابتة وتجهيزات المختبرات الجامعية"),
        }
        col_overrides: dict[str, dict[str, Any]] = {
            "grade_code": {
                "label_en": "Program / Major",
                "label_ar": "البرنامج / التخصص",
                "example_1": "CS-BSC",
                "example_2": "BUS-BBA",
                "extra_aliases": ("program", "major", "program_code", "major_code", "التخصص", "البرنامج"),
            },
            "section_code": {
                "label_en": "Cohort / Group",
                "label_ar": "المجموعة / القاعة",
                "example_1": "CS-BSC-G1",
                "example_2": "BUS-BBA-G1",
                "extra_aliases": ("cohort", "group", "hall", "المجموعة", "القاعة"),
            },
            "subject_code": {
                "label_en": "Course Code",
                "label_ar": "رمز المقرر",
                "example_1": "CS-101",
                "example_2": "BUS-201",
                "extra_aliases": ("course_code", "course", "المقرر", "رمز المقرر"),
            },
            "academic_year_code": {
                "label_en": "Academic Year / Semester",
                "label_ar": "العام الجامعي / الفصل",
                "extra_aliases": ("semester", "الفصل الدراسي"),
            },
            "capacity_or_credits": {
                "label_en": "Credit Hours / Capacity",
                "label_ar": "الساعات المعتمدة / السعة",
                "example_1": "50",
                "example_2": "3.0",
                "extra_aliases": ("credits", "credit_hours", "الساعات المعتمدة"),
            },
            "level_type": {
                "label_en": "Program Level",
                "label_ar": "مستوى البرنامج",
                "example_1": "UNIVERSITY_PROGRAM",
                "example_2": "UNIVERSITY_PROGRAM",
            },
            "designation_en": {
                "label_en": "Instructor / Academic Title (EN)",
                "label_ar": "الدرجة العلمية / المسمى (إنجليزي)",
                "example_1": "Assistant Professor - CS",
                "example_2": "Lecturer - Business",
                "extra_aliases": ("instructor", "faculty_title"),
            },
            "designation_ar": {
                "label_en": "Instructor / Academic Title (AR)",
                "label_ar": "عضو هيئة التدريس / المسمى (عربي)",
                "example_1": "أستاذ مساعد علوم حاسوب",
                "example_2": "محاضر إدارة أعمال",
            },
            "email": {
                "example_1": "dr.ahmed@university.edu",
                "example_2": "dr.nadia@university.edu",
            },
            "name_en": {},
            "name_ar": {},
        }
        module_col_overrides: dict[tuple[str, str], dict[str, Any]] = {
            ("academics_structure", "code"): {"label_en": "Course / Cohort Code", "label_ar": "رمز المقرر / المجموعة", "example_1": "CS-BSC-G2", "example_2": "CS-101"},
            ("academics_structure", "name_en"): {"example_1": "B.Sc. CS - Cohort 2", "example_2": "Introduction to Computer Science"},
            ("academics_structure", "name_ar"): {"example_1": "علوم الحاسوب - المجموعة 2", "example_2": "مقدمة في علوم الحاسوب"},
            ("fee_structures", "name_en"): {"example_1": "B.Sc. CS Semester Tuition", "example_2": "Computer Lab & References Fee"},
            ("fee_structures", "name_ar"): {"example_1": "الرسوم الفصلية لعلوم الحاسوب", "example_2": "رسوم المختبر والمراجع الجامعية"},
            ("inventory_items", "name_en"): {"example_1": "University Lab Coat (M)", "example_2": "Microcontroller Lab Kit"},
            ("inventory_items", "name_ar"): {"example_1": "معطف مختبر جامعي (متوسط)", "example_2": "حقيبة مختبر المتحكمات الدقيقة"},
            ("budget_lines", "line_name_ar"): {"example_1": "إيرادات الساعات المعتمدة — علوم الحاسوب", "example_2": "إيجار الحرم الجامعي والكهرباء"},
            ("budget_lines", "line_name_en"): {"example_1": "Credit-Hour Tuition — Computer Science", "example_2": "Campus Rent & Utilities"},
            ("fixed_assets", "name_en"): {"example_1": "University Chemistry Lab Analyzer", "example_2": "Campus Core Rack Server"},
            ("fixed_assets", "name_ar"): {"example_1": "جهاز تحليل للمختبر العلمي الجامعي", "example_2": "سيرفر الشبكة الجامعية الرئيسي"},
        }
    elif inst == "TRAINING_INSTITUTE":
        title_overrides = {
            "students_and_guardians": ("Trainees Directory", "دليل المتدربين"),
            "academics_structure": ("Training Structure (Programs / Cohorts / Modules)", "الهيكل التدريبي (البرامج / الدفعات / الوحدات)"),
            "attendance": ("Trainee Attendance", "حضور وغياب المتدربين"),
            "gradebook_marks": ("Assessments & Certification Scores", "تقييمات ونتائج الدورات"),
            "hr_staff": ("Trainers & Institute Staff", "المدربون وكادر المعهد"),
            "fee_structures": ("Training Course Fees", "رسوم الدورات والبرامج التدريبية"),
        }
        col_overrides = {
            "grade_code": {
                "label_en": "Training Program",
                "label_ar": "البرنامج التدريبي",
                "example_1": "IT-BOOT",
                "example_2": "ENG-PRO",
                "extra_aliases": ("training_program", "course", "الدورة", "البرنامج"),
            },
            "section_code": {
                "label_en": "Cohort / Room",
                "label_ar": "الدفعة / القاعة",
                "example_1": "IT-BOOT-C1",
                "example_2": "ENG-PRO-C1",
                "extra_aliases": ("cohort", "batch", "الدفعة", "القاعة"),
            },
            "subject_code": {
                "label_en": "Module / Course Code",
                "label_ar": "رمز الوحدة التدريبية",
                "example_1": "PY-101",
                "example_2": "ENG-201",
                "extra_aliases": ("module_code", "course_code", "الدورة"),
            },
            "level_type": {
                "label_en": "Program Type",
                "label_ar": "نوع البرنامج",
                "example_1": "TRAINING_PROGRAM",
                "example_2": "TRAINING_PROGRAM",
            },
            "designation_en": {
                "label_en": "Trainer / Role (EN)",
                "label_ar": "المدرب / المسمى (إنجليزي)",
                "example_1": "Senior IT Trainer",
                "example_2": "English Language Trainer",
            },
            "designation_ar": {
                "label_en": "Trainer / Role (AR)",
                "label_ar": "المدرب / المسمى (عربي)",
                "example_1": "مدرب برمجة وتقنية معلومات",
                "example_2": "مدرب لغة إنجليزية",
            },
        }
        module_col_overrides = {
            ("inventory_items", "item_category"): {"example_1": "LAB_ASSET", "example_2": "STATIONERY"},
            ("inventory_items", "name_en"): {"example_1": "Training Workshop Lab Kit", "example_2": "Trainee Printed Manual"},
            ("inventory_items", "name_ar"): {"example_1": "حقيبة معمل التدريب العملي", "example_2": "دليل المتدرب المطبوع"},
        }
    else:  # KINDERGARTEN_NURSERY
        title_overrides = {
            "students_and_guardians": ("Children & Parents Directory", "الأطفال وأولياء الأمور"),
            "academics_structure": ("Early Childhood Rooms & Activities", "فئات الروضة والقاعات والأنشطة"),
            "attendance": ("Daily Child Attendance", "الحضور اليومي للأطفال"),
            "hr_staff": ("Educators & Care Staff", "المعلمات وكادر الرعاية"),
            "fee_structures": ("Monthly Care & Kindergarten Fees", "رسوم الرعاية والاشتراك الشهري"),
        }
        col_overrides = {
            "grade_code": {
                "label_en": "Age Group / Level",
                "label_ar": "الفئة العمرية",
                "example_1": "KG1",
                "example_2": "TODDLER",
                "extra_aliases": ("age_group", "room_level", "الفئة العمرية"),
            },
            "section_code": {
                "label_en": "Classroom / Group",
                "label_ar": "القاعة / المجموعة",
                "example_1": "KG1-A",
                "example_2": "TODDLER-A",
                "extra_aliases": ("classroom", "room", "القاعة"),
            },
            "subject_code": {
                "label_en": "Activity Code",
                "label_ar": "رمز النشاط",
                "example_1": "ACT-PLAY",
                "example_2": "ACT-READ",
            },
            "level_type": {
                "label_en": "Stage Type",
                "label_ar": "نوع الفئة",
                "example_1": "EARLY_CHILDHOOD",
                "example_2": "EARLY_CHILDHOOD",
            },
        }
        module_col_overrides = {
            ("inventory_items", "item_category"): {"example_1": "TEXTBOOK", "example_2": "STATIONERY"},
            ("inventory_items", "name_en"): {"example_1": "Montessori Activity Kit", "example_2": "Illustrated Storybook Pack"},
            ("inventory_items", "name_ar"): {"example_1": "حقيبة أنشطة مونتيسوري", "example_2": "مجموعة القصص المصورة"},
        }

    new_title_en, new_title_ar = title_overrides.get(spec.module_key, (spec.title_en, spec.title_ar))
    adapted_cols: list[ColumnSpec] = []
    for col in spec.columns:
        ov = {**col_overrides.get(col.key, {}), **module_col_overrides.get((spec.module_key, col.key), {})}
        if not ov:
            adapted_cols.append(col)
            continue
        merged_aliases = tuple(
            dict.fromkeys(
                [
                    *col.aliases,
                    col.label_en,
                    col.label_ar,
                    *(ov.get("extra_aliases") or ()),
                ]
            )
        )
        adapted_cols.append(
            ColumnSpec(
                key=col.key,
                label_en=ov.get("label_en", col.label_en),
                label_ar=ov.get("label_ar", col.label_ar),
                required=col.required,
                lookup_key=col.lookup_key,
                enum_values=col.enum_values,
                aliases=merged_aliases,
                example_1=ov.get("example_1", col.example_1),
                example_2=ov.get("example_2", col.example_2),
            )
        )

    return ModuleAdapterSpec(
        module_key=spec.module_key,
        title_en=new_title_en,
        title_ar=new_title_ar,
        category_en=spec.category_en,
        category_ar=spec.category_ar,
        supports_zip_media=spec.supports_zip_media,
        columns=tuple(adapted_cols),
        read_permission=spec.read_permission,
        write_permission=spec.write_permission,
    )


# ------------------------------------------------------------------
# Live Tenant DB Lookups (Dropdowns + Validation Reference Maps)
# ------------------------------------------------------------------
async def load_live_tenant_lookups(
    db: AsyncSession,
    *,
    allowed_campus_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Loads live reference maps from the active tenant DB for templates & validation."""
    campus_sql = "SELECT id::text, code, name_en, name_ar FROM campuses WHERE is_active = TRUE ORDER BY code"
    campuses = [dict(r) for r in (await db.execute(text(campus_sql))).mappings().all()]
    if allowed_campus_ids is not None:
        allowed_set = {str(c).lower() for c in allowed_campus_ids}
        campuses = [c for c in campuses if c["id"].lower() in allowed_set]

    years = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    "SELECT id::text, code, name_en, name_ar, is_current FROM academic_years ORDER BY is_current DESC, code DESC"
                )
            )
        ).mappings().all()
    ]
    grades = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    "SELECT id::text, campus_id::text, code, name_en, name_ar FROM programs_or_grades ORDER BY sequence_order, code"
                )
            )
        ).mappings().all()
    ]
    sections = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT s.id::text, s.section_code, s.name_en, s.name_ar,
                           s.program_grade_id::text, s.academic_year_id::text,
                           g.code AS grade_code, g.campus_id::text AS campus_id
                    FROM sections s
                    JOIN programs_or_grades g ON g.id = s.program_grade_id
                    ORDER BY s.section_code NULLS LAST, s.name_en
                    """
                )
            )
        ).mappings().all()
    ]
    coa_accounts = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT id::text, code, name_en, name_ar, account_type, allow_posting, is_control_account
                    FROM gl_accounts
                    WHERE is_active = TRUE
                    ORDER BY code
                    """
                )
            )
        ).mappings().all()
    ]
    fee_plans = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    "SELECT id::text, code, name_en, name_ar, campus_id::text, academic_year_id::text FROM installment_plan_templates WHERE is_active = TRUE ORDER BY code"
                )
            )
        ).mappings().all()
    ]
    lib_collections = [
        dict(r)
        for r in (
            await db.execute(
                text("SELECT id::text, code, name_en, name_ar FROM library_collections WHERE is_active = TRUE ORDER BY code")
            )
        ).mappings().all()
    ]

    return {
        "campuses": campuses,
        "academic_years": years,
        "grades": grades,
        "sections": sections,
        "coa_accounts": coa_accounts,
        "fee_plans": fee_plans,
        "library_collections": lib_collections,
        "dropdown_values": {
            "campuses": [c["code"] for c in campuses],
            "academic_years": [y["code"] for y in years],
            "grades": sorted({g["code"] for g in grades}),
            "sections": sorted({(s["section_code"] or s["name_en"]) for s in sections if (s["section_code"] or s["name_en"])}),
            "coa_accounts": [a["code"] for a in coa_accounts],
            "fee_plans": [p["code"] for p in fee_plans],
            "library_collections": [c["code"] for c in lib_collections],
        },
    }


# ------------------------------------------------------------------
# Bilingual Header Auto-Mapper
# ------------------------------------------------------------------
def _normalize_header_token(raw: str) -> str:
    cleaned = (raw or "").strip().lstrip("\ufeff")
    cleaned = cleaned.replace("*", "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.lower()


def build_header_map(spec: ModuleAdapterSpec) -> dict[str, str]:
    """Maps canonical keys, English/Arabic labels, bilingual `EN | AR` headers, and aliases -> canonical key."""
    mapping: dict[str, str] = {}
    for col in spec.columns:
        candidates = [
            col.key,
            col.label_en,
            col.label_ar,
            f"{col.label_en} | {col.label_ar}",
            f"{col.label_en} * | {col.label_ar}",
            f"{col.label_en} | {col.label_ar} *",
            *col.aliases,
        ]
        for cand in candidates:
            norm = _normalize_header_token(cand)
            if norm:
                mapping[norm] = col.key
    return mapping


def normalize_row_headers(spec: ModuleAdapterSpec, raw_row: dict[str, Any]) -> dict[str, Any]:
    hmap = build_header_map(spec)
    normalized: dict[str, Any] = {}
    for raw_key, val in raw_row.items():
        if raw_key is None:
            continue
        k_str = str(raw_key)
        norm = _normalize_header_token(k_str)
        target = hmap.get(norm)
        if not target and "|" in k_str:
            for part in k_str.split("|"):
                target = hmap.get(_normalize_header_token(part))
                if target:
                    break
        if target:
            if isinstance(val, datetime):
                normalized[target] = val.date().isoformat()
            elif isinstance(val, date):
                normalized[target] = val.isoformat()
            elif val is None:
                normalized[target] = ""
            else:
                normalized[target] = str(val).strip()
    return normalized


# ------------------------------------------------------------------
# Parsing & Scalar Validators
# ------------------------------------------------------------------
def _parse_date(raw: Any) -> date | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(raw: Any) -> Decimal | None:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_bool(raw: Any, default: bool = True) -> bool | None:
    s = str(raw or "").strip().upper()
    if not s:
        return default
    if s in {"TRUE", "1", "YES", "Y", "نعم"}:
        return True
    if s in {"FALSE", "0", "NO", "N", "لا"}:
        return False
    return None


# ------------------------------------------------------------------
# Dry-Run Preview Validation Engine (Real DB Checks)
# ------------------------------------------------------------------
async def validate_preview_rows(
    db: AsyncSession,
    spec: ModuleAdapterSpec,
    raw_rows: list[dict[str, Any]],
    *,
    user: AuthenticatedUser,
    default_campus_id: str | None = None,
    default_academic_year_id: str | None = None,
) -> dict[str, Any]:
    """Validates every row against live PostgreSQL tables, FKs, campus ABAC & business rules."""
    allowed_campus_ids = None if (user.has_all_campus_access or "*" in user.permissions) else list(user.campus_ids)
    lookups = await load_live_tenant_lookups(db, allowed_campus_ids=allowed_campus_ids)

    campus_by_code = {c["code"].upper(): c["id"] for c in lookups["campuses"]}
    campus_by_id = {c["id"].lower(): c["code"] for c in lookups["campuses"]}
    default_cid = default_campus_id or (lookups["campuses"][0]["id"] if lookups["campuses"] else None)

    ay_by_code = {y["code"].upper(): y["id"] for y in lookups["academic_years"]}
    default_ayid = default_academic_year_id or (lookups["academic_years"][0]["id"] if lookups["academic_years"] else None)

    grade_by_code_global = {g["code"].upper(): g for g in lookups["grades"]}
    grade_by_campus_code = {(g["campus_id"].lower(), g["code"].upper()): g for g in lookups["grades"]}

    sec_by_code = {}
    for s in lookups["sections"]:
        if s.get("section_code"):
            sec_by_code[s["section_code"].upper()] = s
        if s.get("name_en"):
            sec_by_code.setdefault(s["name_en"].upper(), s)

    coa_by_code = {a["code"].upper(): a for a in lookups["coa_accounts"]}
    plan_by_code = {p["code"].upper(): p for p in lookups["fee_plans"]}
    coll_by_code = {c["code"].upper(): c for c in lookups["library_collections"]}

    # Preload module-specific existing keys from DB to classify CREATE vs UPDATE accurately
    existing_keys: dict[str, set[str]] = {}
    existing_students: dict[str, str] = {}
    existing_subjects: dict[str, dict[str, Any]] = {}
    existing_exams: dict[tuple[str, str], str] = {}
    open_periods: list[tuple[date, date, str | None]] = []

    mk = spec.module_key
    if mk in {"students_and_guardians", "attendance", "gradebook_marks", "student_tuition_assignments"}:
        srows = (await db.execute(text("SELECT id::text, admission_no FROM students"))).mappings().all()
        existing_students = {r["admission_no"].upper(): r["id"] for r in srows}
        existing_keys["students"] = set(existing_students.keys())
    if mk == "admissions":
        rows_db = (await db.execute(text("SELECT application_no FROM admission_applications"))).scalars().all()
        existing_keys["admissions"] = {str(x).upper() for x in rows_db}
    if mk == "hr_staff":
        rows_db = (await db.execute(text("SELECT employee_code FROM staff_profiles"))).scalars().all()
        existing_keys["hr_staff"] = {str(x).upper() for x in rows_db}
    if mk == "vendors":
        rows_db = (await db.execute(text("SELECT vendor_code FROM vendors"))).scalars().all()
        existing_keys["vendors"] = {str(x).upper() for x in rows_db}
    if mk == "inventory_items":
        rows_db = (await db.execute(text("SELECT sku FROM inventory_items"))).scalars().all()
        existing_keys["inventory_items"] = {str(x).upper() for x in rows_db}
    if mk == "fixed_assets":
        rows_db = (await db.execute(text("SELECT asset_tag FROM fixed_assets"))).scalars().all()
        existing_keys["fixed_assets"] = {str(x).upper() for x in rows_db}
    if mk == "budget_lines":
        rows_db = (
            await db.execute(text("SELECT fiscal_year_label, budget_category, line_name_ar FROM budget_lines"))
        ).mappings().all()
        existing_keys["budget_lines"] = {
            f"{str(r['fiscal_year_label']).strip()}|{str(r['budget_category']).strip().upper()}|{str(r['line_name_ar'] or '').strip()}"
            for r in rows_db
        }
    if mk == "library_books":
        rows_db = (await db.execute(text("SELECT ddc_code, isbn FROM library_items"))).mappings().all()
        existing_keys["library_isbn"] = {str(r["isbn"]).upper() for r in rows_db if r.get("isbn")}
    if mk in {"academics_structure", "gradebook_marks"}:
        sub_rows = (
            await db.execute(text("SELECT id::text, code, program_grade_id::text FROM subjects_courses"))
        ).mappings().all()
        existing_subjects = {r["code"].upper(): dict(r) for r in sub_rows}
    if mk == "gradebook_marks":
        ex_rows = (
            await db.execute(
                text(
                    """
                    SELECT e.id::text, UPPER(sc.code) AS sub_code, LOWER(e.title_en) AS t_en, LOWER(e.title_ar) AS t_ar
                    FROM exams e
                    JOIN subjects_courses sc ON sc.id = e.subject_id
                    """
                )
            )
        ).mappings().all()
        for er in ex_rows:
            existing_exams[(er["sub_code"], er["t_en"])] = er["id"]
            existing_exams[(er["sub_code"], er["t_ar"])] = er["id"]
    if mk == "journal_entries":
        fp_rows = (
            await db.execute(
                text("SELECT start_date, end_date, campus_id::text FROM fiscal_periods WHERE status = 'OPEN'")
            )
        ).mappings().all()
        open_periods = [(r["start_date"], r["end_date"], r["campus_id"]) for r in fp_rows]

    preview_rows: list[dict[str, Any]] = []
    errors_list: list[dict[str, Any]] = []
    seen_file_keys: set[str] = set()
    journal_groups: dict[str, dict[str, Any]] = {}

    def resolve_campus(row_norm: dict[str, Any], row_errs: list[tuple[str, str, str]]) -> str | None:
        raw_c = str(row_norm.get("campus_code") or "").strip().upper()
        if raw_c:
            cid = campus_by_code.get(raw_c)
            if not cid:
                row_errs.append(
                    ("campus_code", f"Unknown or unauthorized campus '{raw_c}'.", f"رمز الفرع '{raw_c}' غير موجود أو غير مصرح به.")
                )
                return None
            return cid
        if default_cid and default_cid.lower() in campus_by_id:
            return default_cid
        row_errs.append(("campus_code", "Campus is required.", "رمز الفرع مطلوب."))
        return None

    for idx, raw_row in enumerate(raw_rows, start=1):
        norm = normalize_row_headers(spec, raw_row)
        row_errs: list[tuple[str, str, str]] = []  # (field, msg_en, msg_ar)
        action = "CREATE"

        # 1. Required fields & enums
        for col in spec.columns:
            val = str(norm.get(col.key) or "").strip()
            if col.required and not val:
                row_errs.append(
                    (col.key, f"Missing required field '{col.label_en}'.", f"الحقل المطلوب '{col.label_ar}' فارغ.")
                )
            elif val and col.enum_values:
                if val.upper() not in col.enum_values:
                    row_errs.append(
                        (
                            col.key,
                            f"Invalid value '{val}' for {col.label_en}. Allowed: {', '.join(col.enum_values)}.",
                            f"قيمة غير صالحة '{val}' للحقل '{col.label_ar}'. المسموح: {', '.join(col.enum_values)}.",
                        )
                    )
                else:
                    norm[col.key] = val.upper()

        # 2. Module-specific DB & business validation
        if mk == "students_and_guardians":
            adm = str(norm.get("admission_no") or "").strip().upper()
            if adm:
                if not _CODE_RE.match(adm):
                    row_errs.append(("admission_no", "Invalid admission_no format.", "صيغة رقم القيد غير صالحة."))
                elif adm in seen_file_keys:
                    row_errs.append(("admission_no", f"Duplicate admission_no '{adm}' in file.", f"رقم القيد '{adm}' مكرر في الملف."))
                seen_file_keys.add(adm)
                if adm in existing_keys["students"]:
                    action = "UPDATE"
            if norm.get("date_of_birth") and _parse_date(norm["date_of_birth"]) is None:
                row_errs.append(("date_of_birth", "Invalid date_of_birth (expected YYYY-MM-DD).", "تاريخ الميلاد غير صالح (YYYY-MM-DD)."))
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            ay_c = str(norm.get("academic_year_code") or "").strip().upper()
            if ay_c:
                if ay_c not in ay_by_code:
                    row_errs.append(("academic_year_code", f"Unknown academic year '{ay_c}'.", f"السنة الدراسية '{ay_c}' غير موجودة."))
                else:
                    norm["_academic_year_id"] = ay_by_code[ay_c]
            else:
                norm["_academic_year_id"] = default_ayid
            g_code = str(norm.get("grade_code") or "").strip().upper()
            if g_code:
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if not g_match:
                    row_errs.append(("grade_code", f"Unknown grade_code '{g_code}'.", f"رمز الصف '{g_code}' غير موجود."))
                else:
                    norm["_grade_id"] = g_match["id"]
            s_code = str(norm.get("section_code") or "").strip().upper()
            if s_code:
                if s_code not in sec_by_code:
                    row_errs.append(("section_code", f"Unknown section_code '{s_code}'.", f"رمز الشعبة '{s_code}' غير موجود."))
                else:
                    norm["_section_id"] = sec_by_code[s_code]["id"]

        elif mk == "admissions":
            app_no = str(norm.get("application_no") or "").strip().upper()
            if app_no:
                if app_no in seen_file_keys:
                    row_errs.append(("application_no", f"Duplicate application_no '{app_no}'.", f"رقم الطلب '{app_no}' مكرر."))
                seen_file_keys.add(app_no)
                if app_no in existing_keys["admissions"]:
                    action = "UPDATE"
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            ay_c = str(norm.get("academic_year_code") or "").strip().upper()
            if ay_c and ay_c not in ay_by_code:
                row_errs.append(("academic_year_code", f"Unknown academic year '{ay_c}'.", f"السنة الدراسية '{ay_c}' غير موجودة."))
            elif ay_c:
                norm["_academic_year_id"] = ay_by_code[ay_c]
            g_code = str(norm.get("grade_code") or "").strip().upper()
            if g_code:
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if not g_match:
                    row_errs.append(("grade_code", f"Unknown grade_code '{g_code}'.", f"رمز الصف '{g_code}' غير موجود."))
                else:
                    norm["_grade_id"] = g_match["id"]
            if norm.get("date_of_birth") and _parse_date(norm["date_of_birth"]) is None:
                row_errs.append(("date_of_birth", "Invalid date_of_birth.", "تاريخ الميلاد غير صالح."))

        elif mk == "hr_staff":
            emp = str(norm.get("employee_code") or "").strip().upper()
            if emp:
                if emp in seen_file_keys:
                    row_errs.append(("employee_code", f"Duplicate employee_code '{emp}'.", f"الرقم الوظيفي '{emp}' مكرر."))
                seen_file_keys.add(emp)
                if emp in existing_keys["hr_staff"]:
                    action = "UPDATE"
            email = str(norm.get("email") or "").strip()
            if email and not _EMAIL_RE.match(email):
                row_errs.append(("email", "Invalid email format.", "صيغة البريد الإلكتروني غير صالحة."))
            sal = _parse_decimal(norm.get("basic_salary"))
            if norm.get("basic_salary") and (sal is None or sal < 0):
                row_errs.append(("basic_salary", "basic_salary must be >= 0.", "الراتب الأساسي يجب أن يكون رقماً غير سالب."))
            if norm.get("hire_date") and _parse_date(norm["hire_date"]) is None:
                row_errs.append(("hire_date", "Invalid hire_date (YYYY-MM-DD).", "تاريخ التعيين غير صالح."))
            norm["_campus_id"] = resolve_campus(norm, row_errs)

        elif mk == "academics_structure":
            rtype = str(norm.get("record_type") or "").strip().upper()
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            ay_c = str(norm.get("academic_year_code") or "").strip().upper()
            norm["_academic_year_id"] = ay_by_code.get(ay_c) if ay_c else default_ayid
            g_code = str(norm.get("grade_code") or "").strip().upper()
            item_code = str(norm.get("code") or "").strip().upper()
            if rtype == "GRADE":
                if cid and (cid.lower(), g_code) in grade_by_campus_code:
                    action = "UPDATE"
            elif rtype == "SECTION":
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if not g_match:
                    row_errs.append(("grade_code", f"Grade '{g_code}' not found for section.", f"الصف '{g_code}' غير موجود للشعبة."))
                else:
                    norm["_grade_id"] = g_match["id"]
                if item_code in sec_by_code:
                    action = "UPDATE"
                cap = _parse_decimal(norm.get("capacity_or_credits"))
                if norm.get("capacity_or_credits") and (cap is None or cap <= 0):
                    row_errs.append(("capacity_or_credits", "Capacity must be > 0.", "السعة يجب أن تكون أكبر من صفر."))
            elif rtype == "SUBJECT":
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if g_match:
                    norm["_grade_id"] = g_match["id"]
                if item_code in existing_subjects:
                    action = "UPDATE"
                cr = _parse_decimal(norm.get("capacity_or_credits"))
                if norm.get("capacity_or_credits") and (cr is None or cr <= 0):
                    row_errs.append(("capacity_or_credits", "Credit hours must be > 0.", "الساعات المعتمدة يجب أن تكون أكبر من صفر."))

        elif mk == "attendance":
            adm = str(norm.get("admission_no") or "").strip().upper()
            if adm and adm not in existing_students:
                row_errs.append(("admission_no", f"Student '{adm}' not found.", f"الطالب '{adm}' غير موجود."))
            elif adm:
                norm["_student_id"] = existing_students[adm]
            sc = str(norm.get("section_code") or "").strip().upper()
            if sc and sc not in sec_by_code:
                row_errs.append(("section_code", f"Section '{sc}' not found.", f"الشعبة '{sc}' غير موجودة."))
            elif sc:
                sec_obj = sec_by_code[sc]
                if allowed_campus_ids is not None and sec_obj["campus_id"].lower() not in {x.lower() for x in allowed_campus_ids}:
                    row_errs.append(("section_code", "Section belongs to unauthorized campus.", "الشعبة تتبع فرعاً غير مصرح به."))
                norm["_section_id"] = sec_obj["id"]
            if norm.get("attendance_date") and _parse_date(norm["attendance_date"]) is None:
                row_errs.append(("attendance_date", "Invalid attendance_date.", "تاريخ الحضور غير صالح."))
            akey = f"{adm}:{norm.get('attendance_date')}"
            if adm and norm.get("attendance_date"):
                if akey in seen_file_keys:
                    row_errs.append(("admission_no", f"Duplicate attendance entry '{akey}' in file.", f"سجل الحضور مكرر '{akey}'."))
                seen_file_keys.add(akey)

        elif mk == "gradebook_marks":
            adm = str(norm.get("admission_no") or "").strip().upper()
            if adm and adm not in existing_students:
                row_errs.append(("admission_no", f"Student '{adm}' not found.", f"الطالب '{adm}' غير موجود."))
            elif adm:
                norm["_student_id"] = existing_students[adm]
            sub_c = str(norm.get("subject_code") or "").strip().upper()
            if sub_c and sub_c not in existing_subjects:
                row_errs.append(("subject_code", f"Subject '{sub_c}' not found.", f"المادة '{sub_c}' غير موجودة."))
            elif sub_c:
                norm["_subject_id"] = existing_subjects[sub_c]["id"]
                norm["_grade_id"] = existing_subjects[sub_c]["program_grade_id"]
            marks = _parse_decimal(norm.get("marks_obtained"))
            max_m = _parse_decimal(norm.get("max_marks")) if norm.get("max_marks") else Decimal("100")
            if norm.get("marks_obtained") and (marks is None or marks < 0):
                row_errs.append(("marks_obtained", "marks_obtained must be a non-negative number.", "الدرجة يجب أن تكون رقماً غير سالب."))
            elif marks is not None and max_m is not None and marks > max_m:
                row_errs.append(("marks_obtained", f"marks_obtained ({marks}) exceeds max_marks ({max_m}).", f"الدرجة ({marks}) تتجاوز الدرجة العظمى ({max_m})."))
            etitle = str(norm.get("exam_title") or "").strip().lower()
            if sub_c and etitle and (sub_c, etitle) in existing_exams:
                norm["_exam_id"] = existing_exams[(sub_c, etitle)]

        elif mk == "coa_accounts":
            code = str(norm.get("code") or "").strip().upper()
            if code:
                if code in seen_file_keys:
                    row_errs.append(("code", f"Duplicate account code '{code}' in file.", f"رقم الحساب '{code}' مكرر في الملف."))
                seen_file_keys.add(code)
                if code in coa_by_code:
                    action = "UPDATE"
            p_code = str(norm.get("parent_code") or "").strip().upper()
            if p_code and p_code not in coa_by_code and p_code not in seen_file_keys:
                row_errs.append(("parent_code", f"Parent account '{p_code}' does not exist.", f"الحساب الرئيسي '{p_code}' غير موجود."))

        elif mk == "journal_entries":
            ref = str(norm.get("entry_ref") or "").strip().upper()
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            edate = _parse_date(norm.get("entry_date"))
            if norm.get("entry_date") and edate is None:
                row_errs.append(("entry_date", "Invalid entry_date (YYYY-MM-DD).", "تاريخ القيد غير صالح."))
            elif edate and open_periods:
                in_open = any(
                    sd <= edate <= ed and (pcid is None or cid is None or pcid.lower() == cid.lower())
                    for sd, ed, pcid in open_periods
                )
                if not in_open:
                    row_errs.append(("entry_date", f"No OPEN fiscal period covers {edate}.", f"لا توجد فترة مالية مفتوحة تغطي التاريخ {edate}."))
            acode = str(norm.get("account_code") or "").strip().upper()
            acc = coa_by_code.get(acode)
            if acode and not acc:
                row_errs.append(("account_code", f"GL account '{acode}' not found.", f"الحساب المحاسبي '{acode}' غير موجود."))
            elif acc:
                if not acc["allow_posting"]:
                    row_errs.append(("account_code", f"Account '{acode}' is a summary header and disallows posting.", f"الحساب '{acode}' حساب رئيسي لا يقبل الترحيل."))
                if acc["is_control_account"]:
                    row_errs.append(("account_code", f"Account '{acode}' is a control account and disallows manual journal posting.", f"الحساب '{acode}' حساب رقابي لا يقبل القيود اليدوية."))
                norm["_account_id"] = acc["id"]
            dr = _parse_decimal(norm.get("debit"))
            cr = _parse_decimal(norm.get("credit"))
            if dr is None or dr < 0:
                row_errs.append(("debit", "debit must be a decimal >= 0.", "المبلغ المدين يجب أن يكون رقماً غير سالب."))
            if cr is None or cr < 0:
                row_errs.append(("credit", "credit must be a decimal >= 0.", "المبلغ الدائن يجب أن يكون رقماً غير سالب."))
            if dr is not None and cr is not None:
                if (dr == 0 and cr == 0) or (dr > 0 and cr > 0):
                    row_errs.append(("debit", "Each journal line must have either debit > 0 or credit > 0 (not both).", "كل سطر قيد يجب أن يكون مديناً أو دائناً فقط."))
                if ref:
                    grp = journal_groups.setdefault(ref, {"dr": Decimal("0"), "cr": Decimal("0"), "row_indices": []})
                    grp["dr"] += dr
                    grp["cr"] += cr
                    grp["row_indices"].append(idx)

        elif mk == "fee_structures":
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            ay_c = str(norm.get("academic_year_code") or "").strip().upper()
            if ay_c and ay_c not in ay_by_code:
                row_errs.append(("academic_year_code", f"Unknown academic year '{ay_c}'.", f"السنة الدراسية '{ay_c}' غير موجودة."))
            elif ay_c:
                norm["_academic_year_id"] = ay_by_code[ay_c]
            g_code = str(norm.get("grade_code") or "").strip().upper()
            if g_code:
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if not g_match:
                    row_errs.append(("grade_code", f"Unknown grade_code '{g_code}'.", f"رمز الصف '{g_code}' غير موجود."))
                else:
                    norm["_grade_id"] = g_match["id"]
            amt = _parse_decimal(norm.get("amount"))
            if norm.get("amount") and (amt is None or amt < 0):
                row_errs.append(("amount", "amount must be >= 0.", "المبلغ يجب أن يكون رقماً غير سالب."))
            rev_c = str(norm.get("revenue_account_code") or "").strip().upper()
            if rev_c:
                if rev_c not in coa_by_code:
                    row_errs.append(("revenue_account_code", f"Unknown GL account '{rev_c}'.", f"حساب الإيراد '{rev_c}' غير موجود."))
                else:
                    norm["_revenue_account_id"] = coa_by_code[rev_c]["id"]

        elif mk == "student_tuition_assignments":
            adm = str(norm.get("admission_no") or "").strip().upper()
            if adm and adm not in existing_students:
                row_errs.append(("admission_no", f"Student '{adm}' not found.", f"الطالب '{adm}' غير موجود."))
            elif adm:
                norm["_student_id"] = existing_students[adm]
            cid = resolve_campus(norm, row_errs)
            norm["_campus_id"] = cid
            ay_c = str(norm.get("academic_year_code") or "").strip().upper()
            if ay_c and ay_c not in ay_by_code:
                row_errs.append(("academic_year_code", f"Unknown academic year '{ay_c}'.", f"السنة الدراسية '{ay_c}' غير موجودة."))
            elif ay_c:
                norm["_academic_year_id"] = ay_by_code[ay_c]
            g_code = str(norm.get("grade_code") or "").strip().upper()
            if g_code:
                g_match = (grade_by_campus_code.get((cid.lower(), g_code)) if cid else None) or grade_by_code_global.get(g_code)
                if not g_match:
                    row_errs.append(("grade_code", f"Unknown grade_code '{g_code}'.", f"رمز الصف '{g_code}' غير موجود."))
                else:
                    norm["_grade_id"] = g_match["id"]
            p_code = str(norm.get("installment_plan_code") or "").strip().upper()
            if p_code:
                if p_code not in plan_by_code:
                    row_errs.append(("installment_plan_code", f"Unknown fee plan '{p_code}'.", f"خطة الأقساط '{p_code}' غير موجودة."))
                else:
                    norm["_plan_id"] = plan_by_code[p_code]["id"]
            gross = _parse_decimal(norm.get("gross_amount"))
            disc = _parse_decimal(norm.get("discount_amount")) if norm.get("discount_amount") else Decimal("0")
            if norm.get("gross_amount") and (gross is None or gross < 0):
                row_errs.append(("gross_amount", "gross_amount must be >= 0.", "المبلغ الإجمالي يجب أن يكون >= 0."))
            if disc is None or disc < 0:
                row_errs.append(("discount_amount", "discount_amount must be >= 0.", "مبلغ الخصم يجب أن يكون >= 0."))
            elif gross is not None and disc > gross:
                row_errs.append(("discount_amount", "discount_amount cannot exceed gross_amount.", "الخصم لا يمكن أن يتجاوز المبلغ الإجمالي."))

        elif mk == "vendors":
            vcode = str(norm.get("vendor_code") or "").strip().upper()
            if vcode:
                if vcode in seen_file_keys:
                    row_errs.append(("vendor_code", f"Duplicate vendor_code '{vcode}' in file.", f"رمز المورد '{vcode}' مكرر."))
                seen_file_keys.add(vcode)
                if vcode in existing_keys["vendors"]:
                    action = "UPDATE"
            email = str(norm.get("email") or "").strip()
            if email and not _EMAIL_RE.match(email):
                row_errs.append(("email", "Invalid vendor email.", "البريد الإلكتروني للمورد غير صالح."))
            terms = _parse_decimal(norm.get("payment_terms_days"))
            if norm.get("payment_terms_days") and (terms is None or terms < 0):
                row_errs.append(("payment_terms_days", "payment_terms_days must be >= 0.", "مهلة السداد يجب أن تكون >= 0."))

        elif mk == "library_books":
            cc = str(norm.get("collection_code") or "").strip().upper()
            if cc and cc in coll_by_code:
                norm["_collection_id"] = coll_by_code[cc]["id"]
            elif cc:
                norm["_new_collection_code"] = cc
            isbn = str(norm.get("isbn") or "").strip().upper()
            if isbn and isbn in existing_keys.get("library_isbn", set()):
                action = "UPDATE"

        elif mk == "inventory_items":
            sku = str(norm.get("sku") or "").strip().upper()
            if sku:
                if sku in seen_file_keys:
                    row_errs.append(("sku", f"Duplicate SKU '{sku}' in file.", f"رمز الصنف '{sku}' مكرر."))
                seen_file_keys.add(sku)
                if sku in existing_keys["inventory_items"]:
                    action = "UPDATE"
            norm["_campus_id"] = resolve_campus(norm, row_errs)
            qty = _parse_decimal(norm.get("quantity_on_hand"))
            if norm.get("quantity_on_hand") and (qty is None or qty != int(qty)):
                row_errs.append(("quantity_on_hand", "quantity_on_hand must be an integer.", "الكمية يجب أن تكون عدداً صحيحاً."))
            up = _parse_decimal(norm.get("unit_price"))
            if norm.get("unit_price") and (up is None or up < 0):
                row_errs.append(("unit_price", "unit_price must be >= 0.", "سعر البيع يجب أن يكون >= 0."))
            uc = _parse_decimal(norm.get("unit_cost"))
            if norm.get("unit_cost") and (uc is None or uc < 0):
                row_errs.append(("unit_cost", "unit_cost must be >= 0.", "سعر التكلفة يجب أن يكون >= 0."))

        elif mk == "budget_lines":
            norm["_campus_id"] = resolve_campus(norm, row_errs)
            fy_lbl = str(norm.get("fiscal_year_label") or "").strip() or "2026-2027"
            bcat = str(norm.get("budget_category") or "OPERATING_EXPENSES").strip().upper()
            nar = str(norm.get("line_name_ar") or "").strip()
            bkey = f"{fy_lbl}|{bcat}|{nar}"
            if nar:
                if bkey in seen_file_keys:
                    row_errs.append(("line_name_ar", f"Duplicate budget line '{nar}' in file.", f"بند الموازنة '{nar}' مكرر في الملف."))
                seen_file_keys.add(bkey)
                if bkey in existing_keys.get("budget_lines", set()):
                    action = "UPDATE"
            glc = str(norm.get("gl_code") or "").strip().upper()
            if glc and glc in coa_by_code:
                norm["_gl_account_id"] = coa_by_code[glc]["id"]
            gcode = str(norm.get("grade_code") or "").strip().upper()
            if gcode and gcode in grade_by_code_global:
                norm["_program_grade_id"] = grade_by_code_global[gcode]["id"]
            if norm.get("planned_headcount"):
                hc = _parse_decimal(norm.get("planned_headcount"))
                if hc is None or hc < 0 or hc != int(hc):
                    row_errs.append(("planned_headcount", "planned_headcount must be a non-negative integer.", "عدد الطلاب يجب أن يكون عدداً صحيحاً موجباً."))
            for m_num in range(1, 13):
                mk_col = f"m{m_num}"
                if norm.get(mk_col):
                    mv = _parse_decimal(norm.get(mk_col))
                    if mv is None or mv < 0:
                        row_errs.append((mk_col, f"{mk_col} must be >= 0.", f"قيمة الشهر {m_num} يجب أن تكون >= 0."))

        elif mk == "fixed_assets":
            atag = str(norm.get("asset_tag") or "").strip().upper()
            if atag:
                if atag in seen_file_keys:
                    row_errs.append(("asset_tag", f"Duplicate asset_tag '{atag}' in file.", f"رمز الأصل '{atag}' مكرر."))
                seen_file_keys.add(atag)
                if atag in existing_keys.get("fixed_assets", set()):
                    action = "UPDATE"
            norm["_campus_id"] = resolve_campus(norm, row_errs)
            acq_d = _parse_date(norm.get("acquisition_date"))
            if norm.get("acquisition_date") and acq_d is None:
                row_errs.append(("acquisition_date", "Invalid acquisition_date (YYYY-MM-DD).", "تاريخ الاستحواذ غير صالح (YYYY-MM-DD)."))
            acost = _parse_decimal(norm.get("acquisition_cost"))
            if norm.get("acquisition_cost") and (acost is None or acost <= 0):
                row_errs.append(("acquisition_cost", "acquisition_cost must be > 0.", "تكلفة الاستحواذ يجب أن تكون أكبر من 0."))
            rval = _parse_decimal(norm.get("residual_value")) if norm.get("residual_value") else Decimal("0")
            if rval is None or rval < 0:
                row_errs.append(("residual_value", "residual_value must be >= 0.", "القيمة التخريدية يجب أن تكون >= 0."))
            elif acost is not None and rval > acost:
                row_errs.append(("residual_value", "residual_value cannot exceed acquisition_cost.", "القيمة التخريدية لا يمكن أن تتجاوز تكلفة الاستحواذ."))
            ulife = _parse_decimal(norm.get("useful_life_months"))
            if norm.get("useful_life_months") and (ulife is None or ulife <= 0 or ulife != int(ulife)):
                row_errs.append(("useful_life_months", "useful_life_months must be a positive integer.", "العمر الإنتاجي بالأشهر يجب أن يكون عدداً صحيحاً موجباً."))

        row_status = "ERROR" if row_errs else action
        for f, men, mar in row_errs:
            errors_list.append({"row_index": idx, "field": f, "message_en": men, "message_ar": mar})

        preview_rows.append(
            {
                "row_index": idx,
                "status": row_status,
                "data": {k: v for k, v in norm.items() if not k.startswith("_")},
                "resolved": {k: v for k, v in norm.items() if k.startswith("_")},
                "errors": [{"field": f, "message_en": men, "message_ar": mar} for f, men, mar in row_errs],
            }
        )

    # Post-pass for multi-line balanced journal entries (DR == CR per entry_ref)
    if mk == "journal_entries":
        row_by_idx = {r["row_index"]: r for r in preview_rows}
        for ref, grp in journal_groups.items():
            if len(grp["row_indices"]) < 2 or grp["dr"] != grp["cr"] or grp["dr"] <= 0:
                men = f"Journal '{ref}' is unbalanced (DR={grp['dr']}, CR={grp['cr']}) or has < 2 lines."
                mar = f"القيد '{ref}' غير متوازن (مدين={grp['dr']}، دائن={grp['cr']}) أو يحتوي على أقل من سطرين."
                for ridx in grp["row_indices"]:
                    r_obj = row_by_idx[ridx]
                    r_obj["status"] = "ERROR"
                    r_obj["errors"].append({"field": "entry_ref", "message_en": men, "message_ar": mar})
                    errors_list.append({"row_index": ridx, "field": "entry_ref", "message_en": men, "message_ar": mar})

    total_rows = len(preview_rows)
    error_rows = sum(1 for r in preview_rows if r["status"] == "ERROR")
    valid_rows = total_rows - error_rows
    create_count = sum(1 for r in preview_rows if r["status"] == "CREATE")
    update_count = sum(1 for r in preview_rows if r["status"] == "UPDATE")

    return {
        "module_key": mk,
        "total_rows": total_rows,
        "valid_rows": valid_rows,
        "error_rows": error_rows,
        "create_count": create_count,
        "update_count": update_count,
        "rows": preview_rows,
        "errors": errors_list,
    }


# ------------------------------------------------------------------
# Atomic Commit Executor (All 13 Modules + ZIP Media Attachment)
# ------------------------------------------------------------------
async def commit_preview_rows(
    db: AsyncSession,
    spec: ModuleAdapterSpec,
    preview_rows: list[dict[str, Any]],
    *,
    actor_user_id: str | None,
    mode: str = "all_or_nothing",
) -> dict[str, Any]:
    """Commits validated rows into live PostgreSQL tables inside an atomic transaction."""
    mk = spec.module_key
    created_count = 0
    updated_count = 0
    skipped_count = 0
    runtime_errors: list[dict[str, Any]] = []

    valid_rows = [r for r in preview_rows if r.get("status") in {"CREATE", "UPDATE"}]
    if mode == "all_or_nothing" and len(valid_rows) != len(preview_rows):
        return {
            "status": "ROLLED_BACK",
            "created_count": 0,
            "updated_count": 0,
            "skipped_count": len(preview_rows),
            "runtime_errors": [{"message_en": "All-or-nothing commit rejected due to validation errors."}],
        }

    # Special grouped commit for multi-line balanced journal_entries
    if mk == "journal_entries":
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in valid_rows:
            ref = str(r["data"].get("entry_ref") or "").strip().upper()
            grouped.setdefault(ref, []).append(r)

        for ref, lines in grouped.items():
            # Verify group is balanced even after skip_errors filtering
            tot_dr = sum((_parse_decimal(l["data"].get("debit")) or Decimal("0")) for l in lines)
            tot_cr = sum((_parse_decimal(l["data"].get("credit")) or Decimal("0")) for l in lines)
            if len(lines) < 2 or tot_dr != tot_cr or tot_dr <= 0:
                if mode == "all_or_nothing":
                    raise ValueError(f"Journal group '{ref}' unbalanced during commit (DR={tot_dr}, CR={tot_cr}).")
                skipped_count += len(lines)
                continue

            first = lines[0]
            cid = first["resolved"]["_campus_id"]
            edate = _parse_date(first["data"]["entry_date"])
            desc = first["data"]["description"]
            entry_no = f"JV-BLK-{ref[:18]}-{uuid4().hex[:4].upper()}"
            je_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO journal_entries (
                            entry_no, campus_id, entry_date, reference_type, description,
                            status, created_by, adjustment_type
                        )
                        VALUES (
                            :entry_no, CAST(:cid AS uuid), :edate, 'MANUAL', :desc,
                            'DRAFT', CAST(:uid AS uuid), 'STANDARD'
                        )
                        RETURNING id::text
                        """
                    ),
                    {"entry_no": entry_no, "cid": cid, "edate": edate, "desc": desc, "uid": actor_user_id},
                )
            ).scalar_one()

            for ln in lines:
                dr = _parse_decimal(ln["data"].get("debit")) or Decimal("0")
                cr = _parse_decimal(ln["data"].get("credit")) or Decimal("0")
                curr = (ln["data"].get("currency_code") or "USD").upper()
                amt = dr if dr > 0 else cr
                await db.execute(
                    text(
                        """
                        INSERT INTO journal_lines (
                            journal_entry_id, account_id, debit, credit,
                            currency_code, fx_rate_used, base_currency_amount
                        )
                        VALUES (
                            CAST(:je AS uuid), CAST(:acc AS uuid), :dr, :cr,
                            :curr, 1.0, :base_amt
                        )
                        """
                    ),
                    {
                        "je": je_id,
                        "acc": ln["resolved"]["_account_id"],
                        "dr": dr,
                        "cr": cr,
                        "curr": curr,
                        "base_amt": amt,
                    },
                )
            created_count += 1

        return {
            "status": "COMPLETED",
            "created_count": created_count,
            "updated_count": updated_count,
            "skipped_count": skipped_count + (len(preview_rows) - len(valid_rows)),
            "runtime_errors": runtime_errors,
        }

    # Standard row-by-row commit (using SAVEPOINT per row in skip_errors mode)
    for r in preview_rows:
        if r.get("status") not in {"CREATE", "UPDATE"}:
            skipped_count += 1
            continue
        data = r["data"]
        res = r.get("resolved") or {}
        try:
            async with db.begin_nested():
                is_update = await _commit_single_row(db, mk, data, res, actor_user_id=actor_user_id)
            if is_update:
                updated_count += 1
            else:
                created_count += 1
        except Exception as exc:
            if mode == "all_or_nothing":
                raise
            skipped_count += 1
            runtime_errors.append(
                {
                    "row_index": r.get("row_index"),
                    "message_en": str(exc)[:300],
                    "message_ar": f"خطأ أثناء حفظ السطر: {str(exc)[:200]}",
                }
            )

    return {
        "status": "COMPLETED",
        "created_count": created_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "runtime_errors": runtime_errors,
    }


async def _commit_single_row(
    db: AsyncSession,
    mk: str,
    d: dict[str, Any],
    res: dict[str, Any],
    *,
    actor_user_id: str | None,
) -> bool:
    """Commits a single normalized row. Returns True if UPDATE, False if CREATE."""
    if mk == "students_and_guardians":
        adm = d["admission_no"].strip().upper()
        dob = _parse_date(d["date_of_birth"])
        gender = d["gender"].upper()
        st = (d.get("status") or "ACTIVE").upper()
        existing_id = (
            await db.execute(text("SELECT id::text FROM students WHERE UPPER(admission_no) = :adm LIMIT 1"), {"adm": adm})
        ).scalar_one_or_none()

        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE students
                    SET full_name_en = :en, full_name_ar = :ar, date_of_birth = :dob,
                        gender = :gender, national_id = COALESCE(:nid, national_id),
                        status = :st, updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "en": d["full_name_en"],
                    "ar": d["full_name_ar"],
                    "dob": dob,
                    "gender": gender,
                    "nid": d.get("national_id") or None,
                    "st": st,
                },
            )
            student_id = existing_id
            was_update = True
        else:
            qr_tok = f"QR-{adm}-{secrets.token_hex(4).upper()}"
            student_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            admission_no, national_id, full_name_en, full_name_ar,
                            date_of_birth, gender, qr_badge_token, status
                        )
                        VALUES (:adm, :nid, :en, :ar, :dob, :gender, :qr, :st)
                        RETURNING id::text
                        """
                    ),
                    {
                        "adm": adm,
                        "nid": d.get("national_id") or None,
                        "en": d["full_name_en"],
                        "ar": d["full_name_ar"],
                        "dob": dob,
                        "gender": gender,
                        "qr": qr_tok,
                        "st": st,
                    },
                )
            ).scalar_one()
            was_update = False

        # Optional Enrollment upsert
        if res.get("_campus_id") and res.get("_academic_year_id") and res.get("_grade_id"):
            enr_exists = (
                await db.execute(
                    text(
                        """
                        SELECT id::text FROM student_enrollments
                        WHERE student_id = CAST(:sid AS uuid) AND academic_year_id = CAST(:ay AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"sid": student_id, "ay": res["_academic_year_id"]},
                )
            ).scalar_one_or_none()
            if enr_exists:
                await db.execute(
                    text(
                        """
                        UPDATE student_enrollments
                        SET campus_id = CAST(:cid AS uuid),
                            program_grade_id = CAST(:gid AS uuid),
                            section_id = CAST(:sec AS uuid)
                        WHERE id = CAST(:eid AS uuid)
                        """
                    ),
                    {
                        "eid": enr_exists,
                        "cid": res["_campus_id"],
                        "gid": res["_grade_id"],
                        "sec": res.get("_section_id"),
                    },
                )
            else:
                await db.execute(
                    text(
                        """
                        INSERT INTO student_enrollments (
                            student_id, campus_id, academic_year_id, program_grade_id, section_id
                        )
                        VALUES (
                            CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                            CAST(:gid AS uuid), CAST(:sec AS uuid)
                        )
                        """
                    ),
                    {
                        "sid": student_id,
                        "cid": res["_campus_id"],
                        "ay": res["_academic_year_id"],
                        "gid": res["_grade_id"],
                        "sec": res.get("_section_id"),
                    },
                )

        # Optional Guardian link
        g_phone = (d.get("guardian_phone") or "").strip()
        g_en = (d.get("guardian_name_en") or d.get("guardian_name_ar") or "").strip()
        g_ar = (d.get("guardian_name_ar") or g_en).strip()
        if g_phone and g_en:
            gid = (
                await db.execute(
                    text("SELECT id::text FROM guardians WHERE phone_primary = :ph LIMIT 1"),
                    {"ph": g_phone},
                )
            ).scalar_one_or_none()
            if not gid:
                gid = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO guardians (full_name_en, full_name_ar, phone_primary)
                            VALUES (:en, :ar, :ph)
                            RETURNING id::text
                            """
                        ),
                        {"en": g_en, "ar": g_ar, "ph": g_phone},
                    )
                ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO student_guardians (student_id, guardian_id, relationship, is_financial_sponsor)
                    VALUES (CAST(:sid AS uuid), CAST(:gid AS uuid), :rel, TRUE)
                    ON CONFLICT (student_id, guardian_id) DO NOTHING
                    """
                ),
                {"sid": student_id, "gid": gid, "rel": (d.get("relationship") or "GUARDIAN").upper()},
            )
        return was_update

    if mk == "admissions":
        app_no = d["application_no"].strip().upper()
        dob = _parse_date(d["date_of_birth"])
        g_info = json.dumps(
            {"name": d.get("guardian_name") or "", "phone": d.get("guardian_phone") or ""},
            ensure_ascii=False,
        )
        existing_id = (
            await db.execute(
                text("SELECT id::text FROM admission_applications WHERE UPPER(application_no) = :no LIMIT 1"),
                {"no": app_no},
            )
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE admission_applications
                    SET student_name_en = :en, student_name_ar = :ar, date_of_birth = :dob,
                        gender = :gender, status = :st, guardian_info = CAST(:ginfo AS jsonb),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "en": d["student_name_en"],
                    "ar": d["student_name_ar"],
                    "dob": dob,
                    "gender": d["gender"].upper(),
                    "st": (d.get("status") or "APPLIED").upper(),
                    "ginfo": g_info,
                },
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO admission_applications (
                    application_no, campus_id, target_academic_year_id, target_program_grade_id,
                    student_name_en, student_name_ar, date_of_birth, gender,
                    guardian_info, status, status_tracking_token
                )
                VALUES (
                    :no, CAST(:cid AS uuid), CAST(:ay AS uuid), CAST(:gid AS uuid),
                    :en, :ar, :dob, :gender,
                    CAST(:ginfo AS jsonb), :st, :trk
                )
                """
            ),
            {
                "no": app_no,
                "cid": res["_campus_id"],
                "ay": res["_academic_year_id"],
                "gid": res["_grade_id"],
                "en": d["student_name_en"],
                "ar": d["student_name_ar"],
                "dob": dob,
                "gender": d["gender"].upper(),
                "ginfo": g_info,
                "st": (d.get("status") or "APPLIED").upper(),
                "trk": f"TRK-{secrets.token_hex(6).upper()}",
            },
        )
        return False

    if mk == "hr_staff":
        emp = d["employee_code"].strip().upper()
        existing = (
            await db.execute(
                text("SELECT id::text, user_id::text FROM staff_profiles WHERE UPPER(employee_code) = :emp LIMIT 1"),
                {"emp": emp},
            )
        ).mappings().first()
        sal = _parse_decimal(d["basic_salary"]) or Decimal("0")
        hdate = _parse_date(d["hire_date"])
        if existing:
            await db.execute(
                text(
                    """
                    UPDATE users
                    SET full_name_en = :en, full_name_ar = :ar, phone = COALESCE(:ph, phone), updated_at = NOW()
                    WHERE id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": existing["user_id"], "en": d["full_name_en"], "ar": d["full_name_ar"], "ph": d.get("phone") or None},
            )
            await db.execute(
                text(
                    """
                    UPDATE staff_profiles
                    SET campus_id = CAST(:cid AS uuid), designation_en = :den, designation_ar = :dar,
                        contract_type = :ct, basic_salary = :sal, hire_date = :hd,
                        bank_iban = COALESCE(:iban, bank_iban)
                    WHERE id = CAST(:sid AS uuid)
                    """
                ),
                {
                    "sid": existing["id"],
                    "cid": res["_campus_id"],
                    "den": d["designation_en"],
                    "dar": d["designation_ar"],
                    "ct": d["contract_type"].upper(),
                    "sal": sal,
                    "hd": hdate,
                    "iban": d.get("bank_iban") or None,
                },
            )
            return True

        uname = d["username"].strip().lower()
        u_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO users (username, email, phone, password_hash, full_name_en, full_name_ar, is_active)
                    VALUES (:u, :e, :ph, :pw, :en, :ar, TRUE)
                    ON CONFLICT (username) DO UPDATE SET full_name_en = EXCLUDED.full_name_en
                    RETURNING id::text
                    """
                ),
                {
                    "u": uname,
                    "e": d["email"].strip().lower(),
                    "ph": d.get("phone") or None,
                    "pw": hash_password(f"Tmp#{secrets.token_hex(6)}"),
                    "en": d["full_name_en"],
                    "ar": d["full_name_ar"],
                },
            )
        ).scalar_one()
        await db.execute(
            text(
                """
                INSERT INTO staff_profiles (
                    user_id, campus_id, employee_code, designation_en, designation_ar,
                    contract_type, basic_salary, bank_iban, hire_date, is_active
                )
                VALUES (
                    CAST(:uid AS uuid), CAST(:cid AS uuid), :emp, :den, :dar,
                    :ct, :sal, :iban, :hd, TRUE
                )
                """
            ),
            {
                "uid": u_id,
                "cid": res["_campus_id"],
                "emp": emp,
                "den": d["designation_en"],
                "dar": d["designation_ar"],
                "ct": d["contract_type"].upper(),
                "sal": sal,
                "iban": d.get("bank_iban") or None,
                "hd": hdate,
            },
        )
        return False

    if mk == "academics_structure":
        rtype = d["record_type"].upper()
        cid = res["_campus_id"]
        code = d["code"].strip().upper()
        if rtype == "GRADE":
            existing_id = (
                await db.execute(
                    text("SELECT id::text FROM programs_or_grades WHERE campus_id = CAST(:cid AS uuid) AND UPPER(code) = :c LIMIT 1"),
                    {"cid": cid, "c": d["grade_code"].strip().upper()},
                )
            ).scalar_one_or_none()
            if existing_id:
                await db.execute(
                    text("UPDATE programs_or_grades SET name_en = :en, name_ar = :ar WHERE id = CAST(:id AS uuid)"),
                    {"id": existing_id, "en": d["name_en"], "ar": d["name_ar"]},
                )
                return True
            await db.execute(
                text(
                    """
                    INSERT INTO programs_or_grades (campus_id, level_type, code, name_en, name_ar, sequence_order)
                    VALUES (CAST(:cid AS uuid), :lt, :c, :en, :ar, 50)
                    """
                ),
                {"cid": cid, "lt": (d.get("level_type") or "K12_GRADE").upper(), "c": d["grade_code"].strip().upper(), "en": d["name_en"], "ar": d["name_ar"]},
            )
            return False

        if rtype == "SECTION":
            cap = int(_parse_decimal(d.get("capacity_or_credits")) or 30)
            existing_id = (
                await db.execute(
                    text(
                        """
                        SELECT id::text FROM sections
                        WHERE program_grade_id = CAST(:gid AS uuid)
                          AND academic_year_id = CAST(:ay AS uuid)
                          AND UPPER(section_code) = :sc
                        LIMIT 1
                        """
                    ),
                    {"gid": res["_grade_id"], "ay": res["_academic_year_id"], "sc": code},
                )
            ).scalar_one_or_none()
            if existing_id:
                await db.execute(
                    text("UPDATE sections SET name_en = :en, name_ar = :ar, capacity = :cap WHERE id = CAST(:id AS uuid)"),
                    {"id": existing_id, "en": d["name_en"], "ar": d["name_ar"], "cap": cap},
                )
                return True
            await db.execute(
                text(
                    """
                    INSERT INTO sections (program_grade_id, academic_year_id, section_code, name_en, name_ar, gender_scope, capacity)
                    VALUES (CAST(:gid AS uuid), CAST(:ay AS uuid), :sc, :en, :ar, :gs, :cap)
                    """
                ),
                {
                    "gid": res["_grade_id"],
                    "ay": res["_academic_year_id"],
                    "sc": code,
                    "en": d["name_en"],
                    "ar": d["name_ar"],
                    "gs": (d.get("gender_scope") or "MIXED").upper(),
                    "cap": cap,
                },
            )
            return False

        # SUBJECT
        credits = _parse_decimal(d.get("capacity_or_credits")) or Decimal("3.0")
        existing_id = (
            await db.execute(text("SELECT id::text FROM subjects_courses WHERE UPPER(code) = :c LIMIT 1"), {"c": code})
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text("UPDATE subjects_courses SET name_en = :en, name_ar = :ar, credit_hours = :cr WHERE id = CAST(:id AS uuid)"),
                {"id": existing_id, "en": d["name_en"], "ar": d["name_ar"], "cr": credits},
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO subjects_courses (program_grade_id, code, name_en, name_ar, credit_hours)
                VALUES (CAST(:gid AS uuid), :c, :en, :ar, :cr)
                """
            ),
            {"gid": res.get("_grade_id"), "c": code, "en": d["name_en"], "ar": d["name_ar"], "cr": credits},
        )
        return False

    if mk == "attendance":
        adate = _parse_date(d["attendance_date"])
        existing_id = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM student_attendance
                    WHERE student_id = CAST(:sid AS uuid) AND attendance_date = :dt AND timetable_slot_id IS NULL
                    LIMIT 1
                    """
                ),
                {"sid": res["_student_id"], "dt": adate},
            )
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text("UPDATE student_attendance SET status = :st, updated_at = NOW() WHERE id = CAST(:id AS uuid)"),
                {"id": existing_id, "st": d["status"].upper()},
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO student_attendance (
                    student_id, section_id, attendance_date, status, check_in_method, recorded_by
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:sec AS uuid), :dt, :st, :meth, CAST(:uid AS uuid)
                )
                """
            ),
            {
                "sid": res["_student_id"],
                "sec": res["_section_id"],
                "dt": adate,
                "st": d["status"].upper(),
                "meth": (d.get("check_in_method") or "MANUAL").upper(),
                "uid": actor_user_id,
            },
        )
        return False

    if mk == "gradebook_marks":
        exam_id = res.get("_exam_id")
        if not exam_id:
            # Find or create matching exam under current academic term
            term_id = (
                await db.execute(text("SELECT id::text FROM academic_terms ORDER BY start_date DESC LIMIT 1"))
            ).scalar_one_or_none()
            if not term_id:
                ay_id = (
                    await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC LIMIT 1"))
                ).scalar_one()
                term_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO academic_terms (academic_year_id, name_en, name_ar, start_date, end_date, weight_percent)
                            VALUES (CAST(:ay AS uuid), 'Term 1', 'الفصل الأول', DATE '2026-09-01', DATE '2027-01-15', 50)
                            RETURNING id::text
                            """
                        ),
                        {"ay": ay_id},
                    )
                ).scalar_one()
            grade_id = res.get("_grade_id") or (
                await db.execute(text("SELECT id::text FROM programs_or_grades ORDER BY sequence_order ASC LIMIT 1"))
            ).scalar_one()
            max_m = _parse_decimal(d.get("max_marks")) or Decimal("100")
            exam_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO exams (academic_term_id, program_grade_id, subject_id, title_en, title_ar, max_marks, weight_percent)
                        VALUES (CAST(:tid AS uuid), CAST(:gid AS uuid), CAST(:sub AS uuid), :title, :title, :mm, 100)
                        RETURNING id::text
                        """
                    ),
                    {"tid": term_id, "gid": grade_id, "sub": res["_subject_id"], "title": d["exam_title"], "mm": max_m},
                )
            ).scalar_one()

        marks = _parse_decimal(d["marks_obtained"]) or Decimal("0")
        existing_id = (
            await db.execute(
                text("SELECT id::text FROM exam_results WHERE exam_id = CAST(:eid AS uuid) AND student_id = CAST(:sid AS uuid) LIMIT 1"),
                {"eid": exam_id, "sid": res["_student_id"]},
            )
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE exam_results
                    SET marks_obtained = :m, grade_letter = COALESCE(:gl, grade_letter),
                        remarks = COALESCE(:rem, remarks), updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {"id": existing_id, "m": marks, "gl": d.get("grade_letter") or None, "rem": d.get("remarks") or None},
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO exam_results (exam_id, student_id, marks_obtained, grade_letter, remarks, entered_by)
                VALUES (CAST(:eid AS uuid), CAST(:sid AS uuid), :m, :gl, :rem, CAST(:uid AS uuid))
                """
            ),
            {
                "eid": exam_id,
                "sid": res["_student_id"],
                "m": marks,
                "gl": d.get("grade_letter") or None,
                "rem": d.get("remarks") or None,
                "uid": actor_user_id,
            },
        )
        return False

    if mk == "coa_accounts":
        code = d["code"].strip().upper()
        parent_id = None
        if d.get("parent_code"):
            parent_id = (
                await db.execute(text("SELECT id::text FROM gl_accounts WHERE UPPER(code) = :p LIMIT 1"), {"p": d["parent_code"].strip().upper()})
            ).scalar_one_or_none()
        allow_post = _parse_bool(d.get("allow_posting"), default=True)
        is_ctrl = _parse_bool(d.get("is_control_account"), default=False)
        existing_id = (
            await db.execute(text("SELECT id::text FROM gl_accounts WHERE UPPER(code) = :c LIMIT 1"), {"c": code})
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE gl_accounts
                    SET name_en = :en, name_ar = :ar, parent_id = COALESCE(CAST(:pid AS uuid), parent_id),
                        allow_posting = :ap, is_control_account = :ic
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {"id": existing_id, "en": d["name_en"], "ar": d["name_ar"], "pid": parent_id, "ap": allow_post, "ic": is_ctrl},
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting, is_control_account)
                VALUES (:c, :en, :ar, :at, CAST(:pid AS uuid), :ap, :ic)
                """
            ),
            {"c": code, "en": d["name_en"], "ar": d["name_ar"], "at": d["account_type"].upper(), "pid": parent_id, "ap": allow_post, "ic": is_ctrl},
        )
        return False

    if mk == "fee_structures":
        amt = _parse_decimal(d["amount"]) or Decimal("0")
        curr = (d.get("currency_code") or "USD").upper()
        mand = _parse_bool(d.get("is_mandatory"), default=True)
        await db.execute(
            text(
                """
                INSERT INTO fee_structures (
                    campus_id, academic_year_id, program_grade_id, fee_category,
                    name_en, name_ar, amount, currency_code, revenue_account_id, is_mandatory
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:ay AS uuid), CAST(:gid AS uuid), :cat,
                    :en, :ar, :amt, :curr, CAST(:rev AS uuid), :mand
                )
                """
            ),
            {
                "cid": res["_campus_id"],
                "ay": res["_academic_year_id"],
                "gid": res.get("_grade_id"),
                "cat": d["fee_category"].upper(),
                "en": d["name_en"],
                "ar": d["name_ar"],
                "amt": amt,
                "curr": curr,
                "rev": res.get("_revenue_account_id"),
                "mand": mand,
            },
        )
        return False

    if mk == "student_tuition_assignments":
        gross = _parse_decimal(d["gross_amount"]) or Decimal("0")
        disc = _parse_decimal(d.get("discount_amount")) or Decimal("0")
        net = max(Decimal("0"), gross - disc)
        curr = (d.get("currency_code") or "USD").upper()
        await db.execute(
            text(
                """
                INSERT INTO student_tuition_assignments (
                    student_id, campus_id, academic_year_id, program_grade_id, installment_plan_id,
                    gross_amount, discount_amount, net_amount, currency_code,
                    fx_rate_used, base_currency_amount, status, notes, created_by
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid), CAST(:gid AS uuid),
                    CAST(:pid AS uuid), :gross, :disc, :net, :curr,
                    1.0, :net, 'ACTIVE', :notes, CAST(:uid AS uuid)
                )
                """
            ),
            {
                "sid": res["_student_id"],
                "cid": res["_campus_id"],
                "ay": res["_academic_year_id"],
                "gid": res.get("_grade_id"),
                "pid": res.get("_plan_id"),
                "gross": gross,
                "disc": disc,
                "net": net,
                "curr": curr,
                "notes": d.get("notes") or None,
                "uid": actor_user_id,
            },
        )
        return False

    if mk == "vendors":
        vcode = d["vendor_code"].strip().upper()
        terms = int(_parse_decimal(d.get("payment_terms_days")) or 30)
        curr = (d.get("currency_code") or "USD").upper()
        existing_id = (
            await db.execute(text("SELECT id::text FROM vendors WHERE UPPER(vendor_code) = :vc LIMIT 1"), {"vc": vcode})
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE vendors
                    SET name_en = :en, name_ar = :ar, tax_id = COALESCE(:tax, tax_id),
                        phone = COALESCE(:ph, phone), email = COALESCE(:em, email),
                        currency_code = :curr, payment_terms_days = :terms
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "en": d["name_en"],
                    "ar": d["name_ar"],
                    "tax": d.get("tax_id") or None,
                    "ph": d.get("phone") or None,
                    "em": d.get("email") or None,
                    "curr": curr,
                    "terms": terms,
                },
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO vendors (vendor_code, name_en, name_ar, tax_id, phone, email, currency_code, payment_terms_days, created_by)
                VALUES (:vc, :en, :ar, :tax, :ph, :em, :curr, :terms, CAST(:uid AS uuid))
                """
            ),
            {
                "vc": vcode,
                "en": d["name_en"],
                "ar": d["name_ar"],
                "tax": d.get("tax_id") or None,
                "ph": d.get("phone") or None,
                "em": d.get("email") or None,
                "curr": curr,
                "terms": terms,
                "uid": actor_user_id,
            },
        )
        return False

    if mk == "library_books":
        coll_id = res.get("_collection_id")
        if not coll_id:
            cc = (res.get("_new_collection_code") or d.get("collection_code") or "GENERAL").strip().upper()
            coll_id = (
                await db.execute(
                    text("SELECT id::text FROM library_collections WHERE UPPER(code) = :c LIMIT 1"),
                    {"c": cc},
                )
            ).scalar_one_or_none()
            if not coll_id:
                coll_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO library_collections (code, scope_type, name_en, name_ar)
                            VALUES (:c, 'SCHOOL_MAIN', :en, :ar)
                            RETURNING id::text
                            """
                        ),
                        {"c": cc, "en": f"Collection {cc}", "ar": f"مجموعة {cc}"},
                    )
                ).scalar_one()
        isbn = (d.get("isbn") or "").strip() or None
        existing_id = None
        if isbn:
            existing_id = (
                await db.execute(text("SELECT id::text FROM library_items WHERE isbn = :isbn LIMIT 1"), {"isbn": isbn})
            ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text("UPDATE library_items SET title_en = :en, title_ar = :ar, author_name = :au WHERE id = CAST(:id AS uuid)"),
                {"id": existing_id, "en": d["title_en"], "ar": d["title_ar"], "au": d["author_name"]},
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO library_items (collection_id, ddc_code, isbn, title_en, title_ar, author_name, media_type)
                VALUES (CAST(:cid AS uuid), :ddc, :isbn, :en, :ar, :au, :mt)
                """
            ),
            {
                "cid": coll_id,
                "ddc": d["ddc_code"],
                "isbn": isbn,
                "en": d["title_en"],
                "ar": d["title_ar"],
                "au": d["author_name"],
                "mt": (d.get("media_type") or "PRINT").upper(),
            },
        )
        return False

    if mk == "inventory_items":
        sku = d["sku"].strip().upper()
        qty = int(_parse_decimal(d["quantity_on_hand"]) or 0)
        reorder = int(_parse_decimal(d.get("reorder_level")) or 10)
        up = _parse_decimal(d["unit_price"]) or Decimal("0")
        uc = _parse_decimal(d.get("unit_cost")) or Decimal("0")
        existing_id = (
            await db.execute(text("SELECT id::text FROM inventory_items WHERE UPPER(sku) = :sku LIMIT 1"), {"sku": sku})
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE inventory_items
                    SET name_en = :en, name_ar = :ar, item_category = :cat,
                        quantity_on_hand = :qty, reorder_level = :rl,
                        unit_price = :up, unit_cost = :uc
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "en": d["name_en"],
                    "ar": d["name_ar"],
                    "cat": d["item_category"].upper(),
                    "qty": qty,
                    "rl": reorder,
                    "up": up,
                    "uc": uc,
                },
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO inventory_items (
                    campus_id, sku, item_category, isbn, name_en, name_ar,
                    quantity_on_hand, reorder_level, unit_price, unit_cost
                )
                VALUES (
                    CAST(:cid AS uuid), :sku, :cat, :isbn, :en, :ar,
                    :qty, :rl, :up, :uc
                )
                """
            ),
            {
                "cid": res["_campus_id"],
                "sku": sku,
                "cat": d["item_category"].upper(),
                "isbn": d.get("isbn") or None,
                "en": d["name_en"],
                "ar": d["name_ar"],
                "qty": qty,
                "rl": reorder,
                "up": up,
                "uc": uc,
            },
        )
        return False

    if mk == "budget_lines":
        from app.modules.finance.budget_workbench_router import (
            CATEGORY_META,
            compute_budget_line_math,
        )

        fy_lbl = (d.get("fiscal_year_label") or "2026-2027").strip()
        bcat = (d.get("budget_category") or "OPERATING_EXPENSES").strip().upper()
        if bcat not in CATEGORY_META:
            bcat = "OPERATING_EXPENSES"
        gl_code = (d.get("gl_code") or CATEGORY_META[bcat]["default_gl"]).strip()
        gl_id = res.get("_gl_account_id")
        if not gl_id:
            gl_id = (
                await db.execute(text("SELECT id::text FROM gl_accounts WHERE code = :c LIMIT 1"), {"c": gl_code})
            ).scalar_one_or_none()
        ay_id = (
            await db.execute(text("SELECT id::text FROM academic_years WHERE code = :c LIMIT 1"), {"c": fy_lbl})
        ).scalar_one_or_none() or (
            await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
        ).scalar_one_or_none()
        cid = res.get("_campus_id") or (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()
        nar = d["line_name_ar"].strip()
        nen = (d.get("line_name_en") or nar).strip()
        gseg = (d.get("gender_segment") or "ALL").strip().upper()
        if gseg not in ("ALL", "MALE", "FEMALE"):
            gseg = "ALL"
        hc = int(_parse_decimal(d.get("planned_headcount")) or 0) if d.get("planned_headcount") else None
        rmode = (d.get("rate_mode") or "DIRECT_AMOUNT").strip().upper()
        if rmode not in ("DIRECT_AMOUNT", "PER_STUDENT_MONTHLY"):
            rmode = "DIRECT_AMOUNT"
        cur = (d.get("currency_code") or "YER").strip().upper()
        fx = _parse_decimal(d.get("fx_rate_to_usd")) or Decimal("530.0000")
        monthly = {str(m): float(_parse_decimal(d.get(f"m{m}")) or Decimal("0")) for m in range(1, 13)}
        calc = compute_budget_line_math(
            monthly_raw=monthly,
            budget_category=bcat,
            rate_mode=rmode,
            planned_headcount=hc,
            currency_code=cur,
            fx_rate_to_usd=fx,
        )
        cost_class = CATEGORY_META[bcat]["cost_class"]
        existing_id = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM budget_lines
                    WHERE fiscal_year_label = :fy AND budget_category = :bcat AND line_name_ar = :nar
                    LIMIT 1
                    """
                ),
                {"fy": fy_lbl, "bcat": bcat, "nar": nar},
            )
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE budget_lines
                    SET gl_account_id = CAST(:gl_id AS uuid), gl_code = :gl_code,
                        line_name_en = :nen, line_description_ar = :dar, line_description_en = :den,
                        program_grade_id = COALESCE(CAST(:pg_id AS uuid), program_grade_id),
                        gender_segment = :gseg, gender_scope = :gseg,
                        planned_headcount = :hc, monthly_amounts_json = CAST(:mjson AS jsonb),
                        rate_mode = :rmode, h1_total = :h1, h2_total = :h2,
                        annual_total = :ann, planned_amount = :ann, base_currency_amount = :ann,
                        currency_code = :cur, fx_rate_used = :fx, fx_rate_to_usd = :fx,
                        annual_total_usd = :ann_usd, notes = :notes, updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "gl_id": gl_id,
                    "gl_code": gl_code,
                    "nen": nen,
                    "dar": nar[:200],
                    "den": nen[:200],
                    "pg_id": res.get("_program_grade_id"),
                    "gseg": gseg,
                    "hc": hc,
                    "mjson": json.dumps(calc["input_monthly_float"]),
                    "rmode": rmode,
                    "h1": calc["h1_total"],
                    "h2": calc["h2_total"],
                    "ann": calc["annual_total"],
                    "cur": cur,
                    "fx": calc["fx_rate_to_usd"],
                    "ann_usd": calc["annual_total_usd"],
                    "notes": d.get("notes") or None,
                },
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO budget_lines (
                    academic_year_id, campus_id, gl_account_id, gl_code,
                    category, budget_category, cost_class, period_half, month_num,
                    fiscal_year_label, line_name_ar, line_name_en,
                    line_description_ar, line_description_en,
                    program_grade_id, gender_segment, gender_scope,
                    planned_headcount, monthly_amounts_json, rate_mode,
                    h1_total, h2_total, annual_total, planned_amount, base_currency_amount,
                    encumbered_amount, currency_code, fx_rate_used, fx_rate_to_usd, annual_total_usd, notes
                )
                VALUES (
                    CAST(:ay_id AS uuid), CAST(:cid AS uuid), CAST(:gl_id AS uuid), :gl_code,
                    :legacy_cat, :bcat, :cc, 'ANNUAL', 1,
                    :fy, :nar, :nen,
                    :dar, :den,
                    CAST(:pg_id AS uuid), :gseg, :gseg,
                    :hc, CAST(:mjson AS jsonb), :rmode,
                    :h1, :h2, :ann, :ann, :ann,
                    0.00, :cur, :fx, :fx, :ann_usd, :notes
                )
                """
            ),
            {
                "ay_id": ay_id,
                "cid": cid,
                "gl_id": gl_id,
                "gl_code": gl_code,
                "legacy_cat": "TUITION_REVENUE" if bcat == "REVENUE_TUITION" else bcat,
                "bcat": bcat,
                "cc": cost_class,
                "fy": fy_lbl,
                "nar": nar,
                "nen": nen,
                "dar": nar[:200],
                "den": nen[:200],
                "pg_id": res.get("_program_grade_id"),
                "gseg": gseg,
                "hc": hc,
                "mjson": json.dumps(calc["input_monthly_float"]),
                "rmode": rmode,
                "h1": calc["h1_total"],
                "h2": calc["h2_total"],
                "ann": calc["annual_total"],
                "cur": cur,
                "fx": calc["fx_rate_to_usd"],
                "ann_usd": calc["annual_total_usd"],
                "notes": d.get("notes") or None,
            },
        )
        return False

    if mk == "fixed_assets":
        atag = d["asset_tag"].strip().upper()
        acq_date = _parse_date(d["acquisition_date"]) or date.today()
        acost = _parse_decimal(d["acquisition_cost"]) or Decimal("0.01")
        rval = _parse_decimal(d.get("residual_value")) or Decimal("0.00")
        ulife = int(_parse_decimal(d["useful_life_months"]) or 60)
        cur = (d.get("currency_code") or "USD").strip().upper()
        agl = (d.get("asset_gl_code") or "1500").strip()
        adgl = (d.get("accum_depr_gl_code") or "1590").strip()
        degl = (d.get("depr_expense_gl_code") or "5500").strip()
        st = (d.get("status") or "ACTIVE").strip().upper()
        if st not in ("ACTIVE", "FULLY_DEPRECIATED", "DISPOSED"):
            st = "ACTIVE"
        existing_id = (
            await db.execute(text("SELECT id::text FROM fixed_assets WHERE UPPER(asset_tag) = :tag LIMIT 1"), {"tag": atag})
        ).scalar_one_or_none()
        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE fixed_assets
                    SET name_en = :en, name_ar = :ar, category = :cat,
                        residual_value = :rv, useful_life_months = :ul,
                        asset_gl_code = :agl, accum_depr_gl_code = :adgl,
                        depr_expense_gl_code = :degl, status = :st
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "en": d["name_en"].strip(),
                    "ar": d["name_ar"].strip(),
                    "cat": d["category"].strip().upper(),
                    "rv": rval,
                    "ul": ulife,
                    "agl": agl,
                    "adgl": adgl,
                    "degl": degl,
                    "st": st,
                },
            )
            return True
        await db.execute(
            text(
                """
                INSERT INTO fixed_assets (
                    asset_tag, campus_id, name_en, name_ar, category,
                    acquisition_date, currency_code, fx_rate_used,
                    acquisition_cost, base_acquisition_cost, residual_value,
                    useful_life_months, asset_gl_code, accum_depr_gl_code,
                    depr_expense_gl_code, status, created_by
                )
                VALUES (
                    :tag, CAST(:cid AS uuid), :en, :ar, :cat,
                    :adate, :cur, 1.000000,
                    :acost, :acost, :rv,
                    :ul, :agl, :adgl,
                    :degl, :st, CAST(:uid AS uuid)
                )
                """
            ),
            {
                "tag": atag,
                "cid": res["_campus_id"],
                "en": d["name_en"].strip(),
                "ar": d["name_ar"].strip(),
                "cat": d["category"].strip().upper(),
                "adate": acq_date,
                "cur": cur,
                "acost": acost,
                "rv": rval,
                "ul": ulife,
                "agl": agl,
                "adgl": adgl,
                "degl": degl,
                "st": st,
                "uid": actor_user_id,
            },
        )
        return False

    raise ValueError(f"Commit adapter not implemented for '{mk}'.")


# ------------------------------------------------------------------
# Scoped Live DB Export Query Runner (All 13 Modules)
# ------------------------------------------------------------------
async def fetch_scoped_export_rows(
    db: AsyncSession,
    spec: ModuleAdapterSpec,
    *,
    campus_id: str | None = None,
    allowed_campus_ids: list[str] | None = None,
    academic_year_id: str | None = None,
    grade_id: str | None = None,
    section_id: str | None = None,
    ids: list[str] | None = None,
    limit: int = 2000,
) -> list[dict[str, Any]]:
    """Queries live PostgreSQL rows scoped by campus, academic year, grade, section, and selected ids[]."""
    mk = spec.module_key
    params: dict[str, Any] = {"lim": min(max(limit, 1), 5000)}
    clauses = ["1=1"]

    def add_campus_filter(col_expr: str) -> None:
        if campus_id:
            clauses.append(f"{col_expr} = CAST(:campus_id AS uuid)")
            params["campus_id"] = campus_id
        elif allowed_campus_ids is not None:
            clauses.append(f"{col_expr}::text = ANY(:allowed_campuses)")
            params["allowed_campuses"] = [str(c) for c in allowed_campus_ids]

    def add_ids_filter(id_expr: str) -> None:
        if ids:
            clauses.append(f"{id_expr}::text = ANY(:ids)")
            params["ids"] = [str(i) for i in ids]

    if mk == "students_and_guardians":
        add_ids_filter("s.id")
        if campus_id or allowed_campus_ids is not None:
            add_campus_filter("se.campus_id")
        if academic_year_id:
            clauses.append("se.academic_year_id = CAST(:ay_id AS uuid)")
            params["ay_id"] = academic_year_id
        if grade_id:
            clauses.append("se.program_grade_id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        if section_id:
            clauses.append("se.section_id = CAST(:section_id AS uuid)")
            params["section_id"] = section_id
        sql = f"""
            SELECT s.admission_no, s.full_name_en, s.full_name_ar, s.date_of_birth::text AS date_of_birth,
                   s.gender, COALESCE(c.code, '') AS campus_code, COALESCE(ay.code, '') AS academic_year_code,
                   COALESCE(g.code, '') AS grade_code, COALESCE(sec.section_code, '') AS section_code,
                   COALESCE(s.national_id, '') AS national_id, s.status,
                   COALESCE(gu.full_name_en, '') AS guardian_name_en,
                   COALESCE(gu.full_name_ar, '') AS guardian_name_ar,
                   COALESCE(gu.phone_primary, '') AS guardian_phone,
                   COALESCE(sg.relationship, '') AS relationship
            FROM students s
            LEFT JOIN LATERAL (
                SELECT * FROM student_enrollments se0 WHERE se0.student_id = s.id ORDER BY se0.enrolled_at DESC LIMIT 1
            ) se ON TRUE
            LEFT JOIN campuses c ON c.id = se.campus_id
            LEFT JOIN academic_years ay ON ay.id = se.academic_year_id
            LEFT JOIN programs_or_grades g ON g.id = se.program_grade_id
            LEFT JOIN sections sec ON sec.id = se.section_id
            LEFT JOIN LATERAL (
                SELECT * FROM student_guardians sg0 WHERE sg0.student_id = s.id LIMIT 1
            ) sg ON TRUE
            LEFT JOIN guardians gu ON gu.id = sg.guardian_id
            WHERE {' AND '.join(clauses)}
            ORDER BY s.admission_no
            LIMIT :lim
        """
    elif mk == "admissions":
        add_ids_filter("a.id")
        add_campus_filter("a.campus_id")
        if academic_year_id:
            clauses.append("a.target_academic_year_id = CAST(:ay_id AS uuid)")
            params["ay_id"] = academic_year_id
        if grade_id:
            clauses.append("a.target_program_grade_id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        sql = f"""
            SELECT a.application_no, c.code AS campus_code, ay.code AS academic_year_code,
                   g.code AS grade_code, a.student_name_en, a.student_name_ar,
                   a.date_of_birth::text AS date_of_birth, a.gender, a.status,
                   COALESCE(a.guardian_info->>'name', '') AS guardian_name,
                   COALESCE(a.guardian_info->>'phone', '') AS guardian_phone
            FROM admission_applications a
            JOIN campuses c ON c.id = a.campus_id
            JOIN academic_years ay ON ay.id = a.target_academic_year_id
            JOIN programs_or_grades g ON g.id = a.target_program_grade_id
            WHERE {' AND '.join(clauses)}
            ORDER BY a.submitted_at DESC
            LIMIT :lim
        """
    elif mk == "hr_staff":
        add_ids_filter("sp.id")
        add_campus_filter("sp.campus_id")
        sql = f"""
            SELECT sp.employee_code, u.username, COALESCE(u.email, '') AS email,
                   u.full_name_en, u.full_name_ar, c.code AS campus_code,
                   sp.designation_en, sp.designation_ar, sp.contract_type,
                   sp.basic_salary::text AS basic_salary, sp.hire_date::text AS hire_date,
                   COALESCE(u.phone, '') AS phone, COALESCE(sp.bank_iban, '') AS bank_iban
            FROM staff_profiles sp
            JOIN users u ON u.id = sp.user_id
            JOIN campuses c ON c.id = sp.campus_id
            WHERE {' AND '.join(clauses)}
            ORDER BY sp.employee_code
            LIMIT :lim
        """
    elif mk == "academics_structure":
        add_campus_filter("g.campus_id")
        if grade_id:
            clauses.append("g.id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        if section_id:
            clauses.append("s.id = CAST(:section_id AS uuid)")
            params["section_id"] = section_id
        sql = f"""
            SELECT 'SECTION' AS record_type, c.code AS campus_code, ay.code AS academic_year_code,
                   g.code AS grade_code, COALESCE(s.section_code, s.name_en) AS code,
                   s.name_en, s.name_ar, g.level_type, s.gender_scope, s.capacity::text AS capacity_or_credits
            FROM sections s
            JOIN programs_or_grades g ON g.id = s.program_grade_id
            JOIN campuses c ON c.id = g.campus_id
            JOIN academic_years ay ON ay.id = s.academic_year_id
            WHERE {' AND '.join(clauses)}
            ORDER BY g.sequence_order, s.section_code
            LIMIT :lim
        """
    elif mk == "attendance":
        add_ids_filter("sa.id")
        add_campus_filter("g.campus_id")
        if section_id:
            clauses.append("sa.section_id = CAST(:section_id AS uuid)")
            params["section_id"] = section_id
        if grade_id:
            clauses.append("g.id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        sql = f"""
            SELECT st.admission_no, COALESCE(sec.section_code, sec.name_en) AS section_code,
                   sa.attendance_date::text AS attendance_date, sa.status, sa.check_in_method
            FROM student_attendance sa
            JOIN students st ON st.id = sa.student_id
            JOIN sections sec ON sec.id = sa.section_id
            JOIN programs_or_grades g ON g.id = sec.program_grade_id
            WHERE {' AND '.join(clauses)}
            ORDER BY sa.attendance_date DESC, st.admission_no
            LIMIT :lim
        """
    elif mk == "gradebook_marks":
        add_ids_filter("er.id")
        add_campus_filter("g.campus_id")
        if grade_id:
            clauses.append("e.program_grade_id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        sql = f"""
            SELECT st.admission_no, sc.code AS subject_code, e.title_en AS exam_title,
                   COALESCE(er.marks_obtained::text, '') AS marks_obtained,
                   e.max_marks::text AS max_marks, COALESCE(er.grade_letter, '') AS grade_letter,
                   COALESCE(er.remarks, '') AS remarks
            FROM exam_results er
            JOIN exams e ON e.id = er.exam_id
            JOIN subjects_courses sc ON sc.id = e.subject_id
            JOIN programs_or_grades g ON g.id = e.program_grade_id
            JOIN students st ON st.id = er.student_id
            WHERE {' AND '.join(clauses)}
            ORDER BY st.admission_no, sc.code
            LIMIT :lim
        """
    elif mk == "coa_accounts":
        add_ids_filter("a.id")
        sql = f"""
            SELECT a.code, a.name_en, a.name_ar, a.account_type,
                   COALESCE(p.code, '') AS parent_code,
                   CASE WHEN a.allow_posting THEN 'TRUE' ELSE 'FALSE' END AS allow_posting,
                   CASE WHEN a.is_control_account THEN 'TRUE' ELSE 'FALSE' END AS is_control_account
            FROM gl_accounts a
            LEFT JOIN gl_accounts p ON p.id = a.parent_id
            WHERE {' AND '.join(clauses)}
            ORDER BY a.code
            LIMIT :lim
        """
    elif mk == "journal_entries":
        add_ids_filter("je.id")
        add_campus_filter("je.campus_id")
        sql = f"""
            SELECT je.entry_no AS entry_ref, c.code AS campus_code, je.entry_date::text AS entry_date,
                   je.description, ga.code AS account_code,
                   jl.debit::text AS debit, jl.credit::text AS credit, jl.currency_code
            FROM journal_entries je
            JOIN journal_lines jl ON jl.journal_entry_id = je.id
            JOIN gl_accounts ga ON ga.id = jl.account_id
            JOIN campuses c ON c.id = je.campus_id
            WHERE {' AND '.join(clauses)}
            ORDER BY je.entry_date DESC, je.entry_no, jl.id
            LIMIT :lim
        """
    elif mk == "fee_structures":
        add_ids_filter("fs.id")
        add_campus_filter("fs.campus_id")
        if academic_year_id:
            clauses.append("fs.academic_year_id = CAST(:ay_id AS uuid)")
            params["ay_id"] = academic_year_id
        if grade_id:
            clauses.append("fs.program_grade_id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        sql = f"""
            SELECT c.code AS campus_code, ay.code AS academic_year_code,
                   COALESCE(g.code, '') AS grade_code, fs.fee_category, fs.name_en, fs.name_ar,
                   fs.amount::text AS amount, fs.currency_code,
                   COALESCE(ga.code, '') AS revenue_account_code,
                   CASE WHEN fs.is_mandatory THEN 'TRUE' ELSE 'FALSE' END AS is_mandatory
            FROM fee_structures fs
            JOIN campuses c ON c.id = fs.campus_id
            JOIN academic_years ay ON ay.id = fs.academic_year_id
            LEFT JOIN programs_or_grades g ON g.id = fs.program_grade_id
            LEFT JOIN gl_accounts ga ON ga.id = fs.revenue_account_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ay.code DESC, fs.fee_category, fs.name_en
            LIMIT :lim
        """
    elif mk == "student_tuition_assignments":
        add_ids_filter("sta.id")
        add_campus_filter("sta.campus_id")
        if academic_year_id:
            clauses.append("sta.academic_year_id = CAST(:ay_id AS uuid)")
            params["ay_id"] = academic_year_id
        if grade_id:
            clauses.append("sta.program_grade_id = CAST(:grade_id AS uuid)")
            params["grade_id"] = grade_id
        sql = f"""
            SELECT st.admission_no, c.code AS campus_code, ay.code AS academic_year_code,
                   COALESCE(g.code, '') AS grade_code, COALESCE(ip.code, '') AS installment_plan_code,
                   sta.gross_amount::text AS gross_amount, sta.discount_amount::text AS discount_amount,
                   sta.currency_code, COALESCE(sta.notes, '') AS notes
            FROM student_tuition_assignments sta
            JOIN students st ON st.id = sta.student_id
            JOIN campuses c ON c.id = sta.campus_id
            JOIN academic_years ay ON ay.id = sta.academic_year_id
            LEFT JOIN programs_or_grades g ON g.id = sta.program_grade_id
            LEFT JOIN installment_plan_templates ip ON ip.id = sta.installment_plan_id
            WHERE {' AND '.join(clauses)}
            ORDER BY sta.created_at DESC
            LIMIT :lim
        """
    elif mk == "vendors":
        add_ids_filter("v.id")
        sql = f"""
            SELECT v.vendor_code, v.name_en, v.name_ar, COALESCE(v.tax_id, '') AS tax_id,
                   COALESCE(v.phone, '') AS phone, COALESCE(v.email, '') AS email,
                   v.currency_code, v.payment_terms_days::text AS payment_terms_days
            FROM vendors v
            WHERE {' AND '.join(clauses)}
            ORDER BY v.vendor_code
            LIMIT :lim
        """
    elif mk == "library_books":
        add_ids_filter("li.id")
        sql = f"""
            SELECT lc.code AS collection_code, li.ddc_code, COALESCE(li.isbn, '') AS isbn,
                   li.title_en, li.title_ar, li.author_name, li.media_type
            FROM library_items li
            JOIN library_collections lc ON lc.id = li.collection_id
            WHERE {' AND '.join(clauses)}
            ORDER BY li.ddc_code, li.title_en
            LIMIT :lim
        """
    elif mk == "inventory_items":
        add_ids_filter("ii.id")
        add_campus_filter("ii.campus_id")
        sql = f"""
            SELECT ii.sku, c.code AS campus_code, ii.item_category, ii.name_en, ii.name_ar,
                   ii.quantity_on_hand::text AS quantity_on_hand, ii.reorder_level::text AS reorder_level,
                   ii.unit_price::text AS unit_price, ii.unit_cost::text AS unit_cost,
                   COALESCE(ii.isbn, '') AS isbn
            FROM inventory_items ii
            JOIN campuses c ON c.id = ii.campus_id
            WHERE {' AND '.join(clauses)}
            ORDER BY ii.sku
            LIMIT :lim
        """
    elif mk == "budget_lines":
        add_ids_filter("bl.id")
        add_campus_filter("bl.campus_id")
        if academic_year_id:
            clauses.append("bl.academic_year_id = CAST(:ay_id AS uuid)")
            params["ay_id"] = academic_year_id
        sql = f"""
            SELECT bl.fiscal_year_label, bl.budget_category, bl.gl_code,
                   COALESCE(NULLIF(bl.line_name_ar, ''), bl.line_description_ar, bl.category) AS line_name_ar,
                   COALESCE(NULLIF(bl.line_name_en, ''), bl.line_description_en, bl.category) AS line_name_en,
                   COALESCE(c.code, '') AS campus_code,
                   COALESCE(pg.code, '') AS grade_code,
                   COALESCE(bl.gender_segment, 'ALL') AS gender_segment,
                   COALESCE(bl.planned_headcount::text, '') AS planned_headcount,
                   COALESCE(bl.rate_mode, 'DIRECT_AMOUNT') AS rate_mode,
                   COALESCE(bl.monthly_amounts_json->>'1', '0') AS m1,
                   COALESCE(bl.monthly_amounts_json->>'2', '0') AS m2,
                   COALESCE(bl.monthly_amounts_json->>'3', '0') AS m3,
                   COALESCE(bl.monthly_amounts_json->>'4', '0') AS m4,
                   COALESCE(bl.monthly_amounts_json->>'5', '0') AS m5,
                   COALESCE(bl.monthly_amounts_json->>'6', '0') AS m6,
                   COALESCE(bl.monthly_amounts_json->>'7', '0') AS m7,
                   COALESCE(bl.monthly_amounts_json->>'8', '0') AS m8,
                   COALESCE(bl.monthly_amounts_json->>'9', '0') AS m9,
                   COALESCE(bl.monthly_amounts_json->>'10', '0') AS m10,
                   COALESCE(bl.monthly_amounts_json->>'11', '0') AS m11,
                   COALESCE(bl.monthly_amounts_json->>'12', '0') AS m12,
                   bl.currency_code,
                   bl.fx_rate_to_usd::text AS fx_rate_to_usd,
                   COALESCE(bl.notes, '') AS notes
            FROM budget_lines bl
            LEFT JOIN campuses c ON c.id = bl.campus_id
            LEFT JOIN programs_or_grades pg ON pg.id = bl.program_grade_id
            WHERE {' AND '.join(clauses)}
            ORDER BY bl.fiscal_year_label DESC, bl.budget_category, bl.gl_code
            LIMIT :lim
        """
    elif mk == "fixed_assets":
        add_ids_filter("fa.id")
        add_campus_filter("fa.campus_id")
        sql = f"""
            SELECT fa.asset_tag, c.code AS campus_code, fa.name_en, fa.name_ar,
                   fa.category, fa.acquisition_date::text AS acquisition_date,
                   fa.acquisition_cost::text AS acquisition_cost,
                   fa.residual_value::text AS residual_value,
                   fa.useful_life_months::text AS useful_life_months,
                   fa.currency_code, fa.asset_gl_code, fa.accum_depr_gl_code,
                   fa.depr_expense_gl_code, fa.status
            FROM fixed_assets fa
            JOIN campuses c ON c.id = fa.campus_id
            WHERE {' AND '.join(clauses)}
            ORDER BY fa.asset_tag
            LIMIT :lim
        """
    else:
        raise ValueError(f"Export query not implemented for '{mk}'.")

    rows = (await db.execute(text(sql), params)).mappings().all()
    return [dict(r) for r in rows]
