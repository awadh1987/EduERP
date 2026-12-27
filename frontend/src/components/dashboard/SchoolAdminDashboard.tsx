"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch, type SchoolLandingData } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextBulkImportExportModal,
  NextPersistentTopbar,
} from "@/components/shared/PhaseE2ToolbarAndModals";
import PhaseE91LandingMotionStudio from "@/components/shared/PhaseE91LandingMotionStudio";
import TenantBillingInfraHub, {
  NextTenantBillingStatusBanner,
} from "@/components/dashboard/TenantBillingInfraHub";
import {
  LiveAcademicGradesPanel,
  LiveApprovalsPanel,
  LiveAttendancePanel,
  LiveCampusLifeModulePanel,
  LiveCurriculaPanel,
  LiveGradebookPanel,
  LiveHrPayrollPanel,
  LiveLibraryInventoryPanel,
  LiveLmsPanel,
  LiveRemoteExamsPanel,
  LiveStudentsPanel,
  LiveTimetablePanel,
  LiveTransportPanel,
} from "@/components/dashboard/LiveModulePanels";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";
import type { NextSubscriptionStatus } from "@/lib/phaseE10CommercialApi";

type ModuleId =
  | "admissions"
  | "students"
  | "academic_grades"
  | "attendance"
  | "timetable"
  | "gradebook"
  | "curricula"
  | "remote_exams"
  | "online_learning"
  | "lms_insights"
  | "approvals"
  | "approval_workflows"
  | "finance"
  | "budget_vs_actual"
  | "shareholders_equity"
  | "hr_payroll"
  | "transport"
  | "library_inventory"
  | "health_counseling"
  | "canteen_wallet"
  | "campus_life_hub"
  | "billing_infra"
  | "branding"
  | "cms"
  | "media"
  | "templates"
  | "backups";

const MODULE_NAV: Array<{
  id: ModuleId;
  group: "academic" | "finance_ops" | "platform";
  label_en: string;
  label_ar: string;
}> = [
  { id: "admissions", group: "academic", label_en: "Admissions & Registration", label_ar: "القبول والتسجيل" },
  { id: "students", group: "academic", label_en: "Student Affairs", label_ar: "شؤون الطلاب" },
  { id: "academic_grades", group: "academic", label_en: "Stages & Grades (K-12–PhD)", label_ar: "المراحل والصفوف" },
  { id: "attendance", group: "academic", label_en: "Attendance", label_ar: "الحضور والغياب" },
  { id: "timetable", group: "academic", label_en: "Timetable", label_ar: "الجدول الدراسي" },
  { id: "gradebook", group: "academic", label_en: "Gradebook", label_ar: "سجل الدرجات" },
  { id: "curricula", group: "academic", label_en: "Curriculum Studio", label_ar: "استوديو المناهج العلمية" },
  { id: "remote_exams", group: "academic", label_en: "Online Exams & Proctoring", label_ar: "الاختبارات عن بُعد والمراقبة" },
  { id: "online_learning", group: "academic", label_en: "E-Learning / LMS", label_ar: "التعليم الإلكتروني" },
  { id: "lms_insights", group: "academic", label_en: "LMS Analytics", label_ar: "تحليلات التعلم الإلكتروني" },
  { id: "approvals", group: "finance_ops", label_en: "Executive Approvals", label_ar: "الاعتمادات التنفيذية" },
  { id: "approval_workflows", group: "finance_ops", label_en: "Approval Workflows", label_ar: "مسارات الاعتماد والحدود" },
  { id: "finance", group: "finance_ops", label_en: "Finance & Receipts", label_ar: "المالية والإيصالات" },
  { id: "budget_vs_actual", group: "finance_ops", label_en: "Budget vs. Actual", label_ar: "الميزانية مقابل الفعلي" },
  { id: "shareholders_equity", group: "finance_ops", label_en: "Partners & Equity", label_ar: "الشركاء وحقوق الملكية" },
  { id: "hr_payroll", group: "finance_ops", label_en: "HR & Payroll", label_ar: "الموارد والرواتب" },
  { id: "transport", group: "finance_ops", label_en: "School Transport", label_ar: "النقل المدرسي" },
  { id: "library_inventory", group: "finance_ops", label_en: "Multi-Scope Libraries", label_ar: "المكتبات متعددة النطاق" },
  { id: "health_counseling", group: "finance_ops", label_en: "Clinic & Counseling", label_ar: "العيادة والإرشاد" },
  { id: "canteen_wallet", group: "finance_ops", label_en: "Wallet & Canteen POS", label_ar: "المحفظة والمقصف" },
  { id: "campus_life_hub", group: "finance_ops", label_en: "Substitutions, Hostel & QA", label_ar: "الاحتياط والسكن والفعاليات والجودة" },
  { id: "billing_infra", group: "platform", label_en: "Billing & Infrastructure", label_ar: "الفوترة والبنية التحتية" },
  { id: "branding", group: "platform", label_en: "Branding & Colors", label_ar: "الهوية والألوان" },
  { id: "cms", group: "platform", label_en: "Website CMS & Motion Studio", label_ar: "إدارة الموقع" },
  { id: "media", group: "platform", label_en: "Media Manager", label_ar: "مدير الوسائط" },
  { id: "templates", group: "platform", label_en: "Notification Templates", label_ar: "قوالب الإشعارات" },
  { id: "backups", group: "platform", label_en: "School Backups", label_ar: "النسخ الاحتياطي" },
];

interface SchoolAdminDashboardProps {
  tenantSlug?: string;
  initialTenantSlug?: string;
  initialLanding?: SchoolLandingData | null;
  initialLandingPage?: SchoolLandingData | null;
  initialLandingMotion?: NextLandingMotionConfig | null;
}

export default function SchoolAdminDashboard({
  tenantSlug,
  initialTenantSlug,
  initialLanding,
  initialLandingPage,
  initialLandingMotion,
}: SchoolAdminDashboardProps) {
  const effectiveLanding = initialLandingPage || initialLanding || undefined;
  const effectiveSlug = tenantSlug || initialTenantSlug;
  const { locale, dir, isAr, brand } = useLocale();
  const [activeModule, setActiveModule] = useState<ModuleId>("admissions");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [activeCampusId, setActiveCampusId] = useState("");
  const [activeYearId, setActiveYearId] = useState("");
  const [billingStatus, setBillingStatus] = useState<NextSubscriptionStatus>("ACTIVE");
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState(0);

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // 1. Admissions live state
  const [applications, setApplications] = useState<Array<Record<string, unknown>>>([]);
  const [loadingApps, setLoadingApps] = useState(false);

  // 2. Finance & Receipts live state
  const [receipts, setReceipts] = useState<Array<Record<string, unknown>>>([]);
  const [invoices, setInvoices] = useState<Array<Record<string, unknown>>>([]);
  const [journals, setJournals] = useState<Array<Record<string, unknown>>>([]);

  // 3. Budget vs Actual live state
  const [budgetLines, setBudgetLines] = useState<Array<Record<string, unknown>>>([]);
  const [budgetForm, setBudgetForm] = useState({
    gl_code: "5100",
    cost_class: "OPEX" as "OPEX" | "CAPEX",
    period_half: "H1" as "H1" | "H2" | "ANNUAL",
    planned_amount: 5000,
    line_description_en: "",
    line_description_ar: "",
  });

  // 4. Shareholders & Equity live state
  const [shareholders, setShareholders] = useState<Array<Record<string, unknown>>>([]);
  const [custodians, setCustodians] = useState<Array<Record<string, unknown>>>([]);

  // 5. Branding form
  const [brandForm, setBrandForm] = useState({
    brand_name_en: brand.brand_name_en,
    brand_name_ar: brand.brand_name_ar,
    primary_color: brand.primary_color,
    secondary_color: brand.secondary_color,
    accent_color: brand.accent_color,
    hide_platform_branding: brand.hide_platform_branding,
  });

  // 6. CMS form (preserves full landing page structure so saving never wipes sections/contact)
  const [cmsData, setCmsData] = useState<SchoolLandingData | null>(effectiveLanding || null);
  const [cmsForm, setCmsForm] = useState({
    hero_title_en: effectiveLanding?.hero_title_en || "",
    hero_title_ar: effectiveLanding?.hero_title_ar || "",
    hero_subtitle_en: effectiveLanding?.hero_subtitle_en || "",
    hero_subtitle_ar: effectiveLanding?.hero_subtitle_ar || "",
    about_en: effectiveLanding?.about_en || "",
    about_ar: effectiveLanding?.about_ar || "",
    admissions_open: effectiveLanding?.admissions_open ?? true,
    contact_phone: effectiveLanding?.contact_json?.phone || "",
    contact_email: effectiveLanding?.contact_json?.email || "",
  });

  // 7. Media manager live state
  const [mediaAssets, setMediaAssets] = useState<Array<Record<string, unknown>>>([]);

  // 8. Templates & Outbox live state
  const [templates, setTemplates] = useState<Array<Record<string, unknown>>>([]);
  const [outboxRows, setOutboxRows] = useState<Array<Record<string, unknown>>>([]);
  const [tplForm, setTplForm] = useState({
    event_code: "ATTENDANCE_ABSENCE",
    channel: "WHATSAPP",
    locale: "ar",
    subject: "",
    body_template: "نود إشعاركم بتغيب الطالب {{student_name}} اليوم {{date}}.",
  });

  // 9. Backups live state
  const [backups, setBackups] = useState<Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; tier?: string }>>([]);

  const refreshApprovalsCount = useCallback(async () => {
    try {
      const res = await clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>(
        "/api/v1/approvals/instances?status=PENDING",
        { locale },
      );
      const list = Array.isArray(res) ? res : res.items || [];
      setPendingApprovalsCount(list.filter((x) => String(x.status) === "PENDING").length);
    } catch {
      setPendingApprovalsCount(0);
    }
  }, [locale]);

  useEffect(() => {
    refreshApprovalsCount();
    clientApiFetch<{ entitlements?: { status?: NextSubscriptionStatus } }>("/api/v1/billing/subscription", { locale })
      .then((res) => {
        if (res?.entitlements?.status) setBillingStatus(res.entitlements.status);
      })
      .catch(() => {});
  }, [locale, refreshApprovalsCount]);

  // Load module-specific data cleanly on tab change
  const loadActiveModuleData = useCallback(async () => {
    setErrorMsg(null);
    if (activeModule === "admissions") {
      setLoadingApps(true);
      try {
        const qs = activeCampusId ? `?campus_id=${encodeURIComponent(activeCampusId)}` : "";
        const rows = await clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/sis/admissions${qs}`, { locale });
        setApplications(Array.isArray(rows) ? rows : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load admissions.");
      } finally {
        setLoadingApps(false);
      }
    } else if (activeModule === "finance") {
      try {
        const [rcp, inv, jr] = await Promise.all([
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/receipts", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/invoices", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/journals", { locale }).catch(() => []),
        ]);
        setReceipts(Array.isArray(rcp) ? rcp : []);
        setInvoices(Array.isArray(inv) ? inv : []);
        setJournals(Array.isArray(jr) ? jr : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load finance data.");
      }
    } else if (activeModule === "budget_vs_actual") {
      try {
        const res = await clientApiFetch<{ lines?: Array<Record<string, unknown>> }>(
          "/api/v1/finance/reports/budget-vs-actual",
          { locale },
        );
        setBudgetLines(Array.isArray(res.lines) ? res.lines : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load budget vs. actual report.");
      }
    } else if (activeModule === "shareholders_equity") {
      try {
        const res = await clientApiFetch<{
          shareholders?: Array<Record<string, unknown>>;
          custodian_clearing?: Array<Record<string, unknown>>;
        }>("/api/v1/finance/equity", { locale });
        setShareholders(Array.isArray(res.shareholders) ? res.shareholders : []);
        setCustodians(Array.isArray(res.custodian_clearing) ? res.custodian_clearing : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load equity ledger.");
      }
    } else if (activeModule === "cms") {
      clientApiFetch<SchoolLandingData>("/api/v1/cms/landing-page", { locale })
        .then((lp) => {
          setCmsData(lp);
          setCmsForm({
            hero_title_en: lp.hero_title_en || "",
            hero_title_ar: lp.hero_title_ar || "",
            hero_subtitle_en: lp.hero_subtitle_en || "",
            hero_subtitle_ar: lp.hero_subtitle_ar || "",
            about_en: lp.about_en || "",
            about_ar: lp.about_ar || "",
            admissions_open: lp.admissions_open ?? true,
            contact_phone: lp.contact_json?.phone || "",
            contact_email: lp.contact_json?.email || "",
          });
        })
        .catch(() => {});
    } else if (activeModule === "media") {
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/cms/media", { locale })
        .then((rows) => setMediaAssets(Array.isArray(rows) ? rows : []))
        .catch((err: unknown) => setErrorMsg(err instanceof Error ? err.message : "Failed to load media assets."));
    } else if (activeModule === "templates") {
      Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/communications/templates", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/communications/outbox", { locale }).catch(() => []),
      ]).then(([tRows, oRows]) => {
        setTemplates(Array.isArray(tRows) ? tRows : []);
        setOutboxRows(Array.isArray(oRows) ? oRows : []);
      });
    } else if (activeModule === "backups") {
      clientApiFetch<{ snapshots?: Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; tier?: string }> }>(
        "/api/v1/system/backups",
        { locale },
      )
        .then((res) => setBackups(Array.isArray(res.snapshots) ? res.snapshots : []))
        .catch((err: unknown) => setErrorMsg(err instanceof Error ? err.message : "Failed to load school backups."));
    }
  }, [activeModule, activeCampusId, locale]);

  useEffect(() => {
    loadActiveModuleData();
  }, [loadActiveModuleData]);

  // Actions
  async function handleReviewApplication(appId: string, nextStatus: "UNDER_REVIEW" | "REJECTED") {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/sis/admissions/${appId}/review`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: nextStatus, notes: `Updated to ${nextStatus}` }),
      });
      setNotice(isAr ? "تم تحديث حالة طلب القبول." : `Application updated to ${nextStatus}.`);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update application.");
    }
  }

  async function handleApproveApplication(appId: string) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/sis/admissions/${appId}/approve`, {
        method: "POST",
        locale,
        body: JSON.stringify({}),
      });
      setNotice(isAr ? "تم اعتماد الطلب وتسجيل الطالب رسمياً." : "Application approved and student enrolled.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to approve application.");
    }
  }

  async function handleVerifyReceipt(receiptId: string, decision: "VERIFIED" | "REJECTED") {
    setNotice(null);
    setErrorMsg(null);
    const apiDecision = decision === "VERIFIED" ? "APPROVE" : "REJECT";
    try {
      await clientApiFetch(`/api/v1/finance/receipts/${receiptId}/verify`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ decision: apiDecision }),
      });
      setNotice(
        decision === "VERIFIED"
          ? isAr
            ? "تم اعتماد الإيصال وترحيل القيد المحاسبي المزدوج إلى دفتر الأستاذ العام."
            : "Receipt verified and balanced double-entry GL journal posted."
          : isAr
            ? "تم رفض الإيصال."
            : "Receipt rejected.",
      );
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Receipt verification failed.");
    }
  }

  async function handleSettleCustodian(entryId: string) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/custodian-clearing/${entryId}/settle`, {
        method: "POST",
        locale,
        body: JSON.stringify({ settlement_gl_code: "1101" }),
      });
      setNotice(isAr ? "تمت تسوية عهدة الشريك بنجاح." : "Custodian clearing entry settled.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Custodian settlement failed.");
    }
  }

  async function handleAddBudgetLine(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/finance/budgets", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: activeCampusId || undefined,
          ...budgetForm,
          planned_amount: Number(budgetForm.planned_amount),
        }),
      });
      setBudgetForm({ ...budgetForm, line_description_en: "", line_description_ar: "" });
      setNotice(isAr ? "تمت إضافة بند الميزانية وحفظه." : "Budget line persisted to PostgreSQL.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save budget line.");
    }
  }

  async function handleSaveBranding(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/branding", {
        method: "PUT",
        locale,
        body: JSON.stringify(brandForm),
      });
      setNotice(isAr ? "تم حفظ الهوية البصرية والألوان في قاعدة البيانات." : "Branding & colors saved to PostgreSQL.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save branding.");
    }
  }

  async function handleUploadBrandAsset(assetType: "logo-light" | "logo-dark" | "favicon" | "touch-icon", file: File | null) {
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await clientApiFetch<{ public_url?: string }>(`/api/v1/branding/assets/${assetType}`, {
        method: "POST",
        locale,
        body: fd,
      });
      setNotice(isAr ? `تم رفع الملف وحفظه: ${res.public_url || assetType}` : `Asset uploaded: ${res.public_url || assetType}`);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Brand asset upload failed.");
    }
  }

  async function handleSaveCms(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/cms/landing-page", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          hero_title_en: cmsForm.hero_title_en.trim() || brand.brand_name_en,
          hero_title_ar: cmsForm.hero_title_ar.trim() || brand.brand_name_ar,
          hero_subtitle_en: cmsForm.hero_subtitle_en.trim() || null,
          hero_subtitle_ar: cmsForm.hero_subtitle_ar.trim() || null,
          about_en: cmsForm.about_en.trim() || null,
          about_ar: cmsForm.about_ar.trim() || null,
          admissions_open: cmsForm.admissions_open,
          sections_json: cmsData?.sections_json || [],
          contact_json: {
            ...(cmsData?.contact_json || {}),
            phone: cmsForm.contact_phone.trim(),
            email: cmsForm.contact_email.trim(),
          },
          is_published: true,
        }),
      });
      setNotice(isAr ? "تم نشر تحديثات موقع المدرسة بنجاح." : "School website CMS saved & published.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save CMS landing page.");
    }
  }

  async function handleUploadMedia(file: File | null) {
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      await clientApiFetch("/api/v1/cms/media/upload?folder=cms", {
        method: "POST",
        locale,
        body: fd,
      });
      setNotice(isAr ? "تم رفع الملف إلى مكتبة الوسائط." : "Media asset uploaded.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Media upload failed.");
    }
  }

  async function handleDeleteMedia(id: string) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/cms/media/${id}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم حذف الملف." : "Media asset deleted.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete media.");
    }
  }

  async function handleSaveTemplate(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/communications/templates", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          event_code: tplForm.event_code,
          channel: tplForm.channel,
          locale: tplForm.locale,
          subject: tplForm.subject || null,
          body_template: tplForm.body_template,
        }),
      });
      setNotice(isAr ? "تم حفظ قالب الإشعار في قاعدة البيانات." : "Notification template persisted.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save template.");
    }
  }

  async function handleTriggerBackup() {
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ message?: string }>("/api/v1/system/backups/trigger", {
        method: "POST",
        locale,
      });
      setNotice(res.message || (isAr ? "تم جدولة نسخة احتياطية مشفرة للمدرسة." : "Encrypted tenant backup scheduled."));
      window.setTimeout(() => void loadActiveModuleData(), 2500);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Backup trigger failed.");
    }
  }

  const currentNav = MODULE_NAV.find((m) => m.id === activeModule) || MODULE_NAV[0];
  const sidebarContent = (
    <div className="flex h-full flex-col overflow-y-auto bg-white p-4 dark:bg-slate-900">
      <div className="mb-4 border-b pb-3 dark:border-white/10">
        <div className="text-sm font-bold" style={{ color: "var(--brand-primary)" }}>
          {isAr ? brand.brand_name_ar : brand.brand_name_en}
        </div>
        <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500">
          <Link href="/" target="_blank" className="hover:underline">{isAr ? "موقع المدرسة ↗" : "Public Site ↗"}</Link>
          <span>·</span>
          <Link href="/portal" className="hover:underline">{isAr ? "بوابة الأسرة" : "Portal"}</Link>
        </div>
      </div>

      {(["academic", "finance_ops", "platform"] as const).map((grp) => (
        <div key={grp} className="mb-4">
          <div className="px-2 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
            {grp === "academic"
              ? isAr ? "الشؤون الأكاديمية" : "Academic"
              : grp === "finance_ops"
                ? isAr ? "المالية والعمليات" : "Finance & Operations"
                : isAr ? "المنصة والإعدادات" : "Platform & Site"}
          </div>
          <div className="space-y-0.5">
            {MODULE_NAV.filter((m) => m.group === grp).map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => {
                  setActiveModule(m.id);
                  setNotice(null);
                  setErrorMsg(null);
                  setMobileMenuOpen(false);
                }}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-start text-xs font-semibold transition ${
                  activeModule === m.id
                    ? "bg-indigo-600 text-white"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                <span>{isAr ? m.label_ar : m.label_en}</span>
                {m.id === "approvals" && pendingApprovalsCount > 0 && (
                  <span className="rounded-full bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );

  return (
    <div dir={dir} className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 border-e border-slate-200 dark:border-white/10 lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile Sidebar Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex bg-slate-900/50 lg:hidden" onClick={() => setMobileMenuOpen(false)}>
          <div className="h-full w-72 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <NextPersistentTopbar
          titleAr={brand.brand_name_ar}
          titleEn={brand.brand_name_en}
          subtitleAr={currentNav.label_ar}
          subtitleEn={currentNav.label_en}
          aiModuleScope={activeModule}
          pendingApprovalsCount={pendingApprovalsCount}
          onOpenApprovals={() => setActiveModule("approvals")}
          activeCampusId={activeCampusId}
          onCampusChange={setActiveCampusId}
          activeYearId={activeYearId}
          onYearChange={setActiveYearId}
          onToggleMobileMenu={() => setMobileMenuOpen((v) => !v)}
          onNavigateModule={(mod) => {
            if (MODULE_NAV.some((m) => m.id === mod)) setActiveModule(mod as ModuleId);
          }}
          extraCommands={MODULE_NAV.map((m) => ({
            id: m.id,
            labelEn: m.label_en,
            labelAr: m.label_ar,
            onRun: () => setActiveModule(m.id),
          }))}
          rightSlot={
            <button
              type="button"
              onClick={() => setImportModalOpen(true)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
            >
              {isAr ? "استيراد / تصدير جماعي" : "Bulk Import / Export"}
            </button>
          }
        />

        <main className="flex-1 space-y-5 p-4 sm:p-6">
          <NextTenantBillingStatusBanner
            status={billingStatus}
            onOpenBilling={() => setActiveModule("billing_infra")}
          />

          <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3 dark:border-white/10">
            <h1 className="text-lg font-extrabold">{isAr ? currentNav.label_ar : currentNav.label_en}</h1>
            <button
              type="button"
              onClick={loadActiveModuleData}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-white/10 dark:bg-slate-900"
            >
              {isAr ? "تحديث البيانات" : "Refresh"}
            </button>
          </div>

          {notice && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
              {notice}
            </div>
          )}
          {errorMsg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
              {errorMsg}
            </div>
          )}

          {/* 1. Admissions */}
          {activeModule === "admissions" && (
            loadingApps ? (
              <div className="text-xs text-slate-500">{isAr ? "جاري تحميل طلبات القبول..." : "Loading admissions queue..."}</div>
            ) : applications.length === 0 ? (
              <div className="rounded-xl border border-dashed bg-white p-8 text-center text-xs text-slate-500 dark:border-white/15 dark:bg-slate-900">
                {isAr
                  ? "لا توجد طلبات قبول إلكترونية حالياً. شارك رابط /apply مع أولياء الأمور لاستقبال الطلبات."
                  : "No admission applications in queue yet. Share /apply with parents to receive applications."}
              </div>
            ) : (
              <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start text-xs">
                  <thead className="border-b bg-slate-50 dark:bg-slate-800">
                    <tr>
                      <th className="px-4 py-3">{isAr ? "رقم الطلب" : "Ref No"}</th>
                      <th className="px-4 py-3">{isAr ? "الطالب" : "Applicant"}</th>
                      <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                      <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {applications.map((a) => (
                      <tr key={String(a.id)}>
                        <td className="px-4 py-2.5 font-mono font-bold">{String(a.application_no)}</td>
                        <td className="px-4 py-2.5 font-semibold">{String(isAr ? a.student_name_ar : a.student_name_en)}</td>
                        <td className="px-4 py-2.5 font-bold">{String(a.status)}</td>
                        <td className="px-4 py-2.5 flex flex-wrap gap-2">
                          {String(a.status) === "APPLIED" && (
                            <button type="button" onClick={() => handleReviewApplication(String(a.id), "UNDER_REVIEW")} className="rounded bg-amber-500 px-2.5 py-1 font-bold text-white">
                              {isAr ? "مراجعة" : "Review"}
                            </button>
                          )}
                          {String(a.status) !== "ENROLLED" && String(a.status) !== "REJECTED" && (
                            <button type="button" onClick={() => handleApproveApplication(String(a.id))} className="rounded bg-emerald-600 px-2.5 py-1 font-bold text-white">
                              {isAr ? "قبول وتسجيل" : "Approve & Enroll"}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}

          {/* 2–12 & 16–21 Delegated Live Panels */}
          {activeModule === "students" && <LiveStudentsPanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "academic_grades" && <LiveAcademicGradesPanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "attendance" && <LiveAttendancePanel />}
          {activeModule === "timetable" && <LiveTimetablePanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "gradebook" && <LiveGradebookPanel />}
          {activeModule === "curricula" && <LiveCurriculaPanel />}
          {activeModule === "remote_exams" && <LiveRemoteExamsPanel />}
          {activeModule === "online_learning" && <LiveLmsPanel mode="studio" campusId={activeCampusId} />}
          {activeModule === "lms_insights" && <LiveLmsPanel mode="insights" />}
          {activeModule === "approvals" && <LiveApprovalsPanel mode="inbox" onApprovalsChanged={refreshApprovalsCount} />}
          {activeModule === "approval_workflows" && <LiveApprovalsPanel mode="workflows" />}

          {/* 13. Finance & Receipts */}
          {activeModule === "finance" && (
            <div className="space-y-5 text-xs">
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <h2 className="font-bold">{isAr ? `سندات القبض والإيصالات (${receipts.length})` : `Payment Receipts (${receipts.length})`}</h2>
                {receipts.length === 0 ? (
                  <div className="mt-3 text-slate-400">
                    {isAr ? "لا توجد إيصالات دفع مسجلة بعد." : "No payment receipts recorded yet."}
                  </div>
                ) : (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-start">
                      <thead className="border-b bg-slate-50 dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-2">{isAr ? "رقم الإيصال" : "Receipt No"}</th>
                          <th className="px-3 py-2">{isAr ? "الطالب" : "Student"}</th>
                          <th className="px-3 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                          <th className="px-3 py-2">{isAr ? "الطريقة / المرجع" : "Method / Ref"}</th>
                          <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                          <th className="px-3 py-2">{isAr ? "إجراء" : "Action"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/5">
                        {receipts.map((r) => (
                          <tr key={String(r.id)}>
                            <td className="px-3 py-2 font-mono font-bold">{String(r.receipt_no)}</td>
                            <td className="px-3 py-2">{String(isAr ? r.student_name_ar : r.student_name_en) || "—"}</td>
                            <td className="px-3 py-2 font-mono font-bold">{String(r.amount)} {String(r.currency_code || "")}</td>
                            <td className="px-3 py-2">{String(r.payment_method)} · {String(r.external_reference || "—")}</td>
                            <td className="px-3 py-2 font-bold">{String(r.verification_status)}</td>
                            <td className="px-3 py-2 flex gap-2">
                              {String(r.verification_status) === "PENDING_VERIFICATION" && (
                                <>
                                  <button type="button" onClick={() => handleVerifyReceipt(String(r.id), "VERIFIED")} className="rounded bg-emerald-600 px-2.5 py-1 font-bold text-white">
                                    {isAr ? "اعتماد وترحيل GL" : "Verify & Post GL"}
                                  </button>
                                  <button type="button" onClick={() => handleVerifyReceipt(String(r.id), "REJECTED")} className="rounded bg-rose-600 px-2.5 py-1 font-bold text-white">
                                    {isAr ? "رفض" : "Reject"}
                                  </button>
                                </>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `فواتير الطلاب (${invoices.length})` : `Student Invoices (${invoices.length})`}</div>
                  {invoices.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد فواتير." : "No student invoices yet."}</p> : (
                    <ul className="mt-2 space-y-1.5">{invoices.slice(0, 20).map((inv) => <li key={String(inv.id)} className="flex justify-between rounded border p-2 dark:border-white/10"><span className="font-mono font-bold">{String(inv.invoice_no)}</span><span>{String(inv.net_amount)} {String(inv.currency_code)} ({String(inv.status)})</span></li>)}</ul>
                  )}
                </div>
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `قيود دفتر الأستاذ العام (${journals.length})` : `Recent GL Journals (${journals.length})`}</div>
                  {journals.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد قيود يومية بعد." : "No GL journal entries posted yet."}</p> : (
                    <ul className="mt-2 space-y-1.5">{journals.slice(0, 20).map((j) => <li key={String(j.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(j.entry_no)}</strong> — {String(j.description || j.reference_type)} ({String(j.status)})</li>)}</ul>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* 14. Budget vs Actual */}
          {activeModule === "budget_vs_actual" && (
            <div className="space-y-4 text-xs">
              <form onSubmit={handleAddBudgetLine} className="grid gap-2 rounded-xl border bg-white p-4 sm:grid-cols-6 dark:border-white/10 dark:bg-slate-900">
                <input required value={budgetForm.gl_code} onChange={(e) => setBudgetForm({ ...budgetForm, gl_code: e.target.value })} placeholder="GL Code (5100)" className="rounded-lg border px-2 py-2 font-mono dark:bg-slate-950" />
                <select value={budgetForm.cost_class} onChange={(e) => setBudgetForm({ ...budgetForm, cost_class: e.target.value as "OPEX" | "CAPEX" })} className="rounded-lg border px-2 py-2 dark:bg-slate-950">
                  <option value="OPEX">OPEX</option>
                  <option value="CAPEX">CAPEX</option>
                </select>
                <input required type="number" value={budgetForm.planned_amount} onChange={(e) => setBudgetForm({ ...budgetForm, planned_amount: Number(e.target.value) })} placeholder="Planned Amount" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
                <input required value={budgetForm.line_description_en} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_en: e.target.value })} placeholder="Description (EN)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
                <input required dir="rtl" value={budgetForm.line_description_ar} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_ar: e.target.value })} placeholder="الوصف (عربي)" className="rounded-lg border px-2 py-2 dark:bg-slate-950" />
                <button type="submit" className="rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white">{isAr ? "+ إضافة بند ميزانية" : "+ Add Budget Line"}</button>
              </form>
              {budgetLines.length === 0 ? (
                <div className="rounded-xl border border-dashed bg-white p-8 text-center text-slate-500 dark:border-white/15 dark:bg-slate-900">
                  {isAr ? "لا توجد بنود ميزانية مسجلة بعد." : "No budget lines defined yet."}
                </div>
              ) : (
                <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start">
                    <thead className="border-b bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="px-4 py-2.5">GL</th>
                        <th className="px-4 py-2.5">{isAr ? "البند" : "Line"}</th>
                        <th className="px-4 py-2.5">{isAr ? "المخطط" : "Budget"}</th>
                        <th className="px-4 py-2.5">{isAr ? "الفعلي" : "Actual"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {budgetLines.map((b, i) => (
                        <tr key={i}>
                          <td className="px-4 py-2 font-mono font-bold">{String(b.gl_code)}</td>
                          <td className="px-4 py-2">{String(isAr ? b.line_description_ar || b.gl_name_ar : b.line_description_en || b.gl_name_en)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.budget_yer ?? b.planned_amount ?? 0)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.actual_yer ?? b.actual_amount ?? 0)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* 15. Shareholders & Equity */}
          {activeModule === "shareholders_equity" && (
            <div className="grid gap-4 md:grid-cols-2 text-xs">
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="font-bold">{isAr ? `الشركاء وحقوق الملكية (${shareholders.length})` : `Shareholders & Equity (${shareholders.length})`}</div>
                {shareholders.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا يوجد شركاء مسجلون." : "No shareholders recorded yet."}</p> : (
                  <ul className="mt-2 space-y-1.5">{shareholders.map((sh) => <li key={String(sh.id)} className="flex justify-between rounded border p-2 dark:border-white/10"><span>{String(isAr ? sh.partner_name_ar : sh.partner_name_en)}</span><strong>{String(sh.ownership_percentage)}%</strong></li>)}</ul>
                )}
              </div>
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="font-bold">{isAr ? `تصفية عهد الشركاء (${custodians.length})` : `Custodian Clearing (${custodians.length})`}</div>
                {custodians.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد عهد مفتوحة." : "No custodian clearing entries."}</p> : (
                  <ul className="mt-2 space-y-1.5">
                    {custodians.map((c) => (
                      <li key={String(c.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                        <span>{String(isAr ? c.custodian_name_ar : c.custodian_name_en)} · {String(c.open_balance_yer)}</span>
                        {String(c.status) !== "SETTLED" && (
                          <button type="button" onClick={() => handleSettleCustodian(String(c.id))} className="rounded bg-indigo-600 px-2.5 py-1 font-bold text-white">
                            {isAr ? "تسوية GL 1101" : "Settle GL 1101"}
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {activeModule === "hr_payroll" && <LiveHrPayrollPanel campusId={activeCampusId} />}
          {activeModule === "transport" && <LiveTransportPanel campusId={activeCampusId} />}
          {activeModule === "library_inventory" && <LiveLibraryInventoryPanel campusId={activeCampusId} />}
          {activeModule === "health_counseling" && <LiveCampusLifeModulePanel mode="health_counseling" campusId={activeCampusId} />}
          {activeModule === "canteen_wallet" && <LiveCampusLifeModulePanel mode="canteen_wallet" campusId={activeCampusId} />}
          {activeModule === "campus_life_hub" && <LiveCampusLifeModulePanel mode="campus_life_hub" campusId={activeCampusId} />}

          {/* 22. Billing & Infrastructure */}
          {activeModule === "billing_infra" && (
            <TenantBillingInfraHub
              subscriptionStatus={billingStatus}
              onSubscriptionStatusChange={setBillingStatus}
            />
          )}

          {/* 23. Branding & Colors */}
          {activeModule === "branding" && (
            <form onSubmit={handleSaveBranding} className="space-y-4 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="grid gap-3 sm:grid-cols-2">
                <input value={brandForm.brand_name_en} onChange={(e) => setBrandForm({ ...brandForm, brand_name_en: e.target.value })} placeholder="School Name (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                <input dir="rtl" value={brandForm.brand_name_ar} onChange={(e) => setBrandForm({ ...brandForm, brand_name_ar: e.target.value })} placeholder="اسم المدرسة (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                  <span>Primary</span>
                  <input type="color" value={brandForm.primary_color} onChange={(e) => setBrandForm({ ...brandForm, primary_color: e.target.value })} />
                </label>
                <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                  <span>Secondary</span>
                  <input type="color" value={brandForm.secondary_color} onChange={(e) => setBrandForm({ ...brandForm, secondary_color: e.target.value })} />
                </label>
                <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                  <span>Accent</span>
                  <input type="color" value={brandForm.accent_color} onChange={(e) => setBrandForm({ ...brandForm, accent_color: e.target.value })} />
                </label>
              </div>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={brandForm.hide_platform_branding} onChange={(e) => setBrandForm({ ...brandForm, hide_platform_branding: e.target.checked })} />
                <span>{isAr ? "إخفاء علامة المنصة (الهوية البيضاء)" : "Hide platform branding (White-Label)"}</span>
              </label>
              <div className="grid gap-3 sm:grid-cols-4">
                {(["logo-light", "logo-dark", "favicon", "touch-icon"] as const).map((slot) => (
                  <label key={slot} className="cursor-pointer rounded-lg border border-dashed p-3 text-center">
                    <div className="font-bold">{slot}</div>
                    <input type="file" accept="image/*" onChange={(e) => void handleUploadBrandAsset(slot, e.target.files?.[0] || null)} className="hidden" />
                  </label>
                ))}
              </div>
              <button type="submit" className="rounded-lg bg-indigo-600 px-5 py-2 font-bold text-white">
                {isAr ? "حفظ الهوية والألوان" : "Save Branding & Colors"}
              </button>
            </form>
          )}

          {/* 24. Website CMS & Landing Motion Studio */}
          {activeModule === "cms" && (
            <div className="space-y-6">
              <form onSubmit={handleSaveCms} className="space-y-3 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="text-sm font-bold">{isAr ? "إعدادات الصفحة الرئيسية للمدرسة" : "School Landing Page Content"}</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input value={cmsForm.hero_title_en} onChange={(e) => setCmsForm({ ...cmsForm, hero_title_en: e.target.value })} placeholder="Hero Title (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input dir="rtl" value={cmsForm.hero_title_ar} onChange={(e) => setCmsForm({ ...cmsForm, hero_title_ar: e.target.value })} placeholder="العنوان الرئيسي (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <textarea value={cmsForm.about_en} onChange={(e) => setCmsForm({ ...cmsForm, about_en: e.target.value })} placeholder="About (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <textarea dir="rtl" value={cmsForm.about_ar} onChange={(e) => setCmsForm({ ...cmsForm, about_ar: e.target.value })} placeholder="عن المدرسة (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input value={cmsForm.contact_phone} onChange={(e) => setCmsForm({ ...cmsForm, contact_phone: e.target.value })} placeholder="Contact Phone" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                  <input value={cmsForm.contact_email} onChange={(e) => setCmsForm({ ...cmsForm, contact_email: e.target.value })} placeholder="Contact Email" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                </div>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={cmsForm.admissions_open} onChange={(e) => setCmsForm({ ...cmsForm, admissions_open: e.target.checked })} />
                  <span>{isAr ? "فتح باب القبول والتسجيل الإلكتروني (/apply)" : "Enable Online Admissions (/apply)"}</span>
                </label>
                <button type="submit" className="rounded-lg bg-indigo-600 px-5 py-2 font-bold text-white">
                  {isAr ? "حفظ ونشر الموقع" : "Save & Publish Landing Page"}
                </button>
              </form>
              <PhaseE91LandingMotionStudio
                scope="tenant"
                initialConfig={initialLandingMotion || undefined}
                tenantSlug={effectiveSlug}
              />
            </div>
          )}

          {/* 25. Media Manager */}
          {activeModule === "media" && (
            <div className="space-y-4 text-xs">
              <label className="block cursor-pointer rounded-xl border-2 border-dashed border-slate-300 bg-white p-6 text-center dark:border-white/15 dark:bg-slate-900">
                <div className="font-bold">{isAr ? "اضغط لرفع ملف جديد (PNG/JPG/WebP/SVG/PDF ≤ 10MB)" : "Click to upload media file (PNG/JPG/WebP/SVG/PDF ≤ 10MB)"}</div>
                <input type="file" onChange={(e) => void handleUploadMedia(e.target.files?.[0] || null)} className="hidden" />
              </label>
              {mediaAssets.length === 0 ? (
                <div className="rounded-xl border border-dashed bg-white p-8 text-center text-slate-500 dark:border-white/15 dark:bg-slate-900">
                  {isAr ? "مكتبة الوسائط فارغة. ارفع أول ملف من الأعلى." : "Media library is empty. Upload your first file above."}
                </div>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {mediaAssets.map((m) => (
                    <div key={String(m.id)} className="flex items-center justify-between rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
                      <div className="min-w-0">
                        <div className="truncate font-bold">{String(m.original_filename)}</div>
                        <a href={String(m.public_url)} target="_blank" rel="noreferrer" className="block truncate font-mono text-[11px] text-indigo-600 hover:underline">
                          {String(m.public_url)}
                        </a>
                      </div>
                      <button type="button" onClick={() => handleDeleteMedia(String(m.id))} className="ms-2 shrink-0 text-rose-600 hover:underline">
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* 26. Notification Templates & Outbox */}
          {activeModule === "templates" && (
            <div className="space-y-4 text-xs">
              <form onSubmit={handleSaveTemplate} className="space-y-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="grid gap-2 sm:grid-cols-3">
                  <input required value={tplForm.event_code} onChange={(e) => setTplForm({ ...tplForm, event_code: e.target.value.toUpperCase() })} placeholder="EVENT_CODE" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                  <select value={tplForm.channel} onChange={(e) => setTplForm({ ...tplForm, channel: e.target.value })} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
                    <option value="WHATSAPP">WHATSAPP</option>
                    <option value="SMS">SMS</option>
                    <option value="EMAIL">EMAIL</option>
                  </select>
                  <select value={tplForm.locale} onChange={(e) => setTplForm({ ...tplForm, locale: e.target.value })} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
                    <option value="ar">ar</option>
                    <option value="en">en</option>
                  </select>
                </div>
                <textarea required rows={3} value={tplForm.body_template} onChange={(e) => setTplForm({ ...tplForm, body_template: e.target.value })} className="w-full rounded-lg border p-2 dark:bg-slate-950" />
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white">
                  {isAr ? "حفظ القالب" : "Save Template"}
                </button>
              </form>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `القوالب المحفوظة (${templates.length})` : `Saved Templates (${templates.length})`}</div>
                  {templates.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد قوالب محفوظة." : "No templates saved yet."}</p> : (
                    <ul className="mt-2 space-y-1.5">{templates.map((t, i) => <li key={i} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(t.event_code)}</strong> ({String(t.channel)}/{String(t.locale)})</li>)}</ul>
                  )}
                </div>
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `صندوق الصادر Outbox (${outboxRows.length})` : `Notification Outbox (${outboxRows.length})`}</div>
                  {outboxRows.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "صندوق الصادر فارغ." : "Outbox is empty."}</p> : (
                    <ul className="mt-2 space-y-1.5">{outboxRows.slice(0, 15).map((o) => <li key={String(o.id)} className="rounded border p-2 dark:border-white/10"><span className="font-mono">{String(o.channel)} → {String(o.recipient)}</span> · <strong>{String(o.status)}</strong></li>)}</ul>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* 27. School Backups */}
          {activeModule === "backups" && (
            <div className="space-y-4 text-xs">
              <div className="flex justify-end">
                <button type="button" onClick={handleTriggerBackup} className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:opacity-90">
                  {isAr ? "إنشاء نسخة احتياطية مشفرة الآن" : "Trigger Encrypted School Backup"}
                </button>
              </div>
              {backups.length === 0 ? (
                <div className="rounded-xl border border-dashed bg-white p-8 text-center text-slate-500 dark:border-white/15 dark:bg-slate-900">
                  {isAr ? "لا توجد نسخ احتياطية محفوظة بعد. اضغط على الزر أعلاه لإنشاء أول نسخة." : "No school backups found yet. Click above to trigger your first backup."}
                </div>
              ) : (
                <div className="space-y-2">
                  {backups.map((b) => (
                    <div key={b.bundle_name} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div>
                        <div className="font-mono font-bold">{b.bundle_name}</div>
                        <div className="text-slate-500">{b.size_mb} MB · {b.created_at_utc || "—"}</div>
                      </div>
                      <a
                        href={`/api/v1/system/backups/${encodeURIComponent(b.bundle_name)}/download`}
                        className="rounded-lg border px-3 py-1.5 font-semibold text-indigo-600 hover:bg-indigo-50"
                      >
                        {isAr ? "تحميل (.tar.gz)" : "Download (.tar.gz)"}
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </main>
      </div>

      <NextBulkImportExportModal isOpen={importModalOpen} onClose={() => setImportModalOpen(false)} />
    </div>
  );
}
