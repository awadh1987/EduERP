"""CEFR 4-Skill Language & University Placement Assessment Router (Phase U4)."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.cefr.service import (
    CEFR_LEVEL_RANK,
    CEFR_SKILLS,
    grade_cefr_attempt,
    issue_or_upgrade_cefr_credential,
    map_score_to_cefr,
    normalize_questions_list,
    strip_answer_keys_for_learner,
)
from app.modules.credentials.service import enrich_credential_payload, load_institution_identity

cefr_router = APIRouter(prefix="/api/v1/cefr", tags=["CEFR Language Placement"])

_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SAFE_AUDIO_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

MAX_CEFR_AUDIO_BYTES = 50 * 1024 * 1024
_AUDIO_MIME_BY_EXT: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
}
_BLOCKED_ACTIVE_EXTS = {
    ".html", ".htm", ".svg", ".js", ".mjs", ".cjs", ".php", ".py", ".sh", ".bat", ".exe", ".dll", ".jsp", ".asp", ".xml",
}
_DISALLOWED_UPLOAD_MIMES = {
    "text/html", "application/javascript", "text/javascript", "image/svg+xml", "application/x-sh", "application/x-php",
}

LanguageCodeLiteral = Literal["en", "ar", "de", "fr", "es"]


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class CefrOptionIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=16)
    text_en: str = Field(..., min_length=1, max_length=500)
    text_ar: str | None = Field(default=None, max_length=500)


class CefrQuestionIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    skill: Literal["LISTENING", "READING", "GRAMMAR", "VOCABULARY"]
    prompt_en: str = Field(..., min_length=1, max_length=2000)
    prompt_ar: str | None = Field(default=None, max_length=2000)
    passage_en: str | None = Field(default=None, max_length=8000)
    passage_ar: str | None = Field(default=None, max_length=8000)
    audio_file_path: str | None = Field(default=None, max_length=500)
    audio_transcript_hint: str | None = Field(default=None, max_length=2000)
    options: list[CefrOptionIn] = Field(..., min_length=2, max_length=8)
    correct_option_id: str = Field(..., min_length=1, max_length=16)
    points: float = Field(default=1.0, gt=0, le=100)


class CefrTestCreateIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    language_code: LanguageCodeLiteral = "en"
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    duration_minutes: int = Field(default=60, ge=1, le=600)
    free_retakes: bool = True
    is_placement_exam: bool = True
    price_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    currency_code: str = Field(default="USD", min_length=3, max_length=8)
    questions_json: list[CefrQuestionIn] = Field(default_factory=list)
    is_published: bool = True


class CefrTestUpdateIn(BaseModel):
    language_code: LanguageCodeLiteral | None = None
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=600)
    free_retakes: bool | None = None
    is_placement_exam: bool | None = None
    price_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    questions_json: list[CefrQuestionIn] | None = None
    is_published: bool | None = None


class CefrAttemptSaveProgressIn(BaseModel):
    answers_state_json: dict[str, Any] = Field(default_factory=dict)
    elapsed_seconds: int = Field(default=0, ge=0, le=86400)
    status: Literal["IN_PROGRESS", "PAUSED"] | None = None


class CefrAttemptSubmitIn(BaseModel):
    answers_state_json: dict[str, Any] | None = None
    elapsed_seconds: int | None = Field(default=None, ge=0, le=86400)


# ------------------------------------------------------------------
# Helpers: RBAC, Magic-Byte Audio Validation & HTTP 206 Streaming
# ------------------------------------------------------------------
def _media_root() -> Path:
    return Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()


def _safe_tenant_slug(slug: str) -> str:
    cleaned = (slug or "").strip().lower()
    if not _SAFE_SLUG_RE.match(cleaned):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid tenant slug.")
    return cleaned


def _require_any_perm(*permission_codes: str):
    async def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        for perm in permission_codes:
            if has_permission(user.permissions, perm):
                return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission ({' or '.join(permission_codes)}).",
        )

    return _guard


def _validate_cefr_audio_magic(
    filename: str | None,
    content_type: str | None,
    raw: bytes,
) -> tuple[str, str, str]:
    """Strict filename, extension, MIME, size, and binary magic-byte validator for .mp3/.wav/.ogg/.m4a."""
    orig = Path(filename or "").name
    if not orig or "\x00" in orig or "/" in orig or "\\" in orig:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid audio filename.")
    suffixes = [s.lower() for s in Path(orig).suffixes]
    if not suffixes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Audio filename must include an extension.")
    for suf in suffixes:
        if suf in _BLOCKED_ACTIVE_EXTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Dangerous or double file extension '{suf}' is forbidden.",
            )
    ext = suffixes[-1]
    if ext not in _AUDIO_MIME_BY_EXT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only MP3 (.mp3), WAV (.wav), OGG (.ogg), and M4A (.m4a) audio files are permitted.",
        )

    claimed_mime = (content_type or "").split(";")[0].strip().lower()
    if claimed_mime in _DISALLOWED_UPLOAD_MIMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Disallowed audio MIME type.")

    if len(raw) < 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Audio file is empty or truncated.")
    if len(raw) > MAX_CEFR_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Audio file exceeds the 50 MB upload limit.",
        )

    if ext == ".wav":
        if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid WAV audio signature (missing RIFF/WAVE header).",
            )
        return orig, ".wav", "audio/wav"

    if ext == ".ogg":
        if raw[:4] != b"OggS":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid OGG audio signature (missing 'OggS' capture pattern).",
            )
        return orig, ".ogg", "audio/ogg"

    if ext == ".m4a":
        if raw[4:8] != b"ftyp":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid M4A audio signature (missing ISO BMFF 'ftyp' box).",
            )
        return orig, ".m4a", "audio/mp4"

    # .mp3: ID3v2 header or MPEG frame sync
    is_id3 = raw[:3] == b"ID3"
    is_mpeg_sync = (
        raw[0] == 0xFF
        and (raw[1] & 0xE0) == 0xE0
        and (raw[1] & 0x18) != 0x08
        and (raw[1] & 0x06) != 0x00
    )
    if not (is_id3 or is_mpeg_sync):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid MP3 audio signature (missing ID3 tag or MPEG frame sync).",
        )
    return orig, ".mp3", "audio/mpeg"


def _store_cefr_audio_file(tenant_slug: str, ext: str, raw: bytes) -> tuple[str, str, str]:
    safe_slug = _safe_tenant_slug(tenant_slug)
    root = _media_root()
    base_dir = (root / safe_slug / "cefr_audio").resolve()
    if not base_dir.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media directory.")
    base_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"cefr_{uuid4().hex}{ext}"
    dest = (base_dir / stored_name).resolve()
    if not dest.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path escape detected.")
    dest.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    return f"/media/{safe_slug}/cefr_audio/{stored_name}", stored_name, checksum


def _resolve_cefr_audio_file(tenant_slug: str, filename: str) -> tuple[Path, str]:
    safe_slug = _safe_tenant_slug(tenant_slug)
    clean_name = Path(filename or "").name
    if not clean_name or clean_name != filename or not _SAFE_AUDIO_NAME_RE.match(clean_name) or ".." in clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid audio filename.")
    ext = Path(clean_name).suffix.lower()
    if ext not in _AUDIO_MIME_BY_EXT:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported audio format.")
    root = _media_root()
    tenant_dir = (root / safe_slug / "cefr_audio").resolve()
    full_path = (tenant_dir / clean_name).resolve()
    if not full_path.is_relative_to(tenant_dir) or not full_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CEFR listening audio clip not found.")
    return full_path, _AUDIO_MIME_BY_EXT[ext]


def _stream_file_with_range(request: Request, file_path: Path, media_type: str) -> Response:
    """Streams an audio file with full HTTP 206 Partial Content byte-range support."""
    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",
    }

    if not range_header:
        def _iter_full():
            with file_path.open("rb") as f:
                while chunk := f.read(128 * 1024):
                    yield chunk

        return StreamingResponse(
            _iter_full(),
            status_code=status.HTTP_200_OK,
            media_type=media_type,
            headers={**base_headers, "Content-Length": str(file_size)},
        )

    m = _RANGE_HEADER_RE.match(range_header.strip())
    if not m:
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Invalid Range header.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    start_str, end_str = m.group(1), m.group(2)
    if start_str == "" and end_str == "":
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Empty byte range.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    if start_str == "":
        suffix_len = int(end_str)
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str != "" else min(file_size - 1, start + (1024 * 1024) - 1)

    if start >= file_size or end < start:
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Requested range not satisfiable.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    end = min(end, file_size - 1)
    content_length = end - start + 1

    def _iter_range():
        remaining = content_length
        with file_path.open("rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(128 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        _iter_range(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers={
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_length),
        },
    )


async def _load_test_or_404(db: AsyncSession, test_id: UUID) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, language_code, title_ar, title_en,
                       description_ar, description_en, duration_minutes,
                       free_retakes, is_placement_exam,
                       price_amount::float AS price_amount, currency_code,
                       questions_json, is_published, created_at, updated_at
                FROM cefr_language_tests
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(test_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CEFR language test not found.")
    out = dict(row)
    out["questions_json"] = normalize_questions_list(out.get("questions_json"))
    return out


# ------------------------------------------------------------------
# 1. Admin CEFR Test Studio CRUD, Listening Audio Upload & Placement Analytics
# ------------------------------------------------------------------
@cefr_router.get("/admin/tests")
async def admin_list_cefr_tests(
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "credentials.programs.write", "lms.courses.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.code, t.language_code, t.title_ar, t.title_en,
                       t.description_ar, t.description_en, t.duration_minutes,
                       t.free_retakes, t.is_placement_exam,
                       t.price_amount::float AS price_amount, t.currency_code,
                       t.questions_json, t.is_published, t.created_at, t.updated_at,
                       (SELECT COUNT(*) FROM cefr_test_attempts a WHERE a.test_id = t.id) AS total_attempts,
                       (SELECT COUNT(*) FROM cefr_test_attempts a WHERE a.test_id = t.id AND a.status = 'COMPLETED') AS completed_attempts
                FROM cefr_language_tests t
                ORDER BY t.is_published DESC, t.created_at DESC
                """
            )
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        qs = normalize_questions_list(item.get("questions_json"))
        item["questions_json"] = qs
        item["question_count"] = len(qs)
        item["skill_counts"] = {
            s: sum(1 for q in qs if q["skill"] == s) for s in CEFR_SKILLS
        }
        items.append(item)
    return {"tests": items}


@cefr_router.post("/admin/tests", status_code=status.HTTP_201_CREATED)
async def admin_create_cefr_test(
    payload: CefrTestCreateIn,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "credentials.programs.write", "lms.courses.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    norm_code = payload.code.strip().upper()
    dup = (
        await db.execute(
            text("SELECT 1 FROM cefr_language_tests WHERE UPPER(code) = :code LIMIT 1"),
            {"code": norm_code},
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"CEFR test code '{norm_code}' already exists.",
        )

    questions_data = normalize_questions_list([q.model_dump() for q in payload.questions_json])
    row = (
        await db.execute(
            text(
                """
                INSERT INTO cefr_language_tests (
                    code, language_code, title_ar, title_en,
                    description_ar, description_en, duration_minutes,
                    free_retakes, is_placement_exam,
                    price_amount, currency_code, questions_json, is_published
                )
                VALUES (
                    :code, :lang, :title_ar, :title_en,
                    :desc_ar, :desc_en, :dur,
                    :free_retakes, :is_placement,
                    CAST(:price AS numeric), :cur, CAST(:qs AS jsonb), :pub
                )
                RETURNING id::text AS id, code, language_code, title_ar, title_en,
                          description_ar, description_en, duration_minutes,
                          free_retakes, is_placement_exam,
                          price_amount::float AS price_amount, currency_code,
                          questions_json, is_published, created_at, updated_at
                """
            ),
            {
                "code": norm_code,
                "lang": payload.language_code,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "desc_ar": payload.description_ar,
                "desc_en": payload.description_en,
                "dur": payload.duration_minutes,
                "free_retakes": payload.free_retakes,
                "is_placement": payload.is_placement_exam,
                "price": str(payload.price_amount),
                "cur": payload.currency_code.strip().upper(),
                "qs": json.dumps(questions_data, ensure_ascii=False),
                "pub": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    out = dict(row)
    out["questions_json"] = normalize_questions_list(out.get("questions_json"))
    return {"test": out}


@cefr_router.put("/admin/tests/{test_id}")
async def admin_update_cefr_test(
    test_id: UUID,
    payload: CefrTestUpdateIn,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "credentials.programs.write", "lms.courses.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = await _load_test_or_404(db, test_id)
    new_qs = (
        normalize_questions_list([q.model_dump() for q in payload.questions_json])
        if payload.questions_json is not None
        else existing["questions_json"]
    )
    row = (
        await db.execute(
            text(
                """
                UPDATE cefr_language_tests
                SET language_code = :lang,
                    title_ar = :title_ar,
                    title_en = :title_en,
                    description_ar = :desc_ar,
                    description_en = :desc_en,
                    duration_minutes = :dur,
                    free_retakes = :free_retakes,
                    is_placement_exam = :is_placement,
                    price_amount = CAST(:price AS numeric),
                    currency_code = :cur,
                    questions_json = CAST(:qs AS jsonb),
                    is_published = :pub,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                RETURNING id::text AS id, code, language_code, title_ar, title_en,
                          description_ar, description_en, duration_minutes,
                          free_retakes, is_placement_exam,
                          price_amount::float AS price_amount, currency_code,
                          questions_json, is_published, created_at, updated_at
                """
            ),
            {
                "tid": str(test_id),
                "lang": payload.language_code or existing["language_code"],
                "title_ar": (payload.title_ar or existing["title_ar"]).strip(),
                "title_en": (payload.title_en or existing["title_en"]).strip(),
                "desc_ar": payload.description_ar if payload.description_ar is not None else existing["description_ar"],
                "desc_en": payload.description_en if payload.description_en is not None else existing["description_en"],
                "dur": payload.duration_minutes if payload.duration_minutes is not None else existing["duration_minutes"],
                "free_retakes": payload.free_retakes if payload.free_retakes is not None else existing["free_retakes"],
                "is_placement": payload.is_placement_exam if payload.is_placement_exam is not None else existing["is_placement_exam"],
                "price": str(payload.price_amount if payload.price_amount is not None else existing["price_amount"]),
                "cur": (payload.currency_code or existing["currency_code"]).strip().upper(),
                "qs": json.dumps(new_qs, ensure_ascii=False),
                "pub": payload.is_published if payload.is_published is not None else existing["is_published"],
            },
        )
    ).mappings().one()
    await db.commit()
    out = dict(row)
    out["questions_json"] = normalize_questions_list(out.get("questions_json"))
    return {"test": out}


@cefr_router.delete("/admin/tests/{test_id}")
async def admin_delete_cefr_test(
    test_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "credentials.programs.write", "lms.courses.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    await _load_test_or_404(db, test_id)
    await db.execute(text("DELETE FROM cefr_language_tests WHERE id = CAST(:tid AS uuid)"), {"tid": str(test_id)})
    await db.commit()
    return {"deleted": True, "test_id": str(test_id)}


@cefr_router.get("/admin/placement-analytics")
async def admin_cefr_placement_analytics(
    test_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "cefr.attempts.read", "credentials.issue.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns CEFR A1-C2 distribution counts and recent completed placement attempts."""
    filter_sql = "AND a.test_id = CAST(:tid AS uuid)" if test_id else ""
    params = {"tid": str(test_id)} if test_id else {}

    dist_rows = (
        await db.execute(
            text(
                f"""
                SELECT a.cefr_level, COUNT(*)::int AS cnt,
                       ROUND(AVG(a.total_score_100), 2)::float AS avg_score
                FROM cefr_test_attempts a
                WHERE a.status = 'COMPLETED' AND a.cefr_level IS NOT NULL {filter_sql}
                GROUP BY a.cefr_level
                """
            ),
            params,
        )
    ).mappings().all()

    dist_map = {lvl: {"level": lvl, "count": 0, "avg_score": 0.0} for lvl in ("A1", "A2", "B1", "B2", "C1", "C2")}
    for r in dist_rows:
        lvl = str(r["cefr_level"]).upper()
        if lvl in dist_map:
            dist_map[lvl] = {"level": lvl, "count": int(r["cnt"]), "avg_score": float(r["avg_score"] or 0.0)}

    recent_rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS attempt_id,
                       a.test_id::text AS test_id,
                       t.code AS test_code,
                       t.language_code,
                       t.title_ar AS test_title_ar,
                       t.title_en AS test_title_en,
                       a.user_id::text AS user_id,
                       COALESCE(u.full_name_ar, u.full_name_en, u.username) AS learner_name_ar,
                       COALESCE(u.full_name_en, u.full_name_ar, u.username) AS learner_name_en,
                       u.email AS learner_email,
                       a.status,
                       a.listening_score::float AS listening_score,
                       a.reading_score::float AS reading_score,
                       a.grammar_score::float AS grammar_score,
                       a.vocabulary_score::float AS vocabulary_score,
                       a.total_score_100::float AS total_score_100,
                       a.cefr_level,
                       a.elapsed_seconds,
                       a.completed_at,
                       a.issued_credential_id::text AS issued_credential_id,
                       ivc.verification_code
                FROM cefr_test_attempts a
                JOIN cefr_language_tests t ON t.id = a.test_id
                JOIN users u ON u.id = a.user_id
                LEFT JOIN issued_verifiable_credentials ivc ON ivc.id = a.issued_credential_id
                WHERE a.status = 'COMPLETED' {filter_sql}
                ORDER BY a.completed_at DESC NULLS LAST, a.updated_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "distribution": [dist_map[lvl] for lvl in ("A1", "A2", "B1", "B2", "C1", "C2")],
        "total_completed": sum(d["count"] for d in dist_map.values()),
        "recent_attempts": [dict(r) for r in recent_rows],
    }


@cefr_router.post("/tests/{test_id}/listening-audio", status_code=status.HTTP_201_CREATED)
async def upload_cefr_listening_audio(
    test_id: UUID,
    file: UploadFile = File(...),
    question_id: str | None = Query(default=None, description="Optional listening question ID to bind audio_file_path"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.write", "credentials.programs.write", "lms.courses.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Magic-byte validated listening clip upload (.mp3/.wav/.ogg/.m4a) stored under `/media/{tenant_slug}/cefr_audio/`."""
    test_row = await _load_test_or_404(db, test_id)
    raw = await file.read()
    orig_name, ext, mime_type = _validate_cefr_audio_magic(file.filename, file.content_type, raw)
    storage_path, stored_name, sha256 = _store_cefr_audio_file(tenant.slug, ext, raw)

    bound_question_id: str | None = None
    if question_id:
        qs = list(test_row["questions_json"])
        for q in qs:
            if q["id"] == question_id:
                q["audio_file_path"] = storage_path
                bound_question_id = question_id
                break
        if bound_question_id:
            await db.execute(
                text(
                    """
                    UPDATE cefr_language_tests
                    SET questions_json = CAST(:qs AS jsonb), updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"qs": json.dumps(qs, ensure_ascii=False), "tid": str(test_id)},
            )
            await db.commit()

    return {
        "test_id": str(test_id),
        "original_filename": orig_name,
        "stored_filename": stored_name,
        "audio_file_path": storage_path,
        "audio_stream_url": f"/api/v1/cefr/tests/{test_id}/listening-audio/{stored_name}",
        "mime_type": mime_type,
        "size_bytes": len(raw),
        "sha256": sha256,
        "bound_question_id": bound_question_id,
    }


@cefr_router.get("/tests/{test_id}/listening-audio/{filename}")
async def stream_cefr_listening_audio(
    test_id: UUID,
    filename: str,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.read", "cefr.attempts.read", "cefr.tests.write", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Authenticated HTTP 206 byte-range audio streaming confined to `/media/{tenant_slug}/cefr_audio/`."""
    test_row = await _load_test_or_404(db, test_id)
    # Verify filename belongs to a question in this test (prevents arbitrary probing across tests)
    allowed_names = {
        Path(str(q.get("audio_file_path") or "")).name
        for q in test_row["questions_json"]
        if q.get("audio_file_path")
    }
    if filename not in allowed_names:
        # Also allow tenant admins testing newly uploaded clips before saving question JSON
        is_admin = has_permission(current_user.permissions, "cefr.tests.write")
        if not is_admin:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Audio clip is not linked to this CEFR test.",
            )
    full_path, media_type = _resolve_cefr_audio_file(tenant.slug, filename)
    return _stream_file_with_range(request, full_path, media_type)


# ------------------------------------------------------------------
# 2. Learner CEFR Assessment Lifecycle (Answer Keys Stripped)
# ------------------------------------------------------------------
@cefr_router.get("/tests")
async def learner_list_cefr_tests(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.tests.read", "cefr.attempts.read", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists published language & university placement tests + learner's best CEFR badge & active/paused attempt."""
    institution = await load_institution_identity(db, tenant)
    tests_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, language_code, title_ar, title_en,
                       description_ar, description_en, duration_minutes,
                       free_retakes, is_placement_exam,
                       price_amount::float AS price_amount, currency_code,
                       questions_json, is_published, created_at
                FROM cefr_language_tests
                WHERE is_published = TRUE
                ORDER BY is_placement_exam DESC, created_at DESC
                """
            )
        )
    ).mappings().all()

    attempt_rows = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.test_id::text AS test_id, a.status,
                       a.listening_score::float AS listening_score,
                       a.reading_score::float AS reading_score,
                       a.grammar_score::float AS grammar_score,
                       a.vocabulary_score::float AS vocabulary_score,
                       a.total_score_100::float AS total_score_100,
                       a.cefr_level, a.elapsed_seconds,
                       a.answers_state_json,
                       a.issued_credential_id::text AS issued_credential_id,
                       a.started_at, a.completed_at, a.updated_at
                FROM cefr_test_attempts a
                WHERE a.user_id = CAST(:uid AS uuid)
                ORDER BY a.updated_at DESC
                """
            ),
            {"uid": str(current_user.user_id)},
        )
    ).mappings().all()

    cred_ids = [r["issued_credential_id"] for r in attempt_rows if r.get("issued_credential_id")]
    creds_by_id: dict[str, dict[str, Any]] = {}
    if cred_ids:
        c_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE id = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"ids": cred_ids},
            )
        ).mappings().all()
        for cr in c_rows:
            creds_by_id[cr["id"]] = enrich_credential_payload(dict(cr), tenant=tenant, institution=institution)

    attempts_by_test: dict[str, list[dict[str, Any]]] = {}
    for a in attempt_rows:
        item = dict(a)
        if isinstance(item.get("answers_state_json"), str):
            try:
                item["answers_state_json"] = json.loads(item["answers_state_json"])
            except ValueError:
                item["answers_state_json"] = {}
        item["answered_count"] = len(item.get("answers_state_json") or {})
        if item.get("issued_credential_id") and item["issued_credential_id"] in creds_by_id:
            item["credential"] = creds_by_id[item["issued_credential_id"]]
        else:
            item["credential"] = None
        attempts_by_test.setdefault(item["test_id"], []).append(item)

    result_tests: list[dict[str, Any]] = []
    for tr in tests_rows:
        t_id = tr["id"]
        qs = normalize_questions_list(tr.get("questions_json"))
        my_attempts = attempts_by_test.get(t_id, [])
        active_attempt = next((a for a in my_attempts if a["status"] in ("IN_PROGRESS", "PAUSED")), None)
        completed_attempts = [a for a in my_attempts if a["status"] == "COMPLETED"]

        best_attempt: dict[str, Any] | None = None
        for ca in completed_attempts:
            if best_attempt is None:
                best_attempt = ca
                continue
            cur_rank = CEFR_LEVEL_RANK.get(str(ca.get("cefr_level") or ""), 0)
            best_rank = CEFR_LEVEL_RANK.get(str(best_attempt.get("cefr_level") or ""), 0)
            if cur_rank > best_rank or (
                cur_rank == best_rank and float(ca.get("total_score_100") or 0) > float(best_attempt.get("total_score_100") or 0)
            ):
                best_attempt = ca

        result_tests.append(
            {
                "id": t_id,
                "code": tr["code"],
                "language_code": tr["language_code"],
                "title_ar": tr["title_ar"],
                "title_en": tr["title_en"],
                "description_ar": tr["description_ar"],
                "description_en": tr["description_en"],
                "duration_minutes": tr["duration_minutes"],
                "free_retakes": bool(tr["free_retakes"]),
                "is_placement_exam": bool(tr["is_placement_exam"]),
                "price_amount": tr["price_amount"],
                "currency_code": tr["currency_code"],
                "question_count": len(qs),
                "skill_counts": {s: sum(1 for q in qs if q["skill"] == s) for s in CEFR_SKILLS},
                "active_attempt": (
                    {
                        "id": active_attempt["id"],
                        "status": active_attempt["status"],
                        "elapsed_seconds": active_attempt["elapsed_seconds"],
                        "answered_count": active_attempt["answered_count"],
                        "started_at": active_attempt["started_at"],
                        "updated_at": active_attempt["updated_at"],
                    }
                    if active_attempt
                    else None
                ),
                "best_cefr_level": best_attempt["cefr_level"] if best_attempt else None,
                "best_score_100": best_attempt["total_score_100"] if best_attempt else None,
                "best_band": map_score_to_cefr(best_attempt["total_score_100"]) if best_attempt and best_attempt.get("total_score_100") is not None else None,
                "best_credential": best_attempt.get("credential") if best_attempt else None,
                "best_attempt": best_attempt,
                "completed_count": len(completed_attempts),
                "can_start_new": bool(active_attempt is not None or tr["free_retakes"] or len(completed_attempts) == 0),
            }
        )

    return {"tests": result_tests}


@cefr_router.post("/tests/{test_id}/start-or-resume")
async def start_or_resume_cefr_test(
    test_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.attempts.write", "cefr.tests.read", "portal.self.read", "lms.quizzes.attempt")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Resumes an IN_PROGRESS/PAUSED attempt or starts a fresh attempt (enforcing `free_retakes`).
    Answer keys are strictly stripped from returned questions.
    """
    test_row = await _load_test_or_404(db, test_id)
    if not test_row["is_published"] and not has_permission(current_user.permissions, "cefr.tests.write"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CEFR test is not published.")

    existing_active = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, test_id::text AS test_id, user_id::text AS user_id,
                       status, answers_state_json, elapsed_seconds, started_at, updated_at
                FROM cefr_test_attempts
                WHERE test_id = CAST(:tid AS uuid)
                  AND user_id = CAST(:uid AS uuid)
                  AND status IN ('IN_PROGRESS', 'PAUSED')
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ),
            {"tid": str(test_id), "uid": str(current_user.user_id)},
        )
    ).mappings().first()

    resumed = False
    if existing_active:
        resumed = True
        attempt = dict(existing_active)
        if attempt["status"] == "PAUSED":
            await db.execute(
                text(
                    """
                    UPDATE cefr_test_attempts
                    SET status = 'IN_PROGRESS', updated_at = NOW()
                    WHERE id = CAST(:aid AS uuid)
                    """
                ),
                {"aid": attempt["id"]},
            )
            await db.commit()
            attempt["status"] = "IN_PROGRESS"
    else:
        if not test_row["free_retakes"]:
            prior_completed = (
                await db.execute(
                    text(
                        """
                        SELECT 1 FROM cefr_test_attempts
                        WHERE test_id = CAST(:tid AS uuid)
                          AND user_id = CAST(:uid AS uuid)
                          AND status = 'COMPLETED'
                        LIMIT 1
                        """
                    ),
                    {"tid": str(test_id), "uid": str(current_user.user_id)},
                )
            ).scalar_one_or_none()
            if prior_completed:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Retakes are disabled for this CEFR assessment.",
                )

        new_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO cefr_test_attempts (test_id, user_id, status, answers_state_json, elapsed_seconds)
                    VALUES (CAST(:tid AS uuid), CAST(:uid AS uuid), 'IN_PROGRESS', '{}'::jsonb, 0)
                    RETURNING id::text AS id, test_id::text AS test_id, user_id::text AS user_id,
                              status, answers_state_json, elapsed_seconds, started_at, updated_at
                    """
                ),
                {"tid": str(test_id), "uid": str(current_user.user_id)},
            )
        ).mappings().one()
        await db.commit()
        attempt = dict(new_row)

    if isinstance(attempt.get("answers_state_json"), str):
        try:
            attempt["answers_state_json"] = json.loads(attempt["answers_state_json"])
        except ValueError:
            attempt["answers_state_json"] = {}

    stripped_questions = strip_answer_keys_for_learner(test_row["questions_json"], test_id=str(test_id))
    return {
        "resumed": resumed,
        "attempt": attempt,
        "test": {
            "id": test_row["id"],
            "code": test_row["code"],
            "language_code": test_row["language_code"],
            "title_ar": test_row["title_ar"],
            "title_en": test_row["title_en"],
            "description_ar": test_row["description_ar"],
            "description_en": test_row["description_en"],
            "duration_minutes": test_row["duration_minutes"],
            "free_retakes": test_row["free_retakes"],
            "is_placement_exam": test_row["is_placement_exam"],
            "questions": stripped_questions,
        },
    }


@cefr_router.put("/attempts/{attempt_id}/save-progress")
async def save_cefr_attempt_progress(
    attempt_id: UUID,
    payload: CefrAttemptSaveProgressIn,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.attempts.write", "cefr.tests.read", "portal.self.read", "lms.quizzes.attempt")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Saves `answers_state_json`, `elapsed_seconds`, and optional `status = 'PAUSED'` for pause & exact resume."""
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, user_id::text AS user_id, status
                FROM cefr_test_attempts
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": str(attempt_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CEFR attempt not found.")
    if row["user_id"] != str(current_user.user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify another learner's attempt.")
    if row["status"] == "COMPLETED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Completed attempt cannot be modified.")

    next_status = payload.status or row["status"]
    updated = (
        await db.execute(
            text(
                """
                UPDATE cefr_test_attempts
                SET answers_state_json = CAST(:ans AS jsonb),
                    elapsed_seconds = :elapsed,
                    status = :st,
                    updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, test_id::text AS test_id, status,
                          answers_state_json, elapsed_seconds, started_at, updated_at
                """
            ),
            {
                "aid": str(attempt_id),
                "ans": json.dumps(payload.answers_state_json or {}, ensure_ascii=False),
                "elapsed": payload.elapsed_seconds,
                "st": next_status,
            },
        )
    ).mappings().one()
    await db.commit()
    out = dict(updated)
    if isinstance(out.get("answers_state_json"), str):
        out["answers_state_json"] = json.loads(out["answers_state_json"])
    return {"attempt": out}


@cefr_router.post("/attempts/{attempt_id}/submit")
async def submit_cefr_attempt(
    attempt_id: UUID,
    payload: CefrAttemptSubmitIn | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("cefr.attempts.write", "cefr.tests.read", "portal.self.read", "lms.quizzes.attempt")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Grades all 4 skills, computes CEFR A1-C2 level, and automatically issues `CEFR_LANGUAGE_CERT`."""
    att = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, test_id::text AS test_id, user_id::text AS user_id,
                       status, answers_state_json, elapsed_seconds,
                       listening_score::float AS listening_score,
                       reading_score::float AS reading_score,
                       grammar_score::float AS grammar_score,
                       vocabulary_score::float AS vocabulary_score,
                       total_score_100::float AS total_score_100,
                       cefr_level, issued_credential_id::text AS issued_credential_id,
                       completed_at
                FROM cefr_test_attempts
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": str(attempt_id)},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CEFR attempt not found.")
    if att["user_id"] != str(current_user.user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot submit another learner's attempt.")

    test_row = await _load_test_or_404(db, UUID(att["test_id"]))

    if att["status"] == "COMPLETED":
        # Idempotent replay
        cred_payload = None
        if att.get("issued_credential_id"):
            institution = await load_institution_identity(db, tenant)
            cr = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, verification_code, credential_kind,
                               user_id::text AS user_id, holder_full_name, holder_email,
                               title_ar, title_en,
                               lms_course_id::text AS lms_course_id,
                               program_id::text AS program_id,
                               paired_credential_id::text AS paired_credential_id,
                               score_percent::float AS score_percent,
                               total_hours::float AS total_hours,
                               cefr_level, course_breakdown_json,
                               signature_sha256, issued_at, revoked_at, revoke_reason
                        FROM issued_verifiable_credentials
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": att["issued_credential_id"]},
                )
            ).mappings().first()
            if cr:
                cred_payload = enrich_credential_payload(dict(cr), tenant=tenant, institution=institution)
        return {
            "attempt": dict(att),
            "cefr_band": map_score_to_cefr(att["total_score_100"] or 0.0),
            "credential": cred_payload,
            "already_completed": True,
        }

    saved_answers = att.get("answers_state_json") or {}
    if isinstance(saved_answers, str):
        try:
            saved_answers = json.loads(saved_answers)
        except ValueError:
            saved_answers = {}
    final_answers = (
        payload.answers_state_json
        if (payload is not None and payload.answers_state_json is not None)
        else saved_answers
    )
    final_elapsed = (
        payload.elapsed_seconds
        if (payload is not None and payload.elapsed_seconds is not None)
        else int(att.get("elapsed_seconds") or 0)
    )

    grading = grade_cefr_attempt(test_row["questions_json"], final_answers)
    credential = await issue_or_upgrade_cefr_credential(
        db,
        None,
        tenant,
        user_id=str(current_user.user_id),
        test_row=test_row,
        grading=grading,
    )

    completed_at = datetime.now(timezone.utc)
    updated = (
        await db.execute(
            text(
                """
                UPDATE cefr_test_attempts
                SET status = 'COMPLETED',
                    answers_state_json = CAST(:ans AS jsonb),
                    elapsed_seconds = :elapsed,
                    listening_score = CAST(:l_sc AS numeric),
                    reading_score = CAST(:r_sc AS numeric),
                    grammar_score = CAST(:g_sc AS numeric),
                    vocabulary_score = CAST(:v_sc AS numeric),
                    total_score_100 = CAST(:tot AS numeric),
                    cefr_level = :lvl,
                    issued_credential_id = CAST(:cred_id AS uuid),
                    completed_at = :comp_at,
                    updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, test_id::text AS test_id, user_id::text AS user_id,
                          status,
                          listening_score::float AS listening_score,
                          reading_score::float AS reading_score,
                          grammar_score::float AS grammar_score,
                          vocabulary_score::float AS vocabulary_score,
                          total_score_100::float AS total_score_100,
                          cefr_level, elapsed_seconds,
                          issued_credential_id::text AS issued_credential_id,
                          started_at, completed_at, updated_at
                """
            ),
            {
                "aid": str(attempt_id),
                "ans": json.dumps(final_answers, ensure_ascii=False),
                "elapsed": final_elapsed,
                "l_sc": grading["listening_score"],
                "r_sc": grading["reading_score"],
                "g_sc": grading["grammar_score"],
                "v_sc": grading["vocabulary_score"],
                "tot": grading["total_score_100"],
                "lvl": grading["cefr_level"],
                "cred_id": credential["id"],
                "comp_at": completed_at,
            },
        )
    ).mappings().one()
    await db.commit()

    return {
        "attempt": dict(updated),
        "grading": grading,
        "cefr_band": grading["cefr_band"],
        "credential": credential,
        "already_completed": False,
    }
