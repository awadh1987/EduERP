"""Executive Analytics Router (Phase S2): Cross-Campus Group HQ Overview."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import get_sector_institution_policy
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

analytics_router = APIRouter(prefix="/api/v1/analytics", tags=["Executive Analytics"])


@analytics_router.get("/cross-campus-overview")
async def get_cross_campus_executive_overview(
    academic_year_id: UUID | None = Query(default=None),
    attendance_days: int = Query(default=30, ge=7, le=365),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Compares enrollment, attendance, tuition collections, and budget execution across active campuses."""
    allowed = (
        has_permission(current_user.permissions, "analytics.cross_campus.read")
        or has_permission(current_user.permissions, "finance.reports.read")
        or has_permission(current_user.permissions, "sis.students.read")
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission 'analytics.cross_campus.read' required.",
        )

    campus_sql = """
        SELECT id::text AS id, code, name_en, name_ar, address_en, address_ar, is_active
        FROM campuses
        WHERE is_active = TRUE
    """
    campus_params: dict[str, Any] = {}
    if current_user.campus_ids and "*" not in set(current_user.permissions or []):
        campus_sql += " AND id = ANY(:allowed_campuses)"
        campus_params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    campus_sql += " ORDER BY created_at ASC"

    campuses = (await db.execute(text(campus_sql), campus_params)).mappings().all()

    ay_id = str(academic_year_id) if academic_year_id else (
        await db.execute(
            text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
        )
    ).scalar_one_or_none()

    cutoff_date = date.today() - timedelta(days=attendance_days)
    has_grants_tbl = (
        await db.execute(text("SELECT to_regclass('public.government_appropriations_and_grants') IS NOT NULL"))
    ).scalar_one()
    has_budgets_tbl = (
        await db.execute(text("SELECT to_regclass('public.budget_lines') IS NOT NULL"))
    ).scalar_one()

    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    campus_items: list[dict[str, Any]] = []

    tot_enrolled = 0
    tot_att_present = 0
    tot_att_total = 0
    tot_invoiced = 0.0
    tot_collected = 0.0
    tot_budget_planned = 0.0
    tot_budget_actual = 0.0
    tot_grants_alloc = 0.0
    tot_grants_disb = 0.0

    for c in campuses:
        cid = c["id"]

        # 1. Enrollment count
        if ay_id:
            enr_cnt = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(DISTINCT se.student_id)
                            FROM student_enrollments se
                            JOIN students s ON s.id = se.student_id
                            WHERE se.campus_id = CAST(:cid AS uuid)
                              AND se.academic_year_id = CAST(:ay AS uuid)
                              AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                              AND s.status = 'ACTIVE'
                            """
                        ),
                        {"cid": cid, "ay": ay_id},
                    )
                ).scalar_one()
                or 0
            )
            if enr_cnt == 0:
                enr_cnt = int(
                    (
                        await db.execute(
                            text(
                                """
                                SELECT COUNT(DISTINCT se.student_id)
                                FROM student_enrollments se
                                JOIN students s ON s.id = se.student_id
                                WHERE se.campus_id = CAST(:cid AS uuid)
                                  AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                                  AND s.status = 'ACTIVE'
                                """
                            ),
                            {"cid": cid},
                        )
                    ).scalar_one()
                    or 0
                )
        else:
            enr_cnt = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(DISTINCT se.student_id)
                            FROM student_enrollments se
                            JOIN students s ON s.id = se.student_id
                            WHERE se.campus_id = CAST(:cid AS uuid)
                              AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                              AND s.status = 'ACTIVE'
                            """
                        ),
                        {"cid": cid},
                    )
                ).scalar_one()
                or 0
            )

        # 2. Attendance rate (recent window, falling back to all records if window is empty)
        att_row = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) AS total_cnt,
                           COUNT(*) FILTER (WHERE sa.status IN ('PRESENT', 'LATE')) AS present_cnt
                    FROM student_attendance sa
                    WHERE sa.attendance_date >= :cutoff
                      AND EXISTS (
                          SELECT 1 FROM student_enrollments se
                          WHERE se.student_id = sa.student_id
                            AND se.campus_id = CAST(:cid AS uuid)
                      )
                    """
                ),
                {"cid": cid, "cutoff": cutoff_date},
            )
        ).mappings().one()
        att_total = int(att_row["total_cnt"] or 0)
        att_present = int(att_row["present_cnt"] or 0)
        if att_total == 0:
            att_row_all = (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) AS total_cnt,
                               COUNT(*) FILTER (WHERE sa.status IN ('PRESENT', 'LATE')) AS present_cnt
                        FROM student_attendance sa
                        WHERE EXISTS (
                            SELECT 1 FROM student_enrollments se
                            WHERE se.student_id = sa.student_id
                              AND se.campus_id = CAST(:cid AS uuid)
                        )
                        """
                    ),
                    {"cid": cid},
                )
            ).mappings().one()
            att_total = int(att_row_all["total_cnt"] or 0)
            att_present = int(att_row_all["present_cnt"] or 0)
        att_rate = round((att_present / att_total) * 100.0, 1) if att_total > 0 else 0.0

        # 3. Revenue / Tuition Collections
        rev_row = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(net_amount), 0)::float AS invoiced_net,
                           COALESCE(SUM(paid_amount), 0)::float AS collected_amount,
                           COUNT(*) AS invoice_count
                    FROM student_invoices
                    WHERE campus_id = CAST(:cid AS uuid)
                      AND status NOT IN ('VOIDED', 'CANCELLED')
                    """
                ),
                {"cid": cid},
            )
        ).mappings().one()
        inv_net = round(float(rev_row["invoiced_net"] or 0.0), 2)
        collected = round(float(rev_row["collected_amount"] or 0.0), 2)
        coll_rate = round((collected / inv_net) * 100.0, 1) if inv_net > 0 else 0.0

        # 4. Budget Execution (planned vs actual posted expenses on budgeted GL accounts)
        budget_planned = 0.0
        budget_actual = 0.0
        if has_budgets_tbl:
            b_row = (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(planned_amount), 0)::float AS planned
                        FROM budget_lines
                        WHERE campus_id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": cid},
                )
            ).mappings().one()
            budget_planned = round(float(b_row["planned"] or 0.0), 2)

            a_row = (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(jl.debit - jl.credit), 0)::float AS actual_spent
                        FROM journal_lines jl
                        JOIN journal_entries je ON je.id = jl.journal_entry_id
                        JOIN gl_accounts ga ON ga.id = jl.account_id
                        WHERE je.campus_id = CAST(:cid AS uuid)
                          AND je.status = 'POSTED'
                          AND ga.account_type = 'EXPENSE'
                        """
                    ),
                    {"cid": cid},
                )
            ).mappings().one()
            budget_actual = round(max(0.0, float(a_row["actual_spent"] or 0.0)), 2)

        budget_exec_pct = (
            round((budget_actual / budget_planned) * 100.0, 1) if budget_planned > 0 else 0.0
        )

        # 5. Government Appropriations / Donor Grants
        grants_alloc = 0.0
        grants_disb = 0.0
        if has_grants_tbl:
            g_row = (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(allocated_amount), 0)::float AS alloc,
                               COALESCE(SUM(disbursed_amount), 0)::float AS disb
                        FROM government_appropriations_and_grants
                        WHERE campus_id = CAST(:cid AS uuid)
                          AND status <> 'CANCELLED'
                        """
                    ),
                    {"cid": cid},
                )
            ).mappings().one()
            grants_alloc = round(float(g_row["alloc"] or 0.0), 2)
            grants_disb = round(float(g_row["disb"] or 0.0), 2)

        tot_enrolled += enr_cnt
        tot_att_present += att_present
        tot_att_total += att_total
        tot_invoiced += inv_net
        tot_collected += collected
        tot_budget_planned += budget_planned
        tot_budget_actual += budget_actual
        tot_grants_alloc += grants_alloc
        tot_grants_disb += grants_disb

        campus_items.append(
            {
                "campus_id": cid,
                "code": c["code"],
                "name_en": c["name_en"],
                "name_ar": c["name_ar"],
                "city": c["address_en"] or c["address_ar"],
                "enrolled_students": enr_cnt,
                "attendance_records": att_total,
                "attendance_rate_pct": att_rate,
                "invoiced_net": inv_net,
                "collected_amount": collected,
                "collection_rate_pct": coll_rate,
                "invoice_count": int(rev_row["invoice_count"] or 0),
                "budget_planned": budget_planned,
                "budget_actual": budget_actual,
                "budget_execution_pct": budget_exec_pct,
                "appropriations_allocated": grants_alloc,
                "appropriations_disbursed": grants_disb,
            }
        )

    avg_att_rate = round((tot_att_present / tot_att_total) * 100.0, 1) if tot_att_total > 0 else 0.0
    tot_coll_rate = round((tot_collected / tot_invoiced) * 100.0, 1) if tot_invoiced > 0 else 0.0
    tot_budget_exec = (
        round((tot_budget_actual / tot_budget_planned) * 100.0, 1) if tot_budget_planned > 0 else 0.0
    )

    return {
        "tenant_slug": tenant.slug,
        "institution_type": policy.institution_type,
        "sector_type": policy.sector_type,
        "currency_code": (tenant.currency_code or "USD").upper(),
        "academic_year_id": ay_id,
        "attendance_window_days": attendance_days,
        "totals": {
            "total_campuses": len(campus_items),
            "total_enrolled_students": tot_enrolled,
            "avg_attendance_rate_pct": avg_att_rate,
            "total_invoiced_net": round(tot_invoiced, 2),
            "total_collected_amount": round(tot_collected, 2),
            "collection_rate_pct": tot_coll_rate,
            "total_budget_planned": round(tot_budget_planned, 2),
            "total_budget_actual": round(tot_budget_actual, 2),
            "budget_execution_pct": tot_budget_exec,
            "total_appropriations_allocated": round(tot_grants_alloc, 2),
            "total_appropriations_disbursed": round(tot_grants_disb, 2),
        },
        "campuses": campus_items,
    }
