"""CEFR 4-Skill Language & University Placement Engine (Phase U4).

Deterministic 4-skill grading (LISTENING, READING, GRAMMAR, VOCABULARY),
CEFR A1-C2 band mapping, answer-key stripping for learners, and direct
integration with `credentials/service.py` (`issued_verifiable_credentials`
+ `global_credential_registry`).
"""
from __future__ import annotations

import json
import math
import struct
import wave
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.credentials.service import (
    _insert_credential_row,
    enrich_credential_payload,
    load_institution_identity,
    resolve_canonical_holder_info,
)

CEFR_SKILLS: tuple[str, ...] = ("LISTENING", "READING", "GRAMMAR", "VOCABULARY")
CEFR_LEVEL_RANK: dict[str, int] = {
    "A1": 1,
    "A2": 2,
    "B1": 3,
    "B2": 4,
    "C1": 5,
    "C2": 6,
}

CEFR_BANDS: list[dict[str, Any]] = [
    {
        "level": "C2",
        "min_score": 90.0,
        "label_en": "Proficient (Mastery)",
        "label_ar": "إتقان متقدم جداً (C2)",
        "desc_en": "Can understand with ease virtually everything heard or read and express fluently.",
        "desc_ar": "فهم سلس لكل ما يُسمع أو يُقرأ والتعبير بطلاقة أكاديمية ومهنية عالية.",
    },
    {
        "level": "C1",
        "min_score": 80.0,
        "label_en": "Advanced (Effective Operational)",
        "label_ar": "متقدم (C1)",
        "desc_en": "Can understand demanding texts and express ideas fluently for academic and professional purposes.",
        "desc_ar": "فهم النصوص المعقدة والتعبير بطلاقة ومرونة للأغراض الأكاديمية والمهنية.",
    },
    {
        "level": "B2",
        "min_score": 68.0,
        "label_en": "Upper Intermediate (Vantage)",
        "label_ar": "فوق المتوسط (B2)",
        "desc_en": "Can understand main ideas of complex text and interact with native speakers with fluency.",
        "desc_ar": "فهم الأفكار الرئيسية للنصوص المعقدة والتفاعل بطلاقة في السياقات الجامعية والمهنية.",
    },
    {
        "level": "B1",
        "min_score": 55.0,
        "label_en": "Intermediate (Threshold)",
        "label_ar": "متوسط (B1)",
        "desc_en": "Can understand the main points of clear standard input on familiar work and study matters.",
        "desc_ar": "فهم النقاط الأساسية في موضوعات الدراسة والعمل المألوفة والتعبير بوضوح.",
    },
    {
        "level": "A2",
        "min_score": 40.0,
        "label_en": "Elementary (Waystage)",
        "label_ar": "ابتدائي متقدم (A2)",
        "desc_en": "Can understand frequently used expressions related to immediate everyday needs.",
        "desc_ar": "فهم العبارات الشائعة المتعلقة بالمجالات اليومية والدراسية الأساسية.",
    },
    {
        "level": "A1",
        "min_score": 0.0,
        "label_en": "Beginner (Breakthrough)",
        "label_ar": "مبتدئ (A1)",
        "desc_en": "Can understand and use familiar everyday expressions and very basic phrases.",
        "desc_ar": "فهم واستخدام التعبيرات اليومية المألوفة والعبارات التأسيسية البسيطة.",
    },
]

LANGUAGE_LABELS: dict[str, dict[str, str]] = {
    "en": {"en": "English", "ar": "اللغة الإنجليزية"},
    "ar": {"en": "Arabic", "ar": "اللغة العربية"},
    "de": {"en": "German", "ar": "اللغة الألمانية"},
    "fr": {"en": "French", "ar": "اللغة الفرنسية"},
    "es": {"en": "Spanish", "ar": "اللغة الإسبانية"},
}


def map_score_to_cefr(score_100: float | Decimal) -> dict[str, Any]:
    """Deterministically maps a 0–100 score to CEFR A1–C2:
    0-39 -> A1, 40-54 -> A2, 55-67 -> B1, 68-79 -> B2, 80-89 -> C1, 90-100 -> C2.
    """
    s = max(0.0, min(100.0, float(score_100)))
    for band in CEFR_BANDS:
        if s >= band["min_score"]:
            return dict(band)
    return dict(CEFR_BANDS[-1])


def normalize_questions_list(raw_questions: Any) -> list[dict[str, Any]]:
    """Normalizes `questions_json` from JSONB/string into validated structured question dicts."""
    if isinstance(raw_questions, str):
        try:
            raw_questions = json.loads(raw_questions)
        except ValueError:
            raw_questions = []
    if not isinstance(raw_questions, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, q in enumerate(raw_questions):
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or f"q{idx + 1}").strip()
        skill = str(q.get("skill") or "GRAMMAR").strip().upper()
        if skill not in CEFR_SKILLS:
            skill = "GRAMMAR"
        options = q.get("options") if isinstance(q.get("options"), list) else []
        norm_opts: list[dict[str, str]] = []
        for o_idx, opt in enumerate(options):
            if isinstance(opt, dict):
                oid = str(opt.get("id") or chr(65 + o_idx)).strip()
                norm_opts.append(
                    {
                        "id": oid,
                        "text_en": str(opt.get("text_en") or opt.get("text") or "").strip(),
                        "text_ar": str(opt.get("text_ar") or opt.get("text_en") or opt.get("text") or "").strip(),
                    }
                )
            else:
                oid = chr(65 + o_idx)
                norm_opts.append({"id": oid, "text_en": str(opt), "text_ar": str(opt)})
        points = float(q.get("points") or 1.0)
        if points <= 0:
            points = 1.0
        out.append(
            {
                "id": qid,
                "skill": skill,
                "prompt_en": str(q.get("prompt_en") or q.get("prompt") or "").strip(),
                "prompt_ar": str(q.get("prompt_ar") or q.get("prompt_en") or q.get("prompt") or "").strip(),
                "passage_en": q.get("passage_en"),
                "passage_ar": q.get("passage_ar"),
                "audio_file_path": q.get("audio_file_path"),
                "audio_transcript_hint": q.get("audio_transcript_hint"),
                "options": norm_opts,
                "correct_option_id": str(q.get("correct_option_id") or "").strip(),
                "points": points,
            }
        )
    return out


def strip_answer_keys_for_learner(
    questions: list[dict[str, Any]],
    *,
    test_id: str,
) -> list[dict[str, Any]]:
    """Removes `correct_option_id` and converts audio storage path into authenticated streaming URL."""
    stripped: list[dict[str, Any]] = []
    for q in questions:
        audio_path = q.get("audio_file_path")
        audio_stream_url: str | None = None
        if isinstance(audio_path, str) and audio_path.strip():
            fname = Path(audio_path.strip()).name
            if fname:
                audio_stream_url = f"/api/v1/cefr/tests/{test_id}/listening-audio/{fname}"
        stripped.append(
            {
                "id": q["id"],
                "skill": q["skill"],
                "prompt_en": q["prompt_en"],
                "prompt_ar": q["prompt_ar"],
                "passage_en": q.get("passage_en"),
                "passage_ar": q.get("passage_ar"),
                "audio_stream_url": audio_stream_url,
                "options": q.get("options") or [],
                "points": q.get("points", 1.0),
            }
        )
    return stripped


def grade_cefr_attempt(
    questions: list[dict[str, Any]],
    answers_state: dict[str, Any],
) -> dict[str, Any]:
    """Grades a 4-skill CEFR attempt deterministically across LISTENING, READING, GRAMMAR, VOCABULARY."""
    norm_qs = normalize_questions_list(questions)
    ans_map = answers_state if isinstance(answers_state, dict) else {}

    earned_by_skill: dict[str, float] = {s: 0.0 for s in CEFR_SKILLS}
    possible_by_skill: dict[str, float] = {s: 0.0 for s in CEFR_SKILLS}
    correct_count_by_skill: dict[str, int] = {s: 0 for s in CEFR_SKILLS}
    total_count_by_skill: dict[str, int] = {s: 0 for s in CEFR_SKILLS}

    total_correct = 0
    total_questions = len(norm_qs)

    for q in norm_qs:
        skill = q["skill"]
        pts = float(q.get("points") or 1.0)
        possible_by_skill[skill] += pts
        total_count_by_skill[skill] += 1

        raw_ans = ans_map.get(q["id"])
        if isinstance(raw_ans, dict):
            selected = str(raw_ans.get("option_id") or raw_ans.get("selected") or "").strip()
        else:
            selected = str(raw_ans or "").strip()

        expected = str(q.get("correct_option_id") or "").strip()
        if expected and selected and selected.lower() == expected.lower():
            earned_by_skill[skill] += pts
            correct_count_by_skill[skill] += 1
            total_correct += 1

    skill_scores: dict[str, float | None] = {}
    present_skill_scores: list[float] = []
    for skill in CEFR_SKILLS:
        if possible_by_skill[skill] > 0:
            pct = round((earned_by_skill[skill] / possible_by_skill[skill]) * 100.0, 2)
            skill_scores[skill] = pct
            present_skill_scores.append(pct)
        else:
            skill_scores[skill] = None

    total_score_100 = (
        round(sum(present_skill_scores) / len(present_skill_scores), 2)
        if present_skill_scores
        else 0.0
    )
    band = map_score_to_cefr(total_score_100)

    return {
        "listening_score": skill_scores["LISTENING"],
        "reading_score": skill_scores["READING"],
        "grammar_score": skill_scores["GRAMMAR"],
        "vocabulary_score": skill_scores["VOCABULARY"],
        "total_score_100": total_score_100,
        "cefr_level": band["level"],
        "cefr_band": band,
        "total_correct": total_correct,
        "total_questions": total_questions,
        "skill_details": [
            {
                "skill": s,
                "score_percent": skill_scores[s],
                "correct": correct_count_by_skill[s],
                "total": total_count_by_skill[s],
            }
            for s in CEFR_SKILLS
            if total_count_by_skill[s] > 0
        ],
    }


async def issue_or_upgrade_cefr_credential(
    db: AsyncSession,
    control_db: AsyncSession | None,
    tenant: TenantContext,
    *,
    user_id: str,
    test_row: dict[str, Any],
    grading: dict[str, Any],
) -> dict[str, Any]:
    """Automatically issues (or upgrades on higher level/score) a `CEFR_LANGUAGE_CERT` in
    `issued_verifiable_credentials` + `global_credential_registry`.
    """
    holder = await resolve_canonical_holder_info(db, user_id)
    institution = await load_institution_identity(db, tenant)

    lang_code = str(test_row.get("language_code") or "en").lower()
    lang_info = LANGUAGE_LABELS.get(lang_code, {"en": lang_code.upper(), "ar": lang_code.upper()})
    cefr_level = str(grading["cefr_level"]).upper()
    band = grading["cefr_band"]
    total_score = float(grading["total_score_100"])
    test_code = str(test_row.get("code") or "CEFR")

    title_en = f"CEFR {cefr_level} {lang_info['en']} Proficiency Certificate — {test_row['title_en']}"
    title_ar = f"شهادة إتقان {lang_info['ar']} (مستوى {cefr_level}) — {test_row['title_ar']}"

    breakdown_payload: list[dict[str, Any]] = [
        {
            "kind": "CEFR_SKILL",
            "test_id": str(test_row["id"]),
            "test_code": test_code,
            "language_code": lang_code,
            "skill": item["skill"],
            "score_percent": item["score_percent"],
            "correct": item["correct"],
            "total": item["total"],
            "cefr_level": cefr_level,
            "cefr_label_en": band["label_en"],
            "cefr_label_ar": band["label_ar"],
        }
        for item in grading.get("skill_details") or []
    ]

    # Check if learner already has an active CEFR_LANGUAGE_CERT for this exact test_code
    existing_rows = (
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
                WHERE user_id = CAST(:uid AS uuid)
                  AND credential_kind = 'CEFR_LANGUAGE_CERT'
                  AND revoked_at IS NULL
                ORDER BY issued_at DESC
                """
            ),
            {"uid": str(user_id)},
        )
    ).mappings().all()

    matching_existing: dict[str, Any] | None = None
    best_rank = 0
    for r in existing_rows:
        bd = r.get("course_breakdown_json") or []
        if isinstance(bd, str):
            try:
                bd = json.loads(bd)
            except ValueError:
                bd = []
        row_test_code = None
        if isinstance(bd, list) and bd and isinstance(bd[0], dict):
            row_test_code = bd[0].get("test_code")
        if row_test_code == test_code:
            rank = CEFR_LEVEL_RANK.get(str(r.get("cefr_level") or "").upper(), 0)
            if rank >= best_rank:
                best_rank = rank
                matching_existing = dict(r)

    new_rank = CEFR_LEVEL_RANK.get(cefr_level, 1)

    if matching_existing is not None:
        if new_rank > best_rank:
            # Achieved a higher CEFR band on retake -> issue a brand-new higher-level certificate!
            cred_row = await _insert_credential_row(
                db,
                control_db,
                tenant,
                credential_kind="CEFR_LANGUAGE_CERT",
                user_id=user_id,
                holder_full_name=holder["canonical_full_name"],
                holder_email=holder["email"],
                title_ar=title_ar,
                title_en=title_en,
                score_percent=total_score,
                cefr_level=cefr_level,
                course_breakdown=breakdown_payload,
            )
            return enrich_credential_payload(cred_row, tenant=tenant, institution=institution)

        if new_rank == best_rank and total_score > float(matching_existing.get("score_percent") or 0.0):
            await db.execute(
                text(
                    """
                    UPDATE issued_verifiable_credentials
                    SET score_percent = CAST(:sc AS numeric),
                        course_breakdown_json = CAST(:bd AS jsonb),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "sc": round(total_score, 2),
                    "bd": json.dumps(breakdown_payload, ensure_ascii=False),
                    "id": matching_existing["id"],
                },
            )
            matching_existing["score_percent"] = round(total_score, 2)
            matching_existing["course_breakdown_json"] = breakdown_payload
        return enrich_credential_payload(matching_existing, tenant=tenant, institution=institution)

    # First CEFR certificate for this test
    cred_row = await _insert_credential_row(
        db,
        control_db,
        tenant,
        credential_kind="CEFR_LANGUAGE_CERT",
        user_id=user_id,
        holder_full_name=holder["canonical_full_name"],
        holder_email=holder["email"],
        title_ar=title_ar,
        title_en=title_en,
        score_percent=total_score,
        cefr_level=cefr_level,
        course_breakdown=breakdown_payload,
    )
    return enrich_credential_payload(cred_row, tenant=tenant, institution=institution)


def generate_valid_wav_prompt_bytes(duration_seconds: float = 2.0, freq_hz: float = 440.0) -> bytes:
    """Generates a valid RIFF/WAVE 16-bit mono PCM audio clip (used for starter listening clip seeding)."""
    import io

    sample_rate = 16000
    num_samples = int(sample_rate * duration_seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            # Gentle two-tone academic listening prompt chime with smooth envelope
            freq = freq_hz if t < duration_seconds / 2 else freq_hz * 1.25
            env = min(1.0, i / 800.0) * min(1.0, (num_samples - i) / 800.0)
            sample = int(12000 * env * math.sin(2.0 * math.pi * freq * t))
            frames += struct.pack("<h", sample)
        wf.writeframes(bytes(frames))
    return buf.getvalue()
