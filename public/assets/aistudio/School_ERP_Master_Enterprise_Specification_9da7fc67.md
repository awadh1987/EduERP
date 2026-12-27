# المواصفة المؤسسية الشاملة لمنصة School ERP Platform (SaaS & Hybrid Offline-First)
**MASTER ENTERPRISE SOFTWARE SPECIFICATION — 10/10**

* **إصدار الوثيقة:** 2.0 — مرجع تنفيذي ومعماري موحّد
* **التاريخ:** 26 ديسمبر 2026
* **الاسم الرمزي للمستودع:** `school-erp-saas`
* **النطاق:** Product + Business + Education Domain (K–12 / College / Post-College, Private & Public) + Architecture + Data (PostgreSQL) + API + Offline Edge Sync + Security + UX (RTL/LTR) + DevOps + QA + Operations

> **تحذير حاكم:** هذه الوثيقة هي **مصدر الحقيقة المرجعي (Master Baseline)** للمشروع. لا يجوز تنفيذ متطلب غير موثق أو افتراض قاعدة أعمال أو محاسبة أو تسعير غير محددة دون تسجيل قرار معماري رسمي (ADR) أو طلب تغيير (Change Request).

---

## 0. قاعدة استخدام الوثيقة والمنهجية

تُصاغ هذه الوثيقة وفق مبادئ هندسة المتطلبات العالمية **ISO/IEC/IEEE 29148:2018** لضمان صياغة متطلبات قابلة للقياس والتحقق والتتبع ثنائي الاتجاه (Bidirectional Traceability) بين حاجة أصحاب المصلحة، والمتطلب، والتصميم، والشفرة البرمجية، والاختبار.

* **مصدر الحقيقة الوحيد للبيانات:** قاعدة بيانات **PostgreSQL 16+** عبر طبقات النظام (`Control Plane` + `Isolated Tenant DB per School`). يُمنع استخدام JSON/Mock/localStorage كبيانات أعمال إنتاجية.
* **لا استنتاج ضمني لقواعد الأعمال:** لا يُستنتج أي Business Rule من الواجهة أو من اسم الحقل فقط.
* **هيكل المتطلب:** كل Requirement يمتلك معرّفاً ثابتاً (`ID`)، أولوية (`MUST`/`SHOULD`/`COULD`)، معايير قبول (`Acceptance Criteria`)، وطريقة تحقق (`Verification`).
* **الحوكمة:** كل عملية حساسة (مالية، درجات، صلاحيات، نسخ احتياطي) تخضع لـ `Authorization` + `Audit` + `Concurrency/Idempotency`.
* **عزل التكاملات الخارجية:** كل تكامل (WhatsApp, SMS, SMTP, FCM, Payment Gateways, S3/R2, Biometric/RFID) يمر عبر `Adapter` + `Retry` + `Timeout` + `Circuit Breaker` + `Observability`.

---

## 1. الرؤية والهدف والنطاق

**School ERP Platform** هي منصة مؤسسية **Multi-Tenant SaaS** ثنائية اللغة (العربية `RTL` والإنجليزية `LTR`) تدعم **القطاع الخاص/التجاري (`PRIVATE`)** و**القطاع العام/الحكومي (`PUBLIC`)**، وتشمل دورة حياة المؤسسة التعليمية الكاملة من **Pre-0 (الحضانة والتمهيدي المبكر)** حتى **Post-College (الدبلوم العالي والماجستير والدكتوراه)**، مع بنية **Hybrid Offline-First / Campus Edge Sync** تضمن استمرارية العمل لمدة تصل إلى 14 يوماً دون إنترنت.

* **PRD-001 [MUST]:** يجب أن تدعم المنصة دورة الطالب الكاملة: التقديم الإلكتروني → القبول والتسجيل → الجداول والحضور → الاختبارات والدرجات وLMS → الفوترة والتحصيل/المنح → الترحيل أو التخرج.
* **PRD-002 [MUST]:** عزل صارم لبيانات كل مدرسة/جامعة في قاعدة بيانات PostgreSQL مستقلة (`Database-per-Tenant`) مع سجل مركزي (`erp_control_plane`).
* **PRD-003 [MUST]:** دعم كامل للغة العربية (`dir="rtl"`) والإنجليزية (`dir="ltr"`) على الويب والجوال وملفات PDF (WeasyPrint).
* **PRD-004 [MUST]:** دقة محاسبية بنظام القيد المزدوج (Double-Entry GL)، وتثبيت سعر الصرف (`YER`/`USD` FX Snapshot)، ومنع تعديل القيود أو السندات المرحّلة إلا عبر عكس محاسبي موثق.
* **PRD-005 [MUST]:** دعم العلامة البيضاء الكاملة (White-Label): نطاق فرعي (`{slug}.erpdomain.com`) أو نطاق مخصص (`erp.schoolname.edu.ye`)، ألوان `--brand-*`، شعار، أيقونة، وصفحة هبوط عامة CMS لكل مدرسة.

### خارج نطاق الإصدار الأول (Out of Scope for v1)
* تفكيك النظام إلى Microservices كاملة قبل وجود حاجة تشغيلية مثبتة.
* قرارات ذكاء اصطناعي آلية في القبول أو المالية دون مراجعة بشرية (Human-in-the-loop).
* تغطية كل التشريعات الضريبية العالمية دفعة واحدة.

### المبادئ غير القابلة للتفاوض (Non-Negotiable Principles)
1. Security & Tenant Isolation by Design (`DB-per-School`)
2. Financial & GL Accuracy (`SUM(debit) == SUM(credit)`, `DECIMAL/NUMERIC` only)
3. Immutable Append-Only Auditability (`audit_logs` triggers)
4. Idempotency for all financial & offline-sync operations (`Idempotency-Key` UUIDv4)
5. Explicit State Machines & Automated Release-Gate Testing

---

## 2. أصحاب المصلحة والأدوار (Roles & RBAC Scope)

| الدور (`role_code`) | الاسم العربي | المسؤوليات الأساسية | نطاق الوصول (`Scope`) |
| :--- | :--- | :--- | :--- |
| `PLATFORM_SUPER_ADMIN` | مدير المنصة العام | إنشاء/تعليق المدارس، النطاقات، قواعد البيانات الخارجية، النسخ الاحتياطي للنظام | Control Plane |
| `MINISTRY_AUDITOR` | مراقب الوزارة / المنطقة | تقارير الامتثال، إحصاءات الطلاب والحضور، متابعة المنح الحكومية | Read-only (Public Sector) |
| `SUPER_ADMIN` | مدير المؤسسة العام | كامل الصلاحيات داخل المدرسة، الإعدادات، العلامة البيضاء، النسخ الاحتياطي للمدرسة | Tenant (All Campuses) |
| `PRINCIPAL` | مدير المدرسة / العميد | الإشراف الأكاديمي، الحضور، السلوك، الاعتمادات، التقارير التنفيذية | Tenant / Assigned Campus |
| `REGISTRAR` | مسؤول القبول والتسجيل | طلبات القبول، ملفات الطلاب، القيد، الشهادات الانتقالية، الفصول | Campus / SIS |
| `ACCOUNTANT` | المحاسب / أمين الصندوق | الفواتير، الأقساط، التحصيل، التحقق من الحوالات، GL، الموازنة، الشركاء | Tenant / Campus / Fiscal Period |
| `HR_MANAGER` | مدير الموارد البشرية والرواتب | ملفات الموظفين، الحضور والإجازات، تشغيل الرواتب، تصدير كشوف الخدمة المدنية | Tenant / Campus |
| `TEACHER` | معلم / عضو هيئة تدريس | الجداول، تحضير الدروس، الحضور، السلوك، إدخال الدرجات، LMS | Assigned Sections & Subjects |
| `TRANSPORT_MANAGER` | مشرف النقل والحافلات | المسارات، الحافلات، السائقون، تسجيل الصعود والنزول (QR/RFID) | Campus / Fleet |
| `LIBRARIAN_STORE` | أمين المكتبة والمخازن | فهرس الكتب ISBN، الإعارة، مخزون الزي والكتب والأصول، الصرف والبيع | Campus / Warehouse |
| `PARENT` | ولي الأمر | متابعة الأبناء، الحضور، الدرجات، الواجبات، الأقساط، رفع إيصال التحويل | Own Linked Children |
| `STUDENT` | الطالب | الجدول، الدروس، تسليم الواجبات، الاختبارات الإلكترونية، كشف الدرجات | Own Record |

---

## 3. المتطلبات الوظيفية الكبرى (Functional Domains)

| ID | المجال | النطاق التفصيلي |
| :--- | :--- | :--- |
| `PLT` | Control Plane & SaaS | `tenants`, `platform_users`, `edge_sync_nodes`, `tenant_migrations`, `platform_audit_logs`, Quotas |
| `IDN` | Identity & RBAC/ABAC | JWT (`sub`, `tid`, `cid`, `roles`, `locale`), wildcard permissions (`sis.*`, `*`), `SET LOCAL app.current_user_id` |
| `ORG` | Organization & Academic Structure | `campuses`, `academic_years`, `academic_terms`, **35 separated grades** (`PRE0` → `PG-PHD`), `sections` (`MALE`/`FEMALE`/`MIXED`) |
| `SIS` | Admissions & Student Info | Public `/apply`, review workflow, auto `admission_no`, `qr_badge_token`, `guardians`, transfers |
| `ACD` | Academics, Timetable & Exams | Subjects/Credit Hours, clash-free timetable, exams, GPA/CGPA, WeasyPrint Arabic/English PDF report cards with QR |
| `ATT` | Attendance & Behavior | Daily/period roll-call, QR/RFID/Biometric, `GREATEST()` conflict resolution, merit/infraction logs, `ABSENCE_ALERT` |
| `LMS` | Modular LMS | Homework, file submissions, online quizzes, lesson plans (toggleable per school/grade) |
| `FIN` | Double-Entry Finance & Budgets | `gl_accounts`, `journal_entries`, `journal_lines`, invoices (`PARENT`/`MINISTRY_GRANT`), receipts, bank-slip queue, **Budget vs. Actual**, **FX (`YER`/`USD`)** |
| `EQT` | Shareholders & Custody | `shareholders_equity` (`GL 3100`, 39,538,000 YER / 40-share model), `custodian_clearing_entries` (`GL 1150`) |
| `HR` | HR & Payroll | Staff profiles, leaves, monthly payroll (`GL 5100` staff, `GL 5110` drivers/daily labor), civil-service export |
| `OPS` | Transport, Library & Inventory | Bus routes, boarding events, ISBN loans, `inventory_items` (`OPEX`/`CAPEX`), `stock_delta` clamped at `0` |
| `CMS` | White-Label Branding & Media | `school_branding_settings`, `school_landing_pages`, `media_assets` (quota + SHA-256 + `/media/` hardening), PWA manifest |
| `COM` | Omnichannel Communications | `communication_channels`, bilingual `communication_templates`, `notification_outbox` (WhatsApp, SMS, SMTP, FCM) |
| `SYN` | Hybrid Offline Edge Sync | `edge_agent.py`, `POST /api/v1/sync/push`, `processed_sync_events`, `last_pulled_seq`, deterministic conflict resolution |
| `BKP` | GFS Backup & Recovery | `backup_and_recovery_manager.py` (Daily/Weekly/Monthly AES-256 + SHA-256), `offsite_s3_r2_sync.py`, weekly disk cleanup |
| `GOV` | Maker-Checker & Audit | `approval_requests`, append-only `audit_logs` trigger on sensitive tables |

---

## 4. قواعد المتطلبات والتتبعية (Requirements Traceability)

| الحقل | إلزامي | الوصف |
| :--- | :--- | :--- |
| `RequirementId` | نعم | معرف ثابت لا يُعاد استخدامه (مثال: `FIN-FX-001`) |
| `Statement` | نعم | متطلب واحد قابل للاختبار |
| `Source` | نعم | Stakeholder / Regulation / `school_erp_ready_data_2026_2027-v2` / Architecture |
| `Priority` | نعم | `MUST` / `SHOULD` / `COULD` |
| `Acceptance Criteria` | نعم | شروط النجاح المحددة |
| `Verification` | نعم | Pytest / Playwright / Inspection / Restore Drill |
| `Implements` | نعم | المسار داخل `backend/` أو `frontend/` أو `deploy/` |
| `Status` | نعم | `Draft` / `Approved` / `Implemented` / `Verified` |

---

## 5. خرائط العمليات الشاملة (End-to-End Business Cycles)

| الدورة | المسار التنفيذي |
| :--- | :--- |
| **Admission-to-Enrollment** | Public `/apply` → `APPLIED` → `DOC_REVIEW` → `EXAM` → `ACCEPTED` → Auto `admission_no` & `student` + `guardian` + `enrollment` |
| **Fee-to-GL (Private)** | Fee Structure (grade/gender/seasonal) → Installments → Invoice (`DR 1200 / CR 4100`) → Receipt (`CASH`/`BANK_TRANSFER` verified) → `DR 1101 / CR 1200` |
| **Grant-to-GL (Public)** | Enrollment → Invoice (`funding_source=MINISTRY_GRANT`) → Grant Approval → Receipt/Settlement (`DR 1102 / CR 4200`) |
| **Budget-to-Actual** | Annual Budget (`H1`/`H2`/`Month`, `YER`/`USD`) → PO / Payroll / Expense → Variance Warning (`OPEX` vs `CAPEX`) → BvA Report |
| **Custody-to-Cash** | Collector receives off-desk cash → `GL 1150` Custodian Clearing → Remittance verified → `DR 1101 / CR 1150` |
| **Attendance-to-Alert** | Manual/QR/RFID Check-in → `ABSENT`/`LATE` → Enqueue `ABSENCE_ALERT` in `notification_outbox` → Celery Worker → WhatsApp/SMS/Push |
| **Edge-Offline-to-Cloud** | Local Campus Transaction (`EDGE1-RCP-...`) → Local Outbox → `edge_agent.py` → `POST /api/v1/sync/push` → Dedup → Pull `server_events` |

---

## 6. آلات الحالة (Explicit State Machines)

* **Admission Application:** `INQUIRY` → `APPLIED` → `DOC_REVIEW` → `EXAM` → `ACCEPTED` → `ENROLLED` (أو `REJECTED`)
* **Student Invoice:** `DRAFT` → `ISSUED` → `PARTIALLY_PAID` → `PAID` (أو `VOIDED` عبر `approval_requests`)
* **Payment Receipt (`verification_status`):** `PENDING_VERIFICATION` → `VERIFIED` (ينشئ قيد GL) أو `REJECTED` (لا يسوي الفاتورة)
* **Approval Request (Maker-Checker):** `PENDING` → `APPROVED` | `REJECTED` (يُمنع الاعتماد الذاتي Self-Approval)
* **Notification Outbox:** `QUEUED` → `SENT` → `DELIVERED` | `FAILED` (مع Exponential Backoff وDead-Letter)
* **Tenant Lifecycle (Control Plane):** `PROVISIONING` → `ACTIVE` → `SUSPENDED` | `ARCHIVED`

---

## 7. قواعد الأعمال والمحاسبة (Core Business & Financial Rules)

| ID | القاعدة |
| :--- | :--- |
| `BR-001` | كل عملية مالية أو مخزنية أو قبول تتم ضمن **Database Transaction** واحدة (`Atomic`). |
| `BR-002` | يمنع استخدام `float`/`double` للأموال أو الأوزان أو المعدلات؛ يجب استخدام `NUMERIC`/`Decimal`. |
| `BR-003` | كل قيد محاسبي يجب أن يكون متوازناً (`SUM(debit) == SUM(credit)`). |
| `BR-004` | **FX Snapshot:** يتم حفظ `currency_code`, `fx_rate_used` (موجب تماماً، مثال: `530.00 YER/USD`), و`base_currency_amount` وقت الترحيل ولا يتغير بأثر رجعي. |
| `BR-005` | **Custodian Clearing (`GL 1150`):** أي تحصيل خارج صندوق الكاشير الرئيسي يسجل كعهدة تحصيل ولا يُقفل إلا بسند توريد معتمد. |
| `BR-006` | **CAPEX vs OPEX:** مشتريات تكنولوجيا المعلومات/الطابعات/الهواتف تُصنّف `CAPEX` (`GL 1500`) حتى لا تشوّه نسبة المصروفات التشغيلية (`OPEX`). |
| `BR-007` | **Idempotency:** جميع نقاط `POST` المالية والمزامنة تتطلب `Idempotency-Key` (UUIDv4) ويتم منع التكرار عبر `processed_sync_events`. |
| `BR-008` | **Audit Immutability:** جدول `audit_logs` محمي بـ Trigger (`trg_audit_logs_immutable`) يمنع `UPDATE` و`DELETE`. |

---

## 8. العزل متعدد المستأجرين والهيكل المعماري (Multi-Tenancy & Architecture)

* **Control Plane (`erp_control_plane`):** يدير سجل المدارس (`tenants`), `custom_domain`, `db_password_encrypted`, `branding_config`, `edge_sync_nodes`, `tenant_migrations`, و`platform_audit_logs`.
* **Tenant Data Plane (`tenant_{school_id}`):** قاعدة بيانات PostgreSQL معزولة كلياً لكل مدرسة، سواء على الخادم المدار داخلياً عبر **PgBouncer (Transaction Mode)** أو على **خادم PostgreSQL خارجي مخصص للمؤسسة**.
* **Resolution Order (`backend/app/core/tenancy.py`):** يطابق `custom_domain` أو `slug` من `Host` / `X-Tenant-ID` / JWT `tid`، مع تخزين مؤقت في Redis (`tenant:meta:{slug}`).

---

## 9. مصفوفة التعليم والدرجات المفصولة (Pre-0 to Post-College)

يدعم جدول `programs_or_grades` و`sections` **23 مستوى متسلسل** و**35 مدخلاً مفصولاً للبنين/البنات/المختلط**:

* **Pre-School (`PRE_K` / `K12_GRADE`):** `PRE0` (تمهيدي مبكر/حضانة), `KG1`, `KG2`
* **Primary (`PRIMARY` / `K12_GRADE`):** `G1`–`G6` (مفصولة: `MALE` / `FEMALE`)
* **Preparatory (`PREP` / `K12_GRADE`):** `G7`–`G9` (مفصولة: `MALE` / `FEMALE`)
* **Secondary (`SECONDARY` / `K12_GRADE`):** `G10`–`G12` (مفصولة: `MALE` / `FEMALE`)
* **College (`COLLEGE` / `COLLEGE_PROGRAM`):** `COL-FOUND`, `COL-Y1`–`COL-Y4`
* **Post-College (`POSTGRAD` / `COLLEGE_PROGRAM`):** `PG-DIP` (الدبلوم العالي), `PG-MSC` (الماجستير), `PG-PHD` (الدكتوراه)

---

## 10. المدارس الخاصة مقابل الحكومية (`PRIVATE` vs `PUBLIC`)

| المجال | المدارس الخاصة (`PRIVATE`) | المدارس الحكومية (`PUBLIC`) |
| :--- | :--- | :--- |
| **التمويل والفوترة** | رسوم دراسية، أقساط موسمية، خصومات إخوة، منح (`PARENT`) | إعفاء افتراضي + تتبع منح الوزارة (`MINISTRY_GRANT`) |
| **القبول والتسجيل** | امتحانات قبول، مقابلات، رسوم حجز مقعد | التوزيع الجغرافي (`public_zoning_code`)، استيراد دفعات الوزارة |
| **الموارد البشرية** | رواتب وعقود خاصة، أجور سائقين وعمال يوميين (`GL 5110`) | سلم الخدمة المدنية + تصدير `export_civil_service_sheet` |
| **المخزون والأصول** | بيع زي وكتب دراسية | توزيع الكتب المجاني كعهدة سنوية |
| **البنية التحتية** | Cloud SaaS أساسي | أولوية قصوى لوضع **Hybrid Campus Edge Offline Sync** |

---

## 11. بروتوكول المزامنة دون إنترنت (Offline-First & Edge Sync)

* **Endpoint:** `POST /api/v1/sync/push`
* **ترقيم آمن بدون تصادم:** كل عقدة طرفية تحمل بادئة فريدة (مثال: `EDGE1-INV-...`, `EDGE1-RCP-...`).
* **قواعد حل التعارض الحتمية:**
  * *السندات والقيود المالية:* `Append-only` (يُمنع الاستبدال).
  * *الحضور والغياب:* أحدث طابع زمني يفوز (`GREATEST(check_in_time, ...)`) مع حفظ سجل التدقيق.
  * *المخزون:* تحديث نسبي (`stock_delta`) مقيد عند `0` كحد أدنى (`max(0, current + delta)`).
* **إعادة الإرسال:** إعادة إرسال نفس `event_id` تُرجع `DUPLICATE_IGNORED` عبر `processed_sync_events`.

---

## 12. الأمن والخصوصية والنسخ الاحتياطي (Security, GFS Backups & DR)

* **تشفير البيانات:** `TLS 1.3` أثناء النقل، `AES-256` للبيانات والنسخ الاحتياطية (`.dump.enc` + `.sha256`).
* **أمان الحاويات والشبكة:**
  * حاوية `backend/Dockerfile` تعمل بمستخدم غير جذري (`non-root`).
  * `deploy/nginx/default.conf` يفعّل ترويسات الأمان ويخدم `/media/` مع تعطيل `autoindex` ومنع تنفيذ السكربتات.
* **سياسة النسخ الاحتياطي الهرمية (GFS):**
  * `daily/` (7 أيام) — يومياً الساعة 02:00 صباحاً.
  * `weekly/` (4 أسابيع) — كل أحد.
  * `monthly/` (12 شهراً) — يوم 1 من كل شهر.
  * تنظيف أسبوعي آلي لمساحة القرص كل أحد الساعة 04:00 صباحاً (`setup_backup_cron.sh`).
  * مزامنة خارجية عبر `backend/offsite_s3_r2_sync.py` (يدعم AWS S3 / Cloudflare R2 / MinIO).

---

## 13. استراتيجية الاختبار وبوابات الإطلاق (QA & Release Gates)

* **الاختبارات الآلية الإلزامية:**
  * `backend/tests/test_release_contracts.py` (توازن GL، صحة JWT و`Idempotency-Key`، `fx_rates` الموجبة، عزل الحرم الجامعي ABAC، منع المخزون السالب).
  * `backend/tests/test_edge_sync_chaos.py` (إعادة إرسال الدفعات، الفوترة المزدوجة دون إنترنت/عبر البوابة، بوابة التحقق من الحوالة البنكية).
* **سكريبت بوابة الإطلاق (`deploy/verify_release_gates.sh`):**
  1. `pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v`
  2. `alembic -c backend/alembic_control.ini heads` و `alembic -c backend/alembic_tenant.ini heads`
  3. `cd frontend && npx next typegen && npx tsc --noEmit && npm run build`
  4. فحص `docker compose config` لملفي `docker-compose.prod.yml` و`docker-compose.edge.yml`.
* **تدقيق ما بعد الإطلاق (`backend/scripts/post_cutover_audit.py`):** فحص قراءة فقط لجاهزية قواعد بيانات المستأجرين، تأخر `edge_sync_nodes`، عدادات `notification_outbox` الفاشلة، وفعالية Triggers جدول `audit_logs`.

---

## 14. خريطة المستودع القياسية (`school-erp-saas`)

* `docs/`: المواصفات 01–08 + `P0_P1_PRELAUNCH_CHECKLIST_AND_TESTS.md` + `GAP_AUDIT_AND_REMEDIATION_PLAN.md` + `DEPLOY_INFRA_AND_DEVOPS_SPEC.md` + `10_LIVE_RELEASE_CUTOVER_RUNBOOK.md`.
* `backend/`: `Dockerfile`, `requirements.txt` (+ `boto3`), `manage.py`, `seed_tenant.py`, `backup_and_recovery_manager.py`, `offsite_s3_r2_sync.py`, `edge_agent.py`, `alembic_control/`, `alembic_tenant/`, `app/` (15 routers + `worker.py` + `templates/pdf/`), `scripts/`, `tests/`.
* `frontend/`: Next.js App Router (`/` Landing CMS, `/apply`, `/login`, `/dashboard`, `/portal`, `/super-admin`, `i18n.ts`, `api.ts`).
* `deploy/`: `docker-compose.prod.yml`, `docker-compose.edge.yml`, `nginx/default.conf`, `setup_backup_cron.sh`, `verify_release_gates.sh`.

---

## 15. بوابة الجاهزية للإنتاج والاعتماد (Production Sign-off)

| المجال | المالك | الدليل المطلوب | الحالة |
| :--- | :--- | :--- | :--- |
| **Product & UX** | Product Owner | تحقق بوابات `/`, `/apply`, `/login`, `/dashboard`, `/portal`, `/super-admin` (RTL/LTR) وإخفاء Dev Mode افتراضياً | Ready for UAT |
| **Architecture & DB** | Tech Lead | `alembic_control` + `alembic_tenant` عند `head`، عزل DB-per-School | Verified |
| **Finance & Equity** | Finance Lead | توازن Trial Balance، FX Snapshot (`530.00 YER/USD`)، `GL 1150` و`GL 3100` | Verified |
| **Security & DevOps** | SRE / DevOps | non-root Docker، `/media/` hardening، GFS Backup & Restore Drill | Ready for Cutover |
| **QA & Sync** | QA Lead | نجاح `test_release_contracts.py` و`test_edge_sync_chaos.py` | Ready for Cutover |

---

## المراجع والمنهجية
1. **ISO/IEC/IEEE 29148:2018** — Systems and software engineering — Requirements engineering.
2. **Enterprise_ERP_Master_Specification.docx** — المرجع الهيكلي والمنهجي للصياغة (الإصدار 2.0).
3. وثائق ومخططات مشروع **School ERP Platform (`school-erp-saas`)** وبيانات الموازنة 2026/2027 (`school_erp_ready_data_2026_2027-v2.xlsx`).