"""Bilingual (AR/EN) Online Learning Suite seed fixtures spanning Pre-0 through Post-College.

Provides idempotent PostgreSQL 16 seed helpers (PgBouncer-safe) and pure-Python
fixture catalogs for both pilot institutions:
- `future-academy-ye` (PRIVATE full continuum: Pre-0 -> Primary -> Prep -> Secondary -> College -> Post-College)
- `sanaa-public-01` (PUBLIC / Hybrid Campus Edge with `offline_bundle_enabled=True` & `is_downloadable=True`)
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from app.modules.lms.domain import validate_live_meeting_url, validate_lms_media_url


@dataclass(frozen=True)
class SeedLessonSpec:
    sequence_order: int
    title_ar: str
    title_en: str
    lesson_type: str
    content_media_path: str | None  # relative to /media/<tenant_slug>/
    external_url: str | None
    duration_seconds: int
    is_downloadable: bool
    transcript_ar: str
    transcript_en: str


@dataclass(frozen=True)
class SeedModuleSpec:
    sequence_order: int
    title_ar: str
    title_en: str
    summary_ar: str
    summary_en: str
    lessons: tuple[SeedLessonSpec, ...]


@dataclass(frozen=True)
class SeedQuestionSpec:
    topic: str
    bloom_level: str
    difficulty: str
    question_type: str
    prompt_ar: str
    prompt_en: str
    options: list[dict[str, str]]
    correct_answer: dict[str, Any]
    explanation_ar: str
    explanation_en: str
    default_points: str


@dataclass(frozen=True)
class SeedCourseSpec:
    code: str
    stage_code: str
    grade_code: str
    subject_code: str
    subject_name_ar: str
    subject_name_en: str
    title_ar: str
    title_en: str
    description_ar: str
    description_en: str
    cover_image_path: str
    completion_rule: str
    offline_bundle_enabled: bool
    modules: tuple[SeedModuleSpec, ...]
    questions: tuple[SeedQuestionSpec, ...]
    assessment_type: str
    assessment_title_ar: str
    assessment_title_en: str
    assignment_title_ar: str
    assignment_title_en: str
    rubric_criteria: list[dict[str, Any]]
    live_provider: str
    live_title_ar: str
    live_title_en: str
    live_meeting_url: str
    discussion_title_ar: str
    discussion_title_en: str
    discussion_body: str
    certificate_title_ar: str
    certificate_title_en: str


def build_pilot_lms_catalog(tenant_slug: str) -> tuple[SeedCourseSpec, ...]:
    """Return a deterministic, tenant-scoped Pre-0 through Post-College bilingual LMS catalog."""
    is_hybrid_edge = tenant_slug == "sanaa-public-01"
    offline_default = is_hybrid_edge

    courses: tuple[SeedCourseSpec, ...] = (
        # 1. PRE_K (Pre-0 / Nursery)
        SeedCourseSpec(
            code="LMS-PRE0-AR101",
            stage_code="PRE_K",
            grade_code="PRE0",
            subject_code="SUB-PRE0-AR",
            subject_name_ar="الحروف والأصوات المبكرة",
            subject_name_en="Early Arabic Phonics & Play",
            title_ar="رحلة الحروف والألوان (تمهيدي مبكر)",
            title_en="Letters & Colors Journey (Pre-0)",
            description_ar="مساق تفاعلي صوتي ومرئي لتأسيس النطق والتمييز البصري لمرحلة الحضانة والتمهيدي المبكر.",
            description_en="Audio-visual interactive phonics course introducing early letter recognition for Pre-0 learners.",
            cover_image_path="lms/covers/pre0-phonics.webp",
            completion_rule="ALL_LESSONS",
            offline_bundle_enabled=True,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: الأصوات والألوان",
                    title_en="Unit 1: Sounds and Colors",
                    summary_ar="التعرف على الحروف الأولى عبر القصص الصوتية.",
                    summary_en="Introducing first letters through audio stories.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="أغنية حرف الألف والباء",
                            title_en="Alif & Ba Phonics Song",
                            lesson_type="AUDIO",
                            content_media_path="lms/pre0/alif-ba-song.mp3",
                            external_url=None,
                            duration_seconds=240,
                            is_downloadable=True,
                            transcript_ar="ألف أرنب يجري يلعب، باء بطة تسبح في الماء.",
                            transcript_en="Alif for Arnab (rabbit), Ba for Batta (duck).",
                        ),
                        SeedLessonSpec(
                            sequence_order=2,
                            title_ar="بطاقات الألوان التفاعلية",
                            title_en="Interactive Color Flashcards",
                            lesson_type="SCORM_H5P",
                            content_media_path="lms/pre0/color-cards-h5p.zip",
                            external_url=None,
                            duration_seconds=360,
                            is_downloadable=True,
                            transcript_ar="اضغط على اللون الأحمر ثم استمع للنطق الصحيح.",
                            transcript_en="Tap red and listen to the bilingual pronunciation.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Early Phonics",
                    bloom_level="REMEMBER",
                    difficulty="EASY",
                    question_type="TRUE_FALSE",
                    prompt_ar="تبدأ كلمة (أرنب) بحرف الألف.",
                    prompt_en="The Arabic word 'Arnab' starts with the letter Alif.",
                    options=[],
                    correct_answer={"value": True},
                    explanation_ar="نعم، أرنب يبدأ بحرف الألف (أ).",
                    explanation_en="Yes, Arnab begins with Alif.",
                    default_points="2.00",
                ),
            ),
            assessment_type="PRACTICE",
            assessment_title_ar="نشاط تمييز الحروف والأصوات",
            assessment_title_en="Early Letter Recognition Practice",
            assignment_title_ar="تسجيل صوتي لقراءة 3 كلمات",
            assignment_title_en="Voice Recording: Read 3 Words",
            rubric_criteria=[
                {"criterion_ar": "وضوح النطق", "criterion_en": "Pronunciation clarity", "max_points": 50},
                {"criterion_ar": "تطابق الحرف", "criterion_en": "Letter recognition", "max_points": 50},
            ],
            live_provider="JITSI",
            live_title_ar="حلقة القصة الصباحية المباشرة",
            live_title_en="Morning Live Story Circle",
            live_meeting_url=f"https://meet.jit.si/{tenant_slug}-pre0-story-circle",
            discussion_title_ar="ملاحظات أولياء الأمور حول نشاط النطق",
            discussion_title_en="Parent Notes on Phonics Practice",
            discussion_body="شاركونا أبرز الكلمات التي أتقنها أطفالكم هذا الأسبوع / Share your child's favorite words this week.",
            certificate_title_ar="شهادة إتمام التمهيدي المبكر في الحروف",
            certificate_title_en="Pre-0 Early Phonics Completion Certificate",
        ),
        # 2. PRIMARY (Grade 4)
        SeedCourseSpec(
            code="LMS-G4-MATH201",
            stage_code="PRIMARY",
            grade_code="G4",
            subject_code="SUB-G4-MATH",
            subject_name_ar="الرياضيات — الصف الرابع",
            subject_name_en="Grade 4 Mathematics",
            title_ar="الكسور والهندسة الأساسية (الصف الرابع)",
            title_en="Fractions & Core Geometry (Grade 4)",
            description_ar="شرح مبسط للكسور الاعتيادية والمساحات مع تدريبات قابلة للتنزيل على خادم الفرع.",
            description_en="Structured primary math curriculum covering fractions and area with offline campus downloads.",
            cover_image_path="lms/covers/g4-math.webp",
            completion_rule="ALL_LESSONS_AND_ASSESSMENTS",
            offline_bundle_enabled=True,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: الكسور المتكافئة",
                    title_en="Unit 1: Equivalent Fractions",
                    summary_ar="فهم البسط والمقام وتمثيل الكسور المتكافئة.",
                    summary_en="Understanding numerator, denominator, and equivalent fractions.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="فيديو: كيف نكتشف الكسور المتكافئة؟",
                            title_en="Video: Discovering Equivalent Fractions",
                            lesson_type="VIDEO",
                            content_media_path="lms/g4/equivalent-fractions.mp4",
                            external_url=None,
                            duration_seconds=540,
                            is_downloadable=True,
                            transcript_ar="عندما نضرب البسط والمقام في نفس العدد نحصل على كسر مكافئ.",
                            transcript_en="Multiplying numerator and denominator by the same nonzero number produces an equivalent fraction.",
                        ),
                        SeedLessonSpec(
                            sequence_order=2,
                            title_ar="ورقة عمل الكسور (PDF)",
                            title_en="Fractions Practice Sheet (PDF)",
                            lesson_type="DOCUMENT",
                            content_media_path="lms/g4/fractions-worksheet.pdf",
                            external_url=None,
                            duration_seconds=300,
                            is_downloadable=True,
                            transcript_ar="أكمل التمارين من 1 إلى 10 في دفتر الرياضيات.",
                            transcript_en="Complete exercises 1 through 10 in your workbook.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Equivalent Fractions",
                    bloom_level="UNDERSTAND",
                    difficulty="EASY",
                    question_type="MCQ_SINGLE",
                    prompt_ar="أي كسر يكافئ الكسر 1/2؟",
                    prompt_en="Which fraction is equivalent to 1/2?",
                    options=[
                        {"id": "A", "label_ar": "2/4", "label_en": "2/4"},
                        {"id": "B", "label_ar": "2/5", "label_en": "2/5"},
                        {"id": "C", "label_ar": "3/4", "label_en": "3/4"},
                    ],
                    correct_answer={"option_id": "A"},
                    explanation_ar="بضرب البسط والمقام في 2 نحصل على 2/4.",
                    explanation_en="Multiply both numerator and denominator by 2 to get 2/4.",
                    default_points="5.00",
                ),
            ),
            assessment_type="QUIZ",
            assessment_title_ar="اختبار قصير: الكسور المتكافئة",
            assessment_title_en="Quiz 1: Equivalent Fractions",
            assignment_title_ar="مشروع تقسيم البيتزا بالكسور",
            assignment_title_en="Fraction Pizza Partition Project",
            rubric_criteria=[
                {"criterion_ar": "صحة الحسابات", "criterion_en": "Calculation accuracy", "max_points": 60},
                {"criterion_ar": "التمثيل البصري", "criterion_en": "Visual representation", "max_points": 40},
            ],
            live_provider="BIGBLUEBUTTON",
            live_title_ar="حصة مراجعة الكسور التفاعلية",
            live_title_en="Interactive Fractions Review Session",
            live_meeting_url=f"https://bbb.school-erp.edu/{tenant_slug}/g4-math-live",
            discussion_title_ar="اسأل المعلم حول تبسيط الكسور",
            discussion_title_en="Ask the Teacher: Simplifying Fractions",
            discussion_body="اكتب أي مسألة واجهت فيها صعوبة في الوحدة الأولى.",
            certificate_title_ar="شهادة إتقان الكسور — الصف الرابع",
            certificate_title_en="Grade 4 Fractions Mastery Certificate",
        ),
        # 3. PREP (Grade 8)
        SeedCourseSpec(
            code="LMS-G8-SCI301",
            stage_code="PREP",
            grade_code="G8",
            subject_code="SUB-G8-SCI",
            subject_name_ar="العلوم المتكاملة — الصف الثامن",
            subject_name_en="Grade 8 Integrated Science",
            title_ar="الطاقة والمادة والتفاعلات الكيميائية (ثامن إعدادي)",
            title_en="Matter, Energy & Chemical Reactions (Grade 8)",
            description_ar="مختبرات افتراضية وشرائح تفاعلية تشرح الجدول الدوري وقانون حفظ الكتلة.",
            description_en="Virtual labs and slide decks explaining the periodic table and conservation of mass.",
            cover_image_path="lms/covers/g8-science.webp",
            completion_rule="ALL_LESSONS_AND_ASSESSMENTS",
            offline_bundle_enabled=offline_default,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: الذرة والجدول الدوري",
                    title_en="Unit 1: Atoms and the Periodic Table",
                    summary_ar="تركيب الذرة والعناصر الكيميائية الأساسية.",
                    summary_en="Atomic structure and foundational chemical elements.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="عرض شرائح: تركيب الذرة",
                            title_en="Slide Deck: Atomic Structure",
                            lesson_type="SLIDE",
                            content_media_path="lms/g8/atomic-structure.pptx",
                            external_url=None,
                            duration_seconds=480,
                            is_downloadable=True,
                            transcript_ar="تتكون الذرة من نواة تحوي بروتونات موجبة ونيوترونات متعادلة وتدور حولها الإلكترونات.",
                            transcript_en="An atom consists of a nucleus with protons and neutrons surrounded by electrons.",
                        ),
                        SeedLessonSpec(
                            sequence_order=2,
                            title_ar="محاكاة معملية خارجية للذرات",
                            title_en="External Interactive Atom Simulator",
                            lesson_type="LINK",
                            content_media_path=None,
                            external_url="https://phet.colorado.edu/en/simulations/build-an-atom",
                            duration_seconds=600,
                            is_downloadable=False,
                            transcript_ar="استخدم المحاكاة لبناء ذرة الكربون والنيتروجين.",
                            transcript_en="Use the simulator to construct Carbon and Nitrogen atoms.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Periodic Table",
                    bloom_level="APPLY",
                    difficulty="MEDIUM",
                    question_type="MATCHING",
                    prompt_ar="طابق كل عنصر برمزه الكيميائي الصحيح.",
                    prompt_en="Match each element with its chemical symbol.",
                    options=[
                        {"id": "Oxygen", "label_ar": "الأكسجين", "label_en": "Oxygen"},
                        {"id": "Sodium", "label_ar": "الصوديوم", "label_en": "Sodium"},
                    ],
                    correct_answer={"pairs": {"Oxygen": "O", "Sodium": "Na"}},
                    explanation_ar="رمز الأكسجين O ورمز الصوديوم Na.",
                    explanation_en="Oxygen is O and Sodium is Na.",
                    default_points="6.00",
                ),
            ),
            assessment_type="MIDTERM",
            assessment_title_ar="الاختبار النصفي: الكيمياء الأساسية",
            assessment_title_en="Midterm Exam: Foundational Chemistry",
            assignment_title_ar="تقرير تجربة قانون حفظ الكتلة",
            assignment_title_en="Conservation of Mass Lab Report",
            rubric_criteria=[
                {"criterion_ar": "الفرضية والمنهجية", "criterion_en": "Hypothesis & Method", "max_points": 40},
                {"criterion_ar": "تحليل البيانات", "criterion_en": "Data Analysis", "max_points": 60},
            ],
            live_provider="JITSI",
            live_title_ar="جلسة المختبر الافتراضي الأسبوعية",
            live_title_en="Weekly Virtual Lab Walkthrough",
            live_meeting_url=f"https://meet.jit.si/{tenant_slug}-g8-science-lab",
            discussion_title_ar="مناقشة رموز العناصر الانتقالية",
            discussion_title_en="Discussing Transition Metal Symbols",
            discussion_body="لماذا يأخذ الصوديوم الرمز Na والحديد Fe؟ ناقشوا الإجابة مع زملائكم.",
            certificate_title_ar="شهادة إتمام العلوم المتكاملة — الصف الثامن",
            certificate_title_en="Grade 8 Integrated Science Certificate",
        ),
        # 4. SECONDARY (Grade 12)
        SeedCourseSpec(
            code="LMS-G12-PHYS401",
            stage_code="SECONDARY",
            grade_code="G12",
            subject_code="SUB-G12-PHYS",
            subject_name_ar="الفيزياء — الثالث الثانوي",
            subject_name_en="Grade 12 Physics",
            title_ar="الميكانيكا والكهرومغناطيسية (الثالث الثانوي)",
            title_en="Mechanics & Electromagnetism (Grade 12)",
            description_ar="تأهيل شامل للثانوية العامة مع بنك أسئلة مصنف وفق هرم بلوم ومحاضرات مسجلة.",
            description_en="Comprehensive Grade 12 Physics preparation with Bloom-indexed question banks and recorded lectures.",
            cover_image_path="lms/covers/g12-physics.webp",
            completion_rule="MIN_SCORE_THRESHOLD",
            offline_bundle_enabled=True,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: قوانين نيوتن والزخم",
                    title_en="Unit 1: Newton's Laws and Momentum",
                    summary_ar="تحليل القوى والتصادمات المرنة وغير المرنة.",
                    summary_en="Force decomposition and elastic vs. inelastic collisions.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="شرح نصي تفاعلي: حفظ كمية التحرك",
                            title_en="Rich Lesson: Conservation of Momentum",
                            lesson_type="TEXT_RICH",
                            content_media_path="lms/g12/momentum-notes.pdf",
                            external_url=None,
                            duration_seconds=720,
                            is_downloadable=True,
                            transcript_ar="في النظام المعزول يكون مجموع الزخم قبل التصادم مساوياً لمجموعه بعد التصادم.",
                            transcript_en="In an isolated system, total momentum before collision equals total momentum after collision.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Electromagnetism",
                    bloom_level="ANALYZE",
                    difficulty="HARD",
                    question_type="MCQ_MULTI",
                    prompt_ar="اختر جميع العوامل التي تزيد شدة المجال المغناطيسي في ملف لولبي.",
                    prompt_en="Select all factors that increase the magnetic field inside a solenoid.",
                    options=[
                        {"id": "A", "label_ar": "زيادة شدة التيار", "label_en": "Increasing current"},
                        {"id": "B", "label_ar": "زيادة عدد اللفات لكل وحدة طول", "label_en": "Increasing turns per unit length"},
                        {"id": "C", "label_ar": "تقليل النفاذية المغناطيسية للقلب", "label_en": "Reducing core permeability"},
                    ],
                    correct_answer={"option_ids": ["A", "B"]},
                    explanation_ar="تتناسب B طردياً مع النفاذية وعدد اللفات لكل متر وشدة التيار.",
                    explanation_en="B = mu * n * I increases with both current and turn density.",
                    default_points="8.00",
                ),
                SeedQuestionSpec(
                    topic="Mechanics",
                    bloom_level="REMEMBER",
                    difficulty="MEDIUM",
                    question_type="SHORT_ANSWER",
                    prompt_ar="ما وحدة قياس القوة في النظام الدولي؟",
                    prompt_en="What is the SI unit of force?",
                    options=[],
                    correct_answer={"accepted": ["newton", "n", "نيوتن"]},
                    explanation_ar="وحدة القوة هي النيوتن (N).",
                    explanation_en="Force is measured in Newtons (N).",
                    default_points="4.00",
                ),
            ),
            assessment_type="FINAL",
            assessment_title_ar="الاختبار النهائي التجريبي للثانوية — الفيزياء",
            assessment_title_en="Grade 12 Physics Mock Final Exam",
            assignment_title_ar="حل مسائل التصادم المرن في بعدين",
            assignment_title_en="2D Elastic Collision Problem Set",
            rubric_criteria=[
                {"criterion_ar": "تحليل المتجهات", "criterion_en": "Vector decomposition", "max_points": 50},
                {"criterion_ar": "دقة الوحدات والناتج", "criterion_en": "Units & final result", "max_points": 50},
            ],
            live_provider="ZOOM",
            live_title_ar="مراجعة ليلة الامتحان المباشرة — فيزياء 12",
            live_title_en="Live Pre-Exam Physics Q&A",
            live_meeting_url=f"https://zoom.us/j/{tenant_slug}-g12-physics",
            discussion_title_ar="تجمع أسئلة الاختبارات الوزارية السابقة",
            discussion_title_en="Past Ministry Exam Questions Thread",
            discussion_body="أرفقوا رقم السؤال وسنة الامتحان لنناقش خطوات الحل خطوة بخطوة.",
            certificate_title_ar="شهادة إتمام مساق الفيزياء — الثالث الثانوي",
            certificate_title_en="Grade 12 Physics Completion Certificate",
        ),
        # 5. COLLEGE (COL-Y2)
        SeedCourseSpec(
            code="LMS-COL2-CS204",
            stage_code="COLLEGE",
            grade_code="COL-Y2",
            subject_code="SUB-COL-CS204",
            subject_name_ar="هياكل البيانات والخوارزميات",
            subject_name_en="Data Structures & Algorithms",
            title_ar="هياكل البيانات وتحليل الخوارزميات (بكالوريوس سنة ثانية)",
            title_en="Data Structures & Algorithm Analysis (College Year 2)",
            description_ar="مساق جامعي يغطي الأشجار المتوازنة والرسوم البيانية وتحليل التعقيد الزمني.",
            description_en="Undergraduate computer science course covering balanced trees, graphs, and asymptotic complexity.",
            cover_image_path="lms/covers/col-dsa.webp",
            completion_rule="ALL_LESSONS_AND_ASSESSMENTS",
            offline_bundle_enabled=offline_default,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: تحليل التعقيد والأشجار",
                    title_en="Module 1: Asymptotic Analysis & Trees",
                    summary_ar="تحليل Big-O وتطبيقات أشجار البحث الثنائية.",
                    summary_en="Big-O notation and binary search tree implementations.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="محاضرة مرئية: أشجار AVL والدوران",
                            title_en="Lecture Video: AVL Trees & Rotations",
                            lesson_type="VIDEO",
                            content_media_path="lms/col-y2/avl-trees-lecture.mp4",
                            external_url=None,
                            duration_seconds=1800,
                            is_downloadable=True,
                            transcript_ar="تحافظ شجرة AVL على ارتفاع لوغاريتمي عبر عمليات الدوران الأحادي والمزدوج.",
                            transcript_en="AVL trees maintain O(log n) height via single and double rotations.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Graph Algorithms",
                    bloom_level="EVALUATE",
                    difficulty="HARD",
                    question_type="ESSAY",
                    prompt_ar="قارن بين خوارزمية Dijkstra و Bellman-Ford عند وجود أوزان سالبة في الرسم البياني.",
                    prompt_en="Evaluate Dijkstra vs. Bellman-Ford when graphs contain negative edge weights.",
                    options=[],
                    correct_answer={"rubric_keywords": ["negative cycle", "relaxation", "greedy"]},
                    explanation_ar="خوارزمية Dijkstra تفترض أوزاناً غير سالبة، بينما تكتشف Bellman-Ford الدورات السالبة.",
                    explanation_en="Dijkstra requires non-negative weights, whereas Bellman-Ford handles negative weights and detects negative cycles.",
                    default_points="15.00",
                ),
            ),
            assessment_type="MIDTERM",
            assessment_title_ar="امتحان منتصف الفصل: الأشجار والرسوم البيانية",
            assessment_title_en="Midterm Assessment: Trees & Graphs",
            assignment_title_ar="تطبيق عملي: خوارزمية أقصر مسار",
            assignment_title_en="Lab Assignment: Shortest Path Engine",
            rubric_criteria=[
                {"criterion_ar": "التعقيد الزمني", "criterion_en": "Time complexity", "max_points": 40},
                {"criterion_ar": "اختبارات الوحدات", "criterion_en": "Unit test coverage", "max_points": 30},
                {"criterion_ar": "جودة التوثيق", "criterion_en": "Documentation quality", "max_points": 30},
            ],
            live_provider="TEAMS",
            live_title_ar="ساعة مكتبية ومراجعة الكود المباشرة",
            live_title_en="Live Office Hours & Code Walkthrough",
            live_meeting_url=f"https://teams.microsoft.com/l/meetup-join/{tenant_slug}-cs204",
            discussion_title_ar="مناقشة بنية B-Tree في قواعد بيانات PostgreSQL",
            discussion_title_en="Discussion: B-Trees Inside PostgreSQL",
            discussion_body="كيف تستفيد فهارس PostgreSQL من بنية B+Tree لتقليل عمليات القراءة من القرص؟",
            certificate_title_ar="شهادة إتمام مساق هياكل البيانات الجامعي",
            certificate_title_en="University Data Structures Course Certificate",
        ),
        # 6. POSTGRAD (PG-MSC)
        SeedCourseSpec(
            code="LMS-PG-RES701",
            stage_code="POSTGRAD",
            grade_code="PG-MSC",
            subject_code="SUB-PG-RES701",
            subject_name_ar="مناهج البحث المتقدم والإحصاء التطبيقي",
            subject_name_en="Advanced Research Methods & Applied Statistics",
            title_ar="تصميم الأبحاث المحكمة والتحليل الكمي (الماجستير)",
            title_en="Peer-Reviewed Research Design & Quantitative Methods (MSc)",
            description_ar="مساق دراسات عليا لبناء مقترحات الرسائل العلمية والتحقق من السلامة الأكاديمية.",
            description_en="Postgraduate seminar on thesis design, quantitative inference, and academic integrity.",
            cover_image_path="lms/covers/pg-research.webp",
            completion_rule="TEACHER_SIGN_OFF",
            offline_bundle_enabled=offline_default,
            modules=(
                SeedModuleSpec(
                    sequence_order=1,
                    title_ar="الوحدة الأولى: منهجية التصميم التجريبي",
                    title_en="Module 1: Experimental & Quasi-Experimental Design",
                    summary_ar="بناء الفرضيات الإحصائية وضبط المتغيرات الدخيلة.",
                    summary_en="Formulating statistical hypotheses and controlling confounding variables.",
                    lessons=(
                        SeedLessonSpec(
                            sequence_order=1,
                            title_ar="دليل إعداد مقترح رسالة الماجستير (PDF)",
                            title_en="MSc Thesis Proposal Handbook (PDF)",
                            lesson_type="DOCUMENT",
                            content_media_path="lms/postgrad/msc-proposal-guide.pdf",
                            external_url=None,
                            duration_seconds=1200,
                            is_downloadable=True,
                            transcript_ar="يتضمن الدليل معايير التحكيم والأخلاقيات البحثية والاقتباس العلمي.",
                            transcript_en="Covers peer-review standards, IRB ethics, and citation rigor.",
                        ),
                    ),
                ),
            ),
            questions=(
                SeedQuestionSpec(
                    topic="Research Design",
                    bloom_level="CREATE",
                    difficulty="HARD",
                    question_type="ESSAY",
                    prompt_ar="صمّم إطار تجربة شبه تجريبية لقياس أثر التعلم الهجين في المدارس ذات الاتصال المحدود.",
                    prompt_en="Design a quasi-experimental framework evaluating hybrid edge learning in low-connectivity schools.",
                    options=[],
                    correct_answer={"rubric_keywords": ["control group", "difference-in-differences", "validity"]},
                    explanation_ar="يجب تحديد مجموعة ضابطة وقياسات قبلية وبعدية ومؤشرات الصدق الداخلي.",
                    explanation_en="Must specify control/treatment cohorts, pre/post metrics, and internal validity safeguards.",
                    default_points="25.00",
                ),
            ),
            assessment_type="FINAL",
            assessment_title_ar="التقييم الشامل لمنهجية البحث (ماجستير)",
            assessment_title_en="MSc Comprehensive Research Methods Defense",
            assignment_title_ar="تسليم مسودة مقترح الرسالة (مع فحص الانتحال)",
            assignment_title_en="Thesis Proposal Draft (Plagiarism Check Enabled)",
            rubric_criteria=[
                {"criterion_ar": "أصالة المشكلة البحثية", "criterion_en": "Originality of research problem", "max_points": 35},
                {"criterion_ar": "صرامة المنهج الإحصائي", "criterion_en": "Statistical rigor", "max_points": 35},
                {"criterion_ar": "السلامة الأكاديمية والتوثيق", "criterion_en": "Academic integrity & citations", "max_points": 30},
            ],
            live_provider="CUSTOM_WEBRTC",
            live_title_ar="سيمنار مناقشة مقترحات رسائل الماجستير",
            live_title_en="MSc Thesis Proposal Defense Seminar",
            live_meeting_url=f"https://webrtc.school-erp.edu/rooms/{tenant_slug}-pg-seminar",
            discussion_title_ar="معايير لجنة أخلاقيات البحث العلمي",
            discussion_title_en="Research Ethics Committee Guidelines",
            discussion_body="يرجى مراجعة نموذج الموافقة المستنيرة قبل بدء جمع البيانات الميدانية.",
            certificate_title_ar="شهادة إتمام سيمنار مناهج البحث — الدراسات العليا",
            certificate_title_en="Postgraduate Research Methods Completion Certificate",
        ),
    )

    # Validate every seed media path and live URL against security domain rules
    for course in courses:
        validate_lms_media_url(f"/media/{tenant_slug}/{course.cover_image_path}", tenant_slug)
        validate_live_meeting_url(course.live_meeting_url)
        for mod in course.modules:
            for lesson in mod.lessons:
                if lesson.content_media_path:
                    validate_lms_media_url(f"/media/{tenant_slug}/{lesson.content_media_path}", tenant_slug)
                if lesson.external_url:
                    validate_live_meeting_url(lesson.external_url)
    return courses


PILOT_LMS_SEED_CATALOG: dict[str, tuple[SeedCourseSpec, ...]] = {
    "future-academy-ye": build_pilot_lms_catalog("future-academy-ye"),
    "sanaa-public-01": build_pilot_lms_catalog("sanaa-public-01"),
}


async def seed_online_learning_suite(
    conn: Any,
    *,
    tenant_slug: str,
    campus_id: str,
    academic_term_id: str,
    teacher_id: str,
    grade_id_by_code: dict[str, str],
) -> dict[str, int]:
    """Idempotently seed structured Pre-0..Post-College courses, modules, lessons, bank, assessments & live rooms."""
    from sqlalchemy import text

    catalog = PILOT_LMS_SEED_CATALOG.get(tenant_slug) or build_pilot_lms_catalog(tenant_slug)
    counts = {
        "courses": 0,
        "modules": 0,
        "lessons": 0,
        "questions": 0,
        "assessments": 0,
        "assignments": 0,
        "live_sessions": 0,
        "discussions": 0,
    }

    for spec in catalog:
        grade_id = grade_id_by_code.get(spec.grade_code)
        if not grade_id:
            continue

        subject_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO subjects_courses (code, name_en, name_ar, credit_hours)
                    VALUES (:code, :name_en, :name_ar, 3.0)
                    ON CONFLICT (code) DO UPDATE
                    SET name_en = EXCLUDED.name_en, name_ar = EXCLUDED.name_ar
                    RETURNING id::text
                    """
                ),
                {
                    "code": spec.subject_code,
                    "name_en": spec.subject_name_en,
                    "name_ar": spec.subject_name_ar,
                },
            )
        ).scalar_one()

        cover_url = validate_lms_media_url(f"/media/{tenant_slug}/{spec.cover_image_path}", tenant_slug)
        course_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO lms_courses (
                        campus_id, program_grade_id, subject_id, teacher_id, academic_term_id,
                        code, title_ar, title_en, description_ar, description_en,
                        cover_image_url, is_published, completion_rule, offline_bundle_enabled
                    )
                    VALUES (
                        :campus_id, :grade_id, :subject_id, :teacher_id, :term_id,
                        :code, :title_ar, :title_en, :desc_ar, :desc_en,
                        :cover_url, TRUE, :completion_rule, :offline_bundle
                    )
                    ON CONFLICT (academic_term_id, code) DO UPDATE
                    SET title_ar = EXCLUDED.title_ar,
                        title_en = EXCLUDED.title_en,
                        is_published = TRUE,
                        offline_bundle_enabled = EXCLUDED.offline_bundle_enabled
                    RETURNING id::text
                    """
                ),
                {
                    "campus_id": campus_id,
                    "grade_id": grade_id,
                    "subject_id": subject_id,
                    "teacher_id": teacher_id,
                    "term_id": academic_term_id,
                    "code": spec.code,
                    "title_ar": spec.title_ar,
                    "title_en": spec.title_en,
                    "desc_ar": spec.description_ar,
                    "desc_en": spec.description_en,
                    "cover_url": cover_url,
                    "completion_rule": spec.completion_rule,
                    "offline_bundle": spec.offline_bundle_enabled,
                },
            )
        ).scalar_one()
        counts["courses"] += 1

        first_module_id: str | None = None
        first_lesson_id: str | None = None

        for mod in spec.modules:
            module_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO lms_modules (
                            course_id, sequence_order, title_ar, title_en, summary_ar, summary_en, is_published
                        )
                        VALUES (:course_id, :seq, :title_ar, :title_en, :sum_ar, :sum_en, TRUE)
                        ON CONFLICT (course_id, sequence_order) DO UPDATE
                        SET title_ar = EXCLUDED.title_ar, title_en = EXCLUDED.title_en
                        RETURNING id::text
                        """
                    ),
                    {
                        "course_id": course_id,
                        "seq": mod.sequence_order,
                        "title_ar": mod.title_ar,
                        "title_en": mod.title_en,
                        "sum_ar": mod.summary_ar,
                        "sum_en": mod.summary_en,
                    },
                )
            ).scalar_one()
            first_module_id = first_module_id or module_id
            counts["modules"] += 1

            for lesson in mod.lessons:
                media_url = (
                    validate_lms_media_url(f"/media/{tenant_slug}/{lesson.content_media_path}", tenant_slug)
                    if lesson.content_media_path
                    else None
                )
                lesson_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO lms_lessons (
                                module_id, course_id, sequence_order, title_ar, title_en, lesson_type,
                                content_media_url, external_url, duration_seconds, is_downloadable,
                                transcript_ar, transcript_en, is_published
                            )
                            VALUES (
                                :module_id, :course_id, :seq, :title_ar, :title_en, :lesson_type,
                                :media_url, :ext_url, :duration, :downloadable,
                                :tr_ar, :tr_en, TRUE
                            )
                            ON CONFLICT (module_id, sequence_order) DO UPDATE
                            SET title_ar = EXCLUDED.title_ar,
                                title_en = EXCLUDED.title_en,
                                is_downloadable = EXCLUDED.is_downloadable
                            RETURNING id::text
                            """
                        ),
                        {
                            "module_id": module_id,
                            "course_id": course_id,
                            "seq": lesson.sequence_order,
                            "title_ar": lesson.title_ar,
                            "title_en": lesson.title_en,
                            "lesson_type": lesson.lesson_type,
                            "media_url": media_url,
                            "ext_url": lesson.external_url,
                            "duration": lesson.duration_seconds,
                            "downloadable": lesson.is_downloadable,
                            "tr_ar": lesson.transcript_ar,
                            "tr_en": lesson.transcript_en,
                        },
                    )
                ).scalar_one()
                first_lesson_id = first_lesson_id or lesson_id
                counts["lessons"] += 1

        question_refs: list[dict[str, Any]] = []
        for q in spec.questions:
            qid = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO lms_question_bank (
                            campus_id, subject_id, program_grade_id, author_id,
                            topic, bloom_level, difficulty, question_type,
                            prompt_ar, prompt_en, options_json, correct_answer_json,
                            explanation_ar, explanation_en, default_points
                        )
                        VALUES (
                            :campus_id, :subject_id, :grade_id, :author_id,
                            :topic, :bloom, :diff, :qtype,
                            :prompt_ar, :prompt_en, CAST(:opts AS jsonb), CAST(:ans AS jsonb),
                            :exp_ar, :exp_en, :pts
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "campus_id": campus_id,
                        "subject_id": subject_id,
                        "grade_id": grade_id,
                        "author_id": teacher_id,
                        "topic": q.topic,
                        "bloom": q.bloom_level,
                        "diff": q.difficulty,
                        "qtype": q.question_type,
                        "prompt_ar": q.prompt_ar,
                        "prompt_en": q.prompt_en,
                        "opts": json.dumps(q.options, ensure_ascii=False),
                        "ans": json.dumps(q.correct_answer, ensure_ascii=False),
                        "exp_ar": q.explanation_ar,
                        "exp_en": q.explanation_en,
                        "pts": q.default_points,
                    },
                )
            ).scalar_one()
            question_refs.append({"question_id": qid, "points": q.default_points})
            counts["questions"] += 1

        await conn.execute(
            text(
                """
                INSERT INTO lms_assessments (
                    course_id, module_id, created_by, title_ar, title_en, assessment_type,
                    question_items_json, time_limit_minutes, max_attempts,
                    shuffle_questions, shuffle_options, max_score, pass_score, is_published
                )
                VALUES (
                    :course_id, :module_id, :created_by, :title_ar, :title_en, :atype,
                    CAST(:qitems AS jsonb), 45, 2, TRUE, TRUE, 100.00, 60.00, TRUE
                )
                """
            ),
            {
                "course_id": course_id,
                "module_id": first_module_id,
                "created_by": teacher_id,
                "title_ar": spec.assessment_title_ar,
                "title_en": spec.assessment_title_en,
                "atype": spec.assessment_type,
                "qitems": json.dumps(question_refs),
            },
        )
        counts["assessments"] += 1

        await conn.execute(
            text(
                """
                INSERT INTO lms_assignments (
                    course_id, module_id, lesson_id, created_by, title_ar, title_en,
                    rubric_criteria_json, max_score, due_at, late_policy,
                    late_penalty_pct_per_day, plagiarism_check_enabled, is_published
                )
                VALUES (
                    :course_id, :module_id, :lesson_id, :created_by, :title_ar, :title_en,
                    CAST(:rubric AS jsonb), 100.00, NOW() + INTERVAL '14 days', 'PENALTY_PER_DAY',
                    10.00, :plagiarism, TRUE
                )
                """
            ),
            {
                "course_id": course_id,
                "module_id": first_module_id,
                "lesson_id": first_lesson_id,
                "created_by": teacher_id,
                "title_ar": spec.assignment_title_ar,
                "title_en": spec.assignment_title_en,
                "rubric": json.dumps(spec.rubric_criteria, ensure_ascii=False),
                "plagiarism": spec.stage_code in {"COLLEGE", "POSTGRAD"},
            },
        )
        counts["assignments"] += 1

        await conn.execute(
            text(
                """
                INSERT INTO lms_live_sessions (
                    campus_id, course_id, module_id, host_teacher_id,
                    title_ar, title_en, provider, meeting_url,
                    scheduled_start, scheduled_end, status, attendance_auto_sync
                )
                VALUES (
                    :campus_id, :course_id, :module_id, :teacher_id,
                    :title_ar, :title_en, :provider, :meeting_url,
                    NOW() + INTERVAL '2 days', NOW() + INTERVAL '2 days 1 hour', 'SCHEDULED', TRUE
                )
                """
            ),
            {
                "campus_id": campus_id,
                "course_id": course_id,
                "module_id": first_module_id,
                "teacher_id": teacher_id,
                "title_ar": spec.live_title_ar,
                "title_en": spec.live_title_en,
                "provider": spec.live_provider,
                "meeting_url": validate_live_meeting_url(spec.live_meeting_url),
            },
        )
        counts["live_sessions"] += 1

        await conn.execute(
            text(
                """
                INSERT INTO lms_discussions (
                    course_id, lesson_id, author_user_id, title_ar, title_en, body, is_pinned
                )
                VALUES (:course_id, :lesson_id, :author_id, :title_ar, :title_en, :body, TRUE)
                """
            ),
            {
                "course_id": course_id,
                "lesson_id": first_lesson_id,
                "author_id": teacher_id,
                "title_ar": spec.discussion_title_ar,
                "title_en": spec.discussion_title_en,
                "body": spec.discussion_body,
            },
        )
        counts["discussions"] += 1

    return counts


async def seed_lms_cli(tenant_db_url: str, tenant_slug: str) -> dict[str, int]:
    """Standalone PgBouncer-safe async CLI helper to seed the Online Learning Suite."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(tenant_db_url, connect_args={"statement_cache_size": 0})
    async with engine.begin() as conn:
        campus_id = (await conn.execute(text("SELECT id::text FROM campuses WHERE code = 'MAIN' LIMIT 1"))).scalar_one()
        term_id = (
            await conn.execute(
                text(
                    """
                    SELECT id::text FROM academic_terms ORDER BY start_date DESC LIMIT 1
                    """
                )
            )
        ).scalar_one()
        teacher_id = (
            await conn.execute(
                text("SELECT id::text FROM users ORDER BY created_at ASC LIMIT 1")
            )
        ).scalar_one()
        rows = (await conn.execute(text("SELECT code, id::text FROM programs_or_grades"))).all()
        grade_map = {str(r[0]): str(r[1]) for r in rows}
        result = await seed_online_learning_suite(
            conn,
            tenant_slug=tenant_slug,
            campus_id=campus_id,
            academic_term_id=term_id,
            teacher_id=teacher_id,
            grade_id_by_code=grade_map,
        )
    await engine.dispose()
    return result


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python -m app.modules.lms.seed_lms <postgresql+asyncpg://...> <tenant_slug>")
        sys.exit(1)
    summary = asyncio.run(seed_lms_cli(sys.argv[1], sys.argv[2]))
    print(json.dumps(summary, indent=2))
