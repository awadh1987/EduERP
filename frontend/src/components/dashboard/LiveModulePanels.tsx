"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface GenericModuleProps {
  campusId?: string;
  yearId?: string;
  onApprovalsChanged?: () => void;
}

function Banner({ notice, error }: { notice: string | null; error: string | null }) {
  return (
    <>
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}
    </>
  );
}

function EmptyBox({ text }: { text: string }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/15 dark:bg-slate-900">
      {text}
    </div>
  );
}

// ------------------------------------------------------------------
// 1. Live Students Panel (GET / POST / DELETE /api/v1/sis/students)
// ------------------------------------------------------------------
export function LiveStudentsPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [form, setForm] = useState({
    full_name_en: "",
    full_name_ar: "",
    date_of_birth: "2014-05-01",
    gender: "MALE" as "MALE" | "FEMALE",
    national_id: "",
  });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      if (q.trim()) qs.set("q", q.trim());
      const res = await clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>(
        `/api/v1/sis/students${qs.toString() ? `?${qs.toString()}` : ""}`,
        { locale },
      );
      setRows(Array.isArray(res) ? res : res.items || []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load students.");
    } finally {
      setLoading(false);
    }
  }, [campusId, q, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/sis/students", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          full_name_en: form.full_name_en.trim(),
          full_name_ar: form.full_name_ar.trim(),
          date_of_birth: form.date_of_birth,
          gender: form.gender,
          national_id: form.national_id.trim() || undefined,
        }),
      });
      setForm({ full_name_en: "", full_name_ar: "", date_of_birth: "2014-05-01", gender: "MALE", national_id: "" });
      setNotice(isAr ? "تم إضافة الطالب وحفظه في قاعدة البيانات." : "Student created and persisted to PostgreSQL.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create student.");
    }
  }

  async function handleWithdraw(id: string) {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/sis/students/${id}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم تحديث حالة الطالب إلى منسحب." : "Student marked as withdrawn.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to withdraw student.");
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreate} className="grid gap-3 rounded-xl border bg-white p-4 text-xs sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
        <input required value={form.full_name_en} onChange={(e) => setForm({ ...form, full_name_en: e.target.value })} placeholder="Student Name (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={form.full_name_ar} onChange={(e) => setForm({ ...form, full_name_ar: e.target.value })} placeholder="اسم الطالب (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <input required type="date" value={form.date_of_birth} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <select value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value as "MALE" | "FEMALE" })} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
          <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
          <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
        </select>
        <input value={form.national_id} onChange={(e) => setForm({ ...form, national_id: e.target.value })} placeholder="National ID" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white hover:opacity-90">
          {isAr ? "+ إضافة طالب" : "+ Add Student"}
        </button>
      </form>

      <div className="flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={isAr ? "بحث بالاسم أو الرقم الأكاديمي..." : "Search by name or admission no..."} className="w-72 rounded-lg border bg-white px-3 py-1.5 text-xs dark:bg-slate-900" />
        <button type="button" onClick={load} className="rounded-lg border bg-white px-3 py-1.5 text-xs font-semibold dark:bg-slate-900">{isAr ? "تحديث" : "Refresh"}</button>
      </div>

      {loading ? (
        <div className="text-xs text-slate-500">{isAr ? "جاري التحميل..." : "Loading..."}</div>
      ) : rows.length === 0 ? (
        <EmptyBox text={isAr ? "لا يوجد طلاب مسجلون بعد. أضف أول طالب من النموذج أعلاه." : "No students enrolled yet. Add your first student above."} />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800">
              <tr>
                <th className="px-4 py-3">{isAr ? "الرقم الأكاديمي" : "Admission No"}</th>
                <th className="px-4 py-3">{isAr ? "الاسم" : "Student Name"}</th>
                <th className="px-4 py-3">{isAr ? "الجنس" : "Gender"}</th>
                <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {rows.map((s) => (
                <tr key={String(s.id)}>
                  <td className="px-4 py-2.5 font-mono font-bold">{String(s.admission_no || "")}</td>
                  <td className="px-4 py-2.5">
                    <div className="font-semibold">{String(isAr ? s.full_name_ar : s.full_name_en)}</div>
                    <div className="text-[11px] text-slate-500">{String(isAr ? s.full_name_en : s.full_name_ar)}</div>
                  </td>
                  <td className="px-4 py-2.5">{String(s.gender || "")}</td>
                  <td className="px-4 py-2.5 font-semibold">{String(s.status || "ACTIVE")}</td>
                  <td className="px-4 py-2.5 flex gap-2">
                    <a
                      href={`/api/v1/sis/students/${String(s.id)}/id-card-pdf?locale=${locale}`}
                      target="_blank"
                      rel="noreferrer"
                      className="text-indigo-600 hover:underline"
                    >
                      {isAr ? "بطاقة الطالب" : "ID Card"}
                    </a>
                    {String(s.status) !== "WITHDRAWN" && (
                      <button type="button" onClick={() => handleWithdraw(String(s.id))} className="text-rose-600 hover:underline">
                        {isAr ? "سحب ملف" : "Withdraw"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// 2. Live Academic Grades, Sections & Subjects Panel
// ------------------------------------------------------------------
export function LiveAcademicGradesPanel({ campusId, yearId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [progCode, setProgCode] = useState("");
  const [progEn, setProgEn] = useState("");
  const [progAr, setProgAr] = useState("");
  const [secProgId, setSecProgId] = useState("");
  const [secNameEn, setSecNameEn] = useState("");
  const [secNameAr, setSecNameAr] = useState("");
  const [secGender, setSecGender] = useState<"MIXED" | "BOYS" | "GIRLS">("MIXED");

  const load = useCallback(async () => {
    setError(null);
    try {
      const [p, s, sub] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
      ]);
      const pList = Array.isArray(p) ? p : [];
      setPrograms(pList);
      if (pList[0]?.id && !secProgId) setSecProgId(String(pList[0].id));
      setSections(Array.isArray(s) ? s : []);
      setSubjects(Array.isArray(sub) ? sub : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load academic structure.");
    }
  }, [locale, secProgId]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreateProgram(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/academics/programs", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          code: progCode.trim().toUpperCase(),
          name_en: progEn.trim(),
          name_ar: progAr.trim(),
          stage_code: "ELEMENTARY",
          level_order: programs.length + 1,
        }),
      });
      setProgCode("");
      setProgEn("");
      setProgAr("");
      setNotice(isAr ? "تم إضافة الصف الدراسي وحفظه." : "Program / Grade created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create program.");
    }
  }

  async function handleCreateSection(e: React.FormEvent) {
    e.preventDefault();
    if (!secProgId) return;
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/academics/sections", {
        method: "POST",
        locale,
        body: JSON.stringify({
          program_grade_id: secProgId,
          academic_year_id: yearId || undefined,
          name_en: secNameEn.trim(),
          name_ar: secNameAr.trim() || secNameEn.trim(),
          gender_scope: secGender,
          capacity: 30,
        }),
      });
      setSecNameEn("");
      setSecNameAr("");
      setNotice(isAr ? "تم إنشاء الشعبة بنجاح." : "Section created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create section.");
    }
  }

  return (
    <div className="space-y-5">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreateProgram} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-4 dark:border-white/10 dark:bg-slate-900">
        <input required value={progCode} onChange={(e) => setProgCode(e.target.value)} placeholder="Code (e.g. G1)" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
        <input required value={progEn} onChange={(e) => setProgEn(e.target.value)} placeholder="Grade Name (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={progAr} onChange={(e) => setProgAr(e.target.value)} placeholder="اسم الصف (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة صف" : "+ Add Grade"}</button>
      </form>

      {programs.length > 0 && (
        <form onSubmit={handleCreateSection} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-5 dark:border-white/10 dark:bg-slate-900">
          <select value={secProgId} onChange={(e) => setSecProgId(e.target.value)} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>
            ))}
          </select>
          <input required value={secNameEn} onChange={(e) => setSecNameEn(e.target.value)} placeholder="Section A" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
          <input dir="rtl" value={secNameAr} onChange={(e) => setSecNameAr(e.target.value)} placeholder="شعبة أ" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
          <select value={secGender} onChange={(e) => setSecGender(e.target.value as "MIXED" | "BOYS" | "GIRLS")} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
            <option value="MIXED">MIXED</option>
            <option value="BOYS">BOYS</option>
            <option value="GIRLS">GIRLS</option>
          </select>
          <button type="submit" className="rounded-lg bg-emerald-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة شعبة" : "+ Add Section"}</button>
        </form>
      )}

      <div className="grid gap-4 md:grid-cols-3 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الصفوف والمراحل (${programs.length})` : `Grades / Programs (${programs.length})`}</div>
          {programs.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد صفوف بعد." : "No grades added yet."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {programs.map((p) => <li key={String(p.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(p.code)}</strong> — {String(isAr ? p.name_ar : p.name_en)}</li>)}
            </ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الشعب الدراسية (${sections.length})` : `Sections (${sections.length})`}</div>
          {sections.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد شعب بعد." : "No sections added yet."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {sections.map((s) => <li key={String(s.id)} className="rounded border p-2 dark:border-white/10">{String(isAr ? s.name_ar : s.name_en)} ({String(s.gender_scope || "MIXED")})</li>)}
            </ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `المواد الدراسية (${subjects.length})` : `Subjects (${subjects.length})`}</div>
          {subjects.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مواد بعد." : "No subjects added yet."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {subjects.map((sb) => <li key={String(sb.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(sb.code)}</strong> — {String(isAr ? sb.name_ar : sb.name_en)}</li>)}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// 3. Live Attendance, Timetable & Gradebook Panels
// ------------------------------------------------------------------
export function LiveAttendancePanel() {
  const { locale, isAr } = useLocale();
  const [dateVal, setDateVal] = useState(new Date().toISOString().slice(0, 10));
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [behavior, setBehavior] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [a, b] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/attendance/daily?attendance_date=${dateVal}`, { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/behavior/logs", { locale }).catch(() => []),
      ]);
      setRows(Array.isArray(a) ? a : []);
      setBehavior(Array.isArray(b) ? b : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load attendance.");
    }
  }, [dateVal, locale]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-4">
      <Banner notice={null} error={error} />
      <div className="flex flex-wrap items-center gap-3">
        <input type="date" value={dateVal} onChange={(e) => setDateVal(e.target.value)} className="rounded-lg border bg-white px-3 py-1.5 text-xs dark:bg-slate-900" />
        <button type="button" onClick={load} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white">{isAr ? "تحديث" : "Refresh"}</button>
      </div>
      {rows.length === 0 ? (
        <EmptyBox text={isAr ? "لا توجد سجلات حضور مسجلة لهذا التاريخ." : "No attendance records logged for this date yet."} />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 dark:bg-slate-800">
              <tr>
                <th className="px-4 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                <th className="px-4 py-2.5">{isAr ? "التاريخ" : "Date"}</th>
                <th className="px-4 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-4 py-2.5">{isAr ? "الوسيلة" : "Method"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {rows.map((r) => (
                <tr key={String(r.id)}>
                  <td className="px-4 py-2 font-semibold">{String(isAr ? r.full_name_ar : r.full_name_en)}</td>
                  <td className="px-4 py-2 font-mono">{String(r.attendance_date)}</td>
                  <td className="px-4 py-2 font-bold">{String(r.status)}</td>
                  <td className="px-4 py-2">{String(r.check_in_method || "MANUAL")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="rounded-xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
        <div className="font-bold">{isAr ? `سجل السلوك والمخالفات (${behavior.length})` : `Behavior Logs (${behavior.length})`}</div>
        {behavior.length === 0 ? (
          <div className="mt-2 text-slate-400">{isAr ? "لا توجد ملاحظات سلوكية مسجلة." : "No behavior logs recorded."}</div>
        ) : (
          <div className="mt-2 space-y-1.5">
            {behavior.map((b) => (
              <div key={String(b.id)} className="rounded border p-2 dark:border-white/10">
                <strong>{String(isAr ? b.full_name_ar : b.full_name_en)}</strong> — {String(b.log_type)} ({String(b.severity)})
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function LiveTimetablePanel({ campusId, yearId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [slots, setSlots] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ section_id: "", subject_id: "", day_of_week: 0, start_time: "08:00", end_time: "08:45", room_code: "R-101" });

  const load = useCallback(async () => {
    setError(null);
    const [t, sec, sub] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/timetable", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
    ]);
    setSlots(Array.isArray(t) ? t : []);
    const secList = Array.isArray(sec) ? sec : [];
    const subList = Array.isArray(sub) ? sub : [];
    setSections(secList);
    setSubjects(subList);
    if (secList[0]?.id && !form.section_id) setForm((f) => ({ ...f, section_id: String(secList[0].id) }));
    if (subList[0]?.id && !form.subject_id) setForm((f) => ({ ...f, subject_id: String(subList[0].id) }));
  }, [locale, form.section_id, form.subject_id]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAddSlot(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/academics/timetable/slots", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          academic_year_id: yearId || undefined,
          ...form,
        }),
      });
      setNotice(isAr ? "تمت إضافة الحصة إلى الجدول." : "Timetable slot created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create slot.");
    }
  }

  async function handleDelete(id: string) {
    setError(null);
    try {
      await clientApiFetch(`/api/v1/academics/timetable/slots/${id}`, { method: "DELETE", locale });
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete slot.");
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      {sections.length > 0 && subjects.length > 0 && (
        <form onSubmit={handleAddSlot} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
          <select value={form.section_id} onChange={(e) => setForm({ ...form, section_id: e.target.value })} className="rounded-lg border px-2 py-2 dark:bg-slate-950">
            {sections.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>)}
          </select>
          <select value={form.subject_id} onChange={(e) => setForm({ ...form, subject_id: e.target.value })} className="rounded-lg border px-2 py-2 dark:bg-slate-950">
            {subjects.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>)}
          </select>
          <input type="number" min={0} max={6} value={form.day_of_week} onChange={(e) => setForm({ ...form, day_of_week: Number(e.target.value) })} className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
          <input type="time" value={form.start_time} onChange={(e) => setForm({ ...form, start_time: e.target.value })} className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
          <input value={form.room_code} onChange={(e) => setForm({ ...form, room_code: e.target.value })} placeholder="Room" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
          <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة حصة" : "+ Add Slot"}</button>
        </form>
      )}
      {slots.length === 0 ? (
        <EmptyBox text={isAr ? "لا توجد حصص مجدولة بعد. أضف الشعب والمواد ثم أنشئ الحصص." : "No timetable slots configured yet."} />
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 text-xs">
          {slots.map((sl) => (
            <div key={String(sl.id)} className="flex items-center justify-between rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
              <div>
                <div className="font-bold">Day {String(sl.day_of_week)} · {String(sl.start_time)}–{String(sl.end_time)}</div>
                <div className="text-slate-500">{String(sl.room_code || "")}</div>
              </div>
              <button type="button" onClick={() => handleDelete(String(sl.id))} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function LiveGradebookPanel() {
  const { locale, isAr } = useLocale();
  const [exams, setExams] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/exams", { locale })
      .then((rows) => setExams(Array.isArray(rows) ? rows : []))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load exams."));
  }, [locale]);

  return (
    <div className="space-y-4">
      <Banner notice={null} error={error} />
      {exams.length === 0 ? (
        <EmptyBox text={isAr ? "لا توجد اختبارات مسجلة في سجل الدرجات بعد." : "No exams created in the gradebook yet."} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2 text-xs">
          {exams.map((ex) => (
            <div key={String(ex.id)} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="font-bold">{String(isAr ? ex.title_ar : ex.title_en)}</div>
              <div className="mt-1 text-slate-500">
                {String(isAr ? ex.subject_ar || "" : ex.subject_en || "")} · Max: {String(ex.max_marks)} · Date: {String(ex.exam_date || "—")}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// 4. Live Curricula, Remote Exams, LMS & Insights Panels
// ------------------------------------------------------------------
export function LiveCurriculaPanel() {
  const { locale, isAr } = useLocale();
  const [frameworks, setFrameworks] = useState<Array<Record<string, unknown>>>([]);
  const [curricula, setCurricula] = useState<Array<Record<string, unknown>>>([]);
  const [units, setUnits] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fwCode, setFwCode] = useState("");
  const [fwNameEn, setFwNameEn] = useState("");
  const [fwNameAr, setFwNameAr] = useState("");

  const load = useCallback(async () => {
    setError(null);
    const [f, c, u] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/curricula/frameworks", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/curricula", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/curricula/units", { locale }).catch(() => []),
    ]);
    setFrameworks(Array.isArray(f) ? f : []);
    setCurricula(Array.isArray(c) ? c : []);
    setUnits(Array.isArray(u) ? u : []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreateFramework(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/curricula/frameworks", {
        method: "POST",
        locale,
        body: JSON.stringify({ code: fwCode.trim().toUpperCase(), name_en: fwNameEn.trim(), name_ar: fwNameAr.trim(), authority: "MINISTRY" }),
      });
      setFwCode("");
      setFwNameEn("");
      setFwNameAr("");
      setNotice(isAr ? "تم إضافة الإطار المنهجي بنجاح." : "Curriculum framework created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create framework.");
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreateFramework} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-4 dark:border-white/10 dark:bg-slate-900">
        <input required value={fwCode} onChange={(e) => setFwCode(e.target.value)} placeholder="Framework Code (e.g. NAT-YE)" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
        <input required value={fwNameEn} onChange={(e) => setFwNameEn(e.target.value)} placeholder="Framework Name (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={fwNameAr} onChange={(e) => setFwNameAr(e.target.value)} placeholder="اسم الإطار المنهجي (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة إطار منهجي" : "+ Add Framework"}</button>
      </form>
      <div className="grid gap-4 md:grid-cols-3 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الأطر المنهجية (${frameworks.length})` : `Frameworks (${frameworks.length})`}</div>
          {frameworks.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد أطر بعد." : "No frameworks yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{frameworks.map((f) => <li key={String(f.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(f.code)}</strong> — {String(isAr ? f.name_ar : f.name_en)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `المناهج (${curricula.length})` : `Curricula (${curricula.length})`}</div>
          {curricula.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مناهج بعد." : "No curricula yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{curricula.map((c) => <li key={String(c.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(c.code)}</strong> — {String(isAr ? c.title_ar : c.title_en)} ({String(c.approval_status)})</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الوحدات الدراسية (${units.length})` : `Units (${units.length})`}</div>
          {units.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد وحدات بعد." : "No units yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{units.map((u) => <li key={String(u.id)} className="rounded border p-2 dark:border-white/10">{String(isAr ? u.title_ar : u.title_en)} · {String(u.lesson_plan_status)}</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

export function LiveRemoteExamsPanel() {
  const { locale, isAr } = useLocale();
  const [policies, setPolicies] = useState<Array<Record<string, unknown>>>([]);
  const [sessions, setSessions] = useState<Array<Record<string, unknown>>>([]);
  const [submissions, setSubmissions] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/policies", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/sessions", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/submissions", { locale }).catch(() => []),
    ])
      .then(([p, s, sub]) => {
        setPolicies(Array.isArray(p) ? p : []);
        setSessions(Array.isArray(s) ? s : []);
        setSubmissions(Array.isArray(sub) ? sub : []);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load remote exams."));
  }, [locale]);

  return (
    <div className="space-y-4 text-xs">
      <Banner notice={null} error={error} />
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `سياسات المراقبة (${policies.length})` : `Proctoring Policies (${policies.length})`}</div>
          {policies.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد سياسات مخصصة بعد." : "No custom policies yet."}</p> : (
            <ul className="mt-2 space-y-1">{policies.map((p, i) => <li key={i} className="rounded border p-2 dark:border-white/10 font-mono">{String(p.grade_code)} · {String(p.proctor_tier)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `جلسات الاختبار عن بُعد (${sessions.length})` : `Remote Exam Sessions (${sessions.length})`}</div>
          {sessions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد جلسات مجدولة." : "No remote exam sessions scheduled."}</p> : (
            <ul className="mt-2 space-y-1">{sessions.map((s) => <li key={String(s.id)} className="rounded border p-2 dark:border-white/10"><strong>{String(s.exam_code)}</strong> — {String(isAr ? s.title_ar : s.title_en)} ({String(s.status)})</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `تسليمات ومخالفات المراقبة (${submissions.length})` : `Submissions & Proctor Queue (${submissions.length})`}</div>
          {submissions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد تسليمات بعد." : "No exam submissions yet."}</p> : (
            <ul className="mt-2 space-y-1">{submissions.map((sub) => <li key={String(sub.id)} className="rounded border p-2 dark:border-white/10">{String(sub.exam_code)} · {String(sub.status)} · switches: {String(sub.tab_switch_count ?? 0)}</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

export function LiveLmsPanel({ mode, campusId }: { mode: "studio" | "insights"; campusId?: string }) {
  const { locale, isAr } = useLocale();
  const [courses, setCourses] = useState<Array<Record<string, unknown>>>([]);
  const [liveSessions, setLiveSessions] = useState<Array<Record<string, unknown>>>([]);
  const [insights, setInsights] = useState<Record<string, number> | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [titleEn, setTitleEn] = useState("");
  const [titleAr, setTitleAr] = useState("");

  const load = useCallback(async () => {
    setError(null);
    if (mode === "insights") {
      clientApiFetch<Record<string, number>>("/api/v1/lms/insights", { locale })
        .then(setInsights)
        .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load LMS insights."));
      return;
    }
    const [c, ls] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/courses", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/live-sessions", { locale }).catch(() => []),
    ]);
    setCourses(Array.isArray(c) ? c : []);
    setLiveSessions(Array.isArray(ls) ? ls : []);
  }, [mode, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreateCourse(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/lms/courses", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          code: code.trim().toUpperCase(),
          title_en: titleEn.trim(),
          title_ar: titleAr.trim(),
          is_published: true,
        }),
      });
      setCode("");
      setTitleEn("");
      setTitleAr("");
      setNotice(isAr ? "تم إنشاء المقرر الإلكتروني وحفظه." : "LMS course created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create course.");
    }
  }

  if (mode === "insights") {
    return (
      <div className="space-y-4">
        <Banner notice={null} error={error} />
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { k: "total_courses", en: "Total Courses", ar: "إجمالي المقررات" },
            { k: "published_courses", en: "Published", ar: "المنشورة" },
            { k: "total_lessons", en: "Lessons", ar: "الدروس" },
            { k: "completion_rate_pct", en: "Completion %", ar: "نسبة الإنجاز %" },
            { k: "live_sessions_count", en: "Live Classes", ar: "فصول مباشرة" },
            { k: "submissions_count", en: "Submissions", ar: "الواجبات المسلّمة" },
          ].map((m) => (
            <div key={m.k} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-xs text-slate-500">{isAr ? m.ar : m.en}</div>
              <div className="mt-1 text-2xl font-extrabold tabular-nums">{insights?.[m.k] ?? 0}</div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreateCourse} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-4 dark:border-white/10 dark:bg-slate-900">
        <input required value={code} onChange={(e) => setCode(e.target.value)} placeholder="Course Code (MATH-7)" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
        <input required value={titleEn} onChange={(e) => setTitleEn(e.target.value)} placeholder="Course Title (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={titleAr} onChange={(e) => setTitleAr(e.target.value)} placeholder="عنوان المقرر (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إنشاء مقرر" : "+ Create Course"}</button>
      </form>
      <div className="grid gap-4 md:grid-cols-2 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `المقررات الإلكترونية (${courses.length})` : `Courses (${courses.length})`}</div>
          {courses.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مقررات بعد." : "No LMS courses yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{courses.map((c) => <li key={String(c.id)} className="rounded border p-2.5 dark:border-white/10"><strong className="font-mono">{String(c.code)}</strong> — {String(isAr ? c.title_ar : c.title_en)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الفصول المباشرة (${liveSessions.length})` : `Live Sessions (${liveSessions.length})`}</div>
          {liveSessions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد فصول مباشرة مجدولة." : "No live sessions scheduled."}</p> : (
            <ul className="mt-2 space-y-1.5">{liveSessions.map((s) => <li key={String(s.id)} className="rounded border p-2.5 dark:border-white/10">{String(isAr ? s.title_ar : s.title_en)} · {String(s.provider)} ({String(s.status)})</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// 5. Live Approvals Inbox & Workflows Studio
// ------------------------------------------------------------------
export function LiveApprovalsPanel({ mode, onApprovalsChanged }: { mode: "inbox" | "workflows"; onApprovalsChanged?: () => void }) {
  const { locale, isAr } = useLocale();
  const [instances, setInstances] = useState<Array<Record<string, unknown>>>([]);
  const [workflows, setWorkflows] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const [inst, wf] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/approvals/instances", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/approvals/workflows", { locale }).catch(() => []),
    ]);
    setInstances(Array.isArray(inst) ? inst : inst.items || []);
    setWorkflows(Array.isArray(wf) ? wf : wf.items || []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function decide(id: string, action: "approve" | "reject" | "request-changes") {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/approvals/instances/${id}/${action}`, {
        method: "POST",
        locale,
        body: JSON.stringify({ comment: `Action: ${action}` }),
      });
      setNotice(isAr ? "تم تنفيذ قرار الاعتماد بنجاح." : `Approval ${action} recorded.`);
      await load();
      onApprovalsChanged?.();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : `Failed to ${action}.`);
    }
  }

  if (mode === "workflows") {
    return (
      <div className="space-y-4">
        <Banner notice={notice} error={error} />
        {workflows.length === 0 ? (
          <EmptyBox text={isAr ? "لا توجد مسارات اعتماد مخصصة بعد." : "No approval workflows configured yet."} />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 text-xs">
            {workflows.map((w) => (
              <div key={String(w.id)} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="flex justify-between font-bold">
                  <span>{String(isAr ? w.name_ar || w.code : w.name_en || w.code)}</span>
                  <span className="font-mono text-indigo-600">{String(w.entity_type || "")}</span>
                </div>
                <div className="mt-1 text-slate-500">
                  {w.is_active ? "ACTIVE" : "INACTIVE"} · {String(w.code || "")}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      {instances.length === 0 ? (
        <EmptyBox text={isAr ? "صندوق الاعتمادات فارغ حالياً — لا توجد طلبات معلقة." : "Approval inbox is empty — zero pending requests."} />
      ) : (
        <div className="space-y-3 text-xs">
          {instances.map((inst) => (
            <div key={String(inst.id)} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div>
                <div className="font-bold">{String(inst.entity_type)} · {String(inst.entity_id)}</div>
                <div className="text-slate-500">Status: <strong>{String(inst.status)}</strong> · Step: {String(inst.current_step_order ?? 1)}</div>
              </div>
              {String(inst.status) === "PENDING" && (
                <div className="flex gap-2">
                  <button type="button" onClick={() => decide(String(inst.id), "approve")} className="rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white">{isAr ? "اعتماد" : "Approve"}</button>
                  <button type="button" onClick={() => decide(String(inst.id), "request-changes")} className="rounded-lg bg-amber-500 px-3 py-1.5 font-bold text-white">{isAr ? "طلب تعديل" : "Request Changes"}</button>
                  <button type="button" onClick={() => decide(String(inst.id), "reject")} className="rounded-lg bg-rose-600 px-3 py-1.5 font-bold text-white">{isAr ? "رفض" : "Reject"}</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// 6. Live HR & Payroll Panel
// ------------------------------------------------------------------
export function LiveHrPayrollPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [leaves, setLeaves] = useState<Array<Record<string, unknown>>>([]);
  const [runs, setRuns] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [empForm, setEmpForm] = useState({ email: "", full_name_en: "", full_name_ar: "", designation_en: "Teacher", designation_ar: "معلم", basic_salary: 600 });

  const load = useCallback(async () => {
    setError(null);
    const [st, lv, pr] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/leaves", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/payroll/runs", { locale }).catch(() => []),
    ]);
    setStaff(Array.isArray(st) ? st : []);
    setLeaves(Array.isArray(lv) ? lv : []);
    setRuns(Array.isArray(pr) ? pr : []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAddStaff(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/hr/staff", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          ...empForm,
          basic_salary: Number(empForm.basic_salary),
        }),
      });
      setEmpForm({ email: "", full_name_en: "", full_name_ar: "", designation_en: "Teacher", designation_ar: "معلم", basic_salary: 600 });
      setNotice(isAr ? "تم إضافة الموظف وحفظه بنجاح." : "Staff member created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create staff member.");
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleAddStaff} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
        <input required type="email" value={empForm.email} onChange={(e) => setEmpForm({ ...empForm, email: e.target.value })} placeholder="staff@school.edu" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input required value={empForm.full_name_en} onChange={(e) => setEmpForm({ ...empForm, full_name_en: e.target.value })} placeholder="Full Name (EN)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={empForm.full_name_ar} onChange={(e) => setEmpForm({ ...empForm, full_name_ar: e.target.value })} placeholder="الاسم (عربي)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input value={empForm.designation_en} onChange={(e) => setEmpForm({ ...empForm, designation_en: e.target.value })} placeholder="Designation" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input type="number" value={empForm.basic_salary} onChange={(e) => setEmpForm({ ...empForm, basic_salary: Number(e.target.value) })} placeholder="Basic Salary" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة موظف" : "+ Add Staff"}</button>
      </form>

      <div className="grid gap-4 md:grid-cols-3 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الكادر الوظيفي (${staff.length})` : `Staff Directory (${staff.length})`}</div>
          {staff.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا يوجد موظفون مسجلون." : "No staff records yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{staff.map((st) => <li key={String(st.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(st.employee_code || "")}</strong> {String(isAr ? st.full_name_ar || st.designation_ar : st.full_name_en || st.designation_en)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `طلبات الإجازات (${leaves.length})` : `Leave Requests (${leaves.length})`}</div>
          {leaves.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد طلبات إجازة." : "No leave requests."}</p> : (
            <ul className="mt-2 space-y-1.5">{leaves.map((l) => <li key={String(l.id)} className="rounded border p-2 dark:border-white/10">{String(l.leave_type)} · {String(l.start_date)} → {String(l.end_date)} ({String(l.status)})</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `مسيرات الرواتب (${runs.length})` : `Payroll Runs (${runs.length})`}</div>
          {runs.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مسيرات رواتب." : "No payroll runs generated."}</p> : (
            <ul className="mt-2 space-y-1.5">{runs.map((r) => <li key={String(r.id)} className="rounded border p-2 dark:border-white/10 font-mono">{String(r.period_month)} · Net: {String(r.total_net)} ({String(r.status)})</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// 7. Live Transport, Library/Inventory, Health/Counseling, Wallet/Canteen & Campus Life Hub
// ------------------------------------------------------------------
export function LiveTransportPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [routes, setRoutes] = useState<Array<Record<string, unknown>>>([]);
  const [assignments, setAssignments] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ route_code: "", name_en: "", name_ar: "", vehicle_plate: "", seat_capacity: 30 });

  const load = useCallback(async () => {
    const [r, a] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/transport/routes", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/transport/assignments", { locale }).catch(() => []),
    ]);
    setRoutes(Array.isArray(r) ? r : []);
    setAssignments(Array.isArray(a) ? a : []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreateRoute(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/operations/transport/routes", {
        method: "POST",
        locale,
        body: JSON.stringify({ campus_id: campusId || undefined, ...form, seat_capacity: Number(form.seat_capacity) }),
      });
      setForm({ route_code: "", name_en: "", name_ar: "", vehicle_plate: "", seat_capacity: 30 });
      setNotice(isAr ? "تم إضافة خط النقل المدرسي." : "Transport route added.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create route.");
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreateRoute} className="grid gap-2 rounded-xl border bg-white p-4 text-xs sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
        <input required value={form.route_code} onChange={(e) => setForm({ ...form, route_code: e.target.value })} placeholder="Route Code (BUS-1)" className="rounded-lg border px-2 py-2 font-mono dark:bg-slate-950" />
        <input required value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} placeholder="Route Name (EN)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={form.name_ar} onChange={(e) => setForm({ ...form, name_ar: e.target.value })} placeholder="اسم المسار (عربي)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input value={form.vehicle_plate} onChange={(e) => setForm({ ...form, vehicle_plate: e.target.value })} placeholder="Plate No" className="rounded-lg border px-2 py-2 font-mono dark:bg-slate-950" />
        <input type="number" value={form.seat_capacity} onChange={(e) => setForm({ ...form, seat_capacity: Number(e.target.value) })} className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة مسار" : "+ Add Route"}</button>
      </form>
      <div className="grid gap-4 md:grid-cols-2 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `مسارات الحافلات (${routes.length})` : `Bus Routes (${routes.length})`}</div>
          {routes.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مسارات نقل بعد." : "No transport routes configured."}</p> : (
            <ul className="mt-2 space-y-1.5">{routes.map((r) => <li key={String(r.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(r.route_code)}</strong> — {String(isAr ? r.name_ar : r.name_en)} ({String(r.seat_capacity)} seats)</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `توزيع الطلاب (${assignments.length})` : `Student Assignments (${assignments.length})`}</div>
          {assignments.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا يوجد طلاب معيّنون على المسارات." : "No students assigned to routes yet."}</p> : (
            <ul className="mt-2 space-y-1.5">{assignments.map((a) => <li key={String(a.id)} className="rounded border p-2 dark:border-white/10">{String(isAr ? a.full_name_ar : a.full_name_en)} → {String(a.route_code)}</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

export function LiveLibraryInventoryPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [collections, setCollections] = useState<Array<Record<string, unknown>>>([]);
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [inventory, setInventory] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [invForm, setInvForm] = useState({ sku: "", name_en: "", name_ar: "", quantity_on_hand: 10, unit_price: 5 });

  const load = useCallback(async () => {
    const [c, it, inv] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/library/collections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/library/items", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/inventory/items", { locale }).catch(() => []),
    ]);
    setCollections(Array.isArray(c) ? c : []);
    setItems(Array.isArray(it) ? it : []);
    setInventory(Array.isArray(inv) ? inv : []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAddInventory(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/operations/inventory/items", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          sku: invForm.sku.trim().toUpperCase(),
          item_category: "TEXTBOOK",
          name_en: invForm.name_en.trim(),
          name_ar: invForm.name_ar.trim(),
          quantity_on_hand: Number(invForm.quantity_on_hand),
          unit_price: Number(invForm.unit_price),
        }),
      });
      setInvForm({ sku: "", name_en: "", name_ar: "", quantity_on_hand: 10, unit_price: 5 });
      setNotice(isAr ? "تمت إضافة الصنف إلى المخزون." : "Inventory item added.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to add inventory item.");
    }
  }

  return (
    <div className="space-y-4 text-xs">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleAddInventory} className="grid gap-2 rounded-xl border bg-white p-4 sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
        <input required value={invForm.sku} onChange={(e) => setInvForm({ ...invForm, sku: e.target.value })} placeholder="SKU (BK-101)" className="rounded-lg border px-2 py-2 font-mono dark:bg-slate-950" />
        <input required value={invForm.name_en} onChange={(e) => setInvForm({ ...invForm, name_en: e.target.value })} placeholder="Item Name (EN)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={invForm.name_ar} onChange={(e) => setInvForm({ ...invForm, name_ar: e.target.value })} placeholder="اسم الصنف (عربي)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input type="number" value={invForm.quantity_on_hand} onChange={(e) => setInvForm({ ...invForm, quantity_on_hand: Number(e.target.value) })} placeholder="Qty" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input type="number" step="0.01" value={invForm.unit_price} onChange={(e) => setInvForm({ ...invForm, unit_price: Number(e.target.value) })} placeholder="Price" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة صنف" : "+ Add Item"}</button>
      </form>
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `مجموعات المكتبة (${collections.length})` : `Library Collections (${collections.length})`}</div>
          {collections.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مجموعات." : "No collections yet."}</p> : (
            <ul className="mt-2 space-y-1">{collections.map((c) => <li key={String(c.id)} className="rounded border p-2 dark:border-white/10">{String(isAr ? c.name_ar : c.name_en)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `عناوين الكتب والوسائط (${items.length})` : `Library Titles (${items.length})`}</div>
          {items.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد عناوين بعد." : "No library titles cataloged yet."}</p> : (
            <ul className="mt-2 space-y-1">{items.map((it) => <li key={String(it.id)} className="rounded border p-2 dark:border-white/10">{String(isAr ? it.title_ar : it.title_en)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `أصناف المخزون (${inventory.length})` : `Inventory Stock (${inventory.length})`}</div>
          {inventory.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد أصناف مخزون." : "No inventory items yet."}</p> : (
            <ul className="mt-2 space-y-1">{inventory.map((inv) => <li key={String(inv.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(inv.sku)}</strong> — {String(isAr ? inv.name_ar : inv.name_en)} (Qty: {String(inv.quantity_on_hand)})</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}

export function LiveCampusLifeModulePanel({
  mode,
  campusId,
}: {
  mode: "health_counseling" | "canteen_wallet" | "campus_life_hub";
  campusId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [dataA, setDataA] = useState<Array<Record<string, unknown>>>([]);
  const [dataB, setDataB] = useState<Array<Record<string, unknown>>>([]);
  const [dataC, setDataC] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [qaForm, setQaForm] = useState({ framework_code: "COGNIA", title_en: "", title_ar: "", compliance_score_pct: 90 });

  const load = useCallback(async () => {
    setError(null);
    if (mode === "health_counseling") {
      const [v, c] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/clinic/visits", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/counseling/cases", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(v) ? v : []);
      setDataB(Array.isArray(c) ? c : []);
    } else if (mode === "canteen_wallet") {
      const [w, tx] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/canteen/wallets", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/canteen/transactions", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(w) ? w : []);
      setDataB(Array.isArray(tx) ? tx : []);
    } else {
      const [sub, hos, qa] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/substitutions", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/hostel/allocations", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/qa-packs", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(sub) ? sub : []);
      setDataB(Array.isArray(hos) ? hos : []);
      setDataC(Array.isArray(qa) ? qa : []);
    }
  }, [mode, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreateQa(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/campus-life/qa-packs", {
        method: "POST",
        locale,
        body: JSON.stringify({ ...qaForm, campus_id: campusId || undefined }),
      });
      setQaForm({ framework_code: "COGNIA", title_en: "", title_ar: "", compliance_score_pct: 90 });
      setNotice(isAr ? "تم إنشاء ملف الجودة والاعتماد." : "QA accreditation pack created.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create QA pack.");
    }
  }

  if (mode === "health_counseling") {
    return (
      <div className="space-y-4 text-xs">
        <Banner notice={notice} error={error} />
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{isAr ? `زيارات العيادة المدرسية (${dataA.length})` : `Clinic Visits (${dataA.length})`}</div>
            {dataA.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد زيارات مسجلة." : "No clinic visits recorded yet."}</p> : (
              <ul className="mt-2 space-y-1.5">{dataA.map((v) => <li key={String(v.id)} className="rounded border p-2 dark:border-white/10"><strong>{String(isAr ? v.full_name_ar : v.full_name_en)}</strong> — {String(v.complaint)}</li>)}</ul>
            )}
          </div>
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{isAr ? `حالات الإرشاد والحماية السرية (${dataB.length})` : `Confidential Counseling Cases (${dataB.length})`}</div>
            {dataB.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد حالات إرشاد مسجلة." : "No counseling cases recorded."}</p> : (
              <ul className="mt-2 space-y-1.5">{dataB.map((c) => <li key={String(c.id)} className="rounded border p-2 dark:border-white/10">{String(c.case_type)} · {String(c.confidentiality_level)} ({String(c.status)})</li>)}</ul>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (mode === "canteen_wallet") {
    return (
      <div className="space-y-4 text-xs">
        <Banner notice={notice} error={error} />
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{isAr ? `محافظ الطلاب الرقمية (${dataA.length})` : `Student Digital Wallets (${dataA.length})`}</div>
            {dataA.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد محافظ مفعّلة بعد." : "No student wallets created yet."}</p> : (
              <ul className="mt-2 space-y-1.5">{dataA.map((w) => <li key={String(w.id)} className="flex justify-between rounded border p-2 dark:border-white/10"><span>{String(isAr ? w.full_name_ar : w.full_name_en)}</span><strong className="font-mono">{String(w.balance_amount)} {String(w.currency_code)}</strong></li>)}</ul>
            )}
          </div>
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{isAr ? `عمليات المقصف (${dataB.length})` : `Canteen POS Transactions (${dataB.length})`}</div>
            {dataB.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد عمليات بيع مسجلة." : "No POS transactions logged yet."}</p> : (
              <ul className="mt-2 space-y-1.5">{dataB.map((tx) => <li key={String(tx.id)} className="flex justify-between rounded border p-2 dark:border-white/10"><span>{String(tx.tx_type)}</span><strong className="font-mono">{String(tx.amount)}</strong></li>)}</ul>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 text-xs">
      <Banner notice={notice} error={error} />
      <form onSubmit={handleCreateQa} className="grid gap-2 rounded-xl border bg-white p-4 sm:grid-cols-5 dark:border-white/10 dark:bg-slate-900">
        <input required value={qaForm.framework_code} onChange={(e) => setQaForm({ ...qaForm, framework_code: e.target.value })} placeholder="Framework (COGNIA)" className="rounded-lg border px-2 py-2 font-mono dark:bg-slate-950" />
        <input required value={qaForm.title_en} onChange={(e) => setQaForm({ ...qaForm, title_en: e.target.value })} placeholder="QA Pack Title (EN)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input required dir="rtl" value={qaForm.title_ar} onChange={(e) => setQaForm({ ...qaForm, title_ar: e.target.value })} placeholder="عنوان ملف الجودة (عربي)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <input type="number" min={0} max={100} value={qaForm.compliance_score_pct} onChange={(e) => setQaForm({ ...qaForm, compliance_score_pct: Number(e.target.value) })} className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
        <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة ملف جودة" : "+ Add QA Pack"}</button>
      </form>
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الاحتياط وتبديل المعلمين (${dataA.length})` : `Teacher Substitutions (${dataA.length})`}</div>
          {dataA.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد بدائل مسجلة." : "No substitutions assigned yet."}</p> : (
            <ul className="mt-2 space-y-1">{dataA.map((s) => <li key={String(s.id)} className="rounded border p-2 dark:border-white/10">{String(s.sub_date)} · P{String(s.period_no)} ({String(s.status)})</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `السكن الطلابي (${dataB.length})` : `Hostel Allocations (${dataB.length})`}</div>
          {dataB.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد غرف مسكنة." : "No hostel beds allocated yet."}</p> : (
            <ul className="mt-2 space-y-1">{dataB.map((h) => <li key={String(h.id)} className="rounded border p-2 dark:border-white/10">{String(h.building_name)} · {String(h.room_no)}/{String(h.bed_no)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `ملفات الجودة والاعتماد (${dataC.length})` : `QA Accreditation Packs (${dataC.length})`}</div>
          {dataC.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد ملفات جودة." : "No QA evidence packs yet."}</p> : (
            <ul className="mt-2 space-y-1">{dataC.map((q) => <li key={String(q.id)} className="rounded border p-2 dark:border-white/10"><strong>{String(q.framework_code)}</strong> — {String(isAr ? q.title_ar : q.title_en)} ({String(q.compliance_score_pct)}%)</li>)}</ul>
          )}
        </div>
      </div>
    </div>
  );
}
