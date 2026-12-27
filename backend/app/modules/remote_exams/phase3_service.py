"""Education Upgrade Phase 3 Domain Services for Online Exams, AI Multi-Exam Generation,
Live Proctoring Risk Scoring, Objective Auto-Grading, and Branded Exam Paper PDFs.

Strict invariants:
  - Server-authoritative scoring: NEVER trust client-submitted scores.
  - Strict tenant confinement for proctoring snapshots (`/media/{tenant_slug}/proctoring/`)
    and exam file answers (`/media/{tenant_slug}/exam_answers/`).
  - Uses existing `app.modules.ai.providers.DualEngineAIRouter` with strict JSON validation
    and graceful Question Bank + Structured Blueprint fallback when no LLM key is configured.
  - Uses existing `app.modules.documents.pdf_engine.render_branded_pdf` for printable
    Tenant-Branded Student Exam Papers and Teacher Answer Keys + Rubrics.
"""
from __future__ import annotations

import base64
import hashlib
import html
import os
import re
import shutil
import subprocess
import uuid
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.ai.providers import (
    AIRequest,
    DualEngineAIRouter,
    TenantAIPolicyConfig,
)
from app.modules.documents.pdf_engine import RenderedBrandedPDF, render_branded_pdf

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

QUESTION_TYPES: frozenset[str] = frozenset(
    {
        "MCQ",
        "MULTI_SELECT",
        "TRUE_FALSE",
        "SHORT_ANSWER",
        "ESSAY",
        "MATCHING",
        "FILL_BLANK",
        "FILE_UPLOAD",
    }
)
OBJECTIVE_QUESTION_TYPES: frozenset[str] = frozenset(
    {"MCQ", "MULTI_SELECT", "TRUE_FALSE", "MATCHING", "FILL_BLANK"}
)
SUBJECTIVE_QUESTION_TYPES: frozenset[str] = frozenset(
    {"SHORT_ANSWER", "ESSAY", "FILE_UPLOAD"}
)
DIFFICULTY_LEVELS: frozenset[str] = frozenset({"EASY", "MEDIUM", "HARD"})
BLOOMS_LEVELS: frozenset[str] = frozenset(
    {"REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"}
)
PROCTOR_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "TAB_SWITCH",
        "FULLSCREEN_EXIT",
        "COPY_ATTEMPT",
        "WEBCAM_SNAPSHOT",
        "MULTIPLE_FACES",
        "PROCTOR_WARNING",
    }
)

# Risk delta & default severity per proctor event type
PROCTOR_EVENT_RISK_MAP: dict[str, tuple[int, str]] = {
    "TAB_SWITCH": (15, "MEDIUM"),
    "FULLSCREEN_EXIT": (20, "HIGH"),
    "COPY_ATTEMPT": (25, "HIGH"),
    "WEBCAM_SNAPSHOT": (0, "LOW"),
    "MULTIPLE_FACES": (40, "CRITICAL"),
    "PROCTOR_WARNING": (10, "MEDIUM"),
}

_VERSION_LETTERS = ["A", "B", "C", "D", "E", "F"]
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_FORBIDDEN_EXTS: frozenset[str] = frozenset(
    {".exe", ".sh", ".bat", ".cmd", ".js", ".mjs", ".php", ".py", ".rb", ".pl", ".html", ".htm", ".svg"}
)


def _norm_str(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip()).lower()


def _norm_bool(val: Any) -> bool | None:
    if isinstance(val, bool):
        return val
    s = _norm_str(val)
    if s in {"true", "t", "1", "yes", "y", "صحيح", "صح"}:
        return True
    if s in {"false", "f", "0", "no", "n", "خطأ", "خطا"}:
        return False
    return None


# ------------------------------------------------------------------
# 1. Server-Side Objective Auto-Grading Engine
# ------------------------------------------------------------------
def auto_grade_answer(
    *,
    question_type: str,
    correct_answer_json: dict[str, Any] | list[Any] | Any,
    answer_json: dict[str, Any] | list[Any] | Any,
    max_marks: float,
) -> tuple[bool, float | None]:
    """Server-authoritative auto-grading for objective question types.

    Returns `(is_auto_graded, score)`:
      - Objective types (`MCQ`, `MULTI_SELECT`, `TRUE_FALSE`, `MATCHING`, `FILL_BLANK`)
        always return `(True, score)` clamped to `[0.0, max_marks]`.
      - Subjective types (`SHORT_ANSWER`, `ESSAY`, `FILE_UPLOAD`) return `(False, None)`
        so they enter the Teacher Grading Queue.
    """
    qtype = (question_type or "").strip().upper()
    max_m = max(0.0, float(max_marks))
    if qtype not in OBJECTIVE_QUESTION_TYPES:
        return False, None

    corr = correct_answer_json if isinstance(correct_answer_json, dict) else {"value": correct_answer_json}
    ans = answer_json if isinstance(answer_json, dict) else {"value": answer_json}

    if qtype == "MCQ":
        expected = _norm_str(corr.get("selected") or corr.get("correct") or corr.get("key") or corr.get("value"))
        actual = _norm_str(ans.get("selected") or ans.get("key") or ans.get("value"))
        return True, round(max_m if (expected and actual == expected) else 0.0, 2)

    if qtype == "TRUE_FALSE":
        exp_b = _norm_bool(corr.get("value") if "value" in corr else corr.get("correct"))
        act_b = _norm_bool(ans.get("value") if "value" in ans else ans.get("selected"))
        return True, round(max_m if (exp_b is not None and act_b is not None and exp_b == act_b) else 0.0, 2)

    if qtype == "MULTI_SELECT":
        exp_raw = corr.get("selected") or corr.get("correct") or corr.get("values") or []
        act_raw = ans.get("selected") or ans.get("values") or []
        exp_set = {_norm_str(x) for x in exp_raw if _norm_str(x)} if isinstance(exp_raw, list) else set()
        act_set = {_norm_str(x) for x in act_raw if _norm_str(x)} if isinstance(act_raw, list) else set()
        if not exp_set:
            return True, 0.0
        if exp_set == act_set:
            return True, round(max_m, 2)
        if corr.get("partial_credit"):
            correct_hits = len(exp_set & act_set)
            wrong_hits = len(act_set - exp_set)
            ratio = max(0.0, (correct_hits - wrong_hits) / len(exp_set))
            return True, round(min(max_m, max_m * ratio), 2)
        return True, 0.0

    if qtype == "MATCHING":
        exp_pairs = corr.get("pairs") if isinstance(corr.get("pairs"), dict) else corr
        act_pairs = ans.get("pairs") if isinstance(ans.get("pairs"), dict) else ans
        clean_exp = {_norm_str(k): _norm_str(v) for k, v in exp_pairs.items() if _norm_str(k)}
        clean_act = {_norm_str(k): _norm_str(v) for k, v in act_pairs.items() if _norm_str(k)}
        if not clean_exp:
            return True, 0.0
        matched = sum(1 for k, v in clean_exp.items() if clean_act.get(k) == v)
        return True, round(max_m * (matched / len(clean_exp)), 2)

    if qtype == "FILL_BLANK":
        exp_blanks = corr.get("blanks")
        if isinstance(exp_blanks, list) and exp_blanks:
            act_blanks = ans.get("blanks")
            if not isinstance(act_blanks, list):
                act_blanks = [ans.get("text") or ans.get("value") or ""]
            matched = 0
            for idx, exp_item in enumerate(exp_blanks):
                act_val = _norm_str(act_blanks[idx] if idx < len(act_blanks) else "")
                if isinstance(exp_item, list):
                    accepted = {_norm_str(x) for x in exp_item if _norm_str(x)}
                else:
                    accepted = {_norm_str(exp_item)}
                if act_val and act_val in accepted:
                    matched += 1
            return True, round(max_m * (matched / len(exp_blanks)), 2)
        expected_list = corr.get("accepted") or ([corr.get("value")] if corr.get("value") is not None else [])
        accepted_set = {_norm_str(x) for x in expected_list if _norm_str(x)}
        actual_val = _norm_str(ans.get("text") or ans.get("value"))
        return True, round(max_m if (actual_val and actual_val in accepted_set) else 0.0, 2)

    return False, None


# ------------------------------------------------------------------
# 2. Deterministic Option & Question Shuffling
# ------------------------------------------------------------------
def deterministic_shuffle_ids(seed: str, student_id: str, ids: list[str]) -> list[str]:
    return sorted(
        list(ids),
        key=lambda item: hashlib.sha256(f"{seed}|{student_id}|{item}".encode("utf-8")).hexdigest(),
    )


def deterministic_shuffle_options(
    seed: str,
    student_id: str,
    question_id: str,
    options: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not options or len(options) <= 1:
        return list(options)
    return sorted(
        list(options),
        key=lambda opt: hashlib.sha256(
            f"{seed}|{student_id}|{question_id}|{opt.get('key') or opt.get('text_en') or ''}".encode("utf-8")
        ).hexdigest(),
    )


# ------------------------------------------------------------------
# 3. Proctoring Risk Score Engine & Confined Media Storage
# ------------------------------------------------------------------
def evaluate_proctor_event_risk(
    *,
    event_type: str,
    severity_override: str | None = None,
    current_risk_score: int = 0,
    current_tab_switches: int = 0,
    max_tab_switches: int = 3,
) -> dict[str, Any]:
    ev = (event_type or "").strip().upper()
    if ev not in PROCTOR_EVENT_TYPES:
        raise ValueError(f"Unsupported proctor event_type '{event_type}'.")
    base_delta, default_sev = PROCTOR_EVENT_RISK_MAP[ev]
    sev = (severity_override or default_sev).strip().upper()
    if sev not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        sev = default_sev

    next_tabs = current_tab_switches + (1 if ev == "TAB_SWITCH" else 0)
    # Escalate severity when tab-switch limit is breached
    if ev == "TAB_SWITCH" and next_tabs > max_tab_switches:
        sev = "CRITICAL"
        base_delta = max(base_delta, 25)

    next_risk = min(100, max(0, int(current_risk_score) + base_delta))
    should_flag = (
        sev == "CRITICAL"
        or next_risk >= 70
        or (max_tab_switches >= 0 and next_tabs > max_tab_switches)
    )
    return {
        "event_type": ev,
        "severity": sev,
        "risk_delta": base_delta,
        "next_risk_score": next_risk,
        "next_tab_switches": next_tabs,
        "should_flag": should_flag,
    }


def _ensure_tenant_slug(tenant_slug: str) -> str:
    slug = (tenant_slug or "").strip().lower()
    if not _SAFE_SLUG_RE.fullmatch(slug) or slug == "platform":
        raise ValueError(f"Invalid tenant_slug '{tenant_slug}'.")
    return slug


def save_proctor_snapshot(
    *,
    tenant_slug: str,
    attempt_id: str,
    snapshot_b64: str,
    media_root: Path | None = None,
) -> str:
    """Validates and stores a webcam proctoring snapshot strictly under `/media/{tenant_slug}/proctoring/`."""
    slug = _ensure_tenant_slug(tenant_slug)
    cleaned = snapshot_b64.strip()
    if cleaned.startswith("data:image/"):
        cleaned = cleaned.split(",", 1)[1] if "," in cleaned else cleaned
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 webcam snapshot payload.") from exc

    if len(raw) == 0 or len(raw) > 2 * 1024 * 1024:
        raise ValueError("Webcam snapshot size must be between 1 byte and 2 MB.")

    # Verify magic bytes (JPEG, PNG, WebP)
    if raw.startswith(b"\xff\xd8\xff"):
        ext = ".jpg"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = ".png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext = ".webp"
    else:
        raise ValueError("Unsupported webcam snapshot format. Only JPEG, PNG, and WebP are accepted.")

    root = (media_root or MEDIA_ROOT).resolve()
    tenant_dir = (root / slug / "proctoring" / str(attempt_id)).resolve()
    if not tenant_dir.is_relative_to(root / slug):
        raise ValueError("Proctoring snapshot path escaped tenant media directory.")
    tenant_dir.mkdir(parents=True, exist_ok=True)

    fname = f"snap_{uuid.uuid4().hex[:12]}{ext}"
    dest = (tenant_dir / fname).resolve()
    if not dest.is_relative_to(tenant_dir):
        raise ValueError("Invalid snapshot filename.")
    dest.write_bytes(raw)
    return f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/proctoring/{attempt_id}/{fname}"


def save_exam_answer_file(
    *,
    tenant_slug: str,
    attempt_id: str,
    original_filename: str,
    raw_bytes: bytes,
    media_root: Path | None = None,
) -> tuple[str, str]:
    """Safely stores a FILE_UPLOAD exam answer under `/media/{tenant_slug}/exam_answers/{attempt_id}/`."""
    slug = _ensure_tenant_slug(tenant_slug)
    if not raw_bytes or len(raw_bytes) > 15 * 1024 * 1024:
        raise ValueError("Uploaded answer file must be between 1 byte and 15 MB.")

    safe_orig = os.path.basename(original_filename or "answer.pdf").strip()
    parts = [p for p in safe_orig.split(".") if p]
    if len(parts) > 2:
        # Reject double-extension smuggling (e.g., payload.php.pdf or script.js.png)
        for middle in parts[1:-1]:
            if f".{middle.lower()}" in _FORBIDDEN_EXTS:
                raise ValueError("Suspicious double-extension filename rejected.")

    ext = Path(safe_orig).suffix.lower()
    if ext in _FORBIDDEN_EXTS or ext not in {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".docx", ".txt"}:
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: PDF, PNG, JPG, WebP, DOCX, TXT.")

    # Basic magic byte verification
    if ext == ".pdf" and not raw_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file header.")
    if ext == ".png" and not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG file header.")
    if ext in {".jpg", ".jpeg"} and not raw_bytes.startswith(b"\xff\xd8\xff"):
        raise ValueError("Invalid JPEG file header.")
    if ext == ".docx" and not raw_bytes.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid DOCX archive header.")

    root = (media_root or MEDIA_ROOT).resolve()
    dest_dir = (root / slug / "exam_answers" / str(attempt_id)).resolve()
    if not dest_dir.is_relative_to(root / slug):
        raise ValueError("Exam answer path escaped tenant media directory.")
    dest_dir.mkdir(parents=True, exist_ok=True)

    fname = f"ans_{uuid.uuid4().hex[:12]}{ext}"
    dest = (dest_dir / fname).resolve()
    if not dest.is_relative_to(dest_dir):
        raise ValueError("Invalid answer file destination.")
    dest.write_bytes(raw_bytes)
    storage_path = f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/exam_answers/{attempt_id}/{fname}"
    return storage_path, safe_orig


def resolve_tenant_media_disk_path(
    storage_path: str,
    *,
    tenant_slug: str,
    subdir: str,
    media_root: Path | None = None,
) -> Path | None:
    slug = _ensure_tenant_slug(tenant_slug)
    prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/{subdir}/"
    if not storage_path or not storage_path.startswith(prefix):
        return None
    rel = storage_path[len(prefix) :]
    if not rel or ".." in rel or "\\" in rel or rel.startswith("/"):
        return None
    root = (media_root or MEDIA_ROOT).resolve()
    base = (root / slug / subdir).resolve()
    candidate = (base / rel).resolve()
    if not candidate.is_relative_to(base) or not candidate.is_file():
        return None
    return candidate


def extract_text_from_pdf_bytes(raw_bytes: bytes, max_chars: int = 24000) -> str:
    """Extracts plain text from an uploaded syllabus/chapter PDF for AI exam generation."""
    if not raw_bytes or not raw_bytes.startswith(b"%PDF-"):
        raise ValueError("Uploaded file is not a valid PDF document.")

    # Prefer poppler `pdftotext` when installed
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", "-", "-"],
                input=raw_bytes,
                capture_output=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                txt = proc.stdout.decode("utf-8", errors="ignore").strip()
                if txt:
                    return txt[:max_chars]
        except Exception:
            pass

    # Pure-Python fallback: extract literal strings from PDF text objects & FlateDecode streams
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.DOTALL):
        body = match.group(1)
        try:
            body = zlib.decompress(body)
        except Exception:
            pass
        for lit in re.findall(rb"\(([^()]{2,240})\)", body):
            try:
                decoded = lit.decode("utf-8", errors="ignore").strip()
                if decoded and any(ch.isalpha() for ch in decoded):
                    chunks.append(decoded)
            except Exception:
                continue

    if not chunks:
        for lit in re.findall(rb"\(([^()]{2,240})\)", raw_bytes):
            decoded = lit.decode("utf-8", errors="ignore").strip()
            if decoded and any(ch.isalpha() for ch in decoded):
                chunks.append(decoded)

    combined = re.sub(r"\s+", " ", " ".join(chunks)).strip()
    return combined[:max_chars]


# ------------------------------------------------------------------
# 4. AI Multi-Version Exam Generator (+ Graceful Bank/Blueprint Fallback)
# ------------------------------------------------------------------
@dataclass
class GeneratedExamResult:
    generation_source: Literal["AI_GEMINI", "AI_OLLAMA", "BANK_AND_BLUEPRINT_FALLBACK"]
    provider: str | None
    model: str | None
    notice_en: str
    notice_ar: str
    versions: list[dict[str, Any]]  # Each: {version_code, title_en, title_ar, total_marks, questions: [...]}


_AI_EXAM_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "versions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "version_code": {"type": "string"},
                    "questions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "question_type": {"type": "string"},
                                "difficulty": {"type": "string"},
                                "blooms_level": {"type": "string"},
                                "marks": {"type": "number"},
                                "prompt_en": {"type": "string"},
                                "prompt_ar": {"type": "string"},
                                "options_json": {"type": "array"},
                                "correct_answer_json": {"type": "object"},
                                "rubric_json": {"type": "array"},
                            },
                            "required": [
                                "question_type",
                                "difficulty",
                                "marks",
                                "prompt_en",
                                "prompt_ar",
                            ],
                        },
                    },
                },
                "required": ["version_code", "questions"],
            },
        }
    },
    "required": ["versions"],
}


def _validate_and_normalize_question(raw_q: dict[str, Any], default_marks: float = 2.0) -> dict[str, Any] | None:
    if not isinstance(raw_q, dict):
        return None
    qtype = str(raw_q.get("question_type") or "MCQ").strip().upper()
    if qtype not in QUESTION_TYPES:
        qtype = "MCQ"
    diff = str(raw_q.get("difficulty") or "MEDIUM").strip().upper()
    if diff not in DIFFICULTY_LEVELS:
        diff = "MEDIUM"
    blooms = str(raw_q.get("blooms_level") or "UNDERSTAND").strip().upper()
    if blooms not in BLOOMS_LEVELS:
        blooms = "UNDERSTAND"

    prompt_en = str(raw_q.get("prompt_en") or raw_q.get("prompt_ar") or "").strip()
    prompt_ar = str(raw_q.get("prompt_ar") or raw_q.get("prompt_en") or "").strip()
    if not prompt_en and not prompt_ar:
        return None

    try:
        marks = max(0.5, min(100.0, float(raw_q.get("marks") or raw_q.get("default_marks") or default_marks)))
    except Exception:
        marks = default_marks

    options = raw_q.get("options_json")
    if not isinstance(options, list):
        options = []
    correct_ans = raw_q.get("correct_answer_json")
    if not isinstance(correct_ans, dict):
        correct_ans = {}
    rubric = raw_q.get("rubric_json")
    if not isinstance(rubric, list):
        rubric = []

    if qtype in {"MCQ", "MULTI_SELECT"} and not options:
        options = [
            {"key": "A", "text_en": "Option A", "text_ar": "الخيار أ"},
            {"key": "B", "text_en": "Option B", "text_ar": "الخيار ب"},
            {"key": "C", "text_en": "Option C", "text_ar": "الخيار ج"},
            {"key": "D", "text_en": "Option D", "text_ar": "الخيار د"},
        ]
        if qtype == "MCQ" and not correct_ans:
            correct_ans = {"selected": "A"}
        elif qtype == "MULTI_SELECT" and not correct_ans:
            correct_ans = {"selected": ["A", "B"]}
    elif qtype == "TRUE_FALSE" and not correct_ans:
        correct_ans = {"value": True}
    elif qtype in {"ESSAY", "SHORT_ANSWER", "FILE_UPLOAD"} and not rubric:
        rubric = [
            {"criterion_en": "Conceptual accuracy", "criterion_ar": "دقة المفاهيم العلمية", "max_points": round(marks * 0.6, 2)},
            {"criterion_en": "Clarity & structured reasoning", "criterion_ar": "وضوح الصياغة وتسلسل الحل", "max_points": round(marks * 0.4, 2)},
        ]

    return {
        "question_id": raw_q.get("question_id") or raw_q.get("id"),
        "question_type": qtype,
        "difficulty": diff,
        "blooms_level": blooms,
        "marks": round(marks, 2),
        "prompt_en": prompt_en,
        "prompt_ar": prompt_ar,
        "options_json": options,
        "correct_answer_json": correct_ans,
        "rubric_json": rubric,
    }


def _build_blueprint_question(
    *,
    slot_index: int,
    version_code: str,
    qtype: str,
    difficulty: str,
    marks: float,
    subject_en: str,
    subject_ar: str,
    topic_en: str,
    topic_ar: str,
    syllabus_excerpt: str,
    language: str,
) -> dict[str, Any]:
    """Synthesizes a structured, curriculum-aligned editable question when bank supply is short."""
    diff_ar = {"EASY": "سهل", "MEDIUM": "متوسط", "HARD": "متقدم"}.get(difficulty, "متوسط")
    blooms = {"EASY": "REMEMBER", "MEDIUM": "APPLY", "HARD": "ANALYZE"}.get(difficulty, "UNDERSTAND")
    excerpt_hint = f" ({syllabus_excerpt[:90]}...)" if syllabus_excerpt else ""
    v_idx = _VERSION_LETTERS.index(version_code) if version_code in _VERSION_LETTERS else 0

    if qtype == "MCQ":
        correct_keys = ["A", "B", "C", "D"]
        ans_key = correct_keys[(slot_index + v_idx) % 4]
        opts = []
        for idx, k in enumerate(correct_keys):
            if k == ans_key:
                opts.append(
                    {
                        "key": k,
                        "text_en": f"Core principle of {topic_en} (verified concept #{slot_index + 1}-{version_code})",
                        "text_ar": f"المبدأ الأساسي في {topic_ar} (المفهوم المعتمد #{slot_index + 1}-{version_code})",
                    }
                )
            else:
                opts.append(
                    {
                        "key": k,
                        "text_en": f"Alternative distractor {idx + 1} for {topic_en}",
                        "text_ar": f"خيار مشتت رقم {idx + 1} حول {topic_ar}",
                    }
                )
        return {
            "question_id": None,
            "question_type": "MCQ",
            "difficulty": difficulty,
            "blooms_level": blooms,
            "marks": marks,
            "prompt_en": f"[Form {version_code} · {difficulty}] In {subject_en} ({topic_en}), which statement best explains the key concept?{excerpt_hint}",
            "prompt_ar": f"[نموذج {version_code} · {diff_ar}] في مادة {subject_ar} ({topic_ar})، أي العبارات التالية تصف المفهوم الأساسي بدقة؟{excerpt_hint}",
            "options_json": opts,
            "correct_answer_json": {"selected": ans_key},
            "rubric_json": [],
        }

    if qtype == "MULTI_SELECT":
        pair = ["A", "C"] if v_idx % 2 == 0 else ["B", "D"]
        return {
            "question_id": None,
            "question_type": "MULTI_SELECT",
            "difficulty": difficulty,
            "blooms_level": "ANALYZE",
            "marks": marks,
            "prompt_en": f"[Form {version_code}] Select ALL statements that apply to {topic_en} in {subject_en}:",
            "prompt_ar": f"[نموذج {version_code}] اختر جميع العبارات الصحيحة المتعلقة بموضوع {topic_ar} في مادة {subject_ar}:",
            "options_json": [
                {"key": "A", "text_en": f"Primary property A of {topic_en}", "text_ar": f"الخاصية الأساسية أ في {topic_ar}"},
                {"key": "B", "text_en": f"Primary property B of {topic_en}", "text_ar": f"الخاصية الأساسية ب في {topic_ar}"},
                {"key": "C", "text_en": f"Applied outcome C in {subject_en}", "text_ar": f"التطبيق العملي ج في {subject_ar}"},
                {"key": "D", "text_en": f"Extended rule D of {topic_en}", "text_ar": f"القاعدة الموسعة د في {topic_ar}"},
            ],
            "correct_answer_json": {"selected": pair, "partial_credit": True},
            "rubric_json": [],
        }

    if qtype == "TRUE_FALSE":
        expected_val = ((slot_index + v_idx) % 2) == 0
        return {
            "question_id": None,
            "question_type": "TRUE_FALSE",
            "difficulty": difficulty,
            "blooms_level": "REMEMBER",
            "marks": marks,
            "prompt_en": f"[Form {version_code}] True or False: The foundational rule of {topic_en} in {subject_en} holds under standard conditions.",
            "prompt_ar": f"[نموذج {version_code}] صح أم خطأ: تنطبق القاعدة الأساسية لموضوع {topic_ar} في مادة {subject_ar} ضمن الشروط القياسية.",
            "options_json": [
                {"key": "true", "text_en": "True", "text_ar": "صحيح"},
                {"key": "false", "text_en": "False", "text_ar": "خطأ"},
            ],
            "correct_answer_json": {"value": expected_val},
            "rubric_json": [],
        }

    if qtype == "FILL_BLANK":
        return {
            "question_id": None,
            "question_type": "FILL_BLANK",
            "difficulty": difficulty,
            "blooms_level": "REMEMBER",
            "marks": marks,
            "prompt_en": f"[Form {version_code}] Complete the sentence: The central concept studied in {topic_en} is ________.",
            "prompt_ar": f"[نموذج {version_code}] أكمل الفراغ: المفهوم المحوري المدروس في وحدة {topic_ar} هو ________.",
            "options_json": [],
            "correct_answer_json": {"blanks": [[topic_en, topic_ar]]},
            "rubric_json": [],
        }

    if qtype == "MATCHING":
        return {
            "question_id": None,
            "question_type": "MATCHING",
            "difficulty": difficulty,
            "blooms_level": "UNDERSTAND",
            "marks": marks,
            "prompt_en": f"[Form {version_code}] Match each term from {topic_en} with its corresponding definition:",
            "prompt_ar": f"[نموذج {version_code}] صل كل مصطلح من موضوع {topic_ar} بالتعريف المناسب له:",
            "options_json": [
                {"left": "1", "left_en": f"{topic_en} Concept 1", "left_ar": f"مفهوم {topic_ar} (1)", "right": "A", "right_en": "Definition A", "right_ar": "التعريف أ"},
                {"left": "2", "left_en": f"{topic_en} Concept 2", "left_ar": f"مفهوم {topic_ar} (2)", "right": "B", "right_en": "Definition B", "right_ar": "التعريف ب"},
            ],
            "correct_answer_json": {"pairs": {"1": "A", "2": "B"}},
            "rubric_json": [],
        }

    if qtype == "FILE_UPLOAD":
        return {
            "question_id": None,
            "question_type": "FILE_UPLOAD",
            "difficulty": difficulty,
            "blooms_level": "CREATE",
            "marks": marks,
            "prompt_en": f"[Form {version_code}] Upload a worked solution / diagram (PDF or image) demonstrating {topic_en} in {subject_en}.",
            "prompt_ar": f"[نموذج {version_code}] ارفع ملف الحل أو الرسم التوضيحي (PDF أو صورة) لشرح {topic_ar} في مادة {subject_ar}.",
            "options_json": [],
            "correct_answer_json": {},
            "rubric_json": [
                {"criterion_en": "Method & step-by-step accuracy", "criterion_ar": "دقة خطوات الحل والمنهجية", "max_points": round(marks * 0.6, 2)},
                {"criterion_en": "Presentation & labeling", "criterion_ar": "التنظيم ووضوح التسميات", "max_points": round(marks * 0.4, 2)},
            ],
        }

    # SHORT_ANSWER or ESSAY
    is_essay = qtype == "ESSAY"
    return {
        "question_id": None,
        "question_type": "ESSAY" if is_essay else "SHORT_ANSWER",
        "difficulty": difficulty,
        "blooms_level": "EVALUATE" if is_essay else "APPLY",
        "marks": marks,
        "prompt_en": (
            f"[Form {version_code} · {difficulty}] Analyze and explain in detail how {topic_en} applies to real-world problems in {subject_en}. Support your answer with examples.{excerpt_hint}"
            if is_essay
            else f"[Form {version_code} · {difficulty}] Briefly explain the core formula or principle of {topic_en} in {subject_en}."
        ),
        "prompt_ar": (
            f"[نموذج {version_code} · {diff_ar}] حلل واشرح بالتفصيل كيفية تطبيق موضوع {topic_ar} في مسائل عملية ضمن مادة {subject_ar} مع دعم إجابتك بأمثلة.{excerpt_hint}"
            if is_essay
            else f"[نموذج {version_code} · {diff_ar}] اشرح بإيجاز القاعدة أو المبدأ الأساسي لموضوع {topic_ar} في مادة {subject_ar}."
        ),
        "options_json": [],
        "correct_answer_json": {"model_answer_en": f"Expected structured explanation covering {topic_en}.", "model_answer_ar": f"إجابة نموذجية منظمة تغطي عناصر {topic_ar}."},
        "rubric_json": [
            {"criterion_en": "Scientific & factual accuracy", "criterion_ar": "الصحة العلمية ودقة المعلومات", "max_points": round(marks * 0.5, 2)},
            {"criterion_en": "Application & supporting examples", "criterion_ar": "التطبيق العملي والأمثلة الداعمة", "max_points": round(marks * 0.3, 2)},
            {"criterion_en": "Organization & clarity", "criterion_ar": "التنظيم ووضوح الأسلوب", "max_points": round(marks * 0.2, 2)},
        ],
    }


async def generate_multi_version_exam_templates(
    *,
    tenant_id: str,
    institution_sector: str,
    user_id: str,
    subject_en: str,
    subject_ar: str,
    grade_en: str,
    grade_ar: str,
    title_en: str,
    title_ar: str,
    topics: list[dict[str, str]],
    syllabus_text: str | None,
    question_mix: list[dict[str, Any]],
    num_versions: int,
    language: str,
    bank_questions: list[dict[str, Any]],
) -> GeneratedExamResult:
    """Generates multi-version exam templates (A/B/C...) using AI providers (Gemini/Ollama)
    with strict JSON validation, or falls back gracefully to the tenant's Question Bank +
    structured domain blueprints when no live LLM is configured or reachable.
    """
    n_ver = max(1, min(4, int(num_versions)))
    version_codes = _VERSION_LETTERS[:n_ver]
    norm_mix: list[dict[str, Any]] = []
    for item in question_mix:
        qtype = str(item.get("question_type") or "MCQ").strip().upper()
        if qtype not in QUESTION_TYPES:
            qtype = "MCQ"
        diff = str(item.get("difficulty") or "MEDIUM").strip().upper()
        if diff not in DIFFICULTY_LEVELS:
            diff = "MEDIUM"
        cnt = max(1, min(50, int(item.get("count") or 1)))
        marks = max(0.5, min(100.0, float(item.get("marks") or (5.0 if qtype == "ESSAY" else 2.0))))
        norm_mix.append({"question_type": qtype, "difficulty": diff, "count": cnt, "marks": marks})

    if not norm_mix:
        norm_mix = [
            {"question_type": "MCQ", "difficulty": "EASY", "count": 3, "marks": 2.0},
            {"question_type": "MCQ", "difficulty": "MEDIUM", "count": 2, "marks": 2.0},
            {"question_type": "TRUE_FALSE", "difficulty": "EASY", "count": 2, "marks": 1.0},
            {"question_type": "ESSAY", "difficulty": "HARD", "count": 1, "marks": 5.0},
        ]

    # 1. Try real AI generation via DualEngineAIRouter ONLY if an AI provider is actually configured
    has_gemini_key = bool(os.getenv("GEMINI_API_KEY", "").strip()) or (
        os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
        and bool(os.getenv("VERTEX_AI_PROJECT", "").strip())
    )
    has_ollama_url = bool(os.getenv("OLLAMA_BASE_URL", "").strip())
    ai_error_reason = ""

    if has_gemini_key or has_ollama_url:
        try:
            topic_summary = ", ".join(
                f"{t.get('title_en') or ''} / {t.get('title_ar') or ''}".strip(" /")
                for t in topics
            ) or f"{subject_en} ({grade_en})"
            prompt_parts = [
                f"Generate {n_ver} DISTINCT equivalent exam versions ({', '.join(version_codes)}) for:",
                f"Subject: {subject_en} / {subject_ar}",
                f"Grade: {grade_en} / {grade_ar}",
                f"Topics/Units: {topic_summary}",
                f"Language mode: {language} (always populate both prompt_en and prompt_ar).",
                f"Required Question Mix per version: {norm_mix}",
                "For MCQ/MULTI_SELECT provide options_json as [{key:'A',text_en:'...',text_ar:'...'},...] and correct_answer_json as {selected:'A'} or {selected:['A','C']}.",
                "For TRUE_FALSE provide correct_answer_json as {value:true|false}.",
                "For ESSAY/SHORT_ANSWER provide rubric_json as [{criterion_en:'...',criterion_ar:'...',max_points:N}].",
                "Ensure versions A, B, C have distinct questions with equivalent difficulty.",
            ]
            if syllabus_text:
                prompt_parts.append(f"Syllabus/Chapter Reference Text:\n{syllabus_text[:8000]}")

            policy = TenantAIPolicyConfig(
                tenant_id=tenant_id,
                institution_sector=institution_sector,
                request_timeout_ms=20_000,
            )
            router = DualEngineAIRouter()
            force_provider = "GEMINI" if (has_gemini_key and not has_ollama_url and institution_sector.upper() != "PUBLIC") else None
            ai_resp = await router.invoke(
                policy=policy,
                user_id=user_id,
                req=AIRequest(
                    prompt="\n".join(prompt_parts),
                    system_instruction="You are an expert K-12 & College psychometrician and exam author. Return strict valid JSON matching the requested schema.",
                    locale="ar" if language == "ar" else "en",
                    response_json_schema=_AI_EXAM_JSON_SCHEMA,
                    endpoint_action="exam_multi_version_generate",
                ),
                force_provider=force_provider,
            )
            parsed = ai_resp.structured_json
            if isinstance(parsed, dict) and isinstance(parsed.get("versions"), list):
                validated_versions: list[dict[str, Any]] = []
                for idx, v_raw in enumerate(parsed["versions"][:n_ver]):
                    v_code = version_codes[idx]
                    raw_qs = v_raw.get("questions") if isinstance(v_raw, dict) else []
                    clean_qs: list[dict[str, Any]] = []
                    if isinstance(raw_qs, list):
                        for q_item in raw_qs:
                            norm_q = _validate_and_normalize_question(q_item)
                            if norm_q:
                                clean_qs.append(norm_q)
                    if clean_qs:
                        total_m = round(sum(float(q["marks"]) for q in clean_qs), 2)
                        validated_versions.append(
                            {
                                "version_code": v_code,
                                "title_en": f"{title_en} — Version {v_code}",
                                "title_ar": f"{title_ar} — النموذج {v_code}",
                                "total_marks": total_m,
                                "questions": clean_qs,
                            }
                        )
                if len(validated_versions) == n_ver:
                    source_tag: Literal["AI_GEMINI", "AI_OLLAMA"] = (
                        "AI_GEMINI" if ai_resp.provider == "GEMINI" else "AI_OLLAMA"
                    )
                    return GeneratedExamResult(
                        generation_source=source_tag,
                        provider=ai_resp.provider,
                        model=ai_resp.model,
                        notice_en=f"Generated {n_ver} distinct exam versions using {ai_resp.provider} ({ai_resp.model}). Review and edit questions before saving.",
                        notice_ar=f"تم توليد {n_ver} نماذج اختبارات مميزة باستخدام الذكاء الاصطناعي ({ai_resp.provider} / {ai_resp.model}). يمكنك مراجعتها وتعديلها قبل الحفظ.",
                        versions=validated_versions,
                    )
                ai_error_reason = "LLM returned incomplete JSON structure."
        except Exception as exc:
            ai_error_reason = str(exc)[:180]

    # 2. Graceful Bank + Structured Blueprint Multi-Version Fallback
    # Bucket tenant bank questions by (question_type, difficulty) and also by (question_type)
    by_type_diff: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_type: dict[str, list[dict[str, Any]]] = {}
    for bq in bank_questions:
        norm_bq = _validate_and_normalize_question(bq, default_marks=float(bq.get("default_marks") or 2.0))
        if not norm_bq:
            continue
        by_type_diff.setdefault((norm_bq["question_type"], norm_bq["difficulty"]), []).append(norm_bq)
        by_type.setdefault(norm_bq["question_type"], []).append(norm_bq)

    effective_topics = topics or [{"title_en": subject_en, "title_ar": subject_ar}]
    excerpt = (syllabus_text or "").strip()
    used_bank_ids_per_version: dict[str, set[str]] = {vc: set() for vc in version_codes}
    global_used_bank_ids: set[str] = set()

    versions_out: list[dict[str, Any]] = []
    for v_idx, v_code in enumerate(version_codes):
        v_questions: list[dict[str, Any]] = []
        slot_counter = 0
        for mix_slot in norm_mix:
            qtype = mix_slot["question_type"]
            diff = mix_slot["difficulty"]
            count = mix_slot["count"]
            marks = mix_slot["marks"]

            # Candidates prioritizing unused bank items first so Version A & Version B stay distinct
            exact_pool = list(by_type_diff.get((qtype, diff), []))
            broad_pool = list(by_type.get(qtype, []))
            combined_pool: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for candidate in exact_pool + broad_pool:
                cid = str(candidate.get("question_id") or "")
                if cid and cid not in seen_ids:
                    seen_ids.add(cid)
                    combined_pool.append(candidate)

            # Deterministic per-version shuffle of pool
            combined_pool.sort(
                key=lambda q: (
                    1 if str(q.get("question_id") or "") in global_used_bank_ids else 0,
                    hashlib.sha256(f"{v_code}|{slot_counter}|{q.get('question_id') or ''}".encode("utf-8")).hexdigest(),
                )
            )

            picked = 0
            for cand in combined_pool:
                if picked >= count:
                    break
                cid = str(cand.get("question_id") or "")
                # Never reuse the same bank question across distinct Versions A / B / C
                if cid and (cid in used_bank_ids_per_version[v_code] or cid in global_used_bank_ids):
                    continue
                if cid:
                    used_bank_ids_per_version[v_code].add(cid)
                    global_used_bank_ids.add(cid)
                cloned = dict(cand)
                cloned["marks"] = marks
                # Shuffle options per version for MCQ/MULTI_SELECT so even shared items differ cleanly
                if cloned["question_type"] in {"MCQ", "MULTI_SELECT"} and cloned.get("options_json"):
                    cloned["options_json"] = deterministic_shuffle_options(
                        f"ver-{v_code}", f"slot-{slot_counter}", cid or str(slot_counter), cloned["options_json"]
                    )
                v_questions.append(cloned)
                picked += 1
                slot_counter += 1

            while picked < count:
                t_item = effective_topics[(slot_counter + v_idx) % len(effective_topics)]
                bp_q = _build_blueprint_question(
                    slot_index=slot_counter,
                    version_code=v_code,
                    qtype=qtype,
                    difficulty=diff,
                    marks=marks,
                    subject_en=subject_en,
                    subject_ar=subject_ar,
                    topic_en=t_item.get("title_en") or subject_en,
                    topic_ar=t_item.get("title_ar") or subject_ar,
                    syllabus_excerpt=excerpt,
                    language=language,
                )
                v_questions.append(bp_q)
                picked += 1
                slot_counter += 1

        total_m = round(sum(float(q["marks"]) for q in v_questions), 2)
        versions_out.append(
            {
                "version_code": v_code,
                "title_en": f"{title_en} — Version {v_code}",
                "title_ar": f"{title_ar} — النموذج {v_code}",
                "total_marks": total_m,
                "questions": v_questions,
            }
        )

    bank_used_count = len(global_used_bank_ids)
    reason_en = (
        f"Live AI provider unavailable ({ai_error_reason}); "
        if ai_error_reason
        else "No external LLM API key configured; "
    )
    reason_ar = (
        "تعذر الاتصال بمزود الذكاء الاصطناعي حالياً؛ "
        if ai_error_reason
        else "لم يتم تفعيل مفتاح الذكاء الاصطناعي السحابي؛ "
    )
    return GeneratedExamResult(
        generation_source="BANK_AND_BLUEPRINT_FALLBACK",
        provider="BLUEPRINT_ENGINE",
        model="bank-randomized-v1",
        notice_en=(
            f"{reason_en}built {n_ver} distinct randomized versions ({', '.join(version_codes)}) "
            f"using {bank_used_count} Question Bank item(s) + structured curriculum blueprint templates. "
            "You can edit any question before saving."
        ),
        notice_ar=(
            f"{reason_ar}تم إنشاء {n_ver} نماذج اختبارات متكافئة ({', '.join(version_codes)}) "
            f"اعتماداً على {bank_used_count} سؤال من بنك الأسئلة + قوالب المخطط الدراسي المهيكلة. "
            "يمكنك تعديل أي سؤال بحرية قبل الحفظ."
        ),
        versions=versions_out,
    )


# ------------------------------------------------------------------
# 5. Printable Tenant-Branded Exam Paper & Answer Key PDF Renderer
# ------------------------------------------------------------------
def _format_answer_key_text(q: dict[str, Any], is_ar: bool) -> str:
    qtype = str(q.get("question_type") or "").upper()
    corr = q.get("correct_answer_json") or {}
    if not isinstance(corr, dict):
        return html.escape(str(corr))
    if qtype == "MCQ":
        return html.escape(str(corr.get("selected") or corr.get("correct") or corr.get("value") or "—"))
    if qtype == "MULTI_SELECT":
        vals = corr.get("selected") or corr.get("correct") or []
        return html.escape(", ".join(str(x) for x in vals) if isinstance(vals, list) else str(vals))
    if qtype == "TRUE_FALSE":
        b = _norm_bool(corr.get("value") if "value" in corr else corr.get("correct"))
        if b is True:
            return "صحيح (True)" if is_ar else "True"
        if b is False:
            return "خطأ (False)" if is_ar else "False"
        return "—"
    if qtype == "MATCHING":
        pairs = corr.get("pairs") if isinstance(corr.get("pairs"), dict) else corr
        return html.escape(" | ".join(f"{k} → {v}" for k, v in pairs.items()))
    if qtype == "FILL_BLANK":
        blanks = corr.get("blanks") or corr.get("accepted") or []
        if isinstance(blanks, list):
            parts = []
            for idx, b in enumerate(blanks, start=1):
                val = " / ".join(str(x) for x in b) if isinstance(b, list) else str(b)
                parts.append(f"({idx}) {val}")
            return html.escape(" · ".join(parts))
        return html.escape(str(corr.get("value") or "—"))
    model_ans = corr.get("model_answer_ar" if is_ar else "model_answer_en") or corr.get("model_answer_en") or ""
    return html.escape(str(model_ans) or ("تقييم يدوي حسب معيار التصحيح" if is_ar else "Manual rubric grading"))


async def render_exam_template_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    template: dict[str, Any],
    questions: list[dict[str, Any]],
    mode: Literal["student", "answer_key"] = "student",
    locale: str = "ar",
    created_by: str | None = None,
) -> RenderedBrandedPDF:
    """Renders a printable Tenant-Branded Student Exam Paper OR Teacher Answer Key + Rubric PDF."""
    is_ar = (locale or "ar").lower().startswith("ar")
    is_key = mode == "answer_key"
    esc = html.escape

    ver_code = str(template.get("version_code") or "A")
    subj_name = str(
        (template.get("subject_name_ar") if is_ar else template.get("subject_name_en"))
        or template.get("subject_code")
        or "—"
    )
    grade_name = str(
        (template.get("grade_name_ar") if is_ar else template.get("grade_name_en"))
        or template.get("grade_code")
        or "—"
    )
    instructions = str(
        (template.get("instructions_ar") if is_ar else template.get("instructions_en"))
        or (
            "اقرأ كل سؤال بعناية وأجب في المكان المخصص. تأكد من كتابة اسمك ورقمك الأكاديمي."
            if is_ar
            else "Read each question carefully and write your answer clearly in the designated space."
        )
    )

    student_box_html = ""
    if not is_key:
        student_box_html = (
            '<div style="border:1.5px solid #1e3a8a;border-radius:10px;padding:10px 14px;margin-bottom:14px;background:#f8fafc;">'
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 18px;font-size:10.5pt;">'
            f'<div><strong>{"اسم الطالب/ة" if is_ar else "Student Name"}:</strong> ___________________________</div>'
            f'<div><strong>{"الرقم الأكاديمي" if is_ar else "Admission No"}:</strong> __________________</div>'
            f'<div><strong>{"الشعبة / القاعة" if is_ar else "Section / Room"}:</strong> _____________________</div>'
            f'<div><strong>{"التاريخ" if is_ar else "Date"}:</strong> ____ / ____ / 20____</div>'
            "</div></div>"
        )
    else:
        student_box_html = (
            '<div style="border:1.5px solid #b45309;border-radius:10px;padding:10px 14px;margin-bottom:14px;background:#fffbeb;color:#92400e;font-size:10pt;font-weight:700;">'
            f'{"نسخة سرية للمعلم — نموذج الإجابة ومعايير التصحيح (Rubric)" if is_ar else "CONFIDENTIAL TEACHER COPY — OFFICIAL ANSWER KEY & GRADING RUBRIC"}'
            "</div>"
        )

    instr_html = (
        '<div style="border:1px solid #cbd5e1;border-radius:8px;padding:8px 12px;margin-bottom:14px;background:#ffffff;font-size:9.5pt;color:#334155;">'
        f'<strong>{"تعليمات الاختبار" if is_ar else "Exam Instructions"}:</strong> {esc(instructions)}'
        "</div>"
    )

    q_blocks: list[str] = []
    for idx, q in enumerate(questions, start=1):
        qtype = str(q.get("question_type") or "MCQ").upper()
        marks = float(q.get("marks") or 1.0)
        prompt = esc(str(q.get("prompt_ar") if is_ar else q.get("prompt_en")) or str(q.get("prompt_en") or ""))
        diff = esc(str(q.get("difficulty") or "MEDIUM"))
        blooms = esc(str(q.get("blooms_level") or "UNDERSTAND"))
        meta_badge = (
            f'<span style="font-size:8pt;background:#e0f2fe;color:#0369a1;padding:2px 7px;border-radius:99px;margin-inline-start:6px;">{esc(qtype)}</span>'
            f'<span style="font-size:8pt;background:#f1f5f9;color:#334155;padding:2px 7px;border-radius:99px;margin-inline-start:4px;">{marks:g} {"درجة" if is_ar else "pts"}</span>'
        )
        if is_key:
            meta_badge += (
                f'<span style="font-size:8pt;background:#fef3c7;color:#92400e;padding:2px 7px;border-radius:99px;margin-inline-start:4px;">{diff} · {blooms}</span>'
            )

        body_part = ""
        opts = q.get("options_json") or []
        if qtype in {"MCQ", "MULTI_SELECT"} and isinstance(opts, list) and opts:
            corr_raw = q.get("correct_answer_json") or {}
            corr_set: set[str] = set()
            if isinstance(corr_raw, dict):
                sel = corr_raw.get("selected") or corr_raw.get("correct") or corr_raw.get("value")
                if isinstance(sel, list):
                    corr_set = {_norm_str(x) for x in sel}
                elif sel is not None:
                    corr_set = {_norm_str(sel)}
            opt_items = []
            for o in opts:
                if not isinstance(o, dict):
                    continue
                k = str(o.get("key") or "")
                txt = esc(str(o.get("text_ar") if is_ar else o.get("text_en")) or str(o.get("text_en") or ""))
                is_right = is_key and _norm_str(k) in corr_set
                row_style = (
                    "background:#dcfce7;border:1px solid #16a34a;font-weight:700;color:#14532d;"
                    if is_right
                    else "background:#ffffff;border:1px solid #e2e8f0;"
                )
                mark_icon = " ✓" if is_right else ""
                opt_items.append(
                    f'<div style="padding:5px 9px;border-radius:6px;margin-top:4px;font-size:9.5pt;{row_style}">'
                    f'<strong style="margin-inline-end:6px;">({esc(k)})</strong> {txt}{mark_icon}</div>'
                )
            body_part = '<div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px;">' + "".join(opt_items) + "</div>"
        elif qtype == "TRUE_FALSE":
            body_part = (
                '<div style="display:flex;gap:18px;margin-top:8px;font-size:9.5pt;">'
                f'<span>☐ {"صحيح (True)" if is_ar else "True"}</span>'
                f'<span>☐ {"خطأ (False)" if is_ar else "False"}</span>'
                "</div>"
            )
        elif qtype == "MATCHING" and isinstance(opts, list) and opts:
            m_rows = []
            for m in opts:
                if not isinstance(m, dict):
                    continue
                l_txt = esc(str(m.get("left_ar") if is_ar else m.get("left_en")) or str(m.get("left") or ""))
                r_txt = esc(str(m.get("right_ar") if is_ar else m.get("right_en")) or str(m.get("right") or ""))
                m_rows.append(
                    f'<tr><td style="padding:4px 8px;border:1px solid #cbd5e1;"><strong>{esc(str(m.get("left") or ""))}</strong>. {l_txt}</td>'
                    f'<td style="padding:4px 8px;border:1px solid #cbd5e1;"><strong>{esc(str(m.get("right") or ""))}</strong>. {r_txt}</td></tr>'
                )
            body_part = '<table style="width:100%;border-collapse:collapse;margin-top:6px;font-size:9pt;">' + "".join(m_rows) + "</table>"
        elif not is_key:
            lines = 5 if qtype == "ESSAY" else (2 if qtype in {"SHORT_ANSWER", "FILL_BLANK"} else 1)
            body_part = "".join(
                '<div style="border-bottom:1px dotted #94a3b8;height:20px;margin-top:4px;"></div>'
                for _ in range(lines)
            )

        key_box = ""
        if is_key:
            ans_str = _format_answer_key_text(q, is_ar)
            rubric_html = ""
            rubric = q.get("rubric_json") or []
            if isinstance(rubric, list) and rubric:
                r_rows = "".join(
                    f'<tr><td style="padding:3px 6px;border:1px solid #cbd5e1;">{esc(str(r.get("criterion_ar") if is_ar else r.get("criterion_en")) or str(r.get("criterion_en") or ""))}</td>'
                    f'<td style="padding:3px 6px;border:1px solid #cbd5e1;text-align:center;font-weight:700;">{esc(str(r.get("max_points") or 0))}</td></tr>'
                    for r in rubric
                    if isinstance(r, dict)
                )
                rubric_html = (
                    '<table style="width:100%;border-collapse:collapse;margin-top:6px;font-size:8.5pt;background:#ffffff;">'
                    f'<thead><tr style="background:#f1f5f9;"><th style="padding:3px 6px;border:1px solid #cbd5e1;">{"معيار التصحيح" if is_ar else "Rubric Criterion"}</th>'
                    f'<th style="padding:3px 6px;border:1px solid #cbd5e1;">{"الدرجة" if is_ar else "Points"}</th></tr></thead>'
                    f"<tbody>{r_rows}</tbody></table>"
                )
            key_box = (
                '<div style="margin-top:8px;padding:7px 10px;border-radius:6px;background:#ecfdf5;border:1px solid #10b981;font-size:9pt;">'
                f'<strong>{"الإجابة النموذجية" if is_ar else "Correct Answer / Model Key"}:</strong> {ans_str}'
                f"{rubric_html}</div>"
            )

        q_blocks.append(
            '<div style="page-break-inside:avoid;border:1px solid #e2e8f0;border-radius:9px;padding:10px 12px;margin-bottom:10px;background:#ffffff;">'
            '<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">'
            f'<div style="font-size:10.5pt;font-weight:700;color:#0f172a;">{"س" if is_ar else "Q"}{idx}. {prompt}</div>'
            f'<div style="white-space:nowrap;">{meta_badge}</div>'
            "</div>"
            f"{body_part}{key_box}</div>"
        )

    full_body_html = student_box_html + instr_html + "".join(q_blocks)
    total_marks = float(template.get("total_marks") or sum(float(q.get("marks") or 0) for q in questions))
    dur = int(template.get("duration_minutes") or 60)

    return await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="EXAM_ANSWER_KEY" if is_key else "EXAM_PAPER",
        title_en=(
            f"{template.get('title_en') or 'Exam'} — Teacher Answer Key (Version {ver_code})"
            if is_key
            else f"{template.get('title_en') or 'Exam Paper'} (Version {ver_code})"
        ),
        title_ar=(
            f"{template.get('title_ar') or 'اختبار'} — نموذج الإجابة للمعلم (نموذج {ver_code})"
            if is_key
            else f"{template.get('title_ar') or 'ورقة الاختبار'} (نموذج {ver_code})"
        ),
        locale=locale,
        branding_scope="tenant",
        document_no=f"{template.get('code') or 'EXM'}-V{ver_code}-{'KEY' if is_key else 'PAPER'}",
        entity_id=str(template.get("id") or ""),
        campus_id=template.get("campus_id"),
        academic_year_id=template.get("academic_year_id"),
        key_values=[
            ("المادة الدراسية" if is_ar else "Subject", subj_name),
            ("الصف الدراسي" if is_ar else "Grade", grade_name),
            ("النموذج / الإصدار" if is_ar else "Exam Version", f"Version {ver_code}"),
            ("المدة / الدرجة الكلية" if is_ar else "Duration / Total Marks", f"{dur} min · {total_marks:g} pts"),
        ],
        body_html=full_body_html,
        include_signatures=is_key,
        show_accountant_signature=False,
        created_by=created_by,
        metadata={"template_id": str(template.get("id") or ""), "mode": mode, "version_code": ver_code},
    )
