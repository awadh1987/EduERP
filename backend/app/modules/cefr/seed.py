"""Idempotent Phase U4 Starter Seeder for `tenant_msu` (never touches `tenant_alwaha`).

Seeds 1 complete bilingual-prompted English Placement & Proficiency Test (`EN-CEFR-PLACEMENT-01`)
with 12 balanced questions:
  - 3 LISTENING items (backed by a valid generated RIFF/WAVE audio clip in `/media/{tenant_slug}/cefr_audio/`)
  - 3 READING passage items
  - 3 GRAMMAR items
  - 3 VOCABULARY items
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.modules.cefr.service import generate_valid_wav_prompt_bytes

STARTER_TEST_CODE = "EN-CEFR-PLACEMENT-01"
STARTER_AUDIO_FILENAME = "en_placement_listening_01.wav"


def build_starter_cefr_questions(audio_file_path: str) -> list[dict[str, Any]]:
    reading_passage_en = (
        "Modern universities increasingly combine live faculty seminars with structured self-paced digital modules. "
        "Recent institutional studies show that learners who review concise chapter summaries and complete diagnostic "
        "language checks before their first semester achieve 24% higher academic retention. Furthermore, transparent "
        "micro-credentials allow employers and ministries to verify specific competencies within seconds."
    )
    reading_passage_ar = (
        "تجمع الجامعات الحديثة بشكل متزايد بين المحاضرات التفاعلية المباشرة والوحدات الرقمية ذاتية التعلم. "
        "وتُظهر الدراسات المؤسسية الحديثة أن الطلبة الذين يراجعون ملخصات الفصول ويجتازون اختبارات تحديد مستوى اللغة "
        "قبل الفصل الأول يحققون استمرارية أكاديمية أعلى بنسبة 24%."
    )
    return [
        # --- LISTENING (3 items) ---
        {
            "id": "L1",
            "skill": "LISTENING",
            "prompt_en": "Listen to the academic orientation audio cue. When a lecturer announces that lab orientation begins at 9:30 AM in Hall B, what should newly admitted students do first?",
            "prompt_ar": "استمع إلى المقطع الصوتي التمهيدي. عندما يعلن المحاضر أن جلسة المختبر تبدأ الساعة 9:30 صباحاً في القاعة B، ما الإجراء الأول المطلوب من الطالب المستجد؟",
            "audio_file_path": audio_file_path,
            "audio_transcript_hint": "Orientation cue: Arrive 15 minutes early at Hall B with your Academic ID.",
            "options": [
                {"id": "A", "text_en": "Arrive at Hall B early with their Academic ID", "text_ar": "الحضور مبكراً إلى القاعة B مع الرقم الأكاديمي"},
                {"id": "B", "text_en": "Skip the session and email next month", "text_ar": "تجاوز الجلسة والمراسلة الشهر القادم"},
                {"id": "C", "text_en": "Submit a graduation thesis immediately", "text_ar": "تسليم رسالة التخرج فوراً"},
                {"id": "D", "text_en": "Transfer to another university", "text_ar": "التحويل إلى جامعة أخرى"},
            ],
            "correct_option_id": "A",
            "points": 1.0,
        },
        {
            "id": "L2",
            "skill": "LISTENING",
            "prompt_en": "Listen carefully to the briefing chime. In an English-medium seminar, what does 'please paraphrase the main argument' ask the speaker to do?",
            "prompt_ar": "استمع جيداً للإشارة الصوتية. في حلقة نقاش باللغة الإنجليزية، ماذا يعني طلب 'please paraphrase the main argument'؟",
            "audio_file_path": audio_file_path,
            "audio_transcript_hint": "Seminar instruction: Restate the core idea clearly in your own words.",
            "options": [
                {"id": "A", "text_en": "Delete the presentation slides", "text_ar": "حذف شرائح العرض"},
                {"id": "B", "text_en": "Restate the core idea in your own words", "text_ar": "إعادة صياغة الفكرة الرئيسية بأسلوبك الخاص"},
                {"id": "C", "text_en": "Read the bibliography aloud word-for-word", "text_ar": "قراءة قائمة المراجع حرفياً"},
                {"id": "D", "text_en": "Leave the seminar early", "text_ar": "مغادرة الندوة مبكراً"},
            ],
            "correct_option_id": "B",
            "points": 1.0,
        },
        {
            "id": "L3",
            "skill": "LISTENING",
            "prompt_en": "Listen to the closing announcement tone. Which phrase politely requests clarification during an online professional briefing?",
            "prompt_ar": "استمع إلى نغمة الإعلان الختامي. أي عبارة تُستخدم بأدب لطلب التوضيح خلال اجتماع مهني باللغة الإنجليزية؟",
            "audio_file_path": audio_file_path,
            "audio_transcript_hint": "Polite clarification: Could you please elaborate on the timeline?",
            "options": [
                {"id": "A", "text_en": "Stop talking right now.", "text_ar": "توقف عن الكلام فوراً."},
                {"id": "B", "text_en": "I never read reports.", "text_ar": "لا أقرأ التقارير أبداً."},
                {"id": "C", "text_en": "Could you please elaborate on the implementation timeline?", "text_ar": "هل يمكنك لطفاً توضيح الجدول الزمني للتنفيذ؟"},
                {"id": "D", "text_en": "Where is the cafeteria?", "text_ar": "أين الكافتيريا؟"},
            ],
            "correct_option_id": "C",
            "points": 1.0,
        },
        # --- READING (3 items) ---
        {
            "id": "R1",
            "skill": "READING",
            "passage_en": reading_passage_en,
            "passage_ar": reading_passage_ar,
            "prompt_en": "According to the passage, what improvement was observed among learners who complete diagnostic language checks before their first semester?",
            "prompt_ar": "وفقاً للنص، ما التحسن الملحوظ لدى الطلبة الذين يجتازون اختبارات تحديد مستوى اللغة قبل الفصل الأول؟",
            "options": [
                {"id": "A", "text_en": "24% higher academic retention", "text_ar": "ارتفاع الاستمرارية الأكاديمية بنسبة 24%"},
                {"id": "B", "text_en": "Elimination of all written exams", "text_ar": "إلغاء جميع الاختبارات الكتابية"},
                {"id": "C", "text_en": "50% shorter university degrees", "text_ar": "تقليص مدة الدراسة بنسبة 50%"},
                {"id": "D", "text_en": "Automatic exemption from attendance", "text_ar": "إعفاء تلقائي من الحضور"},
            ],
            "correct_option_id": "A",
            "points": 1.0,
        },
        {
            "id": "R2",
            "skill": "READING",
            "passage_en": reading_passage_en,
            "passage_ar": reading_passage_ar,
            "prompt_en": "Why does the passage highlight transparent micro-credentials?",
            "prompt_ar": "لماذا يسلّط النص الضوء على الشهادات الرقمية المصغرة الموثقة؟",
            "options": [
                {"id": "A", "text_en": "They replace physical university buildings", "text_ar": "لأنها تلغي المباني الجامعية"},
                {"id": "B", "text_en": "They allow employers and ministries to verify competencies within seconds", "text_ar": "تتيح لجهات العمل والوزارات التحقق من المهارات خلال ثوانٍ"},
                {"id": "C", "text_en": "They require manual postal delivery", "text_ar": "تتطلب الإرسال بالبريد الورقي"},
                {"id": "D", "text_en": "They are only valid for one week", "text_ar": "تكون صالحة لأسبوع واحد فقط"},
            ],
            "correct_option_id": "B",
            "points": 1.0,
        },
        {
            "id": "R3",
            "skill": "READING",
            "passage_en": reading_passage_en,
            "passage_ar": reading_passage_ar,
            "prompt_en": "What instructional approach are modern universities increasingly adopting according to the first sentence?",
            "prompt_ar": "ما النهج التعليمي الذي تتبناه الجامعات الحديثة بشكل متزايد بحسب الجملة الأولى؟",
            "options": [
                {"id": "A", "text_en": "Unstructured social media discussions only", "text_ar": "نقاشات غير منظمة على وسائل التواصل فقط"},
                {"id": "B", "text_en": "Paper-only correspondence courses", "text_ar": "المراسلة الورقية فقط"},
                {"id": "C", "text_en": "Combining live faculty seminars with structured self-paced digital modules", "text_ar": "الجمع بين المحاضرات المباشرة والوحدات الرقمية ذاتية التعلم"},
                {"id": "D", "text_en": "Replacing faculty with automated chatrooms", "text_ar": "استبدال أعضاء هيئة التدريس بغرف محادثة"},
            ],
            "correct_option_id": "C",
            "points": 1.0,
        },
        # --- GRAMMAR (3 items) ---
        {
            "id": "G1",
            "skill": "GRAMMAR",
            "prompt_en": "Choose the grammatically correct sentence: 'By the time the accreditation board arrives next Tuesday, the faculty _____ the self-assessment report.'",
            "prompt_ar": "اختر الصيغة النحوية الصحيحة لإكمال الجملة الأكاديمية التالية:",
            "options": [
                {"id": "A", "text_en": "will have finalized", "text_ar": "will have finalized"},
                {"id": "B", "text_en": "finalizing", "text_ar": "finalizing"},
                {"id": "C", "text_en": "was finalize", "text_ar": "was finalize"},
                {"id": "D", "text_en": "has been finalize", "text_ar": "has been finalize"},
            ],
            "correct_option_id": "A",
            "points": 1.0,
        },
        {
            "id": "G2",
            "skill": "GRAMMAR",
            "prompt_en": "Complete the conditional sentence accurately: 'If the research team _____ the dataset earlier, the paper would have been published in June.'",
            "prompt_ar": "أكمل الجملة الشرطية بالزمن الصحيح:",
            "options": [
                {"id": "A", "text_en": "validates", "text_ar": "validates"},
                {"id": "B", "text_en": "had validated", "text_ar": "had validated"},
                {"id": "C", "text_en": "will validate", "text_ar": "will validate"},
                {"id": "D", "text_en": "is validating", "text_ar": "is validating"},
            ],
            "correct_option_id": "B",
            "points": 1.0,
        },
        {
            "id": "G3",
            "skill": "GRAMMAR",
            "prompt_en": "Select the correct formal connector: '_____ the tight project deadline, the engineering cohort delivered a fully tested prototype.'",
            "prompt_ar": "اختر أداة الربط الرسمية الصحيحة لإكمال الجملة:",
            "options": [
                {"id": "A", "text_en": "Although of", "text_ar": "Although of"},
                {"id": "B", "text_en": "Because", "text_ar": "Because"},
                {"id": "C", "text_en": "Despite", "text_ar": "Despite"},
                {"id": "D", "text_en": "However", "text_ar": "However"},
            ],
            "correct_option_id": "C",
            "points": 1.0,
        },
        # --- VOCABULARY (3 items) ---
        {
            "id": "V1",
            "skill": "VOCABULARY",
            "prompt_en": "In academic and corporate writing, which word is the closest synonym for 'concise'?",
            "prompt_ar": "في الكتابة الأكاديمية والمهنية، ما المرادف الأقرب لكلمة 'concise'؟",
            "options": [
                {"id": "A", "text_en": "Brief and clear", "text_ar": "موجز وواضح (Brief and clear)"},
                {"id": "B", "text_en": "Repetitive and lengthy", "text_ar": "مكرر ومطوّل"},
                {"id": "C", "text_en": "Ambiguous", "text_ar": "غامض"},
                {"id": "D", "text_en": "Outdated", "text_ar": "قديم"},
            ],
            "correct_option_id": "A",
            "points": 1.0,
        },
        {
            "id": "V2",
            "skill": "VOCABULARY",
            "prompt_en": "Choose the most accurate term: 'The committee conducted a _____ audit to ensure complete financial transparency.'",
            "prompt_ar": "اختر المفردة الأدق مهنياً لإكمال الجملة:",
            "options": [
                {"id": "A", "text_en": "negligent", "text_ar": "negligent"},
                {"id": "B", "text_en": "rigorous", "text_ar": "rigorous"},
                {"id": "C", "text_en": "fragile", "text_ar": "fragile"},
                {"id": "D", "text_en": "casual", "text_ar": "casual"},
            ],
            "correct_option_id": "B",
            "points": 1.0,
        },
        {
            "id": "V3",
            "skill": "VOCABULARY",
            "prompt_en": "What does 'mitigate risk' mean in project management?",
            "prompt_ar": "ماذا يعني مصطلح 'mitigate risk' في إدارة المشروعات؟",
            "options": [
                {"id": "A", "text_en": "Ignore potential hazards", "text_ar": "تجاهل المخاطر المحتملة"},
                {"id": "B", "text_en": "Double the operational cost", "text_ar": "مضاعفة التكلفة التشغيلية"},
                {"id": "C", "text_en": "Reduce the likelihood or impact of a threat", "text_ar": "تقليل احتمالية أو أثر المخاطر"},
                {"id": "D", "text_en": "Cancel the project permanently", "text_ar": "إلغاء المشروع نهائياً"},
            ],
            "correct_option_id": "C",
            "points": 1.0,
        },
    ]


async def seed_msu_cefr_placement_u4(
    *,
    tenant_db_url: str,
    tenant_slug: str = "msu",
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Idempotently seeds the starter CEFR 4-skill English Placement Test + valid WAV audio clip on `tenant_msu`."""
    safe_slug = tenant_slug.strip().lower()
    m_root = (media_root or Path(os.getenv("MEDIA_ROOT", "/app/media"))).resolve()
    audio_dir = (m_root / safe_slug / "cefr_audio").resolve()
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_file = audio_dir / STARTER_AUDIO_FILENAME
    if not audio_file.exists() or audio_file.stat().st_size < 44:
        audio_file.write_bytes(generate_valid_wav_prompt_bytes(duration_seconds=2.4, freq_hz=440.0))

    audio_rel_path = f"/media/{safe_slug}/cefr_audio/{STARTER_AUDIO_FILENAME}"
    questions = build_starter_cefr_questions(audio_rel_path)

    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO cefr_language_tests (
                            code, language_code, title_ar, title_en,
                            description_ar, description_en,
                            duration_minutes, free_retakes, is_placement_exam,
                            price_amount, currency_code, questions_json, is_published
                        )
                        VALUES (
                            :code, 'en', :title_ar, :title_en,
                            :desc_ar, :desc_en,
                            45, TRUE, TRUE,
                            0.00, 'USD', CAST(:qs AS jsonb), TRUE
                        )
                        ON CONFLICT (code) DO UPDATE
                        SET title_ar = EXCLUDED.title_ar,
                            title_en = EXCLUDED.title_en,
                            description_ar = EXCLUDED.description_ar,
                            description_en = EXCLUDED.description_en,
                            questions_json = EXCLUDED.questions_json,
                            is_published = TRUE,
                            updated_at = NOW()
                        RETURNING id::text AS id, code
                        """
                    ),
                    {
                        "code": STARTER_TEST_CODE,
                        "title_ar": "اختبار تحديد الكفاءة في اللغة الإنجليزية الأكاديمية والمهنية",
                        "title_en": "Academic & Professional English CEFR Placement Test",
                        "desc_ar": (
                            "اختبار شامل من 4 مهارات (الاستماع، القراءة، القواعد، والمفردات) لتحديد مستوى الإتقان "
                            "وفق الإطار الأوروبي المرجعي للغات (A1–C2) مع إصدار فوري لشهادة CEFR موثّقة."
                        ),
                        "desc_en": (
                            "Comprehensive 4-skill assessment (Listening, Reading, Grammar, and Vocabulary) mapped "
                            "to the Common European Framework of Reference (CEFR A1–C2) with instant verifiable certification."
                        ),
                        "qs": json.dumps(questions, ensure_ascii=False),
                    },
                )
            ).mappings().one()
            return {
                "tenant_slug": safe_slug,
                "test_id": row["id"],
                "test_code": row["code"],
                "question_count": len(questions),
                "audio_file_path": audio_rel_path,
                "audio_size_bytes": audio_file.stat().st_size,
            }
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import sys

    db_url = sys.argv[1] if len(sys.argv) > 1 else os.environ["TENANT_DATABASE_URL"]
    slug = sys.argv[2] if len(sys.argv) > 2 else "msu"
    res = asyncio.run(seed_msu_cefr_placement_u4(tenant_db_url=db_url, tenant_slug=slug))
    print(json.dumps(res, ensure_ascii=False, indent=2))
