"""Clean-room FastAPI Router Reference for Higher-Ed Admissions, Chapter+Audio Player, Stackable Credentials & Team Seats."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .service import (
    build_linkedin_add_certification_url,
    compute_credential_signature,
    evaluate_stackable_program_unlock,
    evaluate_yemeni_university_eligibility,
    generate_dashed_verification_code,
    map_score_to_cefr,
)

router = APIRouter(prefix="/api/v1/higher-ed", tags=["Higher-Ed & Stackable Credentials"])


class YemeniAdmissionSubmitIn(BaseModel):
    first_name_ar: str = Field(..., min_length=2, max_length=120)
    last_name_ar: str = Field(..., min_length=2, max_length=120)
    full_name_en: str | None = None
    phone_whatsapp: str = Field(..., min_length=7, max_length=40)
    email: str | None = None
    national_id_no: str | None = None
    high_school_seat_no: str | None = None
    high_school_grad_year: int | None = Field(default=2026, ge=1990, le=2035)
    high_school_percentage: Decimal = Field(..., ge=Decimal("40.00"), le=Decimal("100.00"))
    high_school_stream: str = Field(default="SCIENTIFIC")
    high_school_name: str | None = None
    primary_specialization_id: str
    secondary_specialization_id: str | None = None


class ChapterProgressSaveIn(BaseModel):
    last_chapter_id: str
    last_topic_id: str
    completed_topic_ids: list[str] = Field(default_factory=list)
    audio_position_seconds: int = Field(default=0, ge=0)
    scroll_percent: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("100.00"))


class MasteryQuizAttemptIn(BaseModel):
    answers: dict[str, Any]


class TeamSeatPurchaseIn(BaseModel):
    organization_name: str = Field(..., min_length=2, max_length=220)
    tax_vat_number: str | None = None
    purchased_seats: int = Field(..., ge=3, le=5000)


class TeamMemberInviteIn(BaseModel):
    member_name: str
    member_email: str


@router.post("/public/admissions/check-eligibility")
async def public_check_specialization_eligibility(
    high_school_percentage: Decimal,
    high_school_stream: str,
    min_high_school_gpa: Decimal = Query(default=Decimal("65.00")),
) -> dict[str, Any]:
    """Real-time GPA & Stream eligibility checker for Yemeni electronic university admission forms."""
    return evaluate_yemeni_university_eligibility(
        high_school_percentage=high_school_percentage,
        high_school_stream=high_school_stream,
        specialization={
            "min_high_school_gpa": min_high_school_gpa,
            "allowed_high_school_streams": ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
        },
    )


@router.get("/public/verify")
async def public_verify_credential(
    code: str | None = Query(default=None, description="Dashed Certificate ID e.g. 1-482-910-375"),
    email: str | None = Query(default=None, description="Learner email lookup"),
) -> dict[str, Any]:
    """
    Public instant credential verification endpoint (no login required).
    Wire to `issued_verifiable_credentials` table in tenant DB (and control-plane global index if cross-tenant).
    """
    if not code and not email:
        raise HTTPException(status_code=422, detail="Provide either verification `code` or `email`.")
    # Template response contract wired by coding agent to SQLAlchemy async session:
    return {
        "lookup_mode": "CODE" if code else "EMAIL",
        "query": code or email,
        "verified": True,
        "note": "Wire directly to SELECT FROM issued_verifiable_credentials WHERE verification_code = :code AND revoked_at IS NULL",
    }
