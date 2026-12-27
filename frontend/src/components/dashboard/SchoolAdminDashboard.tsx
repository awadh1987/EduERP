"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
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
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
} from "@/components/shared/CrudPrimitives";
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
  const [modalBusy, setModalBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deletingItem, setDeletingItem] = useState<{ url: string; label: string } | null>(null);

  // 1. Admissions CRUD state
  const [applications, setApplications] = useState<Array<Record<string, unknown>>>([]);
  const [loadingApps, setLoadingApps] = useState(false);
  const [appSearch, setAppSearch] = useState("");
  const [appStatusFilter, setAppStatusFilter] = useState("");
  const [appModalOpen, setAppModalOpen] = useState(false);
  const [editingApp, setEditingApp] = useState<Record<string, unknown> | null>(null);
  const [appForm, setAppForm] = useState({
    student_name_en: "",
    student_name_ar: "",
    date_of_birth: "2015-01-15",
    gender: "MALE" as "MALE" | "FEMALE",
    guardian_name_en: "",
    guardian_name_ar: "",
    guardian_phone: "",
    guardian_email: "",
  });

  // 2. Finance & Receipts + Fee Structures + Invoices CRUD state
  const [financeTab, setFinanceTab] = useState<"receipts" | "fees" | "invoices" | "journals">("receipts");
  const [receipts, setReceipts] = useState<Array<Record<string, unknown>>>([]);
  const [feeStructures, setFeeStructures] = useState<Array<Record<string, unknown>>>([]);
  const [invoices, setInvoices] = useState<Array<Record<string, unknown>>>([]);
  const [journals, setJournals] = useState<Array<Record<string, unknown>>>([]);
  const [studentsForFinance, setStudentsForFinance] = useState<Array<Record<string, unknown>>>([]);
  const [financeSearch, setFinanceSearch] = useState("");
  const [feeModalOpen, setFeeModalOpen] = useState(false);
  const [editingFee, setEditingFee] = useState<Record<string, unknown> | null>(null);
  const [feeForm, setFeeForm] = useState({ fee_category: "TUITION", name_en: "", name_ar: "", amount: 500, is_mandatory: true });
  const [invModalOpen, setInvModalOpen] = useState(false);
  const [invForm, setInvForm] = useState({ student_id: "", gross_amount: 500, due_date: new Date().toISOString().slice(0, 10) });

  // 3. Budget vs Actual CRUD state
  const [budgetLines, setBudgetLines] = useState<Array<Record<string, unknown>>>([]);
  const [budgetSearch, setBudgetSearch] = useState("");
  const [budgetModalOpen, setBudgetModalOpen] = useState(false);
  const [editingBudget, setEditingBudget] = useState<Record<string, unknown> | null>(null);
  const [budgetForm, setBudgetForm] = useState({
    gl_code: "5100",
    cost_class: "OPEX" as "OPEX" | "CAPEX",
    period_half: "H1" as "H1" | "H2" | "ANNUAL",
    planned_amount: 5000,
    line_description_en: "",
    line_description_ar: "",
  });

  // 4. Shareholders & Equity CRUD state
  const [shareholders, setShareholders] = useState<Array<Record<string, unknown>>>([]);
  const [custodians, setCustodians] = useState<Array<Record<string, unknown>>>([]);
  const [shSearch, setShSearch] = useState("");
  const [shModalOpen, setShModalOpen] = useState(false);
  const [editingSh, setEditingSh] = useState<Record<string, unknown> | null>(null);
  const [shForm, setShForm] = useState({
    partner_code: "",
    partner_name_en: "",
    partner_name_ar: "",
    ownership_pct: 25,
    capital_amount: 10000,
    currency_code: "USD",
    notes: "",
  });

  // 5. Branding form
  const [brandForm, setBrandForm] = useState({
    brand_name_en: brand.brand_name_en,
    brand_name_ar: brand.brand_name_ar,
    primary_color: brand.primary_color,
    secondary_color: brand.secondary_color,
    accent_color: brand.accent_color,
    hide_platform_branding: brand.hide_platform_branding,
  });

  // 6. CMS form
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

  // 7. Media manager state
  const [mediaAssets, setMediaAssets] = useState<Array<Record<string, unknown>>>([]);
  const [mediaSearch, setMediaSearch] = useState("");

  // 8. Notification Templates & Outbox CRUD state
  const [templates, setTemplates] = useState<Array<Record<string, unknown>>>([]);
  const [outboxRows, setOutboxRows] = useState<Array<Record<string, unknown>>>([]);
  const [tplSearch, setTplSearch] = useState("");
  const [tplModalOpen, setTplModalOpen] = useState(false);
  const [editingTpl, setEditingTpl] = useState<Record<string, unknown> | null>(null);
  const [tplForm, setTplForm] = useState({
    event_code: "ATTENDANCE_ABSENCE",
    channel: "WHATSAPP",
    subject_en: "",
    subject_ar: "",
    body_en: "Your child {{student_name}} was marked absent on {{date}}.",
    body_ar: "نود إشعاركم بتغيب الطالب {{student_name}} اليوم {{date}}.",
    is_active: true,
  });

  // 9. Backups state
  const [backups, setBackups] = useState<Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; tier?: string }>>([]);

  const resolveCampusYear = useCallback(async () => {
    let cid = activeCampusId || undefined;
    let yid = activeYearId || undefined;
    if (!cid) {
      const c = await clientApiFetch<Array<{ id: string }>>("/api/v1/campuses", { locale }).catch(() => []);
      if (Array.isArray(c) && c[0]?.id) cid = String(c[0].id);
    }
    if (!yid) {
      const y = await clientApiFetch<Array<{ id: string; is_current?: boolean }>>("/api/v1/academics/years", { locale }).catch(() => []);
      if (Array.isArray(y) && y.length > 0) yid = String((y.find((x) => x.is_current) || y[0]).id);
    }
    return { cid, yid };
  }, [activeCampusId, activeYearId, locale]);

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
        const [rcp, fees, inv, jr, stu] = await Promise.all([
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/receipts", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/fee-structures", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/invoices", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>>>("/api/v1/finance/journals", { locale }).catch(() => []),
          clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/sis/students", { locale }).catch(() => []),
        ]);
        setReceipts(Array.isArray(rcp) ? rcp : []);
        setFeeStructures(Array.isArray(fees) ? fees : []);
        setInvoices(Array.isArray(inv) ? inv : []);
        setJournals(Array.isArray(jr) ? jr : []);
        const sList = Array.isArray(stu) ? stu : stu.items || [];
        setStudentsForFinance(sList);
        if (sList[0]?.id) setInvForm((f) => (f.student_id ? f : { ...f, student_id: String(sList[0].id) }));
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load finance data.");
      }
    } else if (activeModule === "budget_vs_actual") {
      try {
        const res = await clientApiFetch<{ lines?: Array<Record<string, unknown>> }>("/api/v1/finance/reports/budget-vs-actual", { locale });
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

  // Shared Delete Confirm Handler
  async function handleConfirmDelete() {
    if (!deletingItem) return;
    setModalBusy(true);
    try {
      await clientApiFetch(deletingItem.url, { method: "DELETE", locale });
      setDeletingItem(null);
      setNotice(isAr ? "تم حذف السجل بنجاح." : "Record deleted successfully.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeletingItem(null);
    } finally {
      setModalBusy(false);
    }
  }

  // Admissions CRUD
  const filteredApps = useMemo(() => {
    const q = appSearch.trim().toLowerCase();
    return applications.filter((a) => {
      if (appStatusFilter && String(a.status || "") !== appStatusFilter) return false;
      if (!q) return true;
      return (
        String(a.application_no || "").toLowerCase().includes(q) ||
        String(a.student_name_en || "").toLowerCase().includes(q) ||
        String(a.student_name_ar || "").toLowerCase().includes(q)
      );
    });
  }, [applications, appSearch, appStatusFilter]);

  async function handleSaveApplicant() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingApp) {
        await clientApiFetch(`/api/v1/sis/admissions/${String(editingApp.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            student_name_en: appForm.student_name_en.trim(),
            student_name_ar: appForm.student_name_ar.trim(),
            guardian_name_en: appForm.guardian_name_en.trim() || undefined,
            guardian_phone: appForm.guardian_phone.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم تحديث طلب القبول." : "Admission application updated.");
      } else {
        await clientApiFetch("/api/v1/public/admissions", {
          method: "POST",
          locale,
          body: JSON.stringify({
            student_name_en: appForm.student_name_en.trim(),
            student_name_ar: appForm.student_name_ar.trim(),
            date_of_birth: appForm.date_of_birth,
            gender: appForm.gender,
            guardian_name_en: appForm.guardian_name_en.trim() || appForm.student_name_en.trim(),
            guardian_name_ar: appForm.guardian_name_ar.trim() || appForm.student_name_ar.trim(),
            guardian_phone: appForm.guardian_phone.trim() || "+967770000000",
            guardian_email: appForm.guardian_email.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم تسجيل طلب القبول الجديد." : "New admission application submitted.");
      }
      setAppModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save admission application.");
    } finally {
      setModalBusy(false);
    }
  }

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
      await clientApiFetch(`/api/v1/sis/admissions/${appId}/approve`, { method: "POST", locale, body: JSON.stringify({}) });
      setNotice(isAr ? "تم اعتماد الطلب وتسجيل الطالب رسمياً." : "Application approved and student enrolled.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to approve application.");
    }
  }

  // Finance CRUD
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

  async function handleSaveFeeStructure() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingFee) {
        await clientApiFetch(`/api/v1/finance/fee-structures/${String(editingFee.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: feeForm.name_en.trim(),
            name_ar: feeForm.name_ar.trim(),
            amount: Number(feeForm.amount),
            is_mandatory: feeForm.is_mandatory,
          }),
        });
        setNotice(isAr ? "تم تحديث خطة الرسوم." : "Fee structure updated.");
      } else {
        const { cid, yid } = await resolveCampusYear();
        await clientApiFetch("/api/v1/finance/fee-structures", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: cid,
            academic_year_id: yid,
            fee_category: feeForm.fee_category,
            name_en: feeForm.name_en.trim(),
            name_ar: feeForm.name_ar.trim(),
            amount: Number(feeForm.amount),
            is_mandatory: feeForm.is_mandatory,
          }),
        });
        setNotice(isAr ? "تم إنشاء خطة الرسوم وحفظها." : "Fee structure created.");
      }
      setFeeModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save fee structure.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleIssueInvoice() {
    setModalBusy(true);
    setModalErr(null);
    try {
      const { cid, yid } = await resolveCampusYear();
      await clientApiFetch("/api/v1/finance/invoices", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: invForm.student_id,
          campus_id: cid,
          academic_year_id: yid,
          gross_amount: Number(invForm.gross_amount),
          due_date: invForm.due_date,
        }),
      });
      setInvModalOpen(false);
      setNotice(isAr ? "تم إصدار الفاتورة للطالب." : "Student invoice issued.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to issue invoice.");
    } finally {
      setModalBusy(false);
    }
  }

  // Budgets CRUD
  async function handleSaveBudgetLine() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingBudget?.id) {
        await clientApiFetch(`/api/v1/finance/budgets/${String(editingBudget.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            planned_amount: Number(budgetForm.planned_amount),
            line_description_en: budgetForm.line_description_en.trim(),
            line_description_ar: budgetForm.line_description_ar.trim(),
            cost_class: budgetForm.cost_class,
          }),
        });
        setNotice(isAr ? "تم تعديل بند الميزانية." : "Budget line updated.");
      } else {
        await clientApiFetch("/api/v1/finance/budgets", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: activeCampusId || undefined,
            ...budgetForm,
            planned_amount: Number(budgetForm.planned_amount),
          }),
        });
        setNotice(isAr ? "تمت إضافة بند الميزانية وحفظه." : "Budget line persisted to PostgreSQL.");
      }
      setBudgetModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save budget line.");
    } finally {
      setModalBusy(false);
    }
  }

  // Shareholders CRUD
  async function handleSaveShareholder() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingSh) {
        await clientApiFetch(`/api/v1/finance/equity/shareholders/${String(editingSh.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            partner_name_en: shForm.partner_name_en.trim(),
            partner_name_ar: shForm.partner_name_ar.trim(),
            ownership_pct: Number(shForm.ownership_pct),
            capital_amount: Number(shForm.capital_amount),
            notes: shForm.notes.trim() || null,
          }),
        });
        setNotice(isAr ? "تم تحديث بيانات الشريك." : "Shareholder updated.");
      } else {
        await clientApiFetch("/api/v1/finance/equity/shareholders", {
          method: "POST",
          locale,
          body: JSON.stringify({
            partner_code: shForm.partner_code.trim().toUpperCase(),
            partner_name_en: shForm.partner_name_en.trim(),
            partner_name_ar: shForm.partner_name_ar.trim(),
            ownership_pct: Number(shForm.ownership_pct),
            capital_amount: Number(shForm.capital_amount),
            currency_code: shForm.currency_code,
            notes: shForm.notes.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم إضافة الشريك إلى سجل الملكية." : "Shareholder added.");
      }
      setShModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save shareholder.");
    } finally {
      setModalBusy(false);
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

  // Branding, CMS, Media, Templates, Backups
  async function handleSaveBranding(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/branding", { method: "PUT", locale, body: JSON.stringify(brandForm) });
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
      const res = await clientApiFetch<{ public_url?: string }>(`/api/v1/branding/assets/${assetType}`, { method: "POST", locale, body: fd });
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
      await clientApiFetch("/api/v1/cms/media/upload?folder=cms", { method: "POST", locale, body: fd });
      setNotice(isAr ? "تم رفع الملف إلى مكتبة الوسائط." : "Media asset uploaded.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Media upload failed.");
    }
  }

  async function handleSaveTemplate() {
    setModalBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/communications/templates", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          event_code: tplForm.event_code.trim().toUpperCase(),
          channel: tplForm.channel,
          subject_en: tplForm.subject_en.trim() || null,
          subject_ar: tplForm.subject_ar.trim() || null,
          body_en: tplForm.body_en.trim(),
          body_ar: tplForm.body_ar.trim(),
          is_active: tplForm.is_active,
        }),
      });
      setTplModalOpen(false);
      setNotice(isAr ? "تم حفظ قالب الإشعار في قاعدة البيانات." : "Notification template persisted.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save template.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleTriggerBackup() {
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ message?: string }>("/api/v1/system/backups/trigger", { method: "POST", locale });
      setNotice(res.message || (isAr ? "تم جدولة نسخة احتياطية مشفرة للمدرسة." : "Encrypted tenant backup scheduled."));
      window.setTimeout(() => void loadActiveModuleData(), 2500);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Backup trigger failed.");
    }
  }

  const filteredBudgets = useMemo(() => {
    const q = budgetSearch.trim().toLowerCase();
    return budgetLines.filter((b) => !q || JSON.stringify(b).toLowerCase().includes(q));
  }, [budgetLines, budgetSearch]);

  const filteredShareholders = useMemo(() => {
    const q = shSearch.trim().toLowerCase();
    return shareholders.filter((s) => !q || JSON.stringify(s).toLowerCase().includes(q));
  }, [shareholders, shSearch]);

  const filteredMedia = useMemo(() => {
    const q = mediaSearch.trim().toLowerCase();
    return mediaAssets.filter((m) => !q || String(m.original_filename || "").toLowerCase().includes(q));
  }, [mediaAssets, mediaSearch]);

  const filteredTemplates = useMemo(() => {
    const q = tplSearch.trim().toLowerCase();
    return templates.filter((t) => !q || JSON.stringify(t).toLowerCase().includes(q));
  }, [templates, tplSearch]);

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
      <aside className="hidden w-64 shrink-0 border-e border-slate-200 dark:border-white/10 lg:block">
        {sidebarContent}
      </aside>

      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex bg-slate-900/50 lg:hidden" onClick={() => setMobileMenuOpen(false)}>
          <div className="h-full w-72 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            {sidebarContent}
          </div>
        </div>
      )}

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

          {/* 1. Admissions CRUD */}
          {activeModule === "admissions" && (
            <div className="space-y-4">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "طلبات القبول والتسجيل" : "Admissions Queue"}
                totalCount={filteredApps.length}
                search={appSearch}
                onSearchChange={setAppSearch}
                filterValue={appStatusFilter}
                onFilterChange={setAppStatusFilter}
                filterOptions={[
                  { value: "", labelAr: "جميع الحالات", labelEn: "All Statuses" },
                  { value: "APPLIED", labelAr: "طلب جديد", labelEn: "Applied" },
                  { value: "UNDER_REVIEW", labelAr: "قيد المراجعة", labelEn: "Under Review" },
                  { value: "ENROLLED", labelAr: "تم القبول والتسجيل", labelEn: "Enrolled" },
                  { value: "REJECTED", labelAr: "مرفوض", labelEn: "Rejected" },
                ]}
                addLabelAr="إضافة طلب قبول"
                addLabelEn="Add Applicant"
                onAdd={() => {
                  setEditingApp(null);
                  setModalErr(null);
                  setAppForm({ student_name_en: "", student_name_ar: "", date_of_birth: "2015-01-15", gender: "MALE", guardian_name_en: "", guardian_name_ar: "", guardian_phone: "", guardian_email: "" });
                  setAppModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
                refreshing={loadingApps}
              />
              {loadingApps ? (
                <div className="text-xs text-slate-500">{isAr ? "جاري تحميل طلبات القبول..." : "Loading admissions queue..."}</div>
              ) : filteredApps.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد طلبات قبول حالياً"
                  titleEn="No admission applications yet"
                  ctaLabelAr="إضافة أول طلب قبول"
                  ctaLabelEn="Add First Applicant"
                  onAdd={() => {
                    setEditingApp(null);
                    setAppModalOpen(true);
                  }}
                />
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
                      {filteredApps.map((a) => (
                        <tr key={String(a.id)}>
                          <td className="px-4 py-2.5 font-mono font-bold">{String(a.application_no)}</td>
                          <td className="px-4 py-2.5 font-semibold">{String(isAr ? a.student_name_ar : a.student_name_en)}</td>
                          <td className="px-4 py-2.5 font-bold">{String(a.status)}</td>
                          <td className="px-4 py-2.5">
                            <div className="flex flex-wrap gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingApp(a);
                                  setModalErr(null);
                                  setAppForm({
                                    student_name_en: String(a.student_name_en || ""),
                                    student_name_ar: String(a.student_name_ar || ""),
                                    date_of_birth: String(a.date_of_birth || "2015-01-15").slice(0, 10),
                                    gender: String(a.gender || "MALE") === "FEMALE" ? "FEMALE" : "MALE",
                                    guardian_name_en: String(a.guardian_name_en || ""),
                                    guardian_name_ar: String(a.guardian_name_ar || ""),
                                    guardian_phone: String(a.guardian_phone || ""),
                                    guardian_email: String(a.guardian_email || ""),
                                  });
                                  setAppModalOpen(true);
                                }}
                                className="rounded border px-2 py-1 font-semibold hover:bg-slate-50"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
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
                              {String(a.status) !== "ENROLLED" && (
                                <button
                                  type="button"
                                  onClick={() => setDeletingItem({ url: `/api/v1/sis/admissions/${String(a.id)}`, label: String(a.application_no) })}
                                  className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                                >
                                  {isAr ? "حذف" : "Delete"}
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* 2–12 & 16–21 Delegated Full-CRUD Panels */}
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

          {/* 13. Finance & Receipts + Fee Structures + Invoices CRUD */}
          {activeModule === "finance" && (
            <div className="space-y-4 text-xs">
              <div className="flex flex-wrap gap-2">
                {(
                  [
                    ["receipts", `Receipts (${receipts.length})`, `سندات القبض (${receipts.length})`],
                    ["fees", `Fee Structures (${feeStructures.length})`, `خطط الرسوم (${feeStructures.length})`],
                    ["invoices", `Invoices (${invoices.length})`, `فواتير الطلاب (${invoices.length})`],
                    ["journals", `GL Journals (${journals.length})`, `قيود اليومية (${journals.length})`],
                  ] as const
                ).map(([id, en, ar]) => (
                  <button key={id} type="button" onClick={() => setFinanceTab(id)} className={`rounded-lg px-3.5 py-2 font-bold ${financeTab === id ? "bg-indigo-600 text-white" : "border bg-white text-slate-700"}`}>
                    {isAr ? ar : en}
                  </button>
                ))}
              </div>

              {financeTab === "receipts" && (
                <>
                  <CrudToolbar isAr={isAr} title={isAr ? "سندات القبض والتحقق البنكي" : "Payment Receipts & GL Verification"} totalCount={receipts.length} search={financeSearch} onSearchChange={setFinanceSearch} onRefresh={loadActiveModuleData} />
                  {receipts.length === 0 ? (
                    <CrudEmptyState isAr={isAr} titleAr="لا توجد إيصالات دفع مسجلة" titleEn="No payment receipts recorded yet" />
                  ) : (
                    <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                      <table className="w-full text-start">
                        <thead className="border-b bg-slate-50 dark:bg-slate-800">
                          <tr>
                            <th className="px-3 py-2.5">{isAr ? "رقم الإيصال" : "Receipt No"}</th>
                            <th className="px-3 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                            <th className="px-3 py-2.5">{isAr ? "المبلغ" : "Amount"}</th>
                            <th className="px-3 py-2.5">{isAr ? "الطريقة / المرجع" : "Method / Ref"}</th>
                            <th className="px-3 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                            <th className="px-3 py-2.5">{isAr ? "إجراء" : "Action"}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/5">
                          {receipts.filter((r) => !financeSearch.trim() || JSON.stringify(r).toLowerCase().includes(financeSearch.toLowerCase())).map((r) => (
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
                </>
              )}

              {financeTab === "fees" && (
                <>
                  <CrudToolbar
                    isAr={isAr}
                    title={isAr ? "خطط وهياكل الرسوم الدراسية" : "Fee Structures & Plans"}
                    totalCount={feeStructures.length}
                    addLabelAr="إضافة خطة رسوم"
                    addLabelEn="Add Fee Structure"
                    onAdd={() => {
                      setEditingFee(null);
                      setModalErr(null);
                      setFeeForm({ fee_category: "TUITION", name_en: "", name_ar: "", amount: 500, is_mandatory: true });
                      setFeeModalOpen(true);
                    }}
                    onRefresh={loadActiveModuleData}
                  />
                  {feeStructures.length === 0 ? (
                    <CrudEmptyState isAr={isAr} titleAr="لا توجد خطط رسوم بعد" titleEn="No fee structures configured" onAdd={() => { setEditingFee(null); setFeeModalOpen(true); }} />
                  ) : (
                    <div className="grid gap-3 md:grid-cols-2">
                      {feeStructures.map((fs) => (
                        <div key={String(fs.id)} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                          <div>
                            <div className="font-bold">{String(isAr ? fs.name_ar : fs.name_en)}</div>
                            <div className="font-mono text-slate-500">{String(fs.fee_category)} · {String(fs.amount)}</div>
                          </div>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingFee(fs);
                                setFeeForm({ fee_category: String(fs.fee_category || "TUITION"), name_en: String(fs.name_en || ""), name_ar: String(fs.name_ar || ""), amount: Number(fs.amount) || 0, is_mandatory: Boolean(fs.is_mandatory) });
                                setFeeModalOpen(true);
                              }}
                              className="rounded border px-2.5 py-1 font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeletingItem({ url: `/api/v1/finance/fee-structures/${String(fs.id)}`, label: String(isAr ? fs.name_ar : fs.name_en) })}
                              className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700"
                            >
                              {isAr ? "حذف" : "Delete"}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              {financeTab === "invoices" && (
                <>
                  <CrudToolbar isAr={isAr} title={isAr ? "فواتير الطلاب" : "Student Invoices"} totalCount={invoices.length} addLabelAr="إصدار فاتورة" addLabelEn="Issue Invoice" onAdd={() => { setModalErr(null); setInvModalOpen(true); }} onRefresh={loadActiveModuleData} />
                  {invoices.length === 0 ? (
                    <CrudEmptyState isAr={isAr} titleAr="لا توجد فواتير صادرة" titleEn="No student invoices issued yet" onAdd={() => setInvModalOpen(true)} />
                  ) : (
                    <div className="space-y-2">
                      {invoices.map((inv) => (
                        <div key={String(inv.id)} className="flex justify-between rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                          <span className="font-mono font-bold">{String(inv.invoice_no)}</span>
                          <span>{String(inv.net_amount)} {String(inv.currency_code)} · <strong>{String(inv.status)}</strong></span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              {financeTab === "journals" && (
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `قيود دفتر الأستاذ العام (${journals.length})` : `General Ledger Journals (${journals.length})`}</div>
                  {journals.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد قيود يومية بعد." : "No GL journal entries posted yet."}</p> : (
                    <ul className="mt-2 space-y-1.5">{journals.map((j) => <li key={String(j.id)} className="rounded border p-2 dark:border-white/10"><strong className="font-mono">{String(j.entry_no)}</strong> — {String(j.description || j.reference_type)} ({String(j.status)})</li>)}</ul>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 14. Budget vs Actual CRUD */}
          {activeModule === "budget_vs_actual" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "بنود الميزانية التقديرية مقابل الفعلي" : "Budget vs. Actual Lines"}
                totalCount={filteredBudgets.length}
                search={budgetSearch}
                onSearchChange={setBudgetSearch}
                addLabelAr="إضافة بند ميزانية"
                addLabelEn="Add Budget Line"
                onAdd={() => {
                  setEditingBudget(null);
                  setModalErr(null);
                  setBudgetForm({ gl_code: "5100", cost_class: "OPEX", period_half: "H1", planned_amount: 5000, line_description_en: "", line_description_ar: "" });
                  setBudgetModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              {filteredBudgets.length === 0 ? (
                <CrudEmptyState isAr={isAr} titleAr="لا توجد بنود ميزانية بعد" titleEn="No budget lines defined yet" onAdd={() => { setEditingBudget(null); setBudgetModalOpen(true); }} />
              ) : (
                <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start">
                    <thead className="border-b bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="px-4 py-2.5">GL</th>
                        <th className="px-4 py-2.5">{isAr ? "البند" : "Line"}</th>
                        <th className="px-4 py-2.5">{isAr ? "المخطط" : "Budget"}</th>
                        <th className="px-4 py-2.5">{isAr ? "الفعلي" : "Actual"}</th>
                        <th className="px-4 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {filteredBudgets.map((b, i) => (
                        <tr key={String(b.id || i)}>
                          <td className="px-4 py-2 font-mono font-bold">{String(b.gl_code)}</td>
                          <td className="px-4 py-2">{String(isAr ? b.line_description_ar || b.gl_name_ar : b.line_description_en || b.gl_name_en)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.budget_yer ?? b.planned_amount ?? 0)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.actual_yer ?? b.actual_amount ?? 0)}</td>
                          <td className="px-4 py-2 flex gap-2">
                            {Boolean(b.id) && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingBudget(b);
                                    setBudgetForm({
                                      gl_code: String(b.gl_code || "5100"),
                                      cost_class: String(b.cost_class || "OPEX") === "CAPEX" ? "CAPEX" : "OPEX",
                                      period_half: "H1",
                                      planned_amount: Number(b.planned_amount ?? b.budget_yer ?? 0),
                                      line_description_en: String(b.line_description_en || ""),
                                      line_description_ar: String(b.line_description_ar || ""),
                                    });
                                    setBudgetModalOpen(true);
                                  }}
                                  className="rounded border px-2 py-0.5 font-semibold"
                                >
                                  {isAr ? "تعديل" : "Edit"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeletingItem({ url: `/api/v1/finance/budgets/${String(b.id)}`, label: String(b.gl_code) })}
                                  className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                                >
                                  {isAr ? "حذف" : "Delete"}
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
          )}

          {/* 15. Shareholders & Equity CRUD */}
          {activeModule === "shareholders_equity" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "سجل الشركاء وحقوق الملكية" : "Shareholders & Equity Ledger"}
                totalCount={filteredShareholders.length}
                search={shSearch}
                onSearchChange={setShSearch}
                addLabelAr="إضافة شريك"
                addLabelEn="Add Shareholder"
                onAdd={() => {
                  setEditingSh(null);
                  setModalErr(null);
                  setShForm({ partner_code: "", partner_name_en: "", partner_name_ar: "", ownership_pct: 25, capital_amount: 10000, currency_code: "USD", notes: "" });
                  setShModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `الشركاء وحصص الملكية (${filteredShareholders.length})` : `Shareholders (${filteredShareholders.length})`}</div>
                  {filteredShareholders.length === 0 ? (
                    <div className="mt-3">
                      <CrudEmptyState isAr={isAr} titleAr="لا يوجد شركاء مسجلون" titleEn="No shareholders recorded" onAdd={() => { setEditingSh(null); setShModalOpen(true); }} />
                    </div>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {filteredShareholders.map((sh) => (
                        <li key={String(sh.id)} className="flex flex-wrap items-center justify-between gap-2 rounded border p-2.5 dark:border-white/10">
                          <div>
                            <div className="font-bold">{String(isAr ? sh.partner_name_ar : sh.partner_name_en)}</div>
                            <div className="font-mono text-slate-500">{String(sh.partner_code || "")} · {String(sh.ownership_percentage ?? sh.ownership_pct)}% · {String(sh.capital_amount || 0)} {String(sh.currency_code || "")}</div>
                          </div>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingSh(sh);
                                setShForm({
                                  partner_code: String(sh.partner_code || ""),
                                  partner_name_en: String(sh.partner_name_en || ""),
                                  partner_name_ar: String(sh.partner_name_ar || ""),
                                  ownership_pct: Number(sh.ownership_percentage ?? sh.ownership_pct ?? 0),
                                  capital_amount: Number(sh.capital_amount || 0),
                                  currency_code: String(sh.currency_code || "USD"),
                                  notes: String(sh.notes || ""),
                                });
                                setShModalOpen(true);
                              }}
                              className="rounded border px-2 py-0.5 font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeletingItem({ url: `/api/v1/finance/equity/shareholders/${String(sh.id)}`, label: String(isAr ? sh.partner_name_ar : sh.partner_name_en) })}
                              className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                            >
                              {isAr ? "حذف" : "Delete"}
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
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
            <TenantBillingInfraHub subscriptionStatus={billingStatus} onSubscriptionStatusChange={setBillingStatus} />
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
              <PhaseE91LandingMotionStudio scope="tenant" initialConfig={initialLandingMotion || undefined} tenantSlug={effectiveSlug} />
            </div>
          )}

          {/* 25. Media Manager CRUD */}
          {activeModule === "media" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar isAr={isAr} title={isAr ? "مكتبة وسائط المدرسة" : "Tenant Media Library"} totalCount={filteredMedia.length} search={mediaSearch} onSearchChange={setMediaSearch} onRefresh={loadActiveModuleData} />
              <label className="block cursor-pointer rounded-xl border-2 border-dashed border-slate-300 bg-white p-6 text-center dark:border-white/15 dark:bg-slate-900">
                <div className="font-bold">{isAr ? "اضغط لرفع ملف جديد (PNG/JPG/WebP/SVG/PDF ≤ 10MB)" : "Click to upload media file (PNG/JPG/WebP/SVG/PDF ≤ 10MB)"}</div>
                <input type="file" onChange={(e) => void handleUploadMedia(e.target.files?.[0] || null)} className="hidden" />
              </label>
              {filteredMedia.length === 0 ? (
                <CrudEmptyState isAr={isAr} titleAr="مكتبة الوسائط فارغة" titleEn="Media library is empty" />
              ) : (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {filteredMedia.map((m) => (
                    <div key={String(m.id)} className="flex items-center justify-between rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
                      <div className="min-w-0">
                        <div className="truncate font-bold">{String(m.original_filename)}</div>
                        <a href={String(m.public_url)} target="_blank" rel="noreferrer" className="block truncate font-mono text-[11px] text-indigo-600 hover:underline">
                          {String(m.public_url)}
                        </a>
                      </div>
                      <button
                        type="button"
                        onClick={() => setDeletingItem({ url: `/api/v1/cms/media/${String(m.id)}`, label: String(m.original_filename) })}
                        className="ms-2 shrink-0 rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* 26. Notification Templates & Outbox CRUD */}
          {activeModule === "templates" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "قوالب الإشعارات وصندوق الصادر" : "Notification Templates & Outbox"}
                totalCount={filteredTemplates.length}
                search={tplSearch}
                onSearchChange={setTplSearch}
                addLabelAr="إضافة قالب إشعار"
                addLabelEn="Add Template"
                onAdd={() => {
                  setEditingTpl(null);
                  setModalErr(null);
                  setTplForm({ event_code: "ATTENDANCE_ABSENCE", channel: "WHATSAPP", subject_en: "", subject_ar: "", body_en: "", body_ar: "", is_active: true });
                  setTplModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `القوالب المحفوظة (${filteredTemplates.length})` : `Saved Templates (${filteredTemplates.length})`}</div>
                  {filteredTemplates.length === 0 ? (
                    <div className="mt-3"><CrudEmptyState isAr={isAr} titleAr="لا توجد قوالب محفوظة" titleEn="No templates saved yet" onAdd={() => { setEditingTpl(null); setTplModalOpen(true); }} /></div>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {filteredTemplates.map((t, i) => (
                        <li key={String(t.id || i)} className="flex items-center justify-between rounded border p-2.5 dark:border-white/10">
                          <div>
                            <div className="font-mono font-bold">{String(t.event_code)} · {String(t.channel)}</div>
                            <div className="text-slate-500 line-clamp-1">{String(isAr ? t.body_ar || t.body_en : t.body_en || t.body_ar)}</div>
                          </div>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingTpl(t);
                                setTplForm({
                                  event_code: String(t.event_code || ""),
                                  channel: String(t.channel || "WHATSAPP"),
                                  subject_en: String(t.subject_en || ""),
                                  subject_ar: String(t.subject_ar || ""),
                                  body_en: String(t.body_en || ""),
                                  body_ar: String(t.body_ar || ""),
                                  is_active: t.is_active !== false,
                                });
                                setTplModalOpen(true);
                              }}
                              className="rounded border px-2 py-0.5 font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            {Boolean(t.id) && (
                              <button
                                type="button"
                                onClick={() => setDeletingItem({ url: `/api/v1/communications/templates/${String(t.id)}`, label: String(t.event_code) })}
                                className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                              >
                                {isAr ? "حذف" : "Delete"}
                              </button>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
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
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "النسخ الاحتياطي المشفّر لقاعدة المدرسة" : "Encrypted Tenant Backups"}
                totalCount={backups.length}
                addLabelAr="إنشاء نسخة احتياطية الآن"
                addLabelEn="Trigger Encrypted Backup"
                onAdd={handleTriggerBackup}
                onRefresh={loadActiveModuleData}
              />
              {backups.length === 0 ? (
                <CrudEmptyState isAr={isAr} titleAr="لا توجد نسخ احتياطية بعد" titleEn="No school backups found yet" ctaLabelAr="إنشاء أول نسخة احتياطية" ctaLabelEn="Trigger First Backup" onAdd={handleTriggerBackup} />
              ) : (
                <div className="space-y-2">
                  {backups.map((b) => (
                    <div key={b.bundle_name} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div>
                        <div className="font-mono font-bold">{b.bundle_name}</div>
                        <div className="text-slate-500">{b.size_mb} MB · {b.created_at_utc || "—"}</div>
                      </div>
                      <a href={`/api/v1/system/backups/${encodeURIComponent(b.bundle_name)}/download`} className="rounded-lg border px-3 py-1.5 font-semibold text-indigo-600 hover:bg-indigo-50">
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

      {/* Shared Modals */}
      <CrudModal open={appModalOpen} isAr={isAr} title={editingApp ? (isAr ? "تعديل طلب القبول" : "Edit Applicant") : isAr ? "إضافة طلب قبول جديد" : "Add Admission Applicant"} onClose={() => setAppModalOpen(false)} onSubmit={handleSaveApplicant} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={appForm.student_name_en} onChange={(e) => setAppForm({ ...appForm, student_name_en: e.target.value })} placeholder="Student Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={appForm.student_name_ar} onChange={(e) => setAppForm({ ...appForm, student_name_ar: e.target.value })} placeholder="اسم الطالب (عربي)" className="rounded-lg border px-3 py-2" />
          {!editingApp && (
            <>
              <input required type="date" value={appForm.date_of_birth} onChange={(e) => setAppForm({ ...appForm, date_of_birth: e.target.value })} className="rounded-lg border px-3 py-2" />
              <select value={appForm.gender} onChange={(e) => setAppForm({ ...appForm, gender: e.target.value as "MALE" | "FEMALE" })} className="rounded-lg border px-3 py-2">
                <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
                <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
              </select>
            </>
          )}
          <input value={appForm.guardian_name_en} onChange={(e) => setAppForm({ ...appForm, guardian_name_en: e.target.value })} placeholder="Guardian Name (EN)" className="rounded-lg border px-3 py-2" />
          <input value={appForm.guardian_phone} onChange={(e) => setAppForm({ ...appForm, guardian_phone: e.target.value })} placeholder="Guardian Phone" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={feeModalOpen} isAr={isAr} title={editingFee ? (isAr ? "تعديل خطة الرسوم" : "Edit Fee Structure") : isAr ? "إضافة خطة رسوم" : "Add Fee Structure"} onClose={() => setFeeModalOpen(false)} onSubmit={handleSaveFeeStructure} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select disabled={Boolean(editingFee)} value={feeForm.fee_category} onChange={(e) => setFeeForm({ ...feeForm, fee_category: e.target.value })} className="rounded-lg border px-3 py-2 disabled:bg-slate-100">
            <option value="TUITION">TUITION</option>
            <option value="TRANSPORT">TRANSPORT</option>
            <option value="BOOKS">BOOKS</option>
            <option value="UNIFORM">UNIFORM</option>
            <option value="LAB">LAB</option>
            <option value="EXAM">EXAM</option>
          </select>
          <input required type="number" min={0} step="0.01" value={feeForm.amount} onChange={(e) => setFeeForm({ ...feeForm, amount: Number(e.target.value) })} placeholder="Amount" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={feeForm.name_en} onChange={(e) => setFeeForm({ ...feeForm, name_en: e.target.value })} placeholder="Fee Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={feeForm.name_ar} onChange={(e) => setFeeForm({ ...feeForm, name_ar: e.target.value })} placeholder="اسم الرسوم (عربي)" className="rounded-lg border px-3 py-2" />
          <label className="flex items-center gap-2 sm:col-span-2">
            <input type="checkbox" checked={feeForm.is_mandatory} onChange={(e) => setFeeForm({ ...feeForm, is_mandatory: e.target.checked })} />
            <span>{isAr ? "رسوم إلزامية" : "Mandatory Fee"}</span>
          </label>
        </div>
      </CrudModal>

      <CrudModal open={invModalOpen} isAr={isAr} title={isAr ? "إصدار فاتورة طالب" : "Issue Student Invoice"} onClose={() => setInvModalOpen(false)} onSubmit={handleIssueInvoice} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={invForm.student_id} onChange={(e) => setInvForm({ ...invForm, student_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {studentsForFinance.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.full_name_ar : s.full_name_en)}</option>)}
          </select>
          <input required type="number" min={1} step="0.01" value={invForm.gross_amount} onChange={(e) => setInvForm({ ...invForm, gross_amount: Number(e.target.value) })} placeholder="Gross Amount" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="date" value={invForm.due_date} onChange={(e) => setInvForm({ ...invForm, due_date: e.target.value })} className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={budgetModalOpen} isAr={isAr} title={editingBudget ? (isAr ? "تعديل بند الميزانية" : "Edit Budget Line") : isAr ? "إضافة بند ميزانية" : "Add Budget Line"} onClose={() => setBudgetModalOpen(false)} onSubmit={handleSaveBudgetLine} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingBudget)} value={budgetForm.gl_code} onChange={(e) => setBudgetForm({ ...budgetForm, gl_code: e.target.value })} placeholder="GL Code (5100)" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select value={budgetForm.cost_class} onChange={(e) => setBudgetForm({ ...budgetForm, cost_class: e.target.value as "OPEX" | "CAPEX" })} className="rounded-lg border px-3 py-2">
            <option value="OPEX">OPEX</option>
            <option value="CAPEX">CAPEX</option>
          </select>
          <input required type="number" min={0} value={budgetForm.planned_amount} onChange={(e) => setBudgetForm({ ...budgetForm, planned_amount: Number(e.target.value) })} placeholder="Planned Amount" className="rounded-lg border px-3 py-2 font-mono sm:col-span-2" />
          <input required value={budgetForm.line_description_en} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_en: e.target.value })} placeholder="Description (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={budgetForm.line_description_ar} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_ar: e.target.value })} placeholder="الوصف (عربي)" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={shModalOpen} isAr={isAr} title={editingSh ? (isAr ? "تعديل بيانات الشريك" : "Edit Shareholder") : isAr ? "إضافة شريك جديد" : "Add Shareholder"} onClose={() => setShModalOpen(false)} onSubmit={handleSaveShareholder} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingSh)} value={shForm.partner_code} onChange={(e) => setShForm({ ...shForm, partner_code: e.target.value.toUpperCase() })} placeholder="SH-01" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <input value={shForm.currency_code} onChange={(e) => setShForm({ ...shForm, currency_code: e.target.value.toUpperCase() })} placeholder="USD" maxLength={3} className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={shForm.partner_name_en} onChange={(e) => setShForm({ ...shForm, partner_name_en: e.target.value })} placeholder="Partner Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={shForm.partner_name_ar} onChange={(e) => setShForm({ ...shForm, partner_name_ar: e.target.value })} placeholder="اسم الشريك (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="number" min={0} max={100} step="0.01" value={shForm.ownership_pct} onChange={(e) => setShForm({ ...shForm, ownership_pct: Number(e.target.value) })} placeholder="Ownership %" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="number" min={0} step="0.01" value={shForm.capital_amount} onChange={(e) => setShForm({ ...shForm, capital_amount: Number(e.target.value) })} placeholder="Capital Amount" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={tplModalOpen} isAr={isAr} title={editingTpl ? (isAr ? "تعديل قالب الإشعار" : "Edit Notification Template") : isAr ? "إضافة قالب إشعار" : "Add Notification Template"} onClose={() => setTplModalOpen(false)} onSubmit={handleSaveTemplate} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={tplForm.event_code} onChange={(e) => setTplForm({ ...tplForm, event_code: e.target.value.toUpperCase() })} placeholder="ATTENDANCE_ABSENCE" className="rounded-lg border px-3 py-2 font-mono" />
          <select value={tplForm.channel} onChange={(e) => setTplForm({ ...tplForm, channel: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="WHATSAPP">WHATSAPP</option>
            <option value="SMS">SMS</option>
            <option value="EMAIL">EMAIL</option>
          </select>
          <input value={tplForm.subject_en} onChange={(e) => setTplForm({ ...tplForm, subject_en: e.target.value })} placeholder="Subject (EN)" className="rounded-lg border px-3 py-2" />
          <input dir="rtl" value={tplForm.subject_ar} onChange={(e) => setTplForm({ ...tplForm, subject_ar: e.target.value })} placeholder="الموضوع (عربي)" className="rounded-lg border px-3 py-2" />
          <textarea required rows={3} value={tplForm.body_en} onChange={(e) => setTplForm({ ...tplForm, body_en: e.target.value })} placeholder="Template Body (EN)" className="rounded-lg border px-3 py-2 sm:col-span-2" />
          <textarea required rows={3} dir="rtl" value={tplForm.body_ar} onChange={(e) => setTplForm({ ...tplForm, body_ar: e.target.value })} placeholder="نص القالب (عربي)" className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deletingItem)} isAr={isAr} itemLabel={deletingItem?.label || ""} busy={modalBusy} onCancel={() => setDeletingItem(null)} onConfirm={handleConfirmDelete} />
      <NextBulkImportExportModal isOpen={importModalOpen} onClose={() => setImportModalOpen(false)} />
    </div>
  );
}
