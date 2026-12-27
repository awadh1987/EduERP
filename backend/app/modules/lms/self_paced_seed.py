"""Idempotent Starter Self-Paced + Blended Sample Course Seeder (Phase U2).

Seeds 1 rich bilingual (`ar`/`en`) `BLENDED_HYBRID` executive course on `tenant_msu`
(never touching `tenant_alwaha` / K-12 schools):
  - Course: `EXEC-STRAT-101` — الإدَارَة الاستراتيجية والقيادة التنفيذية / Strategic Management & Executive Leadership
  - 3 Chapters (with visual mental-model `process_steps_json` loop pills)
  - 6 Topics (bilingual markdown + `real_world_case_json` callout boxes)
  - Synthesized valid RIFF/WAVE `.wav` audio narration clips under `/media/{tenant_slug}/lms_audio/`
  - 5-question bilingual Mastery Final Quiz (`exam_templates` + `exam_template_questions`, 70% pass, unlimited free retakes)
  - 1 scheduled Live Virtual Classroom session (`lms_live_sessions`) so the hybrid "Join Live Stream Classroom" banner renders alongside self-paced chapters.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SAMPLE_COURSE_CODE = "EXEC-STRAT-101"
SAMPLE_SUBJECT_CODE = "STRAT-101"
SAMPLE_QUIZ_CODE = "MASTERY-EXEC-STRAT-101"


def _build_valid_wav_bytes(duration_sec: float = 1.5, freq_hz: float = 440.0, sample_rate: int = 8000) -> bytes:
    """Generates a compact, standards-compliant 16-bit mono PCM RIFF/WAVE clip for live audio streaming tests."""
    num_samples = int(duration_sec * sample_rate)
    pcm = bytearray()
    for i in range(num_samples):
        # Gentle pleasant two-note chime fade-in/out
        t = i / sample_rate
        f = freq_hz if t < (duration_sec / 2.0) else freq_hz * 1.25
        env = min(1.0, t * 8.0) * min(1.0, (duration_sec - t) * 4.0)
        sample = int(12000 * env * math.sin(2.0 * math.pi * f * t))
        pcm.extend(struct.pack("<h", max(-32767, min(32767, sample))))

    data_size = len(pcm)
    riff_size = 36 + data_size
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size,
        b"WAVE",
        b"fmt ",
        16,           # PCM fmt chunk size
        1,            # PCM format
        1,            # Mono
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + bytes(pcm)


SAMPLE_CHAPTERS: list[dict[str, Any]] = [
    {
        "chapter_order": 1,
        "title_ar": "أسس التفكير الاستراتيجي وتحليل البيئة التنافسية",
        "title_en": "Foundations of Strategic Thinking & Competitive Analysis",
        "estimated_minutes": 20,
        "summary_ar": "كيف تصيغ رؤية مؤسسية واضحة وتحلل نقاط القوة والفرص والتحديات السوقية بأدوات قياسية.",
        "summary_en": "How to formulate a crisp institutional vision and diagnose strengths, opportunities, and competitive dynamics.",
        "process_steps_json": ["تشخيص / Diagnose", "تخطيط / Plan", "مواءمة / Align", "تقييم / Rate"],
        "topics": [
            {
                "topic_order": 1,
                "title_ar": "بناء البوصلة الاستراتيجية: الرؤية، الرسالة، والميزة التنافسية",
                "title_en": "Building the Strategic Compass: Vision, Mission & Advantage",
                "body_markdown_ar": (
                    "تبدأ القيادة التنفيذية الفعالة بتحديد **الميزة التنافسية المستدامة** التي تجعل المؤسسة الخيار الأول "
                    "للعملاء والمستفيدين. الرؤية القوية ليست شعاراً عاماً بل معيار يومي لاتخاذ القرارات.\n\n"
                    "### العناصر الثلاثة للاستراتيجية الواضحة\n"
                    "1. **التشخيص الدقيق**: فهم الواقع التشغيلي والمالي الحالي دون افتراضات.\n"
                    "2. **السياسة التوجيهية**: اختيار مسار محدد وتحديد ما لن تفعله المؤسسة.\n"
                    "3. **الأفعال المتماسكة**: حزمة مبادرات مترابطة تعزز بعضها البعض بمؤشرات قياس واضحة."
                ),
                "body_markdown_en": (
                    "Effective executive leadership starts by defining the **sustainable competitive advantage** that makes an "
                    "institution the clear choice for learners and partners. A compelling vision is not a wall slogan—it is a daily decision filter.\n\n"
                    "### Three Pillars of a Coherent Strategy\n"
                    "1. **Clear Diagnosis**: Ground every choice in verified operational and financial realities.\n"
                    "2. **Guiding Policy**: Commit to a focused positioning—explicitly naming trade-offs.\n"
                    "3. **Coherent Actions**: Align mutually reinforcing initiatives tied to measurable KPIs."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: تحوّل جامعة إقليمية إلى التعليم المدمج",
                    "title_en": "Case Study: Regional University Blended-Learning Turnaround",
                    "scenario_ar": "واجهت كلية إدارة الأعمال انخفاضاً بنسبة 18% في التحاق الطلاب العاملين بسبب تعارض أوقات المحاضرات المسائية.",
                    "scenario_en": "A business faculty experienced an 18% drop in working-adult enrollment due to rigid evening lecture schedules.",
                    "takeaway_ar": "عندما اعتمدت نموذج الفصول الذاتية الصوتية مع جلسة أسبوعية مباشرة ارتفع الالتحاق 34% خلال فصلين دراسيين.",
                    "takeaway_en": "Adopting self-paced audio chapters paired with weekly live coaching lifted enrollment by 34% in two semesters.",
                },
                "seed_audio": True,
            },
            {
                "topic_order": 2,
                "title_ar": "تحليل القوى الخمس ومصفوفة SWOT التنفيذية",
                "title_en": "Five Forces & Actionable Executive SWOT Matrix",
                "body_markdown_ar": (
                    "لا يكفي سرد عناصر القوة والضعف في جدول نظري؛ بل يجب تحويل مصفوفة **SWOT** إلى خيارات تنفيذية "
                    "عبر ربط كل فرصة خارجية بنقطة قوة داخلية (استراتيجية الهجوم)، وكل تهديد بنقطة ضعف (استراتيجية التحوط).\n\n"
                    "- قيّم شدة المنافسة وقوة تفاوض المستفيدين وبدائل الخدمة.\n"
                    "- اختر 3 أولويات استراتيجية فقط لكل ربع سنوي لتجنب تشتت الموارد."
                ),
                "body_markdown_en": (
                    "Listing strengths and weaknesses on paper creates zero impact unless you convert **SWOT** into concrete "
                    "strategic moves—pairing strengths with opportunities (growth plays) and shoring up vulnerable gaps (resilience plays).\n\n"
                    "- Assess rivalry intensity, stakeholder bargaining power, and emerging substitutes.\n"
                    "- Limit quarterly strategic priorities to 3 high-leverage bets to prevent execution dilution."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: تحديد التخصصات ذات الأولوية في سوق العمل",
                    "title_en": "Case Study: Prioritizing High-Demand Academic Tracks",
                    "scenario_ar": "استخدم فريق العمادة تحليل الفجوة السوقية لإطلاق مسار الأمن السيبراني والذكاء الاصطناعي.",
                    "scenario_en": "A faculty leadership team used labor-market gap mapping to launch Cybersecurity and AI tracks.",
                    "takeaway_ar": "ربط التحليل البيئي ببيانات التوظيف الحقيقية رفع نسبة توظيف الخريجين إلى 89%.",
                    "takeaway_en": "Grounding SWOT directly in employer demand data raised graduate placement rates to 89%.",
                },
                "seed_audio": False,
            },
        ],
    },
    {
        "chapter_order": 2,
        "title_ar": "اتخاذ القرار التنفيذي وقيادة الفرق عالية الأداء",
        "title_en": "Executive Decision-Making & Leading High-Performance Teams",
        "estimated_minutes": 25,
        "summary_ar": "إطار منظم لاتخاذ قرارات سريعة ودقيقة تحت عدم اليقين وبناء ثقافة المساءلة والتفويض الفعال.",
        "summary_en": "A structured framework for high-velocity decisions under uncertainty and building accountable, empowered teams.",
        "process_steps_json": ["اسأل / Ask", "قيّم / Rate", "قرر / Decide", "فوّض / Delegate"],
        "topics": [
            {
                "topic_order": 1,
                "title_ar": "نموذج القرار السريع والتمييز بين القرارات القابلة والعكسية",
                "title_en": "High-Velocity Decisions: Reversible vs. Irreversible Choices",
                "body_markdown_ar": (
                    "يقع كثير من المديرين في فخ البطء لأنهم يعاملون كل قرار كأنه قرار مصيري لا رجعة فيه. "
                    "القرارات **ذات الباب المزدوج** (القابلة للتعديل) يجب أن تُتخذ بسرعة بتوفر 70% من المعلومات.\n\n"
                    "### قاعدة التفويض الواضح\n"
                    "- حدّد النتيجة المطلوبة والميزانية وحدود الصلاحية بوضوح.\n"
                    "- احتفظ بالقرارات الاستراتيجية غير العكسية للمراجعة الجماعية المنظمة."
                ),
                "body_markdown_en": (
                    "Organizations slow down when leaders treat every choice as permanent. **Two-way door** (reversible) "
                    "decisions should be executed rapidly with ~70% of the data and refined through feedback.\n\n"
                    "### Clear Delegation Protocol\n"
                    "- Define the outcome, budget guardrail, and decision owner upfront.\n"
                    "- Reserve deep committee review exclusively for irreversible, one-way door bets."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: تسريع اعتماد البرامج التدريبية القصيرة",
                    "title_en": "Case Study: Accelerating Short-Course Approvals",
                    "scenario_ar": "كانت الموافقة على دورة تدريبية تجريبية تستغرق 6 أسابيع عبر 4 لجان.",
                    "scenario_en": "Approving a pilot workshop previously took 6 weeks across 4 separate committees.",
                    "takeaway_ar": "بتصنيف الدورات التجريبية كقرارات قابلة للتعديل تقلص زمن الإطلاق إلى 72 ساعة.",
                    "takeaway_en": "Classifying pilot courses as reversible two-way doors cut launch cycle time to 72 hours.",
                },
                "seed_audio": False,
            },
            {
                "topic_order": 2,
                "title_ar": "بناء التوافق القيادي والتواصل الفعال في الأزمات",
                "title_en": "Building Leadership Alignment & Crisis Communication",
                "body_markdown_ar": (
                    "في أوقات التحول أو الأزمات، يبحث الفريق عن ثلاثة أمور: **الشفافية** حول الحقائق، **الوضوح** في "
                    "الخطوات القادمة، و**إيقاع ثابت** للمتابعة الأسبوعية.\n\n"
                    "- اعقد اجتماعات متابعة قصيرة (15 دقيقة) مركزة على العوائق والقرارات.\n"
                    "- وثّق كل قرار بمالك واحد وتاريخ استحقاق محدد."
                ),
                "body_markdown_en": (
                    "During transformations or disruptions, teams rely on three anchors: **transparency** on facts, "
                    "**clarity** on immediate priorities, and a **predictable cadence** of check-ins.\n\n"
                    "- Run crisp 15-minute alignment huddles focused on blockers and owners.\n"
                    "- Document every decision with a single directly responsible individual (DRI) and due date."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: التحول الطارئ إلى الفصول الافتراضية",
                    "title_en": "Case Study: Rapid Virtual Classroom Continuity",
                    "scenario_ar": "احتاجت مؤسسة تعليمية لتفعيل التعليم عن بُعد لـ 1,200 طالب خلال أسبوع واحد.",
                    "scenario_en": "An institution needed to transition 1,200 learners online within one week.",
                    "takeaway_ar": "لوحة متابعة يومية واضحة وتواصل شفاف مع الطلبة والأساتذة حققا نسبة حضور 96%.",
                    "takeaway_en": "A daily command dashboard and clear faculty/student briefings achieved 96% attendance.",
                },
                "seed_audio": False,
            },
        ],
    },
    {
        "chapter_order": 3,
        "title_ar": "التنفيذ الاستراتيجي ومؤشرات الأداء (OKRs & KPIs)",
        "title_en": "Strategy Execution, OKRs & Balanced Performance Metrics",
        "estimated_minutes": 20,
        "summary_ar": "ترجمة الخطط السنوية إلى أهداف ونتائج رئيسية ربع سنوية ولوحات متابعة تنفيذية دقيقة.",
        "summary_en": "Translating annual strategy into quarterly OKRs, leading indicators, and disciplined executive scorecards.",
        "process_steps_json": ["هدف / Objective", "قياس / Measure", "مراجعة / Review", "تحسين / Optimize"],
        "topics": [
            {
                "topic_order": 1,
                "title_ar": "صياغة الأهداف والنتائج الرئيسية (OKRs) ومؤشرات الأداء الرائدة",
                "title_en": "Designing OKRs & Leading vs. Lagging Indicators",
                "body_markdown_ar": (
                    "تصف **المؤشرات المتأخرة** (مثل الإيراد السنوي أو معدل التخرج) ما حدث بالفعل، بينما تمنحك "
                    "**المؤشرات الرائدة** (مثل نسبة إكمال الفصول الأسبوعية ورضا الطلبة) فرصة التدخل المبكر قبل فوات الأوان.\n\n"
                    "- اربط كل هدف نوعي (Objective) بـ 2 إلى 4 نتائج رقمية قابلة للتحقق (Key Results).\n"
                    "- راجع التقدم كل أسبوعين واضبط الموارد بناءً على البيانات الفعلية."
                ),
                "body_markdown_en": (
                    "**Lagging indicators** (annual revenue, graduation rate) tell you what already happened, whereas "
                    "**leading indicators** (weekly chapter completion, learner NPS) let you intervene while outcomes can still change.\n\n"
                    "- Pair every qualitative Objective with 2–4 measurable, time-bound Key Results.\n"
                    "- Hold bi-weekly scorecard reviews to reallocate effort based on live evidence."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: رفع إتمام المقررات عبر مؤشرات الإنذار المبكر",
                    "title_en": "Case Study: Lifting Course Completion via Early-Warning KPIs",
                    "scenario_ar": "اكتشف فريق الجودة أن عدم إكمال الفصل الأول خلال 7 أيام يتنبأ بالانسحاب بنسبة 80%.",
                    "scenario_en": "The academic quality team found that failing to finish Chapter 1 in 7 days predicted 80% of dropouts.",
                    "takeaway_ar": "إضافة تذكير تلقائي وجلسة إرشاد قصيرة في الأسبوع الأول رفعت معدل الإتمام إلى 91%.",
                    "takeaway_en": "Triggering an automated nudge and brief Week-1 check-in lifted overall completion to 91%.",
                },
                "seed_audio": False,
            },
            {
                "topic_order": 2,
                "title_ar": "بطاقة الأداء المتوازن والاستدامة المالية المؤسسية",
                "title_en": "Balanced Scorecard & Institutional Financial Sustainability",
                "body_markdown_ar": (
                    "توازن القيادة الناضجة بين أربعة محاور متكاملة: **الأثر المالي**، **رضا المستفيدين**، "
                    "**كفاءة العمليات الداخلية**، و**التعلم والنمو المؤسسي**.\n\n"
                    "- لا تضغط التكاليف على حساب جودة التجربة التعليمية.\n"
                    "- استثمر باستمرار في تأهيل الكوادر وتحديث المحتوى الرقمي."
                ),
                "body_markdown_en": (
                    "Mature executive governance balances four interconnected perspectives: **Financial Stewardship**, "
                    "**Stakeholder Value**, **Internal Process Excellence**, and **Organizational Learning & Growth**.\n\n"
                    "- Never cut short-term cost at the expense of instructional quality.\n"
                    "- Reinvest continuously in faculty enablement and updated digital learning assets."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: موازنة النمو والجودة الأكاديمية",
                    "title_en": "Case Study: Scaling Enrollment Without Eroding Quality",
                    "scenario_ar": "تضاعف عدد الملتحقين ببرامج الدبلوم التنفيذي خلال عام واحد مما شكل ضغطاً على الإشراف.",
                    "scenario_en": "Executive diploma enrollment doubled in 12 months, straining faculty advising capacity.",
                    "takeaway_ar": "باستخدام بطاقة الأداء المتوازن والأتمتة الذكية حافظت الجامعة على تقييم 4.8/5 مع خفض التكلفة للوحدة 22%.",
                    "takeaway_en": "Using a Balanced Scorecard and digital self-paced modules kept satisfaction at 4.8/5 while cutting unit cost 22%.",
                },
                "seed_audio": False,
            },
        ],
    },
]

SAMPLE_MASTERY_QUESTIONS: list[dict[str, Any]] = [
    {
        "prompt_ar": "ما العناصر الثلاثة الأساسية لصياغة استراتيجية متماسكة كما ورد في الفصل الأول؟",
        "prompt_en": "What are the three core pillars of a coherent strategy covered in Chapter 1?",
        "options": [
            {"key": "A", "label_ar": "التشخيص الدقيق، السياسة التوجيهية، والأفعال المتماسكة", "label_en": "Clear Diagnosis, Guiding Policy, and Coherent Actions"},
            {"key": "B", "label_ar": "خفض الأسعار فقط وزيادة الإعلانات", "label_en": "Price cutting only and higher ad spend"},
            {"key": "C", "label_ar": "الاجتماعات اليومية الطويلة دون مؤشرات قياس", "label_en": "Long daily meetings without measurable KPIs"},
            {"key": "D", "label_ar": "تقليد المنافسين بالكامل دون تمييز", "label_en": "Copying competitors identically without differentiation"},
        ],
        "correct_key": "A",
        "explanation_ar": "الاستراتيجية المتماسكة تقوم على تشخيص واقعي، سياسة توجيهية واضحة، ومجموعة أفعال مترابطة.",
        "explanation_en": "Coherent strategy aligns an honest diagnosis, a clear guiding policy, and mutually reinforcing actions.",
    },
    {
        "prompt_ar": "كيف ينبغي للقيادة التعامل مع القرارات القابلة للتعديل (ذات الباب المزدوج)؟",
        "prompt_en": "How should executives handle reversible ('two-way door') decisions?",
        "options": [
            {"key": "A", "label_ar": "تأجيلها لستة أشهر حتى تتوفر 100% من البيانات", "label_en": "Delay them for six months until 100% certainty exists"},
            {"key": "B", "label_ar": "اتخاذها بسرعة عند توفر نحو 70% من المعلومات مع التعديل حسب التغذية الراجعة", "label_en": "Decide swiftly with ~70% of the data and iterate via feedback"},
            {"key": "C", "label_ar": "إحالتها جميعاً إلى أربع لجان مختلفة", "label_en": "Route all of them through four separate committees"},
            {"key": "D", "label_ar": "تجنب اتخاذ أي قرار تجريبي", "label_en": "Avoid making any pilot decisions"},
        ],
        "correct_key": "B",
        "explanation_ar": "القرارات القابلة للتعديل تُسرّع التعلم المؤسسي عند اتخاذها بسرعة ومن ثم تحسينها.",
        "explanation_en": "Reversible decisions accelerate organizational agility when executed quickly and refined with evidence.",
    },
    {
        "prompt_ar": "أي مما يلي يُعد مثالاً على «مؤشر أداء رائد» (Leading Indicator) يمكّن من التدخل المبكر؟",
        "prompt_en": "Which of the following is a 'Leading Indicator' that enables early intervention?",
        "options": [
            {"key": "A", "label_ar": "إجمالي إيرادات العام المالي الماضي", "label_en": "Last fiscal year's total revenue"},
            {"key": "B", "label_ar": "نسبة الخريجين قبل ثلاث سنوات", "label_en": "Graduation rate from three years ago"},
            {"key": "C", "label_ar": "نسبة إكمال المتعلمين للفصل الأول خلال الأسبوع الأول", "label_en": "Percentage of learners completing Chapter 1 within Week 1"},
            {"key": "D", "label_ar": "التقرير الختامي بعد انتهاء الفصل الدراسي", "label_en": "Post-semester closing report"},
        ],
        "correct_key": "C",
        "explanation_ar": "إكمال الفصل الأول مبكراً يتنبأ بالاستمرارية ويتيح تدخلاً إرشادياً قبل حدوث الانسحاب.",
        "explanation_en": "Early Chapter 1 completion predicts retention and enables proactive coaching before drop-off occurs.",
    },
    {
        "prompt_ar": "ما الهدف الأساسي من تحويل مصفوفة SWOT إلى قرارات تنفيذية؟",
        "prompt_en": "What is the primary purpose of translating a SWOT matrix into executive actions?",
        "options": [
            {"key": "A", "label_ar": "ربط نقاط القوة بالفرص وتقليص أثر التهديدات عبر أولويات مركزة", "label_en": "Pairing strengths with opportunities and mitigating threats via focused priorities"},
            {"key": "B", "label_ar": "إعداد عرض طويل لا يُراجع خلال العام", "label_en": "Creating a long slide deck that is never revisited"},
            {"key": "C", "label_ar": "إضافة 25 أولوية متزامنة في ربع سنوي واحد", "label_en": "Launching 25 simultaneous priorities in one quarter"},
            {"key": "D", "label_ar": "تجاهل نقاط الضعف الداخلية", "label_en": "Ignoring internal operational weaknesses"},
        ],
        "correct_key": "A",
        "explanation_ar": "قيمة SWOT تكمن في تحويل التحليل إلى مبادرات محدودة وعالية الأثر.",
        "explanation_en": "SWOT creates value when converted into a small set of high-leverage strategic initiatives.",
    },
    {
        "prompt_ar": "ما المحاور الأربعة المتكاملة في بطاقة الأداء المتوازن (Balanced Scorecard)؟",
        "prompt_en": "Which four perspectives are integrated in the Balanced Scorecard?",
        "options": [
            {"key": "A", "label_ar": "المبيعات، الإعلانات، الخصومات، والمشتريات", "label_en": "Sales, Advertising, Discounts, and Purchasing"},
            {"key": "B", "label_ar": "الأثر المالي، رضا المستفيدين، كفاءة العمليات الداخلية، والتعلم والنمو", "label_en": "Financial Stewardship, Stakeholder Value, Internal Processes, and Learning & Growth"},
            {"key": "C", "label_ar": "الحضور فقط دون قياس الجودة", "label_en": "Attendance alone without quality metrics"},
            {"key": "D", "label_ar": "تقليص الميزانية وإيقاف التطوير الرقمي", "label_en": "Budget cuts and halting digital innovation"},
        ],
        "correct_key": "B",
        "explanation_ar": "بطاقة الأداء المتوازن تجمع بين الاستدامة المالية ورضا المستفيدين وكفاءة العمليات والتطور المؤسسي.",
        "explanation_en": "The Balanced Scorecard balances financial stewardship, stakeholder value, internal processes, and organizational growth.",
    },
]


async def seed_starter_self_paced_course(
    tenant_db_url: str,
    *,
    tenant_slug: str = "msu",
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Idempotently seeds the starter BLENDED_HYBRID self-paced course, chapters, topics, audio, quiz & live banner."""
    resolved_media_root = (media_root or Path(os.getenv("MEDIA_ROOT", "/app/media"))).resolve()
    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            # Resolve required academic anchors cleanly
            campus_id = (
                await conn.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one_or_none()
            program_id = (
                await conn.execute(
                    text(
                        """
                        SELECT id::text FROM programs_or_grades
                        ORDER BY CASE WHEN code IN ('BUS-BBA', 'INT-BUS', 'GEN-PREP') THEN 0 ELSE 1 END,
                                 sequence_order ASC, id ASC
                        LIMIT 1
                        """
                    )
                )
            ).scalar_one_or_none()
            if not program_id:
                raise RuntimeError("No program_grade found in tenant database; cannot seed starter LMS course.")

            teacher_id = (
                await conn.execute(text("SELECT id::text FROM users ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one_or_none()
            if not teacher_id:
                raise RuntimeError("No user found in tenant database; cannot seed starter LMS course.")

            ay_id = (
                await conn.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
            ).scalar_one_or_none()
            term_id = (
                await conn.execute(text("SELECT id::text FROM academic_terms ORDER BY start_date ASC LIMIT 1"))
            ).scalar_one_or_none()

            # 1. Ensure Subject exists
            subject_id = (
                await conn.execute(
                    text("SELECT id::text FROM subjects_courses WHERE code = :code LIMIT 1"),
                    {"code": SAMPLE_SUBJECT_CODE},
                )
            ).scalar_one_or_none()
            if not subject_id:
                subject_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO subjects_courses (
                                program_grade_id, code, name_en, name_ar,
                                credit_hours, description_en, description_ar, color_hex
                            )
                            VALUES (
                                CAST(:pid AS uuid), :code,
                                'Strategic Management & Executive Leadership',
                                'الإدارة الاستراتيجية والقيادة التنفيذية',
                                3.00,
                                'Executive blended-learning course combining self-paced chapters, audio narration, and live coaching.',
                                'مقرر قيادي مدمج يجمع بين الفصول الذاتية المركزة والاستماع الصوتي والمحاضرات المباشرة.',
                                '#4F46E5'
                            )
                            RETURNING id::text
                            """
                        ),
                        {"pid": program_id, "code": SAMPLE_SUBJECT_CODE},
                    )
                ).scalar_one()

            # 2. Ensure Course exists (idempotent by code)
            course_id = (
                await conn.execute(
                    text("SELECT id::text FROM lms_courses WHERE code = :code LIMIT 1"),
                    {"code": SAMPLE_COURSE_CODE},
                )
            ).scalar_one_or_none()
            if not course_id:
                course_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO lms_courses (
                                campus_id, program_grade_id, section_id, subject_id, teacher_id,
                                academic_year_id, academic_term_id, code,
                                title_ar, title_en, description_ar, description_en,
                                is_published, completion_rule,
                                delivery_mode, estimated_hours, self_paced_retakes_unlimited,
                                mastery_pass_percent, lifetime_access, price_amount, currency_code
                            )
                            VALUES (
                                CAST(:campus_id AS uuid), CAST(:pid AS uuid), NULL, CAST(:sub_id AS uuid), CAST(:tid AS uuid),
                                CAST(:ay_id AS uuid), CAST(:term_id AS uuid), :code,
                                'الإدارة الاستراتيجية والقيادة التنفيذية',
                                'Strategic Management & Executive Leadership',
                                'مقرر قيادي مدمج يجمع بين الفصول الذاتية المركزة والاستماع الصوتي ثنائي اللغة، الحفظ السحابي التلقائي للتقدم، اختبار الإتقان النهائي بمحاولات مجانية غير محدودة، والمحاضرات المباشرة.',
                                'A modern blended executive course combining bite-sized self-paced chapters, bilingual audio narration, automatic cloud resume, an unlimited-retake Mastery Final Quiz, and live coaching sessions.',
                                TRUE, 'ALL_LESSONS_AND_ASSESSMENTS',
                                'BLENDED_HYBRID', 12.00, TRUE,
                                70.00, TRUE, 0.00, 'USD'
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "campus_id": campus_id,
                            "pid": program_id,
                            "sub_id": subject_id,
                            "tid": teacher_id,
                            "ay_id": ay_id,
                            "term_id": term_id,
                            "code": SAMPLE_COURSE_CODE,
                        },
                    )
                ).scalar_one()

            # 3. Seed 3 Chapters & 6 Topics (idempotent by course + chapter_order / topic_order)
            safe_slug = "".join(c for c in tenant_slug.lower() if c.isalnum() or c in "-_")
            audio_dir = (resolved_media_root / safe_slug / "lms_audio").resolve()
            audio_dir.mkdir(parents=True, exist_ok=True)
            ar_wav_name = "starter_exec_strat_ch1_t1_ar.wav"
            en_wav_name = "starter_exec_strat_ch1_t1_en.wav"
            if not (audio_dir / ar_wav_name).is_file():
                (audio_dir / ar_wav_name).write_bytes(_build_valid_wav_bytes(1.6, 440.0))
            if not (audio_dir / en_wav_name).is_file():
                (audio_dir / en_wav_name).write_bytes(_build_valid_wav_bytes(1.6, 523.25))
            ar_audio_path = f"/media/{safe_slug}/lms_audio/{ar_wav_name}"
            en_audio_path = f"/media/{safe_slug}/lms_audio/{en_wav_name}"

            chapters_created = 0
            topics_created = 0
            for ch in SAMPLE_CHAPTERS:
                ch_id = (
                    await conn.execute(
                        text(
                            """
                            SELECT id::text FROM self_paced_chapters
                            WHERE lms_course_id = CAST(:cid AS uuid) AND chapter_order = :ord
                            LIMIT 1
                            """
                        ),
                        {"cid": course_id, "ord": ch["chapter_order"]},
                    )
                ).scalar_one_or_none()
                if not ch_id:
                    ch_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO self_paced_chapters (
                                    lms_course_id, chapter_order, title_ar, title_en,
                                    estimated_minutes, summary_ar, summary_en,
                                    process_steps_json, is_published
                                )
                                VALUES (
                                    CAST(:cid AS uuid), :ord, :tar, :ten,
                                    :mins, :sar, :sen, CAST(:steps AS jsonb), TRUE
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "cid": course_id,
                                "ord": ch["chapter_order"],
                                "tar": ch["title_ar"],
                                "ten": ch["title_en"],
                                "mins": ch["estimated_minutes"],
                                "sar": ch["summary_ar"],
                                "sen": ch["summary_en"],
                                "steps": json.dumps(ch["process_steps_json"]),
                            },
                        )
                    ).scalar_one()
                    chapters_created += 1

                for tp in ch["topics"]:
                    tp_exists = (
                        await conn.execute(
                            text(
                                """
                                SELECT id::text FROM self_paced_topics
                                WHERE chapter_id = CAST(:chid AS uuid) AND topic_order = :tord
                                LIMIT 1
                                """
                            ),
                            {"chid": ch_id, "tord": tp["topic_order"]},
                        )
                    ).scalar_one_or_none()
                    if not tp_exists:
                        await conn.execute(
                            text(
                                """
                                INSERT INTO self_paced_topics (
                                    chapter_id, topic_order, title_ar, title_en,
                                    body_markdown_ar, body_markdown_en,
                                    real_world_case_json,
                                    audio_file_path_ar, audio_file_path_en
                                )
                                VALUES (
                                    CAST(:chid AS uuid), :tord, :tar, :ten,
                                    :bar, :ben, CAST(:cjson AS jsonb),
                                    :aud_ar, :aud_en
                                )
                                """
                            ),
                            {
                                "chid": ch_id,
                                "tord": tp["topic_order"],
                                "tar": tp["title_ar"],
                                "ten": tp["title_en"],
                                "bar": tp["body_markdown_ar"],
                                "ben": tp["body_markdown_en"],
                                "cjson": json.dumps(tp["real_world_case_json"]),
                                "aud_ar": ar_audio_path if tp.get("seed_audio") else None,
                                "aud_en": en_audio_path if tp.get("seed_audio") else None,
                            },
                        )
                        topics_created += 1

            # 4. Seed 5-Question Mastery Final Quiz (`exam_templates` + `exam_template_questions`)
            tpl_id = (
                await conn.execute(
                    text("SELECT id::text FROM exam_templates WHERE code = :code LIMIT 1"),
                    {"code": SAMPLE_QUIZ_CODE},
                )
            ).scalar_one_or_none()
            if not tpl_id:
                tpl_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO exam_templates (
                                campus_id, subject_id, grade_id, academic_year_id, academic_term_id,
                                code, title_en, title_ar, instructions_en, instructions_ar,
                                generation_mode, blueprint_json, shuffle_questions, shuffle_options,
                                duration_minutes, total_marks, proctoring_config_json, status, created_by
                            )
                            VALUES (
                                CAST(:campus_id AS uuid), CAST(:sub_id AS uuid), CAST(:pid AS uuid),
                                CAST(:ay_id AS uuid), CAST(:term_id AS uuid),
                                :code,
                                'Mastery Final Quiz — Strategic Management & Executive Leadership',
                                'اختبار الإتقان النهائي — الإدارة الاستراتيجية والقيادة التنفيذية',
                                'Score 70% or higher to complete this course. Unlimited free retakes are enabled.',
                                'حقق نسبة 70% فأعلى لإتمام المقرر. الإعادة المجانية متاحة بلا حدود.',
                                'MANUAL',
                                '{"self_paced_mastery": true, "pass_percent": 70.0, "retakes_unlimited": true}'::jsonb,
                                FALSE, FALSE, 25, 100.00,
                                '{"require_fullscreen": false, "block_copy_paste": false, "max_tab_switches": 99, "webcam_interval_sec": 0, "ip_lock": false}'::jsonb,
                                'PUBLISHED', CAST(:tid AS uuid)
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "campus_id": campus_id,
                            "sub_id": subject_id,
                            "pid": program_id,
                            "ay_id": ay_id,
                            "term_id": term_id,
                            "code": SAMPLE_QUIZ_CODE,
                            "tid": teacher_id,
                        },
                    )
                ).scalar_one()

            existing_q_count = int(
                (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM exam_template_questions WHERE template_id = CAST(:tid AS uuid)"),
                        {"tid": tpl_id},
                    )
                ).scalar_one()
            )
            if existing_q_count == 0:
                for idx, q in enumerate(SAMPLE_MASTERY_QUESTIONS, start=1):
                    await conn.execute(
                        text(
                            """
                            INSERT INTO exam_template_questions (
                                template_id, version_code, sequence_order, marks,
                                question_type, prompt_en, prompt_ar,
                                options_json, correct_answer_json, difficulty, blooms_level
                            )
                            VALUES (
                                CAST(:tid AS uuid), 'A', :seq, 20.00,
                                'MCQ', :pen, :par,
                                CAST(:opts AS jsonb), CAST(:corr AS jsonb), 'MEDIUM', 'APPLY'
                            )
                            """
                        ),
                        {
                            "tid": tpl_id,
                            "seq": idx,
                            "pen": q["prompt_en"],
                            "par": q["prompt_ar"],
                            "opts": json.dumps(q["options"]),
                            "corr": json.dumps(
                                {
                                    "key": q["correct_key"],
                                    "explanation_ar": q["explanation_ar"],
                                    "explanation_en": q["explanation_en"],
                                }
                            ),
                        },
                    )

            await conn.execute(
                text(
                    """
                    UPDATE lms_courses
                    SET mastery_exam_template_id = CAST(:tpl_id AS uuid),
                        mastery_pass_percent = 70.00,
                        self_paced_retakes_unlimited = TRUE,
                        delivery_mode = 'BLENDED_HYBRID',
                        is_published = TRUE,
                        updated_at = NOW()
                    WHERE id = CAST(:cid AS uuid)
                    """
                ),
                {"tpl_id": tpl_id, "cid": course_id},
            )

            # 5. Ensure an upcoming Hybrid Live Stream Classroom session exists for the course
            live_exists = (
                await conn.execute(
                    text(
                        """
                        SELECT id::text FROM lms_live_sessions
                        WHERE course_id = CAST(:cid AS uuid) AND status IN ('LIVE', 'SCHEDULED')
                        LIMIT 1
                        """
                    ),
                    {"cid": course_id},
                )
            ).scalar_one_or_none()
            if not live_exists:
                now = datetime.now(timezone.utc)
                start_ts = now + timedelta(days=2)
                end_ts = start_ts + timedelta(hours=1, minutes=30)
                room_code = f"{safe_slug}-exec-strat-101"
                meet_url = f"https://meet.jit.si/{room_code}"
                await conn.execute(
                    text(
                        """
                        INSERT INTO lms_live_sessions (
                            campus_id, course_id, grade_id, subject_id,
                            host_teacher_id, teacher_id,
                            title_ar, title_en, provider, room_code,
                            meeting_url, join_url, scheduled_start, scheduled_end,
                            status, attendance_auto_sync
                        )
                        VALUES (
                            CAST(:campus_id AS uuid), CAST(:cid AS uuid), CAST(:pid AS uuid), CAST(:sub_id AS uuid),
                            CAST(:tid AS uuid), CAST(:tid AS uuid),
                            'جلسة النقاش والتطبيق التنفيذي المباشرة — الإدارة الاستراتيجية',
                            'Live Executive Coaching & Case Debrief — Strategic Management',
                            'JITSI_SELF_HOSTED', :room_code,
                            :url, :url, :st, :en,
                            'SCHEDULED', TRUE
                        )
                        """
                    ),
                    {
                        "campus_id": campus_id,
                        "cid": course_id,
                        "pid": program_id,
                        "sub_id": subject_id,
                        "tid": teacher_id,
                        "room_code": room_code,
                        "url": meet_url,
                        "st": start_ts,
                        "en": end_ts,
                    },
                )

        return {
            "course_id": course_id,
            "course_code": SAMPLE_COURSE_CODE,
            "template_id": tpl_id,
            "chapters_created": chapters_created,
            "topics_created": topics_created,
        }
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Seed starter Phase U2 Self-Paced + Blended course on a tenant DB.")
    parser.add_argument("--db-url", required=True, help="Async SQLAlchemy URL for the tenant database.")
    parser.add_argument("--slug", default="msu", help="Tenant slug for confined media directory.")
    args = parser.parse_args()
    res = asyncio.run(seed_starter_self_paced_course(args.db_url, tenant_slug=args.slug))
    print(json.dumps(res, indent=2))
