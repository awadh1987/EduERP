"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface TeamLicenseSummary {
  id: string;
  license_code: string;
  organization_name: string;
  tax_vat_number?: string | null;
  billing_email: string;
  billing_address?: string | null;
  purchased_seats: number;
  price_per_seat: number;
  subtotal_amount: number;
  vat_amount: number;
  total_amount: number;
  currency_code: string;
  lifetime_access: boolean;
  invoice_number: string;
  journal_entry_id?: string | null;
  status: string;
  active_seats?: number;
  invited_seats?: number;
  released_seats?: number;
  available_seats?: number;
  invoice_pdf_url_ar: string;
  invoice_pdf_url_en: string;
}

interface MemberCredential {
  id: string;
  verification_code: string;
  credential_kind: string;
  title_ar: string;
  title_en: string;
  cefr_level?: string | null;
  pdf_url_ar: string;
  pdf_url_en: string;
}

interface TeamMemberRow {
  id: string;
  member_name: string;
  member_email: string;
  member_user_id?: string | null;
  seat_status: "INVITED" | "ACTIVE" | "RELEASED";
  assigned_at: string;
  released_at?: string | null;
  release_reason?: string | null;
  courses_started: number;
  courses_completed: number;
  avg_quiz_score?: number | null;
  avg_progress_percent: number;
  cefr_level?: string | null;
  cefr_score_100?: number | null;
  credentials: MemberCredential[];
  credentials_count: number;
}

interface TeamDashboardResponse {
  license: TeamLicenseSummary;
  utilization: {
    purchased_seats: number;
    active_seats: number;
    invited_seats: number;
    released_seats: number;
    used_seats: number;
    available_seats: number;
    utilization_percent: number;
    total_credentials_earned: number;
  };
  members: TeamMemberRow[];
}

export default function CorporateTeamWorkspacePanel({
  mode = "manager",
}: {
  mode?: "manager" | "admin";
}) {
  const { locale, isAr } = useLocale();
  const [licenses, setLicenses] = useState<TeamLicenseSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [dashboard, setDashboard] = useState<TeamDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Add Seats Modal
  const [addSeatsOpen, setAddSeatsOpen] = useState(false);
  const [addSeatCount, setAddSeatCount] = useState(5);
  const [addSeatVat, setAddSeatVat] = useState("0");
  const [submitting, setSubmitting] = useState(false);

  // Invite Modal (Single + Bulk CSV)
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteMode, setInviteMode] = useState<"single" | "csv">("single");
  const [singleName, setSingleName] = useState("");
  const [singleEmail, setSingleEmail] = useState("");
  const [csvText, setCsvText] = useState("");
  const [provisionedCredsNotice, setProvisionedCredsNotice] = useState<
    Array<{ email: string; tempPassword: string }>
  >([]);

  const loadLicenses = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const scope = mode === "admin" ? "all" : "mine";
      const res = await clientApiFetch<{ licenses: TeamLicenseSummary[] }>(
        `/api/v1/teams/licenses?scope=${scope}`,
        { locale },
      );
      const list = res.licenses || [];
      setLicenses(list);
      setSelectedId((prev) => (prev && list.some((l) => l.id === prev) ? prev : list[0]?.id || ""));
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load corporate team licenses.");
    } finally {
      setLoading(false);
    }
  }, [locale, mode]);

  const loadDashboard = useCallback(
    async (licenseId: string) => {
      if (!licenseId) {
        setDashboard(null);
        return;
      }
      try {
        const res = await clientApiFetch<TeamDashboardResponse>(
          `/api/v1/teams/licenses/${licenseId}/dashboard`,
          { locale },
        );
        setDashboard(res);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load team dashboard.");
      }
    },
    [locale],
  );

  useEffect(() => {
    loadLicenses();
  }, [loadLicenses]);

  useEffect(() => {
    if (selectedId) loadDashboard(selectedId);
  }, [selectedId, loadDashboard]);

  async function handleAddSeats(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/teams/licenses/${selectedId}/add-seats`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          additional_seats: Number(addSeatCount),
          vat_rate_percent: parseFloat(addSeatVat || "0"),
        }),
      });
      setAddSeatsOpen(false);
      setNotice(
        isAr
          ? `تمت إضافة ${addSeatCount} مقاعد جديدة وترحيل القيد المحاسبي بنجاح.`
          : `Added ${addSeatCount} seats and posted balanced GL entry.`,
      );
      await loadLicenses();
      await loadDashboard(selectedId);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to add seats.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleInviteSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    setProvisionedCredsNotice([]);
    try {
      const body =
        inviteMode === "single"
          ? { member_name: singleName, member_email: singleEmail }
          : { csv_text: csvText };
      const res = await clientApiFetch<{
        invited: Array<{ member_email: string; temporary_password?: string }>;
        invited_count: number;
      }>(`/api/v1/teams/licenses/${selectedId}/seats/invite`, {
        method: "POST",
        locale,
        body: JSON.stringify(body),
      });
      const temps = (res.invited || [])
        .filter((i) => i.temporary_password)
        .map((i) => ({ email: i.member_email, tempPassword: i.temporary_password! }));
      setProvisionedCredsNotice(temps);
      setSingleName("");
      setSingleEmail("");
      setCsvText("");
      setInviteOpen(false);
      setNotice(
        isAr
          ? `تمت دعوة وتخصيص ${res.invited_count} مقعداً بنجاح.`
          : `Invited and assigned ${res.invited_count} seat(s) successfully.`,
      );
      await loadDashboard(selectedId);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to invite team members.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReleaseSeat(seat: TeamMemberRow) {
    if (!selectedId) return;
    const msg = isAr
      ? `هل تريد إلغاء مقعد (${seat.member_name}) وإتاحته لإعادة التعيين لموظف آخر؟\nملاحظة هامة: جميع الشهادات الموثّقة التي حصل عليها الموظف سابقاً ستبقى صالحة للأبد على بوابة التحقق.`
      : `Release seat for ${seat.member_name} so it can be reassigned to another employee?\nImportant: All previously earned personal certificates remain VALID forever on /verify.`;
    if (!window.confirm(msg)) return;
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ preserved_credentials_count: number }>(
        `/api/v1/teams/licenses/${selectedId}/seats/${seat.id}/release`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            release_reason: isAr ? "إعادة تعيين المقعد لموظف جديد" : "Seat released for reassignment",
          }),
        },
      );
      setNotice(
        isAr
          ? `تم تحرير المقعد بنجاح لإعادة التعيين (تم الحفاظ على ${res.preserved_credentials_count} شهادة مكتسبة سابقة دون مساس).`
          : `Seat released for reassignment (${res.preserved_credentials_count} earned personal certificate(s) preserved).`,
      );
      await loadDashboard(selectedId);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to release seat.");
    }
  }

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        {isAr ? "جاري تحميل مساحة فريقي ومقاعد المؤسسة..." : "Loading Corporate Team Workspace..."}
      </div>
    );
  }

  if (licenses.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="text-3xl">🏢</div>
        <h3 className="mt-3 text-base font-extrabold text-slate-900 dark:text-white">
          {mode === "admin"
            ? isAr
              ? "لا توجد تراخيص فرق ومؤسسات مسجلة بعد"
              : "No Corporate Team Licenses Purchased Yet"
            : isAr
              ? "لا تملك ترخيص مقاعد فريق حالياً"
              : "You Don't Manage a Team License Yet"}
        </h3>
        <p className="mx-auto mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
          {isAr
            ? "يمكن للوزارات والشركات شراء 3 مقاعد فأكثر عبر صفحة تدريب المؤسسات والفرق وإدارة موظفيها من هنا."
            : "Organizations and ministries can purchase 3+ transferable team seats via the /for-teams portal."}
        </p>
        <Link
          href="/for-teams"
          className="mt-4 inline-flex items-center rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white shadow-xs hover:bg-indigo-700"
        >
          {isAr ? "الانتقال إلى صفحة تدريب المؤسسات والفرق (For Teams)" : "Go to For Teams Checkout"}
        </Link>
      </div>
    );
  }

  const lic = dashboard?.license || licenses.find((l) => l.id === selectedId) || licenses[0];
  const util = dashboard?.utilization;

  return (
    <div className="space-y-5">
      {/* Header + License Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md bg-amber-100 px-2.5 py-0.5 font-mono text-[11px] font-black text-amber-900 dark:bg-amber-950/60 dark:text-amber-300">
              {lic.license_code}
            </span>
            <span className="rounded-md bg-slate-100 px-2.5 py-0.5 font-mono text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
              {lic.invoice_number}
            </span>
          </div>
          <h2 className="mt-2 text-lg font-extrabold text-slate-900 dark:text-white">
            {isAr ? `فريقي — ${lic.organization_name}` : `My Team — ${lic.organization_name}`}
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "حساب مدير الفريق مجاني ولا يستهلك مقعداً • يمكنك دعوة الموظفين ومتابعة تقدمهم وإعادة تعيين المقاعد بحرية."
              : "Manager account consumes 0 seats • Invite employees, monitor live progress & credentials, and reassign seats anytime."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {licenses.length > 1 && (
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold dark:border-slate-700 dark:bg-slate-800"
            >
              {licenses.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.organization_name} ({item.license_code})
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => setAddSeatsOpen(true)}
            className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white shadow-xs hover:bg-indigo-700"
          >
            + {isAr ? "إضافة مقاعد" : "Add Seats"}
          </button>
          <a
            href={isAr ? lic.invoice_pdf_url_ar : lic.invoice_pdf_url_en}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-bold text-amber-900 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
          >
            🧾 {isAr ? "تحميل الفاتورة الضريبية PDF" : "Download Tax/VAT Invoice PDF"}
          </a>
          <button
            type="button"
            onClick={() => setInviteOpen(true)}
            className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white shadow-xs hover:bg-emerald-700"
          >
            + {isAr ? "دعوة موظف / استيراد CSV" : "Invite Employee / CSV"}
          </button>
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {errorMsg}
        </div>
      )}
      {provisionedCredsNotice.length > 0 && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-4 text-xs dark:border-indigo-800 dark:bg-indigo-950/40">
          <div className="font-extrabold text-indigo-900 dark:text-indigo-200">
            {isAr ? "بيانات الدخول المؤقتة للموظفين الجدد:" : "Temporary Login Credentials for Newly Provisioned Members:"}
          </div>
          <ul className="mt-2 space-y-1 font-mono text-[11px]">
            {provisionedCredsNotice.map((c) => (
              <li key={c.email}>
                {c.email} → <strong>{c.tempPassword}</strong>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Seat Utilization KPI Bar */}
      {util && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="text-[11px] font-bold text-slate-500">{isAr ? "إجمالي المقاعد المشتراة" : "Purchased Seats"}</div>
            <div className="mt-1 text-2xl font-black text-slate-900 dark:text-white">{util.purchased_seats}</div>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/50 p-4 dark:border-emerald-900 dark:bg-emerald-950/30">
            <div className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">{isAr ? "المقاعد النشطة" : "Active Seats"}</div>
            <div className="mt-1 text-2xl font-black text-emerald-800 dark:text-emerald-200">{util.active_seats}</div>
          </div>
          <div className="rounded-2xl border border-amber-200 bg-amber-50/50 p-4 dark:border-amber-900 dark:bg-amber-950/30">
            <div className="text-[11px] font-bold text-amber-700 dark:text-amber-300">{isAr ? "دعوات قيد التفعيل" : "Invited Seats"}</div>
            <div className="mt-1 text-2xl font-black text-amber-800 dark:text-amber-200">{util.invited_seats}</div>
          </div>
          <div className="rounded-2xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-900 dark:bg-indigo-950/30">
            <div className="text-[11px] font-bold text-indigo-700 dark:text-indigo-300">{isAr ? "المقاعد المتاحة للتعيين" : "Available Seats"}</div>
            <div className="mt-1 text-2xl font-black text-indigo-800 dark:text-indigo-200">{util.available_seats}</div>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="text-[11px] font-bold text-slate-500">{isAr ? "الشهادات المكتسبة" : "Credentials Earned"}</div>
            <div className="mt-1 text-2xl font-black text-teal-700 dark:text-teal-300">{util.total_credentials_earned}</div>
          </div>
        </div>
      )}

      {/* Employee Progress & Credentials Table */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
          <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
            {isAr ? "تقدم الموظفين والشهادات الموثّقة" : "Live Employee Progress & Verifiable Credentials"}
          </h3>
          <span className="text-[11px] font-semibold text-slate-500">
            {isAr
              ? "إلغاء المقعد يحرره لإعادة التعيين مع حفظ 100% من شهادات الموظف السابقة"
              : "Releasing a seat preserves 100% of earned personal certificates"}
          </span>
        </div>
        <table className="w-full text-start text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-extrabold text-slate-600 dark:border-slate-800 dark:bg-slate-800/60 dark:text-slate-300">
            <tr>
              <th className="px-4 py-3 text-start">{isAr ? "الموظف" : "Employee"}</th>
              <th className="px-3 py-3 text-center">{isAr ? "حالة المقعد" : "Seat Status"}</th>
              <th className="px-3 py-3 text-center">{isAr ? "المقررات (مكتمل/مفتوح)" : "Courses"}</th>
              <th className="px-3 py-3 text-center">{isAr ? "متوسط الاختبارات" : "Avg Quiz"}</th>
              <th className="px-3 py-3 text-center">CEFR</th>
              <th className="px-4 py-3 text-start">{isAr ? "الشهادات الموثّقة" : "Earned Credentials"}</th>
              <th className="px-4 py-3 text-end">{isAr ? "إجراء" : "Action"}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {(dashboard?.members || []).map((m) => (
              <tr key={m.id}>
                <td className="px-4 py-3">
                  <div className="font-bold text-slate-900 dark:text-white">{m.member_name}</div>
                  <div className="text-[11px] text-slate-500">{m.member_email}</div>
                </td>
                <td className="px-3 py-3 text-center">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                      m.seat_status === "ACTIVE"
                        ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                        : m.seat_status === "INVITED"
                          ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                          : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                    }`}
                  >
                    {m.seat_status === "ACTIVE"
                      ? isAr
                        ? "نشط"
                        : "ACTIVE"
                      : m.seat_status === "INVITED"
                        ? isAr
                          ? "مدعو"
                          : "INVITED"
                        : isAr
                          ? "محرر / معاد تعيينه"
                          : "RELEASED"}
                  </span>
                </td>
                <td className="px-3 py-3 text-center font-mono font-bold">
                  {m.courses_completed} / {m.courses_started}
                </td>
                <td className="px-3 py-3 text-center font-mono">
                  {m.avg_quiz_score !== null && m.avg_quiz_score !== undefined ? `${m.avg_quiz_score}%` : "—"}
                </td>
                <td className="px-3 py-3 text-center">
                  {m.cefr_level ? (
                    <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-black text-white">
                      {m.cefr_level}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td className="px-4 py-3">
                  {m.credentials.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {m.credentials.map((c) => (
                        <div
                          key={c.id}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-1 text-[10px] font-bold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
                        >
                          <span>{c.cefr_level ? `CEFR ${c.cefr_level}` : c.verification_code}</span>
                          <a
                            href={isAr ? c.pdf_url_ar : c.pdf_url_en}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="underline"
                          >
                            PDF
                          </a>
                          <Link href={`/verify?code=${encodeURIComponent(c.verification_code)}`} className="underline">
                            ✓
                          </Link>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
                <td className="px-4 py-3 text-end">
                  {m.seat_status !== "RELEASED" ? (
                    <button
                      type="button"
                      onClick={() => handleReleaseSeat(m)}
                      className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-bold text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                    >
                      {isAr ? "إلغاء المقعد وإعادة التعيين" : "Release & Reassign"}
                    </button>
                  ) : (
                    <span className="text-[10px] text-slate-400">{m.release_reason || "—"}</span>
                  )}
                </td>
              </tr>
            ))}
            {(dashboard?.members || []).length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  {isAr
                    ? "لم تتم دعوة أي موظف بعد. انقر على 'دعوة موظف / استيراد CSV' لتخصيص المقاعد."
                    : "No team members invited yet. Click 'Invite Employee / CSV' to assign seats."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Add Seats Modal */}
      {addSeatsOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleAddSeats}
            className="w-full max-w-md space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
          >
            <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
              + {isAr ? "إضافة مقاعد إضافية للترخيص" : "Top Up Team License Seats"}
            </h3>
            <div>
              <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "عدد المقاعد الإضافية" : "Additional Seats"}
              </label>
              <input
                type="number"
                min={1}
                max={1000}
                required
                value={addSeatCount}
                onChange={(e) => setAddSeatCount(Number(e.target.value))}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-bold dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "نسبة ضريبة القيمة المضافة VAT %" : "VAT Rate %"}
              </label>
              <input
                type="number"
                step="0.5"
                min={0}
                max={50}
                value={addSeatVat}
                onChange={(e) => setAddSeatVat(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setAddSeatsOpen(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-xl bg-indigo-600 px-5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
              >
                {submitting ? "..." : isAr ? "تأكيد الإضافة" : "Confirm Top-Up"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Invite Single / CSV Modal */}
      {inviteOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleInviteSubmit}
            className="w-full max-w-lg space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr ? "دعوة موظفين وتخصيص مقاعد" : "Invite Employees to Team Seats"}
              </h3>
              <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-bold dark:border-slate-700 dark:bg-slate-800">
                <button
                  type="button"
                  onClick={() => setInviteMode("single")}
                  className={`rounded-md px-2.5 py-1 ${inviteMode === "single" ? "bg-white text-indigo-700 dark:bg-slate-900 dark:text-indigo-300" : ""}`}
                >
                  {isAr ? "دعوة فردية" : "Single"}
                </button>
                <button
                  type="button"
                  onClick={() => setInviteMode("csv")}
                  className={`rounded-md px-2.5 py-1 ${inviteMode === "csv" ? "bg-white text-indigo-700 dark:bg-slate-900 dark:text-indigo-300" : ""}`}
                >
                  {isAr ? "استيراد جماعي CSV" : "Bulk CSV"}
                </button>
              </div>
            </div>

            {inviteMode === "single" ? (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "اسم الموظف الكامل" : "Employee Full Name"}
                  </label>
                  <input
                    required
                    value={singleName}
                    onChange={(e) => setSingleName(e.target.value)}
                    placeholder={isAr ? "مثال: أحمد علي الصالح" : "e.g. Sara Al-Mansoor"}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "البريد الإلكتروني الوظيفي" : "Employee Email"}
                  </label>
                  <input
                    type="email"
                    required
                    value={singleEmail}
                    onChange={(e) => setSingleEmail(e.target.value)}
                    placeholder="employee@company.org"
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>
            ) : (
              <div>
                <label className="block text-xs font-bold text-slate-600 dark:text-slate-300">
                  {isAr ? "ألصق قائمة الموظفين بصيغة: الاسم,البريد الإلكتروني (سطر لكل موظف)" : "Paste CSV rows: name,email (one per line)"}
                </label>
                <textarea
                  rows={6}
                  required
                  value={csvText}
                  onChange={(e) => setCsvText(e.target.value)}
                  placeholder={"Ahmed Ali,ahmed@ministry.gov\nFatima Noor,fatima@ministry.gov"}
                  className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setInviteOpen(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-bold text-white hover:bg-emerald-700"
              >
                {submitting ? "..." : isAr ? "إرسال الدعوة وتخصيص المقعد" : "Send Invite & Assign Seat"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
