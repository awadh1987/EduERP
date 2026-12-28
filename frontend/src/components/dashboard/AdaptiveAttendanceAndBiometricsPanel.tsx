"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { executeOrQueueOfflineMutation } from "@/lib/offlineOutbox";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

type HigherEdTab = "lectures" | "monthly_matrix" | "deprivation_dn" | "biometrics";
type K12Tab = "daily_rollcall" | "monthly_matrix" | "conduct" | "biometrics";

function Banner({ notice, error }: { notice: string | null; error: string | null }) {
  return (
    <>
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900 dark:border-emerald-800/40 dark:bg-emerald-950/30 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-800/40 dark:bg-rose-950/30 dark:text-rose-200">
          {error}
        </div>
      )}
    </>
  );
}

export function AdaptiveAttendanceAndBiometricsPanel({ campusId }: { campusId?: string }) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const isHigherEd =
    terms.type === "COLLEGE_UNIVERSITY" || terms.type === "TRAINING_INSTITUTE";

  const [higherTab, setHigherTab] = useState<HigherEdTab>("lectures");
  const [k12Tab, setK12Tab] = useState<K12Tab>("daily_rollcall");

  const activeTab = isHigherEd ? higherTab : k12Tab;

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Shared reference lookups
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [students, setStudents] = useState<Array<Record<string, unknown>>>([]);
  const [liveSessions, setLiveSessions] = useState<Array<Record<string, unknown>>>([]);

  // 1. K-12 Daily Roll-Call & Conduct state
  const [dailyDate, setDailyDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [dailySectionId, setDailySectionId] = useState("");
  const [dailyRows, setDailyRows] = useState<Array<Record<string, unknown>>>([]);
  const [behaviorLogs, setBehaviorLogs] = useState<Array<Record<string, unknown>>>([]);
  const [attModal, setAttModal] = useState(false);
  const [attForm, setAttForm] = useState({ section_id: "", student_id: "", status: "PRESENT" });
  const [behModal, setBehModal] = useState(false);
  const [behForm, setBehForm] = useState({
    student_id: "",
    log_type: "MERIT" as "MERIT" | "INFRACTION",
    severity: "LOW" as "LOW" | "MEDIUM" | "HIGH",
    points: 5,
    description_en: "",
    description_ar: "",
    notify_parent: false,
  });

  // 2. Monthly 30-Day Matrix state (shared between Higher-Ed & K-12)
  const [matrixMonth, setMatrixMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [matrixProgramId, setMatrixProgramId] = useState("");
  const [matrixSectionId, setMatrixSectionId] = useState("");
  const [matrixData, setMatrixData] = useState<{
    year_month: string;
    days: number[];
    total_students: number;
    avg_attendance_pct: number;
    rows: Array<Record<string, unknown>>;
  } | null>(null);

  // 3. University/Institute Lecture Roll-Call state
  const [lectureSessions, setLectureSessions] = useState<Array<Record<string, unknown>>>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");
  const [rosterRows, setRosterRows] = useState<Array<Record<string, unknown>>>([]);
  const [rosterDraft, setRosterDraft] = useState<Record<string, string>>({});
  const [lecModal, setLecModal] = useState(false);
  const [lecForm, setLecForm] = useState({
    subject_course_id: "",
    program_grade_id: "",
    section_id: "",
    live_session_id: "",
    session_date: new Date().toISOString().slice(0, 10),
    session_type: "LECTURE" as "LECTURE" | "LAB" | "TUTORIAL" | "SEMINAR",
    topic_title: "",
    contact_hours: 2,
    first_warning_pct: 15,
    max_absence_deprivation_pct: 25,
  });

  // 4. Deprivation (DN) Report state
  const [dnCourseFilter, setDnCourseFilter] = useState("");
  const [dnStatusFilter, setDnStatusFilter] = useState("");
  const [dnReport, setDnReport] = useState<{
    summary: { total_rows: number; good_standing: number; warning_15: number; deprived_dn: number };
    rows: Array<Record<string, unknown>>;
  } | null>(null);

  // 5. Biometric Terminals & USB Importer state
  const [devices, setDevices] = useState<Array<Record<string, unknown>>>([]);
  const [punches, setPunches] = useState<Array<Record<string, unknown>>>([]);
  const [devModal, setDevModal] = useState(false);
  const initialDevForm = useMemo(
    () => ({
      device_code: "",
      device_name: "",
      vendor_protocol: "ZKTECO_ADMS",
      location_type: "MAIN_GATE",
      serial_number: "",
    }),
    [],
  );
  const devDraft = usePersistedFormDraft("biometric_new_device", initialDevForm, {
    enabled: true,
    tenantSlug: brand.slug,
  });
  const devForm = devDraft.values;
  const setDevForm = devDraft.setValues;
  const [newDeviceSecret, setNewDeviceSecret] = useState<{
    device_code: string;
    api_key: string;
    webhook_url: string;
    adms_url: string;
  } | null>(null);
  const [uploadDeviceId, setUploadDeviceId] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const loadLookups = useCallback(async () => {
    const [p, sec, sub, stuRes, live] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>(
        "/api/v1/sis/students?limit=200",
        { locale },
      ).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/live-sessions", { locale }).catch(() => []),
    ]);
    const pList = Array.isArray(p) ? p : [];
    const sList = Array.isArray(sec) ? sec : [];
    const subList = Array.isArray(sub) ? sub : [];
    const stuList = Array.isArray(stuRes) ? stuRes : stuRes.items || [];
    setPrograms(pList);
    setSections(sList);
    setSubjects(subList);
    setStudents(stuList);
    setLiveSessions(Array.isArray(live) ? live : []);

    if (sList[0]?.id) {
      setAttForm((f) => (f.section_id ? f : { ...f, section_id: String(sList[0].id) }));
      setLecForm((f) => (f.section_id ? f : { ...f, section_id: String(sList[0].id) }));
    }
    if (pList[0]?.id) {
      setLecForm((f) => (f.program_grade_id ? f : { ...f, program_grade_id: String(pList[0].id) }));
    }
    if (subList[0]?.id) {
      setLecForm((f) => (f.subject_course_id ? f : { ...f, subject_course_id: String(subList[0].id) }));
    }
    if (stuList[0]?.id) {
      setAttForm((f) => (f.student_id ? f : { ...f, student_id: String(stuList[0].id) }));
      setBehForm((f) => (f.student_id ? f : { ...f, student_id: String(stuList[0].id) }));
    }
  }, [locale]);

  const loadDailyAndConduct = useCallback(async () => {
    const qs = new URLSearchParams({ attendance_date: dailyDate });
    if (dailySectionId) qs.set("section_id", dailySectionId);
    const [att, beh] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/attendance/daily?${qs.toString()}`, { locale }).catch(
        () => [],
      ),
      isHigherEd
        ? Promise.resolve([])
        : clientApiFetch<Array<Record<string, unknown>>>("/api/v1/behavior/logs", { locale }).catch(() => []),
    ]);
    setDailyRows(Array.isArray(att) ? att : []);
    setBehaviorLogs(Array.isArray(beh) ? beh : []);
  }, [dailyDate, dailySectionId, locale, isHigherEd]);

  const loadMonthlyMatrix = useCallback(async () => {
    const qs = new URLSearchParams({ year_month: matrixMonth });
    if (matrixProgramId) qs.set("program_grade_id", matrixProgramId);
    if (matrixSectionId) qs.set("section_id", matrixSectionId);
    if (campusId) qs.set("campus_id", campusId);
    const res = await clientApiFetch<{
      year_month: string;
      days: number[];
      total_students: number;
      avg_attendance_pct: number;
      rows: Array<Record<string, unknown>>;
    }>(`/api/v1/academics/attendance/monthly-matrix?${qs.toString()}`, { locale }).catch(() => null);
    setMatrixData(res);
  }, [matrixMonth, matrixProgramId, matrixSectionId, campusId, locale]);

  const loadLectureSessions = useCallback(async () => {
    const list = await clientApiFetch<Array<Record<string, unknown>>>(
      "/api/v1/academics/lecture-attendance/sessions",
      { locale },
    ).catch(() => []);
    const arr = Array.isArray(list) ? list : [];
    setLectureSessions(arr);
    if (arr.length > 0 && !selectedSessionId) {
      setSelectedSessionId(String(arr[0].id));
    }
  }, [locale, selectedSessionId]);

  const loadSessionRoster = useCallback(
    async (sid: string) => {
      if (!sid) {
        setRosterRows([]);
        return;
      }
      const res = await clientApiFetch<{ roster?: Array<Record<string, unknown>> }>(
        `/api/v1/academics/lecture-attendance/sessions/${sid}/roster`,
        { locale },
      ).catch(() => ({ roster: [] }));
      const rows = Array.isArray(res.roster) ? res.roster : [];
      setRosterRows(rows);
      const nextDraft: Record<string, string> = {};
      for (const r of rows) {
        nextDraft[String(r.student_id)] = String(r.status || "PRESENT");
      }
      setRosterDraft(nextDraft);
    },
    [locale],
  );

  const loadDeprivation = useCallback(async () => {
    const qs = new URLSearchParams();
    if (dnCourseFilter) qs.set("subject_course_id", dnCourseFilter);
    if (dnStatusFilter) qs.set("status_filter", dnStatusFilter);
    const res = await clientApiFetch<{
      summary: { total_rows: number; good_standing: number; warning_15: number; deprived_dn: number };
      rows: Array<Record<string, unknown>>;
    }>(`/api/v1/academics/lecture-attendance/deprivation-report?${qs.toString()}`, { locale }).catch(() => null);
    setDnReport(res);
  }, [dnCourseFilter, dnStatusFilter, locale]);

  const loadBiometrics = useCallback(async () => {
    const [devs, pnch] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/biometrics/devices", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/biometrics/punches?limit=100", { locale }).catch(
        () => [],
      ),
    ]);
    setDevices(Array.isArray(devs) ? devs : []);
    setPunches(Array.isArray(pnch) ? pnch : []);
  }, [locale]);

  useEffect(() => {
    void loadLookups();
  }, [loadLookups]);

  useEffect(() => {
    if (activeTab === "daily_rollcall" || activeTab === "conduct") {
      void loadDailyAndConduct();
    } else if (activeTab === "monthly_matrix") {
      void loadMonthlyMatrix();
    } else if (activeTab === "lectures") {
      void loadLectureSessions();
    } else if (activeTab === "deprivation_dn") {
      void loadDeprivation();
    } else if (activeTab === "biometrics") {
      void loadBiometrics();
    }
  }, [
    activeTab,
    loadDailyAndConduct,
    loadMonthlyMatrix,
    loadLectureSessions,
    loadDeprivation,
    loadBiometrics,
  ]);

  useEffect(() => {
    if (selectedSessionId && activeTab === "lectures") {
      void loadSessionRoster(selectedSessionId);
    }
  }, [selectedSessionId, activeTab, loadSessionRoster]);

  // ------------------------------------------------------------------
  // Handlers: K-12 Daily & Conduct
  // ------------------------------------------------------------------
  async function handleMarkAllDailyPresent() {
    const secId = dailySectionId || attForm.section_id || String(sections[0]?.id || "");
    if (!secId || students.length === 0) {
      setError(isAr ? "يرجى اختيار الشعبة أولاً وتأكد من وجود طلاب مسجلين." : "Select a section with enrolled students first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const entries = students.map((s) => ({
        student_id: String(s.id),
        status: "PRESENT",
        check_in_method: "MANUAL",
      }));
      const res = await executeOrQueueOfflineMutation({
        tenantSlug: brand?.slug,
        category: "attendance",
        label_ar: `تحضير جماعي (${entries.length} طالب — ${dailyDate})`,
        label_en: `Bulk attendance (${entries.length} students — ${dailyDate})`,
        endpoint: "/api/v1/attendance/bulk",
        method: "POST",
        locale,
        payload: {
          section_id: secId,
          attendance_date: dailyDate,
          send_absence_alerts: false,
          entries,
        },
      });
      if (res.queued) {
        setNotice(
          isAr
            ? `🟠 بدون إنترنت: تم حفظ تحضير ${entries.length} طالب في طابور المزامنة المحلي وسيُرحّل تلقائياً.`
            : `🟠 Offline: queued attendance for ${entries.length} students in local IndexedDB outbox.`,
        );
      } else {
        setNotice(
          isAr
            ? `تم تحضير جميع الطلاب (${entries.length}) كحاضرين بنجاح.`
            : `Marked all ${entries.length} students PRESENT.`,
        );
        await loadDailyAndConduct();
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to mark all present.");
    } finally {
      setBusy(false);
    }
  }

  async function saveSingleAttendance() {
    setBusy(true);
    setModalErr(null);
    try {
      const res = await executeOrQueueOfflineMutation({
        tenantSlug: brand?.slug,
        category: "attendance",
        label_ar: `تحضير طالب (${attForm.status} — ${dailyDate})`,
        label_en: `Student attendance (${attForm.status} — ${dailyDate})`,
        endpoint: "/api/v1/attendance/bulk",
        method: "POST",
        locale,
        payload: {
          section_id: attForm.section_id,
          attendance_date: dailyDate,
          send_absence_alerts: true,
          entries: [{ student_id: attForm.student_id, status: attForm.status, check_in_method: "MANUAL" }],
        },
      });
      setAttModal(false);
      if (res.queued) {
        setNotice(
          isAr
            ? "🟠 بدون إنترنت: تم حفظ تحضير الطالب في طابور المزامنة المحلي."
            : "🟠 Offline: student attendance queued in IndexedDB outbox.",
        );
      } else {
        setNotice(isAr ? "تم تسجيل حضور الطالب بنجاح." : "Student attendance recorded.");
        await loadDailyAndConduct();
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to record attendance.");
    } finally {
      setBusy(false);
    }
  }

  async function cycleDailyStatus(row: Record<string, unknown>) {
    const order = ["PRESENT", "LATE", "ABSENT", "EXCUSED"];
    const next = order[(order.indexOf(String(row.status || "PRESENT")) + 1) % order.length];
    try {
      await clientApiFetch(`/api/v1/attendance/${String(row.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: next }),
      });
      setNotice(`${isAr ? "تم تحديث الحالة إلى" : "Status updated to"} ${next}`);
      await loadDailyAndConduct();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to cycle status.");
    }
  }

  async function saveBehaviorLog() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/behavior/logs", {
        method: "POST",
        locale,
        body: JSON.stringify({
          ...behForm,
          description_en: behForm.description_en.trim() || behForm.description_ar.trim(),
          description_ar: behForm.description_ar.trim() || behForm.description_en.trim(),
        }),
      });
      setBehModal(false);
      setNotice(isAr ? "تم حفظ سجل السلوك والمواظبة." : "Behavior log saved.");
      await loadDailyAndConduct();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save behavior log.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: University / Institute Lectures & DN
  // ------------------------------------------------------------------
  async function createLectureSession() {
    setBusy(true);
    setModalErr(null);
    try {
      const created = await clientApiFetch<Record<string, unknown>>(
        "/api/v1/academics/lecture-attendance/sessions",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            subject_course_id: lecForm.subject_course_id || null,
            program_grade_id: lecForm.program_grade_id || null,
            section_id: lecForm.section_id || null,
            live_session_id: lecForm.live_session_id || null,
            session_date: lecForm.session_date,
            session_type: lecForm.session_type,
            topic_title: lecForm.topic_title.trim() || null,
            contact_hours: Number(lecForm.contact_hours),
            first_warning_pct: Number(lecForm.first_warning_pct),
            max_absence_deprivation_pct: Number(lecForm.max_absence_deprivation_pct),
          }),
        },
      );
      setLecModal(false);
      setNotice(isAr ? "تم إنشاء جلسة المحاضرة / المعمل بنجاح." : "Lecture/Lab session created.");
      await loadLectureSessions();
      if (created?.id) setSelectedSessionId(String(created.id));
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create lecture session.");
    } finally {
      setBusy(false);
    }
  }

  async function saveLectureRoster(markAllPresent: boolean) {
    if (!selectedSessionId) return;
    setBusy(true);
    setError(null);
    try {
      const records = Object.entries(rosterDraft).map(([student_id, st]) => ({
        student_id,
        status: markAllPresent ? "PRESENT" : st,
        source: "MANUAL",
      }));
      const out = await executeOrQueueOfflineMutation<{ saved_count: number }>({
        tenantSlug: brand?.slug,
        category: "attendance",
        label_ar: `تحضير محاضرة (${records.length} طالب)`,
        label_en: `Lecture attendance (${records.length} students)`,
        endpoint: `/api/v1/academics/lecture-attendance/sessions/${selectedSessionId}/mark-bulk`,
        method: "POST",
        locale,
        payload: markAllPresent
          ? { mark_all_present: true, exceptions: [] }
          : { mark_all_present: false, records },
      });
      if (out.queued) {
        setNotice(
          isAr
            ? `🟠 بدون إنترنت: تم حفظ تحضير المحاضرة (${records.length} طالب) في طابور المزامنة المحلي.`
            : `🟠 Offline: lecture attendance (${records.length} students) queued in IndexedDB outbox.`,
        );
      } else {
        setNotice(
          isAr
            ? `تم حفظ تحضير المحاضرة لـ ${out.data.saved_count} طالب.`
            : `Saved lecture attendance for ${out.data.saved_count} students.`,
        );
        await loadLectureSessions();
        await loadSessionRoster(selectedSessionId);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save lecture attendance.");
    } finally {
      setBusy(false);
    }
  }

  async function syncLectureFromBiometrics() {
    if (!selectedSessionId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await clientApiFetch<{ present_synced: number; absent_synced: number }>(
        `/api/v1/academics/lecture-attendance/sessions/${selectedSessionId}/sync-biometrics`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({ mark_missing_absent: true }),
        },
      );
      setNotice(
        isAr
          ? `تمت المزامنة من بصمة القاعة: ${res.present_synced} حاضر، ${res.absent_synced} غائب.`
          : `Synced from biometric hall terminal: ${res.present_synced} present, ${res.absent_synced} absent.`,
      );
      await loadLectureSessions();
      await loadSessionRoster(selectedSessionId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Biometric hall sync failed.");
    } finally {
      setBusy(false);
    }
  }

  async function syncLectureFromLiveClassroom() {
    if (!selectedSessionId) return;
    const sess = lectureSessions.find((s) => String(s.id) === selectedSessionId);
    const liveId = String(sess?.live_session_id || liveSessions[0]?.id || "");
    if (!liveId) {
      setError(isAr ? "لا توجد جلسة فصل افتراضي مباشر مرتبطة بهذه المحاضرة." : "No Live Virtual Classroom session linked.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await clientApiFetch<{ present_synced: number; absent_synced: number }>(
        `/api/v1/academics/lecture-attendance/sessions/${selectedSessionId}/sync-live-classroom`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({ live_session_id: liveId, mark_missing_absent: true }),
        },
      );
      setNotice(
        isAr
          ? `تمت المزامنة من الفصل الافتراضي: ${res.present_synced} حاضر، ${res.absent_synced} غائب.`
          : `Synced from Live Classroom: ${res.present_synced} present, ${res.absent_synced} absent.`,
      );
      await loadLectureSessions();
      await loadSessionRoster(selectedSessionId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Live classroom sync failed.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Biometric Devices & USB File Import
  // ------------------------------------------------------------------
  async function createBiometricDevice() {
    setBusy(true);
    setModalErr(null);
    try {
      const created = await clientApiFetch<Record<string, unknown>>("/api/v1/biometrics/devices", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || null,
          device_code: devForm.device_code.trim().toUpperCase(),
          device_name: devForm.device_name.trim(),
          vendor_protocol: devForm.vendor_protocol,
          location_type: devForm.location_type,
          serial_number: devForm.serial_number.trim() || null,
        }),
      });
      devDraft.clearDraft(initialDevForm);
      setDevModal(false);
      setNewDeviceSecret({
        device_code: String(created.device_code || ""),
        api_key: String(created.device_api_key || ""),
        webhook_url: String(created.webhook_url || ""),
        adms_url: String(created.zkteco_adms_url || ""),
      });
      setNotice(
        isAr
          ? "تم تسجيل جهاز البصمة بنجاح. يرجى نسخ مفتاح الربط السري الآن (يظهر مرة واحدة)."
          : "Biometric terminal registered. Copy the one-time API key now.",
      );
      await loadBiometrics();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to register biometric device.");
    } finally {
      setBusy(false);
    }
  }

  async function handleImportPunchFile(e: React.FormEvent) {
    e.preventDefault();
    if (!uploadFile) {
      setError(isAr ? "يرجى اختيار ملف سجل البصمة (.dat / .csv / .xlsx)." : "Choose a .dat, .csv, or .xlsx punch file.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      if (uploadDeviceId) fd.append("device_id", uploadDeviceId);
      const res = await fetch("/api/v1/biometrics/punches/import-file", {
        method: "POST",
        credentials: "include",
        headers: { "Accept-Language": locale, "X-Requested-With": "school-erp-web" },
        body: fd,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Import failed.");
      setNotice(
        isAr
          ? `تم استيراد الملف بنجاح: ${data.inserted_count} بصمة جديدة (تم تخطي ${data.duplicate_skipped_count} مكررة) — تحديث ${data.reconciled_students} طالب و ${data.reconciled_staff} موظف.`
          : `Imported ${data.inserted_count} punches (${data.duplicate_skipped_count} duplicates skipped) — reconciled ${data.reconciled_students} students & ${data.reconciled_staff} staff.`,
      );
      setUploadFile(null);
      await loadBiometrics();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to import punch file.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Deleted successfully.");
      if (activeTab === "biometrics") await loadBiometrics();
      else if (activeTab === "lectures") {
        setSelectedSessionId("");
        await loadLectureSessions();
      } else await loadDailyAndConduct();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const tabs = useMemo(
    () =>
      isHigherEd
        ? ([
            ["lectures", "🎓 تحضير المحاضرات والمعامل", "🎓 Lecture & Lab Roll-Call"],
            ["monthly_matrix", "📅 السجل اليومي والشهري بالبصمة", "📅 30-Day Biometric Matrix"],
            ["deprivation_dn", "⚠️ إنذارات الغياب والحرمان DN", "⚠️ Absence Warnings & DN"],
            ["biometrics", "🔐 أجهزة البصمة واستيراد السجلات", "🔐 Biometric Terminals & Import"],
          ] as const)
        : ([
            ["daily_rollcall", "✅ التحضير اليومي السريع والبصمة", "✅ Daily Gate & Homeroom Roll-Call"],
            ["monthly_matrix", "📅 الكشف الشهري للحضور والغياب", "📅 30-Day Monthly Matrix"],
            ["conduct", "📋 السلوك والمواظبة", "📋 Student Conduct & Behavior"],
            ["biometrics", "🔐 أجهزة البصمة واستيراد السجلات", "🔐 Biometric Terminals & Import"],
          ] as const),
    [isHigherEd],
  );

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />

      {/* Adaptive Tab Switcher */}
      <div className="flex flex-wrap gap-2 rounded-2xl border bg-white p-2 shadow-sm dark:border-white/10 dark:bg-slate-900">
        {tabs.map(([id, arLabel, enLabel]) => {
          const active = activeTab === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => {
                setNotice(null);
                setError(null);
                if (isHigherEd) setHigherTab(id as HigherEdTab);
                else setK12Tab(id as K12Tab);
              }}
              className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                active
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
              }`}
            >
              {isAr ? arLabel : enLabel}
            </button>
          );
        })}
      </div>

      {/* ================================================================ */}
      {/* TAB: UNIVERSITY / INSTITUTE LECTURE & LAB ROLL-CALL               */}
      {/* ================================================================ */}
      {isHigherEd && activeTab === "lectures" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={
              isAr
                ? "تحضير المحاضرات والمعامل الأكاديمية (المرتبطة بالبصمة والفصل المباشر)"
                : "Course Lecture & Lab Roll-Call (Biometrics & Live Classroom Sync)"
            }
            totalCount={lectureSessions.length}
            addLabelAr="إنشاء جلسة محاضرة / معمل"
            addLabelEn="New Lecture / Lab Session"
            onAdd={() => {
              setModalErr(null);
              setLecModal(true);
            }}
            onRefresh={() => void loadLectureSessions()}
          />

          <div className="grid gap-4 lg:grid-cols-12">
            {/* Sessions List */}
            <div className="space-y-2 lg:col-span-4">
              {lectureSessions.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد جلسات محاضرات مسجلة بعد"
                  titleEn="No lecture sessions created yet"
                  ctaLabelAr="إنشاء أول جلسة محاضرة"
                  ctaLabelEn="Create First Lecture Session"
                  onAdd={() => setLecModal(true)}
                />
              ) : (
                lectureSessions.map((sess) => {
                  const sid = String(sess.id);
                  const active = sid === selectedSessionId;
                  return (
                    <div
                      key={sid}
                      className={`cursor-pointer rounded-xl border p-3.5 text-xs transition ${
                        active
                          ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/30"
                          : "bg-white hover:border-slate-300 dark:border-white/10 dark:bg-slate-900"
                      }`}
                      onClick={() => setSelectedSessionId(sid)}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="font-bold text-slate-900 dark:text-white">
                            {String(sess.course_code)} — {String(isAr ? sess.course_name_ar : sess.course_name_en)}
                          </div>
                          <div className="mt-1 text-[11px] text-slate-500">
                            {String(sess.session_date)} · {String(sess.session_type)} ({String(sess.contact_hours)}h)
                          </div>
                          {Boolean(sess.topic_title) && (
                            <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
                              {String(sess.topic_title)}
                            </div>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeleting({
                              url: `/api/v1/academics/lecture-attendance/sessions/${sid}`,
                              label: `${String(sess.course_code)} (${String(sess.session_date)})`,
                            });
                          }}
                          className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </div>
                      <div className="mt-2 flex gap-2 text-[10px] font-bold">
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-800">
                          {isAr ? "حاضر:" : "Present:"} {Number(sess.present_count || 0)}
                        </span>
                        <span className="rounded-full bg-rose-100 px-2 py-0.5 text-rose-800">
                          {isAr ? "غائب:" : "Absent:"} {Number(sess.absent_count || 0)}
                        </span>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {/* Active Session Roll-Call Roster */}
            <div className="rounded-2xl border bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900 lg:col-span-8">
              {!selectedSessionId ? (
                <div className="py-12 text-center text-xs text-slate-500">
                  {isAr ? "اختر جلسة محاضرة من القائمة للبدء بالتحضير." : "Select a lecture session to take roll-call."}
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3 dark:border-white/10">
                    <div className="text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr ? `كشف تحضير الطلاب (${rosterRows.length})` : `Student Roll-Call Roster (${rosterRows.length})`}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void saveLectureRoster(true)}
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700"
                      >
                        {isAr ? "✅ تحضير الكل (حاضر)" : "✅ Mark All Present"}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void syncLectureFromBiometrics()}
                        className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100"
                      >
                        {isAr ? "🔐 مزامنة من بصمة القاعة" : "🔐 Sync Biometric Hall"}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void syncLectureFromLiveClassroom()}
                        className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-[11px] font-bold text-sky-700 hover:bg-sky-100"
                      >
                        {isAr ? "🎥 مزامنة من الفصل الافتراضي" : "🎥 Sync Live Classroom"}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void saveLectureRoster(false)}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-indigo-700"
                      >
                        {isAr ? "💾 حفظ الاستثناءات" : "💾 Save Roll-Call"}
                      </button>
                    </div>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead className="border-b bg-slate-50 dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-2">{isAr ? "الرقم الأكاديمي" : "Academic ID"}</th>
                          <th className="px-3 py-2">{isAr ? "اسم الطالب" : "Student"}</th>
                          <th className="px-3 py-2">{isAr ? "رقم البصمة" : "Biometric ID"}</th>
                          <th className="px-3 py-2">{isAr ? "حالة الحضور" : "Attendance Status"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/5">
                        {rosterRows.map((st) => {
                          const sid = String(st.student_id);
                          const val = rosterDraft[sid] || "PRESENT";
                          return (
                            <tr key={sid}>
                              <td className="px-3 py-2 font-mono font-bold">{String(st.admission_no || "")}</td>
                              <td className="px-3 py-2 font-semibold">
                                {String(isAr ? st.full_name_ar : st.full_name_en)}
                              </td>
                              <td className="px-3 py-2 font-mono text-[11px] text-slate-500">
                                {String(st.biometric_enroll_id || "—")}
                              </td>
                              <td className="px-3 py-2">
                                <div className="flex flex-wrap gap-1">
                                  {(
                                    [
                                      ["PRESENT", isAr ? "حاضر" : "Present", "bg-emerald-600 text-white"],
                                      ["ABSENT", isAr ? "غائب" : "Absent", "bg-rose-600 text-white"],
                                      ["LATE", isAr ? "متأخر" : "Late", "bg-amber-500 text-white"],
                                      ["EXCUSED_MEDICAL", isAr ? "عذر طبي" : "Excused", "bg-sky-600 text-white"],
                                    ] as const
                                  ).map(([code, lbl, activeCls]) => (
                                    <button
                                      key={code}
                                      type="button"
                                      onClick={() => setRosterDraft((prev) => ({ ...prev, [sid]: code }))}
                                      className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                                        val === code
                                          ? activeCls
                                          : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300"
                                      }`}
                                    >
                                      {lbl}
                                    </button>
                                  ))}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB: K-12 DAILY GATE BIOMETRICS & HOMEROOM ROLL-CALL              */}
      {/* ================================================================ */}
      {!isHigherEd && activeTab === "daily_rollcall" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "التحضير اليومي السريع وبصمة البوابة" : "Daily Gate Biometrics & Homeroom Roll-Call"}
            totalCount={dailyRows.length}
            addLabelAr="تسجيل حضور طالب"
            addLabelEn="Record Attendance"
            onAdd={() => {
              setModalErr(null);
              setAttModal(true);
            }}
            onRefresh={() => void loadDailyAndConduct()}
            bulkModuleKey="attendance"
            onBulkComplete={() => void loadDailyAndConduct()}
            onQuickPdfPack={() =>
              void downloadBulkBinary("/api/v1/documents/batch/print-attendance-sheet", {
                locale,
                body: { section_id: dailySectionId || undefined, attendance_date: dailyDate, output_format: "pdf", locale },
                fallbackFilename: `attendance_${dailyDate}.pdf`,
              })
                .then(({ filename }) => setNotice(isAr ? `تم تحميل الكشف: ${filename}` : `Downloaded: ${filename}`))
                .catch((err) => setError(err instanceof Error ? err.message : "PDF failed"))
            }
            quickPdfLabelAr="كشف اليوم PDF"
            quickPdfLabelEn="Daily Sheet PDF"
            extraActions={
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="date"
                  value={dailyDate}
                  onChange={(e) => setDailyDate(e.target.value)}
                  className="rounded-xl border bg-white px-3 py-1.5 text-xs dark:border-white/10 dark:bg-slate-800"
                />
                <select
                  value={dailySectionId}
                  onChange={(e) => setDailySectionId(e.target.value)}
                  className="rounded-xl border bg-white px-3 py-1.5 text-xs dark:border-white/10 dark:bg-slate-800"
                >
                  <option value="">{isAr ? `كل ${terms.sectionPlural}` : `All ${terms.sectionPlural}`}</option>
                  {sections.map((s) => (
                    <option key={String(s.id)} value={String(s.id)}>
                      {String(isAr ? s.name_ar : s.name_en)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleMarkAllDailyPresent()}
                  className="rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                >
                  {isAr ? "✅ تحضير الجميع (حاضر)" : "✅ Mark All Present"}
                </button>
              </div>
            }
          />

          {dailyRows.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد سجلات حضور مسجلة لهذا اليوم"
              titleEn="No attendance records for this date"
              ctaLabelAr="تحضير الجميع كحاضرين"
              ctaLabelEn="Mark All Present"
              onAdd={() => void handleMarkAllDailyPresent()}
            />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="px-4 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                    <th className="px-4 py-2.5">{isAr ? "التاريخ" : "Date"}</th>
                    <th className="px-4 py-2.5">{isAr ? "المصدر" : "Method"}</th>
                    <th className="px-4 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-4 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {dailyRows.map((r) => (
                    <tr key={String(r.id)}>
                      <td className="px-4 py-2 font-semibold">{String(isAr ? r.full_name_ar : r.full_name_en)}</td>
                      <td className="px-4 py-2 font-mono">{String(r.attendance_date)}</td>
                      <td className="px-4 py-2 font-mono text-[11px]">{String(r.check_in_method || "MANUAL")}</td>
                      <td className="px-4 py-2 font-bold">{String(r.status)}</td>
                      <td className="flex gap-2 px-4 py-2">
                        <button
                          type="button"
                          onClick={() => void cycleDailyStatus(r)}
                          className="rounded border px-2 py-0.5 font-semibold hover:bg-slate-50"
                        >
                          {isAr ? "تبديل الحالة" : "Cycle Status"}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setDeleting({
                              url: `/api/v1/attendance/${String(r.id)}`,
                              label: String(isAr ? r.full_name_ar : r.full_name_en),
                            })
                          }
                          className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB: 30/31-DAY MONTHLY STUDENT PRESENCE MATRIX (BOTH WORKSPACES)  */}
      {/* ================================================================ */}
      {activeTab === "monthly_matrix" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <input
                type="month"
                value={matrixMonth}
                onChange={(e) => setMatrixMonth(e.target.value)}
                className="rounded-xl border px-3 py-2 font-mono font-bold dark:border-white/10 dark:bg-slate-800"
              />
              <select
                value={matrixProgramId}
                onChange={(e) => setMatrixProgramId(e.target.value)}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-800"
              >
                <option value="">{terms.allPrograms}</option>
                {programs.map((p) => (
                  <option key={String(p.id)} value={String(p.id)}>
                    {String(isAr ? p.name_ar : p.name_en)}
                  </option>
                ))}
              </select>
              <select
                value={matrixSectionId}
                onChange={(e) => setMatrixSectionId(e.target.value)}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-800"
              >
                <option value="">{isAr ? `كل ${terms.sectionPlural}` : `All ${terms.sectionPlural}`}</option>
                {sections.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(isAr ? s.name_ar : s.name_en)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void loadMonthlyMatrix()}
                className="rounded-xl border px-3 py-2 font-bold hover:bg-slate-50 dark:border-white/10"
              >
                {isAr ? "تحديث" : "Refresh"}
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5 text-xs">
              {(["xlsx", "csv", "pdf"] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => {
                    const qs = new URLSearchParams({ year_month: matrixMonth, format: fmt, locale });
                    if (matrixProgramId) qs.set("program_grade_id", matrixProgramId);
                    if (matrixSectionId) qs.set("section_id", matrixSectionId);
                    void downloadBulkBinary(
                      `/api/v1/academics/attendance/monthly-matrix/export?${qs.toString()}`,
                      {
                        method: "GET",
                        locale,
                        fallbackFilename: `attendance_matrix_${matrixMonth}.${fmt}`,
                      },
                    )
                      .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                      .catch((err) => setError(err instanceof Error ? err.message : "Export failed"));
                  }}
                  className={`rounded-xl px-3 py-2 font-bold ${
                    fmt === "pdf"
                      ? "bg-rose-600 text-white hover:bg-rose-700"
                      : fmt === "xlsx"
                        ? "bg-emerald-600 text-white hover:bg-emerald-700"
                        : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  {fmt.toUpperCase()}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-[11px]">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="sticky start-0 z-10 bg-slate-50 px-3 py-2.5 dark:bg-slate-800">
                    {isAr ? "الرقم" : "ID"}
                  </th>
                  <th className="px-3 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                  {(matrixData?.days || []).map((d) => (
                    <th key={d} className="px-1.5 py-2.5 text-center font-mono">
                      {String(d).padStart(2, "0")}
                    </th>
                  ))}
                  <th className="px-2 py-2.5 text-center text-emerald-700">{isAr ? "ح" : "P"}</th>
                  <th className="px-2 py-2.5 text-center text-amber-700">{isAr ? "ت" : "L"}</th>
                  <th className="px-2 py-2.5 text-center text-rose-700">{isAr ? "غ" : "A"}</th>
                  <th className="px-2 py-2.5 text-center">%</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {(matrixData?.rows || []).map((r) => {
                  const daily = (r.daily_statuses || {}) as Record<string, string>;
                  return (
                    <tr key={String(r.student_id)} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="sticky start-0 bg-white px-3 py-2 font-mono font-bold dark:bg-slate-900">
                        {String(r.admission_no || "")}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 font-semibold">
                        {String(isAr ? r.full_name_ar : r.full_name_en)}
                      </td>
                      {(matrixData?.days || []).map((d) => {
                        const code = daily[String(d).padStart(2, "0")] || "";
                        const cls =
                          code === "P"
                            ? "bg-emerald-100 text-emerald-800"
                            : code === "L"
                              ? "bg-amber-100 text-amber-800"
                              : code === "A"
                                ? "bg-rose-100 text-rose-800"
                                : code === "E"
                                  ? "bg-sky-100 text-sky-800"
                                  : "text-slate-300";
                        return (
                          <td key={d} className="px-1 py-1.5 text-center">
                            <span className={`inline-block min-w-[20px] rounded px-1 py-0.5 font-mono font-bold ${cls}`}>
                              {code || "·"}
                            </span>
                          </td>
                        );
                      })}
                      <td className="px-2 py-2 text-center font-mono font-bold text-emerald-700">
                        {Number(r.present_count || 0)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono font-bold text-amber-700">
                        {Number(r.late_count || 0)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono font-bold text-rose-700">
                        {Number(r.absent_count || 0)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono font-extrabold">
                        {Number(r.attendance_pct || 0)}%
                      </td>
                    </tr>
                  );
                })}
                {(!matrixData || matrixData.rows.length === 0) && (
                  <tr>
                    <td colSpan={40} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد بيانات حضور لهذا الشهر." : "No student attendance data for this month."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB: UNIVERSITY / INSTITUTE ABSENCE WARNINGS & DEPRIVATION (DN)   */}
      {/* ================================================================ */}
      {isHigherEd && activeTab === "deprivation_dn" && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] font-semibold text-slate-500">{isAr ? "إجمالي التسجيلات" : "Course Enrollments"}</div>
              <div className="mt-1 text-2xl font-black">{dnReport?.summary.total_rows || 0}</div>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 dark:bg-emerald-950/20">
              <div className="text-[11px] font-semibold text-emerald-800">{isAr ? "منتظم (<15%)" : "Good Standing (<15%)"}</div>
              <div className="mt-1 text-2xl font-black text-emerald-700">{dnReport?.summary.good_standing || 0}</div>
            </div>
            <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 dark:bg-amber-950/20">
              <div className="text-[11px] font-semibold text-amber-800">{isAr ? "إنذار أول (15%–24.9%)" : "Warning (15%–24.9%)"}</div>
              <div className="mt-1 text-2xl font-black text-amber-700">{dnReport?.summary.warning_15 || 0}</div>
            </div>
            <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-4 dark:bg-rose-950/20">
              <div className="text-[11px] font-semibold text-rose-800">{isAr ? "محروم من الامتحان DN (≥25%)" : "Deprived DN (≥25%)"}</div>
              <div className="mt-1 text-2xl font-black text-rose-700">{dnReport?.summary.deprived_dn || 0}</div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap gap-2">
              <select
                value={dnCourseFilter}
                onChange={(e) => setDnCourseFilter(e.target.value)}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-800"
              >
                <option value="">{isAr ? "كل المقررات" : "All Courses"}</option>
                {subjects.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(s.code)} — {String(isAr ? s.name_ar : s.name_en)}
                  </option>
                ))}
              </select>
              <select
                value={dnStatusFilter}
                onChange={(e) => setDnStatusFilter(e.target.value)}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-800"
              >
                <option value="">{isAr ? "كل الحالات" : "All Statuses"}</option>
                <option value="DEPRIVED_DN">{isAr ? "محروم من الامتحان (DN)" : "Deprived (DN)"}</option>
                <option value="WARNING_15">{isAr ? "إنذار غياب (15%+)" : "Warning (15%+)"}</option>
                <option value="GOOD_STANDING">{isAr ? "منتظم" : "Good Standing"}</option>
              </select>
              <button
                type="button"
                onClick={() => void loadDeprivation()}
                className="rounded-xl border px-3 py-2 font-bold hover:bg-slate-50"
              >
                {isAr ? "تحديث" : "Refresh"}
              </button>
            </div>
            <div className="flex gap-1.5">
              {(["xlsx", "csv", "pdf"] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => {
                    const qs = new URLSearchParams({ format: fmt, locale });
                    if (dnCourseFilter) qs.set("subject_course_id", dnCourseFilter);
                    if (dnStatusFilter) qs.set("status_filter", dnStatusFilter);
                    void downloadBulkBinary(
                      `/api/v1/academics/lecture-attendance/deprivation-report/export?${qs.toString()}`,
                      {
                        method: "GET",
                        locale,
                        fallbackFilename: `deprivation_dn_report.${fmt}`,
                      },
                    )
                      .then(({ filename }) => setNotice(isAr ? `تم تحميل الكشف: ${filename}` : `Downloaded: ${filename}`))
                      .catch((err) => setError(err instanceof Error ? err.message : "Export failed"));
                  }}
                  className={`rounded-xl px-3 py-2 font-bold ${
                    fmt === "pdf"
                      ? "bg-rose-600 text-white"
                      : fmt === "xlsx"
                        ? "bg-emerald-600 text-white"
                        : "border bg-white text-slate-700"
                  }`}
                >
                  {isAr ? `تصدير ${fmt.toUpperCase()}` : `Export ${fmt.toUpperCase()}`}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto rounded-2xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-xs">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-4 py-2.5">{isAr ? "الرقم الأكاديمي" : "Academic ID"}</th>
                  <th className="px-4 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                  <th className="px-4 py-2.5">{isAr ? "المقرر الدراسي" : "Course"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "المحاضرات" : "Total"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "الغياب" : "Absent"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "بعذر" : "Excused"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "نسبة الغياب %" : "Absence %"}</th>
                  <th className="px-4 py-2.5">{isAr ? "الحالة الأكاديمية" : "DN Status"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {(dnReport?.rows || []).map((r, i) => {
                  const st = String(r.deprivation_status || "GOOD_STANDING");
                  const badgeCls =
                    st === "DEPRIVED_DN"
                      ? "bg-rose-100 text-rose-800 border-rose-200"
                      : st === "WARNING_15"
                        ? "bg-amber-100 text-amber-800 border-amber-200"
                        : "bg-emerald-100 text-emerald-800 border-emerald-200";
                  return (
                    <tr key={`${String(r.student_id)}-${String(r.course_code)}-${i}`}>
                      <td className="px-4 py-2.5 font-mono font-bold">{String(r.admission_no || "")}</td>
                      <td className="px-4 py-2.5 font-semibold">{String(isAr ? r.full_name_ar : r.full_name_en)}</td>
                      <td className="px-4 py-2.5">
                        <span className="font-mono font-bold">{String(r.course_code)}</span> —{" "}
                        {String(isAr ? r.course_name_ar : r.course_name_en)}
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono">{Number(r.total_sessions || 0)}</td>
                      <td className="px-3 py-2.5 text-center font-mono font-bold text-rose-700">
                        {Number(r.absent_sessions || 0)}
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono">{Number(r.excused_sessions || 0)}</td>
                      <td className="px-3 py-2.5 text-center font-mono font-extrabold">
                        {Number(r.absence_percent || 0)}%
                      </td>
                      <td className="px-4 py-2.5">
                        <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${badgeCls}`}>
                          {String(isAr ? r.status_label_ar : r.status_label_en)}
                        </span>
                      </td>
                    </tr>
                  );
                })}
                {(!dnReport || dnReport.rows.length === 0) && (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                      {isAr
                        ? "لا توجد حالات غياب أو حرمان مسجلة بعد. ابدأ بتحضير المحاضرات."
                        : "No course absence or deprivation records yet. Start taking lecture roll-call."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB: K-12 STUDENT CONDUCT & BEHAVIOR LOG (K-12 / KG / GROUP ONLY) */}
      {/* ================================================================ */}
      {!isHigherEd && activeTab === "conduct" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "سجل السلوك والمواظبة المدرسي" : "Student Conduct & Behavior Log"}
            totalCount={behaviorLogs.length}
            addLabelAr="إضافة ملاحظة سلوكية"
            addLabelEn="Add Conduct Note"
            onAdd={() => {
              setModalErr(null);
              setBehModal(true);
            }}
            onRefresh={() => void loadDailyAndConduct()}
          />
          {behaviorLogs.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد ملاحظات سلوكية مسجلة بعد"
              titleEn="No behavior logs recorded yet"
              ctaLabelAr="إضافة ملاحظة سلوكية"
              ctaLabelEn="Add Conduct Note"
              onAdd={() => setBehModal(true)}
            />
          ) : (
            <div className="space-y-2 text-xs">
              {behaviorLogs.map((b) => (
                <div
                  key={String(b.id)}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900"
                >
                  <div>
                    <div className="font-bold">
                      {String(isAr ? b.full_name_ar : b.full_name_en)} —{" "}
                      <span className={String(b.log_type) === "MERIT" ? "text-emerald-700" : "text-rose-700"}>
                        {String(b.log_type)} ({String(b.severity)})
                      </span>
                    </div>
                    <div className="mt-0.5 text-slate-600 dark:text-slate-300">
                      {String(isAr ? b.description_ar || b.description_en : b.description_en)}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setDeleting({
                        url: `/api/v1/behavior/logs/${String(b.id)}`,
                        label: String(b.log_type),
                      })
                    }
                    className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB: BIOMETRIC TERMINALS, WEBHOOK KEYS & USB FILE IMPORTER        */}
      {/* ================================================================ */}
      {activeTab === "biometrics" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={
              isAr
                ? "أجهزة البصمة (ZKTeco / Hikvision / Webhook) واستيراد سجلات USB"
                : "Biometric Terminals (ZKTeco ADMS / Hikvision / Webhook) & USB Importer"
            }
            totalCount={devices.length}
            addLabelAr="تسجيل جهاز بصمة"
            addLabelEn="Register Terminal"
            onAdd={() => {
              setModalErr(null);
              setDevForm({
                device_code: "",
                device_name: "",
                vendor_protocol: "ZKTECO_ADMS",
                location_type: isHigherEd ? "LECTURE_HALL" : "MAIN_GATE",
                serial_number: "",
              });
              setDevModal(true);
            }}
            onRefresh={() => void loadBiometrics()}
          />

          {newDeviceSecret && (
            <div className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-4 text-xs text-amber-950">
              <div className="flex items-center justify-between">
                <span className="font-extrabold">
                  {isAr
                    ? `🔑 مفتاح الربط السري لجهاز (${newDeviceSecret.device_code}) — احفظه الآن (لا يظهر مجدداً):`
                    : `🔑 One-Time Secret Key for (${newDeviceSecret.device_code}) — Save now:`}
                </span>
                <button
                  type="button"
                  onClick={() => setNewDeviceSecret(null)}
                  className="rounded border border-amber-400 px-2 py-0.5 font-bold"
                >
                  {isAr ? "إغلاق" : "Dismiss"}
                </button>
              </div>
              <div className="mt-2 space-y-1 font-mono text-[11px]">
                <div>
                  <strong>X-Device-Key:</strong> <code className="select-all rounded bg-white px-2 py-0.5">{newDeviceSecret.api_key}</code>
                </div>
                <div>
                  <strong>JSON Webhook:</strong> <code className="select-all rounded bg-white px-2 py-0.5">{newDeviceSecret.webhook_url}</code>
                </div>
                <div>
                  <strong>ZKTeco ADMS:</strong> <code className="select-all rounded bg-white px-2 py-0.5">{newDeviceSecret.adms_url}</code>
                </div>
              </div>
            </div>
          )}

          {/* USB / Offline Punch Log File Importer */}
          <form
            onSubmit={handleImportPunchFile}
            className="rounded-2xl border bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
          >
            <div className="text-xs font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? "📥 استيراد سجلات البصمة من فلاش USB أو ملف (ZKTeco attlog.dat / CSV / XLSX)"
                : "📥 Offline USB / File Biometric Log Importer (ZKTeco attlog.dat / CSV / XLSX)"}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
              <select
                value={uploadDeviceId}
                onChange={(e) => setUploadDeviceId(e.target.value)}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-800"
              >
                <option value="">{isAr ? "بدون تحديد جهاز (USB عام)" : "Generic USB Import"}</option>
                {devices.map((d) => (
                  <option key={String(d.id)} value={String(d.id)}>
                    {String(d.device_code)} — {String(d.device_name)}
                  </option>
                ))}
              </select>
              <input
                type="file"
                accept=".dat,.txt,.csv,.xlsx"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="rounded-xl border px-3 py-1.5 text-xs dark:border-white/10"
              />
              <button
                type="submit"
                disabled={busy || !uploadFile}
                className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy ? (isAr ? "جاري الاستيراد والمطابقة..." : "Importing...") : isAr ? "استيراد ومطابقة الحضور" : "Import & Reconcile"}
              </button>
            </div>
          </form>

          {/* Registered Devices Table */}
          <div className="overflow-x-auto rounded-2xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-xs">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-4 py-2.5">{isAr ? "الرمز" : "Code"}</th>
                  <th className="px-4 py-2.5">{isAr ? "اسم الجهاز" : "Terminal Name"}</th>
                  <th className="px-4 py-2.5">{isAr ? "البروتوكول والموقع" : "Protocol & Location"}</th>
                  <th className="px-4 py-2.5">{isAr ? "الرقم التسلسلي" : "Serial No"}</th>
                  <th className="px-4 py-2.5 text-center">{isAr ? "الحركات" : "Punches"}</th>
                  <th className="px-4 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {devices.map((d) => (
                  <tr key={String(d.id)}>
                    <td className="px-4 py-2.5 font-mono font-bold">{String(d.device_code)}</td>
                    <td className="px-4 py-2.5 font-semibold">{String(d.device_name)}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px]">
                      {String(d.vendor_protocol)} · {String(d.location_type)}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px]">{String(d.serial_number || "—")}</td>
                    <td className="px-4 py-2.5 text-center font-mono font-bold">{Number(d.total_punches || 0)}</td>
                    <td className="px-4 py-2.5">
                      <button
                        type="button"
                        onClick={() =>
                          setDeleting({
                            url: `/api/v1/biometrics/devices/${String(d.id)}`,
                            label: String(d.device_name),
                          })
                        }
                        className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </td>
                  </tr>
                ))}
                {devices.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                      {isAr ? "لم يتم تسجيل أجهزة بصمة بعد." : "No biometric terminals registered yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* Live Raw Punches Feed */}
          <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
            <div className="mb-2 font-extrabold">
              {isAr ? `آخر حركات البصمة الخام المستلمة (${punches.length})` : `Recent Raw Biometric Punches (${punches.length})`}
            </div>
            {punches.length === 0 ? (
              <div className="py-4 text-center text-slate-400">
                {isAr ? "لا توجد بصمات مسجلة حتى الآن." : "No raw punches ingested yet."}
              </div>
            ) : (
              <div className="max-h-72 overflow-y-auto">
                <table className="w-full text-start text-[11px]">
                  <thead className="border-b bg-slate-50 dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "الوقت" : "Timestamp"}</th>
                      <th className="px-3 py-2">{isAr ? "رقم البصمة" : "Enroll ID"}</th>
                      <th className="px-3 py-2">{isAr ? "الفئة" : "Type"}</th>
                      <th className="px-3 py-2">{isAr ? "الشخص المطابق" : "Matched Person"}</th>
                      <th className="px-3 py-2">{isAr ? "الاتجاه / التحقق" : "Dir / Verify"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {punches.map((p) => (
                      <tr key={String(p.id)}>
                        <td className="px-3 py-1.5 font-mono">{String(p.punch_timestamp || "").slice(0, 19).replace("T", " ")}</td>
                        <td className="px-3 py-1.5 font-mono font-bold">{String(p.biometric_enroll_id)}</td>
                        <td className="px-3 py-1.5 font-bold">{String(p.person_type)}</td>
                        <td className="px-3 py-1.5">
                          {p.student_name_ar || p.staff_name_ar
                            ? String(
                                isAr
                                  ? p.student_name_ar || p.staff_name_ar
                                  : p.student_name_en || p.staff_name_en,
                              )
                            : isAr
                              ? "غير مرتبط بملف"
                              : "Unmatched"}
                        </td>
                        <td className="px-3 py-1.5 font-mono">
                          {String(p.punch_direction)} · {String(p.verify_mode)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* MODALS                                                            */}
      {/* ================================================================ */}
      <CrudModal
        open={lecModal}
        isAr={isAr}
        title={isAr ? "إنشاء جلسة محاضرة / معمل جديدة" : "New Course Lecture / Lab Session"}
        onClose={() => setLecModal(false)}
        onSubmit={createLectureSession}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            value={lecForm.subject_course_id}
            onChange={(e) => setLecForm({ ...lecForm, subject_course_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر المقرر الدراسي..." : "Select Course..."}</option>
            {subjects.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(s.code)} — {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>
          <select
            value={lecForm.program_grade_id}
            onChange={(e) => setLecForm({ ...lecForm, program_grade_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `اختر ${terms.programSingular}...` : `Select ${terms.programSingular}...`}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>
                {String(isAr ? p.name_ar : p.name_en)}
              </option>
            ))}
          </select>
          <select
            value={lecForm.section_id}
            onChange={(e) => setLecForm({ ...lecForm, section_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `اختر ${terms.sectionSingular}...` : `Select ${terms.sectionSingular}...`}</option>
            {sections.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>
          <input
            required
            type="date"
            value={lecForm.session_date}
            onChange={(e) => setLecForm({ ...lecForm, session_date: e.target.value })}
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <select
            value={lecForm.session_type}
            onChange={(e) =>
              setLecForm({
                ...lecForm,
                session_type: e.target.value as "LECTURE" | "LAB" | "TUTORIAL" | "SEMINAR",
              })
            }
            className="rounded-lg border px-3 py-2"
          >
            <option value="LECTURE">{isAr ? "محاضرة (LECTURE)" : "LECTURE"}</option>
            <option value="LAB">{isAr ? "معمل (LAB)" : "LAB"}</option>
            <option value="TUTORIAL">{isAr ? "تمارين (TUTORIAL)" : "TUTORIAL"}</option>
            <option value="SEMINAR">{isAr ? "حلقة نقاش (SEMINAR)" : "SEMINAR"}</option>
          </select>
          <input
            value={lecForm.topic_title}
            onChange={(e) => setLecForm({ ...lecForm, topic_title: e.target.value })}
            placeholder={isAr ? "عنوان المحاضرة (اختياري)" : "Lecture Topic (optional)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "نسبة الإنذار الأول %" : "Warning Threshold %"}</span>
            <input
              type="number"
              min={1}
              max={99}
              value={lecForm.first_warning_pct}
              onChange={(e) => setLecForm({ ...lecForm, first_warning_pct: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "نسبة الحرمان DN %" : "Deprivation DN %"}</span>
            <input
              type="number"
              min={1}
              max={100}
              value={lecForm.max_absence_deprivation_pct}
              onChange={(e) => setLecForm({ ...lecForm, max_absence_deprivation_pct: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
        </div>
      </CrudModal>

      <CrudModal
        open={devModal}
        isAr={isAr}
        title={isAr ? "تسجيل جهاز بصمة جديد" : "Register Biometric Terminal"}
        onClose={() => setDevModal(false)}
        onSubmit={createBiometricDevice}
        hasUnsavedDraft={devDraft.isDirty || devDraft.hasRestoredDraft}
        busy={busy}
        error={modalErr}
      >
        <DraftStatusBar
          isAr={isAr}
          hasRestoredDraft={devDraft.hasRestoredDraft}
          isDirty={devDraft.isDirty}
          lastSavedAt={devDraft.lastSavedAt}
          onReset={() => devDraft.clearDraft(initialDevForm)}
        />
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            id="bio-device-code"
            name="device_code"
            required
            value={devForm.device_code}
            onChange={(e) => setDevForm({ ...devForm, device_code: e.target.value.toUpperCase() })}
            placeholder="GATE-01"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            id="bio-device-name"
            name="device_name"
            required
            value={devForm.device_name}
            onChange={(e) => setDevForm({ ...devForm, device_name: e.target.value })}
            placeholder={isAr ? "بوابة الطلاب الرئيسية" : "Main Gate Terminal"}
            className="rounded-lg border px-3 py-2"
          />
          <select
            id="bio-device-protocol"
            name="vendor_protocol"
            value={devForm.vendor_protocol}
            onChange={(e) => setDevForm({ ...devForm, vendor_protocol: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="ZKTECO_ADMS">ZKTECO_ADMS</option>
            <option value="HIKVISION_ISAPI">HIKVISION_ISAPI</option>
            <option value="GENERIC_WEBHOOK">GENERIC_WEBHOOK</option>
            <option value="USB_FILE_IMPORT">USB_FILE_IMPORT</option>
          </select>
          <select
            id="bio-device-location"
            name="location_type"
            value={devForm.location_type}
            onChange={(e) => setDevForm({ ...devForm, location_type: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="MAIN_GATE">MAIN_GATE</option>
            <option value="STAFF_TERMINAL">STAFF_TERMINAL</option>
            <option value="LECTURE_HALL">LECTURE_HALL</option>
            <option value="LAB">LAB</option>
            <option value="DORM_GATE">DORM_GATE</option>
          </select>
          <input
            id="bio-device-serial"
            name="serial_number"
            value={devForm.serial_number}
            onChange={(e) => setDevForm({ ...devForm, serial_number: e.target.value.toUpperCase() })}
            placeholder={isAr ? "الرقم التسلسلي للجهاز (ZKTeco SN)" : "Hardware Serial Number (ZKTeco SN)"}
            className="rounded-lg border px-3 py-2 font-mono sm:col-span-2"
          />
        </div>
      </CrudModal>

      {!isHigherEd && (
        <>
          <CrudModal
            open={attModal}
            isAr={isAr}
            title={isAr ? "تسجيل حضور طالب" : "Record Student Attendance"}
            onClose={() => setAttModal(false)}
            onSubmit={saveSingleAttendance}
            busy={busy}
            error={modalErr}
          >
            <div className="space-y-3 text-xs">
              <select
                required
                value={attForm.section_id}
                onChange={(e) => setAttForm({ ...attForm, section_id: e.target.value })}
                className="w-full rounded-lg border px-3 py-2"
              >
                <option value="">{isAr ? `اختر ${terms.sectionSingular}...` : `Select ${terms.sectionSingular}...`}</option>
                {sections.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(isAr ? s.name_ar : s.name_en)}
                  </option>
                ))}
              </select>
              <select
                required
                value={attForm.student_id}
                onChange={(e) => setAttForm({ ...attForm, student_id: e.target.value })}
                className="w-full rounded-lg border px-3 py-2"
              >
                <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
                {students.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(isAr ? s.full_name_ar : s.full_name_en)}
                  </option>
                ))}
              </select>
              <select
                value={attForm.status}
                onChange={(e) => setAttForm({ ...attForm, status: e.target.value })}
                className="w-full rounded-lg border px-3 py-2"
              >
                <option value="PRESENT">PRESENT</option>
                <option value="LATE">LATE</option>
                <option value="ABSENT">ABSENT</option>
                <option value="EXCUSED">EXCUSED</option>
              </select>
            </div>
          </CrudModal>

          <CrudModal
            open={behModal}
            isAr={isAr}
            title={isAr ? "إضافة ملاحظة سلوكية" : "Add Student Conduct Note"}
            onClose={() => setBehModal(false)}
            onSubmit={saveBehaviorLog}
            busy={busy}
            error={modalErr}
          >
            <div className="grid gap-3 text-xs sm:grid-cols-2">
              <select
                required
                value={behForm.student_id}
                onChange={(e) => setBehForm({ ...behForm, student_id: e.target.value })}
                className="rounded-lg border px-3 py-2 sm:col-span-2"
              >
                <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
                {students.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(isAr ? s.full_name_ar : s.full_name_en)}
                  </option>
                ))}
              </select>
              <select
                value={behForm.log_type}
                onChange={(e) => setBehForm({ ...behForm, log_type: e.target.value as "MERIT" | "INFRACTION" })}
                className="rounded-lg border px-3 py-2"
              >
                <option value="MERIT">{isAr ? "تميز / شكر (MERIT)" : "MERIT"}</option>
                <option value="INFRACTION">{isAr ? "مخالفة سلوكية (INFRACTION)" : "INFRACTION"}</option>
              </select>
              <select
                value={behForm.severity}
                onChange={(e) => setBehForm({ ...behForm, severity: e.target.value as "LOW" | "MEDIUM" | "HIGH" })}
                className="rounded-lg border px-3 py-2"
              >
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
              </select>
              <textarea
                required
                rows={2}
                value={behForm.description_ar}
                onChange={(e) => setBehForm({ ...behForm, description_ar: e.target.value, description_en: e.target.value })}
                placeholder={isAr ? "وصف الملاحظة السلوكية..." : "Conduct note description..."}
                className="rounded-lg border px-3 py-2 sm:col-span-2"
              />
            </div>
          </CrudModal>
        </>
      )}

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
