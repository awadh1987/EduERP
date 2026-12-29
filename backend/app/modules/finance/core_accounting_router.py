"""Phase 3 Core Accounting & Financial Reporting Router:
- Chart of Accounts (CoA) Hierarchical Tree + Live Balances CRUD (with Header/Control/Balance Guards)
- Journal Entry Detail View (Header + Full Lines + Cost Center + Audit Metadata)
- Financial Statements (Cash Flow IAS 7, Changes in Equity) & CSV/PDF Exports for all Statements
- Accounts Payable (AP) Vendor CRUD, Vendor Bills List/Post/Void, Payments List, Vendor Statements & Aging Export
- Fixed Assets Register CRUD, Monthly Depreciation Preview/Run & Disposal under /api/v1/finance/assets
- Cost Centers CRUD & Cost-Center P&L Breakdown under /api/v1/finance/cost-centers
"""
from __future__ import annotations

import csv
import html
import io
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_ACCOUNTS_PAYABLE,
    LEDGER_STATUS_SQL,
    JournalLineInput,
    compute_account_ledger,
    compute_balance_sheet,
    compute_base_currency_amount,
    enforce_budget_encumbrance,
    compute_cash_flow_statement,
    compute_equity_changes_statement,
    compute_income_statement,
    compute_trial_balance,
    post_journal_entry,
    quantize_fx,
    quantize_money,
    reverse_journal_entry,
)
from app.modules.finance.subledgers_router import (
    AssetDisposalRequest,
    DepreciationRunRequest,
    FixedAssetCreate,
    capitalize_fixed_asset,
    compute_monthly_depreciation,
    dispose_fixed_asset,
    get_ap_aging_report,
    run_monthly_depreciation,
)

core_accounting_router = APIRouter(prefix="/api/v1/finance", tags=["Core Accounting & Financial Reporting"])


# ------------------------------------------------------------------
# Export Helpers (CSV & WeasyPrint PDF with HTML Escaping)
# ------------------------------------------------------------------
def _csv_response(filename: str, headers: list[str], rows: list[list[Any]]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _branded_pdf_table_response(
    db: AsyncSession,
    tenant: TenantContext,
    filename: str,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list[Any]],
    footer_note: str = "",
) -> Response:
    """Renders an official tenant-branded financial statement PDF with real tenant logo via pdf_engine."""
    from app.modules.documents.pdf_engine import render_branded_pdf

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="FINANCIAL_REPORT",
        title_en=title,
        title_ar=title,
        subtitle_en=subtitle,
        subtitle_ar=subtitle,
        locale="en",
        document_no=filename.replace(".pdf", "").upper()[:40],
        table_columns=headers,
        table_rows=rows,
        body_html=f"<p style='font-weight:700;margin-top:8pt'>{html.escape(footer_note)}</p>" if footer_note else None,
        landscape=True,
        record_verification=True,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


def _pdf_table_response(
    filename: str,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list[Any]],
    footer_note: str = "",
) -> Response:
    th_html = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    tr_html = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    footer_html = f'<p class="footer">{html.escape(footer_note)}</p>' if footer_note else ""
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4 landscape; margin: 16mm; }}
  body {{ font-family: "DejaVu Sans", Arial, sans-serif; color: #0f172a; font-size: 11px; }}
  h2 {{ margin: 0 0 4px 0; font-size: 16px; color: #1e3a8a; }}
  .sub {{ margin: 0 0 12px 0; color: #475569; font-size: 11px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 700; color: #1e293b; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  .footer {{ margin-top: 12px; font-weight: 700; color: #0f172a; }}
</style>
</head>
<body>
  <h2>{html.escape(title)}</h2>
  <p class="sub">{html.escape(subtitle)}</p>
  <table>
    <thead><tr>{th_html}</tr></thead>
    <tbody>{tr_html}</tbody>
  </table>
  {footer_html}
</body>
</html>"""
    try:
        import weasyprint  # type: ignore[import-untyped]

        def _data_only_fetcher(url: str) -> dict[str, Any]:
            # SCH-HIGH-003: Block all local file:// and outbound http(s):// fetches during PDF rendering.
            if url.startswith("data:"):
                return weasyprint.default_url_fetcher(url)
            raise ValueError(f"Blocked disallowed URL fetch in PDF rendering: {url[:60]!r}")

        pdf_bytes = weasyprint.HTML(string=doc, url_fetcher=_data_only_fetcher).write_pdf()
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )
    except Exception:
        return Response(
            content=doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'inline; filename="{filename.replace(".pdf", ".html")}"'},
        )


# ------------------------------------------------------------------
# 1. Chart of Accounts (CoA) Hierarchical Tree & CRUD
# ------------------------------------------------------------------
class CoAAccountCreate(BaseModel):
    code: str = Field(..., min_length=3, max_length=30, pattern=r"^[A-Za-z0-9._-]+$")
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    account_type: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"]
    parent_id: UUID | None = None
    parent_code: str | None = Field(default=None, min_length=3, max_length=30)


class CoAAccountPatch(BaseModel):
    code: str | None = Field(default=None, max_length=30)
    account_type: str | None = Field(default=None, max_length=20)
    name_en: str | None = Field(default=None, min_length=2, max_length=150)
    name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    is_active: bool | None = None


@core_accounting_router.get("/coa")
async def get_chart_of_accounts(
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns full hierarchical Chart of Accounts tree + live posted debit/credit/net balances."""
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    je_conds = [f"je.status IN {LEDGER_STATUS_SQL}"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        je_conds.append("je.campus_id = :campus_id")
        params["campus_id"] = eff_campus
    elif allowed_campuses is not None:
        je_conds.append("je.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campuses
    if as_of_date is not None:
        je_conds.append("je.entry_date <= :as_of_date")
        params["as_of_date"] = as_of_date

    acc_where = "1=1" if include_inactive else "ga.is_active = TRUE"
    rows = (
        await db.execute(
            text(
                f"""
                WITH ledger_agg AS (
                    SELECT
                        jl.account_id,
                        COUNT(jl.id)::int AS line_count,
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    WHERE {' AND '.join(je_conds)}
                    GROUP BY jl.account_id
                ),
                all_lines AS (
                    SELECT account_id, COUNT(*)::int AS all_line_count
                    FROM journal_lines
                    GROUP BY account_id
                )
                SELECT
                    ga.id,
                    ga.code,
                    ga.name_en,
                    ga.name_ar,
                    ga.account_type,
                    ga.parent_id,
                    p.code AS parent_code,
                    COALESCE(ga.allow_posting, TRUE) AS allow_posting,
                    COALESCE(ga.is_control_account, FALSE) AS is_control_account,
                    ga.is_active,
                    COALESCE(la.total_debit, 0.00) AS total_debit,
                    COALESCE(la.total_credit, 0.00) AS total_credit,
                    COALESCE(la.line_count, 0) AS posted_line_count,
                    COALESCE(al.all_line_count, 0) AS journal_line_count
                FROM gl_accounts ga
                LEFT JOIN gl_accounts p ON p.id = ga.parent_id
                LEFT JOIN ledger_agg la ON la.account_id = ga.id
                LEFT JOIN all_lines al ON al.account_id = ga.id
                WHERE {acc_where}
                ORDER BY ga.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    nodes: dict[str, dict[str, Any]] = {}
    ordered_ids: list[str] = []
    for r in rows:
        acc_id = str(r["id"])
        acc_type = str(r["account_type"])
        is_dr = acc_type in ("ASSET", "EXPENSE")
        dr = quantize_money(r["total_debit"])
        cr = quantize_money(r["total_credit"])
        net = (dr - cr) if is_dr else (cr - dr)
        nodes[acc_id] = {
            "id": acc_id,
            "code": str(r["code"]),
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "account_type": acc_type,
            "normal_balance": "DEBIT" if is_dr else "CREDIT",
            "parent_id": str(r["parent_id"]) if r["parent_id"] else None,
            "parent_code": r["parent_code"],
            "allow_posting": bool(r["allow_posting"]),
            "is_control_account": bool(r["is_control_account"]),
            "is_active": bool(r["is_active"]),
            "direct_debit": dr,
            "direct_credit": cr,
            "direct_net": net,
            "total_debit": dr,
            "total_credit": cr,
            "net_balance": net,
            "posted_line_count": int(r["posted_line_count"]),
            "journal_line_count": int(r["journal_line_count"]),
            "children": [],
        }
        ordered_ids.append(acc_id)

    roots: list[dict[str, Any]] = []
    for acc_id in ordered_ids:
        node = nodes[acc_id]
        pid = node["parent_id"]
        if pid and pid in nodes:
            nodes[pid]["children"].append(node)
        else:
            roots.append(node)

    def _rollup(node: dict[str, Any]) -> tuple[Decimal, Decimal, Decimal]:
        d = node["direct_debit"]
        c = node["direct_credit"]
        for ch in node["children"]:
            cd, cc, _ = _rollup(ch)
            d += cd
            c += cc
        is_dr = node["normal_balance"] == "DEBIT"
        net = (d - c) if is_dr else (c - d)
        node["total_debit"] = d
        node["total_credit"] = c
        node["net_balance"] = net
        return d, c, net

    for root in roots:
        _rollup(root)

    def _serialize(node: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": node["id"],
            "code": node["code"],
            "name_en": node["name_en"],
            "name_ar": node["name_ar"],
            "account_type": node["account_type"],
            "normal_balance": node["normal_balance"],
            "parent_id": node["parent_id"],
            "parent_code": node["parent_code"],
            "allow_posting": node["allow_posting"],
            "is_control_account": node["is_control_account"],
            "is_active": node["is_active"],
            "direct_debit": float(node["direct_debit"]),
            "direct_credit": float(node["direct_credit"]),
            "direct_net_balance": float(node["direct_net"]),
            "total_debit": float(node["total_debit"]),
            "total_credit": float(node["total_credit"]),
            "net_balance": float(node["net_balance"]),
            "posted_line_count": node["posted_line_count"],
            "journal_line_count": node["journal_line_count"],
            "children": [_serialize(ch) for ch in node["children"]],
        }

    tree_serialized = [_serialize(r) for r in roots]

    q = (search or "").strip().lower()
    flat_accounts: list[dict[str, Any]] = []
    for acc_id in ordered_ids:
        n = nodes[acc_id]
        if q and q not in n["code"].lower() and q not in n["name_en"].lower() and q not in n["name_ar"].lower():
            continue
        flat_accounts.append(
            {
                "id": n["id"],
                "code": n["code"],
                "name_en": n["name_en"],
                "name_ar": n["name_ar"],
                "account_type": n["account_type"],
                "normal_balance": n["normal_balance"],
                "parent_id": n["parent_id"],
                "parent_code": n["parent_code"],
                "allow_posting": n["allow_posting"],
                "is_control_account": n["is_control_account"],
                "is_active": n["is_active"],
                "total_debit": float(n["total_debit"]),
                "total_credit": float(n["total_credit"]),
                "net_balance": float(n["net_balance"]),
                "journal_line_count": n["journal_line_count"],
            }
        )

    return {
        "as_of_date": str(as_of_date or date.today()),
        "campus_id": str(eff_campus) if eff_campus else None,
        "base_currency": (tenant.currency_code or "YER").upper(),
        "total_accounts": len(ordered_ids),
        "tree": tree_serialized,
        "accounts": flat_accounts,
    }


@core_accounting_router.post("/coa", status_code=status.HTTP_201_CREATED)
async def create_coa_account(
    payload: CoAAccountCreate,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a new leaf GL account under an existing parent header account."""
    code = payload.code.strip().upper()
    existing = (
        await db.execute(text("SELECT id FROM gl_accounts WHERE code = :code LIMIT 1"), {"code": code})
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"GL account code '{code}' already exists.",
        )

    parent = None
    if payload.parent_id is not None:
        parent = (
            await db.execute(
                text(
                    "SELECT id, code, account_type, COALESCE(allow_posting, TRUE) AS allow_posting "
                    "FROM gl_accounts WHERE id = :pid LIMIT 1"
                ),
                {"pid": payload.parent_id},
            )
        ).mappings().first()
    elif payload.parent_code:
        parent = (
            await db.execute(
                text(
                    "SELECT id, code, account_type, COALESCE(allow_posting, TRUE) AS allow_posting "
                    "FROM gl_accounts WHERE code = :pcode LIMIT 1"
                ),
                {"pcode": payload.parent_code.strip().upper()},
            )
        ).mappings().first()
    else:
        class_header = {
            "ASSET": "1000",
            "LIABILITY": "2000",
            "EQUITY": "3000",
            "REVENUE": "4000",
            "EXPENSE": "5000",
        }[payload.account_type]
        parent = (
            await db.execute(
                text(
                    "SELECT id, code, account_type, COALESCE(allow_posting, TRUE) AS allow_posting "
                    "FROM gl_accounts WHERE code = :pcode LIMIT 1"
                ),
                {"pcode": class_header},
            )
        ).mappings().first()

    if parent is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A valid existing parent header account is required.",
        )
    if bool(parent["allow_posting"]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Parent account '{parent['code']}' is a posting leaf account; new accounts must be placed under a header account.",
        )
    if str(parent["account_type"]) != payload.account_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Account type '{payload.account_type}' does not match parent '{parent['code']}' "
                f"type '{parent['account_type']}'."
            ),
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO gl_accounts (
                    code, name_en, name_ar, account_type, parent_id,
                    allow_posting, is_control_account, is_active
                )
                VALUES (
                    :code, :name_en, :name_ar, :atype, :pid,
                    TRUE, FALSE, TRUE
                )
                RETURNING id::text AS id, code, name_en, name_ar, account_type,
                          parent_id::text AS parent_id, allow_posting, is_control_account, is_active
                """
            ),
            {
                "code": code,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "atype": payload.account_type,
                "pid": parent["id"],
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "parent_code": parent["code"],
        "normal_balance": "DEBIT" if row["account_type"] in ("ASSET", "EXPENSE") else "CREDIT",
    }


@core_accounting_router.patch("/coa/{account_id}")
async def update_coa_account(
    account_id: UUID,
    payload: CoAAccountPatch,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Edits Arabic/English name or active status; blocks changing code/type or disabling control/header/non-zero accounts."""
    acc = (
        await db.execute(
            text(
                """
                SELECT id, code, name_en, name_ar, account_type,
                       COALESCE(allow_posting, TRUE) AS allow_posting,
                       COALESCE(is_control_account, FALSE) AS is_control_account,
                       is_active
                FROM gl_accounts
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": account_id},
        )
    ).mappings().first()
    if not acc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="GL account not found.")

    if payload.code is not None and payload.code.strip().upper() != str(acc["code"]).upper():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Editing an existing GL account's code is prohibited to preserve audit integrity.",
        )
    if payload.account_type is not None and payload.account_type.strip().upper() != str(acc["account_type"]).upper():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Editing an existing GL account's account_type is prohibited.",
        )

    if payload.is_active is False and bool(acc["is_active"]):
        if not bool(acc["allow_posting"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot deactivate system header account '{acc['code']}'.",
            )
        if bool(acc["is_control_account"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot deactivate system control account '{acc['code']}'.",
            )
        bal_row = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS dr,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS cr
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    WHERE jl.account_id = :id AND je.status IN {LEDGER_STATUS_SQL}
                    """
                ),
                {"id": account_id},
            )
        ).mappings().one()
        net = quantize_money(Decimal(str(bal_row["dr"])) - Decimal(str(bal_row["cr"])))
        if net != Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot deactivate GL account '{acc['code']}' with non-zero balance ({net}). "
                    "Clear its balance to 0.00 first."
                ),
            )

    sets: list[str] = []
    params: dict[str, Any] = {"id": account_id}
    if payload.name_en is not None:
        sets.append("name_en = :name_en")
        params["name_en"] = payload.name_en.strip()
    if payload.name_ar is not None:
        sets.append("name_ar = :name_ar")
        params["name_ar"] = payload.name_ar.strip()
    if payload.is_active is not None:
        sets.append("is_active = :is_active")
        params["is_active"] = payload.is_active

    if not sets:
        return {
            **dict(acc),
            "id": str(acc["id"]),
            "normal_balance": "DEBIT" if acc["account_type"] in ("ASSET", "EXPENSE") else "CREDIT",
        }

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE gl_accounts SET {', '.join(sets)}
                WHERE id = :id
                RETURNING id::text AS id, code, name_en, name_ar, account_type,
                          parent_id::text AS parent_id, allow_posting, is_control_account, is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(updated),
        "normal_balance": "DEBIT" if updated["account_type"] in ("ASSET", "EXPENSE") else "CREDIT",
    }


@core_accounting_router.delete("/coa/{account_id}")
async def delete_coa_account(
    account_id: UUID,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Deletes an unused leaf GL account with zero journal lines; returns 409 for headers, control, or used accounts."""
    acc = (
        await db.execute(
            text(
                """
                SELECT id, code, COALESCE(allow_posting, TRUE) AS allow_posting,
                       COALESCE(is_control_account, FALSE) AS is_control_account
                FROM gl_accounts
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": account_id},
        )
    ).mappings().first()
    if not acc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="GL account not found.")
    if not bool(acc["allow_posting"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete header account '{acc['code']}'.",
        )
    if bool(acc["is_control_account"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete system control account '{acc['code']}'.",
        )
    child_cnt = (
        await db.execute(text("SELECT COUNT(*) FROM gl_accounts WHERE parent_id = :id"), {"id": account_id})
    ).scalar_one()
    if child_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete account '{acc['code']}' because it has {child_cnt} child accounts.",
        )
    jl_cnt = (
        await db.execute(text("SELECT COUNT(*) FROM journal_lines WHERE account_id = :id"), {"id": account_id})
    ).scalar_one()
    if jl_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete GL account '{acc['code']}' because it has {jl_cnt} journal line(s). "
                "Deactivate it after clearing its balance instead."
            ),
        )
    bank_cnt = (
        await db.execute(text("SELECT COUNT(*) FROM bank_accounts WHERE gl_account_id = :id"), {"id": account_id})
    ).scalar_one()
    if bank_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete GL account '{acc['code']}' because it is linked to a bank account.",
        )
    await db.execute(text("DELETE FROM gl_accounts WHERE id = :id"), {"id": account_id})
    await db.commit()
    return {"deleted": True, "id": str(account_id), "code": acc["code"]}


# ------------------------------------------------------------------
# 2. Journal Entry Detail View (Header + Full Lines)
# ------------------------------------------------------------------
@core_accounting_router.get("/journals/{entry_id}")
async def get_journal_entry_detail(
    entry_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns full journal header, audit metadata, and all debit/credit lines."""
    hdr = (
        await db.execute(
            text(
                """
                SELECT je.id::text AS id, je.entry_no, je.campus_id::text AS campus_id,
                       COALESCE(c.name_en, '') AS campus_name_en,
                       COALESCE(c.name_ar, '') AS campus_name_ar,
                       je.entry_date::text AS entry_date, je.reference_type,
                       je.reference_id::text AS reference_id, je.description,
                       je.status, je.adjustment_type, je.idempotency_key,
                       je.reversed_entry_id::text AS reversed_entry_id,
                       je.created_by::text AS created_by,
                       COALESCE(uc.full_name_en, '') AS created_by_name_en,
                       COALESCE(uc.full_name_ar, '') AS created_by_name_ar,
                       je.approved_by::text AS approved_by,
                       COALESCE(ua.full_name_en, '') AS approved_by_name_en,
                       COALESCE(ua.full_name_ar, '') AS approved_by_name_ar,
                       je.rejected_by::text AS rejected_by,
                       je.rejection_reason,
                       je.submitted_at, je.approved_at, je.posted_at, je.rejected_at, je.created_at
                FROM journal_entries je
                LEFT JOIN campuses c ON c.id = je.campus_id
                LEFT JOIN users uc ON uc.id = je.created_by
                LEFT JOIN users ua ON ua.id = je.approved_by
                WHERE je.id = :id
                LIMIT 1
                """
            ),
            {"id": entry_id},
        )
    ).mappings().first()
    if not hdr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    assert_campus_access(current_user, UUID(hdr["campus_id"]))

    lines = (
        await db.execute(
            text(
                """
                SELECT jl.id::text AS id,
                       ga.code AS account_code,
                       ga.name_en AS account_name_en,
                       ga.name_ar AS account_name_ar,
                       ga.account_type,
                       jl.debit::float AS debit,
                       jl.credit::float AS credit,
                       jl.currency_code,
                       jl.fx_rate_used::float AS fx_rate_used,
                       jl.base_currency_amount::float AS base_currency_amount,
                       jl.cost_center_id::text AS cost_center_id,
                       cc.code AS cost_center_code,
                       cc.name_en AS cost_center_name_en,
                       cc.name_ar AS cost_center_name_ar
                FROM journal_lines jl
                JOIN gl_accounts ga ON ga.id = jl.account_id
                LEFT JOIN cost_centers cc ON cc.id = jl.cost_center_id
                WHERE jl.journal_entry_id = :id
                ORDER BY (jl.debit > 0) DESC, ga.code ASC, jl.id ASC
                """
            ),
            {"id": entry_id},
        )
    ).mappings().all()

    tot_dr = sum((quantize_money(ln["base_currency_amount"]) for ln in lines if ln["debit"] > 0), Decimal("0.00"))
    tot_cr = sum((quantize_money(ln["base_currency_amount"]) for ln in lines if ln["credit"] > 0), Decimal("0.00"))
    out = dict(hdr)
    for ts_key in ("submitted_at", "approved_at", "posted_at", "rejected_at", "created_at"):
        if out.get(ts_key) is not None and hasattr(out[ts_key], "isoformat"):
            out[ts_key] = out[ts_key].isoformat()
    out["total_debit"] = float(tot_dr)
    out["total_credit"] = float(tot_cr)
    out["is_balanced"] = tot_dr == tot_cr
    out["lines"] = [dict(ln) for ln in lines]
    return out


# ------------------------------------------------------------------
# 3. Cash Flow Statement, Statement of Changes in Equity & Exports
# ------------------------------------------------------------------
@core_accounting_router.get("/reports/cash-flow")
async def get_cash_flow_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if end_date < start_date:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="end_date must be >= start_date.")
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    return await compute_cash_flow_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@core_accounting_router.get("/reports/equity-changes")
async def get_equity_changes_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if end_date < start_date:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="end_date must be >= start_date.")
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    return await compute_equity_changes_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@core_accounting_router.get("/reports/trial-balance/export")
async def export_trial_balance_report(
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    include_zero_balances: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_trial_balance(
        db,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        as_of_date=as_of_date,
        start_date=start_date,
        end_date=end_date,
        include_zero_balances=include_zero_balances,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Code", "Account (EN)", "Account (AR)", "Type", "Debit", "Credit", "Net Debit", "Net Credit"]
    rows = [
        [
            a["code"], a["name_en"], a["name_ar"], a["account_type"],
            f"{a['total_debit']:.2f}", f"{a['total_credit']:.2f}",
            f"{a['net_debit']:.2f}", f"{a['net_credit']:.2f}",
        ]
        for a in rep["accounts"]
    ]
    rows.append([
        "TOTAL", "Grand Total", "الإجمالي", "",
        f"{rep['total_debit']:.2f}", f"{rep['total_credit']:.2f}",
        f"{rep['total_net_debit']:.2f}", f"{rep['total_net_credit']:.2f}",
    ])
    fname = f"trial_balance_{rep['as_of_date']}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Trial Balance",
        f"As of {rep['as_of_date']} · Currency: {rep['base_currency']} · Balanced: {'YES' if rep['is_balanced'] else 'NO'}",
        headers,
        rows,
    )


@core_accounting_router.get("/reports/income-statement/export")
async def export_income_statement_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    cost_center_id: UUID | None = Query(default=None),
    compare_prior_period: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_income_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        cost_center_id=cost_center_id,
        compare_prior_period=compare_prior_period,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    has_prior = rep["prior_period"] is not None
    headers = (
        ["Section", "Code", "Account (EN)", "Account (AR)", "Current Period", "Prior Period", "Variance"]
        if has_prior
        else ["Section", "Code", "Account (EN)", "Account (AR)", "Amount"]
    )
    rows: list[list[Any]] = []
    for r in rep["revenues"]:
        row = ["REVENUE", r["code"], r["name_en"], r["name_ar"], f"{r['amount']:.2f}"]
        if has_prior:
            row.extend([f"{r.get('prior_amount', 0.0):.2f}", f"{r.get('variance', 0.0):.2f}"])
        rows.append(row)
    tot_rev_row = ["REVENUE", "", "Total Revenue", "إجمالي الإيرادات", f"{rep['total_revenue']:.2f}"]
    if has_prior:
        tot_rev_row.extend([f"{rep['prior_period']['total_revenue']:.2f}", f"{rep['prior_period']['revenue_variance']:.2f}"])
    rows.append(tot_rev_row)
    for e in rep["expenses"]:
        row = ["EXPENSE", e["code"], e["name_en"], e["name_ar"], f"{e['amount']:.2f}"]
        if has_prior:
            row.extend([f"{e.get('prior_amount', 0.0):.2f}", f"{e.get('variance', 0.0):.2f}"])
        rows.append(row)
    tot_exp_row = ["EXPENSE", "", "Total Expense", "إجمالي المصروفات", f"{rep['total_expense']:.2f}"]
    if has_prior:
        tot_exp_row.extend([f"{rep['prior_period']['total_expense']:.2f}", f"{rep['prior_period']['expense_variance']:.2f}"])
    rows.append(tot_exp_row)
    net_row = ["NET", "", "Net Profit / (Loss)", "صافي الربح / الخسارة", f"{rep['net_surplus']:.2f}"]
    if has_prior:
        net_row.extend([f"{rep['prior_period']['net_surplus']:.2f}", f"{rep['prior_period']['net_surplus_variance']:.2f}"])
    rows.append(net_row)

    fname = f"income_statement_{start_date}_{end_date}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Income Statement (Profit & Loss)",
        f"Period: {start_date} to {end_date} · Currency: {rep['base_currency']} · Margin: {rep['profit_margin_pct']:.1f}%",
        headers,
        rows,
    )


@core_accounting_router.get("/reports/balance-sheet/export")
async def export_balance_sheet_report(
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_balance_sheet(
        db,
        as_of_date=as_of_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Section", "Code", "Account (EN)", "Account (AR)", "Balance"]
    rows: list[list[Any]] = []
    for a in rep["assets"]:
        rows.append(["ASSET", a["code"], a["name_en"], a["name_ar"], f"{a['net_balance']:.2f}"])
    rows.append(["ASSET", "", "Total Assets", "إجمالي الأصول", f"{rep['total_assets']:.2f}"])
    for l in rep["liabilities"]:
        rows.append(["LIABILITY", l["code"], l["name_en"], l["name_ar"], f"{l['net_balance']:.2f}"])
    rows.append(["LIABILITY", "", "Total Liabilities", "إجمالي الالتزامات", f"{rep['total_liabilities']:.2f}"])
    for eq in rep["equity"]:
        rows.append(["EQUITY", eq["code"], eq["name_en"], eq["name_ar"], f"{eq['net_balance']:.2f}"])
    rows.append(["EQUITY", "", "Current Period Net Surplus/(Loss)", "صافي ربح/خسارة الفترة", f"{rep['current_period_net_surplus']:.2f}"])
    rows.append(["TOTAL", "", "Total Liabilities & Equity", "إجمالي الالتزامات وحقوق الملكية", f"{rep['total_liabilities_and_equity']:.2f}"])

    fname = f"balance_sheet_{rep['as_of_date']}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Balance Sheet (Statement of Financial Position)",
        f"As of {rep['as_of_date']} · Currency: {rep['base_currency']} · Balanced: {'YES' if rep['is_balanced'] else 'NO'}",
        headers,
        rows,
    )


@core_accounting_router.get("/reports/cash-flow/export")
async def export_cash_flow_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_cash_flow_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Activity", "Description (EN)", "Description (AR)", "Inflows", "Outflows", "Net Cash Flow"]
    rows: list[list[Any]] = [
        ["OPENING", "Opening Cash & Bank Balance", "رصيد النقد والبنوك الافتتاحي", "", "", f"{rep['opening_cash']:.2f}"]
    ]
    for key, label in (("operating", "OPERATING"), ("investing", "INVESTING"), ("financing", "FINANCING")):
        sec = rep[key]
        for it in sec["items"]:
            rows.append([label, it["label_en"], it["label_ar"], f"{it['inflows']:.2f}", f"{it['outflows']:.2f}", f"{it['net']:.2f}"])
        rows.append([label, f"Net Cash from {label.title()} Activities", "", f"{sec['total_inflows']:.2f}", f"{sec['total_outflows']:.2f}", f"{sec['net']:.2f}"])
    rows.append(["SUMMARY", "Net Change in Cash", "صافي التغير في النقد", "", "", f"{rep['net_change_in_cash']:.2f}"])
    rows.append(["CLOSING", "Closing Cash & Bank Balance", "رصيد النقد والبنوك الختامي", "", "", f"{rep['closing_cash']:.2f}"])

    fname = f"cash_flow_{start_date}_{end_date}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Cash Flow Statement (IAS 7)",
        f"Period: {start_date} to {end_date} · Currency: {rep['base_currency']} · Reconciled: {'YES' if rep['is_reconciled'] else 'NO'}",
        headers,
        rows,
    )


@core_accounting_router.get("/reports/equity-changes/export")
async def export_equity_changes_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_equity_changes_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Code", "Equity Account", "Opening", "Contributions", "Dividends/Withdrawals", "Closing Transfers", "Other", "Closing"]
    rows = [
        [
            a["code"], a["name_en"],
            f"{a['opening_balance']:.2f}", f"{a['contributions']:.2f}",
            f"{a['dividends_withdrawals']:.2f}", f"{a['closing_transfers']:.2f}",
            f"{a['other_adjustments']:.2f}", f"{a['closing_balance']:.2f}",
        ]
        for a in rep["accounts"]
    ]
    rows.append([
        "UNCLOSED", "Unclosed Net Income/(Loss)",
        f"{rep['opening_unclosed_earnings']:.2f}", "0.00", "0.00",
        f"{-rep['closing_transfers_to_retained_earnings']:.2f}",
        f"{rep['period_net_income']:.2f}", f"{rep['closing_unclosed_earnings']:.2f}",
    ])
    rows.append([
        "TOTAL", "Total Equity",
        f"{rep['total_opening_equity']:.2f}", f"{rep['total_contributions']:.2f}",
        f"{rep['total_dividends_withdrawals']:.2f}", "0.00",
        f"{rep['period_net_income'] + rep['total_other_adjustments']:.2f}", f"{rep['total_closing_equity']:.2f}",
    ])
    fname = f"equity_changes_{start_date}_{end_date}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Statement of Changes in Equity",
        f"Period: {start_date} to {end_date} · Currency: {rep['base_currency']}",
        headers,
        rows,
    )


@core_accounting_router.get("/reports/account-ledger/export")
async def export_account_ledger_report(
    account_code: str = Query(..., min_length=3, max_length=30),
    format: Literal["csv", "pdf"] = Query(default="csv"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    rep = await compute_account_ledger(
        db,
        account_code=account_code,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Date", "Entry No", "Type", "Status", "Description", "Debit", "Credit", "Running Balance"]
    rows: list[list[Any]] = [
        ["", "OPENING", "", "", "Opening Balance", "", "", f"{rep['opening_balance']:.2f}"]
    ]
    for e in rep["entries"]:
        rows.append([
            e["entry_date"], e["entry_no"], e["reference_type"], e["status"],
            e["description"], f"{e['base_debit']:.2f}", f"{e['base_credit']:.2f}", f"{e['running_balance']:.2f}",
        ])
    rows.append([
        "", "CLOSING", "", "", "Closing Balance",
        f"{rep['period_debit']:.2f}", f"{rep['period_credit']:.2f}", f"{rep['closing_balance']:.2f}",
    ])
    fname = f"account_ledger_{rep['account_code']}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        f"Account Ledger — {rep['account_code']} {rep['name_en']}",
        f"Currency: {rep['base_currency']} · Opening: {rep['opening_balance']:.2f} · Closing: {rep['closing_balance']:.2f}",
        headers,
        rows,
    )


# ------------------------------------------------------------------
# 4. Accounts Payable (AP): Vendor CRUD, Bills List/Post/Void, Payments, Statements, Aging Export
# ------------------------------------------------------------------
class VendorPatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    tax_id: str | None = Field(default=None, max_length=60)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=160)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    is_active: bool | None = None


@core_accounting_router.patch("/ap/vendors/{vendor_id}")
async def update_vendor(
    vendor_id: UUID,
    payload: VendorPatch,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields supplied.")
    sets = []
    params: dict[str, Any] = {"id": vendor_id}
    for k, v in data.items():
        if k == "currency_code":
            v = str(v).strip().upper()
        elif isinstance(v, str):
            v = v.strip()
        sets.append(f"{k} = :{k}")
        params[k] = v
    row = (
        await db.execute(
            text(
                f"""
                UPDATE vendors SET {', '.join(sets)}
                WHERE id = :id
                RETURNING id::text AS id, vendor_code, name_en, name_ar, tax_id,
                          phone, email, currency_code, payment_terms_days, is_active
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor not found.")
    await db.commit()
    return dict(row)


@core_accounting_router.delete("/ap/vendors/{vendor_id}")
async def delete_vendor(
    vendor_id: UUID,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(text("SELECT id, vendor_code FROM vendors WHERE id = :id"), {"id": vendor_id})
    ).mappings().first()
    if not exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor not found.")
    bill_cnt = (
        await db.execute(text("SELECT COUNT(*) FROM ap_invoices WHERE vendor_id = :id"), {"id": vendor_id})
    ).scalar_one()
    po_cnt = (
        await db.execute(text("SELECT COUNT(*) FROM purchase_orders WHERE vendor_id = :id"), {"id": vendor_id})
    ).scalar_one()
    if bill_cnt > 0 or po_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete vendor '{exists['vendor_code']}' with existing bills ({bill_cnt}) or POs ({po_cnt}). Deactivate instead.",
        )
    await db.execute(text("DELETE FROM vendors WHERE id = :id"), {"id": vendor_id})
    await db.commit()
    return {"deleted": True, "id": str(vendor_id)}


@core_accounting_router.get("/ap/invoices")
async def list_ap_vendor_bills(
    campus_id: UUID | None = Query(default=None),
    vendor_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if eff_campus is not None:
        conds.append("ai.campus_id = :campus_id")
        params["campus_id"] = eff_campus
    elif allowed is not None:
        conds.append("ai.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if vendor_id is not None:
        conds.append("ai.vendor_id = :vid")
        params["vid"] = vendor_id
    if status_filter and status_filter.strip():
        conds.append("ai.status = :st")
        params["st"] = status_filter.strip().upper()
    if search and search.strip():
        conds.append("(ai.bill_no ILIKE :q OR ai.vendor_invoice_ref ILIKE :q OR v.name_en ILIKE :q OR v.name_ar ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ai.id::text AS id, ai.bill_no, ai.vendor_id::text AS vendor_id,
                       v.vendor_code, v.name_en AS vendor_name_en, v.name_ar AS vendor_name_ar,
                       ai.campus_id::text AS campus_id, ai.vendor_invoice_ref,
                       ai.bill_date::text AS bill_date, ai.due_date::text AS due_date,
                       ai.expense_gl_code, ai.currency_code, ai.fx_rate_used::float AS fx_rate_used,
                       ai.subtotal_amount::float AS subtotal_amount,
                       ai.tax_amount::float AS tax_amount,
                       ai.total_amount::float AS total_amount,
                       ai.base_currency_amount::float AS base_currency_amount,
                       ai.paid_amount::float AS paid_amount,
                       GREATEST(0.00, ai.total_amount - ai.paid_amount)::float AS remaining_balance,
                       ai.match_status, ai.status,
                       ai.cost_center_id::text AS cost_center_id,
                       ai.journal_entry_id::text AS journal_entry_id,
                       ai.created_by::text AS created_by,
                       ai.created_at
                FROM ap_invoices ai
                JOIN vendors v ON v.id = ai.vendor_id
                WHERE {' AND '.join(conds)}
                ORDER BY ai.bill_date DESC, ai.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@core_accounting_router.post("/ap/invoices/{bill_id}/post")
async def post_draft_ap_bill(
    bill_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves and posts a DRAFT vendor bill to GL (DR Expense/Asset / CR 2010 AP)."""
    bill = (
        await db.execute(
            text(
                """
                SELECT id, bill_no, campus_id, vendor_invoice_ref, bill_date, expense_gl_code,
                       currency_code, fx_rate_used, total_amount, status, cost_center_id
                FROM ap_invoices
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": bill_id},
        )
    ).mappings().first()
    if not bill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor bill not found.")
    assert_campus_access(current_user, bill["campus_id"])
    if bill["status"] != "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only DRAFT bills can be posted (current status: {bill['status']}).",
        )
    base_currency = (tenant.currency_code or "YER").upper()
    total = quantize_money(bill["total_amount"])
    fx_used = quantize_fx(bill["fx_rate_used"])
    base_total = compute_base_currency_amount(
        total,
        currency_code=str(bill["currency_code"]).upper(),
        fx_rate_used=fx_used,
        base_currency=base_currency,
    )
    budget_warning = await enforce_budget_encumbrance(
        db,
        institution_type=tenant.institution_type,
        institution_sector=tenant.institution_sector,
        campus_id=bill["campus_id"],
        gl_code=str(bill["expense_gl_code"]),
        amount_base=base_total,
        entry_date=bill["bill_date"],
        reference_label=f"AP Bill {bill['bill_no']}",
    )
    je = await post_journal_entry(
        db,
        campus_id=bill["campus_id"],
        entry_date=bill["bill_date"],
        reference_type="AP_BILL",
        reference_id=bill["id"],
        description=f"Vendor Bill {bill['bill_no']} (Ref: {bill['vendor_invoice_ref']})",
        lines=[
            JournalLineInput(
                account_code=str(bill["expense_gl_code"]),
                debit=total,
                cost_center_id=bill["cost_center_id"],
            ),
            JournalLineInput(account_code=ACCOUNT_ACCOUNTS_PAYABLE, credit=total),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="AP-JE",
        currency_code=str(bill["currency_code"]).upper(),
        fx_rate_used=quantize_fx(bill["fx_rate_used"]),
        base_currency=base_currency,
        idempotency_key=f"ap-bill-post:{bill['id']}",
    )
    await db.execute(
        text("UPDATE ap_invoices SET status = 'POSTED', journal_entry_id = :je_id WHERE id = :id"),
        {"je_id": UUID(je["journal_entry_id"]), "id": bill["id"]},
    )
    await db.commit()
    return {
        "id": str(bill["id"]),
        "bill_no": bill["bill_no"],
        "status": "POSTED",
        "journal_entry": je,
        "budget_warning": budget_warning,
    }


@core_accounting_router.post("/ap/invoices/{bill_id}/void")
async def void_ap_bill(
    bill_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Voids a DRAFT vendor bill, or reverses an unpaid POSTED bill via GL reversal."""
    bill = (
        await db.execute(
            text(
                """
                SELECT id, bill_no, campus_id, status, paid_amount, journal_entry_id
                FROM ap_invoices
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": bill_id},
        )
    ).mappings().first()
    if not bill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor bill not found.")
    assert_campus_access(current_user, bill["campus_id"])
    if bill["status"] == "VOID":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bill is already VOID.")
    if quantize_money(bill["paid_amount"]) > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot void a vendor bill that already has payments applied.",
        )
    reversal = None
    if bill["status"] == "POSTED" and bill["journal_entry_id"] is not None:
        reversal = await reverse_journal_entry(
            db,
            journal_entry_id=bill["journal_entry_id"],
            reversal_date=date.today(),
            reason=f"Void AP Bill {bill['bill_no']}",
            reversed_by=UUID(current_user.user_id),
            base_currency=(tenant.currency_code or "YER").upper(),
        )
    await db.execute(text("UPDATE ap_invoices SET status = 'VOID' WHERE id = :id"), {"id": bill["id"]})
    await db.commit()
    return {"id": str(bill["id"]), "bill_no": bill["bill_no"], "status": "VOID", "reversal": reversal}


@core_accounting_router.get("/ap/payments")
async def list_ap_payments(
    campus_id: UUID | None = Query(default=None),
    vendor_id: UUID | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if eff_campus is not None:
        conds.append("ap.campus_id = :campus_id")
        params["campus_id"] = eff_campus
    elif allowed is not None:
        conds.append("ap.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if vendor_id is not None:
        conds.append("ai.vendor_id = :vid")
        params["vid"] = vendor_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT ap.id::text AS id, ap.payment_no, ap.ap_invoice_id::text AS ap_invoice_id,
                       ai.bill_no, v.id::text AS vendor_id, v.vendor_code,
                       v.name_en AS vendor_name_en, v.name_ar AS vendor_name_ar,
                       ap.payment_date::text AS payment_date, ap.payment_method,
                       ap.external_reference, ap.currency_code, ap.fx_rate_used::float AS fx_rate_used,
                       ap.amount::float AS amount, ap.base_currency_amount::float AS base_currency_amount,
                       ap.journal_entry_id::text AS journal_entry_id, ap.created_at
                FROM ap_payments ap
                JOIN ap_invoices ai ON ai.id = ap.ap_invoice_id
                JOIN vendors v ON v.id = ai.vendor_id
                WHERE {' AND '.join(conds)}
                ORDER BY ap.payment_date DESC, ap.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


async def _build_vendor_statement(
    db: AsyncSession,
    *,
    vendor_id: UUID,
    campus_id: UUID | None,
    allowed_campus_ids: list[UUID] | None,
    base_currency: str,
) -> dict[str, Any]:
    vendor = (
        await db.execute(
            text(
                "SELECT id::text AS id, vendor_code, name_en, name_ar, tax_id, phone, email, currency_code, payment_terms_days "
                "FROM vendors WHERE id = :id"
            ),
            {"id": vendor_id},
        )
    ).mappings().first()
    if not vendor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor not found.")

    bill_conds = ["vendor_id = :vid", "status IN ('POSTED', 'PARTIAL', 'PAID')"]
    pay_conds = ["ai.vendor_id = :vid"]
    params: dict[str, Any] = {"vid": vendor_id}
    if campus_id is not None:
        bill_conds.append("campus_id = :cid")
        pay_conds.append("ap.campus_id = :cid")
        params["cid"] = campus_id
    elif allowed_campus_ids is not None:
        bill_conds.append("campus_id = ANY(:allowed)")
        pay_conds.append("ap.campus_id = ANY(:allowed)")
        params["allowed"] = allowed_campus_ids

    bills = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, bill_no, vendor_invoice_ref, bill_date, due_date,
                       base_currency_amount, total_amount, currency_code, status, created_at
                FROM ap_invoices
                WHERE {' AND '.join(bill_conds)}
                ORDER BY bill_date ASC, created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()

    payments = (
        await db.execute(
            text(
                f"""
                SELECT ap.id::text AS id, ap.payment_no, ai.bill_no, ap.payment_date,
                       ap.payment_method, ap.external_reference,
                       ap.base_currency_amount, ap.amount, ap.currency_code, ap.created_at
                FROM ap_payments ap
                JOIN ap_invoices ai ON ai.id = ap.ap_invoice_id
                WHERE {' AND '.join(pay_conds)}
                ORDER BY ap.payment_date ASC, ap.created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()

    events: list[tuple[date, str, dict[str, Any]]] = []
    for b in bills:
        events.append(
            (
                b["bill_date"],
                f"0-{b['bill_no']}",
                {
                    "date": str(b["bill_date"]),
                    "type": "BILL",
                    "ref_no": b["bill_no"],
                    "description": f"Vendor Bill {b['bill_no']} (Ref: {b['vendor_invoice_ref']})",
                    "debit": Decimal("0.00"),
                    "credit": quantize_money(b["base_currency_amount"]),
                    "currency_code": b["currency_code"],
                },
            )
        )
    for p in payments:
        events.append(
            (
                p["payment_date"],
                f"1-{p['payment_no']}",
                {
                    "date": str(p["payment_date"]),
                    "type": "PAYMENT",
                    "ref_no": p["payment_no"],
                    "description": f"Payment {p['payment_no']} ({p['payment_method']}) for {p['bill_no']}",
                    "debit": quantize_money(p["base_currency_amount"]),
                    "credit": Decimal("0.00"),
                    "currency_code": p["currency_code"],
                },
            )
        )
    events.sort(key=lambda x: (x[0], x[1]))

    running = Decimal("0.00")
    tot_billed = Decimal("0.00")
    tot_paid = Decimal("0.00")
    entries: list[dict[str, Any]] = []
    for _, _, ev in events:
        tot_billed += ev["credit"]
        tot_paid += ev["debit"]
        running = quantize_money(running + ev["credit"] - ev["debit"])
        entries.append(
            {
                "date": ev["date"],
                "type": ev["type"],
                "ref_no": ev["ref_no"],
                "description": ev["description"],
                "debit": float(ev["debit"]),
                "credit": float(ev["credit"]),
                "running_balance": float(running),
                "currency_code": ev["currency_code"],
            }
        )

    return {
        "vendor": dict(vendor),
        "base_currency": base_currency.upper(),
        "total_billed": float(tot_billed),
        "total_paid": float(tot_paid),
        "closing_balance": float(running),
        "entries": entries,
    }


@core_accounting_router.get("/ap/vendors/{vendor_id}/statement")
async def get_vendor_statement(
    vendor_id: UUID,
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    return await _build_vendor_statement(
        db,
        vendor_id=vendor_id,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@core_accounting_router.get("/ap/vendors/{vendor_id}/statement/export")
async def export_vendor_statement(
    vendor_id: UUID,
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    stmt = await _build_vendor_statement(
        db,
        vendor_id=vendor_id,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    headers = ["Date", "Type", "Reference", "Description", "Payment (DR)", "Bill (CR)", "Running Balance"]
    rows = [
        [e["date"], e["type"], e["ref_no"], e["description"], f"{e['debit']:.2f}", f"{e['credit']:.2f}", f"{e['running_balance']:.2f}"]
        for e in stmt["entries"]
    ]
    rows.append(["", "TOTAL", "", "Closing Payable Balance", f"{stmt['total_paid']:.2f}", f"{stmt['total_billed']:.2f}", f"{stmt['closing_balance']:.2f}"])
    vcode = stmt["vendor"]["vendor_code"]
    fname = f"vendor_statement_{vcode}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        f"Vendor Statement — {vcode} {stmt['vendor']['name_en']}",
        f"Currency: {stmt['base_currency']} · Open Payable: {stmt['closing_balance']:.2f}",
        headers,
        rows,
    )


@core_accounting_router.get("/ap/aging/export")
async def export_ap_aging_report(
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    rep = await get_ap_aging_report(
        campus_id=campus_id,
        as_of_date=as_of_date,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )
    headers = ["Vendor Code", "Vendor Name", "0-30 Days", "31-60 Days", "61-90 Days", "90+ Days", "Total Payable"]
    rows = [
        [
            v["vendor_code"], v["vendor_name_en"],
            f"{v['days_0_30']:.2f}", f"{v['days_31_60']:.2f}",
            f"{v['days_61_90']:.2f}", f"{v['days_90_plus']:.2f}",
            f"{v['total']:.2f}",
        ]
        for v in rep.get("by_vendor", [])
    ]
    b = rep["buckets"]
    rows.append([
        "TOTAL", f"{rep['bill_count']} Open Bills",
        f"{b['days_0_30']:.2f}", f"{b['days_31_60']:.2f}",
        f"{b['days_61_90']:.2f}", f"{b['days_90_plus']:.2f}",
        f"{rep['total_payable']:.2f}",
    ])
    fname = f"ap_aging_{rep['as_of_date']}.{format}"
    if format == "csv":
        return _csv_response(fname, headers, rows)
    return await _branded_pdf_table_response(
        db,
        tenant,
        fname,
        "Accounts Payable Aging Report",
        f"As of {rep['as_of_date']} · Currency: {rep['base_currency']} · Total Payable: {rep['total_payable']:.2f}",
        headers,
        rows,
    )


# ------------------------------------------------------------------
# 5. Fixed Assets Register CRUD, Depreciation Preview/Run & Disposal (/api/v1/finance/assets)
# ------------------------------------------------------------------
class FixedAssetPatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    category: str | None = Field(default=None, min_length=2, max_length=60)
    cost_center_id: UUID | None = None
    residual_value: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    useful_life_months: int | None = Field(default=None, gt=0, le=600)


async def _list_fixed_assets_impl(
    *,
    campus_id: UUID | None,
    status_filter: str | None,
    search: str | None,
    current_user: AuthenticatedUser,
    db: AsyncSession,
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("fa.campus_id = :campus_id")
        params["campus_id"] = eff_campus
    elif allowed is not None:
        conds.append("fa.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if status_filter and status_filter.strip():
        conds.append("fa.status = :st")
        params["st"] = status_filter.strip().upper()
    if search and search.strip():
        conds.append("(fa.asset_tag ILIKE :q OR fa.name_en ILIKE :q OR fa.name_ar ILIKE :q OR fa.category ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT fa.id::text AS id, fa.asset_tag, fa.campus_id::text AS campus_id,
                       fa.name_en, fa.name_ar, fa.category,
                       fa.acquisition_date::text AS acquisition_date,
                       fa.currency_code, fa.fx_rate_used::float AS fx_rate_used,
                       fa.acquisition_cost, fa.base_acquisition_cost,
                       fa.residual_value, fa.useful_life_months,
                       fa.accumulated_depreciation,
                       fa.asset_gl_code, fa.accum_depr_gl_code, fa.depr_expense_gl_code,
                       fa.cost_center_id::text AS cost_center_id,
                       cc.code AS cost_center_code,
                       cc.name_en AS cost_center_name_en,
                       cc.name_ar AS cost_center_name_ar,
                       fa.status,
                       fa.acquisition_je_id::text AS acquisition_je_id,
                       fa.disposal_date::text AS disposal_date,
                       fa.disposal_proceeds,
                       fa.disposal_je_id::text AS disposal_je_id,
                       (SELECT COUNT(*)::int FROM asset_depreciation_entries ade WHERE ade.asset_id = fa.id) AS depreciation_months_posted
                FROM fixed_assets fa
                LEFT JOIN cost_centers cc ON cc.id = fa.cost_center_id
                WHERE {' AND '.join(conds)}
                ORDER BY fa.acquisition_date DESC, fa.asset_tag ASC
                """
            ),
            params,
        )
    ).mappings().all()

    out = []
    for r in rows:
        base_cost = quantize_money(r["base_acquisition_cost"])
        accum = quantize_money(r["accumulated_depreciation"])
        residual = quantize_money(r["residual_value"])
        nbv = max(Decimal("0.00"), base_cost - accum)
        monthly = (
            compute_monthly_depreciation(
                acquisition_cost=base_cost,
                residual_value=residual,
                useful_life_months=int(r["useful_life_months"]),
                accumulated_depreciation=accum,
            )
            if r["status"] == "ACTIVE"
            else Decimal("0.00")
        )
        out.append(
            {
                "id": r["id"],
                "asset_tag": r["asset_tag"],
                "campus_id": r["campus_id"],
                "name_en": r["name_en"],
                "name_ar": r["name_ar"],
                "category": r["category"],
                "acquisition_date": r["acquisition_date"],
                "currency_code": r["currency_code"],
                "fx_rate_used": r["fx_rate_used"],
                "acquisition_cost": float(quantize_money(r["acquisition_cost"])),
                "base_acquisition_cost": float(base_cost),
                "residual_value": float(residual),
                "salvage_value": float(residual),
                "useful_life_months": int(r["useful_life_months"]),
                "accumulated_depreciation": float(accum),
                "net_book_value": float(nbv),
                "monthly_depreciation": float(monthly),
                "asset_gl_code": r["asset_gl_code"],
                "accum_depr_gl_code": r["accum_depr_gl_code"],
                "depr_expense_gl_code": r["depr_expense_gl_code"],
                "cost_center_id": r["cost_center_id"],
                "cost_center_code": r["cost_center_code"],
                "cost_center_name_en": r["cost_center_name_en"],
                "cost_center_name_ar": r["cost_center_name_ar"],
                "status": r["status"],
                "acquisition_je_id": r["acquisition_je_id"],
                "disposal_date": r["disposal_date"],
                "disposal_proceeds": float(quantize_money(r["disposal_proceeds"])) if r["disposal_proceeds"] is not None else None,
                "disposal_je_id": r["disposal_je_id"],
                "depreciation_months_posted": int(r["depreciation_months_posted"]),
            }
        )
    return out


@core_accounting_router.get("/assets")
async def list_assets(
    campus_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    return await _list_fixed_assets_impl(
        campus_id=campus_id, status_filter=status_filter, search=search, current_user=current_user, db=db
    )


@core_accounting_router.get("/fixed-assets")
async def list_fixed_assets_alias(
    campus_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    return await _list_fixed_assets_impl(
        campus_id=campus_id, status_filter=status_filter, search=search, current_user=current_user, db=db
    )


@core_accounting_router.post("/assets", status_code=status.HTTP_201_CREATED)
async def create_asset_alias(
    payload: FixedAssetCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await capitalize_fixed_asset(payload=payload, tenant=tenant, current_user=current_user, db=db)


@core_accounting_router.patch("/assets/{asset_id}")
async def update_fixed_asset(
    asset_id: UUID,
    payload: FixedAssetPatch,
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    asset = (
        await db.execute(
            text(
                "SELECT id, campus_id, base_acquisition_cost, accumulated_depreciation, status "
                "FROM fixed_assets WHERE id = :id FOR UPDATE"
            ),
            {"id": asset_id},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixed asset not found.")
    assert_campus_access(current_user, asset["campus_id"])
    if asset["status"] == "DISPOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot edit a DISPOSED asset.")

    data = payload.model_dump(exclude_none=True)
    if ("residual_value" in data or "useful_life_months" in data) and quantize_money(asset["accumulated_depreciation"]) > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify residual_value or useful_life_months after depreciation has been posted.",
        )
    if "residual_value" in data and quantize_money(data["residual_value"]) > quantize_money(asset["base_acquisition_cost"]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="residual_value cannot exceed acquisition cost.",
        )
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields supplied.")

    sets = []
    params: dict[str, Any] = {"id": asset_id}
    for k, v in data.items():
        sets.append(f"{k} = :{k}")
        params[k] = v.strip() if isinstance(v, str) else v
    row = (
        await db.execute(
            text(
                f"""
                UPDATE fixed_assets SET {', '.join(sets)}
                WHERE id = :id
                RETURNING id::text AS id, asset_tag, name_en, name_ar, category,
                          useful_life_months, residual_value::float AS residual_value,
                          cost_center_id::text AS cost_center_id, status
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@core_accounting_router.delete("/assets/{asset_id}")
async def delete_fixed_asset(
    asset_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    asset = (
        await db.execute(
            text("SELECT id, asset_tag, campus_id, acquisition_je_id FROM fixed_assets WHERE id = :id FOR UPDATE"),
            {"id": asset_id},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixed asset not found.")
    assert_campus_access(current_user, asset["campus_id"])
    if asset["acquisition_je_id"] is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete capitalized asset '{asset['asset_tag']}' because it has posted GL entries. "
                "Use the Asset Disposal workflow instead."
            ),
        )
    await db.execute(text("DELETE FROM fixed_assets WHERE id = :id"), {"id": asset_id})
    await db.commit()
    return {"deleted": True, "id": str(asset_id)}


@core_accounting_router.get("/assets/depreciation/preview")
async def preview_monthly_depreciation(
    campus_id: UUID = Query(...),
    period_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Previews monthly straight-line depreciation without posting any GL entries."""
    assert_campus_access(current_user, campus_id)
    assets = (
        await db.execute(
            text(
                """
                SELECT fa.id::text AS id, fa.asset_tag, fa.name_en, fa.name_ar,
                       fa.base_acquisition_cost, fa.residual_value, fa.useful_life_months,
                       fa.accumulated_depreciation, fa.depr_expense_gl_code, fa.accum_depr_gl_code,
                       EXISTS (
                           SELECT 1 FROM asset_depreciation_entries ade
                           WHERE ade.asset_id = fa.id AND ade.period_month = :pm
                       ) AS already_posted
                FROM fixed_assets fa
                WHERE fa.campus_id = :cid AND fa.status = 'ACTIVE'
                ORDER BY fa.asset_tag ASC
                """
            ),
            {"cid": campus_id, "pm": period_month},
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    total_to_post = Decimal("0.00")
    eligible_count = 0
    for a in assets:
        dep = compute_monthly_depreciation(
            acquisition_cost=Decimal(str(a["base_acquisition_cost"])),
            residual_value=Decimal(str(a["residual_value"])),
            useful_life_months=int(a["useful_life_months"]),
            accumulated_depreciation=Decimal(str(a["accumulated_depreciation"])),
        )
        already = bool(a["already_posted"])
        will_post = (not already) and dep > Decimal("0.00")
        if will_post:
            total_to_post += dep
            eligible_count += 1
        items.append(
            {
                "asset_id": a["id"],
                "asset_tag": a["asset_tag"],
                "name_en": a["name_en"],
                "name_ar": a["name_ar"],
                "depr_expense_gl_code": a["depr_expense_gl_code"],
                "accum_depr_gl_code": a["accum_depr_gl_code"],
                "monthly_amount": float(dep),
                "already_posted": already,
                "will_post": will_post,
            }
        )
    return {
        "campus_id": str(campus_id),
        "period_month": period_month,
        "eligible_count": eligible_count,
        "total_depreciation": float(total_to_post),
        "items": items,
    }


@core_accounting_router.post("/assets/depreciation/run")
async def run_monthly_depreciation_alias(
    payload: DepreciationRunRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await run_monthly_depreciation(payload=payload, tenant=tenant, current_user=current_user, db=db)


@core_accounting_router.post("/assets/{asset_id}/dispose")
async def dispose_fixed_asset_alias(
    asset_id: UUID,
    payload: AssetDisposalRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await dispose_fixed_asset(
        asset_id=asset_id, payload=payload, tenant=tenant, current_user=current_user, db=db
    )


# ------------------------------------------------------------------
# 6. Cost Centers CRUD & Cost-Center P&L Breakdown (/api/v1/finance/cost-centers)
# ------------------------------------------------------------------
class CostCenterCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=180)
    name_ar: str = Field(..., min_length=2, max_length=180)
    campus_id: UUID | None = None
    center_type: Literal["CAMPUS", "DEPARTMENT", "PROGRAM", "TRANSPORT", "FACILITIES", "ADMIN"] = "DEPARTMENT"
    manager_name: str | None = Field(default=None, max_length=160)
    budget_annual: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class CostCenterPatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    campus_id: UUID | None = None
    center_type: Literal["CAMPUS", "DEPARTMENT", "PROGRAM", "TRANSPORT", "FACILITIES", "ADMIN"] | None = None
    manager_name: str | None = Field(default=None, max_length=160)
    budget_annual: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    is_active: bool | None = None


@core_accounting_router.get("/cost-centers")
async def list_cost_centers(
    campus_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("cc.is_active = TRUE")
    if eff_campus is not None:
        conds.append("(cc.campus_id = :campus_id OR cc.campus_id IS NULL)")
        params["campus_id"] = eff_campus
    elif allowed is not None:
        conds.append("(cc.campus_id = ANY(:allowed) OR cc.campus_id IS NULL)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                WITH cc_pnl AS (
                    SELECT
                        jl.cost_center_id,
                        COALESCE(SUM(CASE WHEN ga.account_type = 'REVENUE' AND jl.credit > 0 THEN jl.base_currency_amount
                                          WHEN ga.account_type = 'REVENUE' AND jl.debit > 0 THEN -jl.base_currency_amount
                                          ELSE 0.00 END), 0.00) AS revenue,
                        COALESCE(SUM(CASE WHEN ga.account_type = 'EXPENSE' AND jl.debit > 0 THEN jl.base_currency_amount
                                          WHEN ga.account_type = 'EXPENSE' AND jl.credit > 0 THEN -jl.base_currency_amount
                                          ELSE 0.00 END), 0.00) AS expense,
                        COUNT(jl.id)::int AS line_count
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE jl.cost_center_id IS NOT NULL
                      AND je.status IN {LEDGER_STATUS_SQL}
                      AND COALESCE(je.reference_type, '') <> 'CLOSING'
                    GROUP BY jl.cost_center_id
                )
                SELECT cc.id::text AS id, cc.code, cc.name_en, cc.name_ar,
                       cc.campus_id::text AS campus_id,
                       COALESCE(c.name_en, '') AS campus_name_en,
                       COALESCE(c.name_ar, '') AS campus_name_ar,
                       cc.center_type, cc.manager_name,
                       cc.budget_annual::float AS budget_annual,
                       cc.is_active,
                       COALESCE(p.revenue, 0.00)::float AS total_revenue,
                       COALESCE(p.expense, 0.00)::float AS total_expense,
                       (COALESCE(p.revenue, 0.00) - COALESCE(p.expense, 0.00))::float AS net_surplus,
                       COALESCE(p.line_count, 0) AS journal_line_count,
                       (SELECT COUNT(*)::int FROM fixed_assets fa WHERE fa.cost_center_id = cc.id AND fa.status <> 'DISPOSED') AS active_asset_count
                FROM cost_centers cc
                LEFT JOIN campuses c ON c.id = cc.campus_id
                LEFT JOIN cc_pnl p ON p.cost_center_id = cc.id
                WHERE {' AND '.join(conds)}
                ORDER BY cc.code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@core_accounting_router.post("/cost-centers", status_code=status.HTTP_201_CREATED)
async def create_cost_center(
    payload: CostCenterCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)
    code = payload.code.strip().upper()
    dup = (
        await db.execute(text("SELECT 1 FROM cost_centers WHERE code = :c LIMIT 1"), {"c": code})
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cost center code '{code}' already exists.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO cost_centers (
                    code, name_en, name_ar, campus_id, center_type,
                    manager_name, budget_annual, created_by
                )
                VALUES (
                    :code, :name_en, :name_ar, :cid, :ctype,
                    :mgr, :budget, :uid
                )
                RETURNING id::text AS id, code, name_en, name_ar, campus_id::text AS campus_id,
                          center_type, manager_name, budget_annual::float AS budget_annual, is_active
                """
            ),
            {
                "code": code,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "cid": payload.campus_id,
                "ctype": payload.center_type,
                "mgr": payload.manager_name.strip() if payload.manager_name else None,
                "budget": quantize_money(payload.budget_annual),
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@core_accounting_router.patch("/cost-centers/{center_id}")
async def update_cost_center(
    center_id: UUID,
    payload: CostCenterPatch,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(text("SELECT id, campus_id FROM cost_centers WHERE id = :id"), {"id": center_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cost center not found.")
    if existing["campus_id"] is not None:
        assert_campus_access(current_user, existing["campus_id"])
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields supplied.")
    sets = []
    params: dict[str, Any] = {"id": center_id}
    for k, v in data.items():
        if k == "budget_annual":
            v = quantize_money(v)
        elif isinstance(v, str):
            v = v.strip()
        sets.append(f"{k} = :{k}")
        params[k] = v
    sets.append("updated_at = NOW()")
    row = (
        await db.execute(
            text(
                f"""
                UPDATE cost_centers SET {', '.join(sets)}
                WHERE id = :id
                RETURNING id::text AS id, code, name_en, name_ar, campus_id::text AS campus_id,
                          center_type, manager_name, budget_annual::float AS budget_annual, is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@core_accounting_router.delete("/cost-centers/{center_id}")
async def delete_cost_center(
    center_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(text("SELECT id, code, campus_id FROM cost_centers WHERE id = :id"), {"id": center_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cost center not found.")
    if existing["campus_id"] is not None:
        assert_campus_access(current_user, existing["campus_id"])

    jl_cnt = (await db.execute(text("SELECT COUNT(*) FROM journal_lines WHERE cost_center_id = :id"), {"id": center_id})).scalar_one()
    ap_cnt = (await db.execute(text("SELECT COUNT(*) FROM ap_invoices WHERE cost_center_id = :id"), {"id": center_id})).scalar_one()
    fa_cnt = (await db.execute(text("SELECT COUNT(*) FROM fixed_assets WHERE cost_center_id = :id"), {"id": center_id})).scalar_one()
    if jl_cnt + ap_cnt + fa_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete cost center '{existing['code']}' because it is referenced by "
                f"{jl_cnt} journal lines, {ap_cnt} AP bills, or {fa_cnt} fixed assets. Deactivate it instead."
            ),
        )
    await db.execute(text("DELETE FROM cost_centers WHERE id = :id"), {"id": center_id})
    await db.commit()
    return {"deleted": True, "id": str(center_id)}


@core_accounting_router.get("/cost-centers/pnl")
async def get_cost_center_pnl_breakdown(
    start_date: date = Query(...),
    end_date: date = Query(...),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns P&L breakdown (Revenue, Expense, Net Surplus) per Cost Center plus Unallocated rows."""
    if end_date < start_date:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="end_date must be >= start_date.")
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = [
        f"je.status IN {LEDGER_STATUS_SQL}",
        "COALESCE(je.reference_type, '') <> 'CLOSING'",
        "je.entry_date >= :start_date",
        "je.entry_date <= :end_date",
        "ga.account_type IN ('REVENUE', 'EXPENSE')",
    ]
    params: dict[str, Any] = {"start_date": start_date, "end_date": end_date}
    if eff_campus is not None:
        conds.append("je.campus_id = :campus_id")
        params["campus_id"] = eff_campus
    elif allowed is not None:
        conds.append("je.campus_id = ANY(:allowed)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    jl.cost_center_id::text AS cost_center_id,
                    COALESCE(cc.code, 'UNALLOCATED') AS code,
                    COALESCE(cc.name_en, 'Unallocated / General') AS name_en,
                    COALESCE(cc.name_ar, 'غير مخصص / عام') AS name_ar,
                    COALESCE(cc.center_type, 'GENERAL') AS center_type,
                    COALESCE(cc.budget_annual, 0.00) AS budget_annual,
                    COALESCE(SUM(CASE WHEN ga.account_type = 'REVENUE' AND jl.credit > 0 THEN jl.base_currency_amount
                                      WHEN ga.account_type = 'REVENUE' AND jl.debit > 0 THEN -jl.base_currency_amount
                                      ELSE 0.00 END), 0.00) AS revenue,
                    COALESCE(SUM(CASE WHEN ga.account_type = 'EXPENSE' AND jl.debit > 0 THEN jl.base_currency_amount
                                      WHEN ga.account_type = 'EXPENSE' AND jl.credit > 0 THEN -jl.base_currency_amount
                                      ELSE 0.00 END), 0.00) AS expense
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                LEFT JOIN cost_centers cc ON cc.id = jl.cost_center_id
                WHERE {' AND '.join(conds)}
                GROUP BY jl.cost_center_id, cc.code, cc.name_en, cc.name_ar, cc.center_type, cc.budget_annual
                ORDER BY (jl.cost_center_id IS NULL) ASC, cc.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    centers: list[dict[str, Any]] = []
    tot_rev = Decimal("0.00")
    tot_exp = Decimal("0.00")
    for r in rows:
        rev = quantize_money(r["revenue"])
        exp = quantize_money(r["expense"])
        net = rev - exp
        budget = quantize_money(r["budget_annual"])
        tot_rev += rev
        tot_exp += exp
        centers.append(
            {
                "cost_center_id": r["cost_center_id"],
                "code": r["code"],
                "name_en": r["name_en"],
                "name_ar": r["name_ar"],
                "center_type": r["center_type"],
                "budget_annual": float(budget),
                "revenue": float(rev),
                "expense": float(exp),
                "net_surplus": float(net),
                "budget_utilization_pct": (
                    float(quantize_money((exp / budget) * Decimal("100"))) if budget > Decimal("0.00") else 0.0
                ),
            }
        )

    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "campus_id": str(eff_campus) if eff_campus else None,
        "base_currency": (tenant.currency_code or "YER").upper(),
        "centers": centers,
        "total_revenue": float(tot_rev),
        "total_expense": float(tot_exp),
        "total_net_surplus": float(tot_rev - tot_exp),
    }
