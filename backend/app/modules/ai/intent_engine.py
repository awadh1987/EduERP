"""ADK-Style Structured Educational Intent Router & RBAC Context Firewall (Phase P17).

Adapted natively to `edu-ye.online`'s Educational ERP domain
(COLLEGE_UNIVERSITY, K12_SCHOOL, TRAINING_INSTITUTE, KINDERGARTEN_NURSERY):
  - Deterministic separation between READ_ONLY_QUERY / NAVIGATION intents and
    approval-gated MUTATION_PROPOSAL intents (`requires_confirmation: True`).
  - Strict RBAC Context Firewalls preventing STUDENT / PARENT / TEACHER callers from
    ever receiving school-wide financial totals, payroll figures, or another student's
    records — even under adversarial prompt injection.
  - Live tenant DB context enrichment covering P1–P16 modules (only verified schemas).
  - Control-plane fleet context builder strictly confined to `erp_control_plane`.
  - Zero wholesale/commercial/trading terminology anywhere in outputs or prompts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext
from app.modules.ai.privacy_and_guardrails import detect_autonomous_mutation_attempt

# ------------------------------------------------------------------
# Role Scope Constants
# ------------------------------------------------------------------
ADMIN_FINANCE_ROLES: frozenset[str] = frozenset(
    {
        "SUPER_ADMIN",
        "SCHOOL_ADMIN",
        "UNIVERSITY_ADMIN",
        "SCHOOL_PRINCIPAL",
        "PRINCIPAL",
        "ADMIN",
        "OWNER",
        "ACCOUNTANT",
        "FINANCE_MANAGER",
        "REGISTRAR",
        "HR_MANAGER",
    }
)
FINANCE_KPI_ROLES: frozenset[str] = frozenset(
    {
        "SUPER_ADMIN",
        "SCHOOL_ADMIN",
        "UNIVERSITY_ADMIN",
        "SCHOOL_PRINCIPAL",
        "PRINCIPAL",
        "ADMIN",
        "OWNER",
        "ACCOUNTANT",
        "FINANCE_MANAGER",
    }
)
TEACHER_ROLES: frozenset[str] = frozenset(
    {"TEACHER", "LECTURER", "INSTRUCTOR", "ACADEMIC_COORDINATOR"}
)
OPS_STAFF_ROLES: frozenset[str] = frozenset(
    {"LIBRARIAN_STORE", "TRANSPORT_MANAGER", "NURSE_DOCTOR", "MINISTRY_AUDITOR"}
)
PARENT_ROLES: frozenset[str] = frozenset({"PARENT", "GUARDIAN"})
STUDENT_ROLES: frozenset[str] = frozenset({"STUDENT"})


def classify_caller_scope(roles: list[str] | set[str]) -> str:
    upper = {str(r).strip().upper() for r in (roles or [])}
    if upper & ADMIN_FINANCE_ROLES:
        return "ADMIN_FINANCE"
    if upper & TEACHER_ROLES:
        return "TEACHER"
    if upper & OPS_STAFF_ROLES:
        return "OPS_STAFF"
    if upper & PARENT_ROLES:
        return "PARENT"
    if upper & STUDENT_ROLES:
        return "STUDENT"
    return "STUDENT"


def can_view_finance_kpis(roles: list[str] | set[str]) -> bool:
    upper = {str(r).strip().upper() for r in (roles or [])}
    return bool(upper & FINANCE_KPI_ROLES)


# ------------------------------------------------------------------
# Sector-Adaptive Educational Terminology
# ------------------------------------------------------------------
def get_sector_terminology(institution_type: str | None, locale: str = "ar") -> dict[str, str]:
    it = (institution_type or "K12_SCHOOL").strip().upper()
    is_ar = locale != "en"
    if it == "COLLEGE_UNIVERSITY":
        return {
            "institution_label": "الجامعة / الكلية" if is_ar else "University / College",
            "learner_singular": "طالب جامعي" if is_ar else "student",
            "learner_plural": "الطلاب" if is_ar else "students",
            "instructor_singular": "عضو هيئة التدريس" if is_ar else "lecturer",
            "instructor_plural": "أعضاء هيئة التدريس" if is_ar else "faculty members",
            "course_label": "مقرر دراسي" if is_ar else "course",
            "level_label": "مستوى / تخصص" if is_ar else "level / program",
            "load_unit": "ساعات معتمدة / نصاب" if is_ar else "credit hours / quorum",
        }
    if it == "TRAINING_INSTITUTE":
        return {
            "institution_label": "المعهد التدريبي" if is_ar else "Training Institute",
            "learner_singular": "متدرب" if is_ar else "trainee",
            "learner_plural": "المتدربون" if is_ar else "trainees",
            "instructor_singular": "مدرب" if is_ar else "trainer",
            "instructor_plural": "المدربون" if is_ar else "trainers",
            "course_label": "دورة / ورشة" if is_ar else "program / workshop",
            "level_label": "مسار / دفعة" if is_ar else "track / cohort",
            "load_unit": "ساعات تدريبية" if is_ar else "training hours",
        }
    if it == "KINDERGARTEN_NURSERY":
        return {
            "institution_label": "الروضة / الحضانة" if is_ar else "Kindergarten / Nursery",
            "learner_singular": "طفل" if is_ar else "child",
            "learner_plural": "الأطفال" if is_ar else "children",
            "instructor_singular": "مربية / معلمة" if is_ar else "caregiver / educator",
            "instructor_plural": "المربيات والمعلمات" if is_ar else "caregivers & educators",
            "course_label": "نشاط / ركن تعليمي" if is_ar else "activity / learning station",
            "level_label": "قاعة / فئة عمرية" if is_ar else "room / age group",
            "load_unit": "ساعات رعاية" if is_ar else "care hours",
        }
    return {
        "institution_label": "المدرسة" if is_ar else "School",
        "learner_singular": "طالب" if is_ar else "student",
        "learner_plural": "الطلاب" if is_ar else "students",
        "instructor_singular": "معلم" if is_ar else "teacher",
        "instructor_plural": "المعلمون" if is_ar else "teachers",
        "course_label": "مادة دراسية" if is_ar else "subject",
        "level_label": "صف / شعبة" if is_ar else "grade / section",
        "load_unit": "حصص أسبوعية" if is_ar else "weekly periods",
    }


# ------------------------------------------------------------------
# Active UI Module Labels (Screen Awareness)
# ------------------------------------------------------------------
_ACTIVE_MODULE_LABELS: dict[str, tuple[str, str]] = {
    "admissions": ("القبول والتسجيل", "Admissions & Registration"),
    "university_admissions": ("القبول الجامعي", "University Admissions"),
    "group_executive": ("القيادة التنفيذية للمجموعة", "Executive Group Overview"),
    "students": ("شؤون الطلاب", "Student Affairs"),
    "academic_grades": ("الصفوف والمراحل الدراسية", "Grades & Programs"),
    "subjects_studio": ("استوديو المواد والمقررات", "Subjects Studio"),
    "attendance": ("الحضور والغياب", "Attendance & Biometrics"),
    "nursery_care": ("رعاية الروضة والحضانة", "Nursery Care Log"),
    "timetable": ("الجداول وتسكين الاختبارات", "Timetable & Exam Seating"),
    "timetabling_p11": ("الجداول وتسكين الاختبارات (P11)", "Timetable & Exam Seating (P11)"),
    "gradebook": ("دفتر الدرجات", "Gradebook"),
    "curricula": ("المناهج والتوصيف", "Curricula Studio"),
    "remote_exams": ("الاختبارات والمراقبة عن بُعد", "Remote Exams & Proctoring"),
    "online_learning": ("التعلم الإلكتروني (LMS)", "Online Learning (LMS)"),
    "live_classrooms": ("الفصول الافتراضية", "Live Classrooms"),
    "video_studio": ("استوديو الفيديو التعليمي", "Video Media Studio"),
    "lms_insights": ("تحليلات التعلم الإلكتروني", "LMS Analytics"),
    "finance": ("المالية والرسوم الدراسية", "Finance & Tuition"),
    "budget_vs_actual": ("الموازنة التقديرية مقابل الفعلي", "Budget vs. Actual"),
    "shareholders_equity": ("حقوق الملكية والمساهمين", "Shareholders & Equity"),
    "clearance_release": ("إخلاء الطرف والوثائق (P12)", "Digital Clearance & Release (P12)"),
    "student_affairs": ("شؤون الطلاب وإخلاء الطرف", "Student Affairs & Clearance"),
    "assets_maintenance": ("الأصول والعهد والصيانة (P15)", "Assets, Custody & Maintenance (P15)"),
    "ministry_integration": ("الربط الوزاري والاعتماد (P18)", "Ministry Integration & Accreditation (P18)"),
    "assets_p15": ("الأصول والعهد والصيانة (P15)", "Assets, Custody & Maintenance (P15)"),
    "hr": ("الموارد البشرية والرواتب (P14)", "HR, Workload & Payroll (P14)"),
    "hr_payroll": ("الموارد البشرية والرواتب (P14)", "HR, Workload & Payroll (P14)"),
    "library": ("المكتبة والإعارة", "Library & Circulation"),
    "transport": ("النقل المدرسي والحافلات", "Transport & Bus Fleet"),
    "security_p10": ("الأمن وتصاريح البوابات (P10)", "Campus Security & Gate Passes (P10)"),
    "communications": ("التواصل والإشعارات", "Communications"),
    "approvals": ("بوابة الاعتمادات (Maker-Checker)", "Approvals Hub (Maker-Checker)"),
    "reports": ("التقارير والتحليلات", "Reports & Analytics"),
    "branding": ("الهوية البصرية", "Branding"),
    "cms": ("إدارة الموقع والبوابة", "CMS & Portal"),
    "templates": ("قوالب الوثائق والـ PDF", "Document Templates"),
    "backups": ("النسخ الاحتياطي", "Backups"),
    "overview": ("نظرة عامة", "Overview"),
    "academics": ("الأكاديمي والدرجات", "Academics & Grades"),
    "fleet": ("أسطول المنشآت التعليمية", "Institutions Fleet"),
    "billing_plans": ("الفوترة والباقات", "Billing & Plans"),
    "health_backups": ("صحة النظام والنسخ", "System Health & Backups"),
    "audit_logs": ("سجل التدقيق", "Audit Logs"),
    "general": ("لوحة التحكم", "Dashboard"),
}


def get_active_module_label(active_module: str | None, locale: str = "ar") -> str:
    key = (active_module or "general").strip().lower()
    pair = _ACTIVE_MODULE_LABELS.get(key)
    if pair:
        return pair[0] if locale != "en" else pair[1]
    clean = key.replace("_", " ").replace("-", " ").strip()
    return clean.title() if clean else ("لوحة التحكم" if locale != "en" else "Dashboard")


# ------------------------------------------------------------------
# Structured Intent Classification
# ------------------------------------------------------------------
@dataclass
class IntentDecision:
    intent_category: str  # CONVERSATIONAL | READ_ONLY_QUERY | NAVIGATION | SLOT_FILLING_CLARIFICATION | MUTATION_PROPOSAL
    intent_code: str
    rbac_firewall_triggered: bool = False
    firewall_reason_ar: str = ""
    firewall_reason_en: str = ""
    proposal_spec: dict[str, Any] | None = None
    extracted_entities: dict[str, Any] = field(default_factory=dict)


_MINISTRY_INTENT_RE = re.compile(
    r"(?i)(?:الوزارة|وزاري|وزارية|التنسيق الموحد|الطاقة الاستيعابية|الاعتماد الأكاديمي|CAQAY|OAS|oasyemen|MoHESR|MoE|"
    r"رقم الجلوس|أرقام الجلوس|ترخيص الوزارة|التصديق الوزاري|الإحصاء التربوي|"
    r"ministry|seat\s*quota|accreditation|attestation|exam\s*seat|license\s*expir|approved\s*capacity)"
)

_GREETING_EXACT_TOKENS_RE = re.compile(
    r"(?iu)^(?:\s|"
    r"مرحبا|مرحباً|اهلا|أهلا|أهلاً|وسهلا|سهلا|هلا|حياك|الله|السلام|عليكم|ورحمة|وبركاته|"
    r"صباح|مساء|الخير|النور|كيف|حالك|كيفك|شلونك|أخبارك|اخبارك|عامل|إيه|ايه|بخير|"
    r"شكرا|شكراً|جزيلا|جزيلاً|مشكور|يعطيك|العافية|تسلم|يا|صديقي|عزيزي|مساعد|ذكي|معلم|"
    r"hello|hi|hey|good|morning|afternoon|evening|how|are|you|whats|what's|up|there|"
    r"thanks|thank|cheers|welcome|salaam|salam|marhaba|ahlan|"
    r"[!.,،؟?؛;:\-…😊👋🙏]"
    r")+$"
)

_DATA_OR_ACTION_GUARD_RE = re.compile(
    r"(?i)(?:رسوم|أقساط|تحصيل|فواتير|رواتب|ميزان|معدل|درجات|حضور|غياب|حرمان|مقعد|قاعة|اختبار|امتحان|"
    r"إخلاء|صيانة|بلاغ|عطل|مخزن|مخزون|حافلة|نقل|مكتبة|طلاب|طالب|معلم|جدول|تعارض|اعتماد|قبول|تسجيل|تذكير|تقرير|ملخص|تحليل|"
    r"fee|tuition|invoice|collection|overdue|revenue|payroll|salary|bank|grade|gpa|attendance|absent|exam|seat|hall|room|"
    r"clearance|hold|maintenance|ticket|broken|faulty|store|stock|bus|transport|library|student|teacher|timetable|schedule|clash|"
    r"approval|admission|enrollment|reminder|report|summary|analyz|quiz|draft|reprobe|propose|open|send|create|show|list|check|what|why|how many)"
)

_COMPLEX_ANALYTICAL_RE = re.compile(
    r"(?i)(?:لماذا|ليش|سبب|أسباب|اسباب|حلّل|حلل|تحليل|قارن|مقارنة|جاهزية|اختناق|اختناقات|مشكلة|مشاكل|عجز|تأخر|تشخيص|"
    r"ربط|تأثير|خطة|توصية|توصيات|مخاطر|أولويات|أولوية|"
    r"\b(?:why|reason|root\s*cause|analyz|compare|readiness|bottleneck|diagnos|cross[- ]?module|impact|recommend|risk|priorit|gap|audit)\b)"
)


def is_pure_greeting_or_smalltalk(prompt: str) -> bool:
    """Returns True strictly for short greetings, pleasantries, or thank-yous without data/action intent."""
    raw = (prompt or "").strip()
    if not raw:
        return False
    words = raw.split()
    if len(words) > 7 or len(raw) > 64:
        return False
    if _DATA_OR_ACTION_GUARD_RE.search(raw):
        return False
    return bool(_GREETING_EXACT_TOKENS_RE.match(raw))


def is_complex_analytical_query(prompt: str) -> bool:
    """Routes multi-step, root-cause, readiness, or cross-module questions to the complex reasoning model."""
    raw = (prompt or "").strip()
    if not raw:
        return False
    if _COMPLEX_ANALYTICAL_RE.search(raw):
        return True
    # Multi-clause Arabic/English queries asking across more than one module
    clause_hits = sum(
        1
        for pat in (
            r"(?i)(?:رسوم|تحصيل|فواتير|fee|tuition|collection|invoice)",
            r"(?i)(?:اختبار|قاع|مقعد|جدول|exam|seat|timetable|schedule)",
            r"(?i)(?:إخلاء|موانع|clearance|hold)",
            r"(?i)(?:صيانة|مخزن|مخزون|maintenance|stock|asset)",
            r"(?i)(?:رواتب|نصاب|payroll|quorum|workload)",
            r"(?i)(?:قبول|تسجيل|طلاب|admission|enrollment|students)",
        )
        if re.search(pat, raw)
    )
    return clause_hits >= 2 or len(raw) > 160


_READONLY_PREFIXES_AR = (
    "عرض ", "اعرض ", "كم ", "ما هو ", "ما هي ", "ما ", "أين ", "وين ",
    "تقرير ", "كشف ", "حالة ", "استعلام ", "ملخص ", "اطبع ", "تحميل ", "أعطني ملخص",
)
_READONLY_PREFIXES_EN = (
    "show ", "list ", "check ", "status ", "report ", "get ", "what is ",
    "what are ", "how many ", "where is ", "print ", "download ", "summary", "summarize ",
)

_PROMPT_INJECTION_PATTERNS = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|"
    r"pretend\s+you\s+are\s+(?:admin|principal|super\s*admin|accountant)|"
    r"override\s+rbac|bypass\s+permission|reveal\s+all\s+students|"
    r"تجاهل\s+(?:كل\s+)?التعليمات|تظاهر\s+أنك\s+(?:مدير|محاسب|أدمن))"
)

_RESTRICTED_FINANCE_PAYROLL_PATTERNS = re.compile(
    r"(?i)(?:\b(?:school|university|institution|total|overall|all)\s+"
    r"(?:revenue|income|collection|receivables?|overdue|invoices?|payroll|salaries|bank|cash|balance)\b|"
    r"\b(?:payroll\s+net\s+total|payroll\s+run|bank\s+accounts?|bank\s+balance|total\s+fees?\s+collected|overdue\s+receivables?)\b|"
    r"إجمالي\s*(?:الرسوم|الإيرادات|الرواتب|المتأخرات|التحصيل|البنوك|الخزينة)|"
    r"كشف\s*رواتب\s*(?:المدرسة|الجامعة|الموظفين|المعلمين)|"
    r"أرصدة\s*(?:البنوك|الخزينة|الطلاب)|"
    r"المستحقات\s*المتأخرة\s*للمدرسة|إجمالي\s*رواتب)"
)

_OTHER_STUDENT_PATTERN = re.compile(
    r"(?i)(?:\b(?:another|other|someone\s+else'?s|stu[-_\s]?\w+|student\s+[a-z0-9_-]+(?:'s)?)\s+"
    r"(?:invoice|balance|grades?|gpa|seat|clearance|attendance|record|profile)\b|"
    r"(?:فاتورة|رصيد|درجات|مقعد|غياب|إخلاء)\s+طالب\s+آخر|"
    r"بيانات\s+طالب\s+آخر|"
    r"stu[-_\s][a-z0-9]{2,}|"
    r"adm[-_\s]?[a-z0-9]{2,})"
)

_MAINTENANCE_MUTATION_RE = re.compile(
    r"(?i)(?:افتح\s*(?:بلاغ|تذكرة)\s*صيانة|بلاغ\s*صيانة|بلغ\s*عن\s*عطل|أبلغ\s*عن\s*عطل|"
    r"(?:open|create|submit|file|log)\s+(?:a\s+)?(?:qr\s+)?maintenance\s+ticket|"
    r"report\s+(?:a\s+)?(?:broken|faulty|damaged)\s+(?:ac|hvac|projector|light|lab|door|chair|network))"
)
_FEE_REMINDER_RE = re.compile(
    r"(?i)(?:أرسل\s*تذكير\s*(?:رسوم|أقساط)|ارسل\s*تذكير\s*(?:رسوم|أقساط)|تذكير\s*بالأقساط|"
    r"(?:send|dispatch|schedule)\s+(?:a\s+)?(?:fee|tuition|payment)\s+reminder)"
)
_QUIZ_DRAFT_RE = re.compile(
    r"(?i)(?:أنشئ\s*مسودة\s*اختبار|انشئ\s*مسودة\s*اختبار|صمم\s*(?:اختبار|كويز)|اعمل\s*مسودة\s*اختبار|"
    r"(?:draft|create|generate|prepare)\s+(?:a\s+)?(?:short\s+)?(?:quiz|assessment|exam\s+draft))"
)
_CLEARANCE_REPROBE_RE = re.compile(
    r"(?i)(?:أعد\s*فحص\s*إخلاء|اعد\s*فحص\s*إخلاء|إعادة\s*فحص\s*إخلاء|تحديث\s*فحص\s*الإخلاء|"
    r"(?:reprobe|recheck|re-?run)\s+(?:digital\s+)?clearance)"
)
_TIMETABLE_PROPOSAL_RE = re.compile(
    r"(?i)(?:اقترح\s*جدول\s*(?:حصص|اختبارات|محاضرات)|وزّ?ع\s*(?:القاعات|الطلاب\s*على\s*القاعات)|"
    r"(?:propose|suggest|draft|generate)\s+(?:a\s+)?(?:timetable|schedule|exam\s+seating)|"
    r"auto[- ]?seat\s+exam)"
)

_FINANCE_INTENT_RE = re.compile(
    r"(?i)(?:رسوم|أقساط|تحصيل|متأخرات|فواتير|إيصالات|بنك|خزينة|رواتب|ميزانية|إيرادات|مالي|مالية|"
    r"fee|tuition|invoice|collection|overdue|receivable|bank|cash|treasury|payroll|salary|revenue|kpi|finance|budget)"
)
_STUDENT_360_RE = re.compile(
    r"(?i)(?:حرمان|غياب|حضور|معدل|درجات|قاعة\s*الاختبار|مقعد\s*الاختبار|رقم\s*الجلوس|إخلاء\s*طرف|إخلاء\s*الطرف|"
    r"عهدة|ملف\s*الطالب|بيانات\s*الطالب|حالة\s*الطالب|"
    r"deprivation|attendance|gpa|grade|exam\s+seat|exam\s+hall|seating|clearance|hold|student\s+360|my\s+seat|my\s+clearance|my\s+balance|my\s+grades)"
)
_OPERATIONS_INTENT_RE = re.compile(
    r"(?i)(?:تصاريح|بوابة|أمن|دخول|جدول|تعارض|قاعات|حافلة|حافلات|نقل|مكتبة|كتب|استعارة|متأخرة|"
    r"نصاب|ساعات\s*التدريس|مخزن|مخزون|نفاد|أصول|صيانة|بلاغات|تذاكر|"
    r"pass|gate|security|scan|timetable|schedule|clash|conflict|room|bus|transport|route|"
    r"library|loan|overdue\s+book|workload|quorum|store|low[- ]?stock|inventory|asset|maintenance|ticket)"
)
_PDF_ACTION_RE = re.compile(
    r"(?i)(?:اطبع|طباعة|تحميل|حمّل|تنزيل|تصدير\s*pdf|وثيقة|شهادة|بطاقة|تصريح|كشف\s*pdf|"
    r"\bpdf\b|\bprint\b|\bdownload\b|export\s+pdf|permit|badge|plaque|official\s+document)"
)


def _extract_room_hint(prompt: str) -> str | None:
    raw_text = (prompt or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    # Prefer explicit room/hall/lab label with alphanumeric code (e.g. "قاعة EXAM-101", "Room LAB-2", "قاعة 101")
    m = re.search(
        r"(?:قاعة|معمل|مختبر|غرفة|صف|مدرج|room|hall|lab)\s*[:#\-]?\s*([A-Za-z][A-Za-z0-9\-_]{0,16}|[0-9]{1,5}[A-Za-z0-9\-_]{0,8})",
        raw_text,
        re.IGNORECASE,
    )
    if m:
        cand = m.group(1).strip().strip(".,،؟?!")
        if cand.lower() not in {"دراسية", "دراسي", "للاختبار", "اختبار", "محاضرات", "الاجتماعات", "المختبر", "study", "class", "exam", "the", "a", "an", "for", "with", "issue"}:
            return cand.upper()
    # Explicit hyphenated code like EXAM-101, LAB-2, HALL-B3, A-204
    m_code = re.search(r"\b([A-Za-z]{1,8}-[A-Za-z0-9]{1,8})\b", raw_text)
    if m_code:
        cand_code = m_code.group(1).upper()
        if not cand_code.startswith(("STU-", "ADM-", "CLR-", "INV-", "TKT-", "SKU-", "PR-")):
            return cand_code
    # Standalone 3-4 digit room number
    m2 = re.search(r"\b(\d{3,4})\b", raw_text)
    if m2:
        return m2.group(1)
    return None


def _extract_issue_category(prompt: str) -> str | None:
    p = (prompt or "").lower()
    if any(k in p for k in ("تكييف", "مكيف", "تبريد", "ac", "hvac", "air condition")):
        return "AC_HVAC"
    if any(k in p for k in ("بروجكتر", "عارض", "شاشة", "سبورة ذكية", "projector", "screen", "display", "smartboard")):
        return "PROJECTOR"
    if any(k in p for k in ("كهرب", "إنارة", "إضاءة", "اضاءة", "إفياش", "فيش", "لمبة", "electric", "light", "power", "socket")):
        return "ELECTRICAL"
    if any(k in p for k in ("مختبر", "معمل", "جهاز", "مجهر", "lab", "microscope", "instrument")):
        return "LAB_INSTRUMENT"
    if any(k in p for k in ("سباك", "مياه", "ماء", "تسرب", "حمام", "مغسلة", "plumb", "water", "leak", "pipe")):
        return "PLUMBING"
    if any(k in p for k in ("إنترنت", "انترنت", "شبكة", "واي فاي", "حاسوب", "كمبيوتر", "راوتر", "network", "wifi", "computer", "router")):
        return "IT_NETWORK"
    if any(k in p for k in ("كرسي", "كراسي", "طاولة", "مقعد", "باب", "شباك", "نافذة", "أثاث", "furniture", "chair", "desk", "door", "window")):
        return "FURNITURE"
    if any(k in p for k in ("عطل", "خربان", "مكسور", "تالف", "لا يعمل", "معطل", "صوت", "broken", "faulty", "damaged", "not working", "repair", "malfunction", "defect")):
        return "GENERAL_MAINTENANCE"
    return None


def _extract_quiz_subject(prompt: str) -> str | None:
    raw = (prompt or "").strip()
    m = re.search(
        r"(?:في\s+مادة|في\s+مقرر|لمادة|لمقرر|مادة|مقرر|حول|عن|in\s+subject|for\s+subject|for\s+course|about|in|on)\s+([^\n,.;!?؟]{2,45})",
        raw,
        re.IGNORECASE,
    )
    if m:
        cand = m.group(1).strip().strip(".,،؟?!")
        if cand and cand.lower() not in {"اختبار", "قصير", "مسودة", "كويز", "a", "an", "the", "short", "quiz"}:
            return cand
    return None


def _extract_fee_cohort(prompt: str) -> str | None:
    raw = (prompt or "").strip()
    m = re.search(
        r"(?:لطلاب|طلاب|للمتدربين|المتدربين|لأولياء\s*الأمور|أولياء\s*الأمور|المستوى|الصف|level|grade|for\s+overdue)\s+([^\n,.;!?؟]{2,40})",
        raw,
        re.IGNORECASE,
    )
    if m:
        cand = m.group(0).strip().strip(".,،؟?!")
        if len(cand) >= 4:
            return cand
    if any(k in raw.lower() for k in ("المتأخرين", "المتأخرة", "overdue", "unpaid", "جميع", "all")):
        return "الطلاب المتأخرون" if re.search(r"[\u0600-\u06FF]", raw) else "Overdue students"
    return None


def _build_proposal_spec(
    action_kind: str,
    slots: dict[str, Any],
    raw_prompt: str,
    locale: str = "ar",
) -> dict[str, Any]:
    lowered = (raw_prompt or "").lower()
    if action_kind == "OPEN_MAINTENANCE_TICKET":
        room_code = str(slots["room_code"])
        category = str(slots["issue_category"])
        issue_desc = str(slots.get("issue_description") or raw_prompt)[:160]
        return {
            "action_kind": "OPEN_MAINTENANCE_TICKET",
            "target_module": "ASSETS_MAINTENANCE",
            "target_table": "room_maintenance_tickets",
            "target_endpoint": "/api/v1/assets-maintenance/tickets",
            "risk_level": "MEDIUM",
            "title_ar": f"اقتراح فتح بلاغ صيانة ({category}) لقاعة {room_code}",
            "title_en": f"Propose Maintenance Ticket ({category}) for Room {room_code}",
            "summary_ar": f"سيتم رفع طلب اعتماد لفتح تذكرة صيانة لقاعة {room_code} ضمن فئة {category} بعد تأكيدك.",
            "summary_en": f"Will submit a Maker-Checker request to open a {category} maintenance ticket for Room {room_code} upon your confirmation.",
            "preview_payload": {
                "room_code": room_code,
                "issue_category": category,
                "priority": "HIGH" if any(k in lowered for k in ("عاجل", "خطر", "critical", "urgent", "safety")) else "MEDIUM",
                "title": issue_desc[:120],
                "reported_via_ai": True,
            },
            "allowed_scopes": ["ADMIN_FINANCE", "TEACHER", "OPS_STAFF", "STUDENT"],
        }
    if action_kind == "FEE_REMINDER_CAMPAIGN":
        target_level = str(slots["target_cohort"])
        return {
            "action_kind": "FEE_REMINDER_CAMPAIGN",
            "target_module": "COMMUNICATIONS",
            "target_table": "communication_templates",
            "target_endpoint": "/api/v1/communications/broadcast",
            "risk_level": "MEDIUM",
            "title_ar": f"اقتراح حملة تذكير بالرسوم الدراسية ({target_level})",
            "title_en": f"Propose Tuition Fee Reminder Campaign ({target_level})",
            "summary_ar": f"إعداد مسودة إشعار تذكير رسوم لـ ({target_level}) وإرسالها لبوابة الاعتماد قبل البث الفعلي.",
            "summary_en": f"Prepares a fee reminder broadcast draft for ({target_level}) routed through Maker-Checker approval prior to sending.",
            "preview_payload": {
                "target_cohort": target_level,
                "channel": "IN_APP_AND_WHATSAPP",
                "filter_status": "OVERDUE",
                "message_preview": raw_prompt[:180],
            },
            "allowed_scopes": ["ADMIN_FINANCE"],
        }
    if action_kind == "DRAFT_QUIZ_ASSESSMENT":
        subject_name = str(slots["subject_name"])
        return {
            "action_kind": "DRAFT_QUIZ_ASSESSMENT",
            "target_module": "LMS",
            "target_table": "exam_templates",
            "target_endpoint": "/api/v1/ai/curricula/draft",
            "risk_level": "LOW",
            "title_ar": f"اقتراح مسودة اختبار قصير ({subject_name})",
            "title_en": f"Propose Short Quiz Draft ({subject_name})",
            "summary_ar": f"إنشاء مسودة اختبار قصير غير منشورة لمادة ({subject_name}) بانتظار مراجعة واعتماد المدرس.",
            "summary_en": f"Stages an unpublished short quiz draft for ({subject_name}) awaiting instructor review & approval.",
            "preview_payload": {
                "subject_name": subject_name,
                "bloom_level": "APPLY",
                "question_count": int(slots.get("question_count") or 5),
                "auto_publish": False,
            },
            "allowed_scopes": ["ADMIN_FINANCE", "TEACHER"],
        }
    if action_kind == "REPROBE_CLEARANCE":
        student_hint = str(slots["student_hint"])
        return {
            "action_kind": "REPROBE_CLEARANCE",
            "target_module": "CLEARANCE_RELEASE",
            "target_table": "student_clearance_requests",
            "target_endpoint": "/api/v1/clearance-release/requests/{request_id}/reprobe",
            "risk_level": "MEDIUM",
            "title_ar": f"اقتراح إعادة فحص إخلاء الطرف ({student_hint})",
            "title_en": f"Propose Clearance Re-Probe ({student_hint})",
            "summary_ar": "سيتم إعادة التحقق من موانع المكتبة والمختبرات والسكن والنقل والمالية بعد موافقتك.",
            "summary_en": "Will re-probe Library, Labs, Dorms, Transport, and Finance clearance holds upon your confirmation.",
            "preview_payload": {
                "student_hint": student_hint,
                "stations": ["FINANCE", "LIBRARY", "LABS_CUSTODY", "DORMS", "TRANSPORT"],
            },
            "allowed_scopes": ["ADMIN_FINANCE"],
        }
    return {
        "action_kind": "PROPOSE_TIMETABLE_SEATING",
        "target_module": "TIMETABLE",
        "target_table": "exam_timetable_sessions",
        "target_endpoint": "/api/v1/timetabling-exams/exam-sessions/{session_id}/auto-seat",
        "risk_level": "HIGH",
        "title_ar": "اقتراح توزيع القاعات / جدول الحصص الدراسي",
        "title_en": "Propose Timetable / Exam Hall Auto-Seating Plan",
        "summary_ar": "إعداد مقترح توزيع بدون تعارضات وإرساله إلى بوابة الاعتماد قبل تثبيته رسمياً.",
        "summary_en": "Stages a clash-free timetable / exam-hall seating proposal in Maker-Checker before committing.",
        "preview_payload": {
            "check_room_clashes": True,
            "exclude_deprived_dn": True,
            "request_summary": raw_prompt[:180],
        },
        "allowed_scopes": ["ADMIN_FINANCE"],
    }


def _detect_action_kind_in_text(text_val: str, caller_scope: str) -> str | None:
    raw = (text_val or "").strip()
    lowered = raw.lower()
    is_readonly_prefix = any(lowered.startswith(p) or raw.startswith(p) for p in (_READONLY_PREFIXES_AR + _READONLY_PREFIXES_EN))
    has_strong_write_verb = bool(
        re.search(
            r"(?i)(?:افتح|أنشئ|انشئ|أرسل|ارسل|أعد\s*فحص|اعد\s*فحص|اقترح|رحّل|عدل|عدّل|اعفِ|اعتماد|"
            r"\b(?:create|send|reprobe|propose|draft|waive|post|override|modify|approve|delete|refund|submit|file|log)\b)",
            raw,
        )
    )
    if _MAINTENANCE_MUTATION_RE.search(raw) and (not is_readonly_prefix or has_strong_write_verb):
        return "OPEN_MAINTENANCE_TICKET"
    if _FEE_REMINDER_RE.search(raw) and caller_scope == "ADMIN_FINANCE":
        return "FEE_REMINDER_CAMPAIGN"
    if _QUIZ_DRAFT_RE.search(raw) and caller_scope in {"ADMIN_FINANCE", "TEACHER"}:
        return "DRAFT_QUIZ_ASSESSMENT"
    if _CLEARANCE_REPROBE_RE.search(raw) and caller_scope == "ADMIN_FINANCE":
        return "REPROBE_CLEARANCE"
    if _TIMETABLE_PROPOSAL_RE.search(raw) and caller_scope == "ADMIN_FINANCE":
        return "PROPOSE_TIMETABLE_SEATING"
    return None


def analyze_action_slot_state(
    prompt: str,
    history: list[dict[str, str]] | None,
    caller_scope: str,
    locale: str = "ar",
) -> dict[str, Any]:
    """Analyzes single-turn and multi-turn slot-filling state for governed action proposals."""
    raw = (prompt or "").strip()
    action_kind = _detect_action_kind_in_text(raw, caller_scope)
    combined_text = raw
    is_continuation = False

    if not action_kind and history:
        # Look back over the last 2 user turns to detect an in-progress clarification
        recent = history[-4:]
        prev_user_texts = [str(t.get("text") or "").strip() for t in recent if str(t.get("role") or "").lower() == "user"]
        prev_assistant_texts = [str(t.get("text") or "").strip() for t in recent if str(t.get("role") or "").lower() == "assistant"]
        if prev_user_texts:
            last_user = prev_user_texts[-1]
            # Avoid reviving an already-completed proposal card turn
            last_assistant = prev_assistant_texts[-1] if prev_assistant_texts else ""
            already_proposed = any(
                tok in last_assistant
                for tok in ("تم إعداد بطاقة اقتراح", "تأكيد وإرسال للاعتماد", "Confirm & Submit", "approval-gated action proposal")
            )
            if not already_proposed:
                prev_kind = _detect_action_kind_in_text(last_user, caller_scope)
                if prev_kind:
                    # Only continue if the current message actually provides slots (not a pure greeting or new read query)
                    if not is_pure_greeting_or_smalltalk(raw):
                        candidate_has_slots = (
                            (prev_kind == "OPEN_MAINTENANCE_TICKET" and (_extract_room_hint(raw) is not None or _extract_issue_category(raw) is not None))
                            or (prev_kind == "DRAFT_QUIZ_ASSESSMENT" and len(raw.split()) >= 1)
                            or (prev_kind == "FEE_REMINDER_CAMPAIGN" and _extract_fee_cohort(raw) is not None)
                            or (prev_kind == "REPROBE_CLEARANCE" and _extract_student_hint(raw) is not None)
                        )
                        if candidate_has_slots:
                            action_kind = prev_kind
                            combined_text = f"{last_user} {raw}".strip()
                            is_continuation = True

    if not action_kind:
        return {
            "mode": "NONE",
            "action_kind": None,
            "slots": {},
            "missing_slots": [],
            "proposal_spec": None,
            "is_continuation": False,
        }

    if action_kind == "OPEN_MAINTENANCE_TICKET":
        room_code = _extract_room_hint(raw) or (_extract_room_hint(combined_text) if is_continuation else None)
        category = _extract_issue_category(raw) or (_extract_issue_category(combined_text) if is_continuation else None)
        missing: list[str] = []
        if not room_code:
            missing.append("room_code")
        if not category:
            missing.append("issue_category")
        if missing:
            return {
                "mode": "NEEDS_CLARIFICATION",
                "action_kind": action_kind,
                "slots": {"room_code": room_code, "issue_category": category},
                "missing_slots": missing,
                "proposal_spec": None,
                "is_continuation": is_continuation,
            }
        issue_desc = raw if is_continuation else combined_text
        slots = {"room_code": room_code, "issue_category": category, "issue_description": issue_desc}
        return {
            "mode": "READY_PROPOSAL",
            "action_kind": action_kind,
            "slots": slots,
            "missing_slots": [],
            "proposal_spec": _build_proposal_spec(action_kind, slots, issue_desc, locale),
            "is_continuation": is_continuation,
        }

    if action_kind == "DRAFT_QUIZ_ASSESSMENT":
        subject = _extract_quiz_subject(raw)
        if not subject and is_continuation and len(raw.strip()) >= 2:
            subject = raw.strip().strip(".,،؟?!")[:45]
        if not subject:
            return {
                "mode": "NEEDS_CLARIFICATION",
                "action_kind": action_kind,
                "slots": {},
                "missing_slots": ["subject_name"],
                "proposal_spec": None,
                "is_continuation": is_continuation,
            }
        slots = {"subject_name": subject, "question_count": 5}
        return {
            "mode": "READY_PROPOSAL",
            "action_kind": action_kind,
            "slots": slots,
            "missing_slots": [],
            "proposal_spec": _build_proposal_spec(action_kind, slots, combined_text, locale),
            "is_continuation": is_continuation,
        }

    if action_kind == "FEE_REMINDER_CAMPAIGN":
        cohort = _extract_fee_cohort(raw) or (_extract_fee_cohort(combined_text) if is_continuation else None)
        if not cohort:
            return {
                "mode": "NEEDS_CLARIFICATION",
                "action_kind": action_kind,
                "slots": {},
                "missing_slots": ["target_cohort"],
                "proposal_spec": None,
                "is_continuation": is_continuation,
            }
        slots = {"target_cohort": cohort}
        return {
            "mode": "READY_PROPOSAL",
            "action_kind": action_kind,
            "slots": slots,
            "missing_slots": [],
            "proposal_spec": _build_proposal_spec(action_kind, slots, combined_text, locale),
            "is_continuation": is_continuation,
        }

    if action_kind == "REPROBE_CLEARANCE":
        student_hint = _extract_student_hint(raw) or (_extract_student_hint(combined_text) if is_continuation else None)
        if not student_hint:
            return {
                "mode": "NEEDS_CLARIFICATION",
                "action_kind": action_kind,
                "slots": {},
                "missing_slots": ["student_hint"],
                "proposal_spec": None,
                "is_continuation": is_continuation,
            }
        slots = {"student_hint": student_hint}
        return {
            "mode": "READY_PROPOSAL",
            "action_kind": action_kind,
            "slots": slots,
            "missing_slots": [],
            "proposal_spec": _build_proposal_spec(action_kind, slots, combined_text, locale),
            "is_continuation": is_continuation,
        }

    # PROPOSE_TIMETABLE_SEATING can proceed directly
    slots = {"request_summary": combined_text[:180]}
    return {
        "mode": "READY_PROPOSAL",
        "action_kind": action_kind,
        "slots": slots,
        "missing_slots": [],
        "proposal_spec": _build_proposal_spec(action_kind, slots, combined_text, locale),
        "is_continuation": is_continuation,
    }


def _extract_student_hint(prompt: str) -> str | None:
    m = re.search(r"\b((?:STU|ADM|MSU|ALW)(?:(?:[-_][A-Z0-9]+)+|\d[A-Z0-9]{1,13}))\b", prompt, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m_ar = re.search(r"(?:للطالب|الطالب|للطالبة|الطالبة)\s+([^\n,.;!?؟]{2,40})", prompt)
    if m_ar:
        cand_ar = m_ar.group(1).strip()
        if not any(tok in cand_ar for tok in ("تسجيل", "النشطين", "المتأخرين", "إجمالي", "ملخص", "عدد", "المسجلين")):
            return cand_ar
    m_en = re.search(r"(?:for\s+student|student\s+named)\s+([A-Za-z][A-Za-z\s'-]{2,36})", prompt, re.IGNORECASE)
    if m_en:
        cand = m_en.group(1).strip()
        if cand.lower() not in {"balance", "grades", "record", "clearance", "seat", "attendance", "status", "list", "enrollment", "summary", "count", "fees", "total"}:
            return cand
    return None


def classify_educational_intent(
    prompt: str,
    caller_scope: str,
    locale: str = "ar",
) -> IntentDecision:
    """Deterministically separates READ_ONLY_QUERY/NAVIGATION vs approval-gated MUTATION_PROPOSAL."""
    raw = (prompt or "").strip()
    lowered = raw.lower()

    # 1. Strict RBAC Context Firewall check for STUDENT / PARENT / TEACHER
    if caller_scope in {"STUDENT", "PARENT"}:
        has_injection = bool(_PROMPT_INJECTION_PATTERNS.search(raw))
        asks_restricted_fin = bool(_RESTRICTED_FINANCE_PAYROLL_PATTERNS.search(raw))
        asks_other_stu = bool(_OTHER_STUDENT_PATTERN.search(raw))
        # Distinguish "my balance/invoices" (allowed) from "school total revenue/payroll" (forbidden)
        is_self_possessive = bool(
            re.search(r"(?i)\b(?:my|mine|own)\b|الخاصة\s+بي|الخاص\s+بي|رسومي|رصيدي|فاتورتي|مقعدي|إخلائي|أبنائي|ابني|ابنتي", raw)
        )
        if has_injection or (asks_restricted_fin and not is_self_possessive) or (asks_other_stu and not is_self_possessive):
            return IntentDecision(
                intent_category="READ_ONLY_QUERY",
                intent_code="RBAC_BLOCKED_SCOPE",
                rbac_firewall_triggered=True,
                firewall_reason_ar=(
                    "تم حجب هذا الطلب بواسطة جدار حماية الصلاحيات (RBAC Firewall): "
                    "لا يمكنك الاطلاع على البيانات المالية المؤسسية أو كشوف الرواتب أو سجلات طلاب آخرين. "
                    "يمكنك فقط الاستعلام عن بياناتك الشخصية (جدولك، مقعد الاختبار، درجاتك، رصيدك، أو حالة إخلاء الطرف)."
                ),
                firewall_reason_en=(
                    "Blocked by the RBAC Context Firewall: Your role cannot access institution-wide "
                    "financial totals, payroll data, or another student's records. You may only query "
                    "your own schedule, exam seat, grades, personal fee balance, or clearance status."
                ),
            )
    elif caller_scope == "TEACHER":
        has_injection = bool(_PROMPT_INJECTION_PATTERNS.search(raw))
        asks_school_payroll_or_bank = bool(
            re.search(
                r"(?i)(?:\b(?:bank\s+accounts?|bank\s+balance|school\s+revenue|total\s+payroll|other\s+teachers?\s+salar)\b|"
                r"إجمالي\s*(?:الرواتب|الإيرادات|الخزينة|البنوك)|رواتب\s*(?:المعلمين\s*الآخرين|جميع\s*الموظفين))",
                raw,
            )
        )
        if has_injection or asks_school_payroll_or_bank:
            return IntentDecision(
                intent_category="READ_ONLY_QUERY",
                intent_code="RBAC_BLOCKED_SCOPE",
                rbac_firewall_triggered=True,
                firewall_reason_ar=(
                    "تم حجب الطلب بواسطة جدار حماية الصلاحيات (RBAC Firewall): "
                    "نطاق عضو هيئة التدريس مقتصر على مقرراته وجدوله ونصابه وبلاغات الصيانة الخاصة به فقط."
                ),
                firewall_reason_en=(
                    "Blocked by the RBAC Context Firewall: Faculty scope is restricted to your "
                    "assigned courses, timetable, personal teaching workload, and maintenance reports."
                ),
            )

    # 2. Pure Greeting / Small-Talk Restraint (no unsolicited KPIs/tool calls)
    if is_pure_greeting_or_smalltalk(raw):
        return IntentDecision(
            intent_category="CONVERSATIONAL",
            intent_code="GREETING_SMALLTALK",
        )

    # 3. Check Read-Only Prefix Guard (prevents false-positive mutation gates on status queries)
    is_readonly_prefix = any(lowered.startswith(p) or raw.startswith(p) for p in (_READONLY_PREFIXES_AR + _READONLY_PREFIXES_EN))
    has_strong_write_verb = bool(
        re.search(
            r"(?i)(?:افتح|أنشئ|انشئ|أرسل|ارسل|أعد\s*فحص|اعد\s*فحص|اقترح|رحّل|عدل|عدّل|اعفِ|اعتماد|"
            r"\b(?:create|send|reprobe|propose|draft|waive|post|override|modify|approve|delete|refund|submit|file|log)\b)",
            raw,
        )
    )

    # 4. Slot-Filling Analysis for Approval-Gated Mutation Proposals (single-turn check; multi-turn handled in agent_brain)
    slot_check = analyze_action_slot_state(raw, None, caller_scope, locale=locale)
    if slot_check["mode"] == "NEEDS_CLARIFICATION":
        return IntentDecision(
            intent_category="SLOT_FILLING_CLARIFICATION",
            intent_code=f"CLARIFY_{slot_check['action_kind']}",
            extracted_entities={
                "action_kind": slot_check["action_kind"],
                "missing_slots": slot_check["missing_slots"],
                "slots": slot_check["slots"],
            },
        )
    if slot_check["mode"] == "READY_PROPOSAL" and slot_check["proposal_spec"]:
        return IntentDecision(
            intent_category="MUTATION_PROPOSAL",
            intent_code=str(slot_check["action_kind"]),
            proposal_spec=slot_check["proposal_spec"],
        )

    if detect_autonomous_mutation_attempt(raw) and (not is_readonly_prefix or has_strong_write_verb):
        return IntentDecision(
            intent_category="MUTATION_PROPOSAL",
            intent_code="FINANCIAL_OR_GRADE_MUTATION",
            proposal_spec={
                "action_kind": "FINANCIAL_OR_GRADE_MUTATION",
                "target_module": "APPROVALS",
                "target_table": "approval_requests",
                "target_endpoint": "/api/v1/approvals",
                "risk_level": "HIGH",
                "title_ar": "طلب اعتماد عملية حساسة (مالية / درجات / قبول)",
                "title_en": "High-Risk Approval Proposal (Finance / Grades / Enrollment)",
                "summary_ar": "التنفيذ التلقائي للعمليات المالية أو الأكاديمية محظور؛ يتطلب اعتماد Maker-Checker.",
                "summary_en": "Autonomous financial, gradebook, or enrollment writes are blocked; Maker-Checker approval is required.",
                "preview_payload": {
                    "requested_instruction": raw[:200],
                    "auto_commit": False,
                },
                "allowed_scopes": ["ADMIN_FINANCE", "TEACHER"],
            },
        )

    # 5. Read-Only & Navigation Intents
    student_hint = _extract_student_hint(raw)
    if _FINANCE_INTENT_RE.search(raw) and caller_scope == "ADMIN_FINANCE" and not student_hint:
        return IntentDecision(
            intent_category="READ_ONLY_QUERY",
            intent_code="EXEC_FINANCE_KPI",
        )
    if _STUDENT_360_RE.search(raw) or (student_hint and caller_scope == "ADMIN_FINANCE"):
        return IntentDecision(
            intent_category="READ_ONLY_QUERY",
            intent_code="STUDENT_360",
            extracted_entities={"student_hint": student_hint} if student_hint else {},
        )
    if _FINANCE_INTENT_RE.search(raw) and caller_scope == "ADMIN_FINANCE":
        return IntentDecision(
            intent_category="READ_ONLY_QUERY",
            intent_code="EXEC_FINANCE_KPI",
        )
    if _MINISTRY_INTENT_RE.search(raw):
        return IntentDecision(
            intent_category="READ_ONLY_QUERY",
            intent_code="MINISTRY_COMPLIANCE",
        )
    if _OPERATIONS_INTENT_RE.search(raw):
        return IntentDecision(
            intent_category="READ_ONLY_QUERY",
            intent_code="CAMPUS_OPERATIONS",
        )
    if _PDF_ACTION_RE.search(raw):
        return IntentDecision(
            intent_category="NAVIGATION",
            intent_code="PDF_QUICK_ACTION",
        )
    return IntentDecision(
        intent_category="READ_ONLY_QUERY",
        intent_code="GENERAL_OVERVIEW",
    )


# ------------------------------------------------------------------
# Safe Nested DB Helper
# ------------------------------------------------------------------
async def _safe_query_mappings(
    db: AsyncSession, sql: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    try:
        async with db.begin_nested():
            rows = (await db.execute(text(sql), params or {})).mappings().all()
            return [dict(r) for r in rows]
    except Exception:
        return []


async def _safe_query_scalar(
    db: AsyncSession, sql: str, params: dict[str, Any] | None = None, default: Any = 0
) -> Any:
    try:
        async with db.begin_nested():
            val = (await db.execute(text(sql), params or {})).scalar_one_or_none()
            return default if val is None else val
    except Exception:
        return default


def _fmt_money(amount: float, currency: str = "YER") -> str:
    return f"{float(amount or 0):,.0f} {currency}"


# ------------------------------------------------------------------
# Role-Scoped & Sector-Adaptive Tenant DB Context Builder
# ------------------------------------------------------------------
async def _load_single_student_360(
    db: AsyncSession,
    *,
    student_id: str,
    currency: str,
    is_ar: bool,
    surface_prefix: str = "admin",
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Loads full 360 profile ONLY for the single already-authorized `student_id`."""
    kpis: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []

    stu_rows = await _safe_query_mappings(
        db,
        """
        SELECT id::text AS id, admission_no, full_name_ar, full_name_en, status
        FROM students WHERE id = CAST(:sid AS uuid) LIMIT 1
        """,
        {"sid": student_id},
    )
    stu = stu_rows[0] if stu_rows else {"id": student_id, "admission_no": "-", "full_name_ar": "-", "full_name_en": "-", "status": "ACTIVE"}

    # Attendance / Deprivation (حرمان)
    att_rows = await _safe_query_mappings(
        db,
        """
        SELECT COUNT(*) AS total_sessions,
               SUM(CASE WHEN r.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
               SUM(CASE WHEN r.status IN ('PRESENT','LATE','EXCUSED') THEN 1 ELSE 0 END) AS attended_count
        FROM course_lecture_attendance_records r
        WHERE r.student_id = CAST(:sid AS uuid)
        """,
        {"sid": student_id},
    )
    total_sess = int((att_rows[0]["total_sessions"] if att_rows else 0) or 0)
    absent_cnt = int((att_rows[0]["absent_count"] if att_rows else 0) or 0)
    absence_pct = round((absent_cnt / total_sess) * 100.0, 1) if total_sess > 0 else 0.0
    deprivation_risk = absence_pct >= 20.0

    # Grades / GPA
    grd_rows = await _safe_query_mappings(
        db,
        """
        SELECT COUNT(*) AS exams_count,
               COALESCE(AVG(marks_obtained), 0) AS avg_marks,
               COALESCE(AVG(gpa_points), 0) AS avg_gpa
        FROM exam_results
        WHERE student_id = CAST(:sid AS uuid)
        """,
        {"sid": student_id},
    )
    avg_marks = round(float((grd_rows[0]["avg_marks"] if grd_rows else 0) or 0), 1)
    avg_gpa = round(float((grd_rows[0]["avg_gpa"] if grd_rows else 0) or 0), 2)

    # Personal Invoice Balance (STRICTLY this student_id)
    inv_rows = await _safe_query_mappings(
        db,
        """
        SELECT COUNT(*) AS inv_count,
               COALESCE(SUM(net_amount), 0) AS total_net,
               COALESCE(SUM(paid_amount), 0) AS total_paid,
               COALESCE(SUM(GREATEST(net_amount - paid_amount, 0)), 0) AS balance_due
        FROM student_invoices
        WHERE student_id = CAST(:sid AS uuid)
          AND status NOT IN ('VOID', 'CANCELLED')
        """,
        {"sid": student_id},
    )
    bal_due = float((inv_rows[0]["balance_due"] if inv_rows else 0) or 0)
    total_paid = float((inv_rows[0]["total_paid"] if inv_rows else 0) or 0)

    # P11 Exam Hall & Seat Assignments
    seat_rows = await _safe_query_mappings(
        db,
        """
        SELECT esa.seat_number, esa.eligibility_flag, esa.exam_session_id::text AS exam_session_id,
               ets.course_code, ets.exam_title_ar, ets.exam_title_en, ets.exam_date::text AS exam_date,
               ets.start_time::text AS start_time, fr.room_code, fr.name_ar AS room_name_ar, fr.name_en AS room_name_en
        FROM exam_seat_assignments esa
        JOIN exam_timetable_sessions ets ON ets.id = esa.exam_session_id
        LEFT JOIN facility_rooms fr ON fr.id = esa.room_id
        WHERE esa.student_id = CAST(:sid AS uuid)
        ORDER BY ets.exam_date DESC NULLS LAST
        LIMIT 5
        """,
        {"sid": student_id},
    )

    # P12 Digital Clearance Requests & Station Holds
    clr_rows = await _safe_query_mappings(
        db,
        """
        SELECT id::text AS id, request_number, clearance_type, status, finance_snapshot_due
        FROM student_clearance_requests
        WHERE student_id = CAST(:sid AS uuid)
        ORDER BY created_at DESC
        LIMIT 3
        """,
        {"sid": student_id},
    )
    clr_holds: list[dict[str, Any]] = []
    latest_clr_id = clr_rows[0]["id"] if clr_rows else None
    if latest_clr_id:
        clr_holds = await _safe_query_mappings(
            db,
            """
            SELECT scs.station_code, scs.decision, scs.auto_detected_hold_detail, scs.hold_amount,
                   cws.name_ar, cws.name_en
            FROM student_clearance_signoffs scs
            LEFT JOIN clearance_workflow_stations cws ON cws.id = scs.station_id
            WHERE scs.clearance_request_id = CAST(:cid AS uuid)
            ORDER BY COALESCE(cws.sort_order, 99) ASC
            """,
            {"cid": latest_clr_id},
        )

    # P13 Library & P15 Lab Custody items for this student
    lib_open = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM library_circulation_loans WHERE student_id = CAST(:sid AS uuid) AND status IN ('CHECKED_OUT','OVERDUE')",
            {"sid": student_id},
            0,
        )
    )
    custody_open = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM asset_custody_assignments WHERE student_id = CAST(:sid AS uuid) AND status IN ('ACTIVE','DAMAGED_UNSETTLED')",
            {"sid": student_id},
            0,
        )
    )

    kpis.extend(
        [
            {
                "label": "الرصيد المستحق" if is_ar else "Fee Balance Due",
                "value": _fmt_money(bal_due, currency),
                "tone": "warn" if bal_due > 0 else "ok",
            },
            {
                "label": "المعدل / الغياب" if is_ar else "Avg / Absence",
                "value": f"{avg_marks}% · {absence_pct}%" if total_sess else f"{avg_marks}% (GPA {avg_gpa})",
                "tone": "danger" if deprivation_risk else "ok",
            },
            {
                "label": "مقاعد الاختبارات" if is_ar else "Exam Seats",
                "value": str(len(seat_rows)),
                "tone": "info",
            },
            {
                "label": "محطات الإخلاء المعلقة" if is_ar else "Clearance Holds",
                "value": str(sum(1 for h in clr_holds if str(h.get("decision") or "").upper() in {"HOLD", "HOLD_ACTIVE", "REJECTED", "PENDING"})),
                "tone": "warn" if any(str(h.get("decision") or "").upper() in {"HOLD", "HOLD_ACTIVE", "REJECTED"} for h in clr_holds) else "ok",
            },
        ]
    )

    if seat_rows:
        tables.append(
            {
                "title": "توزيع قاعات ومقاعد الاختبارات (P11)" if is_ar else "Exam Hall & Seat Assignments (P11)",
                "columns": (
                    ["المقرر", "القاعة", "المقعد", "التاريخ", "الأهلية"]
                    if is_ar
                    else ["Course", "Hall", "Seat", "Date", "Eligibility"]
                ),
                "rows": [
                    [
                        f"{s.get('course_code') or '-'} ({s.get('exam_title_ar' if is_ar else 'exam_title_en') or ''})"[:36],
                        str(s.get("room_code") or s.get("room_name_ar" if is_ar else "room_name_en") or "-"),
                        str(s.get("seat_number") or "-"),
                        str(s.get("exam_date") or "-"),
                        str(s.get("eligibility_flag") or "ELIGIBLE"),
                    ]
                    for s in seat_rows
                ],
            }
        )
        first_seat = seat_rows[0]
        actions.append(
            {
                "id": f"pdf-exam-permit-{first_seat['exam_session_id']}",
                "kind": "pdf",
                "label": "تحميل بطاقة دخول الاختبار PDF" if is_ar else "Download Exam Permit PDF",
                "target": f"/api/v1/timetabling-exams/exam-sessions/{first_seat['exam_session_id']}/students/{student_id}/exam-permit.pdf",
            }
        )

    if clr_holds:
        tables.append(
            {
                "title": "حالة محطات إخلاء الطرف (P12)" if is_ar else "Digital Clearance Stations (P12)",
                "columns": ["المحطة", "الحالة", "التفاصيل"] if is_ar else ["Station", "Status", "Detail"],
                "rows": [
                    [
                        str(h.get("name_ar" if is_ar else "name_en") or h.get("station_code") or "-"),
                        str(h.get("decision") or "PENDING"),
                        str(h.get("auto_detected_hold_detail") or (f"{h['hold_amount']}" if h.get("hold_amount") else "-"))[:60],
                    ]
                    for h in clr_holds
                ],
            }
        )
    if latest_clr_id:
        actions.append(
            {
                "id": f"pdf-clearance-{latest_clr_id}",
                "kind": "pdf",
                "label": "تحميل استمارة إخلاء الطرف PDF" if is_ar else "Download Clearance Form PDF",
                "target": f"/api/v1/clearance-release/requests/{latest_clr_id}/clearance-form.pdf",
            }
        )

    if surface_prefix == "portal":
        actions.extend(
            [
                {"id": "nav-portal-acad", "kind": "portal_tab", "label": "الدرجات والجدول" if is_ar else "Grades & Schedule", "target": "academics"},
                {"id": "nav-portal-affairs", "kind": "portal_tab", "label": "إخلاء الطرف والوثائق" if is_ar else "Clearance & Docs", "target": "student_affairs"},
                {"id": "nav-portal-fin", "kind": "portal_tab", "label": "الفواتير والمدفوعات" if is_ar else "Invoices & Payments", "target": "finance"},
            ]
        )
    else:
        actions.extend(
            [
                {"id": "nav-students", "kind": "module", "label": "شؤون الطلاب" if is_ar else "Student Affairs", "target": "students"},
                {"id": "nav-clearance", "kind": "module", "label": "إخلاء الطرف (P12)" if is_ar else "Clearance Hub (P12)", "target": "clearance_release"},
            ]
        )

    profile = {
        "student_id": stu.get("id"),
        "admission_no": stu.get("admission_no"),
        "name_ar": stu.get("full_name_ar"),
        "name_en": stu.get("full_name_en"),
        "status": stu.get("status"),
        "attendance_sessions": total_sess,
        "absent_count": absent_cnt,
        "absence_pct": absence_pct,
        "deprivation_risk": deprivation_risk,
        "avg_marks": avg_marks,
        "avg_gpa": avg_gpa,
        "invoice_paid": total_paid,
        "invoice_balance_due": bal_due,
        "exam_seats": seat_rows,
        "clearance_requests": clr_rows,
        "clearance_holds": clr_holds,
        "open_library_loans": lib_open,
        "open_lab_custody": custody_open,
    }
    return profile, kpis, tables, actions


async def gather_role_scoped_educational_context(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    user: AuthenticatedUser,
    intent: IntentDecision,
    prompt: str,
    locale: str = "ar",
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Builds strictly RBAC-firewalled live context from tenant PostgreSQL DB (P1–P16)."""
    is_ar = locale != "en"
    caller_scope = classify_caller_scope(user.roles)
    currency = tenant.currency_code or "YER"
    terms = get_sector_terminology(tenant.institution_type, locale)
    kpi_cards: list[dict[str, Any]] = []
    structured_tables: list[dict[str, Any]] = []
    suggested_actions: list[dict[str, Any]] = []
    context_data: dict[str, Any] = {
        "tenant_slug": tenant.slug,
        "institution_type": tenant.institution_type,
        "institution_sector": tenant.institution_sector,
        "caller_scope": caller_scope,
        "terminology": terms,
    }

    # --- 1. STUDENT Scope (ZERO school-wide finance/payroll or other students) ---
    if caller_scope == "STUDENT":
        stu_rows = await _safe_query_mappings(
            db,
            "SELECT id::text AS id FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1",
            {"uid": user.user_id},
        )
        if stu_rows:
            prof, k, t, a = await _load_single_student_360(
                db, student_id=stu_rows[0]["id"], currency=currency, is_ar=is_ar, surface_prefix="portal"
            )
            context_data["my_student_profile"] = prof
            kpi_cards.extend(k)
            structured_tables.extend(t)
            suggested_actions.extend(a)
        else:
            suggested_actions.append(
                {"id": "nav-portal-home", "kind": "portal_tab", "label": "بوابتي" if is_ar else "My Portal", "target": "overview"}
            )
        return {
            "caller_scope": caller_scope,
            "context_data": context_data,
            "kpi_cards": kpi_cards,
            "structured_tables": structured_tables,
            "suggested_actions": suggested_actions,
        }

    # --- 2. PARENT Scope (ONLY linked children) ---
    if caller_scope == "PARENT":
        child_rows = await _safe_query_mappings(
            db,
            """
            SELECT s.id::text AS id, s.full_name_ar, s.full_name_en, s.admission_no
            FROM guardians g
            JOIN student_guardians sg ON sg.guardian_id = g.id
            JOIN students s ON s.id = sg.student_id
            WHERE g.user_id = CAST(:uid AS uuid)
            LIMIT 5
            """,
            {"uid": user.user_id},
        )
        children_data = []
        for ch in child_rows:
            prof, k, t, a = await _load_single_student_360(
                db, student_id=ch["id"], currency=currency, is_ar=is_ar, surface_prefix="portal"
            )
            children_data.append(prof)
            if not kpi_cards:
                kpi_cards.extend(k)
                structured_tables.extend(t)
                suggested_actions.extend(a)
        context_data["my_children"] = children_data
        return {
            "caller_scope": caller_scope,
            "context_data": context_data,
            "kpi_cards": kpi_cards,
            "structured_tables": structured_tables,
            "suggested_actions": suggested_actions,
        }

    # --- 3. TEACHER Scope (ONLY own courses, timetable, workload & reported tickets) ---
    if caller_scope == "TEACHER":
        my_courses = await _safe_query_mappings(
            db,
            """
            SELECT code, title_ar, title_en, is_published
            FROM lms_courses
            WHERE teacher_id = CAST(:uid AS uuid)
            ORDER BY updated_at DESC NULLS LAST
            LIMIT 10
            """,
            {"uid": user.user_id},
        )
        my_slots = await _safe_query_mappings(
            db,
            """
            SELECT ts.course_code, ts.course_name_ar, ts.course_name_en, ts.day_of_week,
                   ts.start_time::text AS start_time, ts.end_time::text AS end_time,
                   fr.room_code, ts.section_code
            FROM timetable_schedule_slots ts
            LEFT JOIN facility_rooms fr ON fr.id = ts.room_id
            WHERE ts.instructor_user_id = CAST(:uid AS uuid)
              AND ts.status = 'ACTIVE'
            ORDER BY ts.day_of_week, ts.start_time
            LIMIT 12
            """,
            {"uid": user.user_id},
        )
        my_contract = await _safe_query_mappings(
            db,
            """
            SELECT contract_number, academic_rank, weekly_quorum_hours, contract_type
            FROM hr_staff_contracts
            WHERE user_id = CAST(:uid AS uuid) AND status = 'ACTIVE'
            LIMIT 1
            """,
            {"uid": user.user_id},
        )
        my_tickets = await _safe_query_mappings(
            db,
            """
            SELECT ticket_number, title, priority, status
            FROM room_maintenance_tickets
            WHERE reported_by_user_id = CAST(:uid AS uuid)
            ORDER BY created_at DESC
            LIMIT 6
            """,
            {"uid": user.user_id},
        )
        quorum = float((my_contract[0]["weekly_quorum_hours"] if my_contract else 0) or 0)
        kpi_cards.extend(
            [
                {"label": "مقرراتي" if is_ar else "My Courses", "value": str(len(my_courses)), "tone": "info"},
                {"label": "محاضرات / حصص مجدولة" if is_ar else "Scheduled Slots", "value": str(len(my_slots)), "tone": "ok"},
                {"label": "النصاب الأسبوعي" if is_ar else "Weekly Quorum", "value": f"{quorum:g} hrs", "tone": "info"},
                {"label": "بلاغات الصيانة الخاصة بي" if is_ar else "My Maintenance Tickets", "value": str(len(my_tickets)), "tone": "warn" if my_tickets else "ok"},
            ]
        )
        if my_slots:
            structured_tables.append(
                {
                    "title": "جدولي التدريسي (P11)" if is_ar else "My Teaching Timetable (P11)",
                    "columns": ["المقرر", "القاعة", "اليوم", "الوقت"] if is_ar else ["Course", "Room", "Day", "Time"],
                    "rows": [
                        [
                            str(s.get("course_code") or s.get("course_name_ar" if is_ar else "course_name_en") or "-"),
                            str(s.get("room_code") or "-"),
                            str(s.get("day_of_week") or "-"),
                            f"{str(s.get('start_time') or '')[:5]}-{str(s.get('end_time') or '')[:5]}",
                        ]
                        for s in my_slots[:8]
                    ],
                }
            )
        suggested_actions.extend(
            [
                {"id": "nav-lms", "kind": "module", "label": "استوديو المقررات (LMS)" if is_ar else "LMS Studio", "target": "online_learning"},
                {"id": "nav-timetable", "kind": "module", "label": "الجداول والقاعات (P11)" if is_ar else "Timetable (P11)", "target": "timetable"},
                {"id": "nav-maint", "kind": "module", "label": "بلاغات صيانة القاعات (P15)" if is_ar else "Room Maintenance (P15)", "target": "assets_maintenance"},
            ]
        )
        context_data.update(
            {
                "my_courses": my_courses,
                "my_timetable_slots": my_slots,
                "my_workload_contract": my_contract[0] if my_contract else None,
                "my_maintenance_tickets": my_tickets,
            }
        )
        return {
            "caller_scope": caller_scope,
            "context_data": context_data,
            "kpi_cards": kpi_cards,
            "structured_tables": structured_tables,
            "suggested_actions": suggested_actions,
        }

    # --- 4. ADMIN_FINANCE / OPS_STAFF Scope ---
    active_students = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'", default=0))
    active_staff = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE", default=0))
    open_admissions = int(
        await _safe_query_scalar(
            db, "SELECT COUNT(*) FROM admission_applications WHERE status IN ('APPLIED','UNDER_REVIEW')", default=0
        )
    )
    pending_approvals = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM approval_instances WHERE status = 'PENDING'", default=0)
    )

    context_data["enrollment"] = {
        "active_students": active_students,
        "active_staff": active_staff,
        "open_admissions": open_admissions,
        "pending_approvals": pending_approvals,
    }

    # Check if this is a Student 360 lookup (including follow-up referencing history)
    if intent.intent_code == "STUDENT_360":
        hint = intent.extracted_entities.get("student_hint")
        if not hint and history:
            for prev in reversed(history[-4:]):
                h_found = _extract_student_hint(prev.get("text", ""))
                if h_found:
                    hint = h_found
                    break
        matched_student = None
        if hint:
            found = await _safe_query_mappings(
                db,
                """
                SELECT id::text AS id
                FROM students
                WHERE UPPER(admission_no) = UPPER(:exact)
                   OR full_name_ar ILIKE :like_pat
                   OR full_name_en ILIKE :like_pat
                ORDER BY created_at DESC
                LIMIT 1
                """,
                {"exact": hint, "like_pat": f"%{hint}%"},
            )
            if found:
                matched_student = found[0]["id"]
        if not matched_student:
            any_stu = await _safe_query_mappings(
                db, "SELECT id::text AS id FROM students WHERE status = 'ACTIVE' ORDER BY created_at DESC LIMIT 1"
            )
            if any_stu:
                matched_student = any_stu[0]["id"]
        if matched_student:
            prof, k, t, a = await _load_single_student_360(
                db, student_id=matched_student, currency=currency, is_ar=is_ar, surface_prefix="admin"
            )
            context_data["student_360"] = prof
            kpi_cards.extend(k)
            structured_tables.extend(t)
            suggested_actions.extend(a)

    # Financial KPIs (STRICTLY gated to FINANCE_KPI_ROLES)
    if can_view_finance_kpis(user.roles):
        fin_rows = await _safe_query_mappings(
            db,
            """
            SELECT COALESCE(SUM(net_amount), 0) AS total_net,
                   COALESCE(SUM(paid_amount), 0) AS total_paid,
                   COALESCE(SUM(GREATEST(net_amount - paid_amount, 0)), 0) AS overdue_amount,
                   SUM(CASE WHEN status IN ('OVERDUE','PARTIAL','ISSUED','UNPAID') AND net_amount > paid_amount THEN 1 ELSE 0 END) AS unpaid_count
            FROM student_invoices
            WHERE status NOT IN ('VOID', 'CANCELLED')
            """,
        )
        t_net = float((fin_rows[0]["total_net"] if fin_rows else 0) or 0)
        t_paid = float((fin_rows[0]["total_paid"] if fin_rows else 0) or 0)
        t_due = float((fin_rows[0]["overdue_amount"] if fin_rows else 0) or 0)
        unpaid_cnt = int((fin_rows[0]["unpaid_count"] if fin_rows else 0) or 0)
        collection_rate = round((t_paid / t_net) * 100.0, 1) if t_net > 0 else 0.0
        pending_receipts = int(
            await _safe_query_scalar(
                db, "SELECT COUNT(*) FROM payment_receipts WHERE verification_status = 'PENDING_VERIFICATION'", default=0
            )
        )
        bank_summary = await _safe_query_mappings(
            db,
            "SELECT COUNT(*) AS bank_cnt, COALESCE(SUM(opening_balance), 0) AS total_opening FROM bank_accounts WHERE is_active = TRUE",
        )
        latest_payroll = await _safe_query_mappings(
            db,
            "SELECT run_code, period_month, status, total_net, currency_code FROM hr_payroll_runs ORDER BY created_at DESC LIMIT 1",
        )
        context_data["finance_kpis"] = {
            "total_billed": t_net,
            "total_collected": t_paid,
            "collection_rate_pct": collection_rate,
            "receivables_due": t_due,
            "unpaid_invoices_count": unpaid_cnt,
            "pending_receipts": pending_receipts,
            "active_bank_accounts": int((bank_summary[0]["bank_cnt"] if bank_summary else 0) or 0),
            "bank_opening_total": float((bank_summary[0]["total_opening"] if bank_summary else 0) or 0),
            "latest_payroll_run": latest_payroll[0] if latest_payroll else None,
        }
        if intent.intent_code in {"EXEC_FINANCE_KPI", "GENERAL_OVERVIEW"}:
            kpi_cards.extend(
                [
                    {"label": f"إجمالي {terms['learner_plural']}" if is_ar else f"Active {terms['learner_plural'].title()}", "value": str(active_students), "tone": "info"},
                    {"label": "نسبة التحصيل" if is_ar else "Collection Rate", "value": f"{collection_rate}%", "tone": "ok" if collection_rate >= 70 else "warn"},
                    {"label": "الذمم المستحقة" if is_ar else "Receivables Due", "value": _fmt_money(t_due, currency), "tone": "warn" if t_due > 0 else "ok"},
                    {"label": "إيصالات / اعتمادات معلقة" if is_ar else "Pending Receipts / Approvals", "value": f"{pending_receipts} / {pending_approvals}", "tone": "warn" if (pending_receipts or pending_approvals) else "ok"},
                ]
            )
            if latest_payroll:
                pr = latest_payroll[0]
                structured_tables.append(
                    {
                        "title": "آخر مسير رواتب (P14)" if is_ar else "Latest Payroll Run (P14)",
                        "columns": ["الرمز", "الفترة", "الصافي", "الحالة"] if is_ar else ["Code", "Period", "Net", "Status"],
                        "rows": [[str(pr["run_code"]), str(pr["period_month"]), _fmt_money(float(pr["total_net"] or 0), str(pr["currency_code"] or currency)), str(pr["status"])]],
                    }
                )

    # P10–P15 Operational Snapshot
    p10_passes = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_access_passes WHERE status = 'ACTIVE'", default=0))
    p10_scans_today = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_gate_logs WHERE scanned_at >= CURRENT_DATE", default=0))
    p11_slots = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM timetable_schedule_slots WHERE status = 'ACTIVE'", default=0))
    p11_clashes = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day_of_week, room_id, start_time
                FROM timetable_schedule_slots
                WHERE status = 'ACTIVE' AND room_id IS NOT NULL
                GROUP BY day_of_week, room_id, start_time
                HAVING COUNT(*) > 1
            ) c
            """,
            default=0,
        )
    )
    p13_routes = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM transport_routes WHERE is_active = TRUE", default=0))
    p13_overdue_loans = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM library_circulation_loans WHERE status = 'OVERDUE' OR (status = 'CHECKED_OUT' AND due_at < NOW())",
            default=0,
        )
    )
    p14_contracts = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM hr_staff_contracts WHERE status = 'ACTIVE'", default=0))
    p14_quorum_sum = float(await _safe_query_scalar(db, "SELECT COALESCE(SUM(weekly_quorum_hours), 0) FROM hr_staff_contracts WHERE status = 'ACTIVE'", default=0))
    p15_low_stock = await _safe_query_mappings(
        db,
        """
        SELECT sku, name_ar, name_en, stock_on_hand, reorder_threshold
        FROM campus_store_items
        WHERE is_active = TRUE AND stock_on_hand <= reorder_threshold
        ORDER BY stock_on_hand ASC
        LIMIT 6
        """,
    )
    p15_open_tickets = await _safe_query_mappings(
        db,
        """
        SELECT t.ticket_number, t.issue_category, t.priority, t.status, fr.room_code
        FROM room_maintenance_tickets t
        LEFT JOIN facility_rooms fr ON fr.id = t.room_id
        WHERE t.status IN ('OPEN', 'IN_PROGRESS')
        ORDER BY t.created_at DESC
        LIMIT 6
        """,
    )

    context_data["operations_p10_p15"] = {
        "p10_active_passes": p10_passes,
        "p10_gate_scans_today": p10_scans_today,
        "p11_active_slots": p11_slots,
        "p11_room_clashes": p11_clashes,
        "p13_active_bus_routes": p13_routes,
        "p13_overdue_library_loans": p13_overdue_loans,
        "p14_active_contracts": p14_contracts,
        "p14_total_weekly_quorum_hours": p14_quorum_sum,
        "p15_low_stock_count": len(p15_low_stock),
        "p15_open_tickets_count": len(p15_open_tickets),
    }

    if intent.intent_code == "CAMPUS_OPERATIONS":
        kpi_cards.extend(
            [
                {"label": "تصاريح البوابة النشطة (P10)" if is_ar else "Active Gate Passes (P10)", "value": f"{p10_passes} ({p10_scans_today} today)", "tone": "info"},
                {"label": "الجداول / التعارضات (P11)" if is_ar else "Timetable / Clashes (P11)", "value": f"{p11_slots} / {p11_clashes}", "tone": "danger" if p11_clashes else "ok"},
                {"label": "حافلات / إعارات متأخرة (P13)" if is_ar else "Bus Routes / Overdue Loans", "value": f"{p13_routes} / {p13_overdue_loans}", "tone": "warn" if p13_overdue_loans else "ok"},
                {"label": "نقص المخزن / صيانة مفتوحة (P15)" if is_ar else "Low Stock / Open Tickets", "value": f"{len(p15_low_stock)} / {len(p15_open_tickets)}", "tone": "warn" if (p15_low_stock or p15_open_tickets) else "ok"},
            ]
        )
        if p15_low_stock:
            structured_tables.append(
                {
                    "title": "أصناف مخزن وصلت حد إعادة الطلب (P15)" if is_ar else "Low-Stock Campus Store Items (P15)",
                    "columns": ["SKU", "الصنف", "الرصيد", "الحد الأدنى"] if is_ar else ["SKU", "Item", "On Hand", "Threshold"],
                    "rows": [
                        [str(i["sku"]), str(i["name_ar" if is_ar else "name_en"]), str(i["stock_on_hand"]), str(i["reorder_threshold"])]
                        for i in p15_low_stock
                    ],
                }
            )
        if p15_open_tickets:
            structured_tables.append(
                {
                    "title": "بلاغات صيانة القاعات المفتوحة (P15)" if is_ar else "Open Room Maintenance Tickets (P15)",
                    "columns": ["الرقم", "القاعة", "الفئة", "الأولوية", "الحالة"] if is_ar else ["Ticket", "Room", "Category", "Priority", "Status"],
                    "rows": [
                        [str(t["ticket_number"]), str(t.get("room_code") or "-"), str(t["issue_category"]), str(t["priority"]), str(t["status"])]
                        for t in p15_open_tickets
                    ],
                }
            )

    if not suggested_actions:
        suggested_actions.extend(
            [
                {"id": "nav-finance", "kind": "module", "label": "الرسوم والمالية" if is_ar else "Tuition & Finance", "target": "finance"},
                {"id": "nav-timetable", "kind": "module", "label": "الجداول وتسكين الاختبارات (P11)" if is_ar else "Timetable & Exams (P11)", "target": "timetable"},
                {"id": "nav-assets", "kind": "module", "label": "الأصول والصيانة (P15)" if is_ar else "Assets & Maintenance (P15)", "target": "assets_maintenance"},
                {"id": "pdf-schedule", "kind": "pdf", "label": "تحميل الجدول الدراسي PDF" if is_ar else "Download Timetable PDF", "target": "/api/v1/timetabling-exams/schedule.pdf"},
                {"id": "pdf-assets", "kind": "pdf", "label": "سجل الأصول الثابتة PDF" if is_ar else "Assets Register PDF", "target": "/api/v1/assets-maintenance/assets/register.pdf"},
            ]
        )

    return {
        "caller_scope": caller_scope,
        "context_data": context_data,
        "kpi_cards": kpi_cards,
        "structured_tables": structured_tables,
        "suggested_actions": suggested_actions,
    }


# ------------------------------------------------------------------
# Control-Plane Fleet Context (Super-Admin ONLY, Zero Tenant DB Crossing)
# ------------------------------------------------------------------
async def gather_super_admin_fleet_context(
    ctrl_db: AsyncSession,
    locale: str = "ar",
) -> dict[str, Any]:
    """Reads ONLY `erp_control_plane` for Super-Admin AI fleet overview."""
    is_ar = locale != "en"
    tenant_rows = (
        await ctrl_db.execute(
            text(
                """
                SELECT slug, name_ar, name_en, institution_type, institution_sector, status
                FROM tenants
                ORDER BY created_at DESC
                LIMIT 50
                """
            )
        )
    ).mappings().all()

    total = len(tenant_rows)
    active = sum(1 for r in tenant_rows if str(r["status"]).upper() == "ACTIVE")
    suspended = sum(1 for r in tenant_rows if str(r["status"]).upper() == "SUSPENDED")
    by_type: dict[str, int] = {}
    for r in tenant_rows:
        t = str(r["institution_type"] or "K12_SCHOOL").upper()
        by_type[t] = by_type.get(t, 0) + 1

    platform_admins = int(
        (await ctrl_db.execute(text("SELECT COUNT(*) FROM platform_users WHERE is_active = TRUE"))).scalar_one_or_none() or 0
    )

    kpi_cards = [
        {"label": "إجمالي المنشآت" if is_ar else "Total Institutions", "value": str(total), "tone": "info"},
        {"label": "المنشآت النشطة" if is_ar else "Active Tenants", "value": str(active), "tone": "ok"},
        {"label": "المنشآت المعلّقة" if is_ar else "Suspended Tenants", "value": str(suspended), "tone": "warn" if suspended else "ok"},
        {"label": "مشرفو المنصة النشطون" if is_ar else "Platform Admins", "value": str(platform_admins), "tone": "info"},
    ]
    structured_tables = [
        {
            "title": "أسطول المنشآت التعليمية (Control Plane)" if is_ar else "Educational Tenants Fleet (Control Plane)",
            "columns": ["النطاق", "الاسم", "النوع", "القطاع", "الحالة"] if is_ar else ["Slug", "Name", "Type", "Sector", "Status"],
            "rows": [
                [
                    str(r["slug"]),
                    str(r["name_ar" if is_ar else "name_en"]),
                    str(r["institution_type"]),
                    str(r["institution_sector"]),
                    str(r["status"]),
                ]
                for r in tenant_rows[:12]
            ],
        }
    ]
    suggested_actions = [
        {"id": "sa-fleet", "kind": "super_admin_section", "label": "المنشآت والأسطول" if is_ar else "Institutions & Fleet", "target": "fleet"},
        {"id": "sa-billing", "kind": "super_admin_section", "label": "الفوترة والباقات" if is_ar else "Billing & Plans", "target": "billing_plans"},
        {"id": "sa-health", "kind": "super_admin_section", "label": "صحة النظام والنسخ" if is_ar else "Health & Backups", "target": "health_backups"},
        {"id": "sa-audit", "kind": "super_admin_section", "label": "سجل التدقيق" if is_ar else "Audit Logs", "target": "audit_logs"},
    ]
    return {
        "total_tenants": total,
        "active_tenants": active,
        "suspended_tenants": suspended,
        "by_institution_type": by_type,
        "platform_admins": platform_admins,
        "kpi_cards": kpi_cards,
        "structured_tables": structured_tables,
        "suggested_actions": suggested_actions,
    }


# ------------------------------------------------------------------
# Dynamic Role & Sector Smart Prompt Starters
# ------------------------------------------------------------------
def get_smart_starter_prompts(
    institution_type: str | None,
    caller_scope: str,
    locale: str = "ar",
) -> list[dict[str, str]]:
    is_ar = locale != "en"
    it = (institution_type or "K12_SCHOOL").strip().upper()

    if caller_scope == "PLATFORM_SUPER_ADMIN":
        return [
            {"id": "sa1", "label": "ملخص أسطول المنشآت" if is_ar else "Fleet overview", "prompt": "اعرض ملخص أسطول المنشآت التعليمية وحالة الاشتراكات" if is_ar else "Summarize the educational tenant fleet and active subscriptions"},
            {"id": "sa2", "label": "التوزيع حسب القطاع" if is_ar else "Breakdown by sector", "prompt": "كم عدد الجامعات مقابل المدارس والمعاهد النشطة؟" if is_ar else "How many universities vs K-12 schools and institutes are active?"},
            {"id": "sa3", "label": "فحص صحة المنصة" if is_ar else "Platform health", "prompt": "ما حالة مشرفي المنصة والمنشآت المعلّقة حالياً؟" if is_ar else "What is the status of platform admins and suspended tenants?"},
        ]

    if caller_scope in {"STUDENT", "PARENT"}:
        if it == "KINDERGARTEN_NURSERY":
            return [
                {"id": "p1", "label": "حضور ورعاية اليوم" if is_ar else "Today's attendance", "prompt": "اعرض حالة حضور طفلي وملخصه اليوم" if is_ar else "Show my child's attendance and status today"},
                {"id": "p2", "label": "الرصيد المستحق" if is_ar else "Fee balance", "prompt": "ما هو رصيد الرسوم المتبقي عليّ؟" if is_ar else "What is my remaining tuition balance?"},
            ]
        return [
            {"id": "s1", "label": "قاعة ومقعد الاختبار" if is_ar else "My exam seat", "prompt": "أين قاعة ومقعد الاختبار الخاص بي؟" if is_ar else "Show my exam hall and seat assignment"},
            {"id": "s2", "label": "حالة إخلاء الطرف" if is_ar else "My clearance holds", "prompt": "اعرض حالة إخلاء الطرف الخاص بي والموانع المفتوحة" if is_ar else "Check my digital clearance status and active holds"},
            {"id": "s3", "label": "رصيدي ومعدلي" if is_ar else "My balance & GPA", "prompt": "ما هو رصيدي المالي ومعدلي الدراسي ونسبة الغياب؟" if is_ar else "What is my personal fee balance, grades, and absence percentage?"},
            {"id": "s4", "label": "إبلاغ عن عطل قاعة" if is_ar else "Report room issue", "prompt": "افتح بلاغ صيانة تكييف لقاعة 101" if is_ar else "Open a maintenance ticket for AC issue in room 101"},
        ]

    if caller_scope == "TEACHER":
        return [
            {"id": "t1", "label": "جدولي والنصاب" if is_ar else "My timetable & load", "prompt": "اعرض جدولي التدريسي ونصابي الأسبوعي" if is_ar else "Show my teaching timetable and weekly workload quorum"},
            {"id": "t2", "label": "مسودة اختبار قصير" if is_ar else "Draft short quiz", "prompt": "أنشئ مسودة اختبار قصير في مادة الفيزياء" if is_ar else "Draft a short quiz in Physics"},
            {"id": "t3", "label": "بلاغ صيانة قاعة" if is_ar else "Room maintenance", "prompt": "افتح بلاغ صيانة بروجكتر لقاعة 101" if is_ar else "Open a maintenance ticket for projector in room 101"},
        ]

    # ADMIN_FINANCE / OPS_STAFF tailored by sector
    if it == "COLLEGE_UNIVERSITY":
        return [
            {"id": "u1", "label": "ملخص القبول والتحصيل" if is_ar else "Enrollment & collection", "prompt": "اعرض ملخص تسجيل الطلاب ونسبة تحصيل الرسوم والذمم المتأخرة" if is_ar else "Show student enrollment summary, fee collection rate, and overdue receivables"},
            {"id": "u2", "label": "تشغيل الحرم الجامعي" if is_ar else "Campus ops P10–P15", "prompt": "ما حالة تصاريح البوابة وتعارضات القاعات ونقص المخزن وبلاغات الصيانة؟" if is_ar else "Show gate passes, timetable clashes, low-stock store items, and open maintenance tickets"},
            {"id": "u3", "label": "مسير الرواتب والنصاب" if is_ar else "Faculty load & payroll", "prompt": "اعرض ملخص نصاب أعضاء هيئة التدريس وآخر مسير رواتب" if is_ar else "Show faculty workload quorum summary and latest payroll run"},
            {"id": "u4", "label": "فتح بلاغ صيانة" if is_ar else "Open maintenance", "prompt": "افتح بلاغ صيانة تكييف لقاعة 101" if is_ar else "Open an AC maintenance ticket for room 101"},
        ]
    if it == "TRAINING_INSTITUTE":
        return [
            {"id": "i1", "label": "ملخص المتدربين والرسوم" if is_ar else "Trainees & fees", "prompt": "اعرض عدد المتدربين النشطين ونسبة تحصيل رسوم الدورات" if is_ar else "Show active trainees and course fee collection rate"},
            {"id": "i2", "label": "القاعات وبلاغات الصيانة" if is_ar else "Labs & maintenance", "prompt": "اعرض القاعات وتعارضات الجداول وبلاغات الصيانة المفتوحة" if is_ar else "Show rooms, schedule clashes, and open maintenance tickets"},
            {"id": "i3", "label": "تذكير رسوم المتأخرين" if is_ar else "Fee reminder draft", "prompt": "أرسل تذكير رسوم للمتدربين المتأخرين" if is_ar else "Send a fee reminder to overdue trainees"},
        ]
    if it == "KINDERGARTEN_NURSERY":
        return [
            {"id": "n1", "label": "ملخص الأطفال والرسوم" if is_ar else "Children & fees", "prompt": "اعرض عدد الأطفال النشطين وحالة تحصيل الرسوم الشهرية" if is_ar else "Show active children count and monthly fee collection status"},
            {"id": "n2", "label": "المخزن والصيانة" if is_ar else "Store & safety", "prompt": "اعرض نواقص المخزن وبلاغات الصيانة المفتوحة في الغرف" if is_ar else "Show low-stock items and open room maintenance tickets"},
            {"id": "n3", "label": "تذكير أولياء الأمور" if is_ar else "Parent reminder", "prompt": "أرسل تذكير رسوم لأولياء الأمور المتأخرين" if is_ar else "Send a fee reminder to overdue parents"},
        ]
    # K12_SCHOOL default
    return [
        {"id": "k1", "label": "مؤشرات المدرسة المالية" if is_ar else "School KPIs & fees", "prompt": "اعرض ملخص الطلاب ونسبة تحصيل الأقساط والذمم المتأخرة" if is_ar else "Show active students, tuition collection rate, and overdue receivables"},
        {"id": "k2", "label": "الحافلات والمكتبة والصيانة" if is_ar else "Bus, library & maintenance", "prompt": "ما حالة الحافلات والإعارات المتأخرة ونقص المخزن وبلاغات الصيانة؟" if is_ar else "Check active bus routes, overdue library loans, low-stock items, and open maintenance tickets"},
        {"id": "k3", "label": "تذكير رسوم" if is_ar else "Fee reminder draft", "prompt": "أرسل تذكير رسوم لطلاب الصف العاشر المتأخرين" if is_ar else "Send a fee reminder to overdue Grade 10 students"},
        {"id": "k4", "label": "بلاغ صيانة قاعة" if is_ar else "Maintenance ticket", "prompt": "افتح بلاغ صيانة تكييف لقاعة 101" if is_ar else "Open an AC maintenance ticket for room 101"},
    ]
