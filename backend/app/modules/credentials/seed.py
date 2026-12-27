"""Idempotent Phase U3 Starter Seeder for `tenant_msu` (never touches `tenant_alwaha`).

Seeds:
  1. Ensures Phase U2 starter course `EXEC-STRAT-101` exists.
  2. Companion Self-Paced Course `EXEC-FIN-102` (الإدارة المالية واتخاذ القرار / Financial Management & Decision Making):
       - 2 concise bilingual chapters (each with 2 topics + process loop pills)
       - 3-question bilingual Mastery Final Quiz (`MASTERY-EXEC-FIN-102`, 70% pass, unlimited free retakes)
  3. Active Stackable Program `MINI-MBA-EXEC`:
       - الماجستير المهني المصغر في الإدارة التنفيذية / Executive Mini-MBA in Strategic & Financial Leadership
       - Bundles `EXEC-STRAT-101` (order 1, required) + `EXEC-FIN-102` (order 2, required)
       - Auto-issues Program Certificate + Signed Letter of Confirmation on completion in ANY order.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.modules.lms.self_paced_seed import (
    SAMPLE_COURSE_CODE as STRAT_COURSE_CODE,
    seed_starter_self_paced_course,
)

FIN_SUBJECT_CODE = "FIN-102"
FIN_COURSE_CODE = "EXEC-FIN-102"
FIN_QUIZ_CODE = "MASTERY-EXEC-FIN-102"
MINI_MBA_PROGRAM_CODE = "MINI-MBA-EXEC"

FIN_CHAPTERS: list[dict[str, Any]] = [
    {
        "chapter_order": 1,
        "title_ar": "قراءة القوائم المالية وتحليل التدفقات النقدية",
        "title_en": "Reading Financial Statements & Cash Flow Analysis",
        "estimated_minutes": 18,
        "summary_ar": "فهم العلاقة بين قائمة الدخل والميزانية العمومية والتدفقات النقدية لاتخاذ قرارات تشغيلية سليمة.",
        "summary_en": "Connect the Income Statement, Balance Sheet, and Cash Flow Statement for disciplined executive decisions.",
        "process_steps_json": ["قياس / Measure", "تحليل / Analyze", "سيولة / Cash", "توازن / Balance"],
        "topics": [
            {
                "topic_order": 1,
                "title_ar": "الربحية المحاسبية مقابل التدفق النقدي التشغيلي",
                "title_en": "Accounting Profit vs. Operating Cash Flow",
                "body_markdown_ar": (
                    "قد تحقق المؤسسة أرباحاً محاسبية مرتفعة على الورق، ومع ذلك تواجه أزمة سيولة إذا تأخر تحصيل الذمم "
                    "المدينة. يراقب القائد المالي **التدفق النقدي التشغيلي** أسبوعياً لضمان الاستمرارية.\n\n"
                    "- راقب دورة التحويل النقدي ومعدل تحصيل الرسوم.\n"
                    "- افصل بين النفقات الرأسمالية (CAPEX) والنفقات التشغيلية (OPEX)."
                ),
                "body_markdown_en": (
                    "An organization can report strong paper profits yet face a liquidity crunch when receivables lag. "
                    "Effective leaders track **Operating Cash Flow** alongside accrual margins.\n\n"
                    "- Monitor the cash conversion cycle and tuition/receivable collection velocity.\n"
                    "- Distinguish clearly between capital investments (CAPEX) and recurring expenses (OPEX)."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: تحسين دورة التحصيل الجامعي",
                    "title_en": "Case Study: Optimizing Institutional Cash Conversion",
                    "scenario_ar": "عانت كلية خاصة من فجوة سيولة بداية كل فصل بسبب تأخر سداد الأقساط.",
                    "scenario_en": "A private college faced semester-start cash gaps due to delayed installment collections.",
                    "takeaway_ar": "تفعيل جدول الأقساط الإلكتروني والتذكير الآلي رفع السيولة المتاحة بنسبة 28%.",
                    "takeaway_en": "Automated installment schedules and digital reminders improved cash availability by 28%.",
                },
            },
            {
                "topic_order": 2,
                "title_ar": "النسب المالية الأساسية لصناع القرار",
                "title_en": "Core Financial Ratios for Executives",
                "body_markdown_ar": (
                    "تختصر النسب المالية صحة المؤسسة في أربعة مؤشرات رئيسية: **نسبة السيولة الجارية**، "
                    "**هامش التشغيل**، **العائد على الأصول (ROA)**، و**نسبة المديونية إلى حقوق الملكية**."
                ),
                "body_markdown_en": (
                    "Four ratios summarize institutional financial health: **Current Ratio**, "
                    "**Operating Margin**, **Return on Assets (ROA)**, and **Debt-to-Equity Ratio**."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: مقارنة كفاءة الفروع التعليمية",
                    "title_en": "Case Study: Benchmarking Multi-Campus Efficiency",
                    "scenario_ar": "قارنت الإدارة التنفيذية هامش التشغيل عبر ثلاثة فروع باستخدام مراكز التكلفة.",
                    "scenario_en": "Executive leadership benchmarked operating margins across three campuses using cost centers.",
                    "takeaway_ar": "إعادة توزيع الطاقة الاستيعابية للقاعات رفعت هامش التشغيل 6.5% دون زيادة الرسوم.",
                    "takeaway_en": "Rebalancing classroom utilization lifted operating margin by 6.5% without raising tuition.",
                },
            },
        ],
    },
    {
        "chapter_order": 2,
        "title_ar": "الموازنات التقديرية وتقييم القرارات الاستثمارية",
        "title_en": "Budgeting, Variance Control & Capital Decisions",
        "estimated_minutes": 20,
        "summary_ar": "إعداد موازنات واقعية ومقارنة المخطط بالفعلي وتقييم المشروعات الجديدة بمعايير صافي القيمة الحالية.",
        "summary_en": "Build disciplined operating budgets, track variances, and evaluate capital investments with NPV and ROI.",
        "process_steps_json": ["تقدير / Forecast", "اعتماد / Allocate", "مقارنة / Variance", "قرار / Invest"],
        "topics": [
            {
                "topic_order": 1,
                "title_ar": "تحليل الانحرافات (المخطط مقابل الفعلي)",
                "title_en": "Budget vs. Actual Variance Analysis",
                "body_markdown_ar": (
                    "تبدأ الحوكمة المالية الفعالة بمراجعة الانحرافات شهرياً لتحديد أسباب تجاوز المصروفات أو تباطؤ "
                    "الإيرادات قبل نهاية السنة المالية."
                ),
                "body_markdown_en": (
                    "Proactive financial governance reviews budget-versus-actual variances monthly so cost overruns "
                    "or revenue shortfalls are corrected well before fiscal year-end."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: ضبط نفقات المختبرات",
                    "title_en": "Case Study: Controlling Laboratory Operating Costs",
                    "scenario_ar": "أظهر تقرير الربع الأول انحرافاً بنسبة 14% في مستهلكات المختبرات.",
                    "scenario_en": "The Q1 report flagged a 14% variance in laboratory consumables.",
                    "takeaway_ar": "الشراء المجمع عبر عقود سنوية أعاد الإنفاق ضمن حدود الميزانية خلال ربعين.",
                    "takeaway_en": "Consolidated annual supplier contracts restored budget compliance within two quarters.",
                },
            },
            {
                "topic_order": 2,
                "title_ar": "تقييم المشروعات باستخدام NPV وفترة الاسترداد",
                "title_en": "Investment Appraisal: NPV & Payback Period",
                "body_markdown_ar": (
                    "يأخذ **صافي القيمة الحالية (NPV)** القيمة الزمنية للنقود بعين الاعتبار؛ ويُعد المشروع مجدياً "
                    "مالياً عندما يكون صافي القيمة الحالية موجباً (> 0) بعد خصم تكلفة رأس المال."
                ),
                "body_markdown_en": (
                    "**Net Present Value (NPV)** accounts for the time value of money; a capital initiative creates "
                    "economic value when its NPV is strictly positive (> 0) at the institutional hurdle rate."
                ),
                "real_world_case_json": {
                    "title_ar": "حالة عملية: الاستثمار في منصة التعلم الذاتي",
                    "title_en": "Case Study: Investing in a Digital Learning Studio",
                    "scenario_ar": "قيّمت الجامعة إنشاء استوديو إنتاج رقمي للمقررات الذاتية بتكلفة تأسيسية محددة.",
                    "scenario_en": "The university evaluated building an in-house digital course production studio.",
                    "takeaway_ar": "حقق المشروع فترة استرداد خلال 11 شهراً وصافي قيمة حالية موجباً على مدى 3 سنوات.",
                    "takeaway_en": "The studio achieved an 11-month payback period and strong positive 3-year NPV.",
                },
            },
        ],
    },
]

FIN_MASTERY_QUESTIONS: list[dict[str, Any]] = [
    {
        "prompt_ar": "لماذا يراقب القادة الماليون التدفق النقدي التشغيلي إلى جانب صافي الربح المحاسبي؟",
        "prompt_en": "Why do financial leaders monitor Operating Cash Flow alongside net accounting profit?",
        "options": [
            {"key": "A", "label_ar": "لأن الأرباح المحاسبية قد لا تعكس السيولة الفعلية المتاحة إذا تأخر تحصيل الذمم", "label_en": "Because accounting profit may not reflect actual liquidity when receivables are delayed"},
            {"key": "B", "label_ar": "لأن التدفق النقدي يلغي الحاجة إلى إعداد الميزانية العمومية", "label_en": "Because cash flow eliminates the need for a Balance Sheet"},
            {"key": "C", "label_ar": "لأنهما دائماً متطابقان تماماً في كل شهر", "label_en": "Because both figures are always identical every month"},
        ],
        "correct_key": "A",
        "explanation_ar": "تأخر التحصيل قد يسبب أزمة سيولة حتى مع وجود أرباح دفترية.",
        "explanation_en": "Delayed collections can trigger liquidity pressure even when accrual profit is positive.",
    },
    {
        "prompt_ar": "متى يُعد المشروع الاستثماري مجدياً وفق معيار صافي القيمة الحالية (NPV)؟",
        "prompt_en": "When is an investment project financially value-creating under the Net Present Value (NPV) rule?",
        "options": [
            {"key": "A", "label_ar": "عندما يكون NPV أقل من الصفر", "label_en": "When NPV is negative (< 0)"},
            {"key": "B", "label_ar": "عندما يكون NPV موجباً (> 0) بعد خصم تكلفة رأس المال", "label_en": "When NPV is positive (> 0) at the required discount rate"},
            {"key": "C", "label_ar": "عند تجاهل القيمة الزمنية للنقود", "label_en": "When the time value of money is ignored"},
        ],
        "correct_key": "B",
        "explanation_ar": "NPV الموجب يعني أن العوائد المخصومة تفوق تكلفة الاستثمار وتكلفة رأس المال.",
        "explanation_en": "A positive NPV confirms discounted inflows exceed the investment outlay and cost of capital.",
    },
    {
        "prompt_ar": "ما الفائدة الأساسية من المراجعة الشهرية لانحرافات الموازنة (المخطط مقابل الفعلي)؟",
        "prompt_en": "What is the main benefit of monthly Budget vs. Actual variance reviews?",
        "options": [
            {"key": "A", "label_ar": "اكتشاف تجاوزات الإنفاق أو تباطؤ الإيرادات مبكراً وتصحيح المسار قبل نهاية العام", "label_en": "Detecting cost overruns or revenue gaps early to course-correct before year-end"},
            {"key": "B", "label_ar": "إلغاء جميع مراكز التكلفة", "label_en": "Eliminating all cost centers"},
            {"key": "C", "label_ar": "الانتظار حتى إغلاق السنة المالية لاتخاذ أول إجراء", "label_en": "Waiting until fiscal year-end before taking action"},
        ],
        "correct_key": "A",
        "explanation_ar": "المراجعة الدورية للانحرافات تتيح تدخلاً تصحيحياً فورياً.",
        "explanation_en": "Monthly variance tracking enables timely corrective governance before small gaps compound.",
    },
]


async def seed_msu_stackable_program_u3(
    tenant_db_url: str,
    *,
    tenant_slug: str = "msu",
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Idempotently seeds EXEC-FIN-102 + MINI-MBA-EXEC bundling EXEC-STRAT-101 & EXEC-FIN-102 on `tenant_msu`."""
    # Ensure Phase U2 starter course exists first
    strat_info = await seed_starter_self_paced_course(
        tenant_db_url, tenant_slug=tenant_slug, media_root=media_root
    )
    strat_course_id = strat_info["course_id"]

    engine = create_async_engine(
        tenant_db_url,
        pool_size=1,
        max_overflow=0,
        connect_args={"statement_cache_size": 0},
    )
    try:
        async with engine.begin() as conn:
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
            teacher_id = (
                await conn.execute(text("SELECT id::text FROM users ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one_or_none()
            ay_id = (
                await conn.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
            ).scalar_one_or_none()
            term_id = (
                await conn.execute(text("SELECT id::text FROM academic_terms ORDER BY start_date ASC LIMIT 1"))
            ).scalar_one_or_none()

            # 1. Companion Subject FIN-102
            subject_id = (
                await conn.execute(
                    text("SELECT id::text FROM subjects_courses WHERE code = :code LIMIT 1"),
                    {"code": FIN_SUBJECT_CODE},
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
                                'Financial Management & Decision Making',
                                'الإدارة المالية واتخاذ القرار',
                                3.00,
                                'Applied corporate & institutional financial management, cash flow discipline, budgeting, and NPV appraisal.',
                                'الإدارة المالية التطبيقية وتحليل التدفقات النقدية والموازنات وتقييم المشروعات الاستثمارية.',
                                '#0F766E'
                            )
                            RETURNING id::text
                            """
                        ),
                        {"pid": program_id, "code": FIN_SUBJECT_CODE},
                    )
                ).scalar_one()

            # 2. Companion Self-Paced Course EXEC-FIN-102
            fin_course_id = (
                await conn.execute(
                    text("SELECT id::text FROM lms_courses WHERE code = :code LIMIT 1"),
                    {"code": FIN_COURSE_CODE},
                )
            ).scalar_one_or_none()
            if not fin_course_id:
                fin_course_id = (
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
                                'الإدارة المالية واتخاذ القرار',
                                'Financial Management & Decision Making',
                                'مقرر ذاتي مركز يؤهل القادة التنفيذيين لقراءة القوائم المالية، ضبط التدفقات النقدية والموازنات، وتقييم القرارات الاستثمارية.',
                                'Focused self-paced executive course covering financial statements, cash flow discipline, variance control, and NPV capital decisions.',
                                TRUE, 'ALL_LESSONS_AND_ASSESSMENTS',
                                'SELF_PACED_CHAPTERS', 10.00, TRUE,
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
                            "code": FIN_COURSE_CODE,
                        },
                    )
                ).scalar_one()

            # 3. Seed 2 Chapters & 4 Topics for EXEC-FIN-102
            for ch in FIN_CHAPTERS:
                ch_id = (
                    await conn.execute(
                        text(
                            """
                            SELECT id::text FROM self_paced_chapters
                            WHERE lms_course_id = CAST(:cid AS uuid) AND chapter_order = :ord
                            LIMIT 1
                            """
                        ),
                        {"cid": fin_course_id, "ord": ch["chapter_order"]},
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
                                "cid": fin_course_id,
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
                                "tord": tp["topic_order"],
                                "tar": tp["title_ar"],
                                "ten": tp["title_en"],
                                "bar": tp["body_markdown_ar"],
                                "ben": tp["body_markdown_en"],
                                "cjson": json.dumps(tp["real_world_case_json"]),
                            },
                        )

            # 4. Seed 3-Question Mastery Quiz for EXEC-FIN-102
            tpl_id = (
                await conn.execute(
                    text("SELECT id::text FROM exam_templates WHERE code = :code LIMIT 1"),
                    {"code": FIN_QUIZ_CODE},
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
                                'Mastery Final Quiz — Financial Management & Decision Making',
                                'اختبار الإتقان النهائي — الإدارة المالية واتخاذ القرار',
                                'Score 70% or higher to earn your verifiable Course Certificate.',
                                'حقق نسبة 70% فأعلى لإصدار شهادة المقرر الموثقة فوراً.',
                                'MANUAL',
                                '{"self_paced_mastery": true, "pass_percent": 70.0, "retakes_unlimited": true}'::jsonb,
                                FALSE, FALSE, 20, 90.00,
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
                            "code": FIN_QUIZ_CODE,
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
                for idx, q in enumerate(FIN_MASTERY_QUESTIONS, start=1):
                    await conn.execute(
                        text(
                            """
                            INSERT INTO exam_template_questions (
                                template_id, version_code, sequence_order, marks,
                                question_type, prompt_en, prompt_ar,
                                options_json, correct_answer_json, difficulty, blooms_level
                            )
                            VALUES (
                                CAST(:tid AS uuid), 'A', :seq, 30.00,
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
                        is_published = TRUE,
                        updated_at = NOW()
                    WHERE id = CAST(:cid AS uuid)
                    """
                ),
                {"tpl_id": tpl_id, "cid": fin_course_id},
            )

            # 5. Seed Active Stackable Program MINI-MBA-EXEC bundling EXEC-STRAT-101 + EXEC-FIN-102
            stack_prog_id = (
                await conn.execute(
                    text("SELECT id::text FROM stackable_credential_programs WHERE code = :code LIMIT 1"),
                    {"code": MINI_MBA_PROGRAM_CODE},
                )
            ).scalar_one_or_none()
            if not stack_prog_id:
                stack_prog_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO stackable_credential_programs (
                                code, program_type, title_ar, title_en,
                                description_ar, description_en, badge_color,
                                estimated_total_hours, auto_issue_on_completion,
                                include_confirmation_letter, is_active
                            )
                            VALUES (
                                :code, 'MINI_MBA',
                                'الماجستير المهني المصغر في الإدارة التنفيذية',
                                'Executive Mini-MBA in Strategic & Financial Leadership',
                                'برنامج مهني تراكمي يجمع بين الإدارة الاستراتيجية والإدارة المالية واتخاذ القرار. تُصدر شهادة الماجستير المهني المصغر وخطاب التأكيد الموقّع بالدرجات تلقائياً فور اجتياز المقررين بأي ترتيب.',
                                'A stackable executive credential bundling Strategic Leadership and Financial Management. Automatically issues your Executive Mini-MBA Certificate and Signed Score Confirmation Letter upon passing both courses in any order.',
                                'amber', 22.00, TRUE, TRUE, TRUE
                            )
                            RETURNING id::text
                            """
                        ),
                        {"code": MINI_MBA_PROGRAM_CODE},
                    )
                ).scalar_one()

            for sort_ord, cid in ((1, strat_course_id), (2, fin_course_id)):
                await conn.execute(
                    text(
                        """
                        INSERT INTO stackable_program_courses (program_id, lms_course_id, sort_order, is_required)
                        VALUES (CAST(:pid AS uuid), CAST(:cid AS uuid), :ord, TRUE)
                        ON CONFLICT (program_id, lms_course_id) DO UPDATE
                        SET sort_order = EXCLUDED.sort_order, is_required = TRUE
                        """
                    ),
                    {"pid": stack_prog_id, "cid": cid, "ord": sort_ord},
                )

            return {
                "strat_course_id": strat_course_id,
                "strat_course_code": STRAT_COURSE_CODE,
                "fin_course_id": fin_course_id,
                "fin_course_code": FIN_COURSE_CODE,
                "program_id": stack_prog_id,
                "program_code": MINI_MBA_PROGRAM_CODE,
            }
    finally:
        await engine.dispose()


if __name__ == "__main__":
    import os
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m app.modules.credentials.seed <tenant_db_url> [tenant_slug]")
        sys.exit(1)
    url = sys.argv[1]
    slug = sys.argv[2] if len(sys.argv) > 2 else "msu"
    res = asyncio.run(seed_msu_stackable_program_u3(url, tenant_slug=slug))
    print(json.dumps(res, indent=2, ensure_ascii=False))
