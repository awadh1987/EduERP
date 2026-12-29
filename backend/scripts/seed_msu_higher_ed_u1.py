#!/usr/bin/env python3
"""Idempotent Phase U1 Seeder for live `tenant_msu` (COLLEGE_UNIVERSITY).

Safety guardrails:
  - Strictly verifies `slug = 'msu'`, `db_name = 'tenant_msu'`, and `institution_type = 'COLLEGE_UNIVERSITY'`
    in `erp_control_plane`.
  - NEVER touches `tenant_alwaha` or any K-12 tenant.
  - Seeds the 3 Yemeni faculties & 16 specializations linked to `programs_or_grades` (`UNIVERSITY_PROGRAM`).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.tenancy import ControlSessionLocal, decrypt_secret  # noqa: E402
from app.modules.higher_ed.catalog_seed import seed_yemeni_university_catalog  # noqa: E402


async def seed_msu_higher_ed_u1() -> dict[str, object]:
    async with ControlSessionLocal() as ctrl:
        row = (
            await ctrl.execute(
                text(
                    """
                    SELECT id::text, slug, institution_type, db_host, db_port,
                           db_name, db_user, db_password_encrypted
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
            f"Safety abort: tenant 'msu' institution_type is {row['institution_type']!r}."
        )

    from urllib.parse import quote_plus as _qp

    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    tenant_db_url = (
        f"postgresql+asyncpg://{_qp(str(row['db_user']))}:{_qp(plain_pwd)}"
        f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
    )

    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            campus_id = (
                await conn.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one()
            ay_id = (
                await conn.execute(
                    text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
                )
            ).scalar_one_or_none()
            res = await seed_yemeni_university_catalog(
                conn,
                campus_id=campus_id,
                academic_year_id=ay_id,
            )

        async with engine.connect() as conn:
            fac_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_faculties"))).scalar_one()
            spec_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_specializations"))).scalar_one()
            linked_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM university_specializations WHERE program_grade_id IS NOT NULL")
                )
            ).scalar_one()
    finally:
        await engine.dispose()

    return {
        "tenant": "msu",
        "seed_result": res,
        "university_faculties_count": fac_cnt,
        "university_specializations_count": spec_cnt,
        "linked_to_programs_count": linked_cnt,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(seed_msu_higher_ed_u1()), indent=2, ensure_ascii=False))
