"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

interface TimetableSlot {
  id: string;
  campus_id: string;
  academic_year_id: string;
  section_id: string;
  section_name_en: string;
  section_name_ar: string;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  subject_id: string | null;
  subject_code?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  subject_color_hex?: string | null;
  teacher_id: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  substitute_teacher_id: string | null;
  substitute_teacher_name_en?: string | null;
  substitute_teacher_name_ar?: string | null;
  day_of_week: number;
  start_time: string;
  end_time: string;
  room_code: string | null;
  room_name: string | null;
  slot_type: "LESSON" | "LAB" | "ACTIVITY" | "BREAK" | "EXAM_PREP";
  effective_from: string | null;
  effective_to: string | null;
  notes: string | null;
}

interface ConflictDetail {
  type: string;
  code: string;
  message: string;
  message_ar?: string;
}

interface TimetableViewPayload {
  mode: "section" | "teacher" | "room";
  entity_id: string | null;
  academic_year_id: string | null;
  days: Array<{ day: number; en: string; ar: string }>;
  time_bands: Array<{ period_no: number; start_time: string; end_time: string; key: string }>;
  slots: TimetableSlot[];
  rooms: Array<{ room_code: string; room_name: string }>;
  summary: {
    total_slots: number;
    lessons: number;
    labs: number;
    activities: number;
    breaks: number;
    substituted: number;
  };
}

const DEFAULT_PERIODS = [
  { start_time: "08:00", end_time: "08:45" },
  { start_time: "08:50", end_time: "09:35" },
  { start_time: "09:40", end_time: "10:25" },
  { start_time: "10:25", end_time: "10:50" },
  { start_time: "10:50", end_time: "11:35" },
  { start_time: "11:40", end_time: "12:25" },
];

const SLOT_TYPES = [
  { code: "LESSON", en: "Lesson", ar: "حصة دراسية" },
  { code: "LAB", en: "Lab", ar: "مختبر عملي" },
  { code: "ACTIVITY", en: "Activity", ar: "نشاط" },
  { code: "BREAK", en: "Break", ar: "استراحة" },
  { code: "EXAM_PREP", en: "Exam Prep", ar: "مراجعة اختبارات" },
] as const;

export default function TimetableStudioPanel({
  campusId,
  yearId,
}: {
  campusId?: string;
  yearId?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [mode, setMode] = useState<"section" | "teacher" | "room">("section");
  const [entityId, setEntityId] = useState<string>("");
  const [view, setView] = useState<TimetableViewPayload | null>(null);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [campuses, setCampuses] = useState<Array<Record<string, unknown>>>([]);
  const [years, setYears] = useState<Array<Record<string, unknown>>>([]);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  // Add/Edit Slot Modal + Live Conflict Warning
  const [slotModalOpen, setSlotModalOpen] = useState(false);
  const [editingSlot, setEditingSlot] = useState<TimetableSlot | null>(null);
  const [liveConflicts, setLiveConflicts] = useState<ConflictDetail[]>([]);
  const [slotForm, setSlotForm] = useState({
    section_id: "",
    subject_id: "",
    teacher_id: "",
    substitute_teacher_id: "",
    day_of_week: 0,
    start_time: "08:00",
    end_time: "08:45",
    room_code: "R-101",
    room_name: "Room 101",
    slot_type: "LESSON" as TimetableSlot["slot_type"],
    effective_from: "",
    effective_to: "",
    notes: "",
  });

  // Bulk Copy Modal
  const [copyModalOpen, setCopyModalOpen] = useState(false);
  const [copyForm, setCopyForm] = useState({
    source_section_id: "",
    target_section_ids: [] as string[],
    clear_room_on_copy: true,
    skip_conflicts: true,
  });

  const [deleting, setDeleting] = useState<TimetableSlot | null>(null);

  const loadLookups = useCallback(async () => {
    const [sec, sub, st, camp, yr] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/years", { locale }).catch(() => []),
    ]);
    const secList = Array.isArray(sec) ? sec : [];
    setSections(secList);
    setSubjects(Array.isArray(sub) ? sub : []);
    setStaff(Array.isArray(st) ? st : []);
    setCampuses(Array.isArray(camp) ? camp : []);
    setYears(Array.isArray(yr) ? yr : []);
    if (mode === "section" && !entityId && secList[0]?.id) {
      setEntityId(String(secList[0].id));
    }
  }, [locale, mode, entityId]);

  const loadGrid = useCallback(async () => {
    setError(null);
    const params = new URLSearchParams({ mode });
    if (entityId) params.set("entity_id", entityId);
    if (campusId) params.set("campus_id", campusId);
    if (yearId) params.set("academic_year_id", yearId);
    try {
      const data = await clientApiFetch<TimetableViewPayload>(
        `/api/v1/academics/timetable/view?${params.toString()}`,
        { locale },
      );
      setView(data);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load timetable view.");
    }
  }, [mode, entityId, campusId, yearId, locale]);

  useEffect(() => {
    loadLookups();
  }, [loadLookups]);

  useEffect(() => {
    loadGrid();
  }, [loadGrid]);

  const effectiveCampusId = campusId || String(campuses[0]?.id || "");
  const effectiveYearId = yearId || view?.academic_year_id || String((years.find((y) => y.is_current) || years[0])?.id || "");

  // Real-time live conflict check whenever slot form changes while modal is open
  useEffect(() => {
    if (!slotModalOpen || !effectiveCampusId || !effectiveYearId || !slotForm.section_id) {
      setLiveConflicts([]);
      return;
    }
    const timer = window.setTimeout(() => {
      clientApiFetch<{ has_conflicts: boolean; conflicts: ConflictDetail[] }>(
        "/api/v1/academics/timetable/check-conflicts",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            academic_year_id: effectiveYearId,
            section_id: slotForm.section_id,
            teacher_id: slotForm.slot_type === "BREAK" ? null : slotForm.teacher_id || null,
            substitute_teacher_id: slotForm.substitute_teacher_id || null,
            day_of_week: Number(slotForm.day_of_week),
            start_time: slotForm.start_time,
            end_time: slotForm.end_time,
            room_code: slotForm.room_code.trim() || null,
            effective_from: slotForm.effective_from || null,
            effective_to: slotForm.effective_to || null,
            exclude_slot_id: editingSlot?.id || null,
          }),
        },
      )
        .then((res) => setLiveConflicts(Array.isArray(res.conflicts) ? res.conflicts : []))
        .catch(() => setLiveConflicts([]));
    }, 220);
    return () => window.clearTimeout(timer);
  }, [slotModalOpen, slotForm, editingSlot, effectiveCampusId, effectiveYearId, locale]);

  const timeBands = useMemo(() => {
    const existing = view?.time_bands || [];
    const mergedMap = new Map<string, { start_time: string; end_time: string; key: string }>();
    for (const p of DEFAULT_PERIODS) {
      mergedMap.set(`${p.start_time}-${p.end_time}`, { ...p, key: `${p.start_time}-${p.end_time}` });
    }
    for (const b of existing) {
      mergedMap.set(b.key, { start_time: b.start_time, end_time: b.end_time, key: b.key });
    }
    return Array.from(mergedMap.values())
      .sort((a, b) => a.start_time.localeCompare(b.start_time))
      .map((b, idx) => ({ ...b, period_no: idx + 1 }));
  }, [view]);

  const visibleDays = useMemo(() => {
    const allDays = view?.days || [
      { day: 0, en: "Sunday", ar: "الأحد" },
      { day: 1, en: "Monday", ar: "الإثنين" },
      { day: 2, en: "Tuesday", ar: "الثلاثاء" },
      { day: 3, en: "Wednesday", ar: "الأربعاء" },
      { day: 4, en: "Thursday", ar: "الخميس" },
      { day: 5, en: "Friday", ar: "الجمعة" },
      { day: 6, en: "Saturday", ar: "السبت" },
    ];
    const extraDays = new Set((view?.slots || []).map((s) => s.day_of_week));
    return allDays.filter((d) => d.day <= 4 || extraDays.has(d.day));
  }, [view]);

  const slotsByCell = useMemo(() => {
    const map: Record<string, TimetableSlot[]> = {};
    for (const s of view?.slots || []) {
      const k = `${s.day_of_week}|${s.start_time.slice(0, 5)}-${s.end_time.slice(0, 5)}`;
      map[k] = [...(map[k] || []), s];
    }
    return map;
  }, [view]);

  function openAddAtCell(dayOfWeek: number, startTime: string, endTime: string) {
    setEditingSlot(null);
    setModalErr(null);
    setLiveConflicts([]);
    setSlotForm({
      section_id: mode === "section" && entityId ? entityId : String(sections[0]?.id || ""),
      subject_id: String(subjects[0]?.id || ""),
      teacher_id: mode === "teacher" && entityId ? entityId : String(staff[0]?.user_id || staff[0]?.id || ""),
      substitute_teacher_id: "",
      day_of_week: dayOfWeek,
      start_time: startTime,
      end_time: endTime,
      room_code: mode === "room" && entityId ? entityId : "R-101",
      room_name: mode === "room" && entityId ? entityId : "Room 101",
      slot_type: "LESSON",
      effective_from: "",
      effective_to: "",
      notes: "",
    });
    setSlotModalOpen(true);
  }

  function openEditSlot(sl: TimetableSlot) {
    setEditingSlot(sl);
    setModalErr(null);
    setLiveConflicts([]);
    setSlotForm({
      section_id: sl.section_id,
      subject_id: sl.subject_id || "",
      teacher_id: sl.teacher_id || "",
      substitute_teacher_id: sl.substitute_teacher_id || "",
      day_of_week: sl.day_of_week,
      start_time: sl.start_time.slice(0, 5),
      end_time: sl.end_time.slice(0, 5),
      room_code: sl.room_code || "",
      room_name: sl.room_name || sl.room_code || "",
      slot_type: sl.slot_type || "LESSON",
      effective_from: sl.effective_from || "",
      effective_to: sl.effective_to || "",
      notes: sl.notes || "",
    });
    setSlotModalOpen(true);
  }

  async function handleSaveSlot() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingSlot) {
        await clientApiFetch(`/api/v1/academics/timetable/slots/${editingSlot.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            section_id: slotForm.section_id,
            subject_id: slotForm.slot_type === "BREAK" ? null : slotForm.subject_id || null,
            teacher_id: slotForm.slot_type === "BREAK" ? null : slotForm.teacher_id || null,
            substitute_teacher_id: slotForm.substitute_teacher_id || null,
            clear_substitute: !slotForm.substitute_teacher_id,
            day_of_week: Number(slotForm.day_of_week),
            start_time: slotForm.start_time,
            end_time: slotForm.end_time,
            room_code: slotForm.room_code.trim() || null,
            room_name: slotForm.room_name.trim() || slotForm.room_code.trim() || null,
            slot_type: slotForm.slot_type,
            effective_from: slotForm.effective_from || null,
            effective_to: slotForm.effective_to || null,
            notes: slotForm.notes.trim() || null,
          }),
        });
        setNotice(isAr ? "تم تحديث الحصة في الجدول." : "Timetable slot updated.");
      } else {
        await clientApiFetch("/api/v1/academics/timetable/slots", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            academic_year_id: effectiveYearId,
            section_id: slotForm.section_id,
            subject_id: slotForm.slot_type === "BREAK" ? null : slotForm.subject_id || null,
            teacher_id: slotForm.slot_type === "BREAK" ? null : slotForm.teacher_id || null,
            substitute_teacher_id: slotForm.substitute_teacher_id || null,
            day_of_week: Number(slotForm.day_of_week),
            start_time: slotForm.start_time,
            end_time: slotForm.end_time,
            room_code: slotForm.room_code.trim() || null,
            room_name: slotForm.room_name.trim() || slotForm.room_code.trim() || null,
            slot_type: slotForm.slot_type,
            effective_from: slotForm.effective_from || null,
            effective_to: slotForm.effective_to || null,
            notes: slotForm.notes.trim() || null,
          }),
        });
        setNotice(isAr ? "تمت إضافة الحصة بنجاح دون أي تعارض." : "Timetable slot created conflict-free.");
      }
      setSlotModalOpen(false);
      await loadGrid();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save slot.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBulkCopy() {
    if (!copyForm.source_section_id || copyForm.target_section_ids.length === 0) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ copied_count: number; skipped_count: number }>(
        "/api/v1/academics/timetable/bulk-copy",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            academic_year_id: effectiveYearId || null,
            ...copyForm,
          }),
        },
      );
      setCopyModalOpen(false);
      setNotice(
        isAr
          ? `تم نسخ ${res.copied_count} حصة بنجاح (تخطي ${res.skipped_count} تعارض).`
          : `Copied ${res.copied_count} slot(s) (${res.skipped_count} conflicts skipped).`,
      );
      await loadGrid();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Bulk copy failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePrintPdf() {
    setError(null);
    const params = new URLSearchParams({ mode, lang: locale });
    if (entityId) params.set("entity_id", entityId);
    if (campusId) params.set("campus_id", campusId);
    if (yearId) params.set("academic_year_id", yearId);
    try {
      await downloadBulkBinary(`/api/v1/academics/timetable/export-pdf?${params.toString()}`, {
        method: "GET",
        locale,
        fallbackFilename: `timetable_${mode}_${locale}.pdf`,
        openInTab: true,
      });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to export timetable PDF.");
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/academics/timetable/slots/${deleting.id}`, {
        method: "DELETE",
        locale,
      });
      setDeleting(null);
      setSlotModalOpen(false);
      setNotice(isAr ? "تم حذف الحصة من الجدول." : "Slot deleted.");
      await loadGrid();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete slot.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* Control Bar: Mode Switcher (Section / Teacher / Room), Selector, Bulk Copy & Branded PDF */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {isAr ? "استوديو الجدول الدراسي التفاعلي ومحرك كشف التعارضات" : "Interactive Weekly Timetable & Conflict Engine"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {isAr
              ? "اضغط على أي خلية فارغة لإضافة حصة، أو على حصة قائمة للتعديل وتعيين معلم احتياط مع تنبيه فوري للتعارض."
              : "Click any empty cell to schedule a slot, or click an existing slot to edit, assign a substitute, or delete."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {/* Mode Switcher */}
          <div className="flex overflow-hidden rounded-xl border border-slate-200 dark:border-white/10">
            {(
              [
                ["section", "Section", "حسب الشعبة"],
                ["teacher", "Teacher", "حسب المعلم"],
                ["room", "Room", "حسب القاعة"],
              ] as const
            ).map(([m, en, ar]) => (
              <button
                key={m}
                type="button"
                onClick={() => {
                  setMode(m);
                  if (m === "section") setEntityId(String(sections[0]?.id || ""));
                  else if (m === "teacher") setEntityId(String(staff[0]?.user_id || staff[0]?.id || ""));
                  else setEntityId(view?.rooms[0]?.room_code || "");
                }}
                className={`px-3 py-2 font-bold ${
                  mode === m ? "bg-indigo-600 text-white" : "bg-white text-slate-600 dark:bg-slate-900 dark:text-slate-300"
                }`}
              >
                {isAr ? ar : en}
              </button>
            ))}
          </div>

          {/* Entity Selector */}
          {mode === "section" && (
            <select
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 font-semibold dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.allSections}</option>
              {sections.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(s.program_name_en || "")} — {String(isAr ? s.name_ar : s.name_en)}
                </option>
              ))}
            </select>
          )}
          {mode === "teacher" && (
            <select
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 font-semibold dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.allInstructors}</option>
              {staff.map((st) => (
                <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                  {String(isAr ? st.full_name_ar : st.full_name_en)}
                </option>
              ))}
            </select>
          )}
          {mode === "room" && (
            <select
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 font-mono font-semibold dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "جميع القاعات" : "All Rooms"}</option>
              {(view?.rooms || []).map((r) => (
                <option key={r.room_code} value={r.room_code}>
                  {r.room_code} {r.room_name && r.room_name !== r.room_code ? `— ${r.room_name}` : ""}
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            onClick={() => {
              setModalErr(null);
              setCopyForm({
                source_section_id: mode === "section" && entityId ? entityId : String(sections[0]?.id || ""),
                target_section_ids: [],
                clear_room_on_copy: true,
                skip_conflicts: true,
              });
              setCopyModalOpen(true);
            }}
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-bold text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
          >
            📋 {isAr ? "نسخ جماعي" : "Bulk Copy"}
          </button>

          <button
            type="button"
            onClick={handlePrintPdf}
            className="rounded-xl bg-emerald-600 px-3.5 py-2 font-bold text-white shadow-sm hover:bg-emerald-500"
          >
            🖨️ {isAr ? "طباعة الجدول PDF" : "Print Branded PDF"}
          </button>
        </div>
      </div>

      {/* Summary KPI Pills */}
      {view && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5 text-xs">
          <div className="rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <div className="text-slate-400">{isAr ? "إجمالي الحصص" : "Total Slots"}</div>
            <div className="mt-0.5 font-mono text-lg font-extrabold">{view.summary.total_slots}</div>
          </div>
          <div className="rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <div className="text-slate-400">{isAr ? "الدروس" : "Lessons"}</div>
            <div className="mt-0.5 font-mono text-lg font-extrabold text-indigo-600">{view.summary.lessons}</div>
          </div>
          <div className="rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <div className="text-slate-400">{isAr ? "المختبرات" : "Labs"}</div>
            <div className="mt-0.5 font-mono text-lg font-extrabold text-teal-600">{view.summary.labs}</div>
          </div>
          <div className="rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <div className="text-slate-400">{isAr ? "الأنشطة والاستراحات" : "Activities & Breaks"}</div>
            <div className="mt-0.5 font-mono text-lg font-extrabold text-sky-600">
              {view.summary.activities + view.summary.breaks}
            </div>
          </div>
          <div className="rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <div className="text-slate-400">
              {terms.type === "COLLEGE_UNIVERSITY"
                ? isAr
                  ? "محاضرات بديلة"
                  : "Substituted"
                : terms.type === "TRAINING_INSTITUTE"
                  ? isAr
                    ? "جلسات بديلة"
                    : "Substituted"
                  : isAr
                    ? "حصص الاحتياط"
                    : "Substituted"}
            </div>
            <div className="mt-0.5 font-mono text-lg font-extrabold text-amber-600">{view.summary.substituted}</div>
          </div>
        </div>
      )}

      {/* Visual Day x Period Grid */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
        <table className="w-full min-w-[820px] border-collapse text-xs">
          <thead>
            <tr className="border-b bg-slate-50 dark:border-white/10 dark:bg-slate-800/80">
              <th className="w-28 border-e px-3 py-3 text-start font-extrabold text-slate-700 dark:border-white/10 dark:text-slate-200">
                {isAr ? "اليوم / الحصة" : "Day / Period"}
              </th>
              {timeBands.map((b) => (
                <th key={b.key} className="border-e px-2 py-2.5 text-center dark:border-white/10">
                  <div className="font-extrabold text-slate-800 dark:text-white">
                    {isAr ? `الحصة ${b.period_no}` : `Period ${b.period_no}`}
                  </div>
                  <div className="font-mono text-[10px] font-semibold text-slate-400">
                    {b.start_time}–{b.end_time}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y dark:divide-white/10">
            {visibleDays.map((d) => (
              <tr key={d.day}>
                <td className="border-e bg-slate-50/70 px-3 py-3 font-extrabold text-slate-800 dark:border-white/10 dark:bg-slate-800/40 dark:text-white">
                  {isAr ? d.ar : d.en}
                </td>
                {timeBands.map((b) => {
                  const cellSlots = slotsByCell[`${d.day}|${b.key}`] || [];
                  return (
                    <td
                      key={b.key}
                      className="h-24 w-40 border-e p-1.5 align-top dark:border-white/10"
                    >
                      {cellSlots.length === 0 ? (
                        <button
                          type="button"
                          onClick={() => openAddAtCell(d.day, b.start_time, b.end_time)}
                          className="flex h-full min-h-[76px] w-full items-center justify-center rounded-xl border border-dashed border-slate-200 text-[11px] font-semibold text-slate-400 transition hover:border-indigo-400 hover:bg-indigo-50/50 hover:text-indigo-600 dark:border-white/10 dark:hover:bg-indigo-500/10"
                        >
                          + {isAr ? "إضافة" : "Add"}
                        </button>
                      ) : (
                        <div className="space-y-1.5">
                          {cellSlots.map((sl) => {
                            const accent = sl.slot_type === "BREAK" ? "#94A3B8" : sl.subject_color_hex || "#4F46E5";
                            return (
                              <button
                                key={sl.id}
                                type="button"
                                onClick={() => openEditSlot(sl)}
                                style={{ borderInlineStartColor: accent }}
                                className="block w-full rounded-xl border border-slate-200 border-s-4 bg-slate-50/90 p-2 text-start shadow-xs transition hover:bg-indigo-50/60 dark:border-white/10 dark:bg-slate-800/80 dark:hover:bg-slate-800"
                              >
                                <div className="flex items-center justify-between gap-1">
                                  <span className="truncate font-extrabold text-slate-900 dark:text-white">
                                    {sl.slot_type === "BREAK"
                                      ? isAr
                                        ? "استراحة"
                                        : "Break"
                                      : isAr
                                        ? sl.subject_name_ar || sl.subject_code
                                        : sl.subject_name_en || sl.subject_code}
                                  </span>
                                  {sl.slot_type !== "LESSON" && (
                                    <span className="rounded bg-slate-200 px-1 text-[9px] font-bold text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                                      {sl.slot_type}
                                    </span>
                                  )}
                                </div>
                                {sl.slot_type !== "BREAK" && (
                                  <div className="mt-0.5 truncate text-[10px] text-slate-500 dark:text-slate-400">
                                    {mode === "teacher"
                                      ? isAr
                                        ? sl.section_name_ar
                                        : sl.section_name_en
                                      : isAr
                                        ? sl.teacher_name_ar
                                        : sl.teacher_name_en}
                                  </div>
                                )}
                                <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-[10px]">
                                  {sl.room_code && (
                                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono font-semibold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                                      {sl.room_code}
                                    </span>
                                  )}
                                  {sl.substitute_teacher_id && (
                                    <span className="rounded bg-amber-100 px-1.5 py-0.5 font-bold text-amber-800">
                                      {isAr ? "احتياط: " : "Sub: "}
                                      {isAr ? sl.substitute_teacher_name_ar : sl.substitute_teacher_name_en}
                                    </span>
                                  )}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Add / Edit Timetable Slot Modal with Live Conflict Detection Badge */}
      <CrudModal
        open={slotModalOpen}
        isAr={isAr}
        title={
          editingSlot
            ? isAr
              ? "تعديل الحصة / تعيين معلم احتياط"
              : "Edit Slot / Assign Substitute"
            : isAr
              ? "إضافة حصة إلى الجدول الدراسي"
              : "Schedule Timetable Slot"
        }
        onClose={() => setSlotModalOpen(false)}
        onSubmit={handleSaveSlot}
        busy={busy}
        error={modalErr}
      >
        {/* Live Conflict Warning Banner */}
        {liveConflicts.length > 0 && (
          <div className="mb-3 rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
            <div className="font-extrabold">
              ⚠️ {isAr ? `تم اكتشاف ${liveConflicts.length} تعارض مباشر:` : `${liveConflicts.length} Live Conflict(s) Detected:`}
            </div>
            <ul className="mt-1 list-disc space-y-0.5 ps-4">
              {liveConflicts.map((c, idx) => (
                <li key={idx}>
                  <span className="font-mono font-bold">[{c.type}]</span>{" "}
                  {isAr ? c.message_ar || c.message : c.message}
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={slotForm.slot_type}
            onChange={(e) => setSlotForm({ ...slotForm, slot_type: e.target.value as TimetableSlot["slot_type"] })}
            className="rounded-lg border px-3 py-2 font-semibold"
          >
            {SLOT_TYPES.map((st) => (
              <option key={st.code} value={st.code}>
                {isAr ? st.ar : st.en}
              </option>
            ))}
          </select>

          <select
            required
            value={slotForm.section_id}
            onChange={(e) => setSlotForm({ ...slotForm, section_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `اختر ${terms.sectionSingular}...` : `Select ${terms.sectionSingular}...`}</option>
            {sections.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>

          {slotForm.slot_type !== "BREAK" && (
            <>
              <select
                required
                value={slotForm.subject_id}
                onChange={(e) => setSlotForm({ ...slotForm, subject_id: e.target.value })}
                className="rounded-lg border px-3 py-2"
              >
                <option value="">{isAr ? `اختر ${terms.subjectSingular}...` : `Select ${terms.subjectSingular}...`}</option>
                {subjects.map((s) => (
                  <option key={String(s.id)} value={String(s.id)}>
                    {String(s.code)} — {String(isAr ? s.name_ar : s.name_en)}
                  </option>
                ))}
              </select>

              <select
                required
                value={slotForm.teacher_id}
                onChange={(e) => setSlotForm({ ...slotForm, teacher_id: e.target.value })}
                className="rounded-lg border px-3 py-2"
              >
                <option value="">{isAr ? `اختر ${terms.instructorSingular} الأساسي...` : `Select Primary ${terms.instructorSingular}...`}</option>
                {staff.map((st) => (
                  <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                    {String(isAr ? st.full_name_ar : st.full_name_en)}
                  </option>
                ))}
              </select>

              <select
                value={slotForm.substitute_teacher_id}
                onChange={(e) => setSlotForm({ ...slotForm, substitute_teacher_id: e.target.value })}
                className="rounded-lg border border-amber-300 bg-amber-50/40 px-3 py-2 sm:col-span-2"
              >
                <option value="">{isAr ? `بدون ${terms.instructorSingular} احتياط` : `No Substitute ${terms.instructorSingular}`}</option>
                {staff.map((st) => (
                  <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                    {isAr ? "احتياط: " : "Sub: "}
                    {String(isAr ? st.full_name_ar : st.full_name_en)}
                  </option>
                ))}
              </select>
            </>
          )}

          <select
            value={slotForm.day_of_week}
            onChange={(e) => setSlotForm({ ...slotForm, day_of_week: Number(e.target.value) })}
            className="rounded-lg border px-3 py-2"
          >
            {(view?.days || []).map((d) => (
              <option key={d.day} value={d.day}>
                {isAr ? d.ar : d.en}
              </option>
            ))}
          </select>

          <input
            value={slotForm.room_code}
            onChange={(e) => setSlotForm({ ...slotForm, room_code: e.target.value.toUpperCase() })}
            placeholder={isAr ? "رمز القاعة (R-101 / LAB-1)" : "Room Code (R-101 / LAB-1)"}
            className="rounded-lg border px-3 py-2 font-mono"
          />

          <input
            required
            type="time"
            value={slotForm.start_time}
            onChange={(e) => setSlotForm({ ...slotForm, start_time: e.target.value })}
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            type="time"
            value={slotForm.end_time}
            onChange={(e) => setSlotForm({ ...slotForm, end_time: e.target.value })}
            className="rounded-lg border px-3 py-2"
          />

          <input
            type="date"
            value={slotForm.effective_from}
            onChange={(e) => setSlotForm({ ...slotForm, effective_from: e.target.value })}
            className="rounded-lg border px-3 py-2"
            title={isAr ? "ساري من تاريخ" : "Effective From"}
          />
          <input
            type="date"
            value={slotForm.effective_to}
            onChange={(e) => setSlotForm({ ...slotForm, effective_to: e.target.value })}
            className="rounded-lg border px-3 py-2"
            title={isAr ? "ساري حتى تاريخ" : "Effective To"}
          />

          {editingSlot && (
            <div className="sm:col-span-2 flex justify-end pt-1">
              <button
                type="button"
                onClick={() => setDeleting(editingSlot)}
                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 hover:bg-rose-100"
              >
                🗑️ {isAr ? "حذف هذه الحصة" : "Delete This Slot"}
              </button>
            </div>
          )}
        </div>
      </CrudModal>

      {/* Bulk Copy Modal */}
      <CrudModal
        open={copyModalOpen}
        isAr={isAr}
        title={isAr ? `نسخ الجدول الدراسي بين ${terms.sectionPlural}` : `Bulk-Copy Timetable Across ${terms.sectionPlural}`}
        onClose={() => setCopyModalOpen(false)}
        onSubmit={handleBulkCopy}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="block font-bold">{isAr ? "الشعبة المصدر" : "Source Section"}</label>
            <select
              required
              value={copyForm.source_section_id}
              onChange={(e) => setCopyForm({ ...copyForm, source_section_id: e.target.value })}
              className="mt-1 w-full rounded-lg border px-3 py-2"
            >
              {sections.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(isAr ? s.name_ar : s.name_en)}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block font-bold">{isAr ? "الشعب المستهدفة" : "Target Sections"}</label>
            <div className="mt-1 max-h-40 space-y-1 overflow-y-auto rounded-lg border p-2">
              {sections
                .filter((s) => String(s.id) !== copyForm.source_section_id)
                .map((s) => {
                  const sid = String(s.id);
                  const checked = copyForm.target_section_ids.includes(sid);
                  return (
                    <label key={sid} className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) =>
                          setCopyForm((f) => ({
                            ...f,
                            target_section_ids: e.target.checked
                              ? [...f.target_section_ids, sid]
                              : f.target_section_ids.filter((x) => x !== sid),
                          }))
                        }
                      />
                      <span>{String(isAr ? s.name_ar : s.name_en)}</span>
                    </label>
                  );
                })}
            </div>
          </div>
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={copyForm.clear_room_on_copy}
              onChange={(e) => setCopyForm({ ...copyForm, clear_room_on_copy: e.target.checked })}
            />
            <span>{isAr ? "تفريغ رمز القاعة عند النسخ لتجنب تعارض القاعات" : "Clear room codes on copy to avoid room conflicts"}</span>
          </label>
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={copyForm.skip_conflicts}
              onChange={(e) => setCopyForm({ ...copyForm, skip_conflicts: e.target.checked })}
            />
            <span>{isAr ? "تخطي الحصص المتعارضة تلقائياً وإكمال النسخ" : "Skip conflicting slots automatically"}</span>
          </label>
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting ? `${deleting.start_time.slice(0, 5)}–${deleting.end_time.slice(0, 5)}` : ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
