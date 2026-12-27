"""Multi-Scope Libraries (Tenant, Campus, Grade & Digital E-Library) Router (Phase E4).

Supports:
  - Tenant-wide, campus-specific, grade-level (PRE0..PG-PHD), and digital collections
  - DDC/MARC cataloging, barcode/ISBN circulation, and tenant-confined /media/ digital assets
  - Exam-reference reading lists wired to Phase E3 Curricula & Remote Exams
  - Automated overdue-fine posting into student_invoices and balanced Double-Entry GL (DR 1200 / CR 4150)
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import CANONICAL_23_GRADES
from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_LIBRARY_FINES_REVENUE,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_TUITION_RECEIVABLE,
    JournalLineInput,
    post_journal_entry,
    quantize_money,
    resolve_locked_fx_rate,
)

library_router = APIRouter(prefix="/api/v1/library", tags=["Multi-Scope Library & E-Library"])

VALID_GRADE_CODES: frozenset[str] = frozenset(g.code for g in CANONICAL_23_GRADES)
ALLOWED_DIGITAL_ASSET_EXTS: frozenset[str] = frozenset(
    {".pdf", ".epub", ".mp3", ".m4a", ".wav", ".mp4", ".webm"}
)


def validate_library_scope(
    scope_type: str,
    *,
    campus_id: str | None = None,
    grade_code: str | None = None,
) -> dict[str, Any]:
    scope = (scope_type or "").strip().upper()
    if scope not in {"TENANT", "CAMPUS", "GRADE", "DIGITAL"}:
        raise ValueError(f"Invalid library scope_type '{scope}'.")
    if scope == "CAMPUS" and not campus_id:
        raise ValueError("CAMPUS-scoped library collection requires campus_id.")
    if scope == "GRADE":
        gc = (grade_code or "").strip().upper()
        if gc not in VALID_GRADE_CODES:
            raise ValueError(f"GRADE-scoped collection requires valid grade_code (PRE0..PG-PHD), got '{gc}'.")
    return {"scope_type": scope, "campus_id": campus_id, "grade_code": grade_code}


def validate_digital_library_asset_url(url: str | None, tenant_slug: str) -> str | None:
    if not url:
        return None
    cleaned = url.strip()
    expected = f"/media/{tenant_slug.strip().lower()}/"
    if not cleaned.startswith(expected):
        raise ValueError(f"Digital e-library asset must be confined to '{expected}'.")
    if ".." in cleaned or "\\" in cleaned or "?" in cleaned or "#" in cleaned:
        raise ValueError("Digital asset URL contains forbidden path characters.")
    ext = Path(cleaned).suffix.lower()
    if ext not in ALLOWED_DIGITAL_ASSET_EXTS:
        raise ValueError(f"Unsupported digital library asset extension '{ext}'.")
    return cleaned


def build_library_fine_gl_entry(
    *,
    student_id: str,
    loan_id: str,
    overdue_days: int,
    daily_rate: float,
    currency_code: str = "YER",
    debit_gl_code: str = "1200",
    credit_gl_code: str = "4150",
) -> dict[str, Any]:
    """Builds a strictly balanced Double-Entry GL journal & invoice payload for overdue library fines."""
    if overdue_days <= 0:
        raise ValueError("Overdue days must be positive to assess a library fine.")
    if daily_rate <= 0:
        raise ValueError("Daily fine rate must be positive.")

    amount = (Decimal(str(overdue_days)) * Decimal(str(daily_rate))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    lines = [
        {
            "gl_account_code": debit_gl_code,
            "side": "DEBIT",
            "debit": float(amount),
            "credit": 0.0,
            "memo": f"Accounts Receivable — Library Overdue Fine ({overdue_days}d)",
        },
        {
            "gl_account_code": credit_gl_code,
            "side": "CREDIT",
            "debit": 0.0,
            "credit": float(amount),
            "memo": f"Library Fines & Fees Revenue — Loan {loan_id}",
        },
    ]
    total_debit = sum(Decimal(str(l["debit"])) for l in lines)
    total_credit = sum(Decimal(str(l["credit"])) for l in lines)
    assert total_debit == total_credit and total_debit > 0, "Library fine GL journal must balance"

    return {
        "student_id": student_id,
        "loan_id": loan_id,
        "amount": float(amount),
        "currency_code": currency_code.upper(),
        "debit_gl_code": debit_gl_code,
        "credit_gl_code": credit_gl_code,
        "total_debit": float(total_debit),
        "total_credit": float(total_credit),
        "balanced": True,
        "lines": lines,
    }


class LibraryCollectionCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    scope_type: Literal["TENANT", "CAMPUS", "GRADE", "DIGITAL"]
    campus_id: UUID | None = None
    grade_code: str | None = None
    name_ar: str = Field(..., min_length=2, max_length=180)
    name_en: str = Field(..., min_length=2, max_length=180)


class LibraryItemCreate(BaseModel):
    collection_id: UUID
    ddc_code: str = Field(..., min_length=2, max_length=32)
    marc_record_json: dict[str, Any] = Field(default_factory=dict)
    isbn: str | None = Field(default=None, max_length=32)
    title_ar: str = Field(..., min_length=2, max_length=255)
    title_en: str = Field(..., min_length=2, max_length=255)
    author_name: str = Field(..., min_length=2, max_length=180)
    media_type: Literal["PRINT", "EBOOK_PDF", "EPUB", "AUDIO", "VIDEO"] = "PRINT"
    digital_asset_url: str | None = None
    linked_curriculum_code: str | None = None
    linked_exam_code: str | None = None


class LibraryFinePostPayload(BaseModel):
    loan_id: UUID
    student_id: UUID
    overdue_days: int = Field(..., ge=1, le=365)
    daily_rate: float = Field(..., gt=0)
    currency_code: str = Field(default="YER", max_length=8)
    credit_gl_code: str = Field(default="4150", max_length=20)


@library_router.get("/collections")
async def list_library_collections(
    scope_type: str | None = Query(default=None),
    grade_code: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("operations.library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if scope_type:
        conds.append("scope_type = :scope")
        params["scope"] = scope_type
    if grade_code:
        conds.append("grade_code = :gc")
        params["gc"] = grade_code
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, code, scope_type, campus_id::text AS campus_id,
                       grade_code, name_ar, name_en, is_active
                FROM library_collections
                WHERE {' AND '.join(conds)}
                ORDER BY created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@library_router.post("/collections", status_code=201)
async def create_library_collection(
    body: LibraryCollectionCreate,
    _user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        validate_library_scope(
            body.scope_type,
            campus_id=str(body.campus_id) if body.campus_id else None,
            grade_code=body.grade_code,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_collections (
                    code, scope_type, campus_id, grade_code, name_ar, name_en
                ) VALUES (
                    :code, :scope, CAST(:cid AS uuid), :gc, :name_ar, :name_en
                )
                RETURNING id::text AS id, code, scope_type, grade_code, name_ar, name_en
                """
            ),
            {
                "code": body.code.strip().upper(),
                "scope": body.scope_type,
                "cid": str(body.campus_id) if body.campus_id else None,
                "gc": body.grade_code.strip().upper() if body.grade_code else None,
                "name_ar": body.name_ar.strip(),
                "name_en": body.name_en.strip(),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@library_router.post("/items", status_code=201)
async def create_library_item(
    body: LibraryItemCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        safe_url = validate_digital_library_asset_url(body.digital_asset_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_items (
                    collection_id, ddc_code, marc_record_json, isbn, title_ar, title_en,
                    author_name, media_type, digital_asset_url, linked_curriculum_code, linked_exam_code
                ) VALUES (
                    CAST(:cid AS uuid), :ddc, CAST(:marc AS jsonb), :isbn, :title_ar, :title_en,
                    :author, :media_type, :url, :cur_code, :exam_code
                )
                RETURNING id::text AS id, ddc_code, isbn, title_ar, title_en, media_type,
                          linked_curriculum_code, linked_exam_code
                """
            ),
            {
                "cid": str(body.collection_id),
                "ddc": body.ddc_code.strip(),
                "marc": json.dumps(body.marc_record_json),
                "isbn": body.isbn,
                "title_ar": body.title_ar.strip(),
                "title_en": body.title_en.strip(),
                "author": body.author_name.strip(),
                "media_type": body.media_type,
                "url": safe_url,
                "cur_code": body.linked_curriculum_code,
                "exam_code": body.linked_exam_code,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@library_router.get("/reading-lists")
async def get_exam_curriculum_reading_lists(
    curriculum_code: str | None = Query(default=None),
    exam_code: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("operations.library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT li.id::text AS id, li.ddc_code, li.isbn, li.title_ar, li.title_en,
                       li.author_name, li.media_type, li.digital_asset_url,
                       li.linked_curriculum_code, li.linked_exam_code,
                       lc.scope_type, lc.grade_code
                FROM library_items li
                JOIN library_collections lc ON lc.id = li.collection_id
                WHERE (li.linked_curriculum_code IS NOT NULL OR li.linked_exam_code IS NOT NULL)
                  AND (:cc IS NULL OR li.linked_curriculum_code = :cc)
                  AND (:ec IS NULL OR li.linked_exam_code = :ec)
                ORDER BY li.created_at DESC
                """
            ),
            {"cc": curriculum_code, "ec": exam_code},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@library_router.post("/fines/post-to-gl", status_code=201)
async def post_overdue_fine_to_ar_and_gl(
    body: LibraryFinePostPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cr_code = (body.credit_gl_code or ACCOUNT_LIBRARY_FINES_REVENUE).strip()
    gl_payload = build_library_fine_gl_entry(
        student_id=str(body.student_id),
        loan_id=str(body.loan_id),
        overdue_days=body.overdue_days,
        daily_rate=body.daily_rate,
        currency_code=body.currency_code,
        debit_gl_code=ACCOUNT_TUITION_RECEIVABLE,
        credit_gl_code=cr_code,
    )
    fine_amt = quantize_money(gl_payload["amount"])
    row = (
        await db.execute(
            text(
                """
                INSERT INTO library_fines (
                    loan_id, student_id, amount, currency_code,
                    debit_gl_code, credit_gl_code, status, created_by
                ) VALUES (
                    CAST(:loan_id AS uuid), CAST(:student_id AS uuid), :amount, :currency,
                    :dr_gl, :cr_gl, 'POSTED', CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, amount, currency_code, debit_gl_code, credit_gl_code, status
                """
            ),
            {
                "loan_id": str(body.loan_id),
                "student_id": str(body.student_id),
                "amount": fine_amt,
                "currency": gl_payload["currency_code"],
                "dr_gl": gl_payload["debit_gl_code"],
                "cr_gl": gl_payload["credit_gl_code"],
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()

    campus_id = (
        await db.execute(
            text(
                """
                SELECT COALESCE(
                    (SELECT campus_id FROM student_enrollments WHERE student_id = CAST(:sid AS uuid) ORDER BY enrolled_at DESC LIMIT 1),
                    (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                )
                """
            ),
            {"sid": str(body.student_id)},
        )
    ).scalar_one()
    base_cur = (tenant.currency_code or "USD").upper()
    tx_cur = str(gl_payload["currency_code"]).upper()
    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    posted_je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=today_dt,
        reference_type="LIBRARY_FINE",
        reference_id=UUID(row["id"]),
        description=f"Library Overdue Fine ({body.overdue_days}d) Loan {str(body.loan_id)[:8]}",
        lines=[
            JournalLineInput(account_code=ACCOUNT_TUITION_RECEIVABLE, debit=fine_amt),
            JournalLineInput(account_code=cr_code, credit=fine_amt),
        ],
        created_by=current_user.user_id,
        entry_prefix="LIB-JE",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_cur,
        idempotency_key=f"lib-fine:{row['id']}",
    )
    await db.execute(
        text("UPDATE library_fines SET journal_entry_id = CAST(:je AS uuid) WHERE id = CAST(:fid AS uuid)"),
        {"je": posted_je["journal_entry_id"], "fid": row["id"]},
    )
    await db.commit()
    return {**dict(row), "journal_entry_id": posted_je["journal_entry_id"], "gl_journal": gl_payload, "posted_journal": posted_je}


@library_router.post("/fines/{fine_id}/collect")
async def collect_library_fine(
    fine_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    fine = (
        await db.execute(
            text(
                """
                SELECT id, student_id, amount, currency_code, debit_gl_code, status, journal_entry_id
                FROM library_fines WHERE id = :fid FOR UPDATE
                """
            ),
            {"fid": fine_id},
        )
    ).mappings().first()
    if not fine:
        raise HTTPException(status_code=404, detail="Library fine not found.")
    if fine["status"] == "PAID":
        return {"id": str(fine["id"]), "status": "PAID", "idempotent_replay": True}
    campus_id = (
        await db.execute(
            text(
                """
                SELECT COALESCE(
                    (SELECT campus_id FROM journal_entries WHERE id = :je_id),
                    (SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1)
                )
                """
            ),
            {"je_id": fine["journal_entry_id"]},
        )
    ).scalar_one()
    amt = quantize_money(fine["amount"])
    base_cur = (tenant.currency_code or "USD").upper()
    tx_cur = str(fine["currency_code"] or base_cur).upper()
    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=today_dt,
        reference_type="LIBRARY_FINE",
        reference_id=fine["id"],
        description=f"Library Fine Collection ({str(fine['id'])[:8]})",
        lines=[
            JournalLineInput(account_code=ACCOUNT_MAIN_CASH, debit=amt),
            JournalLineInput(account_code=fine["debit_gl_code"] or ACCOUNT_TUITION_RECEIVABLE, credit=amt),
        ],
        created_by=current_user.user_id,
        entry_prefix="LIB-COL",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_cur,
        idempotency_key=f"lib-fine-col:{fine['id']}",
    )
    await db.execute(
        text(
            """
            UPDATE library_fines
            SET status = 'PAID', collected_at = NOW(), collection_journal_entry_id = CAST(:je AS uuid)
            WHERE id = :fid
            """
        ),
        {"je": je["journal_entry_id"], "fid": fine["id"]},
    )
    await db.commit()
    return {"id": str(fine["id"]), "status": "PAID", "amount": float(amt), "journal_entry": je}


@library_router.get("/items")
async def list_library_items(
    collection_id: str | None = None,
    _user: AuthenticatedUser = Depends(require_permission("library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if collection_id:
        conds.append("i.collection_id = CAST(:cid AS uuid)")
        params["cid"] = collection_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT i.id::text AS id, i.collection_id::text AS collection_id,
                       c.code AS collection_code, c.name_en AS collection_en, c.name_ar AS collection_ar,
                       i.ddc_code, i.isbn, i.title_en, i.title_ar, i.author_name,
                       i.media_type, i.digital_asset_url, i.created_at
                FROM library_items i
                LEFT JOIN library_collections c ON c.id = i.collection_id
                WHERE {' AND '.join(conds)}
                ORDER BY i.created_at DESC
                LIMIT 200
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


@library_router.get("/fines")
async def list_library_fines(
    _user: AuthenticatedUser = Depends(require_permission("library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT f.id::text AS id, f.loan_id::text AS loan_id, f.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, f.amount::float AS amount,
                       f.currency_code, f.status, f.created_at
                FROM library_fines f
                LEFT JOIN students s ON s.id = f.student_id
                ORDER BY f.created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


class LibraryCollectionPatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None


@library_router.patch("/collections/{collection_id}")
async def update_library_collection(
    collection_id: str,
    payload: LibraryCollectionPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE library_collections SET {', '.join(sets)} WHERE id = CAST(:cid AS uuid) RETURNING id::text AS id, code, name_en, name_ar, is_active"),
            {**data, "cid": collection_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library collection not found.")
    await db.commit()
    return dict(row)


@library_router.delete("/collections/{collection_id}")
async def delete_library_collection(
    collection_id: str,
    _user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM library_collections WHERE id = CAST(:cid AS uuid) RETURNING id::text"),
        {"cid": collection_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Library collection not found.")
    await db.commit()
    return {"status": "deleted", "collection_id": collection_id}


@library_router.delete("/items/{item_id}")
async def delete_library_item(
    item_id: str,
    _user: AuthenticatedUser = Depends(require_permission("operations.library.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM library_items WHERE id = CAST(:iid AS uuid) RETURNING id::text"),
        {"iid": item_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Library item not found.")
    await db.commit()
    return {"status": "deleted", "item_id": item_id}
