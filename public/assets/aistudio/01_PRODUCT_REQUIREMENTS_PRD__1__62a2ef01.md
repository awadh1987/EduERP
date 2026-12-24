# Product Requirements Document (PRD): Multi-Tenant School & University ERP Platform

## 1. Executive Summary
- **Product Vision:** A commercial, multi-tenant, full-suite Education ERP SaaS platform built with Python and PostgreSQL, engineered around a strict **Database-per-Tenant (Isolated PostgreSQL DB per School/Institution)** architecture.
- **Target Institutions:**
  - Private K–12 Schools (Single-campus & Multi-campus networks)
  - Public / Government Schools (District/Ministry-managed, grant-funded, compliance-driven)
  - Higher Education (Colleges, Institutes, Credit-Hour & Semester Programs)
- **Deployment & Connectivity Modes:** Cloud SaaS, Self-Hosted On-Premises, and Hybrid Edge (Local Campus Server with Offline Sync to Cloud).
- **Localization:** First-class Bilingual Support (**Arabic RTL & English LTR**), dual calendars (**Gregorian & Hijri**), multi-currency, and region-flexible payment workflows (Cash, Bank Transfer, Cheque, Mobile Wallets, Online Gateways).

---

## 2. User Roles & Access Matrix (RBAC + ABAC)

| Role | Scope | Core Capabilities |
| :--- | :--- | :--- |
| **Platform Super Admin** | Control Plane DB | Tenant provisioning, DB lifecycle, subscription billing, feature flags, global telemetry |
| **Ministry / District Auditor** | Public School Tenants | Read-only compliance dashboards, enrollment/attendance aggregates, grant utilization |
| **Institution Super Admin** | Single Tenant DB | Full campus configuration, RBAC policy management, academic year rollover, audit logs |
| **Campus Principal / Dean** | Specific Campus | Academic oversight, timetable approvals, discipline escalation, faculty performance |
| **Registrar / Admissions Officer** | Campus / Tenant | Online applications, document verification, transfers, student lifecycle, transcripts |
| **Accountant / Bursar** | Campus / Tenant | Fee structures, invoicing, cash/bank receipts, scholarships, general ledger, payroll |
| **HR Manager** | Tenant | Staff contracts, biometric/shift attendance, leave balances, payroll runs, appraisals |
| **Teacher / Lecturer** | Assigned Sections | Daily/period attendance, lesson plans, homework/quizzes (LMS), grade entry, behavior logs |
| **Transport & Fleet Manager** | Campus / Tenant | Bus routes, stops, vehicle maintenance, driver assignment, GPS/RFID boarding logs |
| **Librarian & Storekeeper** | Campus | Book catalog (ISBN), circulation, fines, uniform/book/lab inventory, purchase orders |
| **Parent / Guardian** | Linked Children | Mobile/Web portal: attendance alerts, grades, homework, fee invoices, receipts, bus tracking |
| **Student** | Self | Timetable, LMS assignments/quizzes, digital ID (QR), exam results, library loans |

---

## 3. Core Functional Modules

### 3.1 Admissions, Student Information System (SIS) & Multi-Campus
- **Online Application Portal:** Customizable multi-step admission forms (Arabic/English) with applicant tracking pipeline (`Inquiry -> Applied -> Document Review -> Entrance Exam/Interview -> Accepted -> Enrolled`).
- **Document Verification Checklist:** Configurable required documents per grade/program (Birth Certificate, National ID/Passport, Previous Transcript, Immunization Record) with expiry tracking and approval states.
- **Family & Sibling Graph:** Unified Guardian profiles linked to multiple students across campuses for consolidated billing and sibling discounts.
- **Enrollment History & Transfers:**
  - Immutable academic history log across years, campuses, grades, and sections.
  - Internal campus-to-campus transfers and external Transfer Certificate (TC) / Clearance generation.
- **Multi-Campus Profiles:** Shared tenant-level chart of accounts and HR pool, with campus-level isolation for timetables, classrooms, inventory stores, and local fee schedules.

### 3.2 Academics, Timetables, Exams & Optional LMS
- **Academic Structure:**
  - *K–12 Mode:* Academic Years -> Terms/Semesters -> Stages (KG, Primary, Prep, Secondary) -> Grades -> Sections.
  - *College Mode:* Academic Years -> Semesters/Quarters -> Faculties/Departments -> Degree Programs -> Courses (Credit Hours, Prerequisites) -> Class Sections.
- **Curriculum & Term Planning:** Unit/week syllabus mapping, learning objectives, and teacher lesson plan submission/approval.
- **Timetable & Substitution Engine:** Constraint-based timetable builder (teacher availability, room capacity, lab requirements, double periods) with clash detection and daily substitute teacher assignment.
- **Exam Banks & Assessment:**
  - Question bank tagged by subject, topic, Bloom's taxonomy level, and difficulty.
  - Configurable assessment weights (e.g., 20% Quizzes, 20% Midterm, 10% Participation, 50% Final).
  - *K–12 Grading:* Percentage, letter grades, GPA, skill/competency rubrics, and automated promotion/detention rules.
  - *College Grading:* Credit-hour GPA/CGPA calculation, academic probation alerts, add/drop windows, and official transcripts.
- **Report Cards:** Drag-and-drop / HTML-to-PDF bilingual report card templates with QR verification codes.
- **Optional Modular LMS:** Toggleable per school/grade. Includes homework submission, file attachments, auto-graded online quizzes, discussion threads, and recorded lecture links.

### 3.3 Attendance & Student Behavior
- **Multi-Modal Check-In:**
  - Manual teacher roll-call (Web & Mobile App, daily or per-period).
  - QR Code / NFC / RFID student badge scanning at school gates or bus boarding.
  - Biometric device webhook/sync agent integration.
- **Automated Absence Alerts:** Configurable rules triggering instant push notifications, SMS, or WhatsApp messages to guardians upon unexcused absence or late arrival.
- **Behavior & Discipline Logs:** Positive merit points and incident/infraction records with severity levels, counselor notes, parent acknowledgement, and disciplinary actions.

### 3.4 Finance, Tuition Billing & Full General Ledger Accounting
- **Tuition & Fee Management:**
  - Dynamic fee structures by campus, grade/program, nationality, or boarding/transport status.
  - Flexible installment schedules (annual, termly, monthly, custom due dates) with automated late-fee rules.
  - Scholarships, financial aid, grants, and automatic sibling discount rules.
- **Payment Channels (Local & Online):**
  - **Cashier Desk (Cash & Cheque):** Instant thermal/A4 receipt printing, daily cashier shift reconciliation, cheque maturity/bounce tracking.
  - **Local Bank Transfers & Mobile Money:** Parent uploads bank deposit slip / transfer reference -> Accountant verification queue -> Receipt posting.
  - **Online Payment Gateways:** Pluggable adapter interface (Stripe, Moyasar, Tap, HyperPay, PayTabs, local bank APIs) with webhook idempotency.
- **Double-Entry General Ledger (GL):**
  - Automated journal entries generated from fee invoices, receipts, refunds, payroll, and inventory purchases.
  - Customizable Chart of Accounts (Assets, Liabilities, Equity, Revenue, Expenses), cost centers (per campus), trial balance, income statement, and balance sheet.

### 3.5 Human Resources (HR) & Payroll
- **Staff Directory & Contracts:** Faculty and non-teaching staff profiles, qualifications, teaching load limits, contract types (full-time, part-time, adjunct/per-hour), and document expiry alerts.
- **Staff Attendance & Leave:** Shift schedules, biometric/mobile geofenced check-in, leave types (annual, sick, emergency, maternity), and multi-level leave approval workflows.
- **Payroll Engine:** Basic salary, housing/transport allowances, overtime/extra-period pay, tax/social security deductions, loan/advance installments, payslip PDF generation, and WPS/bank transfer export files.

### 3.6 Operations: Transport, Library & Inventory
- **Transport & Fleet Management:** Vehicles, drivers, conductors, GPS/route definitions, pickup/drop-off stops, student route subscriptions, and boarding verification logs.
- **Library Management:** MARC/ISBN catalog, barcode/QR labeling, student/staff borrowing limits, reservations, overdue alerts, and fine posting to student accounts.
- **Inventory & Store Management:** Multi-warehouse tracking (uniforms, textbooks, stationery, IT/lab equipment), stock-in/out, low-stock alerts, vendor purchase orders, and student store sales.

### 3.7 Parent & Student Communication & Mobile Apps
- **Communication Hub:** Targeted announcements (by campus, grade, section, bus route, or overdue fee status), direct parent-teacher messaging with office-hour quiet rules, and event calendar.
- **Parent & Student Mobile Apps (iOS/Android/PWA):** Full RTL/LTR support, offline caching of timetables/report cards, push notifications, digital fee payment/slip upload, and attendance excuse requests.

---

## 4. Public Schools vs. Private Schools: Separated Specifications

The platform supports both **Private/Commercial Institutions** and **Public/Government Schools** via tenant configuration profiles (`institution_sector = 'PRIVATE' | 'PUBLIC'`).

| Capability Area | Private / Commercial Schools | Public / Government Schools |
| :--- | :--- | :--- |
| **Primary Funding & Billing** | Tuition-driven: complex installment plans, sibling discounts, late penalties, commercial invoicing, tax/VAT compliance. | Government-funded: zero-tuition default; tracks ministry capitation grants, student meal/book subsidies, and optional nominal activity fees. |
| **Admissions & Intake** | Marketing funnel, entrance exams, interviews, seat reservation deposits, selective acceptance. | Catchment-area / zoning rules, mandatory enrollment quotas, national ID verification, automated batch intake from ministry feeds. |
| **Governance & Oversight** | Single-school board or private holding group; tenant-isolated reporting. | Hierarchical oversight: School -> District/Directorate -> Ministry of Education (aggregated anonymized or compliant roll-up APIs). |
| **HR & Payroll** | School-managed salaries, custom allowances, local payroll disbursement, commercial labor contracts. | Civil-service grade scales; often externalized payroll (requires attendance & teaching-load export to Ministry HR/Finance systems). |
| **Curriculum & Grading** | National, IB, British, American, or custom curricula; flexible grading rubrics. | Strictly standardized national curriculum, unified exam schedules, and government-mandated report card formats. |
| **Inventory & Assets** | Commercial retail (uniform/book sales to parents) + internal asset tracking. | Textbook distribution tracking (free loan per academic year, return condition check) + government asset register. |
| **Offline & Infrastructure** | Cloud SaaS primary; optional local edge server for large campuses. | High priority on **Offline-First Local Edge Sync** due to rural/municipal bandwidth constraints. |

---

## 5. Non-Functional Requirements (NFRs)
- **Strict Data Isolation:** Zero shared tenant business tables. Every school operates in its own dedicated PostgreSQL database.
- **Offline Resilience:** Local campus edge node + client-side IndexedDB/SQLite queue capable of operating 100% offline for attendance, cashier receipts, and POS/library scans for up to 14 days, with deterministic conflict resolution on sync.
- **Performance:** Sub-200ms P95 API response time for standard CRUD; batch report card/invoice generation via background workers.
- **Security & Compliance:** Encryption at rest (AES-256) and in transit (TLS 1.3), row-level audit trails, automated encrypted off-site backups per tenant DB, and GDPR/local data residency compliance.
