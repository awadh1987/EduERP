"""Canonical 23-Grade / 35-Separated-Section Education Matrix (Pre-0 to Post-College).

Authoritative single source of truth aligned to Master Enterprise Specification v2.0 Section 9:
- PRE_K     (K12_GRADE):       PRE0, KG1, KG2                               (3 MIXED entries)
- PRIMARY   (K12_GRADE):       G1..G6 separated MALE (A) & FEMALE (B)      (12 entries)
- PREP      (K12_GRADE):       G7..G9 separated MALE (A) & FEMALE (B)      (6 entries)
- SECONDARY (K12_GRADE):       G10..G12 separated MALE (A) & FEMALE (B)    (6 entries)
- COLLEGE   (COLLEGE_PROGRAM): COL-FOUND, COL-Y1..COL-Y4                   (5 MIXED entries)
- POSTGRAD  (COLLEGE_PROGRAM): PG-DIP, PG-MSC, PG-PHD                      (3 MIXED entries)
Total = 23 distinct grades/programs and 35 separated grade/section entries.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from fastapi import HTTPException, status

VALID_STAGES: Final[frozenset[str]] = frozenset(
    {
        "PRE_K",
        "PRIMARY",
        "PREP",
        "SECONDARY",
        "COLLEGE",
        "POSTGRAD",
        "UNIVERSITY",
        "TRAINING",
        "EARLY_CHILDHOOD",
    }
)
VALID_LEVEL_TYPES: Final[frozenset[str]] = frozenset(
    {
        "K12_GRADE",
        "COLLEGE_PROGRAM",
        "UNIVERSITY_PROGRAM",
        "TRAINING_PROGRAM",
        "EARLY_CHILDHOOD",
    }
)
VALID_GENDER_SCOPES: Final[frozenset[str]] = frozenset({"MALE", "FEMALE", "MIXED"})


@dataclass(frozen=True, slots=True)
class GradeDefinition:
    sequence_order: int
    stage_code: str
    level_type: str  # K12_GRADE | COLLEGE_PROGRAM | UNIVERSITY_PROGRAM | TRAINING_PROGRAM | EARLY_CHILDHOOD
    code: str
    name_en: str
    name_ar: str
    required_credit_hours: float | None = None


@dataclass(frozen=True, slots=True)
class SeparatedSectionEntry:
    sequence_order: int
    stage_code: str
    level_type: str
    grade_code: str
    grade_name_en: str
    grade_name_ar: str
    section_code: str
    section_name_en: str
    section_name_ar: str
    gender_scope: str  # MALE | FEMALE | MIXED
    default_capacity: int = 35


CANONICAL_23_GRADES: Final[tuple[GradeDefinition, ...]] = (
    # Pre-School (3)
    GradeDefinition(1, "PRE_K", "K12_GRADE", "PRE0", "Pre-0 / Nursery", "تمهيدي مبكر / حضانة"),
    GradeDefinition(2, "PRE_K", "K12_GRADE", "KG1", "Kindergarten 1", "روضة 1 (KG1)"),
    GradeDefinition(3, "PRE_K", "K12_GRADE", "KG2", "Kindergarten 2", "روضة 2 (KG2)"),
    # Primary (6)
    GradeDefinition(4, "PRIMARY", "K12_GRADE", "G1", "Grade 1 Primary", "الصف الأول ابتدائي"),
    GradeDefinition(5, "PRIMARY", "K12_GRADE", "G2", "Grade 2 Primary", "الصف الثاني ابتدائي"),
    GradeDefinition(6, "PRIMARY", "K12_GRADE", "G3", "Grade 3 Primary", "الصف الثالث ابتدائي"),
    GradeDefinition(7, "PRIMARY", "K12_GRADE", "G4", "Grade 4 Primary", "الصف الرابع ابتدائي"),
    GradeDefinition(8, "PRIMARY", "K12_GRADE", "G5", "Grade 5 Primary", "الصف الخامس ابتدائي"),
    GradeDefinition(9, "PRIMARY", "K12_GRADE", "G6", "Grade 6 Primary", "الصف السادس ابتدائي"),
    # Preparatory (3)
    GradeDefinition(10, "PREP", "K12_GRADE", "G7", "Grade 7 Preparatory", "الصف السابع إعدادي"),
    GradeDefinition(11, "PREP", "K12_GRADE", "G8", "Grade 8 Preparatory", "الصف الثامن إعدادي"),
    GradeDefinition(12, "PREP", "K12_GRADE", "G9", "Grade 9 Preparatory", "الصف التاسع إعدادي"),
    # Secondary (3)
    GradeDefinition(13, "SECONDARY", "K12_GRADE", "G10", "Grade 10 Secondary", "الصف الأول ثانوي"),
    GradeDefinition(14, "SECONDARY", "K12_GRADE", "G11", "Grade 11 Secondary", "الصف الثاني ثانوي"),
    GradeDefinition(15, "SECONDARY", "K12_GRADE", "G12", "Grade 12 Secondary", "الصف الثالث ثانوي"),
    # College (5)
    GradeDefinition(16, "COLLEGE", "COLLEGE_PROGRAM", "COL-FOUND", "Foundation Year", "السنة التمهيدية / الدبلوم"),
    GradeDefinition(17, "COLLEGE", "COLLEGE_PROGRAM", "COL-Y1", "College Year 1 (Freshman)", "بكالوريوس — سنة أولى"),
    GradeDefinition(18, "COLLEGE", "COLLEGE_PROGRAM", "COL-Y2", "College Year 2 (Sophomore)", "بكالوريوس — سنة ثانية"),
    GradeDefinition(19, "COLLEGE", "COLLEGE_PROGRAM", "COL-Y3", "College Year 3 (Junior)", "بكالوريوس — سنة ثالثة"),
    GradeDefinition(20, "COLLEGE", "COLLEGE_PROGRAM", "COL-Y4", "College Year 4 (Senior)", "بكالوريوس — سنة رابعة"),
    # Post-College (3)
    GradeDefinition(21, "POSTGRAD", "COLLEGE_PROGRAM", "PG-DIP", "Higher Diploma", "الدبلوم العالي"),
    GradeDefinition(22, "POSTGRAD", "COLLEGE_PROGRAM", "PG-MSC", "Master's Program (MSc)", "برنامج الماجستير"),
    GradeDefinition(23, "POSTGRAD", "COLLEGE_PROGRAM", "PG-PHD", "Doctoral Program (PhD)", "برنامج الدكتوراه"),
)


def _build_35_separated_entries() -> tuple[SeparatedSectionEntry, ...]:
    entries: list[SeparatedSectionEntry] = []
    for g in CANONICAL_23_GRADES:
        if g.stage_code in {"PRIMARY", "PREP", "SECONDARY"}:
            num = g.code[1:]  # e.g. G1 -> 1
            entries.append(
                SeparatedSectionEntry(
                    sequence_order=g.sequence_order,
                    stage_code=g.stage_code,
                    level_type=g.level_type,
                    grade_code=g.code,
                    grade_name_en=g.name_en,
                    grade_name_ar=g.name_ar,
                    section_code=f"{num}-A",
                    section_name_en=f"{g.name_en} - Boys (A)",
                    section_name_ar=f"{g.name_ar} - بنين (أ)",
                    gender_scope="MALE",
                )
            )
            entries.append(
                SeparatedSectionEntry(
                    sequence_order=g.sequence_order,
                    stage_code=g.stage_code,
                    level_type=g.level_type,
                    grade_code=g.code,
                    grade_name_en=g.name_en,
                    grade_name_ar=g.name_ar,
                    section_code=f"{num}-B",
                    section_name_en=f"{g.name_en} - Girls (B)",
                    section_name_ar=f"{g.name_ar} - بنات (ب)",
                    gender_scope="FEMALE",
                )
            )
        else:
            short = g.code.replace("COL-", "").replace("PG-", "PG")
            entries.append(
                SeparatedSectionEntry(
                    sequence_order=g.sequence_order,
                    stage_code=g.stage_code,
                    level_type=g.level_type,
                    grade_code=g.code,
                    grade_name_en=g.name_en,
                    grade_name_ar=g.name_ar,
                    section_code=f"{short}-A",
                    section_name_en=f"{g.name_en} - Section A",
                    section_name_ar=f"{g.name_ar} - شعبة أ",
                    gender_scope="MIXED",
                )
            )
    return tuple(entries)


SEPARATED_35_GRADE_MATRIX: Final[tuple[SeparatedSectionEntry, ...]] = _build_35_separated_entries()
GRADE_BY_CODE: Final[dict[str, GradeDefinition]] = {g.code: g for g in CANONICAL_23_GRADES}

# ------------------------------------------------------------------
# Institution-Isolated Starter Taxonomies (Zero Cross-Institution Leakage)
# ------------------------------------------------------------------
K12_STARTER_GRADES: Final[tuple[GradeDefinition, ...]] = tuple(
    g for g in CANONICAL_23_GRADES if g.level_type == "K12_GRADE"
)
K12_STARTER_SECTIONS: Final[tuple[SeparatedSectionEntry, ...]] = tuple(
    s for s in SEPARATED_35_GRADE_MATRIX if s.level_type == "K12_GRADE"
)

UNIVERSITY_STARTER_PROGRAMS: Final[tuple[GradeDefinition, ...]] = (
    GradeDefinition(
        1, "COLLEGE", "UNIVERSITY_PROGRAM", "GEN-PREP",
        "Foundation Year", "السنة التحضيرية", required_credit_hours=30.0,
    ),
    GradeDefinition(
        2, "COLLEGE", "UNIVERSITY_PROGRAM", "CS-BSC",
        "B.Sc. Computer Science", "بكالوريوس علوم الحاسوب", required_credit_hours=132.0,
    ),
    GradeDefinition(
        3, "COLLEGE", "UNIVERSITY_PROGRAM", "BUS-BBA",
        "B.B.A. Business Administration", "بكالوريوس إدارة الأعمال", required_credit_hours=126.0,
    ),
    GradeDefinition(
        4, "COLLEGE", "UNIVERSITY_PROGRAM", "ENG-BSC",
        "B.Sc. Engineering", "بكالوريوس الهندسة", required_credit_hours=160.0,
    ),
)

TRAINING_STARTER_PROGRAMS: Final[tuple[GradeDefinition, ...]] = (
    GradeDefinition(
        1, "TRAINING", "TRAINING_PROGRAM", "ENG-PRO",
        "Professional English Diploma", "دبلوم اللغة الإنجليزية",
    ),
    GradeDefinition(
        2, "TRAINING", "TRAINING_PROGRAM", "IT-BOOT",
        "Coding & IT Bootcamp", "معسكر البرمجة وتقنية المعلومات",
    ),
    GradeDefinition(
        3, "TRAINING", "TRAINING_PROGRAM", "MGMT-CERT",
        "Professional Management Certificate", "الإدارة الاحترافية",
    ),
)

KINDERGARTEN_STARTER_ROOMS: Final[tuple[GradeDefinition, ...]] = (
    GradeDefinition(1, "PRE_K", "EARLY_CHILDHOOD", "INFANT", "Infant Nursery", "الحضانة"),
    GradeDefinition(2, "PRE_K", "EARLY_CHILDHOOD", "TODDLER", "Early Toddler / Pre-KG", "التمهيدي المبكر"),
    GradeDefinition(3, "PRE_K", "EARLY_CHILDHOOD", "KG1", "Kindergarten 1", "روضة أولى"),
    GradeDefinition(4, "PRE_K", "EARLY_CHILDHOOD", "KG2", "Kindergarten 2", "روضة ثانية"),
)


def _canonical_inst_type(institution_type: str | None) -> str:
    raw = (institution_type or "K12_SCHOOL").strip().upper()
    aliases = {
        "K12": "K12_SCHOOL",
        "COLLEGE": "COLLEGE_UNIVERSITY",
        "MULTI_CAMPUS": "MULTI_CAMPUS_GROUP",
    }
    return aliases.get(raw, raw or "K12_SCHOOL")


def get_institution_starter_programs(institution_type: str | None) -> tuple[GradeDefinition, ...]:
    """Returns starter `programs_or_grades` records strictly isolated to `institution_type`."""
    inst = _canonical_inst_type(institution_type)
    if inst == "COLLEGE_UNIVERSITY":
        return UNIVERSITY_STARTER_PROGRAMS
    if inst == "TRAINING_INSTITUTE":
        return TRAINING_STARTER_PROGRAMS
    if inst == "KINDERGARTEN_NURSERY":
        return KINDERGARTEN_STARTER_ROOMS
    # K12_SCHOOL and MULTI_CAMPUS_GROUP keep canonical K-12 stages (PRE0, KG1-G12)
    return K12_STARTER_GRADES


def get_institution_starter_sections(institution_type: str | None) -> tuple[SeparatedSectionEntry, ...]:
    """Returns starter sections / cohorts / rooms matching `institution_type`."""
    inst = _canonical_inst_type(institution_type)
    if inst == "COLLEGE_UNIVERSITY":
        return tuple(
            SeparatedSectionEntry(
                sequence_order=p.sequence_order,
                stage_code=p.stage_code,
                level_type=p.level_type,
                grade_code=p.code,
                grade_name_en=p.name_en,
                grade_name_ar=p.name_ar,
                section_code=f"{p.code}-G1",
                section_name_en=f"{p.name_en} - Cohort 1",
                section_name_ar=f"{p.name_ar} - المجموعة 1",
                gender_scope="MIXED",
                default_capacity=50,
            )
            for p in UNIVERSITY_STARTER_PROGRAMS
        )
    if inst == "TRAINING_INSTITUTE":
        return tuple(
            SeparatedSectionEntry(
                sequence_order=p.sequence_order,
                stage_code=p.stage_code,
                level_type=p.level_type,
                grade_code=p.code,
                grade_name_en=p.name_en,
                grade_name_ar=p.name_ar,
                section_code=f"{p.code}-C1",
                section_name_en=f"{p.name_en} - Group A",
                section_name_ar=f"{p.name_ar} - الدفعة أ",
                gender_scope="MIXED",
                default_capacity=25,
            )
            for p in TRAINING_STARTER_PROGRAMS
        )
    if inst == "KINDERGARTEN_NURSERY":
        return tuple(
            SeparatedSectionEntry(
                sequence_order=p.sequence_order,
                stage_code=p.stage_code,
                level_type=p.level_type,
                grade_code=p.code,
                grade_name_en=p.name_en,
                grade_name_ar=p.name_ar,
                section_code=f"{p.code}-A",
                section_name_en=f"{p.name_en} - Room A",
                section_name_ar=f"{p.name_ar} - قاعة أ",
                gender_scope="MIXED",
                default_capacity=20,
            )
            for p in KINDERGARTEN_STARTER_ROOMS
        )
    return K12_STARTER_SECTIONS


def get_institution_starter_framework(institution_type: str | None) -> dict[str, Any]:
    """Returns the canonical default `curriculum_frameworks` row for `institution_type`."""
    inst = _canonical_inst_type(institution_type)
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "code": "MOHE-CREDIT",
            "framework_type": "UNIVERSITY",
            "name_en": "Higher Education Credit-Hour Framework",
            "name_ar": "إطار التعليم العالي والساعات المعتمدة",
            "authority_name": "Ministry of Higher Education / Academic Accreditation",
            "description_en": "Accredited higher-education credit-hour degree plans, prerequisites, and semester syllabi.",
            "description_ar": "الإطار الأكاديمي المعتمد لبرامج البكالوريوس والدراسات العليا ونظام الساعات المعتمدة.",
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "code": "TVET-STD",
            "framework_type": "VOCATIONAL",
            "name_en": "Vocational & Professional Training Framework",
            "name_ar": "إطار التدريب المهني والاحترافي",
            "authority_name": "Technical & Vocational Education Authority",
            "description_en": "Competency-based vocational training packages, lab workshops, and certification modules.",
            "description_ar": "الإطار المعتمد للحقائب التدريبية المهنية والتقنية وبرامج الشهادات الاحترافية.",
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "code": "ECE-STD",
            "framework_type": "EARLY_CHILDHOOD",
            "name_en": "Early Childhood Care & Education Framework",
            "name_ar": "إطار رعاية وتعليم الطفولة المبكرة",
            "authority_name": "Early Childhood Education Council",
            "description_en": "Play-based early childhood learning, developmental milestones, and daily care routines.",
            "description_ar": "الإطار التربوي المعتمد لرعاية الطفولة المبكرة والأنشطة التفاعلية والتمهيدي.",
        }
    return {
        "code": "NAT-STD",
        "framework_type": "NATIONAL",
        "name_en": "National Accredited Curriculum",
        "name_ar": "المنهج الوطني المعتمد",
        "authority_name": "Ministry of Education",
        "description_en": "Canonical bilingual national education standards framework.",
        "description_ar": "الإطار المرجعي المعتمد للمناهج الوطنية ثنائية اللغة.",
    }


def get_institution_starter_terms(institution_type: str | None) -> tuple[dict[str, Any], ...]:
    """Returns default academic terms / semesters / training cycles for `institution_type`."""
    inst = _canonical_inst_type(institution_type)
    if inst == "COLLEGE_UNIVERSITY":
        return (
            {
                "name_en": "Fall Semester",
                "name_ar": "الفصل الدراسي الأول",
                "start_date": "2026-09-01",
                "end_date": "2027-01-15",
                "weight_percent": 50.0,
            },
            {
                "name_en": "Spring Semester",
                "name_ar": "الفصل الدراسي الثاني",
                "start_date": "2027-02-01",
                "end_date": "2027-06-15",
                "weight_percent": 50.0,
            },
        )
    if inst == "TRAINING_INSTITUTE":
        return (
            {
                "name_en": "Training Cycle 1",
                "name_ar": "الفترة التدريبية الأولى",
                "start_date": "2026-09-01",
                "end_date": "2027-01-15",
                "weight_percent": 50.0,
            },
            {
                "name_en": "Training Cycle 2",
                "name_ar": "الفترة التدريبية الثانية",
                "start_date": "2027-02-01",
                "end_date": "2027-06-15",
                "weight_percent": 50.0,
            },
        )
    return (
        {
            "name_en": "Term 1",
            "name_ar": "الفصل الدراسي الأول",
            "start_date": "2026-09-01",
            "end_date": "2027-01-15",
            "weight_percent": 50.0,
        },
        {
            "name_en": "Term 2",
            "name_ar": "الفصل الدراسي الثاني",
            "start_date": "2027-02-01",
            "end_date": "2027-06-15",
            "weight_percent": 50.0,
        },
    )


def get_allowed_level_types_for_institution(institution_type: str | None) -> tuple[str, ...] | None:
    """Returns allowed `programs_or_grades.level_type` values for an institution type (None = unrestricted)."""
    inst = _canonical_inst_type(institution_type)
    if inst == "COLLEGE_UNIVERSITY":
        return ("UNIVERSITY_PROGRAM", "COLLEGE_PROGRAM")
    if inst == "TRAINING_INSTITUTE":
        return ("TRAINING_PROGRAM",)
    if inst == "KINDERGARTEN_NURSERY":
        return ("EARLY_CHILDHOOD",)
    if inst == "K12_SCHOOL":
        return ("K12_GRADE",)
    # MULTI_CAMPUS_GROUP can span K-12 & specialized campuses
    return None


def describe_program_level_metadata(
    institution_type: str | None,
    level_type: str | None,
) -> dict[str, str]:
    """Returns clean institution-appropriate labels for a `programs_or_grades` row."""
    inst = _canonical_inst_type(institution_type)
    lt = (level_type or "").strip().upper()
    if lt in {"UNIVERSITY_PROGRAM", "COLLEGE_PROGRAM"} or inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "entity_label_en": "Academic Program / Major",
            "entity_label_ar": "البرنامج / التخصص الجامعي",
        }
    if lt == "TRAINING_PROGRAM" or inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "entity_label_en": "Training Program / Diploma",
            "entity_label_ar": "البرنامج / الدورة التدريبية",
        }
    if lt == "EARLY_CHILDHOOD" or inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "entity_label_en": "Early Childhood Age Group",
            "entity_label_ar": "الفئة العمرية / قاعة الروضة",
        }
    return {
        "institution_type": inst,
        "entity_label_en": "School Grade",
        "entity_label_ar": "الصف الدراسي",
    }


def validate_stage_code(stage_code: str | None, *, level_type: str | None = None) -> str | None:
    if stage_code is None:
        return None
    norm = stage_code.strip().upper()
    if norm not in VALID_STAGES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[GRADE_INVALID_STAGE] Unsupported stage_code '{stage_code}'. Allowed: {sorted(VALID_STAGES)}.",
        )
    if level_type == "K12_GRADE" and norm in {"COLLEGE", "POSTGRAD", "UNIVERSITY", "TRAINING"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[GRADE_STAGE_MISMATCH] Stage '{norm}' requires level_type='COLLEGE_PROGRAM' or 'UNIVERSITY_PROGRAM'.",
        )
    if level_type in {"COLLEGE_PROGRAM", "UNIVERSITY_PROGRAM"} and norm in {"PRE_K", "PRIMARY", "PREP", "SECONDARY"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[GRADE_STAGE_MISMATCH] Stage '{norm}' requires level_type='K12_GRADE'.",
        )
    return norm


def validate_section_gender_compatibility(student_gender: str, section_gender_scope: str) -> None:
    """Enforces Boys/Girls separated section compatibility for G1-G12 while allowing MIXED sections."""
    s_gender = (student_gender or "").strip().upper()
    scope = (section_gender_scope or "MIXED").strip().upper()
    if scope not in VALID_GENDER_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[SECTION_INVALID_GENDER_SCOPE] Invalid section gender_scope '{section_gender_scope}'.",
        )
    if scope != "MIXED" and s_gender and s_gender != scope:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"[SECTION_GENDER_MISMATCH] Student gender '{s_gender}' cannot be enrolled "
                f"into separated '{scope}' section."
            ),
        )
