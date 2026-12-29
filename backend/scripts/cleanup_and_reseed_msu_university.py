#!/usr/bin/env python3
"""Safe, idempotent cleanup & reseed script strictly scoped to `tenant_msu` (COLLEGE_UNIVERSITY).

Safety guardrails:
  1. Verifies in `erp_control_plane` that `slug='msu'`, `institution_type='COLLEGE_UNIVERSITY'`,
     and `db_name='tenant_msu'`. NEVER touches `tenant_alwaha` or any K-12 tenant.
  2. Aborts immediately if `tenant_msu` has any existing students or enrollments (`count > 0`)
     unless explicitly already clean of K-12 grades.
  3. Removes leaked K-12 `PRE0..G12` (and unreferenced legacy `COL-*`/`PG-*`) rows from
     `programs_or_grades` and `NAT-STD` (`Ministry of Education`) from `curriculum_frameworks`.
  4. Replaces legacy K-12 default labels in `tenant_document_branding`, `library_collections`,
     `cost_centers`, `document_requirement_checklists`, and `school_landing_pages`.
  5. Re-runs `seed_tenant_database(..., institution_type='COLLEGE_UNIVERSITY')` idempotently
     to seed `GEN-PREP`, `CS-BSC`, `BUS-BBA`, `ENG-BSC` (`UNIVERSITY_PROGRAM`), cohort sections,
     `MOHE-CREDIT` framework, and `Fall Semester` / `Spring Semester` terms.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.tenancy import ControlSessionLocal, decrypt_secret  # noqa: E402
from seed_tenant import _institution_seed_copy, seed_tenant_database  # noqa: E402

K12_LEAKED_CODES = (
    "PRE0", "KG1", "KG2",
    "G1", "G2", "G3", "G4", "G5", "G6",
    "G7", "G8", "G9", "G10", "G11", "G12",
    "COL-FOUND", "COL-Y1", "COL-Y2", "COL-Y3", "COL-Y4",
    "PG-DIP", "PG-MSC", "PG-PHD",
)


async def cleanup_and_reseed_msu() -> dict[str, object]:
    async with ControlSessionLocal() as ctrl:
        row = (
            await ctrl.execute(
                text(
                    """
                    SELECT id::text, slug, institution_type, institution_sector,
                           db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config
                    FROM tenants
                    WHERE slug = 'msu'
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    if not row:
        raise RuntimeError("Tenant 'msu' not found in erp_control_plane.")
    if str(row["db_name"]) != "tenant_msu":
        raise RuntimeError(f"Safety abort: expected db_name='tenant_msu', got {row['db_name']!r}.")
    if str(row["institution_type"]).upper() not in {"COLLEGE_UNIVERSITY", "COLLEGE"}:
        raise RuntimeError(
            f"Safety abort: tenant 'msu' institution_type is {row['institution_type']!r}, not COLLEGE_UNIVERSITY."
        )

    from urllib.parse import quote_plus as _qp

    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    tenant_db_url = (
        f"postgresql+asyncpg://{_qp(str(row['db_user']))}:{_qp(plain_pwd)}"
        f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
    )
    brand_cfg = dict(row["branding_config"] or {})
    name_en = str(brand_cfg.get("brand_name_en") or "Modern Specialized University")
    name_ar = str(brand_cfg.get("brand_name_ar") or "الجامعة التخصصية الحديثة")
    uni_copy = _institution_seed_copy("COLLEGE_UNIVERSITY")

    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    removed_programs = 0
    removed_frameworks = 0
    try:
        async with engine.begin() as conn:
            stu_count = (await conn.execute(text("SELECT COUNT(*) FROM students"))).scalar_one()
            enr_count = (await conn.execute(text("SELECT COUNT(*) FROM student_enrollments"))).scalar_one()
            if stu_count > 0 or enr_count > 0:
                raise RuntimeError(
                    f"Safety abort: tenant_msu has students={stu_count}, enrollments={enr_count}; refusing destructive cleanup."
                )

            # Remove leaked K-12 & legacy generic grades/programs (cascades empty sections)
            del_pg = await conn.execute(
                text(
                    """
                    DELETE FROM programs_or_grades
                    WHERE code = ANY(CAST(:codes AS text[]))
                      AND id NOT IN (SELECT DISTINCT program_grade_id FROM student_enrollments WHERE program_grade_id IS NOT NULL)
                    RETURNING code
                    """
                ),
                {"codes": list(K12_LEAKED_CODES)},
            )
            removed_programs = len(del_pg.scalars().all())

            # Remove leaked NAT-STD (Ministry of Education) framework if unused by curricula
            has_fw = (
                await conn.execute(text("SELECT to_regclass('public.curriculum_frameworks') IS NOT NULL"))
            ).scalar_one()
            if has_fw:
                del_fw = await conn.execute(
                    text(
                        """
                        DELETE FROM curriculum_frameworks
                        WHERE code = 'NAT-STD'
                          AND id NOT IN (SELECT DISTINCT framework_id FROM curricula WHERE framework_id IS NOT NULL)
                        RETURNING code
                        """
                    )
                )
                removed_frameworks = len(del_fw.scalars().all())

            # Update legacy K-12 defaults in document branding, library, cost centers, checklists & landing page
            await conn.execute(
                text(
                    """
                    UPDATE tenant_document_branding
                    SET principal_title_en = CASE WHEN principal_title_en = 'School Principal' THEN :p_en ELSE principal_title_en END,
                        principal_title_ar = CASE WHEN principal_title_ar = 'مدير المدرسة' THEN :p_ar ELSE principal_title_ar END,
                        updated_at = NOW()
                    WHERE campus_id IS NULL
                    """
                ),
                {"p_en": uni_copy["principal_title_en"], "p_ar": uni_copy["principal_title_ar"]},
            )
            await conn.execute(
                text(
                    """
                    UPDATE library_collections
                    SET name_en = :len, name_ar = :lar,
                        description_en = :den, description_ar = :dar
                    WHERE code = 'MAIN-LIB'
                      AND (description_en ILIKE '%school library%' OR description_ar LIKE '%المدرسية%')
                    """
                ),
                {
                    "len": uni_copy["library_name_en"],
                    "lar": uni_copy["library_name_ar"],
                    "den": uni_copy["library_desc_en"],
                    "dar": uni_copy["library_desc_ar"],
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE cost_centers
                    SET name_en = :en, name_ar = :ar
                    WHERE code = 'CC-TRANS' AND name_en = 'School Transport Fleet'
                    """
                ),
                {"en": uni_copy["transport_cc_en"], "ar": uni_copy["transport_cc_ar"]},
            )
            await conn.execute(
                text(
                    """
                    UPDATE document_requirement_checklists
                    SET title_en = :en, title_ar = :ar
                    WHERE target_role = 'ADMISSION' AND category = 'TRANSCRIPT'
                      AND title_en = 'Previous School Transcript / Transfer'
                    """
                ),
                {"en": uni_copy["admission_transcript_en"], "ar": uni_copy["admission_transcript_ar"]},
            )
            await conn.execute(
                text(
                    """
                    UPDATE school_landing_pages
                    SET hero_subtitle_en = :sub_en,
                        hero_subtitle_ar = :sub_ar,
                        about_en = :about_en,
                        about_ar = :about_ar,
                        sections_json = CAST(:sections AS jsonb),
                        updated_at = NOW()
                    WHERE campus_id IS NULL
                      AND sections_json::text ILIKE '%Grades 1%'
                    """
                ),
                {
                    "sub_en": uni_copy["hero_subtitle_en"],
                    "sub_ar": uni_copy["hero_subtitle_ar"],
                    "about_en": uni_copy["about_en_tpl"].format(name_en=name_en, name_ar=name_ar),
                    "about_ar": uni_copy["about_ar_tpl"].format(name_en=name_en, name_ar=name_ar),
                    "sections": json.dumps(uni_copy["landing_sections"], ensure_ascii=False),
                },
            )
    finally:
        await engine.dispose()

    # Re-run institution-aware seeder idempotently
    await seed_tenant_database(
        tenant_db_url=tenant_db_url,
        institution_sector=str(row["institution_sector"]),
        institution_type="COLLEGE_UNIVERSITY",
        name_en=name_en,
        name_ar=name_ar,
        tenant_slug="msu",
    )

    # Verify final state
    verify_engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    try:
        async with verify_engine.connect() as conn:
            progs = (
                await conn.execute(
                    text("SELECT code, level_type, stage_code, name_en, name_ar FROM programs_or_grades ORDER BY sequence_order")
                )
            ).mappings().all()
            fws = (
                await conn.execute(
                    text("SELECT code, framework_type, name_en, authority_name FROM curriculum_frameworks ORDER BY code")
                )
            ).mappings().all()
            terms = (
                await conn.execute(
                    text("SELECT name_en, name_ar, start_date::text, end_date::text FROM academic_terms ORDER BY start_date")
                )
            ).mappings().all()
            sec_count = (await conn.execute(text("SELECT COUNT(*) FROM sections"))).scalar_one()
    finally:
        await verify_engine.dispose()

    return {
        "tenant": "msu",
        "removed_leaked_programs": removed_programs,
        "removed_leaked_frameworks": removed_frameworks,
        "final_programs": [dict(p) for p in progs],
        "final_frameworks": [dict(f) for f in fws],
        "final_terms": [dict(t) for t in terms],
        "final_sections_count": sec_count,
    }


if __name__ == "__main__":
    result = asyncio.run(cleanup_and_reseed_msu())
    print(json.dumps(result, indent=2, ensure_ascii=False))
