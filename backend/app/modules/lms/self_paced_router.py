"""Higher-Ed & Academy Upgrade Phase U2: Self-Paced Chapter + Audio Player, Cloud Auto-Save Resume & Mastery Quiz Router.

Mounted cleanly under `/api/v1/lms` via `lms_router.include_router(self_paced_router)`.
Enforces strict tenant isolation, RBAC, campus ABAC, magic-byte audio validation,
and authenticated HTTP 206 Partial Content byte-range streaming.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
)
import app.core.tenancy as tenancy_mod
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.ai.providers import AIRequest, DualEngineAIRouter, TenantAIPolicyConfig
from app.modules.credentials.service import issue_course_and_evaluate_stackable_programs

self_paced_router = APIRouter(tags=["LMS Self-Paced Chapters, Audio & Mastery"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()
MAX_AUDIO_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_BLOCKED_ACTIVE_EXTS = frozenset(
    {
        ".php", ".phtml", ".exe", ".dll", ".bat", ".cmd", ".sh", ".bash", ".ps1",
        ".js", ".mjs", ".cjs", ".html", ".htm", ".svg", ".xml", ".jsp", ".asp",
        ".aspx", ".cgi", ".pl", ".py", ".rb", ".jar", ".msi", ".scr", ".com",
    }
)
_DISALLOWED_UPLOAD_MIMES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "application/javascript",
        "text/javascript",
        "application/x-javascript",
        "application/x-httpd-php",
        "application/x-sh",
        "application/x-msdownload",
    }
)
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]")
_AUDIO_MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
}


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class SelfPacedChapterCreate(BaseModel):
    chapter_order: int | None = Field(default=None, ge=1)
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    estimated_minutes: int = Field(default=15, ge=1, le=600)
    summary_ar: str | None = None
    summary_en: str | None = None
    process_steps_json: list[str] = Field(default_factory=list, max_length=16)
    is_published: bool = True


class SelfPacedChapterUpdate(BaseModel):
    chapter_order: int | None = Field(default=None, ge=1)
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    estimated_minutes: int | None = Field(default=None, ge=1, le=600)
    summary_ar: str | None = None
    summary_en: str | None = None
    process_steps_json: list[str] | None = Field(default=None, max_length=16)
    is_published: bool | None = None


class SelfPacedTopicCreate(BaseModel):
    topic_order: int | None = Field(default=None, ge=1)
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    body_markdown_ar: str = Field(default="")
    body_markdown_en: str = Field(default="")
    real_world_case_json: dict[str, Any] = Field(default_factory=dict)


class SelfPacedTopicUpdate(BaseModel):
    topic_order: int | None = Field(default=None, ge=1)
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    body_markdown_ar: str | None = None
    body_markdown_en: str | None = None
    real_world_case_json: dict[str, Any] | None = None


class ReorderItemsPayload(BaseModel):
    ordered_ids: list[UUID] = Field(..., min_length=1, max_length=200)


class AiGenerateChaptersPayload(BaseModel):
    chapter_count: int = Field(default=3, ge=1, le=8)
    topics_per_chapter: int = Field(default=2, ge=1, le=5)
    focus_prompt: str | None = Field(default=None, max_length=1500)
    persist: bool = False


class PlayerStateUpsertPayload(BaseModel):
    last_chapter_id: UUID | None = None
    last_topic_id: UUID | None = None
    completed_topic_ids: list[UUID] | None = None
    completed_topic_ids_json: list[UUID] | None = None
    audio_position_seconds: int = Field(default=0, ge=0, le=86400)
    scroll_percent: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("100"))


class MasteryQuizOptionIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=16)
    label_ar: str = Field(..., min_length=1, max_length=600)
    label_en: str = Field(..., min_length=1, max_length=600)


class MasteryQuizQuestionIn(BaseModel):
    question_type: Literal["MCQ", "TRUE_FALSE"] = "MCQ"
    prompt_ar: str = Field(..., min_length=2, max_length=2000)
    prompt_en: str = Field(..., min_length=2, max_length=2000)
    options: list[MasteryQuizOptionIn] = Field(..., min_length=2, max_length=8)
    correct_key: str = Field(..., min_length=1, max_length=16)
    marks: Decimal = Field(default=Decimal("20.00"), gt=Decimal("0"), le=Decimal("1000"))
    explanation_ar: str | None = None
    explanation_en: str | None = None


class MasteryQuizConfigurePayload(BaseModel):
    exam_template_id: UUID | None = None
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    instructions_ar: str | None = None
    instructions_en: str | None = None
    mastery_pass_percent: Decimal = Field(default=Decimal("70.00"), ge=Decimal("0"), le=Decimal("100"))
    self_paced_retakes_unlimited: bool = True
    max_attempts: int = Field(default=3, ge=1, le=50)
    duration_minutes: int = Field(default=30, ge=5, le=360)
    questions: list[MasteryQuizQuestionIn] | None = None


class MasteryQuizSubmitPayload(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


# ------------------------------------------------------------------
# Security, Media & Course Helpers
# ------------------------------------------------------------------
def _safe_tenant_slug(slug: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("", (slug or "").strip().lower())
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid tenant slug.")
    return cleaned


def _is_student_or_parent_only(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"STUDENT", "PARENT"})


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


def _validate_audio_magic(
    filename: str | None,
    content_type: str | None,
    raw: bytes,
) -> tuple[str, str, str]:
    """Validates audio filename, size, MIME, and strict binary magic bytes for .mp3/.m4a/.ogg/.wav."""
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
            detail="Only MP3 (.mp3), M4A (.m4a), OGG (.ogg), and WAV (.wav) audio files are permitted.",
        )

    claimed_mime = (content_type or "").split(";")[0].strip().lower()
    if claimed_mime in _DISALLOWED_UPLOAD_MIMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Disallowed audio MIME type.")

    if len(raw) < 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Audio file is empty or truncated.")
    if len(raw) > MAX_AUDIO_UPLOAD_BYTES:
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

    # .mp3: ID3v2 tag header OR valid MPEG audio frame sync (0xFF followed by 111xxxxx with valid version/layer)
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


def _store_audio_file(tenant_slug: str, ext: str, raw: bytes) -> tuple[str, str]:
    safe_slug = _safe_tenant_slug(tenant_slug)
    root = MEDIA_ROOT.resolve()
    base_dir = (root / safe_slug / "lms_audio").resolve()
    if not base_dir.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media directory.")
    base_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{ext}"
    dest = (base_dir / stored_name).resolve()
    if not dest.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path escape detected.")
    dest.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    return f"/media/{safe_slug}/lms_audio/{stored_name}", checksum


def _resolve_audio_file(storage_path: str | None, tenant_slug: str) -> Path:
    if not storage_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audio file not configured.")
    safe_slug = _safe_tenant_slug(tenant_slug)
    prefix = f"/media/{safe_slug}/lms_audio/"
    if not storage_path.startswith(prefix) or ".." in storage_path or "\\" in storage_path:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant audio access forbidden.")
    rel = storage_path[len("/media/"):]
    root = MEDIA_ROOT.resolve()
    tenant_audio_root = (root / safe_slug / "lms_audio").resolve()
    full_path = (root / rel).resolve()
    if not full_path.is_relative_to(tenant_audio_root) or not full_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audio file not found on storage.")
    return full_path


def _stream_file_with_range(request: Request, file_path: Path, media_type: str) -> Response:
    """Streams an audio file with full HTTP 206 Partial Content byte-range seeking."""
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


async def _load_course_or_404(db: AsyncSession, course_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id,
                       COALESCE(c.campus_id, pg.campus_id)::text AS campus_id,
                       c.program_grade_id::text AS program_grade_id,
                       c.section_id::text AS section_id,
                       c.subject_id::text AS subject_id,
                       c.teacher_id::text AS teacher_id,
                       c.academic_year_id::text AS academic_year_id,
                       c.academic_term_id::text AS academic_term_id,
                       c.code, c.title_ar, c.title_en, c.description_ar, c.description_en,
                       c.cover_image_url, c.is_published, c.completion_rule,
                       c.delivery_mode,
                       c.estimated_hours::float AS estimated_hours,
                       c.self_paced_retakes_unlimited,
                       c.mastery_pass_percent::float AS mastery_pass_percent,
                       c.mastery_exam_template_id::text AS mastery_exam_template_id,
                       c.lifetime_access,
                       c.price_amount::float AS price_amount,
                       c.currency_code,
                       sc.name_ar AS subject_name_ar,
                       sc.name_en AS subject_name_en,
                       pg.name_ar AS program_name_ar,
                       pg.name_en AS program_name_en,
                       u.full_name_ar AS teacher_name_ar,
                       u.full_name_en AS teacher_name_en
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN users u ON u.id = c.teacher_id
                WHERE c.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": course_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    return dict(row)


def _assert_course_access(user: AuthenticatedUser, course: dict[str, Any], *, require_published_for_learners: bool = True) -> None:
    if _is_student_or_parent_only(user):
        if require_published_for_learners and not course["is_published"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course is not published.")
        return
    if course.get("campus_id"):
        assert_campus_access(user, course["campus_id"])


def _enrich_topic_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    tid = out["id"]
    out["has_audio_ar"] = bool(out.get("audio_file_path_ar"))
    out["has_audio_en"] = bool(out.get("audio_file_path_en"))
    out["audio_stream_url_ar"] = f"/api/v1/lms/topics/{tid}/audio/stream?lang=ar" if out["has_audio_ar"] else None
    out["audio_stream_url_en"] = f"/api/v1/lms/topics/{tid}/audio/stream?lang=en" if out["has_audio_en"] else None
    return out


def _enrich_chapter_row(row: dict[str, Any], topics: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = dict(row)
    cid = out["id"]
    out["has_audio_ar"] = bool(out.get("audio_file_path_ar"))
    out["has_audio_en"] = bool(out.get("audio_file_path_en"))
    out["audio_stream_url_ar"] = f"/api/v1/lms/chapters/{cid}/audio/stream?lang=ar" if out["has_audio_ar"] else None
    out["audio_stream_url_en"] = f"/api/v1/lms/chapters/{cid}/audio/stream?lang=en" if out["has_audio_en"] else None
    if topics is not None:
        out["topics"] = topics
    return out


def _extract_correct_key(correct_json: Any) -> str:
    if isinstance(correct_json, dict):
        for k in ("key", "correct_key", "option", "answer", "value"):
            if k in correct_json and correct_json[k] is not None:
                return str(correct_json[k]).strip().upper()
    if isinstance(correct_json, str):
        return correct_json.strip().upper()
    return ""


def _build_deterministic_outline(
    course: dict[str, Any],
    chapter_count: int,
    topics_per_chapter: int,
    focus_prompt: str | None,
) -> list[dict[str, Any]]:
    """Deterministic bilingual chapter/topic outline generator when external LLM keys are not active."""
    title_ar = course.get("title_ar") or "المقرر الدراسي"
    title_en = course.get("title_en") or "Course Curriculum"
    focus_note_ar = f" مع تركيز عملي على: {focus_prompt.strip()}" if focus_prompt and focus_prompt.strip() else ""
    focus_note_en = f" with applied focus on: {focus_prompt.strip()}" if focus_prompt and focus_prompt.strip() else ""

    stage_templates = [
        {
            "ar": "المفاهيم التأسيسية والإطار المنهجي",
            "en": "Foundational Concepts & Strategic Framework",
            "steps": ["تشخيص / Diagnose", "تخطيط / Plan", "تنظيم / Align", "تقييم / Evaluate"],
            "minutes": 18,
        },
        {
            "ar": "التحليل التطبيقي وأدوات اتخاذ القرار",
            "en": "Applied Analysis & Decision-Making Tools",
            "steps": ["جمع البيانات / Gather", "تحليل / Analyze", "مقارنة البدائل / Compare", "قرار / Decide"],
            "minutes": 22,
        },
        {
            "ar": "التنفيذ الميداني وقياس الأثر والجودة",
            "en": "Execution, Quality Assurance & Impact Measurement",
            "steps": ["تنفيذ / Execute", "متابعة / Monitor", "تحسين / Refine", "استدامة / Sustain"],
            "minutes": 20,
        },
        {
            "ar": "الحوكمة وإدارة المخاطر والابتكار المؤسسي",
            "en": "Governance, Risk Management & Institutional Innovation",
            "steps": ["استشراف / Anticipate", "حوكمة / Govern", "تكيف / Adapt", "ابتكار / Innovate"],
            "minutes": 20,
        },
        {
            "ar": "دراسة حالة شاملة وخطة العمل التطبيقية",
            "en": "Capstone Case Study & Action Plan",
            "steps": ["مراجعة / Review", "تركيب / Synthesize", "عرض / Present", "تطبيق / Apply"],
            "minutes": 25,
        },
    ]

    chapters: list[dict[str, Any]] = []
    for c_idx in range(chapter_count):
        tpl = stage_templates[c_idx % len(stage_templates)]
        ch_num = c_idx + 1
        topics: list[dict[str, Any]] = []
        for t_idx in range(topics_per_chapter):
            tp_num = t_idx + 1
            if t_idx == 0:
                tp_title_ar = f"المحور {ch_num}.{tp_num}: الأسس والمبادئ العملية في {title_ar}"
                tp_title_en = f"Topic {ch_num}.{tp_num}: Core Principles in {title_en}"
            else:
                tp_title_ar = f"المحور {ch_num}.{tp_num}: تطبيقات متقدمة وحلول عملية ({tpl['ar']})"
                tp_title_en = f"Topic {ch_num}.{tp_num}: Applied Practice & Solutions ({tpl['en']})"

            topics.append(
                {
                    "topic_order": tp_num,
                    "title_ar": tp_title_ar,
                    "title_en": tp_title_en,
                    "body_markdown_ar": (
                        f"### نظرة مركزة\n"
                        f"يتناول هذا المحور المهارات الأساسية المرتبطة بـ **{title_ar}** ضمن مرحلة **{tpl['ar']}**{focus_note_ar}.\n\n"
                        f"- تحديد الأهداف القابلة للقياس ومؤشرات الأداء الرئيسية (KPIs).\n"
                        f"- تطبيق خطوات نموذج العمل الذهني بوضوح وانضباط مهني.\n"
                        f"- تجنب الأخطاء الشائعة في التنفيذ عبر المراجعة الدورية والتغذية الراجعة."
                    ),
                    "body_markdown_en": (
                        f"### Focused Overview\n"
                        f"This topic covers essential competencies for **{title_en}** under **{tpl['en']}**{focus_note_en}.\n\n"
                        f"- Define measurable objectives and aligned Key Performance Indicators (KPIs).\n"
                        f"- Apply the chapter mental-model process loop with structured discipline.\n"
                        f"- Mitigate common implementation pitfalls through continuous feedback reviews."
                    ),
                    "real_world_case_json": {
                        "title_ar": f"دراسة حالة تطبيقية {ch_num}.{tp_num}",
                        "title_en": f"Real-World Case {ch_num}.{tp_num}",
                        "scenario_ar": f"مؤسسة تعليمية وخدمية تعيد هيكلة إجراءات {title_ar} لرفع الكفاءة التشغيلية خلال 90 يوماً.",
                        "scenario_en": f"A regional institution redesigns its {title_en} workflows to lift operational efficiency within 90 days.",
                        "takeaway_ar": "الربط المباشر بين المؤشرات اليومية والأهداف الاستراتيجية يضاعف سرعة الإنجاز وجودة القرار.",
                        "takeaway_en": "Linking daily execution metrics directly to strategic goals accelerates alignment and decision quality.",
                    },
                }
            )

        chapters.append(
            {
                "chapter_order": ch_num,
                "title_ar": f"الفصل {ch_num}: {tpl['ar']}",
                "title_en": f"Chapter {ch_num}: {tpl['en']}",
                "estimated_minutes": tpl["minutes"],
                "summary_ar": f"فصل تعليمي ذاتي مركز يغطي {tpl['ar']} ضمن مقرر {title_ar}.",
                "summary_en": f"Focused self-paced chapter covering {tpl['en']} for {title_en}.",
                "process_steps_json": tpl["steps"],
                "is_published": True,
                "topics": topics,
            }
        )
    return chapters


# ------------------------------------------------------------------
# 1. Self-Paced Chapter CRUD & Reordering
# ------------------------------------------------------------------
@self_paced_router.get("/courses/{course_id}/chapters")
async def list_self_paced_chapters(
    course_id: UUID,
    include_unpublished: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.chapters.read", "lms.courses.read", "lms.player.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course)

    is_learner = _is_student_or_parent_only(current_user)
    pub_clause = "AND is_published = TRUE" if (is_learner or not include_unpublished) else ""

    ch_rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       chapter_order, title_ar, title_en, estimated_minutes,
                       summary_ar, summary_en, process_steps_json,
                       audio_file_path_ar, audio_file_path_en, is_published,
                       created_at, updated_at
                FROM self_paced_chapters
                WHERE lms_course_id = CAST(:cid AS uuid) {pub_clause}
                ORDER BY chapter_order ASC, created_at ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    if not ch_rows:
        return []

    ch_ids = [r["id"] for r in ch_rows]
    tp_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, chapter_id::text AS chapter_id,
                       topic_order, title_ar, title_en,
                       body_markdown_ar, body_markdown_en,
                       real_world_case_json,
                       audio_file_path_ar, audio_file_path_en,
                       created_at, updated_at
                FROM self_paced_topics
                WHERE chapter_id = ANY(CAST(:cids AS uuid[]))
                ORDER BY topic_order ASC, created_at ASC
                """
            ),
            {"cids": ch_ids},
        )
    ).mappings().all()

    topics_by_ch: dict[str, list[dict[str, Any]]] = {}
    for tp in tp_rows:
        topics_by_ch.setdefault(tp["chapter_id"], []).append(_enrich_topic_row(dict(tp)))

    return [_enrich_chapter_row(dict(ch), topics_by_ch.get(ch["id"], [])) for ch in ch_rows]


@self_paced_router.post("/courses/{course_id}/chapters", status_code=status.HTTP_201_CREATED)
async def create_self_paced_chapter(
    course_id: UUID,
    payload: SelfPacedChapterCreate,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course, require_published_for_learners=False)

    order_val = payload.chapter_order
    if order_val is None:
        max_ord = (
            await db.execute(
                text("SELECT COALESCE(MAX(chapter_order), 0) FROM self_paced_chapters WHERE lms_course_id = CAST(:cid AS uuid)"),
                {"cid": str(course_id)},
            )
        ).scalar_one()
        order_val = int(max_ord) + 1

    cleaned_steps = [s.strip() for s in payload.process_steps_json if s and s.strip()]

    row = (
        await db.execute(
            text(
                """
                INSERT INTO self_paced_chapters (
                    lms_course_id, chapter_order, title_ar, title_en,
                    estimated_minutes, summary_ar, summary_en,
                    process_steps_json, is_published
                )
                VALUES (
                    CAST(:cid AS uuid), :ord, :title_ar, :title_en,
                    :mins, :sum_ar, :sum_en,
                    CAST(:steps AS jsonb), :is_pub
                )
                RETURNING id::text AS id, lms_course_id::text AS lms_course_id,
                          chapter_order, title_ar, title_en, estimated_minutes,
                          summary_ar, summary_en, process_steps_json,
                          audio_file_path_ar, audio_file_path_en, is_published,
                          created_at, updated_at
                """
            ),
            {
                "cid": str(course_id),
                "ord": order_val,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "mins": payload.estimated_minutes,
                "sum_ar": payload.summary_ar,
                "sum_en": payload.summary_en,
                "steps": json.dumps(cleaned_steps),
                "is_pub": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    return _enrich_chapter_row(dict(row), [])


@self_paced_router.patch("/chapters/{chapter_id}")
async def update_self_paced_chapter(
    chapter_id: UUID,
    payload: SelfPacedChapterUpdate,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text AS id, lms_course_id::text AS lms_course_id FROM self_paced_chapters WHERE id = CAST(:chid AS uuid)"),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    updates = payload.model_dump(exclude_unset=True)
    steps_json = (
        json.dumps([s.strip() for s in updates["process_steps_json"] if s and s.strip()])
        if "process_steps_json" in updates and updates["process_steps_json"] is not None
        else None
    )

    row = (
        await db.execute(
            text(
                """
                UPDATE self_paced_chapters
                SET chapter_order = COALESCE(:ord, chapter_order),
                    title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    estimated_minutes = COALESCE(:mins, estimated_minutes),
                    summary_ar = CASE WHEN :sum_ar_set THEN :sum_ar ELSE summary_ar END,
                    summary_en = CASE WHEN :sum_en_set THEN :sum_en ELSE summary_en END,
                    process_steps_json = COALESCE(CAST(:steps AS jsonb), process_steps_json),
                    is_published = COALESCE(:is_pub, is_published),
                    updated_at = NOW()
                WHERE id = CAST(:chid AS uuid)
                RETURNING id::text AS id, lms_course_id::text AS lms_course_id,
                          chapter_order, title_ar, title_en, estimated_minutes,
                          summary_ar, summary_en, process_steps_json,
                          audio_file_path_ar, audio_file_path_en, is_published,
                          created_at, updated_at
                """
            ),
            {
                "chid": str(chapter_id),
                "ord": updates.get("chapter_order"),
                "title_ar": updates["title_ar"].strip() if updates.get("title_ar") else None,
                "title_en": updates["title_en"].strip() if updates.get("title_en") else None,
                "mins": updates.get("estimated_minutes"),
                "sum_ar_set": "summary_ar" in updates,
                "sum_ar": updates.get("summary_ar"),
                "sum_en_set": "summary_en" in updates,
                "sum_en": updates.get("summary_en"),
                "steps": steps_json,
                "is_pub": updates.get("is_published"),
            },
        )
    ).mappings().one()
    await db.commit()
    return _enrich_chapter_row(dict(row))


@self_paced_router.delete("/chapters/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_self_paced_chapter(
    chapter_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       audio_file_path_ar, audio_file_path_en
                FROM self_paced_chapters
                WHERE id = CAST(:chid AS uuid)
                """
            ),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    topic_audio_rows = (
        await db.execute(
            text("SELECT audio_file_path_ar, audio_file_path_en FROM self_paced_topics WHERE chapter_id = CAST(:chid AS uuid)"),
            {"chid": str(chapter_id)},
        )
    ).mappings().all()

    await db.execute(text("DELETE FROM self_paced_chapters WHERE id = CAST(:chid AS uuid)"), {"chid": str(chapter_id)})
    await db.commit()

    # Best-effort file cleanup
    paths = [existing.get("audio_file_path_ar"), existing.get("audio_file_path_en")]
    for tr in topic_audio_rows:
        paths.extend([tr.get("audio_file_path_ar"), tr.get("audio_file_path_en")])
    for p in paths:
        if p:
            try:
                _resolve_audio_file(p, tenant.slug).unlink(missing_ok=True)
            except HTTPException:
                pass


@self_paced_router.put("/courses/{course_id}/chapters/reorder")
async def reorder_self_paced_chapters(
    course_id: UUID,
    payload: ReorderItemsPayload,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course, require_published_for_learners=False)

    for idx, ch_id in enumerate(payload.ordered_ids, start=1):
        await db.execute(
            text(
                """
                UPDATE self_paced_chapters
                SET chapter_order = :ord, updated_at = NOW()
                WHERE id = CAST(:chid AS uuid) AND lms_course_id = CAST(:cid AS uuid)
                """
            ),
            {"ord": idx, "chid": str(ch_id), "cid": str(course_id)},
        )
    await db.commit()
    return {"course_id": str(course_id), "reordered_count": len(payload.ordered_ids)}


# ------------------------------------------------------------------
# 2. Self-Paced Topic CRUD & Reordering
# ------------------------------------------------------------------
@self_paced_router.get("/chapters/{chapter_id}/topics")
async def list_self_paced_topics(
    chapter_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.chapters.read", "lms.courses.read", "lms.player.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    ch = (
        await db.execute(
            text("SELECT id::text AS id, lms_course_id::text AS lms_course_id, is_published FROM self_paced_chapters WHERE id = CAST(:chid AS uuid)"),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not ch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, ch["lms_course_id"])
    _assert_course_access(current_user, course)
    if _is_student_or_parent_only(current_user) and not ch["is_published"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Chapter is not published.")

    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, chapter_id::text AS chapter_id,
                       topic_order, title_ar, title_en,
                       body_markdown_ar, body_markdown_en,
                       real_world_case_json,
                       audio_file_path_ar, audio_file_path_en,
                       created_at, updated_at
                FROM self_paced_topics
                WHERE chapter_id = CAST(:chid AS uuid)
                ORDER BY topic_order ASC, created_at ASC
                """
            ),
            {"chid": str(chapter_id)},
        )
    ).mappings().all()
    return [_enrich_topic_row(dict(r)) for r in rows]


@self_paced_router.post("/chapters/{chapter_id}/topics", status_code=status.HTTP_201_CREATED)
async def create_self_paced_topic(
    chapter_id: UUID,
    payload: SelfPacedTopicCreate,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    ch = (
        await db.execute(
            text("SELECT id::text AS id, lms_course_id::text AS lms_course_id FROM self_paced_chapters WHERE id = CAST(:chid AS uuid)"),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not ch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, ch["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    order_val = payload.topic_order
    if order_val is None:
        max_ord = (
            await db.execute(
                text("SELECT COALESCE(MAX(topic_order), 0) FROM self_paced_topics WHERE chapter_id = CAST(:chid AS uuid)"),
                {"chid": str(chapter_id)},
            )
        ).scalar_one()
        order_val = int(max_ord) + 1

    row = (
        await db.execute(
            text(
                """
                INSERT INTO self_paced_topics (
                    chapter_id, topic_order, title_ar, title_en,
                    body_markdown_ar, body_markdown_en, real_world_case_json
                )
                VALUES (
                    CAST(:chid AS uuid), :ord, :title_ar, :title_en,
                    :body_ar, :body_en, CAST(:case_json AS jsonb)
                )
                RETURNING id::text AS id, chapter_id::text AS chapter_id,
                          topic_order, title_ar, title_en,
                          body_markdown_ar, body_markdown_en,
                          real_world_case_json,
                          audio_file_path_ar, audio_file_path_en,
                          created_at, updated_at
                """
            ),
            {
                "chid": str(chapter_id),
                "ord": order_val,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "body_ar": payload.body_markdown_ar,
                "body_en": payload.body_markdown_en,
                "case_json": json.dumps(payload.real_world_case_json or {}),
            },
        )
    ).mappings().one()
    await db.commit()
    return _enrich_topic_row(dict(row))


@self_paced_router.patch("/topics/{topic_id}")
async def update_self_paced_topic(
    topic_id: UUID,
    payload: SelfPacedTopicUpdate,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, c.lms_course_id::text AS lms_course_id
                FROM self_paced_topics t
                JOIN self_paced_chapters c ON c.id = t.chapter_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(topic_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    updates = payload.model_dump(exclude_unset=True)
    row = (
        await db.execute(
            text(
                """
                UPDATE self_paced_topics
                SET topic_order = COALESCE(:ord, topic_order),
                    title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    body_markdown_ar = COALESCE(:body_ar, body_markdown_ar),
                    body_markdown_en = COALESCE(:body_en, body_markdown_en),
                    real_world_case_json = COALESCE(CAST(:case_json AS jsonb), real_world_case_json),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                RETURNING id::text AS id, chapter_id::text AS chapter_id,
                          topic_order, title_ar, title_en,
                          body_markdown_ar, body_markdown_en,
                          real_world_case_json,
                          audio_file_path_ar, audio_file_path_en,
                          created_at, updated_at
                """
            ),
            {
                "tid": str(topic_id),
                "ord": updates.get("topic_order"),
                "title_ar": updates["title_ar"].strip() if updates.get("title_ar") else None,
                "title_en": updates["title_en"].strip() if updates.get("title_en") else None,
                "body_ar": updates.get("body_markdown_ar"),
                "body_en": updates.get("body_markdown_en"),
                "case_json": json.dumps(updates["real_world_case_json"]) if "real_world_case_json" in updates and updates["real_world_case_json"] is not None else None,
            },
        )
    ).mappings().one()
    await db.commit()
    return _enrich_topic_row(dict(row))


@self_paced_router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_self_paced_topic(
    topic_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, c.lms_course_id::text AS lms_course_id,
                       t.audio_file_path_ar, t.audio_file_path_en
                FROM self_paced_topics t
                JOIN self_paced_chapters c ON c.id = t.chapter_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(topic_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    await db.execute(text("DELETE FROM self_paced_topics WHERE id = CAST(:tid AS uuid)"), {"tid": str(topic_id)})
    await db.commit()

    for p in (existing.get("audio_file_path_ar"), existing.get("audio_file_path_en")):
        if p:
            try:
                _resolve_audio_file(p, tenant.slug).unlink(missing_ok=True)
            except HTTPException:
                pass


@self_paced_router.put("/chapters/{chapter_id}/topics/reorder")
async def reorder_self_paced_topics(
    chapter_id: UUID,
    payload: ReorderItemsPayload,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    ch = (
        await db.execute(
            text("SELECT id::text AS id, lms_course_id::text AS lms_course_id FROM self_paced_chapters WHERE id = CAST(:chid AS uuid)"),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not ch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, ch["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    for idx, tp_id in enumerate(payload.ordered_ids, start=1):
        await db.execute(
            text(
                """
                UPDATE self_paced_topics
                SET topic_order = :ord, updated_at = NOW()
                WHERE id = CAST(:tid AS uuid) AND chapter_id = CAST(:chid AS uuid)
                """
            ),
            {"ord": idx, "tid": str(tp_id), "chid": str(chapter_id)},
        )
    await db.commit()
    return {"chapter_id": str(chapter_id), "reordered_count": len(payload.ordered_ids)}


# ------------------------------------------------------------------
# 3. Multi-Language Audio Upload (Magic-Byte Validated) & HTTP 206 Streaming
# ------------------------------------------------------------------
@self_paced_router.post("/topics/{topic_id}/audio")
async def upload_topic_audio(
    topic_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.audio.upload", "lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, c.lms_course_id::text AS lms_course_id,
                       t.audio_file_path_ar, t.audio_file_path_en
                FROM self_paced_topics t
                JOIN self_paced_chapters c ON c.id = t.chapter_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(topic_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    raw = await file.read()
    orig_name, ext, canonical_mime = _validate_audio_magic(file.filename, file.content_type, raw)
    public_path, sha256_hex = _store_audio_file(tenant.slug, ext, raw)

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    old_path = existing.get(col)

    await db.execute(
        text(f"UPDATE self_paced_topics SET {col} = :path, updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
        {"path": public_path, "tid": str(topic_id)},
    )
    await db.commit()

    if old_path and old_path != public_path:
        try:
            _resolve_audio_file(old_path, tenant.slug).unlink(missing_ok=True)
        except HTTPException:
            pass

    return {
        "topic_id": str(topic_id),
        "lang": lang,
        "original_filename": orig_name,
        "mime_type": canonical_mime,
        "size_bytes": len(raw),
        "sha256": sha256_hex,
        "audio_file_path": public_path,
        "stream_url": f"/api/v1/lms/topics/{topic_id}/audio/stream?lang={lang}",
    }


@self_paced_router.delete("/topics/{topic_id}/audio", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_topic_audio(
    topic_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.audio.upload", "lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, c.lms_course_id::text AS lms_course_id,
                       t.audio_file_path_ar, t.audio_file_path_en
                FROM self_paced_topics t
                JOIN self_paced_chapters c ON c.id = t.chapter_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(topic_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    old_path = existing.get(col)
    await db.execute(
        text(f"UPDATE self_paced_topics SET {col} = NULL, updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
        {"tid": str(topic_id)},
    )
    await db.commit()
    if old_path:
        try:
            _resolve_audio_file(old_path, tenant.slug).unlink(missing_ok=True)
        except HTTPException:
            pass


@self_paced_router.post("/chapters/{chapter_id}/audio")
async def upload_chapter_audio(
    chapter_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.audio.upload", "lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       audio_file_path_ar, audio_file_path_en
                FROM self_paced_chapters
                WHERE id = CAST(:chid AS uuid)
                """
            ),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    raw = await file.read()
    orig_name, ext, canonical_mime = _validate_audio_magic(file.filename, file.content_type, raw)
    public_path, sha256_hex = _store_audio_file(tenant.slug, ext, raw)

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    old_path = existing.get(col)

    await db.execute(
        text(f"UPDATE self_paced_chapters SET {col} = :path, updated_at = NOW() WHERE id = CAST(:chid AS uuid)"),
        {"path": public_path, "chid": str(chapter_id)},
    )
    await db.commit()

    if old_path and old_path != public_path:
        try:
            _resolve_audio_file(old_path, tenant.slug).unlink(missing_ok=True)
        except HTTPException:
            pass

    return {
        "chapter_id": str(chapter_id),
        "lang": lang,
        "original_filename": orig_name,
        "mime_type": canonical_mime,
        "size_bytes": len(raw),
        "sha256": sha256_hex,
        "audio_file_path": public_path,
        "stream_url": f"/api/v1/lms/chapters/{chapter_id}/audio/stream?lang={lang}",
    }


@self_paced_router.delete("/chapters/{chapter_id}/audio", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_chapter_audio(
    chapter_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.audio.upload", "lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       audio_file_path_ar, audio_file_path_en
                FROM self_paced_chapters
                WHERE id = CAST(:chid AS uuid)
                """
            ),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, existing["lms_course_id"])
    _assert_course_access(current_user, course, require_published_for_learners=False)

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    old_path = existing.get(col)
    await db.execute(
        text(f"UPDATE self_paced_chapters SET {col} = NULL, updated_at = NOW() WHERE id = CAST(:chid AS uuid)"),
        {"chid": str(chapter_id)},
    )
    await db.commit()
    if old_path:
        try:
            _resolve_audio_file(old_path, tenant.slug).unlink(missing_ok=True)
        except HTTPException:
            pass


@self_paced_router.get("/topics/{topic_id}/audio/stream")
async def stream_topic_audio(
    topic_id: UUID,
    request: Request,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.audio.stream", "lms.chapters.read", "lms.courses.read", "lms.player.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.audio_file_path_ar, t.audio_file_path_en,
                       c.lms_course_id::text AS lms_course_id, c.is_published AS chapter_published
                FROM self_paced_topics t
                JOIN self_paced_chapters c ON c.id = t.chapter_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": str(topic_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    course = await _load_course_or_404(db, row["lms_course_id"])
    _assert_course_access(current_user, course)
    if _is_student_or_parent_only(current_user) and not row["chapter_published"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Chapter is not published.")

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    fp = _resolve_audio_file(row.get(col), tenant.slug)
    media_type = _AUDIO_MIME_BY_EXT.get(fp.suffix.lower(), "application/octet-stream")
    return _stream_file_with_range(request, fp, media_type)


@self_paced_router.get("/chapters/{chapter_id}/audio/stream")
async def stream_chapter_audio(
    chapter_id: UUID,
    request: Request,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.audio.stream", "lms.chapters.read", "lms.courses.read", "lms.player.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       is_published, audio_file_path_ar, audio_file_path_en
                FROM self_paced_chapters
                WHERE id = CAST(:chid AS uuid)
                """
            ),
            {"chid": str(chapter_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    course = await _load_course_or_404(db, row["lms_course_id"])
    _assert_course_access(current_user, course)
    if _is_student_or_parent_only(current_user) and not row["is_published"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Chapter is not published.")

    col = "audio_file_path_ar" if lang == "ar" else "audio_file_path_en"
    fp = _resolve_audio_file(row.get(col), tenant.slug)
    media_type = _AUDIO_MIME_BY_EXT.get(fp.suffix.lower(), "application/octet-stream")
    return _stream_file_with_range(request, fp, media_type)


# ------------------------------------------------------------------
# 4. AI Chapter & Topic Draft Helper (Dual-Engine + Deterministic Fallback)
# ------------------------------------------------------------------
@self_paced_router.post("/courses/{course_id}/ai-generate-chapters")
async def ai_generate_self_paced_chapters(
    course_id: UUID,
    payload: AiGenerateChaptersPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.chapters.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course, require_published_for_learners=False)

    provider_used = "DETERMINISTIC_TEMPLATE"
    generated_chapters: list[dict[str, Any]] | None = None

    has_llm = bool(
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
        or os.getenv("OLLAMA_BASE_URL", "").strip()
    )
    if has_llm:
        try:
            router = DualEngineAIRouter()
            policy = TenantAIPolicyConfig(
                tenant_id=tenant.tenant_id,
                institution_sector=tenant.institution_sector or "PRIVATE",
                edge_mode=(tenant.deployment_mode or "CLOUD").upper() == "EDGE",
                request_timeout_ms=12_000,
            )
            prompt = (
                f"Generate a structured bilingual (Arabic and English) self-paced micro-learning course outline "
                f"for course '{course['title_en']}' / '{course['title_ar']}' "
                f"({course.get('description_en') or ''}). "
                f"Return strict JSON: {{\"chapters\": [{{\"chapter_order\": 1, \"title_ar\": \"...\", \"title_en\": \"...\", "
                f"\"estimated_minutes\": 15, \"summary_ar\": \"...\", \"summary_en\": \"...\", "
                f"\"process_steps_json\": [\"Step 1\", \"Step 2\", \"Step 3\", \"Step 4\"], "
                f"\"topics\": [{{\"topic_order\": 1, \"title_ar\": \"...\", \"title_en\": \"...\", "
                f"\"body_markdown_ar\": \"...\", \"body_markdown_en\": \"...\", "
                f"\"real_world_case_json\": {{\"title_ar\": \"...\", \"title_en\": \"...\", \"scenario_ar\": \"...\", \"scenario_en\": \"...\", \"takeaway_ar\": \"...\", \"takeaway_en\": \"...\"}}}}]}}]}}. "
                f"Produce exactly {payload.chapter_count} chapters with {payload.topics_per_chapter} topics each."
            )
            if payload.focus_prompt:
                prompt += f" Focus instructions: {payload.focus_prompt.strip()}"

            res = await router.invoke(
                policy=policy,
                user_id=current_user.user_id,
                req=AIRequest(
                    prompt=prompt,
                    system_instruction="You are an academic instructional designer producing clean JSON bilingual course chapters.",
                    locale="ar",
                    response_json_schema={"type": "object"},
                    endpoint_action="lms_ai_generate_chapters",
                ),
            )
            parsed = res.structured_json
            if isinstance(parsed, dict) and isinstance(parsed.get("chapters"), list) and parsed["chapters"]:
                generated_chapters = parsed["chapters"]
                provider_used = res.provider
        except Exception:
            generated_chapters = None

    if not generated_chapters:
        generated_chapters = _build_deterministic_outline(
            course,
            payload.chapter_count,
            payload.topics_per_chapter,
            payload.focus_prompt,
        )

    persisted_ids: list[str] = []
    if payload.persist:
        max_ord = int(
            (
                await db.execute(
                    text("SELECT COALESCE(MAX(chapter_order), 0) FROM self_paced_chapters WHERE lms_course_id = CAST(:cid AS uuid)"),
                    {"cid": str(course_id)},
                )
            ).scalar_one()
        )
        for idx, ch in enumerate(generated_chapters, start=1):
            ch_row = (
                await db.execute(
                    text(
                        """
                        INSERT INTO self_paced_chapters (
                            lms_course_id, chapter_order, title_ar, title_en,
                            estimated_minutes, summary_ar, summary_en,
                            process_steps_json, is_published
                        )
                        VALUES (
                            CAST(:cid AS uuid), :ord, :title_ar, :title_en,
                            :mins, :sum_ar, :sum_en, CAST(:steps AS jsonb), TRUE
                        )
                        RETURNING id::text AS id
                        """
                    ),
                    {
                        "cid": str(course_id),
                        "ord": max_ord + idx,
                        "title_ar": str(ch.get("title_ar") or f"الفصل {max_ord + idx}")[:240],
                        "title_en": str(ch.get("title_en") or f"Chapter {max_ord + idx}")[:240],
                        "mins": max(1, int(ch.get("estimated_minutes") or 15)),
                        "sum_ar": ch.get("summary_ar"),
                        "sum_en": ch.get("summary_en"),
                        "steps": json.dumps(ch.get("process_steps_json") or []),
                    },
                )
            ).mappings().one()
            ch_id = ch_row["id"]
            persisted_ids.append(ch_id)
            for t_idx, tp in enumerate(ch.get("topics") or [], start=1):
                await db.execute(
                    text(
                        """
                        INSERT INTO self_paced_topics (
                            chapter_id, topic_order, title_ar, title_en,
                            body_markdown_ar, body_markdown_en, real_world_case_json
                        )
                        VALUES (
                            CAST(:chid AS uuid), :tord, :tar, :ten,
                            :bar, :ben, CAST(:cjson AS jsonb)
                        )
                        """
                    ),
                    {
                        "chid": ch_id,
                        "tord": t_idx,
                        "tar": str(tp.get("title_ar") or f"محور {t_idx}")[:240],
                        "ten": str(tp.get("title_en") or f"Topic {t_idx}")[:240],
                        "bar": str(tp.get("body_markdown_ar") or ""),
                        "ben": str(tp.get("body_markdown_en") or ""),
                        "cjson": json.dumps(tp.get("real_world_case_json") or {}),
                    },
                )
        await db.commit()

    return {
        "course_id": str(course_id),
        "provider": provider_used,
        "persisted": payload.persist,
        "persisted_chapter_ids": persisted_ids,
        "chapters": generated_chapters,
    }


# ------------------------------------------------------------------
# 5. Cloud Auto-Save Progress & Exact Resume Engine
# ------------------------------------------------------------------
@self_paced_router.get("/courses/{course_id}/player-state")
async def get_course_player_state(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.player.read", "lms.chapters.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns published Chapter->Topic tree, live session banner, mastery quiz metadata, and exact saved resume progress."""
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course)

    ch_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, lms_course_id::text AS lms_course_id,
                       chapter_order, title_ar, title_en, estimated_minutes,
                       summary_ar, summary_en, process_steps_json,
                       audio_file_path_ar, audio_file_path_en, is_published,
                       created_at, updated_at
                FROM self_paced_chapters
                WHERE lms_course_id = CAST(:cid AS uuid) AND is_published = TRUE
                ORDER BY chapter_order ASC, created_at ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    ch_ids = [r["id"] for r in ch_rows]
    topics_by_ch: dict[str, list[dict[str, Any]]] = {}
    total_topics = 0
    if ch_ids:
        tp_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, chapter_id::text AS chapter_id,
                           topic_order, title_ar, title_en,
                           body_markdown_ar, body_markdown_en,
                           real_world_case_json,
                           audio_file_path_ar, audio_file_path_en,
                           created_at, updated_at
                    FROM self_paced_topics
                    WHERE chapter_id = ANY(CAST(:cids AS uuid[]))
                    ORDER BY topic_order ASC, created_at ASC
                    """
                ),
                {"cids": ch_ids},
            )
        ).mappings().all()
        total_topics = len(tp_rows)
        for tp in tp_rows:
            topics_by_ch.setdefault(tp["chapter_id"], []).append(_enrich_topic_row(dict(tp)))

    chapters_tree = [_enrich_chapter_row(dict(ch), topics_by_ch.get(ch["id"], [])) for ch in ch_rows]

    # Active or upcoming Live Virtual Classroom banner for this course
    live_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, course_id::text AS course_id,
                       title_ar, title_en, provider, status,
                       COALESCE(join_url, meeting_url) AS join_url,
                       room_code, scheduled_start, scheduled_end, started_at
                FROM lms_live_sessions
                WHERE course_id = CAST(:cid AS uuid)
                  AND status IN ('LIVE', 'SCHEDULED')
                ORDER BY CASE WHEN status = 'LIVE' THEN 0 ELSE 1 END,
                         scheduled_start ASC
                LIMIT 1
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().first()
    live_session = (
        {**dict(live_row), "is_live_now": live_row["status"] == "LIVE"} if live_row else None
    )

    # Linked Mastery Final Quiz metadata
    mastery_quiz: dict[str, Any] = {
        "configured": False,
        "template_id": None,
        "title_ar": None,
        "title_en": None,
        "question_count": 0,
        "pass_percent": float(course["mastery_pass_percent"]),
        "retakes_unlimited": bool(course["self_paced_retakes_unlimited"]),
        "max_attempts": None if course["self_paced_retakes_unlimited"] else 3,
        "duration_minutes": 30,
    }
    if course.get("mastery_exam_template_id"):
        tpl = (
            await db.execute(
                text(
                    """
                    SELECT t.id::text AS id, t.title_ar, t.title_en,
                           t.instructions_ar, t.instructions_en,
                           t.duration_minutes, t.blueprint_json,
                           (SELECT COUNT(*) FROM exam_template_questions q WHERE q.template_id = t.id) AS q_count
                    FROM exam_templates t
                    WHERE t.id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": course["mastery_exam_template_id"]},
            )
        ).mappings().first()
        if tpl and int(tpl["q_count"] or 0) > 0:
            bp = tpl["blueprint_json"] if isinstance(tpl["blueprint_json"], dict) else {}
            max_att = None if course["self_paced_retakes_unlimited"] else int(bp.get("max_attempts") or 3)
            mastery_quiz = {
                "configured": True,
                "template_id": tpl["id"],
                "title_ar": tpl["title_ar"],
                "title_en": tpl["title_en"],
                "instructions_ar": tpl["instructions_ar"],
                "instructions_en": tpl["instructions_en"],
                "question_count": int(tpl["q_count"]),
                "pass_percent": float(course["mastery_pass_percent"]),
                "retakes_unlimited": bool(course["self_paced_retakes_unlimited"]),
                "max_attempts": max_att,
                "duration_minutes": int(tpl["duration_minutes"] or 30),
            }

    # Authenticated learner's exact saved progress
    prog_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, user_id::text AS user_id,
                       lms_course_id::text AS lms_course_id,
                       last_chapter_id::text AS last_chapter_id,
                       last_topic_id::text AS last_topic_id,
                       completed_topic_ids_json,
                       audio_position_seconds,
                       scroll_percent::float AS scroll_percent,
                       progress_percent::float AS progress_percent,
                       quiz_attempts_count,
                       quiz_passed,
                       best_quiz_score::float AS best_quiz_score,
                       completed_at,
                       updated_at
                FROM learner_chapter_progress
                WHERE user_id = CAST(:uid AS uuid) AND lms_course_id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id, "cid": str(course_id)},
        )
    ).mappings().first()

    if prog_row:
        completed_ids = [str(x) for x in (prog_row["completed_topic_ids_json"] or [])]
        progress = {
            **dict(prog_row),
            "completed_topic_ids": completed_ids,
        }
    else:
        progress = {
            "id": None,
            "user_id": current_user.user_id,
            "lms_course_id": str(course_id),
            "last_chapter_id": chapters_tree[0]["id"] if chapters_tree else None,
            "last_topic_id": (
                chapters_tree[0]["topics"][0]["id"]
                if chapters_tree and chapters_tree[0].get("topics")
                else None
            ),
            "completed_topic_ids": [],
            "completed_topic_ids_json": [],
            "audio_position_seconds": 0,
            "scroll_percent": 0.0,
            "progress_percent": 0.0,
            "quiz_attempts_count": 0,
            "quiz_passed": False,
            "best_quiz_score": None,
            "completed_at": None,
            "updated_at": None,
        }

    return {
        "course": course,
        "total_chapters": len(chapters_tree),
        "total_topics": total_topics,
        "chapters": chapters_tree,
        "live_session": live_session,
        "mastery_quiz": mastery_quiz,
        "progress": progress,
    }


@self_paced_router.put("/courses/{course_id}/player-state")
async def upsert_course_player_state(
    course_id: UUID,
    payload: PlayerStateUpsertPayload,
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.player.write", "lms.player.read", "lms.chapters.read", "lms.courses.read", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotently upserts exact resume coordinates and server-computed `progress_percent`."""
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course)

    # Fetch all valid published chapter & topic IDs for this course to enforce integrity
    valid_rows = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS chapter_id, t.id::text AS topic_id
                FROM self_paced_chapters c
                LEFT JOIN self_paced_topics t ON t.chapter_id = c.id
                WHERE c.lms_course_id = CAST(:cid AS uuid) AND c.is_published = TRUE
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    valid_chapter_ids = {r["chapter_id"] for r in valid_rows}
    valid_topic_ids = {r["topic_id"] for r in valid_rows if r["topic_id"]}

    last_ch = str(payload.last_chapter_id) if payload.last_chapter_id else None
    if last_ch and last_ch not in valid_chapter_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="last_chapter_id does not belong to this course.")

    last_tp = str(payload.last_topic_id) if payload.last_topic_id else None
    if last_tp and last_tp not in valid_topic_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="last_topic_id does not belong to this course.")

    incoming_completed = (
        payload.completed_topic_ids
        if payload.completed_topic_ids is not None
        else payload.completed_topic_ids_json
    )

    if incoming_completed is None:
        existing_comp = (
            await db.execute(
                text(
                    """
                    SELECT completed_topic_ids_json
                    FROM learner_chapter_progress
                    WHERE user_id = CAST(:uid AS uuid) AND lms_course_id = CAST(:cid AS uuid)
                    """
                ),
                {"uid": current_user.user_id, "cid": str(course_id)},
            )
        ).scalar_one_or_none()
        cleaned_completed = [str(tid) for tid in (existing_comp or []) if str(tid) in valid_topic_ids]
    else:
        seen: set[str] = set()
        cleaned_completed = []
        for tid in incoming_completed:
            s_tid = str(tid)
            if s_tid in valid_topic_ids and s_tid not in seen:
                seen.add(s_tid)
                cleaned_completed.append(s_tid)

    total_published_topics = len(valid_topic_ids)
    computed_pct = (
        round((len(cleaned_completed) / total_published_topics) * 100.0, 2)
        if total_published_topics > 0
        else 0.0
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO learner_chapter_progress (
                    user_id, lms_course_id, last_chapter_id, last_topic_id,
                    completed_topic_ids_json, audio_position_seconds,
                    scroll_percent, progress_percent, updated_at
                )
                VALUES (
                    CAST(:uid AS uuid), CAST(:cid AS uuid),
                    CAST(:lch AS uuid), CAST(:ltp AS uuid),
                    CAST(:comp AS jsonb), :audio_sec,
                    CAST(:scroll AS numeric), CAST(:prog AS numeric), NOW()
                )
                ON CONFLICT (user_id, lms_course_id) DO UPDATE
                SET last_chapter_id = COALESCE(EXCLUDED.last_chapter_id, learner_chapter_progress.last_chapter_id),
                    last_topic_id = COALESCE(EXCLUDED.last_topic_id, learner_chapter_progress.last_topic_id),
                    completed_topic_ids_json = EXCLUDED.completed_topic_ids_json,
                    audio_position_seconds = EXCLUDED.audio_position_seconds,
                    scroll_percent = EXCLUDED.scroll_percent,
                    progress_percent = EXCLUDED.progress_percent,
                    updated_at = NOW()
                RETURNING id::text AS id, user_id::text AS user_id,
                          lms_course_id::text AS lms_course_id,
                          last_chapter_id::text AS last_chapter_id,
                          last_topic_id::text AS last_topic_id,
                          completed_topic_ids_json,
                          audio_position_seconds,
                          scroll_percent::float AS scroll_percent,
                          progress_percent::float AS progress_percent,
                          quiz_attempts_count,
                          quiz_passed,
                          best_quiz_score::float AS best_quiz_score,
                          completed_at,
                          updated_at
                """
            ),
            {
                "uid": current_user.user_id,
                "cid": str(course_id),
                "lch": last_ch,
                "ltp": last_tp,
                "comp": json.dumps(cleaned_completed),
                "audio_sec": int(payload.audio_position_seconds),
                "scroll": float(payload.scroll_percent),
                "prog": computed_pct,
            },
        )
    ).mappings().one()
    await db.commit()

    return {
        **dict(row),
        "completed_topic_ids": [str(x) for x in (row["completed_topic_ids_json"] or [])],
        "total_published_topics": total_published_topics,
    }


# ------------------------------------------------------------------
# 6. Self-Paced Mastery Final Quiz Engine
# ------------------------------------------------------------------
@self_paced_router.post("/courses/{course_id}/mastery-quiz/configure")
async def configure_mastery_quiz(
    course_id: UUID,
    payload: MasteryQuizConfigurePayload,
    current_user: AuthenticatedUser = Depends(_require_any_perm("lms.mastery_quiz.write", "lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Links or creates/updates an `exam_templates` Mastery Quiz for the course and persists retake & pass rules."""
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course, require_published_for_learners=False)

    template_id: str | None = str(payload.exam_template_id) if payload.exam_template_id else course.get("mastery_exam_template_id")
    blueprint = {
        "self_paced_mastery": True,
        "course_id": str(course_id),
        "pass_percent": float(payload.mastery_pass_percent),
        "retakes_unlimited": bool(payload.self_paced_retakes_unlimited),
        "max_attempts": None if payload.self_paced_retakes_unlimited else int(payload.max_attempts),
    }

    if payload.exam_template_id:
        tpl_exists = (
            await db.execute(
                text("SELECT id::text FROM exam_templates WHERE id = CAST(:tid AS uuid)"),
                {"tid": str(payload.exam_template_id)},
            )
        ).scalar_one_or_none()
        if not tpl_exists:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam template not found.")
        template_id = tpl_exists
        await db.execute(
            text(
                """
                UPDATE exam_templates
                SET title_ar = COALESCE(:tar, title_ar),
                    title_en = COALESCE(:ten, title_en),
                    instructions_ar = COALESCE(:iar, instructions_ar),
                    instructions_en = COALESCE(:ien, instructions_en),
                    duration_minutes = :dur,
                    blueprint_json = CAST(:bp AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": template_id,
                "tar": payload.title_ar,
                "ten": payload.title_en,
                "iar": payload.instructions_ar,
                "ien": payload.instructions_en,
                "dur": payload.duration_minutes,
                "bp": json.dumps(blueprint),
            },
        )
    elif template_id:
        await db.execute(
            text(
                """
                UPDATE exam_templates
                SET title_ar = COALESCE(:tar, title_ar),
                    title_en = COALESCE(:ten, title_en),
                    instructions_ar = COALESCE(:iar, instructions_ar),
                    instructions_en = COALESCE(:ien, instructions_en),
                    duration_minutes = :dur,
                    blueprint_json = CAST(:bp AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": template_id,
                "tar": payload.title_ar,
                "ten": payload.title_en,
                "iar": payload.instructions_ar,
                "ien": payload.instructions_en,
                "dur": payload.duration_minutes,
                "bp": json.dumps(blueprint),
            },
        )
    else:
        tpl_code = f"MASTERY-{course['code'][:28]}-{uuid4().hex[:6].upper()}"
        title_ar = (payload.title_ar or f"الاختبار النهائي للإتقان — {course['title_ar']}")[:240]
        title_en = (payload.title_en or f"Mastery Final Quiz — {course['title_en']}")[:240]
        tpl_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO exam_templates (
                        campus_id, subject_id, grade_id, academic_year_id, academic_term_id,
                        code, title_en, title_ar, instructions_en, instructions_ar,
                        generation_mode, blueprint_json, shuffle_questions, shuffle_options,
                        duration_minutes, total_marks, proctoring_config_json, status, created_by
                    )
                    VALUES (
                        CAST(:campus_id AS uuid), CAST(:sub_id AS uuid), CAST(:gid AS uuid),
                        CAST(:ay_id AS uuid), CAST(:term_id AS uuid),
                        :code, :ten, :tar, :ien, :iar,
                        'MANUAL', CAST(:bp AS jsonb), FALSE, FALSE,
                        :dur, 0.00,
                        '{"require_fullscreen": false, "block_copy_paste": false, "max_tab_switches": 99, "webcam_interval_sec": 0, "ip_lock": false}'::jsonb,
                        'PUBLISHED', CAST(:uid AS uuid)
                    )
                    RETURNING id::text AS id
                    """
                ),
                {
                    "campus_id": course.get("campus_id"),
                    "sub_id": course["subject_id"],
                    "gid": course["program_grade_id"],
                    "ay_id": course.get("academic_year_id"),
                    "term_id": course.get("academic_term_id"),
                    "code": tpl_code,
                    "ten": title_en,
                    "tar": title_ar,
                    "ien": payload.instructions_en or "Answer all questions to earn course mastery.",
                    "iar": payload.instructions_ar or "أجب عن جميع الأسئلة لاجتياز اختبار الإتقان.",
                    "bp": json.dumps(blueprint),
                    "dur": payload.duration_minutes,
                    "uid": current_user.user_id,
                },
            )
        ).mappings().one()
        template_id = tpl_row["id"]

    q_count = 0
    total_marks = Decimal("0.00")
    if payload.questions is not None:
        await db.execute(
            text("DELETE FROM exam_template_questions WHERE template_id = CAST(:tid AS uuid)"),
            {"tid": template_id},
        )
        for idx, q in enumerate(payload.questions, start=1):
            option_keys = {o.key.strip().upper() for o in q.options}
            corr_key = q.correct_key.strip().upper()
            if corr_key not in option_keys:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Question #{idx} correct_key '{q.correct_key}' is not among its option keys.",
                )
            opts_payload = [
                {
                    "key": o.key.strip().upper(),
                    "label_ar": o.label_ar.strip(),
                    "label_en": o.label_en.strip(),
                }
                for o in q.options
            ]
            corr_payload = {
                "key": corr_key,
                "explanation_ar": q.explanation_ar or "",
                "explanation_en": q.explanation_en or "",
            }
            await db.execute(
                text(
                    """
                    INSERT INTO exam_template_questions (
                        template_id, version_code, sequence_order, marks,
                        question_type, prompt_en, prompt_ar,
                        options_json, correct_answer_json, difficulty, blooms_level
                    )
                    VALUES (
                        CAST(:tid AS uuid), 'A', :seq, CAST(:marks AS numeric),
                        :qtype, :pen, :par,
                        CAST(:opts AS jsonb), CAST(:corr AS jsonb), 'MEDIUM', 'APPLY'
                    )
                    """
                ),
                {
                    "tid": template_id,
                    "seq": idx,
                    "marks": float(q.marks),
                    "qtype": q.question_type,
                    "pen": q.prompt_en.strip(),
                    "par": q.prompt_ar.strip(),
                    "opts": json.dumps(opts_payload),
                    "corr": json.dumps(corr_payload),
                },
            )
            total_marks += q.marks
            q_count += 1

        await db.execute(
            text("UPDATE exam_templates SET total_marks = CAST(:tm AS numeric), updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
            {"tm": float(total_marks), "tid": template_id},
        )
    else:
        stats = (
            await db.execute(
                text(
                    "SELECT COUNT(*) AS cnt, COALESCE(SUM(marks), 0)::float AS tm FROM exam_template_questions WHERE template_id = CAST(:tid AS uuid)"
                ),
                {"tid": template_id},
            )
        ).mappings().one()
        q_count = int(stats["cnt"] or 0)
        total_marks = Decimal(str(stats["tm"] or 0))

    await db.execute(
        text(
            """
            UPDATE lms_courses
            SET mastery_exam_template_id = CAST(:tid AS uuid),
                mastery_pass_percent = CAST(:pass_pct AS numeric),
                self_paced_retakes_unlimited = :unlim,
                updated_at = NOW()
            WHERE id = CAST(:cid AS uuid)
            """
        ),
        {
            "tid": template_id,
            "pass_pct": float(payload.mastery_pass_percent),
            "unlim": bool(payload.self_paced_retakes_unlimited),
            "cid": str(course_id),
        },
    )
    await db.commit()

    return {
        "course_id": str(course_id),
        "template_id": template_id,
        "question_count": q_count,
        "total_marks": float(total_marks),
        "mastery_pass_percent": float(payload.mastery_pass_percent),
        "self_paced_retakes_unlimited": bool(payload.self_paced_retakes_unlimited),
        "max_attempts": None if payload.self_paced_retakes_unlimited else int(payload.max_attempts),
    }


@self_paced_router.get("/courses/{course_id}/mastery-quiz")
async def get_mastery_quiz(
    course_id: UUID,
    include_answers: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.mastery_quiz.read", "lms.mastery_quiz.take", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns the Mastery Final Quiz questions (answers stripped for learners) and learner attempt state."""
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course)

    can_see_answers = include_answers and (
        has_permission(current_user.permissions, "lms.mastery_quiz.write")
        or has_permission(current_user.permissions, "lms.courses.write")
    )

    if not course.get("mastery_exam_template_id"):
        return {
            "configured": False,
            "course_id": str(course_id),
            "template_id": None,
            "title_ar": None,
            "title_en": None,
            "pass_percent": float(course["mastery_pass_percent"]),
            "retakes_unlimited": bool(course["self_paced_retakes_unlimited"]),
            "max_attempts": None if course["self_paced_retakes_unlimited"] else 3,
            "attempts_used": 0,
            "can_attempt": False,
            "quiz_passed": False,
            "best_quiz_score": None,
            "questions": [],
        }

    tpl = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, title_ar, title_en, instructions_ar, instructions_en,
                       duration_minutes, total_marks::float AS total_marks, blueprint_json
                FROM exam_templates
                WHERE id = CAST(:tid AS uuid)
                LIMIT 1
                """
            ),
            {"tid": course["mastery_exam_template_id"]},
        )
    ).mappings().first()
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked mastery quiz template not found.")

    q_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, sequence_order, marks::float AS marks,
                       question_type, prompt_ar, prompt_en,
                       options_json, correct_answer_json
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                ORDER BY sequence_order ASC, created_at ASC
                """
            ),
            {"tid": tpl["id"]},
        )
    ).mappings().all()

    prog = (
        await db.execute(
            text(
                """
                SELECT quiz_attempts_count, quiz_passed, best_quiz_score::float AS best_quiz_score, completed_at
                FROM learner_chapter_progress
                WHERE user_id = CAST(:uid AS uuid) AND lms_course_id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id, "cid": str(course_id)},
        )
    ).mappings().first()

    bp = tpl["blueprint_json"] if isinstance(tpl["blueprint_json"], dict) else {}
    retakes_unlim = bool(course["self_paced_retakes_unlimited"])
    max_attempts = None if retakes_unlim else int(bp.get("max_attempts") or 3)
    attempts_used = int(prog["quiz_attempts_count"]) if prog else 0
    can_attempt = len(q_rows) > 0 and (retakes_unlim or (max_attempts is not None and attempts_used < max_attempts))

    questions_out: list[dict[str, Any]] = []
    for q in q_rows:
        item: dict[str, Any] = {
            "id": q["id"],
            "sequence_order": q["sequence_order"],
            "marks": q["marks"],
            "question_type": q["question_type"],
            "prompt_ar": q["prompt_ar"],
            "prompt_en": q["prompt_en"],
            "options": q["options_json"] or [],
        }
        if can_see_answers:
            corr = q["correct_answer_json"] if isinstance(q["correct_answer_json"], dict) else {}
            item["correct_key"] = _extract_correct_key(corr)
            item["explanation_ar"] = corr.get("explanation_ar") or ""
            item["explanation_en"] = corr.get("explanation_en") or ""
        questions_out.append(item)

    return {
        "configured": len(questions_out) > 0,
        "course_id": str(course_id),
        "template_id": tpl["id"],
        "title_ar": tpl["title_ar"],
        "title_en": tpl["title_en"],
        "instructions_ar": tpl["instructions_ar"],
        "instructions_en": tpl["instructions_en"],
        "duration_minutes": int(tpl["duration_minutes"] or 30),
        "total_marks": tpl["total_marks"],
        "pass_percent": float(course["mastery_pass_percent"]),
        "retakes_unlimited": retakes_unlim,
        "max_attempts": max_attempts,
        "attempts_used": attempts_used,
        "can_attempt": can_attempt,
        "quiz_passed": bool(prog["quiz_passed"]) if prog else False,
        "best_quiz_score": prog["best_quiz_score"] if prog else None,
        "completed_at": prog["completed_at"] if prog else None,
        "questions": questions_out,
    }


@self_paced_router.post("/courses/{course_id}/mastery-quiz/submit")
async def submit_mastery_quiz(
    course_id: UUID,
    payload: MasteryQuizSubmitPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("lms.mastery_quiz.take", "lms.player.write", "lms.courses.read", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Deterministically grades Mastery Final Quiz answers, enforces retake policy, and updates learner mastery state."""
    course = await _load_course_or_404(db, str(course_id))
    _assert_course_access(current_user, course)

    if not course.get("mastery_exam_template_id"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Mastery Final Quiz is configured for this course.",
        )

    tpl = (
        await db.execute(
            text("SELECT id::text AS id, blueprint_json FROM exam_templates WHERE id = CAST(:tid AS uuid)"),
            {"tid": course["mastery_exam_template_id"]},
        )
    ).mappings().first()
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mastery quiz template not found.")

    q_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, sequence_order, marks::float AS marks,
                       prompt_ar, prompt_en, correct_answer_json
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                ORDER BY sequence_order ASC, created_at ASC
                """
            ),
            {"tid": tpl["id"]},
        )
    ).mappings().all()
    if not q_rows:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mastery quiz has no questions.")

    existing_prog = (
        await db.execute(
            text(
                """
                SELECT quiz_attempts_count, quiz_passed, best_quiz_score::float AS best_quiz_score
                FROM learner_chapter_progress
                WHERE user_id = CAST(:uid AS uuid) AND lms_course_id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id, "cid": str(course_id)},
        )
    ).mappings().first()

    bp = tpl["blueprint_json"] if isinstance(tpl["blueprint_json"], dict) else {}
    retakes_unlim = bool(course["self_paced_retakes_unlimited"])
    max_attempts = None if retakes_unlim else int(bp.get("max_attempts") or 3)
    prev_attempts = int(existing_prog["quiz_attempts_count"]) if existing_prog else 0

    if not retakes_unlim and max_attempts is not None and prev_attempts >= max_attempts:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Maximum mastery quiz attempts ({max_attempts}) reached.",
        )

    total_marks = 0.0
    earned_marks = 0.0
    correct_count = 0
    feedback: list[dict[str, Any]] = []

    for q in q_rows:
        qid = q["id"]
        q_marks = float(q["marks"] or 1.0)
        total_marks += q_marks
        corr_obj = q["correct_answer_json"] if isinstance(q["correct_answer_json"], dict) else {}
        expected_key = _extract_correct_key(corr_obj)
        chosen_raw = payload.answers.get(qid, "")
        chosen_key = str(chosen_raw).strip().upper() if chosen_raw is not None else ""
        is_correct = bool(expected_key) and chosen_key == expected_key
        if is_correct:
            earned_marks += q_marks
            correct_count += 1
        feedback.append(
            {
                "question_id": qid,
                "sequence_order": q["sequence_order"],
                "chosen_key": chosen_key or None,
                "correct_key": expected_key,
                "is_correct": is_correct,
                "marks_awarded": q_marks if is_correct else 0.0,
                "max_marks": q_marks,
                "explanation_ar": corr_obj.get("explanation_ar") or "",
                "explanation_en": corr_obj.get("explanation_en") or "",
            }
        )

    score_percent = round((earned_marks / total_marks) * 100.0, 2) if total_marks > 0 else 0.0
    pass_percent = float(course["mastery_pass_percent"])
    passed_this_attempt = score_percent >= pass_percent

    updated = (
        await db.execute(
            text(
                """
                INSERT INTO learner_chapter_progress (
                    user_id, lms_course_id, quiz_attempts_count,
                    quiz_passed, best_quiz_score, completed_at, updated_at
                )
                VALUES (
                    CAST(:uid AS uuid), CAST(:cid AS uuid), 1,
                    :passed, CAST(:score AS numeric),
                    CASE WHEN :passed THEN NOW() ELSE NULL END,
                    NOW()
                )
                ON CONFLICT (user_id, lms_course_id) DO UPDATE
                SET quiz_attempts_count = learner_chapter_progress.quiz_attempts_count + 1,
                    best_quiz_score = GREATEST(
                        COALESCE(learner_chapter_progress.best_quiz_score, 0),
                        EXCLUDED.best_quiz_score
                    ),
                    quiz_passed = learner_chapter_progress.quiz_passed OR EXCLUDED.quiz_passed,
                    completed_at = CASE
                        WHEN EXCLUDED.quiz_passed THEN COALESCE(learner_chapter_progress.completed_at, NOW())
                        ELSE learner_chapter_progress.completed_at
                    END,
                    updated_at = NOW()
                RETURNING quiz_attempts_count, quiz_passed,
                          best_quiz_score::float AS best_quiz_score,
                          completed_at, updated_at
                """
            ),
            {
                "uid": current_user.user_id,
                "cid": str(course_id),
                "passed": passed_this_attempt,
                "score": score_percent,
            },
        )
    ).mappings().one()
    await db.commit()

    # Phase U3: Automatically issue Course Certificate & evaluate retroactive Stackable Programs when quiz_passed is True
    credential_issuance: dict[str, Any] = {
        "course_credential": None,
        "newly_issued": [],
        "unlocked_programs": [],
    }
    if bool(updated["quiz_passed"]):
        async with tenancy_mod.ControlSessionLocal() as ctrl_db:
            credential_issuance = await issue_course_and_evaluate_stackable_programs(
                db, ctrl_db, tenant, current_user.user_id, str(course_id)
            )
            await db.commit()
            await ctrl_db.commit()

    new_attempts = int(updated["quiz_attempts_count"])
    can_retake = retakes_unlim or (max_attempts is not None and new_attempts < max_attempts)

    return {
        "course_id": str(course_id),
        "attempt_number": new_attempts,
        "score_percent": score_percent,
        "pass_percent": pass_percent,
        "passed": passed_this_attempt,
        "correct_count": correct_count,
        "total_questions": len(q_rows),
        "earned_marks": round(earned_marks, 2),
        "total_marks": round(total_marks, 2),
        "quiz_attempts_count": new_attempts,
        "quiz_passed": bool(updated["quiz_passed"]),
        "best_quiz_score": updated["best_quiz_score"],
        "completed_at": updated["completed_at"],
        "retakes_unlimited": retakes_unlim,
        "max_attempts": max_attempts,
        "can_retake": can_retake,
        "question_feedback": feedback,
        "course_credential": credential_issuance["course_credential"],
        "newly_issued_credentials": credential_issuance["newly_issued"],
        "unlocked_programs": credential_issuance["unlocked_programs"],
    }
