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
from typing import Final

from fastapi import HTTPException, status

VALID_STAGES: Final[frozenset[str]] = frozenset(
    {"PRE_K", "PRIMARY", "PREP", "SECONDARY", "COLLEGE", "POSTGRAD"}
)
VALID_GENDER_SCOPES: Final[frozenset[str]] = frozenset({"MALE", "FEMALE", "MIXED"})


@dataclass(frozen=True, slots=True)
class GradeDefinition:
    sequence_order: int
    stage_code: str
    level_type: str  # K12_GRADE | COLLEGE_PROGRAM
    code: str
    name_en: str
    name_ar: str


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


def validate_stage_code(stage_code: str | None, *, level_type: str | None = None) -> str | None:
    if stage_code is None:
        return None
    norm = stage_code.strip().upper()
    if norm not in VALID_STAGES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[GRADE_INVALID_STAGE] Unsupported stage_code '{stage_code}'. Allowed: {sorted(VALID_STAGES)}.",
        )
    if level_type == "K12_GRADE" and norm in {"COLLEGE", "POSTGRAD"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"[GRADE_STAGE_MISMATCH] Stage '{norm}' requires level_type='COLLEGE_PROGRAM'.",
        )
    if level_type == "COLLEGE_PROGRAM" and norm in {"PRE_K", "PRIMARY", "PREP", "SECONDARY"}:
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
