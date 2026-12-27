# EduCloud ERP — Yemeni Higher-Ed Portal + Stackable Self-Paced Learning & Credentials Blueprint

## 1. Executive Vision & Legal/Clean-Room Engineering Principle
This architecture upgrades **EduCloud ERP** (`/opt/school-erp`) so that Yemeni and regional Universities, Colleges, and Academies can replace fragmented WordPress sites + legacy student portals with a single sovereign tenant (`https://<slug>.edu-ye.online` or custom domain like `portal.msu.edu.ye`), while pairing **Live Virtual Classrooms** with a modern **Self-Paced Chapter/Audio/Stackable-Credential Learning Engine**.

> **Clean-Room Implementation Notice:** All code, schemas, UI components, and PDF templates in this pack are original, clean-room implementations tailored for EduCloud ERP's FastAPI + PostgreSQL + Next.js stack. They draw functional inspiration from public Yemeni university workflows (e.g., High-School Seat Number admissions, Academic ID login, MOHE program eligibility) and international micro-credential best practices (focused chapter+audio players, stackable program certificates, signed score confirmation letters, CEFR placement tests, corporate team seat licenses, and instant public credential verification) without copying third-party proprietary code, text, or trademarks.

---

## 2. Competitive & Functional Gap Analysis

### Track A — Yemeni University Website & Electronic Portal (`msu.edu.ye` Reference Patterns)
1. **Public Institutional Website + Mega-Menu CMS**:
   - Universities need a rich public portal (`الرئيسية`, `عن الجامعة`, `إدارة الجامعة`, `الكليات والمراكز`, `القبول والتسجيل`, `شؤون الطلاب`, `خدمات الجامعة`, `اتصل بنا`) directly connected to live ERP academic catalogs—eliminating manual sync between WordPress and the SIS.
2. **Yemeni Higher-Ed Electronic Admission (`التسجيل الإلكتروني` & `بوابة التنسيق`)**:
   - Native fields required by Yemeni universities: First Name & Surname (`الاسم واللقب`), Phone/WhatsApp (`رقم التلفون`), **High-School Seat Number (`رقم الجلوس في الثانوية العامة`)**, Graduation Year (`عام الحصول على الثانوية`), **High-School Percentage (`معدل الثانوية العامة %`)**, High-School Name & Stream (`اسم المدرسة / القسم العلمي أو الأدبي`), National ID (`رقم البطاقة الشخصية`), and Major/Specialization choice (`اختيار التخصص`).
   - **Real-Time MOHE Minimum-GPA Eligibility Engine**: Automatically filters or flags specializations based on minimum high-school percentage rules (e.g., Clinical Pharmacy `صيدلة سريرية`, General Pharmacy `صيدلة عامة`, Nursing `التمريض`, Midwifery `القبالة`, Mechatronics `هندسة ميكاترونكس`, Biomedical Equipment `هندسة معدات طبية`, Interior Design `هندسة التصميم الداخلي`, AI `الذكاء الاصطناعي`, Cybersecurity `الأمن السيبراني`, IT `تقنية معلومات`, Accounting `محاسبة`, International Business `إدارة أعمال دولية`, MIS `نظم معلومات إدارية`, Sharia & Law `شريعة وقانون`).
3. **Electronic Student Portal Login (`بوابة الطالب الإلكترونية`)**:
   - Support login via **University Academic ID (`الرقم الأكاديمي / رقم القيد الجامعي`)** + Role selector (`طالب` / `عضو هيئة تدريس` / `مشرف`), with secure first-time onboarding migration from initial Admission Credential (Phone / National ID / Seat Number) to a forced personal password + optional OTP on first login.
4. **University Student Self-Service Workspace**:
   - Semester Course Registration (Add/Drop within Credit-Hour limits & prerequisites), Exam Timetables (`جداول الامتحانات`), Lecture Schedules (`الجداول الدراسية`), Financial Clearance (`إخلاء طرف مالي / براءة ذمة` before exam-entry card or grade release), and Digital Student Affairs Forms (`نماذج شؤون الطلاب`: وقف قيد، تأجيل فصل، إفادة قيد، تظلم درجات، تحويل تخصص).

### Track B — Self-Paced Micro-Learning, Audio Chapters & Stackable Credentials (Online Institute Reference Patterns)
1. **Distraction-Free Chapter + Topic + Audio Reader (`ChapterLearningPlayer`)**:
   - Courses structured into bite-sized **Chapters (`فصول مركزة`) -> Topics (`محاور`)** with rich illustrated text, key-concept process diagrams, **synchronized multi-language Audio Narration** (read or listen on mobile/desktop), and **server-side auto-saved progress** (resume exact chapter/topic/scroll/audio timestamp).
2. **Mastery Final Quiz & Instant Course Certificate**:
   - Configurable policy per course: **Self-Paced Mastery Mode** (multiple-choice, configurable free retakes, untimed or timed, instant passing score check) alongside EduCloud's existing **Proctored Academic Exam Mode** (for formal university midterms/finals).
3. **Stackable Program & Degree Pathways (`الشهادات التراكمية والدرجات المهنية`)**:
   - A single course can belong to multiple Programs/Tracks (e.g., completing 4–6 required courses automatically unlocks a **Program Certificate / Mini-MBA / Executive Master Track** at zero extra manual paperwork, plus an automatic **Signed Letter of Confirmation / Official Score Transcript** listing every completed course and score).
   - Courses already completed by a learner retroactively count toward any overlapping program!
4. **Public Instant Credential Verification (`/verify` & `?code=`) + LinkedIn 1-Click Share**:
   - Every Course Certificate, Program/Degree Certificate, Confirmation Letter, and Language Certificate receives a permanent, human-readable dashed Verification ID (e.g., `EDU-2026-4829-9104`).
   - Public verification portal (`/verify?code=...` or search by learner email with privacy masking) returns instant authenticity confirmation + one-click **"Add to LinkedIn Profile"** deep-link pre-populated with Credential Name, Issuing Institution, Issue Date, Credential ID, and Verification URL.
5. **CEFR Language & Placement Tests (`اختبارات تحديد المستوى واللغات`)**:
   - 4-skill timed/untimed online language assessments (Listening, Reading, Grammar, Vocabulary) auto-mapping scores (0–100) to **CEFR levels (`A1`, `A2`, `B1`, `B2`, `C1`, `C2`)** with instant CEFR certificate issuance—ideal for University English/Arabic placement exams and language institutes.
6. **Corporate & Ministry Team Seat Licensing (`تدريب الفرق والمؤسسات — For Teams`)**:
   - Organizations, Ministries, or Sponsoring Employers purchase `N` transferable/assignable seats online, receive a VAT/Tax commercial invoice, invite employees by email/CSV under **"My Team (`فريقي`)"**, monitor completion & earned certificates in real time, and reassign unactivated or departed employee seats while preserving earned personal certificates.

---

## 3. Beyond-Reference Enterprise Standards Added for EduCloud ERP
- **Hybrid Blended-Learning Modes per Course**: Every university or institute course can run as `LIVE_COHORT`, `SELF_PACED_CHAPTERS`, or `BLENDED_HYBRID` (combining Jitsi/Zoom live lectures + IBMI-style self-paced interactive chapters, audio narration, and automated mastery quizzes).
- **W3C Open Badges 3.0 & Cryptographic QR Verification**: Every PDF credential embeds both a human-readable dashed ID, a QR code to `/verify?code=...`, and an HMAC/Ed25519 signature hash stored in the immutable tenant ledger.
- **Yemeni Payment & Financial Clearance Bridge**: Direct integration between Online Admission / Course Cart / Team Seats and EduCloud's GL (`DR Cash/Gateway Clearing / CR Deferred Tuition or Unearned Course Revenue`) + automated Exam Entry Permit (`بطاقة دخول الامتحان`) gated by financial clearance rules.

---

## 4. Phased Implementation Roadmap (`/opt/school-erp`)
- **Phase U0** *(Run first if not yet applied)*: Multi-Institution Workspace Isolation, Seeding & Terminology Cleanup (`msu` clean Higher-Ed seed, zero K-12 leakage).
- **Phase U1**: Yemeni University Public Portal CMS, MOHE Electronic Admissions (`رقم الجلوس` & GPA Eligibility), Academic-ID Login & Student Affairs Self-Service.
- **Phase U2**: Distraction-Free Chapter + Audio Learning Player, Auto-Save Resume Engine & Mastery Quiz Mode (paired seamlessly with Live Classrooms).
- **Phase U3**: Stackable Program/Master Pathways, Auto-Issued Signed Confirmation Letters, Dashed-ID `/verify` Portal & 1-Click LinkedIn Integration.
- **Phase U4**: CEFR Language/Placement Assessment Engine + Corporate "For Teams" Seat Licensing & Sponsor Dashboard.
