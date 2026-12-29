"""Phase P18 FastAPI Routers:
  - `ministry_integration_router` (`/api/v1/ministry-integration`)
  - `ministry_gateway_router` (`/api/v1/ministry-gateway`) — HMAC-SHA256 machine-to-machine
  - `super_admin_ministry_router` (`/api/v1/super-admin/ministry`) — Fleet regulatory overview
"""
from __future__ import annotations

import ipaddress
import json
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.tenancy as tenancy_mod
from app.core.sector_rules import normalize_institution_type
from app.core.security import (
    AuthenticatedUser,
    hash_password,
    require_permission,
)
from app.core.tenancy import (
    TenantContext,
    build_tenant_db_uri,
    decrypt_secret,
    encrypt_secret,
    get_tenant_db,
    get_tenant_sessionmaker,
    resolve_tenant,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.ministry_integration.exporters import (
    export_caqay_evidence_pack_pdf,
    export_caqay_evidence_pack_xlsx,
    export_civil_service_attendance_xlsx,
    export_graduation_roster_pdf,
    export_graduation_roster_xlsx,
    export_moe_census_pdf,
    export_moe_census_xlsx,
    export_moe_exam_candidates_csv,
    export_moe_exam_candidates_pdf,
    export_moe_exam_candidates_xlsx,
)
from app.modules.ministry_integration.schemas import (
    BatchDispatchIn,
    GraduationAttestationsImportIn,
    GraduationRosterCompileIn,
    MinistryApiClientCreateIn,
    MinistryProfileUpsertIn,
    MinistryProgramQuotaUpdateIn,
    MinistryProgramQuotaUpsertIn,
    MinistryStudentRecordUpsertIn,
    MoeExamCandidatesLockIn,
    MoeSeatNumbersImportIn,
    OASValidateJsonIn,
)
from app.modules.ministry_integration.service import (
    YEMEN_GOVERNORATES,
    check_and_lock_ministry_quota,
    compute_caqay_readiness,
    compute_moe_annual_census,
    dispatch_signed_direct_api,
    generate_ministry_api_credentials,
    get_current_academic_year_id,
    is_four_part_name_complete,
    load_ministry_profile,
    normalize_channel,
    normalize_stream,
    parse_uploaded_tabular_file,
    sha256_hex,
    sign_ministry_payload,
    split_arabic_four_part_name,
    validate_outbound_ministry_url,
    verify_ministry_signature,
    write_ministry_audit,
)

ministry_integration_router = APIRouter(
    prefix="/api/v1/ministry-integration",
    tags=["Yemeni Ministry Integration & Accreditation (P18)"],
)

ministry_gateway_router = APIRouter(
    prefix="/api/v1/ministry-gateway",
    tags=["Sovereign Ministry Verification Gateway (P18)"],
)

super_admin_ministry_router = APIRouter(
    prefix="/api/v1/super-admin/ministry",
    tags=["Super Admin Ministry Compliance Overview (P18)"],
)


def _batch_code(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    return f"{prefix}-{stamp}-{uuid4().hex[:6].upper()}"


def _is_higher_ed_type(institution_type: str | None) -> bool:
    try:
        t = normalize_institution_type(institution_type or "K12_SCHOOL")
    except Exception:
        t = "K12_SCHOOL"
    return t in {"COLLEGE_UNIVERSITY", "TRAINING_INSTITUTE"}


# ------------------------------------------------------------------
# Shared Helpers: Quotas Listing & Graduation Clearance Compilation
# ------------------------------------------------------------------
async def _list_enriched_quotas(db: AsyncSession, academic_year_id: str | None = None) -> list[dict[str, Any]]:
    ay_id = await get_current_academic_year_id(db, academic_year_id)
    rows = (
        await db.execute(
            text(
                """
                SELECT q.id::text AS id,
                       q.academic_year_id::text AS academic_year_id,
                       ay.code AS academic_year_code,
                       ay.name_ar AS academic_year_name_ar,
                       q.specialization_id::text AS specialization_id,
                       COALESCE(q.program_grade_id, us.program_grade_id)::text AS program_grade_id,
                       q.ministry_program_code,
                       q.approved_seat_capacity,
                       q.ministry_scholarship_seats,
                       q.min_high_school_average::float AS min_high_school_average,
                       q.allowed_secondary_streams_json,
                       q.caqay_accreditation_ref,
                       q.caqay_nars_mapped,
                       q.notes,
                       COALESCE(us.name_ar, pg.name_ar, q.ministry_program_code) AS program_name_ar,
                       COALESCE(us.name_en, pg.name_en, q.ministry_program_code) AS program_name_en,
                       q.created_at, q.updated_at
                FROM ministry_program_quotas q
                JOIN academic_years ay ON ay.id = q.academic_year_id
                LEFT JOIN university_specializations us ON us.id = q.specialization_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(q.program_grade_id, us.program_grade_id)
                WHERE (CAST(:ay AS uuid) IS NULL OR q.academic_year_id = CAST(:ay AS uuid))
                ORDER BY q.ministry_program_code ASC
                """
            ),
            {"ay": ay_id},
        )
    ).mappings().all()

    result: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        pg_id = d.get("program_grade_id")
        enrolled_count = 0
        schol_used = 0
        if pg_id:
            enrolled_count = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(DISTINCT se.student_id)
                            FROM student_enrollments se
                            JOIN students s ON s.id = se.student_id
                            WHERE se.academic_year_id = CAST(:ay AS uuid)
                              AND se.program_grade_id = CAST(:pg AS uuid)
                              AND se.enrollment_status IN ('ENROLLED', 'PROMOTED', 'GRADUATED')
                              AND s.status = 'ACTIVE'
                            """
                        ),
                        {"ay": d["academic_year_id"], "pg": pg_id},
                    )
                ).scalar_one()
                or 0
            )
            schol_used = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(DISTINCT se.student_id)
                            FROM student_enrollments se
                            JOIN ministry_student_records msr ON msr.student_id = se.student_id
                            WHERE se.academic_year_id = CAST(:ay AS uuid)
                              AND se.program_grade_id = CAST(:pg AS uuid)
                              AND se.enrollment_status IN ('ENROLLED', 'PROMOTED', 'GRADUATED')
                              AND msr.admission_channel = 'MOHESR_SCHOLARSHIP'
                            """
                        ),
                        {"ay": d["academic_year_id"], "pg": pg_id},
                    )
                ).scalar_one()
                or 0
            )
        approved = int(d["approved_seat_capacity"] or 0)
        d["enrolled_count"] = enrolled_count
        d["remaining_seats"] = max(0, approved - enrolled_count)
        d["utilization_pct"] = round((enrolled_count / approved) * 100.0, 1) if approved > 0 else 0.0
        d["scholarship_used"] = schol_used
        d["allowed_secondary_streams"] = d.pop("allowed_secondary_streams_json", None) or []
        d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
        d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
        result.append(d)
    return result


async def _stage_oas_nomination_batch(
    db: AsyncSession,
    *,
    rows: list[dict[str, Any]],
    academic_year_id: str | None,
    source_filename: str | None,
    created_by_user_id: str | None,
    transport_mode: str = "OFFICIAL_BATCH",
    neutralized_formula_count: int = 0,
) -> dict[str, Any]:
    ay_id = await get_current_academic_year_id(db, academic_year_id)
    if not ay_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active academic year found for OAS nomination validation.",
        )

    # Pre-load quotas by ministry_program_code
    quota_rows = (
        await db.execute(
            text(
                """
                SELECT q.id::text AS id, q.ministry_program_code,
                       q.specialization_id::text AS specialization_id,
                       COALESCE(q.program_grade_id, us.program_grade_id)::text AS program_grade_id,
                       q.approved_seat_capacity, q.ministry_scholarship_seats,
                       q.min_high_school_average::float AS min_high_school_average,
                       q.allowed_secondary_streams_json
                FROM ministry_program_quotas q
                LEFT JOIN university_specializations us ON us.id = q.specialization_id
                WHERE q.academic_year_id = CAST(:ay AS uuid)
                """
            ),
            {"ay": ay_id},
        )
    ).mappings().all()
    quotas_by_code = {str(r["ministry_program_code"]).strip().upper(): dict(r) for r in quota_rows}

    # Track running seat allocations inside this batch so batch itself doesn't overbook
    batch_seat_counts: dict[str, int] = {}
    batch_schol_counts: dict[str, int] = {}
    seen_oas: set[str] = set()
    seen_sec_seat: set[str] = set()

    # Load existing OAS & secondary seat numbers
    existing_oas = {
        str(r[0]).strip().upper()
        for r in (
            await db.execute(
                text("SELECT oas_coordination_no FROM ministry_student_records WHERE oas_coordination_no IS NOT NULL")
            )
        ).all()
    }
    existing_sec = {
        str(r[0]).strip().upper()
        for r in (
            await db.execute(
                text("SELECT secondary_or_basic_seat_no FROM ministry_student_records WHERE secondary_or_basic_seat_no IS NOT NULL")
            )
        ).all()
    }

    staged_items: list[dict[str, Any]] = []
    valid_count = 0
    error_count = 0

    for idx, raw in enumerate(rows, start=1):
        errors: list[str] = []
        oas_no = str(raw.get("oas_coordination_no") or "").strip()
        prog_code = str(raw.get("ministry_program_code") or "").strip().upper()
        sec_seat = str(raw.get("secondary_or_basic_seat_no") or "").strip()
        stream = normalize_stream(raw.get("secondary_stream") or "SCIENTIFIC")
        channel = normalize_channel(raw.get("admission_channel") or "OAS_GENERAL")
        pct_raw = raw.get("secondary_percentage")
        pct_val: Decimal | None = None

        if not oas_no:
            errors.append("MISSING_OAS_COORDINATION_NO")
        elif oas_no.upper() in seen_oas:
            errors.append("DUPLICATE_OAS_IN_BATCH")
        elif oas_no.upper() in existing_oas:
            errors.append("DUPLICATE_OAS_ALREADY_REGISTERED")
        else:
            seen_oas.add(oas_no.upper())

        if sec_seat:
            if sec_seat.upper() in seen_sec_seat or sec_seat.upper() in existing_sec:
                errors.append("DUPLICATE_SECONDARY_SEAT_NO")
            else:
                seen_sec_seat.add(sec_seat.upper())

        try:
            pct_val = Decimal(str(pct_raw))
            if pct_val < 0 or pct_val > 100:
                errors.append("INVALID_SECONDARY_PERCENTAGE")
        except (InvalidOperation, TypeError):
            errors.append("INVALID_SECONDARY_PERCENTAGE")

        quota = quotas_by_code.get(prog_code)
        if not quota:
            errors.append(f"UNKNOWN_MINISTRY_PROGRAM_CODE:{prog_code}")
        else:
            # Check eligibility & live seat capacity + running batch seats
            requested_seats = batch_seat_counts.get(prog_code, 0) + 1
            verdict = await check_and_lock_ministry_quota(
                db,
                academic_year_id=ay_id,
                specialization_id=quota.get("specialization_id"),
                program_grade_id=quota.get("program_grade_id"),
                admission_channel=channel,
                high_school_percentage=pct_val,
                high_school_stream=stream,
                requested_seats=requested_seats,
                lock_row=False,
            )
            for e in verdict.get("errors") or []:
                errors.append(e["code"])

            if channel == "MOHESR_SCHOLARSHIP":
                cur_schol = int(verdict.get("scholarship_used") or 0) + batch_schol_counts.get(prog_code, 0)
                if cur_schol + 1 > int(quota.get("ministry_scholarship_seats") or 0):
                    if "MINISTRY_SCHOLARSHIP_QUOTA_EXCEEDED" not in errors:
                        errors.append("MINISTRY_SCHOLARSHIP_QUOTA_EXCEEDED")

        # Arabic name resolution
        full_ar = str(raw.get("full_name_ar") or "").strip()
        if not full_ar:
            parts = [
                str(raw.get(k) or "").strip()
                for k in ("first_name_ar", "father_name_ar", "grandfather_name_ar", "family_name_ar", "title_surname_ar")
            ]
            full_ar = " ".join(p for p in parts if p)
        if not full_ar:
            errors.append("MISSING_STUDENT_NAME_AR")

        norm_payload = {
            "oas_coordination_no": oas_no,
            "full_name_ar": full_ar,
            "first_name_ar": raw.get("first_name_ar"),
            "father_name_ar": raw.get("father_name_ar"),
            "grandfather_name_ar": raw.get("grandfather_name_ar"),
            "family_name_ar": raw.get("family_name_ar"),
            "title_surname_ar": raw.get("title_surname_ar"),
            "full_name_en": str(raw.get("full_name_en") or full_ar).strip(),
            "national_id_or_birth_cert_no": raw.get("national_id_or_birth_cert_no"),
            "secondary_or_basic_seat_no": sec_seat or None,
            "secondary_psn_pin": raw.get("secondary_psn_pin"),
            "secondary_graduation_year": int(raw["secondary_graduation_year"]) if raw.get("secondary_graduation_year") else None,
            "secondary_stream": stream,
            "secondary_percentage": float(pct_val) if pct_val is not None else None,
            "ministry_program_code": prog_code,
            "admission_channel": channel,
            "phone": raw.get("phone"),
            "email": raw.get("email"),
            "gender": "FEMALE" if str(raw.get("gender") or "MALE").upper().startswith("F") else "MALE",
        }
        if not norm_payload["first_name_ar"] and full_ar:
            norm_payload.update(split_arabic_four_part_name(full_ar))

        is_valid = len(errors) == 0
        if is_valid:
            valid_count += 1
            batch_seat_counts[prog_code] = batch_seat_counts.get(prog_code, 0) + 1
            if channel == "MOHESR_SCHOLARSHIP":
                batch_schol_counts[prog_code] = batch_schol_counts.get(prog_code, 0) + 1
        else:
            error_count += 1

        staged_items.append(
            {
                "row_index": idx,
                "external_ref": oas_no or f"ROW-{idx}",
                "item_status": "VALID" if is_valid else "ERROR",
                "payload_json": norm_payload,
                "errors_json": errors,
            }
        )

    payload_hash = sha256_hex(json.dumps([i["payload_json"] for i in staged_items], ensure_ascii=False, sort_keys=True))
    code = _batch_code("OAS")
    report = {
        "total_records": len(staged_items),
        "valid_records": valid_count,
        "error_records": error_count,
        "neutralized_formula_cells": neutralized_formula_count,
        "seat_reservations_preview": batch_seat_counts,
    }
    batch_id = (
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_batches (
                    batch_code, direction, exchange_type, status, academic_year_id,
                    transport_mode, source_filename, payload_sha256,
                    total_records, valid_records, error_records,
                    validation_report_json, created_by_user_id
                )
                VALUES (
                    :code, 'INBOUND_IMPORT', 'OAS_NOMINATION_INTAKE', 'VALIDATED', CAST(:ay AS uuid),
                    :tm, :fn, :hash, :tot, :val, :err, CAST(:rep AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text
                """
            ),
            {
                "code": code,
                "ay": ay_id,
                "tm": transport_mode,
                "fn": source_filename,
                "hash": payload_hash,
                "tot": len(staged_items),
                "val": valid_count,
                "err": error_count,
                "rep": json.dumps(report, ensure_ascii=False),
                "uid": created_by_user_id,
            },
        )
    ).scalar_one()

    for it in staged_items:
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_items (
                    batch_id, row_index, external_ref, item_status, payload_json, errors_json
                )
                VALUES (
                    CAST(:bid AS uuid), :idx, :ext, :st, CAST(:payload AS jsonb), CAST(:errs AS jsonb)
                )
                """
            ),
            {
                "bid": batch_id,
                "idx": it["row_index"],
                "ext": it["external_ref"],
                "st": it["item_status"],
                "payload": json.dumps(it["payload_json"], ensure_ascii=False),
                "errs": json.dumps(it["errors_json"], ensure_ascii=False),
            },
        )

    await write_ministry_audit(
        db,
        actor_user_id=created_by_user_id,
        action="MINISTRY_OAS_BATCH_VALIDATED",
        entity_table="ministry_sync_batches",
        entity_id=batch_id,
        new_values={"batch_code": code, **report},
    )
    await db.commit()

    return {
        "batch_id": batch_id,
        "batch_code": code,
        "status": "VALIDATED",
        "payload_sha256": payload_hash,
        **report,
        "items": staged_items[:100],
    }


async def _evaluate_graduation_candidates(
    db: AsyncSession,
    *,
    academic_year_id: str | None = None,
    program_grade_id: str | None = None,
    student_ids: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Splits candidate students into (cleared_eligible, blocked_incomplete) using live P12 clearance."""
    where_clauses = ["s.status IN ('ACTIVE', 'GRADUATED')"]
    params: dict[str, Any] = {}
    if academic_year_id:
        where_clauses.append("se.academic_year_id = CAST(:ay AS uuid)")
        params["ay"] = academic_year_id
    if program_grade_id:
        where_clauses.append("se.program_grade_id = CAST(:pg AS uuid)")
        params["pg"] = program_grade_id
    if student_ids:
        where_clauses.append("s.id = ANY(CAST(:sids AS uuid[]))")
        params["sids"] = student_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT DISTINCT ON (s.id)
                       s.id::text AS student_id,
                       s.admission_no,
                       s.full_name_ar,
                       s.full_name_en,
                       s.national_id,
                       se.program_grade_id::text AS program_grade_id,
                       pg.code AS program_code,
                       pg.name_ar AS program_name_ar,
                       pg.name_en AS program_name_en,
                       pg.required_credit_hours::float AS required_credit_hours,
                       msr.first_name_ar, msr.father_name_ar, msr.grandfather_name_ar, msr.family_name_ar,
                       COALESCE(msr.national_id_or_birth_cert_no, s.national_id) AS national_id_or_birth_cert_no,
                       msr.secondary_or_basic_seat_no,
                       msr.oas_coordination_no,
                       msr.ministry_graduation_attestation_no,
                       msr.ministry_attested_at,
                       (
                           SELECT scr.status
                           FROM student_clearance_requests scr
                           WHERE scr.student_id = s.id
                             AND scr.clearance_type IN ('GRADUATION', 'CERTIFICATE_RELEASE')
                           ORDER BY CASE WHEN scr.status = 'APPROVED_COMPLETED' THEN 0 ELSE 1 END,
                                    scr.updated_at DESC
                           LIMIT 1
                       ) AS clearance_status,
                       (
                           SELECT ROUND(AVG(er.gpa_points)::numeric, 2)::float
                           FROM exam_results er
                           WHERE er.student_id = s.id AND er.gpa_points IS NOT NULL
                       ) AS cgpa,
                       (
                           SELECT COALESCE(SUM(sc.credit_hours), 0)::float
                           FROM exam_results er
                           JOIN exams e ON e.id = er.exam_id
                           LEFT JOIN subjects_courses sc ON sc.id = e.subject_id
                           WHERE er.student_id = s.id AND COALESCE(er.marks_obtained, 0) >= COALESCE(sc.pass_mark, 50)
                       ) AS completed_credits
                FROM students s
                LEFT JOIN student_enrollments se ON se.student_id = s.id
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN ministry_student_records msr ON msr.student_id = s.id
                WHERE {' AND '.join(where_clauses)}
                ORDER BY s.id, se.enrolled_at DESC NULLS LAST
                """
            ),
            params,
        )
    ).mappings().all()

    eligible: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["ministry_attested_at"] = d["ministry_attested_at"].isoformat() if d.get("ministry_attested_at") else None
        reasons: list[str] = []
        if d.get("clearance_status") != "APPROVED_COMPLETED":
            reasons.append("P12_CLEARANCE_INCOMPLETE")
        if not is_four_part_name_complete(d):
            reasons.append("INCOMPLETE_FOUR_PART_ARABIC_NAME")
        if reasons:
            blocked.append({**d, "blocked_reasons": reasons})
        else:
            eligible.append(d)
    return eligible, blocked


# ==================================================================
# 1. OVERVIEW, PROFILE & REFERENCE DATA
# ==================================================================
@ministry_integration_router.get("/overview")
async def get_ministry_overview(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    profile = await load_ministry_profile(db, include_secrets=False)
    quotas = await _list_enriched_quotas(db)
    is_he = _is_higher_ed_type(tenant.institution_type)

    total_approved = sum(int(q["approved_seat_capacity"] or 0) for q in quotas)
    total_enrolled = sum(int(q["enrolled_count"] or 0) for q in quotas)
    total_remaining = sum(int(q["remaining_seats"] or 0) for q in quotas)

    recent_batches = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, batch_code, direction, exchange_type, status,
                       total_records, valid_records, error_records, created_at
                FROM ministry_sync_batches
                ORDER BY created_at DESC
                LIMIT 10
                """
            )
        )
    ).mappings().all()

    active_clients = int(
        (
            await db.execute(text("SELECT COUNT(*) FROM ministry_api_clients WHERE is_active = TRUE"))
        ).scalar_one()
        or 0
    )

    caqay = await compute_caqay_readiness(db) if is_he else None
    g9_g12_ready = None
    if not is_he:
        stats = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)::int AS total_records,
                           SUM(CASE WHEN grade9_or_12_candidate_seat_no IS NOT NULL THEN 1 ELSE 0 END)::int AS with_seat_no,
                           SUM(CASE WHEN continuous_assessment_locked = TRUE THEN 1 ELSE 0 END)::int AS locked_scores
                    FROM ministry_student_records
                    WHERE ministry_exam_grade_level IN ('GRADE_9', 'GRADE_12')
                    """
                )
            )
        ).mappings().first() or {}
        g9_g12_ready = {
            "total_candidates": int(stats.get("total_records") or 0),
            "with_seat_numbers": int(stats.get("with_seat_no") or 0),
            "locked_continuous_scores": int(stats.get("locked_scores") or 0),
        }

    return {
        "institution_type": tenant.institution_type,
        "institution_sector": tenant.institution_sector,
        "is_higher_ed": is_he,
        "profile": profile,
        "governorates": YEMEN_GOVERNORATES,
        "quota_summary": {
            "programs_configured": len(quotas),
            "total_approved_seats": total_approved,
            "total_enrolled_seats": total_enrolled,
            "total_remaining_seats": total_remaining,
        },
        "active_api_clients": active_clients,
        "caqay_readiness": caqay,
        "moe_exam_summary": g9_g12_ready,
        "recent_batches": [
            {**dict(b), "created_at": b["created_at"].isoformat() if b.get("created_at") else None}
            for b in recent_batches
        ],
    }


@ministry_integration_router.get("/profile")
async def get_ministry_profile(
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return {
        "profile": await load_ministry_profile(db, include_secrets=False),
        "governorates": YEMEN_GOVERNORATES,
    }


@ministry_integration_router.put("/profile")
async def upsert_ministry_profile(
    payload: MinistryProfileUpsertIn,
    request: Request,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.api_base_url:
        validate_outbound_ministry_url(payload.api_base_url)

    existing = (
        await db.execute(
            text(
                "SELECT id::text AS id, api_credentials_encrypted, hmac_secret_encrypted FROM ministry_institution_profiles ORDER BY created_at ASC LIMIT 1"
            )
        )
    ).mappings().first()

    enc_creds = (
        encrypt_secret(payload.api_credentials_raw.strip())
        if payload.api_credentials_raw and payload.api_credentials_raw.strip()
        else (existing["api_credentials_encrypted"] if existing else None)
    )
    enc_hmac = (
        encrypt_secret(payload.hmac_secret_raw.strip())
        if payload.hmac_secret_raw and payload.hmac_secret_raw.strip()
        else (existing["hmac_secret_encrypted"] if existing else None)
    )

    params = {
        "auth": payload.ministry_authority,
        "stat_code": payload.statistical_institution_code,
        "lic_no": payload.license_number,
        "lic_issue": payload.license_issue_date,
        "lic_exp": payload.license_expiry_date,
        "gov_code": payload.governorate_code,
        "gov_ar": payload.governorate_name_ar,
        "gov_en": payload.governorate_name_en,
        "dir_code": payload.directorate_code,
        "dir_ar": payload.directorate_name_ar,
        "dir_en": payload.directorate_name_en,
        "acc": payload.accreditation_status,
        "mode": payload.sync_transport_mode,
        "url": payload.api_base_url.strip().rstrip("/") if payload.api_base_url else None,
        "creds": enc_creds,
        "hmac": enc_hmac,
        "enforce": payload.enforce_ministry_seat_quota,
        "notes": payload.notes,
        "uid": current_user.user_id,
    }

    if existing:
        pid = existing["id"]
        await db.execute(
            text(
                """
                UPDATE ministry_institution_profiles
                SET ministry_authority = :auth,
                    statistical_institution_code = :stat_code,
                    license_number = :lic_no,
                    license_issue_date = :lic_issue,
                    license_expiry_date = :lic_exp,
                    governorate_code = :gov_code,
                    governorate_name_ar = :gov_ar,
                    governorate_name_en = :gov_en,
                    directorate_code = :dir_code,
                    directorate_name_ar = :dir_ar,
                    directorate_name_en = :dir_en,
                    accreditation_status = :acc,
                    sync_transport_mode = :mode,
                    api_base_url = :url,
                    api_credentials_encrypted = :creds,
                    hmac_secret_encrypted = :hmac,
                    enforce_ministry_seat_quota = :enforce,
                    notes = :notes,
                    updated_by_user_id = CAST(:uid AS uuid),
                    updated_at = NOW()
                WHERE id = CAST(:pid AS uuid)
                """
            ),
            {**params, "pid": pid},
        )
    else:
        pid = (
            await db.execute(
                text(
                    """
                    INSERT INTO ministry_institution_profiles (
                        ministry_authority, statistical_institution_code,
                        license_number, license_issue_date, license_expiry_date,
                        governorate_code, governorate_name_ar, governorate_name_en,
                        directorate_code, directorate_name_ar, directorate_name_en,
                        accreditation_status, sync_transport_mode, api_base_url,
                        api_credentials_encrypted, hmac_secret_encrypted,
                        enforce_ministry_seat_quota, notes, updated_by_user_id
                    )
                    VALUES (
                        :auth, :stat_code, :lic_no, :lic_issue, :lic_exp,
                        :gov_code, :gov_ar, :gov_en, :dir_code, :dir_ar, :dir_en,
                        :acc, :mode, :url, :creds, :hmac, :enforce, :notes, CAST(:uid AS uuid)
                    )
                    RETURNING id::text
                    """
                ),
                params,
            )
        ).scalar_one()

    await write_ministry_audit(
        db,
        actor_user_id=current_user.user_id,
        actor_ip=request.client.host if request.client else None,
        action="MINISTRY_PROFILE_UPDATED",
        entity_table="ministry_institution_profiles",
        entity_id=pid,
        new_values={
            "ministry_authority": payload.ministry_authority,
            "license_number": payload.license_number,
            "accreditation_status": payload.accreditation_status,
            "enforce_ministry_seat_quota": payload.enforce_ministry_seat_quota,
            "credentials_updated": bool(payload.api_credentials_raw),
            "hmac_updated": bool(payload.hmac_secret_raw),
        },
    )
    await db.commit()
    return {"profile": await load_ministry_profile(db, include_secrets=False)}


# ==================================================================
# 2. PROGRAM / GRADE QUOTAS
# ==================================================================
@ministry_integration_router.get("/quotas")
async def list_ministry_quotas(
    academic_year_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    ay_id = await get_current_academic_year_id(db, academic_year_id)
    quotas = await _list_enriched_quotas(db, ay_id)
    specs = (
        await db.execute(
            text("SELECT id::text AS id, code, name_ar, name_en, program_grade_id::text AS program_grade_id FROM university_specializations ORDER BY code ASC")
        )
    ).mappings().all()
    grades = (
        await db.execute(
            text("SELECT id::text AS id, code, name_ar, name_en, level_type FROM programs_or_grades ORDER BY sequence_order ASC, code ASC")
        )
    ).mappings().all()
    return {
        "academic_year_id": ay_id,
        "quotas": quotas,
        "specializations": [dict(s) for s in specs],
        "programs_or_grades": [dict(g) for g in grades],
    }


@ministry_integration_router.post("/quotas", status_code=status.HTTP_201_CREATED)
async def create_ministry_quota(
    payload: MinistryProgramQuotaUpsertIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.quotas.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if not payload.specialization_id and not payload.program_grade_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide specialization_id or program_grade_id.",
        )
    if payload.ministry_scholarship_seats > payload.approved_seat_capacity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ministry_scholarship_seats cannot exceed approved_seat_capacity.",
        )
    ay_id = await get_current_academic_year_id(db, payload.academic_year_id)
    if not ay_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active academic year found.")

    eff_pg_id = payload.program_grade_id
    if payload.specialization_id and not eff_pg_id:
        eff_pg_id = (
            await db.execute(
                text("SELECT program_grade_id::text FROM university_specializations WHERE id = CAST(:sid AS uuid)"),
                {"sid": payload.specialization_id},
            )
        ).scalar_one_or_none()

    streams = [normalize_stream(s) for s in (payload.allowed_secondary_streams or ["SCIENTIFIC", "LITERARY", "TECHNICAL"])]
    try:
        qid = (
            await db.execute(
                text(
                    """
                    INSERT INTO ministry_program_quotas (
                        academic_year_id, specialization_id, program_grade_id,
                        ministry_program_code, approved_seat_capacity, ministry_scholarship_seats,
                        min_high_school_average, allowed_secondary_streams_json,
                        caqay_accreditation_ref, caqay_nars_mapped, notes
                    )
                    VALUES (
                        CAST(:ay AS uuid), CAST(:sid AS uuid), CAST(:pg AS uuid),
                        :code, :cap, :schol, :min_avg, CAST(:streams AS jsonb),
                        :caqay_ref, :nars, :notes
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "ay": ay_id,
                    "sid": payload.specialization_id,
                    "pg": eff_pg_id,
                    "code": payload.ministry_program_code.strip().upper(),
                    "cap": payload.approved_seat_capacity,
                    "schol": payload.ministry_scholarship_seats,
                    "min_avg": payload.min_high_school_average,
                    "streams": json.dumps(streams),
                    "caqay_ref": payload.caqay_accreditation_ref,
                    "nars": payload.caqay_nars_mapped,
                    "notes": payload.notes,
                },
            )
        ).scalar_one()
    except Exception as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Quota already exists or violates constraint: {exc}",
        ) from exc

    await db.commit()
    quotas = await _list_enriched_quotas(db, ay_id)
    created = next((q for q in quotas if q["id"] == qid), {"id": qid})
    return {"quota": created}


@ministry_integration_router.put("/quotas/{quota_id}")
async def update_ministry_quota(
    quota_id: str,
    payload: MinistryProgramQuotaUpdateIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.quotas.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM ministry_program_quotas WHERE id = CAST(:qid AS uuid)"),
            {"qid": quota_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Ministry quota not found.")
    new_cap = payload.approved_seat_capacity if payload.approved_seat_capacity is not None else existing["approved_seat_capacity"]
    new_schol = payload.ministry_scholarship_seats if payload.ministry_scholarship_seats is not None else existing["ministry_scholarship_seats"]
    if new_schol > new_cap:
        raise HTTPException(status_code=400, detail="ministry_scholarship_seats cannot exceed approved_seat_capacity.")

    streams_json = (
        json.dumps([normalize_stream(s) for s in payload.allowed_secondary_streams])
        if payload.allowed_secondary_streams is not None
        else None
    )
    await db.execute(
        text(
            """
            UPDATE ministry_program_quotas
            SET ministry_program_code = COALESCE(:code, ministry_program_code),
                approved_seat_capacity = :cap,
                ministry_scholarship_seats = :schol,
                min_high_school_average = COALESCE(:min_avg, min_high_school_average),
                allowed_secondary_streams_json = COALESCE(CAST(:streams AS jsonb), allowed_secondary_streams_json),
                caqay_accreditation_ref = COALESCE(:caqay_ref, caqay_accreditation_ref),
                caqay_nars_mapped = COALESCE(:nars, caqay_nars_mapped),
                notes = COALESCE(:notes, notes),
                updated_at = NOW()
            WHERE id = CAST(:qid AS uuid)
            """
        ),
        {
            "qid": quota_id,
            "code": payload.ministry_program_code.strip().upper() if payload.ministry_program_code else None,
            "cap": new_cap,
            "schol": new_schol,
            "min_avg": payload.min_high_school_average,
            "streams": streams_json,
            "caqay_ref": payload.caqay_accreditation_ref,
            "nars": payload.caqay_nars_mapped,
            "notes": payload.notes,
        },
    )
    await db.commit()
    quotas = await _list_enriched_quotas(db, str(existing["academic_year_id"]))
    return {"quota": next((q for q in quotas if q["id"] == quota_id), {"id": quota_id})}


@ministry_integration_router.delete("/quotas/{quota_id}")
async def delete_ministry_quota(
    quota_id: str,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.quotas.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res = await db.execute(
        text("DELETE FROM ministry_program_quotas WHERE id = CAST(:qid AS uuid)"),
        {"qid": quota_id},
    )
    if (res.rowcount or 0) == 0:
        raise HTTPException(status_code=404, detail="Ministry quota not found.")
    await db.commit()
    return {"deleted": True, "quota_id": quota_id}


# ==================================================================
# 3. STUDENT OFFICIAL MINISTRY RECORDS
# ==================================================================
@ministry_integration_router.get("/student-records")
async def list_ministry_student_records(
    search: str | None = Query(default=None),
    grade_level: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if search:
        conds.append(
            "(s.admission_no ILIKE :q OR s.full_name_ar ILIKE :q OR COALESCE(msr.oas_coordination_no,'') ILIKE :q OR COALESCE(msr.grade9_or_12_candidate_seat_no,'') ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"
    if grade_level:
        conds.append("msr.ministry_exam_grade_level = :gl")
        params["gl"] = grade_level.upper()
    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS student_id, s.admission_no, s.full_name_ar, s.full_name_en,
                       s.national_id, s.status AS student_status,
                       msr.id::text AS record_id,
                       msr.first_name_ar, msr.father_name_ar, msr.grandfather_name_ar, msr.family_name_ar,
                       msr.title_surname_ar, msr.national_id_or_birth_cert_no,
                       msr.secondary_or_basic_seat_no, msr.secondary_psn_pin,
                       msr.secondary_graduation_year, msr.secondary_stream,
                       msr.secondary_percentage::float AS secondary_percentage,
                       msr.oas_coordination_no, msr.admission_channel,
                       msr.grade9_or_12_candidate_seat_no, msr.ministry_exam_grade_level,
                       msr.continuous_assessment_score::float AS continuous_assessment_score,
                       msr.ministry_final_exam_score::float AS ministry_final_exam_score,
                       COALESCE(msr.continuous_assessment_locked, FALSE) AS continuous_assessment_locked,
                       msr.ministry_graduation_attestation_no, msr.ministry_attested_at
                FROM students s
                LEFT JOIN ministry_student_records msr ON msr.student_id = s.id
                WHERE {' AND '.join(conds)}
                ORDER BY s.admission_no ASC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    items = []
    for r in rows:
        d = dict(r)
        d["ministry_attested_at"] = d["ministry_attested_at"].isoformat() if d.get("ministry_attested_at") else None
        items.append(d)
    return {"records": items}


@ministry_integration_router.put("/student-records/{student_id}")
async def upsert_ministry_student_record(
    student_id: str,
    payload: MinistryStudentRecordUpsertIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.batches.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    stu = (
        await db.execute(
            text("SELECT id::text, full_name_ar FROM students WHERE id = CAST(:sid AS uuid)"),
            {"sid": student_id},
        )
    ).mappings().first()
    if not stu:
        raise HTTPException(status_code=404, detail="Student not found.")
    ay_id = await get_current_academic_year_id(db, payload.academic_year_id)
    parts = split_arabic_four_part_name(stu["full_name_ar"])
    rec_id = (
        await db.execute(
            text(
                """
                INSERT INTO ministry_student_records (
                    student_id, academic_year_id,
                    first_name_ar, father_name_ar, grandfather_name_ar, family_name_ar, title_surname_ar,
                    national_id_or_birth_cert_no, secondary_or_basic_seat_no, secondary_psn_pin,
                    secondary_graduation_year, secondary_stream, secondary_percentage,
                    oas_coordination_no, admission_channel,
                    grade9_or_12_candidate_seat_no, ministry_exam_grade_level,
                    continuous_assessment_score, ministry_final_exam_score,
                    continuous_assessment_locked, ministry_graduation_attestation_no, metadata_json
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:ay AS uuid),
                    :fn, :fa, :gf, :fam, :title,
                    :nid, :sec_seat, :psn, :gyear, :stream, :pct,
                    :oas, :chan,
                    :exam_seat, :gl,
                    :cont, :final,
                    COALESCE(:locked, FALSE), :att, CAST(:meta AS jsonb)
                )
                ON CONFLICT (student_id) DO UPDATE SET
                    academic_year_id = COALESCE(EXCLUDED.academic_year_id, ministry_student_records.academic_year_id),
                    first_name_ar = COALESCE(EXCLUDED.first_name_ar, ministry_student_records.first_name_ar),
                    father_name_ar = COALESCE(EXCLUDED.father_name_ar, ministry_student_records.father_name_ar),
                    grandfather_name_ar = COALESCE(EXCLUDED.grandfather_name_ar, ministry_student_records.grandfather_name_ar),
                    family_name_ar = COALESCE(EXCLUDED.family_name_ar, ministry_student_records.family_name_ar),
                    title_surname_ar = COALESCE(EXCLUDED.title_surname_ar, ministry_student_records.title_surname_ar),
                    national_id_or_birth_cert_no = COALESCE(EXCLUDED.national_id_or_birth_cert_no, ministry_student_records.national_id_or_birth_cert_no),
                    secondary_or_basic_seat_no = COALESCE(EXCLUDED.secondary_or_basic_seat_no, ministry_student_records.secondary_or_basic_seat_no),
                    secondary_psn_pin = COALESCE(EXCLUDED.secondary_psn_pin, ministry_student_records.secondary_psn_pin),
                    secondary_graduation_year = COALESCE(EXCLUDED.secondary_graduation_year, ministry_student_records.secondary_graduation_year),
                    secondary_stream = COALESCE(EXCLUDED.secondary_stream, ministry_student_records.secondary_stream),
                    secondary_percentage = COALESCE(EXCLUDED.secondary_percentage, ministry_student_records.secondary_percentage),
                    oas_coordination_no = COALESCE(EXCLUDED.oas_coordination_no, ministry_student_records.oas_coordination_no),
                    admission_channel = EXCLUDED.admission_channel,
                    grade9_or_12_candidate_seat_no = COALESCE(EXCLUDED.grade9_or_12_candidate_seat_no, ministry_student_records.grade9_or_12_candidate_seat_no),
                    ministry_exam_grade_level = COALESCE(EXCLUDED.ministry_exam_grade_level, ministry_student_records.ministry_exam_grade_level),
                    continuous_assessment_score = COALESCE(EXCLUDED.continuous_assessment_score, ministry_student_records.continuous_assessment_score),
                    ministry_final_exam_score = COALESCE(EXCLUDED.ministry_final_exam_score, ministry_student_records.ministry_final_exam_score),
                    continuous_assessment_locked = COALESCE(:locked, ministry_student_records.continuous_assessment_locked),
                    ministry_graduation_attestation_no = COALESCE(EXCLUDED.ministry_graduation_attestation_no, ministry_student_records.ministry_graduation_attestation_no),
                    ministry_attested_at = CASE WHEN EXCLUDED.ministry_graduation_attestation_no IS NOT NULL THEN COALESCE(ministry_student_records.ministry_attested_at, NOW()) ELSE ministry_student_records.ministry_attested_at END,
                    updated_at = NOW()
                RETURNING id::text
                """
            ),
            {
                "sid": student_id,
                "ay": ay_id,
                "fn": payload.first_name_ar or parts["first_name_ar"],
                "fa": payload.father_name_ar or parts["father_name_ar"],
                "gf": payload.grandfather_name_ar or parts["grandfather_name_ar"],
                "fam": payload.family_name_ar or parts["family_name_ar"],
                "title": payload.title_surname_ar or parts["title_surname_ar"],
                "nid": payload.national_id_or_birth_cert_no,
                "sec_seat": payload.secondary_or_basic_seat_no,
                "psn": payload.secondary_psn_pin,
                "gyear": payload.secondary_graduation_year,
                "stream": normalize_stream(payload.secondary_stream) if payload.secondary_stream else None,
                "pct": payload.secondary_percentage,
                "oas": payload.oas_coordination_no,
                "chan": payload.admission_channel,
                "exam_seat": payload.grade9_or_12_candidate_seat_no,
                "gl": payload.ministry_exam_grade_level,
                "cont": payload.continuous_assessment_score,
                "final": payload.ministry_final_exam_score,
                "locked": payload.continuous_assessment_locked,
                "att": payload.ministry_graduation_attestation_no,
                "meta": json.dumps(payload.metadata_json or {}, ensure_ascii=False),
            },
        )
    ).scalar_one()
    await db.commit()
    return {"record_id": rec_id, "student_id": student_id}


# ==================================================================
# 4. HIGHER-ED OAS UNIFIED ADMISSION INTAKE (DRY-RUN & ATOMIC IMPORT)
# ==================================================================
@ministry_integration_router.post("/oas/validate")
async def validate_oas_nominations_json(
    payload: OASValidateJsonIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.batches.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = [r.model_dump(mode="json") for r in payload.rows]
    return await _stage_oas_nomination_batch(
        db,
        rows=rows,
        academic_year_id=payload.academic_year_id,
        source_filename=payload.source_filename,
        created_by_user_id=current_user.user_id,
        transport_mode="OFFICIAL_BATCH",
    )


@ministry_integration_router.post("/oas/validate-file")
async def validate_oas_nominations_file(
    file: UploadFile = File(...),
    academic_year_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.batches.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    content = await file.read()
    rows, neutralized = parse_uploaded_tabular_file(content, file.filename or "oas.xlsx")
    return await _stage_oas_nomination_batch(
        db,
        rows=rows,
        academic_year_id=academic_year_id,
        source_filename=file.filename or "oas.xlsx",
        created_by_user_id=current_user.user_id,
        transport_mode="OFFICIAL_BATCH",
        neutralized_formula_count=neutralized,
    )


@ministry_integration_router.post("/oas/import/{batch_id}")
async def import_validated_oas_batch(
    batch_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.batches.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    batch = (
        await db.execute(
            text(
                """
                SELECT * FROM ministry_sync_batches
                WHERE id = CAST(:bid AS uuid) AND exchange_type = 'OAS_NOMINATION_INTAKE'
                FOR UPDATE
                """
            ),
            {"bid": batch_id},
        )
    ).mappings().first()
    if not batch:
        raise HTTPException(status_code=404, detail="OAS nomination batch not found.")
    if batch["status"] in {"DISPATCHED_OR_IMPORTED", "RECONCILED"}:
        raise HTTPException(status_code=409, detail="OAS batch has already been imported.")

    ay_id = str(batch["academic_year_id"]) if batch["academic_year_id"] else await get_current_academic_year_id(db)
    campus_id = (
        await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one_or_none()
    if not campus_id:
        raise HTTPException(status_code=400, detail="No campus exists in tenant database.")

    valid_items = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, row_index, payload_json
                FROM ministry_sync_items
                WHERE batch_id = CAST(:bid AS uuid) AND item_status = 'VALID'
                ORDER BY row_index ASC
                """
            ),
            {"bid": batch_id},
        )
    ).mappings().all()

    imported: list[dict[str, Any]] = []
    skipped_errors: list[dict[str, Any]] = []

    for item in valid_items:
        p = item["payload_json"] or {}
        prog_code = str(p.get("ministry_program_code") or "").strip().upper()
        channel = normalize_channel(p.get("admission_channel") or "OAS_GENERAL")
        stream = normalize_stream(p.get("secondary_stream") or "SCIENTIFIC")
        pct = Decimal(str(p["secondary_percentage"])) if p.get("secondary_percentage") is not None else None

        quota_row = (
            await db.execute(
                text(
                    """
                    SELECT q.id::text AS id, q.specialization_id::text AS specialization_id,
                           COALESCE(q.program_grade_id, us.program_grade_id)::text AS program_grade_id
                    FROM ministry_program_quotas q
                    LEFT JOIN university_specializations us ON us.id = q.specialization_id
                    WHERE q.academic_year_id = CAST(:ay AS uuid)
                      AND UPPER(q.ministry_program_code) = :code
                    LIMIT 1
                    FOR UPDATE OF q
                    """
                ),
                {"ay": ay_id, "code": prog_code},
            )
        ).mappings().first()

        if not quota_row or not quota_row["program_grade_id"]:
            err_msg = ["PROGRAM_QUOTA_OR_GRADE_MISSING"]
            await db.execute(
                text(
                    "UPDATE ministry_sync_items SET item_status = 'ERROR', errors_json = CAST(:e AS jsonb), updated_at = NOW() WHERE id = CAST(:iid AS uuid)"
                ),
                {"e": json.dumps(err_msg), "iid": item["id"]},
            )
            skipped_errors.append({"row_index": item["row_index"], "oas_coordination_no": p.get("oas_coordination_no"), "errors": err_msg})
            continue

        verdict = await check_and_lock_ministry_quota(
            db,
            academic_year_id=ay_id,
            specialization_id=quota_row["specialization_id"],
            program_grade_id=quota_row["program_grade_id"],
            admission_channel=channel,
            high_school_percentage=pct,
            high_school_stream=stream,
            requested_seats=1,
            lock_row=True,
        )
        if not verdict["ok"] and verdict["enforce"]:
            codes = [e["code"] for e in verdict["errors"]]
            await db.execute(
                text(
                    "UPDATE ministry_sync_items SET item_status = 'ERROR', errors_json = CAST(:e AS jsonb), updated_at = NOW() WHERE id = CAST(:iid AS uuid)"
                ),
                {"e": json.dumps(codes), "iid": item["id"]},
            )
            skipped_errors.append({"row_index": item["row_index"], "oas_coordination_no": p.get("oas_coordination_no"), "errors": codes})
            continue

        # Create user + student + enrollment + ministry_student_records
        oas_no = str(p["oas_coordination_no"]).strip()
        adm_no = (oas_no if oas_no.upper().startswith("OAS-") else f"OAS-{oas_no}")[-32:]
        # Ensure unique admission_no
        exists_adm = (
            await db.execute(text("SELECT 1 FROM students WHERE admission_no = :a LIMIT 1"), {"a": adm_no})
        ).scalar_one_or_none()
        if exists_adm:
            adm_no = f"OAS-{uuid4().hex[:8].upper()}"

        email_val = (p.get("email") or "").strip().lower() or f"{adm_no.lower()}@{tenant.slug}.edu-ye.online"
        email_taken = (
            await db.execute(text("SELECT 1 FROM users WHERE LOWER(email) = LOWER(:em) LIMIT 1"), {"em": email_val})
        ).scalar_one_or_none()
        if email_taken:
            email_val = f"{adm_no.lower()}-{uuid4().hex[:4]}@{tenant.slug}.edu-ye.online"

        user_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO users (
                        username, email, password_hash, full_name_en, full_name_ar,
                        preferred_locale, is_active, must_change_password
                    )
                    VALUES (
                        :uname, :email, :pwd, :nen, :nar, 'ar', TRUE, TRUE
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "uname": adm_no,
                    "email": email_val,
                    "pwd": hash_password(secrets.token_urlsafe(14)),
                    "nen": p.get("full_name_en") or p.get("full_name_ar"),
                    "nar": p.get("full_name_ar"),
                },
            )
        ).scalar_one()

        role_id = (
            await db.execute(text("SELECT id::text FROM roles WHERE code = 'STUDENT' LIMIT 1"))
        ).scalar_one_or_none()
        if role_id:
            await db.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), CAST(:cid AS uuid))
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"uid": user_id, "rid": role_id, "cid": campus_id},
            )

        from datetime import date as _date
        dob_val = _date(2007, 1, 1)
        if p.get("date_of_birth"):
            try:
                dob_val = _date.fromisoformat(str(p["date_of_birth"])[:10])
            except Exception:
                dob_val = _date(2007, 1, 1)

        stu_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO students (
                        user_id, admission_no, national_id, full_name_en, full_name_ar,
                        date_of_birth, gender, qr_badge_token, status
                    )
                    VALUES (
                        CAST(:uid AS uuid), :adm, :nid, :nen, :nar, :dob, :gen, :qr, 'ACTIVE'
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "uid": user_id,
                    "adm": adm_no,
                    "nid": p.get("national_id_or_birth_cert_no"),
                    "nen": p.get("full_name_en") or p.get("full_name_ar"),
                    "nar": p.get("full_name_ar"),
                    "dob": dob_val,
                    "gen": p.get("gender") or "MALE",
                    "qr": f"STU-{adm_no}-{secrets.token_hex(4).upper()}",
                },
            )
        ).scalar_one()

        await db.execute(
            text(
                """
                INSERT INTO student_enrollments (
                    student_id, campus_id, academic_year_id, program_grade_id, enrollment_status
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid), CAST(:pg AS uuid), 'ENROLLED'
                )
                """
            ),
            {"sid": stu_id, "cid": campus_id, "ay": ay_id, "pg": quota_row["program_grade_id"]},
        )

        name_parts = split_arabic_four_part_name(p.get("full_name_ar"))
        await db.execute(
            text(
                """
                INSERT INTO ministry_student_records (
                    student_id, academic_year_id,
                    first_name_ar, father_name_ar, grandfather_name_ar, family_name_ar, title_surname_ar,
                    national_id_or_birth_cert_no, secondary_or_basic_seat_no, secondary_psn_pin,
                    secondary_graduation_year, secondary_stream, secondary_percentage,
                    oas_coordination_no, admission_channel
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:ay AS uuid),
                    :fn, :fa, :gf, :fam, :title,
                    :nid, :sec_seat, :psn, :gyear, :stream, :pct,
                    :oas, :chan
                )
                """
            ),
            {
                "sid": stu_id,
                "ay": ay_id,
                "fn": p.get("first_name_ar") or name_parts["first_name_ar"],
                "fa": p.get("father_name_ar") or name_parts["father_name_ar"],
                "gf": p.get("grandfather_name_ar") or name_parts["grandfather_name_ar"],
                "fam": p.get("family_name_ar") or name_parts["family_name_ar"],
                "title": p.get("title_surname_ar") or name_parts["title_surname_ar"],
                "nid": p.get("national_id_or_birth_cert_no"),
                "sec_seat": p.get("secondary_or_basic_seat_no"),
                "psn": p.get("secondary_psn_pin"),
                "gyear": p.get("secondary_graduation_year"),
                "stream": stream,
                "pct": pct,
                "oas": oas_no,
                "chan": channel,
            },
        )

        await db.execute(
            text(
                """
                UPDATE ministry_sync_items
                SET student_id = CAST(:sid AS uuid), item_status = 'IMPORTED', updated_at = NOW()
                WHERE id = CAST(:iid AS uuid)
                """
            ),
            {"sid": stu_id, "iid": item["id"]},
        )
        imported.append({"student_id": stu_id, "admission_no": adm_no, "oas_coordination_no": oas_no, "program_code": prog_code})

    new_status = "DISPATCHED_OR_IMPORTED"
    await db.execute(
        text(
            """
            UPDATE ministry_sync_batches
            SET status = :st,
                approved_by_user_id = CAST(:uid AS uuid),
                dispatched_at = NOW(),
                summary_json = CAST(:sum AS jsonb),
                updated_at = NOW()
            WHERE id = CAST(:bid AS uuid)
            """
        ),
        {
            "st": new_status,
            "uid": current_user.user_id,
            "bid": batch_id,
            "sum": json.dumps({"imported_count": len(imported), "skipped_count": len(skipped_errors)}, ensure_ascii=False),
        },
    )
    await write_ministry_audit(
        db,
        actor_user_id=current_user.user_id,
        action="MINISTRY_OAS_BATCH_IMPORTED",
        entity_table="ministry_sync_batches",
        entity_id=batch_id,
        new_values={"imported_count": len(imported), "skipped_count": len(skipped_errors)},
    )
    await db.commit()
    return {
        "batch_id": batch_id,
        "status": new_status,
        "imported_count": len(imported),
        "skipped_count": len(skipped_errors),
        "imported": imported,
        "skipped_errors": skipped_errors,
    }


# ==================================================================
# 5. GRADUATION ATTESTATION ROSTER (P12 CLEARANCE GATE + EXPORTS)
# ==================================================================
@ministry_integration_router.get("/graduation-roster/preview")
async def preview_graduation_roster(
    academic_year_id: str | None = Query(default=None),
    program_grade_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.attestation.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eligible, blocked = await _evaluate_graduation_candidates(
        db,
        academic_year_id=academic_year_id,
        program_grade_id=program_grade_id,
    )
    return {
        "eligible_count": len(eligible),
        "blocked_count": len(blocked),
        "eligible": eligible,
        "blocked": blocked,
    }


@ministry_integration_router.post("/graduation-roster/compile")
async def compile_graduation_roster(
    payload: GraduationRosterCompileIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.attestation.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eligible, blocked = await _evaluate_graduation_candidates(
        db,
        academic_year_id=payload.academic_year_id,
        program_grade_id=payload.program_grade_id,
        student_ids=payload.student_ids,
    )
    ay_id = await get_current_academic_year_id(db, payload.academic_year_id)
    code = _batch_code("GRAD")
    digest = sha256_hex(json.dumps(eligible, ensure_ascii=False, sort_keys=True, default=str))

    batch_id = (
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_batches (
                    batch_code, direction, exchange_type, status, academic_year_id,
                    transport_mode, payload_sha256, total_records, valid_records, error_records,
                    validation_report_json, summary_json, created_by_user_id
                )
                VALUES (
                    :code, 'OUTBOUND_EXPORT', 'MOHESR_GRADUATION_ATTESTATION', 'APPROVED_FOR_DISPATCH',
                    CAST(:ay AS uuid), 'OFFICIAL_BATCH', :hash, :tot, :val, :err,
                    CAST(:rep AS jsonb), CAST(:sum AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text
                """
            ),
            {
                "code": code,
                "ay": ay_id,
                "hash": digest,
                "tot": len(eligible) + len(blocked),
                "val": len(eligible),
                "err": len(blocked),
                "rep": json.dumps({"blocked": blocked}, ensure_ascii=False, default=str),
                "sum": json.dumps({"batch_label": payload.batch_label, "eligible_count": len(eligible), "blocked_count": len(blocked)}, ensure_ascii=False),
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    for idx, stu in enumerate(eligible, start=1):
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_items (
                    batch_id, row_index, student_id, external_ref, item_status, payload_json
                )
                VALUES (
                    CAST(:bid AS uuid), :idx, CAST(:sid AS uuid), :ext, 'EXPORTED', CAST(:p AS jsonb)
                )
                """
            ),
            {
                "bid": batch_id,
                "idx": idx,
                "sid": stu["student_id"],
                "ext": stu.get("oas_coordination_no") or stu["admission_no"],
                "p": json.dumps(stu, ensure_ascii=False, default=str),
            },
        )
    for idx, blk in enumerate(blocked, start=len(eligible) + 1):
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_items (
                    batch_id, row_index, student_id, external_ref, item_status, payload_json, errors_json
                )
                VALUES (
                    CAST(:bid AS uuid), :idx, CAST(:sid AS uuid), :ext, 'SKIPPED', CAST(:p AS jsonb), CAST(:e AS jsonb)
                )
                """
            ),
            {
                "bid": batch_id,
                "idx": idx,
                "sid": blk["student_id"],
                "ext": blk.get("oas_coordination_no") or blk["admission_no"],
                "p": json.dumps(blk, ensure_ascii=False, default=str),
                "e": json.dumps(blk.get("blocked_reasons") or [], ensure_ascii=False),
            },
        )

    await db.commit()
    return {
        "batch_id": batch_id,
        "batch_code": code,
        "payload_sha256": digest,
        "eligible_count": len(eligible),
        "blocked_count": len(blocked),
        "eligible": eligible,
        "blocked": blocked,
    }


async def _load_batch_and_items(db: AsyncSession, batch_id: str, *, only_status: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    batch = (
        await db.execute(text("SELECT * FROM ministry_sync_batches WHERE id = CAST(:bid AS uuid)"), {"bid": batch_id})
    ).mappings().first()
    if not batch:
        raise HTTPException(status_code=404, detail="Ministry sync batch not found.")
    cond = "AND item_status = :st" if only_status else ""
    params: dict[str, Any] = {"bid": batch_id}
    if only_status:
        params["st"] = only_status
    items = (
        await db.execute(
            text(f"SELECT * FROM ministry_sync_items WHERE batch_id = CAST(:bid AS uuid) {cond} ORDER BY row_index ASC"),
            params,
        )
    ).mappings().all()
    bd = dict(batch)
    bd["id"] = str(bd["id"])
    for k in ("academic_year_id", "created_by_user_id", "approved_by_user_id"):
        if bd.get(k) is not None:
            bd[k] = str(bd[k])
    for k in ("created_at", "updated_at", "dispatched_at", "reconciled_at"):
        if bd.get(k) is not None and hasattr(bd[k], "isoformat"):
            bd[k] = bd[k].isoformat()
    out_items = []
    for it in items:
        d = dict(it)
        d["id"] = str(d["id"])
        d["batch_id"] = str(d["batch_id"])
        d["student_id"] = str(d["student_id"]) if d.get("student_id") else None
        out_items.append(d)
    return bd, out_items


@ministry_integration_router.get("/graduation-roster/{batch_id}/export.{fmt}")
async def export_graduation_roster(
    batch_id: str,
    fmt: str,
    locale: str = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.attestation.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    batch, items = await _load_batch_and_items(db, batch_id, only_status="EXPORTED")
    profile = await load_ministry_profile(db, include_secrets=False)
    f = fmt.lower()
    if f == "pdf":
        pdf_bytes = await export_graduation_roster_pdf(
            db=db, tenant=tenant, batch=batch, items=items, profile=profile, locale=locale
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.pdf"'},
        )
    if f == "xlsx":
        xlsx_bytes = export_graduation_roster_xlsx(items, locale=locale)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.xlsx"'},
        )
    if f == "json":
        payload = {
            "batch_code": batch["batch_code"],
            "payload_sha256": batch["payload_sha256"],
            "authority": "MOHESR_YEMEN",
            "profile": {
                "statistical_institution_code": (profile or {}).get("statistical_institution_code"),
                "license_number": (profile or {}).get("license_number"),
                "governorate_name_ar": (profile or {}).get("governorate_name_ar"),
            },
            "graduates": [i["payload_json"] for i in items],
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.json"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported export format. Use pdf, xlsx, or json.")


@ministry_integration_router.post("/graduation-roster/attestations/import")
async def import_graduation_attestations(
    payload: GraduationAttestationsImportIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.attestation.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    updated = 0
    not_found: list[str] = []
    for entry in payload.entries:
        stu_id = entry.student_id
        if not stu_id and entry.admission_no:
            stu_id = (
                await db.execute(
                    text("SELECT id::text FROM students WHERE admission_no = :a LIMIT 1"),
                    {"a": entry.admission_no.strip()},
                )
            ).scalar_one_or_none()
        if not stu_id and entry.oas_coordination_no:
            stu_id = (
                await db.execute(
                    text("SELECT student_id::text FROM ministry_student_records WHERE oas_coordination_no = :o LIMIT 1"),
                    {"o": entry.oas_coordination_no.strip()},
                )
            ).scalar_one_or_none()
        if not stu_id:
            not_found.append(entry.admission_no or entry.oas_coordination_no or entry.ministry_graduation_attestation_no)
            continue
        await db.execute(
            text(
                """
                INSERT INTO ministry_student_records (
                    student_id, ministry_graduation_attestation_no, ministry_attested_at
                )
                VALUES (CAST(:sid AS uuid), :att, NOW())
                ON CONFLICT (student_id) DO UPDATE SET
                    ministry_graduation_attestation_no = EXCLUDED.ministry_graduation_attestation_no,
                    ministry_attested_at = NOW(),
                    updated_at = NOW()
                """
            ),
            {"sid": stu_id, "att": entry.ministry_graduation_attestation_no.strip()},
        )
        updated += 1

    if payload.batch_id:
        await db.execute(
            text("UPDATE ministry_sync_batches SET status = 'RECONCILED', reconciled_at = NOW(), updated_at = NOW() WHERE id = CAST(:bid AS uuid)"),
            {"bid": payload.batch_id},
        )
    await db.commit()
    return {"updated_count": updated, "not_found": not_found}


# ==================================================================
# 6. CAQAY ACCREDITATION READINESS & EVIDENCE PACK
# ==================================================================
@ministry_integration_router.get("/caqay/readiness")
async def get_caqay_readiness(
    academic_year_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    readiness = await compute_caqay_readiness(db, academic_year_id)
    quotas = await _list_enriched_quotas(db, readiness.get("academic_year_id"))
    return {"readiness": readiness, "quotas": quotas}


@ministry_integration_router.get("/caqay/evidence-pack.{fmt}")
async def export_caqay_evidence_pack(
    fmt: str,
    locale: str = Query(default="ar"),
    academic_year_id: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.census.export")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    readiness = await compute_caqay_readiness(db, academic_year_id)
    quotas = await _list_enriched_quotas(db, readiness.get("academic_year_id"))
    profile = await load_ministry_profile(db, include_secrets=False)
    f = fmt.lower()
    if f == "pdf":
        data = await export_caqay_evidence_pack_pdf(
            db=db, tenant=tenant, readiness=readiness, quotas=quotas, profile=profile, locale=locale
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="caqay_evidence_pack.pdf"'},
        )
    if f == "xlsx":
        data = export_caqay_evidence_pack_xlsx(readiness, quotas, locale=locale)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="caqay_evidence_pack.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="Use pdf or xlsx.")


# ==================================================================
# 7. K-12 MoE EXAM CANDIDATES, SEAT NUMBERS, CENSUS & CIVIL SERVICE
# ==================================================================
@ministry_integration_router.get("/moe/exam-candidates")
async def list_moe_exam_candidates(
    grade_level: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.exams.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cond = "1=1"
    params: dict[str, Any] = {}
    if grade_level in {"GRADE_9", "GRADE_12"}:
        cond = "(msr.ministry_exam_grade_level = :gl OR pg.code ILIKE :pg_pat)"
        params["gl"] = grade_level
        params["pg_pat"] = f"%{'9' if grade_level == 'GRADE_9' else '12'}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT DISTINCT ON (s.id)
                       s.id::text AS student_id, s.admission_no, s.full_name_ar, s.full_name_en,
                       s.national_id, pg.code AS grade_code, pg.name_ar AS grade_name_ar,
                       msr.first_name_ar, msr.father_name_ar, msr.grandfather_name_ar, msr.family_name_ar,
                       COALESCE(msr.national_id_or_birth_cert_no, s.national_id) AS national_id_or_birth_cert_no,
                       COALESCE(msr.ministry_exam_grade_level, :default_gl) AS ministry_exam_grade_level,
                       msr.continuous_assessment_score::float AS continuous_assessment_score,
                       COALESCE(msr.continuous_assessment_locked, FALSE) AS continuous_assessment_locked,
                       msr.grade9_or_12_candidate_seat_no,
                       msr.secondary_psn_pin,
                       msr.ministry_final_exam_score::float AS ministry_final_exam_score
                FROM students s
                LEFT JOIN student_enrollments se ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED','PROMOTED')
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN ministry_student_records msr ON msr.student_id = s.id
                WHERE s.status = 'ACTIVE' AND {cond}
                ORDER BY s.id, se.enrolled_at DESC NULLS LAST
                """
            ),
            {**params, "default_gl": grade_level if grade_level in {"GRADE_9", "GRADE_12"} else "GRADE_12"},
        )
    ).mappings().all()

    candidates = []
    for r in rows:
        d = dict(r)
        d["four_part_name_complete"] = is_four_part_name_complete(d)
        d["id_document_present"] = bool((d.get("national_id_or_birth_cert_no") or "").strip())
        d["ready"] = d["four_part_name_complete"] and d["id_document_present"]
        candidates.append(d)
    return {"candidates": candidates, "total": len(candidates)}


@ministry_integration_router.post("/moe/exam-candidates/lock-and-compile")
async def lock_and_compile_moe_exam_candidates(
    payload: MoeExamCandidatesLockIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.exams.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    ay_id = await get_current_academic_year_id(db, payload.academic_year_id)
    for upd in payload.score_updates:
        stu = (
            await db.execute(
                text("SELECT full_name_ar, national_id FROM students WHERE id = CAST(:sid AS uuid)"),
                {"sid": upd.student_id},
            )
        ).mappings().first()
        if not stu:
            continue
        parts = split_arabic_four_part_name(stu["full_name_ar"])
        await db.execute(
            text(
                """
                INSERT INTO ministry_student_records (
                    student_id, academic_year_id,
                    first_name_ar, father_name_ar, grandfather_name_ar, family_name_ar, title_surname_ar,
                    national_id_or_birth_cert_no, ministry_exam_grade_level,
                    continuous_assessment_score, continuous_assessment_locked, admission_channel
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:ay AS uuid),
                    :fn, :fa, :gf, :fam, :title,
                    :nid, :gl, :score, :locked, 'MOE_ZONING'
                )
                ON CONFLICT (student_id) DO UPDATE SET
                    ministry_exam_grade_level = EXCLUDED.ministry_exam_grade_level,
                    continuous_assessment_score = EXCLUDED.continuous_assessment_score,
                    continuous_assessment_locked = EXCLUDED.continuous_assessment_locked,
                    updated_at = NOW()
                """
            ),
            {
                "sid": upd.student_id,
                "ay": ay_id,
                "fn": parts["first_name_ar"],
                "fa": parts["father_name_ar"],
                "gf": parts["grandfather_name_ar"],
                "fam": parts["family_name_ar"],
                "title": parts["title_surname_ar"],
                "nid": stu["national_id"],
                "gl": upd.ministry_exam_grade_level or payload.grade_level,
                "score": upd.continuous_assessment_score,
                "locked": payload.lock_scores,
            },
        )

    rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS student_id, s.admission_no, s.full_name_ar,
                       COALESCE(msr.national_id_or_birth_cert_no, s.national_id) AS national_id_or_birth_cert_no,
                       msr.ministry_exam_grade_level,
                       msr.continuous_assessment_score::float AS continuous_assessment_score,
                       msr.continuous_assessment_locked,
                       msr.grade9_or_12_candidate_seat_no,
                       msr.secondary_psn_pin,
                       msr.ministry_final_exam_score::float AS ministry_final_exam_score
                FROM students s
                JOIN ministry_student_records msr ON msr.student_id = s.id
                WHERE msr.ministry_exam_grade_level = :gl
                ORDER BY s.admission_no ASC
                """
            ),
            {"gl": payload.grade_level},
        )
    ).mappings().all()
    items = [dict(r) for r in rows]

    code = _batch_code("MOE-EX")
    digest = sha256_hex(json.dumps(items, ensure_ascii=False, sort_keys=True, default=str))
    batch_id = (
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_batches (
                    batch_code, direction, exchange_type, status, academic_year_id,
                    transport_mode, payload_sha256, total_records, valid_records, error_records,
                    summary_json, created_by_user_id
                )
                VALUES (
                    :code, 'OUTBOUND_EXPORT', 'MOE_EXAM_CANDIDATES_G9_G12', 'APPROVED_FOR_DISPATCH',
                    CAST(:ay AS uuid), 'OFFICIAL_BATCH', :hash, :cnt, :cnt, 0,
                    CAST(:sum AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text
                """
            ),
            {
                "code": code,
                "ay": ay_id,
                "hash": digest,
                "cnt": len(items),
                "sum": json.dumps({"grade_level": payload.grade_level, "locked": payload.lock_scores}),
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    for idx, it in enumerate(items, start=1):
        await db.execute(
            text(
                """
                INSERT INTO ministry_sync_items (
                    batch_id, row_index, student_id, external_ref, item_status, payload_json
                )
                VALUES (
                    CAST(:bid AS uuid), :idx, CAST(:sid AS uuid), :ext, 'EXPORTED', CAST(:p AS jsonb)
                )
                """
            ),
            {
                "bid": batch_id,
                "idx": idx,
                "sid": it["student_id"],
                "ext": it["admission_no"],
                "p": json.dumps(it, ensure_ascii=False, default=str),
            },
        )
    await db.commit()
    return {
        "batch_id": batch_id,
        "batch_code": code,
        "grade_level": payload.grade_level,
        "total_candidates": len(items),
        "payload_sha256": digest,
    }


@ministry_integration_router.get("/moe/exam-candidates/{batch_id}/export.{fmt}")
async def export_moe_exam_candidates(
    batch_id: str,
    fmt: str,
    locale: str = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.exams.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    batch, items = await _load_batch_and_items(db, batch_id)
    profile = await load_ministry_profile(db, include_secrets=False)
    f = fmt.lower()
    if f == "pdf":
        data = await export_moe_exam_candidates_pdf(
            db=db, tenant=tenant, batch=batch, items=items, profile=profile, locale=locale
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.pdf"'},
        )
    if f == "xlsx":
        data = export_moe_exam_candidates_xlsx(items, locale=locale)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.xlsx"'},
        )
    if f == "csv":
        data = export_moe_exam_candidates_csv(items, locale=locale)
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{batch["batch_code"]}.csv"'},
        )
    raise HTTPException(status_code=400, detail="Use pdf, xlsx, or csv.")


@ministry_integration_router.post("/moe/seat-numbers/import")
async def import_moe_seat_numbers(
    payload: MoeSeatNumbersImportIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.exams.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    updated = 0
    not_found: list[str] = []
    for entry in payload.entries:
        stu_id = entry.student_id
        if not stu_id and entry.admission_no:
            stu_id = (
                await db.execute(
                    text("SELECT id::text FROM students WHERE admission_no = :a LIMIT 1"),
                    {"a": entry.admission_no.strip()},
                )
            ).scalar_one_or_none()
        if not stu_id and entry.national_id_or_birth_cert_no:
            stu_id = (
                await db.execute(
                    text("SELECT student_id::text FROM ministry_student_records WHERE national_id_or_birth_cert_no = :n LIMIT 1"),
                    {"n": entry.national_id_or_birth_cert_no.strip()},
                )
            ).scalar_one_or_none()
        if not stu_id:
            not_found.append(entry.admission_no or entry.grade9_or_12_candidate_seat_no)
            continue

        await db.execute(
            text(
                """
                INSERT INTO ministry_student_records (
                    student_id, grade9_or_12_candidate_seat_no, secondary_psn_pin,
                    ministry_final_exam_score, ministry_exam_grade_level, admission_channel
                )
                VALUES (
                    CAST(:sid AS uuid), :seat, :psn, :score, COALESCE(:gl, 'GRADE_12'), 'MOE_ZONING'
                )
                ON CONFLICT (student_id) DO UPDATE SET
                    grade9_or_12_candidate_seat_no = EXCLUDED.grade9_or_12_candidate_seat_no,
                    secondary_psn_pin = COALESCE(EXCLUDED.secondary_psn_pin, ministry_student_records.secondary_psn_pin),
                    ministry_final_exam_score = COALESCE(EXCLUDED.ministry_final_exam_score, ministry_student_records.ministry_final_exam_score),
                    ministry_exam_grade_level = COALESCE(:gl, ministry_student_records.ministry_exam_grade_level),
                    updated_at = NOW()
                """
            ),
            {
                "sid": stu_id,
                "seat": entry.grade9_or_12_candidate_seat_no.strip(),
                "psn": entry.secondary_psn_pin,
                "score": entry.ministry_final_exam_score,
                "gl": entry.ministry_exam_grade_level,
            },
        )
        updated += 1

    if payload.batch_id:
        await db.execute(
            text("UPDATE ministry_sync_batches SET status = 'RECONCILED', reconciled_at = NOW(), updated_at = NOW() WHERE id = CAST(:bid AS uuid)"),
            {"bid": payload.batch_id},
        )
    await db.commit()
    return {"updated_count": updated, "not_found": not_found}


@ministry_integration_router.post("/moe/seat-numbers/import-file")
async def import_moe_seat_numbers_file(
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.exams.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    content = await file.read()
    rows, _neutralized = parse_uploaded_tabular_file(content, file.filename or "seats.xlsx")
    entries = []
    for r in rows:
        seat = str(r.get("grade9_or_12_candidate_seat_no") or "").strip()
        if not seat:
            continue
        score = None
        if r.get("ministry_final_exam_score") not in (None, ""):
            try:
                score = Decimal(str(r["ministry_final_exam_score"]))
            except InvalidOperation:
                score = None
        entries.append(
            {
                "student_id": r.get("student_id"),
                "admission_no": r.get("admission_no"),
                "national_id_or_birth_cert_no": r.get("national_id_or_birth_cert_no"),
                "grade9_or_12_candidate_seat_no": seat,
                "secondary_psn_pin": r.get("secondary_psn_pin"),
                "ministry_final_exam_score": score,
                "ministry_exam_grade_level": r.get("ministry_exam_grade_level"),
            }
        )
    if not entries:
        raise HTTPException(status_code=400, detail="No valid seat number rows found in file.")
    return await import_moe_seat_numbers(
        MoeSeatNumbersImportIn(entries=entries),
        current_user=current_user,
        db=db,
    )


@ministry_integration_router.get("/moe/annual-census")
async def get_moe_annual_census(
    academic_year_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.census.export")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return {"census": await compute_moe_annual_census(db, academic_year_id)}


@ministry_integration_router.get("/moe/annual-census/export.{fmt}")
async def export_moe_annual_census(
    fmt: str,
    locale: str = Query(default="ar"),
    academic_year_id: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.census.export")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    census = await compute_moe_annual_census(db, academic_year_id)
    profile = await load_ministry_profile(db, include_secrets=False)
    f = fmt.lower()
    if f == "pdf":
        data = await export_moe_census_pdf(
            db=db, tenant=tenant, census=census, profile=profile, locale=locale
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="moe_annual_census.pdf"'},
        )
    if f == "xlsx":
        data = export_moe_census_xlsx(census, locale=locale)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="moe_annual_census.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="Use pdf or xlsx.")


async def _load_civil_service_rows(db: AsyncSession, month: str | None = None) -> list[dict[str, Any]]:
    cond = "1=1"
    params: dict[str, Any] = {}
    if month and len(month) == 7:
        cond = "TO_CHAR(sda.attendance_date, 'YYYY-MM') = :m"
        params["m"] = month
    rows = (
        await db.execute(
            text(
                f"""
                SELECT sp.employee_code, u.full_name_ar, u.full_name_en,
                       sp.designation_ar, sp.designation_en,
                       sp.contract_type, sp.civil_service_grade,
                       sp.max_weekly_periods,
                       COUNT(CASE WHEN sda.status IN ('PRESENT','LATE') THEN 1 END)::int AS present_days,
                       COUNT(CASE WHEN sda.status = 'ABSENT' THEN 1 END)::int AS absent_days,
                       COALESCE(SUM(sda.late_minutes), 0)::int AS late_minutes
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                LEFT JOIN staff_daily_attendance sda ON sda.staff_id = sp.id AND {cond}
                WHERE sp.is_active = TRUE
                GROUP BY sp.id, sp.employee_code, u.full_name_ar, u.full_name_en,
                         sp.designation_ar, sp.designation_en, sp.contract_type,
                         sp.civil_service_grade, sp.max_weekly_periods
                ORDER BY sp.employee_code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@ministry_integration_router.get("/moe/civil-service-attendance")
async def get_civil_service_attendance(
    month: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.census.export")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return {"month": month, "rows": await _load_civil_service_rows(db, month)}


@ministry_integration_router.get("/moe/civil-service-attendance/export.xlsx")
async def export_civil_service_attendance(
    month: str | None = Query(default=None),
    locale: str = Query(default="ar"),
    current_user: AuthenticatedUser = Depends(require_permission("ministry.census.export")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    rows = await _load_civil_service_rows(db, month)
    data = export_civil_service_attendance_xlsx(rows, locale=locale)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="moe_civil_service_attendance.xlsx"'},
    )


# ==================================================================
# 8. SYNC BATCHES, OUTBOUND DISPATCH & SCOPED API CLIENTS
# ==================================================================
@ministry_integration_router.get("/batches")
async def list_ministry_batches(
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, batch_code, direction, exchange_type, status,
                       transport_mode, source_filename, payload_sha256,
                       total_records, valid_records, error_records,
                       retry_count, last_error, summary_json,
                       dispatched_at, reconciled_at, created_at
                FROM ministry_sync_batches
                ORDER BY created_at DESC
                LIMIT 50
                """
            )
        )
    ).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("dispatched_at", "reconciled_at", "created_at"):
            d[k] = d[k].isoformat() if d.get(k) else None
        out.append(d)
    return {"batches": out}


@ministry_integration_router.get("/batches/{batch_id}")
async def get_ministry_batch_detail(
    batch_id: str,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.profile.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    batch, items = await _load_batch_and_items(db, batch_id)
    return {"batch": batch, "items": items}


@ministry_integration_router.post("/batches/{batch_id}/dispatch")
async def dispatch_ministry_batch(
    batch_id: str,
    payload: BatchDispatchIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.batches.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    batch, items = await _load_batch_and_items(db, batch_id)
    profile = await load_ministry_profile(db, include_secrets=True)
    mode = payload.mode or (profile or {}).get("sync_transport_mode") or "OFFICIAL_BATCH"

    if mode == "OFFICIAL_BATCH":
        await db.execute(
            text(
                """
                UPDATE ministry_sync_batches
                SET status = 'DISPATCHED_OR_IMPORTED', dispatched_at = NOW(),
                    approved_by_user_id = CAST(:uid AS uuid), updated_at = NOW()
                WHERE id = CAST(:bid AS uuid)
                """
            ),
            {"bid": batch_id, "uid": current_user.user_id},
        )
        await db.commit()
        return {"ok": True, "mode": "OFFICIAL_BATCH", "batch_id": batch_id, "status": "DISPATCHED_OR_IMPORTED"}

    base_url = (profile or {}).get("api_base_url")
    hmac_secret = (profile or {}).get("_hmac_secret_raw")
    api_creds = (profile or {}).get("_api_credentials_raw")
    if not base_url or not hmac_secret:
        raise HTTPException(
            status_code=400,
            detail="DIRECT_API dispatch requires api_base_url and HMAC secret configured in Ministry Profile.",
        )

    dispatch_res = await dispatch_signed_direct_api(
        base_url=base_url,
        endpoint_path=payload.endpoint_path,
        payload={
            "batch_code": batch["batch_code"],
            "exchange_type": batch["exchange_type"],
            "payload_sha256": batch["payload_sha256"],
            "items": [i["payload_json"] for i in items],
        },
        hmac_secret=hmac_secret,
        api_credentials=api_creds,
    )
    if dispatch_res["ok"]:
        await db.execute(
            text(
                """
                UPDATE ministry_sync_batches
                SET status = 'DISPATCHED_OR_IMPORTED',
                    transport_mode = 'DIRECT_API',
                    retry_count = retry_count + :att,
                    remote_response_json = CAST(:resp AS jsonb),
                    dispatched_at = NOW(),
                    approved_by_user_id = CAST(:uid AS uuid),
                    updated_at = NOW()
                WHERE id = CAST(:bid AS uuid)
                """
            ),
            {
                "bid": batch_id,
                "att": max(0, int(dispatch_res["attempts"]) - 1),
                "resp": json.dumps(dispatch_res.get("response") or {}, ensure_ascii=False, default=str),
                "uid": current_user.user_id,
            },
        )
        await db.commit()
        return {"ok": True, "mode": "DIRECT_API", "batch_id": batch_id, **dispatch_res}

    await db.execute(
        text(
            """
            UPDATE ministry_sync_batches
            SET status = 'FAILED',
                retry_count = retry_count + :att,
                last_error = :err,
                updated_at = NOW()
            WHERE id = CAST(:bid AS uuid)
            """
        ),
        {
            "bid": batch_id,
            "att": int(dispatch_res["attempts"]),
            "err": dispatch_res.get("error"),
        },
    )
    await db.commit()
    return {"ok": False, "mode": "DIRECT_API", "batch_id": batch_id, **dispatch_res}


@ministry_integration_router.get("/api-clients")
async def list_ministry_api_clients(
    current_user: AuthenticatedUser = Depends(require_permission("ministry.gateway.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, client_name, authority_code, api_key_prefix,
                       allowed_scopes_json, ip_allowlist_json, is_active,
                       last_used_at, revoked_at, created_at
                FROM ministry_api_clients
                ORDER BY created_at DESC
                """
            )
        )
    ).mappings().all()
    clients = []
    for r in rows:
        d = dict(r)
        d["allowed_scopes"] = d.pop("allowed_scopes_json", None) or []
        d["ip_allowlist"] = d.pop("ip_allowlist_json", None) or []
        for k in ("last_used_at", "revoked_at", "created_at"):
            d[k] = d[k].isoformat() if d.get(k) else None
        clients.append(d)
    return {"clients": clients}


@ministry_integration_router.post("/api-clients", status_code=status.HTTP_201_CREATED)
async def create_ministry_api_client(
    payload: MinistryApiClientCreateIn,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.gateway.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    for ip_item in payload.ip_allowlist:
        try:
            ipaddress.ip_network(ip_item.strip(), strict=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid IP/CIDR allowlist entry: {ip_item}") from exc

    raw_key, prefix, key_hash, raw_secret = generate_ministry_api_credentials()
    cid = (
        await db.execute(
            text(
                """
                INSERT INTO ministry_api_clients (
                    client_name, authority_code, api_key_prefix, api_key_sha256,
                    hmac_secret_encrypted, allowed_scopes_json, ip_allowlist_json,
                    is_active, created_by_user_id
                )
                VALUES (
                    :name, :auth, :prefix, :hash, :hmac_enc,
                    CAST(:scopes AS jsonb), CAST(:ips AS jsonb), TRUE, CAST(:uid AS uuid)
                )
                RETURNING id::text
                """
            ),
            {
                "name": payload.client_name.strip(),
                "auth": payload.authority_code,
                "prefix": prefix,
                "hash": key_hash,
                "hmac_enc": encrypt_secret(raw_secret),
                "scopes": json.dumps(list(dict.fromkeys(payload.allowed_scopes))),
                "ips": json.dumps([x.strip() for x in payload.ip_allowlist if x.strip()]),
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    await write_ministry_audit(
        db,
        actor_user_id=current_user.user_id,
        action="MINISTRY_API_CLIENT_CREATED",
        entity_table="ministry_api_clients",
        entity_id=cid,
        new_values={"client_name": payload.client_name, "authority_code": payload.authority_code, "scopes": payload.allowed_scopes},
    )
    await db.commit()
    return {
        "client": {
            "id": cid,
            "client_name": payload.client_name.strip(),
            "authority_code": payload.authority_code,
            "api_key_prefix": prefix,
            "allowed_scopes": list(dict.fromkeys(payload.allowed_scopes)),
            "ip_allowlist": payload.ip_allowlist,
            "is_active": True,
        },
        # Shown ONCE at creation time only
        "api_key": raw_key,
        "hmac_secret": raw_secret,
    }


@ministry_integration_router.delete("/api-clients/{client_id}")
async def revoke_ministry_api_client(
    client_id: str,
    current_user: AuthenticatedUser = Depends(require_permission("ministry.gateway.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    res = await db.execute(
        text(
            """
            UPDATE ministry_api_clients
            SET is_active = FALSE, revoked_at = NOW(), updated_at = NOW()
            WHERE id = CAST(:cid AS uuid)
            """
        ),
        {"cid": client_id},
    )
    if (res.rowcount or 0) == 0:
        raise HTTPException(status_code=404, detail="API client not found.")
    await write_ministry_audit(
        db,
        actor_user_id=current_user.user_id,
        action="MINISTRY_API_CLIENT_REVOKED",
        entity_table="ministry_api_clients",
        entity_id=client_id,
        new_values={"is_active": False},
    )
    await db.commit()
    return {"revoked": True, "client_id": client_id}


# ==================================================================
# 9. SOVEREIGN INBOUND MINISTRY GATEWAY (/api/v1/ministry-gateway/*)
# ==================================================================
async def _authenticate_ministry_gateway_request(
    request: Request,
    db: AsyncSession,
    required_scope: str,
) -> tuple[dict[str, Any], str]:
    api_key = (request.headers.get("X-Ministry-Api-Key") or "").strip()
    ts_hdr = request.headers.get("X-Ministry-Timestamp")
    sig_hdr = request.headers.get("X-Ministry-Signature")
    if not api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Ministry-Api-Key header.")

    key_hash = sha256_hex(api_key)
    client_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, client_name, authority_code,
                       hmac_secret_encrypted, allowed_scopes_json, ip_allowlist_json, is_active
                FROM ministry_api_clients
                WHERE api_key_sha256 = :h AND is_active = TRUE
                LIMIT 1
                """
            ),
            {"h": key_hash},
        )
    ).mappings().first()
    if not client_row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked Ministry API key.")

    # Optional IP allowlist
    allowlist = client_row["ip_allowlist_json"] or []
    if allowlist:
        client_ip_str = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or (
            request.client.host if request.client else ""
        )
        ip_ok = False
        try:
            cip = ipaddress.ip_address(client_ip_str)
            for net in allowlist:
                if cip in ipaddress.ip_network(str(net), strict=False):
                    ip_ok = True
                    break
        except ValueError:
            ip_ok = False
        if not ip_ok:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Source IP is not in client allowlist.")

    hmac_secret = decrypt_secret(client_row["hmac_secret_encrypted"])
    body_bytes = await request.body()
    ok, err_reason = verify_ministry_signature(
        hmac_secret=hmac_secret,
        timestamp=ts_hdr,
        signature=sig_hdr,
        method=request.method,
        path=request.url.path,
        body_bytes=body_bytes,
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=err_reason or "Invalid signature.")

    scopes = [str(s) for s in (client_row["allowed_scopes_json"] or [])]
    if required_scope not in scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"API client lacks required scope '{required_scope}'.",
        )

    await db.execute(
        text("UPDATE ministry_api_clients SET last_used_at = NOW(), updated_at = NOW() WHERE id = CAST(:cid AS uuid)"),
        {"cid": client_row["id"]},
    )
    await write_ministry_audit(
        db,
        actor_user_id=None,
        actor_ip=request.client.host if request.client else None,
        action=f"MINISTRY_GATEWAY_{required_scope}",
        entity_table="ministry_api_clients",
        entity_id=client_row["id"],
        new_values={"path": request.url.path, "method": request.method, "authority": client_row["authority_code"]},
    )
    await db.commit()
    return dict(client_row), hmac_secret


def _signed_gateway_json_response(
    payload: dict[str, Any],
    *,
    hmac_secret: str,
    path: str,
) -> Response:
    body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    ts = str(int(time.time()))
    sig = sign_ministry_payload(hmac_secret=hmac_secret, timestamp=ts, method="RESP", path=path, body_bytes=body)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "X-Ministry-Timestamp": ts,
            "X-Ministry-Response-Signature": sig,
        },
    )


@ministry_gateway_router.get("/verify-credential/{identifier}")
async def gateway_verify_credential(
    identifier: str,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    _client, hmac_secret = await _authenticate_ministry_gateway_request(request, db, "VERIFY_CREDENTIAL")
    ident = identifier.strip()

    # 1. Lookup via ministry_student_records (attestation no, OAS no) or students.admission_no
    stu = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS student_id, s.admission_no, s.full_name_ar, s.full_name_en,
                       s.status AS student_status,
                       msr.oas_coordination_no, msr.ministry_graduation_attestation_no,
                       msr.ministry_attested_at, msr.admission_channel,
                       pg.name_ar AS program_name_ar, pg.name_en AS program_name_en,
                       (
                           SELECT scr.status FROM student_clearance_requests scr
                           WHERE scr.student_id = s.id AND scr.clearance_type IN ('GRADUATION','CERTIFICATE_RELEASE')
                           ORDER BY CASE WHEN scr.status = 'APPROVED_COMPLETED' THEN 0 ELSE 1 END, scr.updated_at DESC
                           LIMIT 1
                       ) AS clearance_status
                FROM students s
                LEFT JOIN ministry_student_records msr ON msr.student_id = s.id
                LEFT JOIN student_enrollments se ON se.student_id = s.id
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                WHERE msr.ministry_graduation_attestation_no = :id
                   OR msr.oas_coordination_no = :id
                   OR s.admission_no = :id
                ORDER BY se.enrolled_at DESC NULLS LAST
                LIMIT 1
                """
            ),
            {"id": ident},
        )
    ).mappings().first()

    if stu:
        body = {
            "status": "VALID",
            "verified_via": "MINISTRY_STUDENT_REGISTRY",
            "tenant_slug": tenant.slug,
            "institution_name_ar": tenant.name_ar,
            "institution_name_en": tenant.name_en,
            "admission_no": stu["admission_no"],
            "full_name_ar": stu["full_name_ar"],
            "full_name_en": stu["full_name_en"],
            "student_status": stu["student_status"],
            "program_name_ar": stu["program_name_ar"],
            "oas_coordination_no": stu["oas_coordination_no"],
            "ministry_graduation_attestation_no": stu["ministry_graduation_attestation_no"],
            "ministry_attested_at": stu["ministry_attested_at"].isoformat() if stu.get("ministry_attested_at") else None,
            "clearance_status": stu["clearance_status"] or "NONE",
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        return _signed_gateway_json_response(body, hmac_secret=hmac_secret, path=request.url.path)

    # 2. Lookup via official_released_documents
    doc = (
        await db.execute(
            text(
                """
                SELECT d.certificate_serial, d.document_type, d.title_ar, d.status, d.issued_at,
                       s.admission_no, s.full_name_ar,
                       msr.ministry_graduation_attestation_no
                FROM official_released_documents d
                JOIN students s ON s.id = d.student_id
                LEFT JOIN ministry_student_records msr ON msr.student_id = s.id
                WHERE UPPER(d.certificate_serial) = UPPER(:id)
                LIMIT 1
                """
            ),
            {"id": ident},
        )
    ).mappings().first()
    if doc:
        body = {
            "status": "VALID" if doc["status"] == "ACTIVE" else str(doc["status"]),
            "verified_via": "OFFICIAL_RELEASED_DOCUMENT",
            "tenant_slug": tenant.slug,
            "certificate_serial": doc["certificate_serial"],
            "document_type": doc["document_type"],
            "admission_no": doc["admission_no"],
            "full_name_ar": doc["full_name_ar"],
            "ministry_graduation_attestation_no": doc["ministry_graduation_attestation_no"],
            "issued_at": doc["issued_at"].isoformat() if doc.get("issued_at") else None,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        return _signed_gateway_json_response(body, hmac_secret=hmac_secret, path=request.url.path)

    # 3. Lookup via issued_verifiable_credentials
    cred = (
        await db.execute(
            text(
                """
                SELECT verification_code, holder_full_name, title_ar, title_en,
                       issued_at, revoked_at
                FROM issued_verifiable_credentials
                WHERE UPPER(verification_code) = UPPER(:id)
                LIMIT 1
                """
            ),
            {"id": ident},
        )
    ).mappings().first()
    if cred:
        body = {
            "status": "REVOKED" if cred["revoked_at"] else "VALID",
            "verified_via": "VERIFIABLE_CREDENTIAL",
            "tenant_slug": tenant.slug,
            "verification_code": cred["verification_code"],
            "holder_full_name": cred["holder_full_name"],
            "title_ar": cred["title_ar"],
            "title_en": cred["title_en"],
            "issued_at": cred["issued_at"].isoformat() if cred.get("issued_at") else None,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        return _signed_gateway_json_response(body, hmac_secret=hmac_secret, path=request.url.path)

    raise HTTPException(status_code=404, detail="Credential or student identifier not found.")


@ministry_gateway_router.post("/oas/push-nominations")
async def gateway_push_oas_nominations(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    client_row, hmac_secret = await _authenticate_ministry_gateway_request(request, db, "PUSH_OAS_NOMINATIONS")
    body = await request.json()
    parsed = OASValidateJsonIn.model_validate(body)
    staged = await _stage_oas_nomination_batch(
        db,
        rows=[r.model_dump(mode="json") for r in parsed.rows],
        academic_year_id=parsed.academic_year_id,
        source_filename=f"gateway:{client_row['authority_code']}",
        created_by_user_id=None,
        transport_mode="DIRECT_API",
    )
    return _signed_gateway_json_response(staged, hmac_secret=hmac_secret, path=request.url.path)


@ministry_gateway_router.get("/institutional-census")
async def gateway_pull_institutional_census(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    _client, hmac_secret = await _authenticate_ministry_gateway_request(request, db, "PULL_CENSUS")
    profile = await load_ministry_profile(db, include_secrets=False)
    census = await compute_moe_annual_census(db)
    is_he = _is_higher_ed_type(tenant.institution_type)
    caqay = await compute_caqay_readiness(db) if is_he else None
    payload = {
        "tenant_slug": tenant.slug,
        "institution_type": tenant.institution_type,
        "statistical_institution_code": (profile or {}).get("statistical_institution_code"),
        "governorate_code": (profile or {}).get("governorate_code"),
        "directorate_code": (profile or {}).get("directorate_code"),
        "accreditation_status": (profile or {}).get("accreditation_status"),
        "census": census,
        "caqay_summary": (
            {
                "overall_readiness_pct": caqay["overall_readiness_pct"],
                "student_to_faculty_ratio": caqay["student_to_faculty_ratio"],
                "facility_seat_ratio": caqay["facility_seat_ratio"],
            }
            if caqay
            else None
        ),
    }
    return _signed_gateway_json_response(payload, hmac_secret=hmac_secret, path=request.url.path)


# ==================================================================
# 10. SUPER ADMIN FLEET MINISTRY COMPLIANCE OVERVIEW
# ==================================================================
@super_admin_ministry_router.get("/overview")
async def super_admin_ministry_overview(
    _admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with tenancy_mod.ControlSessionLocal() as cdb:
        tenants = (
            await cdb.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, name_ar, name_en,
                           institution_type, institution_sector, status,
                           db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode
                    FROM tenants
                    WHERE status IN ('ACTIVE', 'SUSPENDED')
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    rows_out: list[dict[str, Any]] = []
    expiring_soon = 0
    total_clients = 0
    configured_count = 0

    for t in tenants:
        item: dict[str, Any] = {
            "tenant_id": t["id"],
            "slug": t["slug"],
            "name_ar": t["name_ar"],
            "name_en": t["name_en"],
            "institution_type": t["institution_type"],
            "institution_sector": t["institution_sector"],
            "status": t["status"],
            "profile_configured": False,
            "ministry_authority": None,
            "license_number": None,
            "license_expiry_date": None,
            "license_days_remaining": None,
            "governorate_name_ar": None,
            "directorate_name_ar": None,
            "accreditation_status": None,
            "active_api_clients": 0,
            "latest_batch_status": None,
        }
        try:
            pwd = decrypt_secret(t["db_password_encrypted"])
            db_uri = build_tenant_db_uri(t["db_user"], pwd, t["db_host"], t["db_port"], t["db_name"])
            tctx = TenantContext(
                tenant_id=t["id"],
                slug=t["slug"],
                custom_domain=t["custom_domain"],
                institution_type=t["institution_type"],
                institution_sector=t["institution_sector"],
                status=t["status"],
                db_uri=db_uri,
                db_ssl_mode=t["db_ssl_mode"],
                default_locale="ar",
                currency_code="YER",
                enabled_modules={},
                branding_config={},
                hide_platform_branding=False,
            )
            sm = get_tenant_sessionmaker(tctx)
            async with sm() as tdb:
                has_tbl = (
                    await tdb.execute(text("SELECT to_regclass('public.ministry_institution_profiles') IS NOT NULL"))
                ).scalar_one()
                if has_tbl:
                    prof = await load_ministry_profile(tdb, include_secrets=False)
                    if prof:
                        configured_count += 1
                        item.update(
                            {
                                "profile_configured": True,
                                "ministry_authority": prof.get("ministry_authority"),
                                "license_number": prof.get("license_number"),
                                "license_expiry_date": prof.get("license_expiry_date"),
                                "license_days_remaining": prof.get("license_days_remaining"),
                                "governorate_name_ar": prof.get("governorate_name_ar"),
                                "directorate_name_ar": prof.get("directorate_name_ar"),
                                "accreditation_status": prof.get("accreditation_status"),
                                "statistical_institution_code": prof.get("statistical_institution_code"),
                            }
                        )
                        if prof.get("license_days_remaining") is not None and int(prof["license_days_remaining"]) <= 90:
                            expiring_soon += 1
                    cli_cnt = int(
                        (
                            await tdb.execute(text("SELECT COUNT(*) FROM ministry_api_clients WHERE is_active = TRUE"))
                        ).scalar_one()
                        or 0
                    )
                    total_clients += cli_cnt
                    item["active_api_clients"] = cli_cnt
                    latest_st = (
                        await tdb.execute(
                            text("SELECT status FROM ministry_sync_batches ORDER BY created_at DESC LIMIT 1")
                        )
                    ).scalar_one_or_none()
                    item["latest_batch_status"] = latest_st
        except Exception:
            item["sync_error"] = True
        rows_out.append(item)

    return {
        "summary": {
            "total_tenants": len(rows_out),
            "configured_tenants": configured_count,
            "expiring_within_90_days": expiring_soon,
            "total_active_api_clients": total_clients,
        },
        "tenants": rows_out,
    }
