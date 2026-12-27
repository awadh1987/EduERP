"""Idempotent Authentic Yemeni University Faculties & Specializations Seeder (Phase U1).

Seeds 3 faculties and 16 MOHE-aligned specializations for `COLLEGE_UNIVERSITY` tenants,
linking each specialization cleanly to a `UNIVERSITY_PROGRAM` row in `programs_or_grades`
and creating a default cohort section if an academic year exists.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

YEMENI_UNIVERSITY_FACULTIES: list[dict[str, Any]] = [
    {
        "code": "FAC-MED",
        "name_ar": "كلية العلوم الطبية",
        "name_en": "Faculty of Medical Sciences",
        "dean_name_ar": "أ.د. عميد كلية العلوم الطبية",
        "dean_name_en": "Prof. Dean of Medical Sciences",
        "description_ar": "برامج طبية وصحية معتمدة بمختبرات سريرية وتدريب ميداني بالمستشفيات التعليمية.",
        "description_en": "Accredited medical and health sciences programs with clinical laboratories and hospital practicums.",
    },
    {
        "code": "FAC-ENG",
        "name_ar": "كلية الهندسة والحوسبة الذكية",
        "name_en": "Faculty of Engineering & Smart Computing",
        "dean_name_ar": "أ.د. عميد كلية الهندسة والحوسبة الذكية",
        "dean_name_en": "Prof. Dean of Engineering & Smart Computing",
        "description_ar": "تخصصات الهندسة التطبيقية والذكاء الاصطناعي والأمن السيبراني وتقنية المعلومات.",
        "description_en": "Applied engineering, artificial intelligence, cybersecurity, IT, and digital design specializations.",
    },
    {
        "code": "FAC-ADM",
        "name_ar": "كلية العلوم الإدارية والإنسانية",
        "name_en": "Faculty of Administrative & Human Sciences",
        "dean_name_ar": "أ.د. عميد كلية العلوم الإدارية والإنسانية",
        "dean_name_en": "Prof. Dean of Administrative & Human Sciences",
        "description_ar": "برامج المحاسبة وإدارة الأعمال الدولية ونظم المعلومات الإدارية والشريعة والقانون.",
        "description_en": "Accounting, international business administration, MIS, and Sharia & Law degree programs.",
    },
]

YEMENI_UNIVERSITY_SPECIALIZATIONS: list[dict[str, Any]] = [
    # Faculty of Medical Sciences (4)
    {
        "faculty_code": "FAC-MED",
        "code": "PHARM-CL",
        "name_ar": "صيدلة سريرية",
        "name_en": "Clinical Pharmacy",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "80.00",
        "total_credit_hours": 172,
        "credit_hour_fee": "45.00",
        "annual_tuition_fee": "1800.00",
        "seat_capacity": 80,
        "sequence_order": 10,
    },
    {
        "faculty_code": "FAC-MED",
        "code": "PHARM-GN",
        "name_ar": "صيدلة عامة",
        "name_en": "General Pharmacy",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "78.00",
        "total_credit_hours": 165,
        "credit_hour_fee": "42.00",
        "annual_tuition_fee": "1600.00",
        "seat_capacity": 100,
        "sequence_order": 11,
    },
    {
        "faculty_code": "FAC-MED",
        "code": "MED-NURS",
        "name_ar": "التمريض",
        "name_en": "Nursing",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "65.00",
        "total_credit_hours": 138,
        "credit_hour_fee": "28.00",
        "annual_tuition_fee": "950.00",
        "seat_capacity": 120,
        "sequence_order": 12,
    },
    {
        "faculty_code": "FAC-MED",
        "code": "MED-MIDW",
        "name_ar": "القبالة",
        "name_en": "Midwifery",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "65.00",
        "total_credit_hours": 136,
        "credit_hour_fee": "26.00",
        "annual_tuition_fee": "900.00",
        "seat_capacity": 80,
        "sequence_order": 13,
    },
    # Faculty of Engineering & Smart Computing (7)
    {
        "faculty_code": "FAC-ENG",
        "code": "ENG-MECH",
        "name_ar": "هندسة ميكاترونكس",
        "name_en": "Mechatronics Engineering",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "75.00",
        "total_credit_hours": 160,
        "credit_hour_fee": "40.00",
        "annual_tuition_fee": "1500.00",
        "seat_capacity": 90,
        "sequence_order": 20,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "ENG-BMED",
        "name_ar": "هندسة معدات طبية",
        "name_en": "Biomedical Equipment Engineering",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "75.00",
        "total_credit_hours": 160,
        "credit_hour_fee": "40.00",
        "annual_tuition_fee": "1500.00",
        "seat_capacity": 90,
        "sequence_order": 21,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "ENG-INTD",
        "name_ar": "هندسة التصميم الداخلي",
        "name_en": "Interior Design Engineering",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "TECHNICAL"],
        "min_high_school_gpa": "70.00",
        "total_credit_hours": 152,
        "credit_hour_fee": "35.00",
        "annual_tuition_fee": "1300.00",
        "seat_capacity": 100,
        "sequence_order": 22,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "CS-AI",
        "name_ar": "الذكاء الاصطناعي",
        "name_en": "Artificial Intelligence",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "70.00",
        "total_credit_hours": 136,
        "credit_hour_fee": "36.00",
        "annual_tuition_fee": "1250.00",
        "seat_capacity": 120,
        "sequence_order": 23,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "CS-CYBER",
        "name_ar": "الأمن السيبراني",
        "name_en": "Cybersecurity",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC"],
        "min_high_school_gpa": "70.00",
        "total_credit_hours": 136,
        "credit_hour_fee": "36.00",
        "annual_tuition_fee": "1250.00",
        "seat_capacity": 120,
        "sequence_order": 24,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "CS-IT",
        "name_ar": "تقنية معلومات",
        "name_en": "Information Technology",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "TECHNICAL"],
        "min_high_school_gpa": "65.00",
        "total_credit_hours": 132,
        "credit_hour_fee": "32.00",
        "annual_tuition_fee": "1100.00",
        "seat_capacity": 150,
        "sequence_order": 25,
    },
    {
        "faculty_code": "FAC-ENG",
        "code": "CS-GFX",
        "name_ar": "التصميم الجرافيكي والملتيميديا",
        "name_en": "Graphic Design & Multimedia",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        "min_high_school_gpa": "60.00",
        "total_credit_hours": 132,
        "credit_hour_fee": "30.00",
        "annual_tuition_fee": "1050.00",
        "seat_capacity": 120,
        "sequence_order": 26,
    },
    # Faculty of Administrative & Human Sciences (5)
    {
        "faculty_code": "FAC-ADM",
        "code": "BUS-ACCT",
        "name_ar": "محاسبة",
        "name_en": "Accounting",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        "min_high_school_gpa": "60.00",
        "total_credit_hours": 130,
        "credit_hour_fee": "25.00",
        "annual_tuition_fee": "850.00",
        "seat_capacity": 160,
        "sequence_order": 30,
    },
    {
        "faculty_code": "FAC-ADM",
        "code": "BUS-BBA",
        "name_ar": "إدارة أعمال",
        "name_en": "Business Administration",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        "min_high_school_gpa": "60.00",
        "total_credit_hours": 130,
        "credit_hour_fee": "25.00",
        "annual_tuition_fee": "850.00",
        "seat_capacity": 180,
        "sequence_order": 31,
    },
    {
        "faculty_code": "FAC-ADM",
        "code": "BUS-IBA",
        "name_ar": "إدارة أعمال دولية",
        "name_en": "International Business Administration",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        "min_high_school_gpa": "62.00",
        "total_credit_hours": 132,
        "credit_hour_fee": "28.00",
        "annual_tuition_fee": "950.00",
        "seat_capacity": 120,
        "sequence_order": 32,
    },
    {
        "faculty_code": "FAC-ADM",
        "code": "BUS-MIS",
        "name_ar": "نظم معلومات إدارية",
        "name_en": "Management Information Systems",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        "min_high_school_gpa": "60.00",
        "total_credit_hours": 132,
        "credit_hour_fee": "26.00",
        "annual_tuition_fee": "900.00",
        "seat_capacity": 140,
        "sequence_order": 33,
    },
    {
        "faculty_code": "FAC-ADM",
        "code": "HUM-LAW",
        "name_ar": "شريعة وقانون",
        "name_en": "Sharia & Law",
        "degree_level": "BACHELOR",
        "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY"],
        "min_high_school_gpa": "60.00",
        "total_credit_hours": 134,
        "credit_hour_fee": "24.00",
        "annual_tuition_fee": "800.00",
        "seat_capacity": 150,
        "sequence_order": 34,
    },
]


async def seed_yemeni_university_catalog(
    conn: Any,
    *,
    campus_id: str,
    academic_year_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently seeds the 3 Yemeni faculties, 16 specializations, and linked `programs_or_grades` rows."""
    has_fac_tbl = (
        await conn.execute(text("SELECT to_regclass('public.university_faculties') IS NOT NULL"))
    ).scalar_one()
    if not has_fac_tbl:
        return {"skipped": True, "reason": "university_faculties table not present"}

    faculty_id_by_code: dict[str, str] = {}
    for fac in YEMENI_UNIVERSITY_FACULTIES:
        fid = (
            await conn.execute(
                text(
                    """
                    INSERT INTO university_faculties (
                        campus_id, code, name_ar, name_en,
                        dean_name_ar, dean_name_en,
                        description_ar, description_en, is_active
                    )
                    VALUES (
                        CAST(:campus_id AS uuid), :code, :name_ar, :name_en,
                        :dean_ar, :dean_en,
                        :desc_ar, :desc_en, TRUE
                    )
                    ON CONFLICT (code) DO UPDATE
                    SET campus_id = COALESCE(university_faculties.campus_id, EXCLUDED.campus_id),
                        name_ar = EXCLUDED.name_ar,
                        name_en = EXCLUDED.name_en,
                        description_ar = COALESCE(university_faculties.description_ar, EXCLUDED.description_ar),
                        description_en = COALESCE(university_faculties.description_en, EXCLUDED.description_en),
                        updated_at = NOW()
                    RETURNING id::text
                    """
                ),
                {
                    "campus_id": str(campus_id),
                    "code": fac["code"],
                    "name_ar": fac["name_ar"],
                    "name_en": fac["name_en"],
                    "dean_ar": fac["dean_name_ar"],
                    "dean_en": fac["dean_name_en"],
                    "desc_ar": fac["description_ar"],
                    "desc_en": fac["description_en"],
                },
            )
        ).scalar_one()
        faculty_id_by_code[fac["code"]] = fid

    if academic_year_id is None:
        academic_year_id = (
            await conn.execute(
                text(
                    """
                    SELECT id::text FROM academic_years
                    ORDER BY is_current DESC, start_date DESC
                    LIMIT 1
                    """
                )
            )
        ).scalar_one_or_none()

    seeded_specs = 0
    for spec in YEMENI_UNIVERSITY_SPECIALIZATIONS:
        pg_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO programs_or_grades (
                        campus_id, level_type, stage_code, code,
                        name_en, name_ar, required_credit_hours, sequence_order
                    )
                    VALUES (
                        CAST(:campus_id AS uuid), 'UNIVERSITY_PROGRAM', 'UNIVERSITY', :code,
                        :name_en, :name_ar, :credits, :seq
                    )
                    ON CONFLICT (campus_id, code) DO UPDATE
                    SET level_type = 'UNIVERSITY_PROGRAM',
                        stage_code = COALESCE(programs_or_grades.stage_code, 'UNIVERSITY'),
                        required_credit_hours = COALESCE(programs_or_grades.required_credit_hours, EXCLUDED.required_credit_hours)
                    RETURNING id::text
                    """
                ),
                {
                    "campus_id": str(campus_id),
                    "code": spec["code"],
                    "name_en": spec["name_en"],
                    "name_ar": spec["name_ar"],
                    "credits": spec["total_credit_hours"],
                    "seq": spec["sequence_order"],
                },
            )
        ).scalar_one()

        # Ensure at least one default cohort section exists for the program in the active year
        if academic_year_id:
            existing_sec = (
                await conn.execute(
                    text(
                        """
                        SELECT id::text FROM sections
                        WHERE program_grade_id = CAST(:pg_id AS uuid)
                          AND academic_year_id = CAST(:ay_id AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"pg_id": pg_id, "ay_id": str(academic_year_id)},
                )
            ).scalar_one_or_none()
            if not existing_sec:
                await conn.execute(
                    text(
                        """
                        INSERT INTO sections (
                            program_grade_id, academic_year_id,
                            section_code, name_en, name_ar, gender_scope, capacity
                        )
                        VALUES (
                            CAST(:pg_id AS uuid), CAST(:ay_id AS uuid),
                            'C1', 'Cohort 1', 'الدفعة الأولى', 'MIXED', :cap
                        )
                        """
                    ),
                    {"pg_id": pg_id, "ay_id": str(academic_year_id), "cap": spec["seat_capacity"]},
                )

        await conn.execute(
            text(
                """
                INSERT INTO university_specializations (
                    faculty_id, program_grade_id, code, name_ar, name_en,
                    degree_level, allowed_high_school_streams, min_high_school_gpa,
                    total_credit_hours, credit_hour_fee, annual_tuition_fee,
                    seat_capacity, is_published_online
                )
                VALUES (
                    CAST(:faculty_id AS uuid), CAST(:pg_id AS uuid), :code, :name_ar, :name_en,
                    :degree_level, CAST(:streams AS jsonb), CAST(:min_gpa AS numeric),
                    :credits, CAST(:ch_fee AS numeric), CAST(:annual_fee AS numeric),
                    :capacity, TRUE
                )
                ON CONFLICT (code) DO UPDATE
                SET faculty_id = EXCLUDED.faculty_id,
                    program_grade_id = COALESCE(university_specializations.program_grade_id, EXCLUDED.program_grade_id),
                    name_ar = EXCLUDED.name_ar,
                    name_en = EXCLUDED.name_en,
                    allowed_high_school_streams = EXCLUDED.allowed_high_school_streams,
                    min_high_school_gpa = EXCLUDED.min_high_school_gpa,
                    total_credit_hours = EXCLUDED.total_credit_hours,
                    credit_hour_fee = EXCLUDED.credit_hour_fee,
                    annual_tuition_fee = EXCLUDED.annual_tuition_fee,
                    seat_capacity = EXCLUDED.seat_capacity,
                    updated_at = NOW()
                """
            ),
            {
                "faculty_id": faculty_id_by_code[spec["faculty_code"]],
                "pg_id": pg_id,
                "code": spec["code"],
                "name_ar": spec["name_ar"],
                "name_en": spec["name_en"],
                "degree_level": spec["degree_level"],
                "streams": json.dumps(spec["allowed_high_school_streams"]),
                "min_gpa": spec["min_high_school_gpa"],
                "credits": spec["total_credit_hours"],
                "ch_fee": spec["credit_hour_fee"],
                "annual_fee": spec["annual_tuition_fee"],
                "capacity": spec["seat_capacity"],
            },
        )
        seeded_specs += 1

    return {
        "faculties_seeded": len(faculty_id_by_code),
        "specializations_seeded": seeded_specs,
    }
