# Phase 3: Academics, Attendance, Behavior, LMS & Bilingual WeasyPrint PDFs

## Objective
Build academic structure management, clash-free timetable scheduling, bulk exam mark entry, GPA/percentage calculation, bilingual RTL/LTR WeasyPrint PDF report cards, multi-modal attendance with automated absence alerts, behavior logging, and the toggleable LMS module.

## Target Files in Monorepo
- `backend/app/modules/academics/router.py`
- `backend/app/modules/attendance/router.py`
- `backend/app/modules/lms/router.py`
- `backend/app/templates/pdf/report_card_template.html`

## 1. Academics Router (`backend/app/modules/academics/router.py`)
- `POST /api/v1/academic-years` — Create academic year (optionally marks `is_current = TRUE`).
- `POST /api/v1/academic-terms` — Create term/semester with weight percentage.
- `POST /api/v1/programs-or-grades` — Supports `K12_GRADE` and `COLLEGE_PROGRAM`.
- `POST /api/v1/sections` — Create class sections with capacity and homeroom teacher.
- `POST /api/v1/subjects` — Create subjects/credit-hour courses.
- `POST /api/v1/timetables/generate` — Validates and schedules slots with **clash detection** for:
  - `TEACHER_CLASH`
  - `ROOM_CLASH`
  - `SECTION_CLASH`
  Returns `409 Conflict` with detailed clash list if overlaps occur.
- `POST /api/v1/exams` — Create exam linked to term, grade/program, and subject.
- `POST /api/v1/exams/{exam_id}/marks/bulk` — Batch upsert marks with bounds validation, automatic letter-grade calculation, and approval flag.
- `GET /api/v1/students/{student_id}/report-card?term_id=...&lang=ar|en` — Computes weighted percentage and credit-hour GPA, renders bilingual RTL/LTR HTML/PDF via **WeasyPrint** using `report_card_template.html`.

## 2. Attendance & Behavior Router (`backend/app/modules/attendance/router.py`)
- `POST /api/v1/attendance/bulk` — Daily or period-wise attendance supporting `MANUAL`, `QR_SCAN`, `BIOMETRIC`, and `MOBILE` check-ins. Automatically enqueues `ABSENCE_ALERT` messages into `notification_outbox` for absent students.
- `POST /api/v1/behavior-logs` — Records `MERIT` or `INFRACTION` points and optionally enqueues `BEHAVIOR_ALERT` for guardians.

## 3. LMS Router (`backend/app/modules/lms/router.py`)
- `POST /api/v1/lms/activities` — Creates `HOMEWORK`, `QUIZ`, or `MATERIAL` entries.
- `GET /api/v1/lms/activities?section_id=...` — Lists activities for a section.
- `POST /api/v1/lms/activities/{activity_id}/submissions` — Stores student submissions and auto-grades `QUIZ` activities when `content_json.answer_key` is present.

## Verification Checklist
- [ ] Overlapping teacher/room/section timetable slots return HTTP `409`.
- [ ] Marking a student `ABSENT` inserts a `PENDING` row into `notification_outbox`.
- [ ] `GET /api/v1/students/{id}/report-card?lang=ar` returns properly shaped Arabic RTL PDF output.