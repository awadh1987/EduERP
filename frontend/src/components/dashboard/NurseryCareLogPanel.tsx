"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  ConfirmDeleteModal,
} from "@/components/shared/CrudPrimitives";

interface StudentOpt {
  id: string;
  admission_no?: string;
  full_name_en?: string;
  full_name_ar?: string;
}

interface MealEntry {
  meal_type: string;
  status: string;
  notes?: string | null;
}

interface NurseryCareLogRow {
  id: string;
  campus_id?: string | null;
  student_id: string;
  admission_no?: string;
  student_name_en?: string;
  student_name_ar?: string;
  log_date: string;
  meals_json: MealEntry[];
  nap_start_time?: string | null;
  nap_end_time?: string | null;
  nap_duration_minutes?: number | null;
  nap_notes?: string | null;
  mood: "HAPPY" | "CALM" | "ENERGETIC" | "SLEEPY" | "FUSSY" | "UNWELL";
  activities_text?: string | null;
  pickup_authorized_person?: string | null;
  pickup_verified: boolean;
  pickup_verified_at?: string | null;
  caregiver_notes?: string | null;
  logged_by_en?: string | null;
  logged_by_ar?: string | null;
}

const MOOD_META: Record<
  NurseryCareLogRow["mood"],
  { icon: string; ar: string; en: string; cls: string }
> = {
  HAPPY: { icon: "😊", ar: "سعيد ومبتهج", en: "Happy", cls: "bg-emerald-100 text-emerald-800" },
  CALM: { icon: "😌", ar: "هادئ ومستقر", en: "Calm", cls: "bg-sky-100 text-sky-800" },
  ENERGETIC: { icon: "⚡", ar: "نشيط ومتفاعل", en: "Energetic", cls: "bg-indigo-100 text-indigo-800" },
  SLEEPY: { icon: "😴", ar: "نعسان", en: "Sleepy", cls: "bg-amber-100 text-amber-800" },
  FUSSY: { icon: "😟", ar: "متقلب المزاج", en: "Fussy", cls: "bg-orange-100 text-orange-800" },
  UNWELL: { icon: "🤒", ar: "متعب / يحتاج متابعة", en: "Unwell", cls: "bg-rose-100 text-rose-800" },
};

export default function NurseryCareLogPanel({ campusId }: { campusId?: string }) {
  const { locale, isAr } = useLocale();
  const [logs, setLogs] = useState<NurseryCareLogRow[]>([]);
  const [students, setStudents] = useState<StudentOpt[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [dateFilter, setDateFilter] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ id: string; label: string } | null>(null);

  const [form, setForm] = useState({
    student_id: "",
    log_date: new Date().toISOString().slice(0, 10),
    breakfast_status: "ATE_WELL",
    lunch_status: "ATE_WELL",
    snack_status: "ATE_ALL",
    nap_start_time: "12:30",
    nap_end_time: "13:45",
    nap_notes: "",
    mood: "HAPPY" as NurseryCareLogRow["mood"],
    activities_text: "",
    pickup_authorized_person: "",
    pickup_verified: false,
    caregiver_notes: "",
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      if (dateFilter) qs.set("log_date", dateFilter);
      const qStr = qs.toString() ? `?${qs.toString()}` : "";

      const [logRows, stRes] = await Promise.all([
        clientApiFetch<NurseryCareLogRow[]>(`/api/v1/academics/nursery-care-logs${qStr}`, { locale }),
        clientApiFetch<StudentOpt[] | { items?: StudentOpt[] }>("/api/v1/sis/students", { locale }).catch(
          () => [],
        ),
      ]);
      setLogs(Array.isArray(logRows) ? logRows : []);
      const stList = Array.isArray(stRes) ? stRes : stRes.items || [];
      setStudents(stList);
      if (stList.length > 0) {
        setForm((prev) => (prev.student_id ? prev : { ...prev, student_id: stList[0].id }));
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load daily care logs.");
    } finally {
      setLoading(false);
    }
  }, [campusId, dateFilter, locale]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return logs;
    return logs.filter(
      (l) =>
        (l.student_name_en || "").toLowerCase().includes(q) ||
        (l.student_name_ar || "").toLowerCase().includes(q) ||
        (l.admission_no || "").toLowerCase().includes(q) ||
        (l.pickup_authorized_person || "").toLowerCase().includes(q) ||
        (l.activities_text || "").toLowerCase().includes(q),
    );
  }, [logs, search]);

  async function handleCreateLog() {
    if (!form.student_id) {
      setModalErr(isAr ? "يرجى اختيار الطفل أولاً." : "Please select a child first.");
      return;
    }
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/academics/nursery-care-logs", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: form.student_id,
          campus_id: campusId || undefined,
          log_date: form.log_date,
          meals_json: [
            { meal_type: "BREAKFAST", status: form.breakfast_status },
            { meal_type: "LUNCH", status: form.lunch_status },
            { meal_type: "SNACK", status: form.snack_status },
          ],
          nap_start_time: form.nap_start_time || null,
          nap_end_time: form.nap_end_time || null,
          nap_notes: form.nap_notes.trim() || null,
          mood: form.mood,
          activities_text: form.activities_text.trim() || null,
          pickup_authorized_person: form.pickup_authorized_person.trim() || null,
          pickup_verified: form.pickup_verified,
          caregiver_notes: form.caregiver_notes.trim() || null,
        }),
      });
      setModalOpen(false);
      setNotice(
        isAr
          ? "تم حفظ سجل الرعاية اليومي ومزامنته مباشرة مع بوابة ولي الأمر."
          : "Daily care log saved and synced to the Parent Portal.",
      );
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create daily care log.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTogglePickupVerify(row: NurseryCareLogRow) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/academics/nursery-care-logs/${row.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ pickup_verified: !row.pickup_verified }),
      });
      setNotice(
        !row.pickup_verified
          ? isAr
            ? "تم توثيق استلام الطفل عبر الشخص المخوّل."
            : "Authorized pickup verified."
          : isAr
            ? "تم إلغاء حالة تأكيد الاستلام."
            : "Pickup verification reset.",
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update pickup status.");
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/academics/nursery-care-logs/${deleting.id}`, {
        method: "DELETE",
        locale,
      });
      setDeleting(null);
      setNotice(isAr ? "تم حذف سجل الرعاية." : "Care log deleted.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const verifiedToday = logs.filter((l) => l.pickup_verified).length;

  return (
    <div className="space-y-4 text-xs">
      {/* Header Summary */}
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-teal-200 bg-teal-50/70 p-4 dark:border-teal-500/30 dark:bg-teal-950/30">
          <div className="text-[11px] font-semibold text-teal-800 dark:text-teal-200">
            {isAr ? "إجمالي سجلات الرعاية اليومية" : "Total Care Logs"}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-teal-950 dark:text-white">
            {logs.length}
          </div>
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] text-slate-500">
            {isAr ? "عمليات الاستلام الموثقة (Authorized Pickup)" : "Verified Authorized Pickups"}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-emerald-700 dark:text-emerald-400">
            {verifiedToday}
          </div>
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] text-slate-500">
            {isAr ? "مزامنة بوابة ولي الأمر" : "Parent Portal Sync"}
          </div>
          <div className="mt-1 text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
            {isAr ? "فورية ومباشرة (Live Sync)" : "Real-Time Sync Active"}
          </div>
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      <CrudToolbar
        isAr={isAr}
        title={isAr ? "سجل الرعاية اليومي واستلام الأطفال (الروضة والحضانة)" : "Daily Care & Authorized Pickup Log"}
        subtitle={
          isAr
            ? "الوجبات، أوقات القيلولة، المزاج، الأنشطة، وتوثيق استلام الطفل — يظهر فوراً في بوابة ولي الأمر"
            : "Meals, naps, mood, daily activities & authorized pickup verification synced live to Parent Portal"
        }
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        extraActions={
          <input
            type="date"
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
            className="rounded-xl border px-3 py-1.5 font-mono text-xs dark:bg-slate-950"
          />
        }
        addLabelAr="تسجيل متابعة يومية"
        addLabelEn="Log Daily Care"
        onAdd={() => {
          setModalErr(null);
          setForm((prev) => ({
            ...prev,
            student_id: prev.student_id || students[0]?.id || "",
            log_date: new Date().toISOString().slice(0, 10),
            activities_text: "",
            pickup_authorized_person: "",
            pickup_verified: false,
            caregiver_notes: "",
          }));
          setModalOpen(true);
        }}
        onRefresh={loadData}
        refreshing={loading}
      />

      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل سجل الرعاية اليومي..." : "Loading nursery care logs..."}
        </div>
      ) : filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد سجلات رعاية يومية بعد"
          titleEn="No daily care logs recorded yet"
          ctaLabelAr="إضافة أول سجل رعاية"
          ctaLabelEn="Log First Care Entry"
          onAdd={() => setModalOpen(true)}
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {filtered.map((row) => {
            const moodInfo = MOOD_META[row.mood] || MOOD_META.HAPPY;
            return (
              <div
                key={row.id}
                className="flex flex-col justify-between rounded-xl border bg-white p-4 shadow-xs dark:border-white/10 dark:bg-slate-900"
              >
                <div className="space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-sm font-extrabold">
                        {isAr ? row.student_name_ar || row.student_name_en : row.student_name_en || row.student_name_ar}
                      </div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {row.admission_no} · {row.log_date}
                      </div>
                    </div>
                    <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${moodInfo.cls}`}>
                      {moodInfo.icon} {isAr ? moodInfo.ar : moodInfo.en}
                    </span>
                  </div>

                  {/* Meals chips */}
                  {Array.isArray(row.meals_json) && row.meals_json.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {row.meals_json.map((m, idx) => (
                        <span
                          key={idx}
                          className="rounded-lg border bg-slate-50 px-2 py-0.5 text-[10px] font-semibold dark:border-white/10 dark:bg-slate-800"
                        >
                          🍽 {m.meal_type}: {m.status}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Nap & Activities */}
                  <div className="grid gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                    {(row.nap_start_time || row.nap_duration_minutes) && (
                      <div>
                        <strong>{isAr ? "القيلولة:" : "Nap:"}</strong>{" "}
                        {row.nap_start_time?.slice(0, 5) || "—"} – {row.nap_end_time?.slice(0, 5) || "—"}
                        {row.nap_duration_minutes ? ` (${row.nap_duration_minutes} ${isAr ? "دقيقة" : "min"})` : ""}
                        {row.nap_notes ? ` · ${row.nap_notes}` : ""}
                      </div>
                    )}
                    {row.activities_text && (
                      <div>
                        <strong>{isAr ? "الأنشطة:" : "Activities:"}</strong> {row.activities_text}
                      </div>
                    )}
                    {row.caregiver_notes && (
                      <div>
                        <strong>{isAr ? "ملاحظات المربية:" : "Caregiver Notes:"}</strong> {row.caregiver_notes}
                      </div>
                    )}
                  </div>

                  {/* Authorized Pickup Bar */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-slate-50 px-3 py-2 dark:border-white/10 dark:bg-slate-800/60">
                    <div>
                      <div className="text-[10px] font-semibold text-slate-500">
                        {isAr ? "المخوّل بالاستلام (Authorized Pickup)" : "Authorized Pickup Person"}
                      </div>
                      <div className="font-bold">
                        {row.pickup_authorized_person || (isAr ? "ولي الأمر المسجل" : "Registered Guardian")}
                      </div>
                    </div>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                        row.pickup_verified
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {row.pickup_verified
                        ? isAr
                          ? "✓ تم توثيق الاستلام"
                          : "✓ Pickup Verified"
                        : isAr
                          ? "بانتظار الاستلام"
                          : "Pending Pickup"}
                    </span>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 dark:border-white/10">
                  <button
                    type="button"
                    onClick={() => void handleTogglePickupVerify(row)}
                    className={`rounded-lg px-3 py-1 font-bold ${
                      row.pickup_verified
                        ? "border text-slate-600 hover:bg-slate-50"
                        : "bg-emerald-600 text-white hover:bg-emerald-700"
                    }`}
                  >
                    {row.pickup_verified
                      ? isAr
                        ? "تراجع عن التوثيق"
                        : "Unverify Pickup"
                      : isAr
                        ? "توثيق استلام الطفل ✓"
                        : "Verify Pickup ✓"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setDeleting({
                        id: row.id,
                        label: `${row.student_name_ar || row.student_name_en} (${row.log_date})`,
                      })
                    }
                    className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={isAr ? "إضافة سجل رعاية يومي للطفل" : "Log Child Daily Care & Pickup"}
        onClose={() => setModalOpen(false)}
        onSubmit={handleCreateLog}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "الطفل / الطالب" : "Child"}</label>
            <select
              required
              value={form.student_id}
              onChange={(e) => setForm({ ...form, student_id: e.target.value })}
              className="w-full rounded-lg border px-3 py-2"
            >
              <option value="">{isAr ? "اختر الطفل..." : "Select child..."}</option>
              {students.map((s) => (
                <option key={s.id} value={s.id}>
                  {isAr ? s.full_name_ar || s.full_name_en : s.full_name_en || s.full_name_ar} ({s.admission_no})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "التاريخ" : "Date"}</label>
            <input
              type="date"
              value={form.log_date}
              onChange={(e) => setForm({ ...form, log_date: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "المزاج العام" : "Mood"}</label>
            <select
              value={form.mood}
              onChange={(e) => setForm({ ...form, mood: e.target.value as NurseryCareLogRow["mood"] })}
              className="w-full rounded-lg border px-3 py-2"
            >
              {(Object.keys(MOOD_META) as Array<NurseryCareLogRow["mood"]>).map((m) => (
                <option key={m} value={m}>
                  {MOOD_META[m].icon} {isAr ? MOOD_META[m].ar : MOOD_META[m].en}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الإفطار" : "Breakfast"}</label>
            <select
              value={form.breakfast_status}
              onChange={(e) => setForm({ ...form, breakfast_status: e.target.value })}
              className="w-full rounded-lg border px-3 py-2"
            >
              <option value="ATE_ALL">{isAr ? "أكل الوجبة كاملة" : "Ate All"}</option>
              <option value="ATE_WELL">{isAr ? "أكل جيداً" : "Ate Well"}</option>
              <option value="ATE_SOME">{isAr ? "أكل القليل" : "Ate Some"}</option>
              <option value="REFUSED">{isAr ? "رفض الأكل" : "Refused"}</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الغداء" : "Lunch"}</label>
            <select
              value={form.lunch_status}
              onChange={(e) => setForm({ ...form, lunch_status: e.target.value })}
              className="w-full rounded-lg border px-3 py-2"
            >
              <option value="ATE_ALL">{isAr ? "أكل الوجبة كاملة" : "Ate All"}</option>
              <option value="ATE_WELL">{isAr ? "أكل جيداً" : "Ate Well"}</option>
              <option value="ATE_SOME">{isAr ? "أكل القليل" : "Ate Some"}</option>
              <option value="REFUSED">{isAr ? "رفض الأكل" : "Refused"}</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "بداية القيلولة" : "Nap Start"}</label>
            <input
              type="time"
              value={form.nap_start_time}
              onChange={(e) => setForm({ ...form, nap_start_time: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "نهاية القيلولة" : "Nap End"}</label>
            <input
              type="time"
              value={form.nap_end_time}
              onChange={(e) => setForm({ ...form, nap_end_time: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </div>
          <input
            value={form.activities_text}
            onChange={(e) => setForm({ ...form, activities_text: e.target.value })}
            placeholder={isAr ? "الأنشطة (رسم، أناشيد، لعب حسي...)" : "Activities (arts, storytime, sensory play...)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <input
            value={form.pickup_authorized_person}
            onChange={(e) => setForm({ ...form, pickup_authorized_person: e.target.value })}
            placeholder={isAr ? "اسم الشخص المخوّل بالاستلام" : "Authorized Pickup Person Name"}
            className="rounded-lg border px-3 py-2"
          />
          <label className="flex items-center gap-2 rounded-lg border px-3 py-2 font-semibold">
            <input
              type="checkbox"
              checked={form.pickup_verified}
              onChange={(e) => setForm({ ...form, pickup_verified: e.target.checked })}
            />
            <span>{isAr ? "تم توثيق الاستلام" : "Pickup Verified"}</span>
          </label>
          <textarea
            rows={2}
            value={form.caregiver_notes}
            onChange={(e) => setForm({ ...form, caregiver_notes: e.target.value })}
            placeholder={isAr ? "ملاحظات المربية لولي الأمر..." : "Caregiver notes for parent..."}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={handleDelete}
      />
    </div>
  );
}
