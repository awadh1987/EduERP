"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  getInstitutionTerms,
  getSectorInstitutionPolicyClient,
  POLICY_LABELS,
  SECTOR_CATALOG,
  type CanonicalSectorType,
  type PortalMode,
  type SectorInstitutionPolicy,
} from "@/lib/institutionTerms";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { createStudentOnlineCheckoutApi, upsertStaffPayoutMethodApi } from "@/lib/phaseE10CommercialApi";
import PortalDocumentsTab from "@/components/portal/PortalDocumentsTab";
import PortalStackableCredentialsTab from "@/components/portal/PortalStackableCredentialsTab";
import PortalCefrPlacementTab from "@/components/portal/PortalCefrPlacementTab";
import CorporateTeamWorkspacePanel from "@/components/dashboard/CorporateTeamWorkspacePanel";
import StudentAffairsPortalTab from "@/components/portal/StudentAffairsPortalTab";
import PortalLmsCoursePlayer from "@/components/portal/PortalLmsCoursePlayer";
import PortalExamPlayer from "@/components/portal/PortalExamPlayer";
import PortalLibraryTextbooksTab from "@/components/portal/PortalLibraryTextbooksTab";
import {
  PortalPaymentCheckoutDrawer,
  PortalPaymentSubmissionsTracker,
  type PortalPayableInvoice,
} from "@/components/portal/PortalSelfServiceCheckoutDrawer";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface PortalStudyResource extends PreviewableDocument {
  source_kind?: string;
  size_bytes?: number;
  subject_code?: string | null;
  subject_en?: string | null;
  subject_ar?: string | null;
  subject_color_hex?: string | null;
  curriculum_en?: string | null;
  curriculum_ar?: string | null;
}

interface PortalTimetableSlot {
  id?: string;
  day_of_week: number;
  period_number?: number;
  start_time: string;
  end_time: string;
  room_code?: string | null;
  room_name: string | null;
  slot_type?: string;
  subject_code?: string | null;
  subject_en: string | null;
  subject_ar: string | null;
  subject_color_hex?: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  substitute_teacher_name_en?: string | null;
  substitute_teacher_name_ar?: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  is_substitute?: boolean;
}

interface PortalChild {
  id: string;
  admission_no: string;
  campus_id: string;
  name_en: string;
  name_ar: string;
  grade_en: string;
  grade_ar: string;
  section_name: string;
  campus_name_en: string;
  campus_name_ar: string;
  current_term_id: string | null;
  attendance_rate: number;
  gpa_pct: number | null;
  recent_attendance: Array<{ date: string; status: string; note: string }>;
  lecture_deprivation?: Array<{
    course_code: string;
    course_name_ar: string;
    course_name_en: string;
    total_sessions: number;
    absent_sessions: number;
    excused_sessions: number;
    absence_percent: number;
    deprivation_status: string;
  }>;
  grades: Array<{
    exam_en: string;
    exam_ar: string;
    marks_obtained: number | null;
    max_marks: number | null;
    grade_letter: string | null;
  }>;
  invoices: Array<{
    id: string;
    invoice_no: string;
    status: string;
    total_amount: number;
    paid_amount: number;
    currency_code: string;
    due_date: string | null;
  }>;
  wallet: { balance: number; daily_spend_limit: number | null; is_frozen: boolean } | null;
  health: { blood_type: string | null; allergies: string | null; chronic_conditions: string | null } | null;
  timetable: PortalTimetableSlot[];
  study_resources?: PortalStudyResource[];
  nursery_care_logs?: Array<{
    id: string;
    log_date: string;
    meals_json: Array<{ meal_type: string; status: string; notes?: string | null }>;
    nap_start_time?: string | null;
    nap_end_time?: string | null;
    nap_duration_minutes?: number | null;
    nap_notes?: string | null;
    mood: string;
    activities_text?: string | null;
    pickup_authorized_person?: string | null;
    pickup_verified: boolean;
    pickup_verified_at?: string | null;
    caregiver_notes?: string | null;
    logged_by_en?: string | null;
    logged_by_ar?: string | null;
  }>;
  campus_passes?: Array<{
    id: string;
    pass_code: string;
    subject_type: string;
    status: string;
    seat_number: string | null;
    room_display_ar: string | null;
    room_display_en: string | null;
    valid_until: string | null;
    badge_pdf_url: string;
  }>;
  exam_seating?: Array<{
    seat_id: string;
    exam_session_id: string;
    course_code: string;
    section_code: string | null;
    exam_title_ar: string;
    exam_title_en: string;
    exam_date: string;
    start_time: string;
    end_time: string;
    seat_number: string;
    eligibility_flag: string;
    room_display_ar: string;
    room_display_en: string;
    permit_pdf_url: string;
  }>;
  clearance_requests?: Array<{
    id: string;
    request_number: string;
    clearance_type: string;
    status: string;
    finance_snapshot_due: number;
    signoffs: Array<{
      station_code: string;
      decision: string;
      hold_amount: number;
      station_name_ar: string;
      station_name_en: string;
    }>;
  }>;
  library_loans?: Array<{
    id: string;
    barcode: string;
    title_ar: string;
    title_en: string;
    status: string;
    due_at: string | null;
    fine_amount: number;
    fine_paid: boolean;
  }>;
  lab_custody_items?: Array<{
    id: string;
    asset_tag: string;
    name_ar: string;
    name_en: string;
    category: string;
    status: string;
    expected_return_date: string | null;
    damage_fee_due: number;
    damage_fee_paid: boolean;
  }>;
  ministry_record?: {
    oas_coordination_no?: string | null;
    admission_channel?: string | null;
    ministry_graduation_attestation_no?: string | null;
    ministry_attested_at?: string | null;
    grade9_or_12_candidate_seat_no?: string | null;
    ministry_exam_grade_level?: string | null;
    continuous_assessment_score?: number | null;
    ministry_final_exam_score?: number | null;
    secondary_or_basic_seat_no?: string | null;
    secondary_stream?: string | null;
    secondary_percentage?: number | null;
  } | null;
}

interface PortalOverviewData {
  tenant_slug: string;
  currency_code: string;
  user: {
    user_id: string;
    email: string;
    full_name_en: string;
    full_name_ar: string;
    roles: string[];
  };
  children: PortalChild[];
  teacher_profile: {
    id: string;
    employee_no: string;
    full_name_en: string;
    full_name_ar: string;
    job_title_en: string;
    job_title_ar: string;
    department_en: string;
    department_ar: string;
    basic_salary: number;
    currency_code: string;
    payslips: Array<{
      id: string;
      month_year: string;
      run_status: string;
      gross_salary: number;
      deductions: number;
      net_salary: number;
    }>;
    payout_method: {
      payout_type: string;
      bank_name: string | null;
      account_holder_name: string | null;
      iban_or_account: string | null;
      wallet_provider: string | null;
      wallet_phone: string | null;
      currency_code: string;
    } | null;
    timetable?: PortalTimetableSlot[];
    study_resources?: PortalStudyResource[];
  } | null;
  payment_gateways: Array<{
    provider: string;
    adapter_type: string;
    display_name_en: string;
    display_name_ar: string;
    supported_currencies: string[];
  }>;
  courses: Array<{
    id: string;
    code: string;
    title_en: string;
    title_ar: string;
    description_en: string | null;
    description_ar: string | null;
    cover_image_url?: string | null;
    subject_name_en?: string | null;
    subject_name_ar?: string | null;
    subject_color_hex?: string | null;
    teacher_name_en?: string | null;
    teacher_name_ar?: string | null;
    lesson_count?: number;
    status: string;
  }>;
  live_sessions: Array<{
    id: string;
    title_en: string;
    title_ar: string;
    provider: string;
    room_code?: string | null;
    meeting_url: string | null;
    join_url?: string | null;
    scheduled_start: string;
    scheduled_end?: string | null;
    status: string;
    subject_name_en?: string | null;
    subject_name_ar?: string | null;
    teacher_name_en?: string | null;
    teacher_name_ar?: string | null;
  }>;
}

interface ChatThreadRow {
  id: string;
  subject?: string;
  title?: string;
  created_at?: string;
}

interface ChatMessageRow {
  id: string;
  body: string;
  sender_name?: string;
  created_at?: string;
}

export default function ParentStudentPortal() {
  const { locale, dir, isAr, brand } = useLocale();
  const [institutionType, setInstitutionType] = useState<string>(brand.institution_type || "K12_SCHOOL");
  const [sectorType, setSectorType] = useState<CanonicalSectorType>("PRIVATE");
  const [tenantPolicy, setTenantPolicy] = useState<SectorInstitutionPolicy>(() =>
    getSectorInstitutionPolicyClient(brand.institution_type || "K12_SCHOOL", "PRIVATE"),
  );
  const [enabledModules, setEnabledModules] = useState<Record<string, boolean>>(() =>
    getSectorInstitutionPolicyClient(brand.institution_type || "K12_SCHOOL", "PRIVATE").default_enabled_modules,
  );
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [data, setData] = useState<PortalOverviewData | null>(null);
  const [activeChildId, setActiveChildId] = useState<string>("");
  const [portalTab, setPortalTab] = useState<
    "overview" | "care_log" | "timetable" | "textbooks" | "library" | "grades" | "fees" | "documents" | "credentials" | "cefr" | "my_team" | "student_affairs" | "lms" | "teacher" | "messages"
  >("overview");
  const [hasManagedTeamLicense, setHasManagedTeamLicense] = useState(false);
  const [facultySelfService, setFacultySelfService] = useState<{
    currency_code: string;
    teaching_schedule: Array<{
      id: string;
      course_code: string;
      course_name_ar: string;
      course_name_en: string;
      section_code: string;
      day_of_week: number;
      start_time: string;
      end_time: string;
      room_display_ar: string;
      room_display_en: string;
    }>;
    workload_summary: {
      contract_number: string;
      contract_type: string;
      academic_rank: string | null;
      weekly_quorum_hours: number;
      scheduled_weekly_hours: number;
      overload_weekly_hours: number;
    } | null;
    payslips: Array<{
      id: string;
      payslip_serial: string;
      period_month: string;
      currency_code: string;
      run_status: string;
      gross_pay: number;
      total_deductions: number;
      net_pay: number;
      pdf_url: string;
    }>;
    rooms: Array<{ id: string; room_code: string; name_ar: string; name_en: string; room_type: string }>;
    reported_tickets: Array<{
      id: string;
      ticket_number: string;
      issue_category: string;
      priority: string;
      status: string;
      description: string;
      room_code: string | null;
    }>;
  } | null>(null);
  const [ticketRoomId, setTicketRoomId] = useState("");
  const [ticketCategory, setTicketCategory] = useState("PROJECTOR");
  const [ticketPriority, setTicketPriority] = useState<"LOW" | "MEDIUM" | "HIGH" | "CRITICAL_SAFETY">("MEDIUM");
  const [ticketDesc, setTicketDesc] = useState("");
  const [submittingTicket, setSubmittingTicket] = useState(false);

  const loadFacultySelfService = useCallback(async () => {
    try {
      const res = await clientApiFetch<NonNullable<typeof facultySelfService>>(
        "/api/v1/portal/me/faculty/self-service",
        { locale },
      );
      setFacultySelfService(res);
      if (res.rooms.length > 0 && !ticketRoomId) {
        setTicketRoomId(res.rooms[0].id);
      }
    } catch {
      // non-staff user
    }
  }, [locale, ticketRoomId]);

  useEffect(() => {
    if (portalTab === "teacher") {
      void loadFacultySelfService();
    }
  }, [portalTab, loadFacultySelfService]);

  const handleSubmitFacultyTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ticketRoomId || ticketDesc.trim().length < 4) return;
    setSubmittingTicket(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/portal/me/faculty/maintenance-tickets", {
        method: "POST",
        locale,
        body: JSON.stringify({
          room_id: ticketRoomId,
          issue_category: ticketCategory,
          priority: ticketPriority,
          description: ticketDesc.trim(),
        }),
      });
      setTicketDesc("");
      setNotice(isAr ? "تم إرسال بلاغ صيانة القاعة بنجاح." : "Room maintenance ticket submitted successfully.");
      await loadFacultySelfService();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit maintenance ticket.");
    } finally {
      setSubmittingTicket(false);
    }
  };

  useEffect(() => {
    if (typeof window !== "undefined") {
      const qsTab = new URLSearchParams(window.location.search).get("tab");
      if (qsTab === "my_team") {
        setHasManagedTeamLicense(true);
        setPortalTab("my_team");
      } else if (qsTab === "cefr") {
        setPortalTab("cefr");
      }
    }
    clientApiFetch<{ licenses?: Array<{ id: string }> }>("/api/v1/teams/licenses?scope=mine", { locale })
      .then((res) => {
        if (Array.isArray(res.licenses) && res.licenses.length > 0) {
          setHasManagedTeamLicense(true);
        }
      })
      .catch(() => {});
  }, [locale]);
  const [studentTranscript, setStudentTranscript] = useState<{
    enrolled_credit_hours: number;
    earned_credit_hours: number;
    cumulative_gpa: number;
    academic_standing_en: string;
    academic_standing_ar: string;
    courses: Array<{
      subject_id: string;
      course_code: string;
      course_name_en: string;
      course_name_ar: string;
      credit_hours: number;
      percentage: number | null;
      letter_grade: string;
      gpa_points: number | null;
      status: string;
    }>;
  } | null>(null);
  const [liveCareLogs, setLiveCareLogs] = useState<NonNullable<PortalChild["nursery_care_logs"]>>([]);
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);
  const [activeLiveModal, setActiveLiveModal] = useState<{
    session_id: string;
    title_en: string;
    title_ar: string;
    mode: "EMBED" | "EXTERNAL_LINK";
    provider: string;
    launch_url: string;
    iframe_allow?: string;
  } | null>(null);

  // Bank transfer receipt form
  const [selectedInvoiceId, setSelectedInvoiceId] = useState("");
  const [selectedInstallmentId, setSelectedInstallmentId] = useState("");
  const [bankRef, setBankRef] = useState("");
  const [transferAmount, setTransferAmount] = useState("");
  const [selectedGateway, setSelectedGateway] = useState("");
  const [proofFile, setProofFile] = useState<File | null>(null);
  const [checkoutInvoice, setCheckoutInvoice] = useState<PortalPayableInvoice | null>(null);
  const [submissionsRefreshKey, setSubmissionsRefreshKey] = useState(0);
  const [portalSchedule, setPortalSchedule] = useState<{
    currency_code: string;
    total_invoiced: number;
    total_paid: number;
    total_credited: number;
    advance_credit_balance: number;
    closing_ar_balance: number;
    itemized_lines: Array<{
      id: string;
      invoice_no: string;
      fee_category: string;
      description_en: string;
      description_ar: string;
      line_total: number;
      currency_code: string;
    }>;
    installments: Array<{
      id: string;
      invoice_id: string;
      invoice_no: string;
      currency_code: string;
      installment_no: number;
      label_en: string;
      label_ar: string;
      due_date: string;
      amount: number;
      paid_amount: number;
      remaining_amount: number;
      status: string;
    }>;
  } | null>(null);

  // Teacher payout form
  const [payoutMethod, setPayoutMethod] = useState<"BANK_TRANSFER_WPS" | "MOBILE_WALLET" | "CASH">("BANK_TRANSFER_WPS");
  const [holderName, setHolderName] = useState("");
  const [bankName, setBankName] = useState("");
  const [iban, setIban] = useState("");

  // Messages
  const [threads, setThreads] = useState<ChatThreadRow[]>([]);
  const [portalGradebook, setPortalGradebook] = useState<{
    overall_percentage: number;
    overall_gpa: number;
    overall_letter: string;
    subjects: Array<{
      subject_id: string;
      subject_code: string;
      subject_name_en: string;
      subject_name_ar: string;
      weighted_percentage: number;
      letter_grade: string;
      gpa_points: number;
      categories: Array<{
        category_id: string;
        name_en: string;
        name_ar: string;
        weight_pct: number;
        average_pct: number | null;
      }>;
    }>;
  } | null>(null);
  const [activeThreadId, setActiveThreadId] = useState<string>("");
  const [messages, setMessages] = useState<ChatMessageRow[]>([]);
  const [newMessage, setNewMessage] = useState("");

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<PortalOverviewData>("/api/v1/portal/me/overview", { locale });
      setData(res);
      if (res.children.length > 0) {
        const first = res.children[0];
        setActiveChildId((prev) => prev || first.id);
        const unpaid = first.invoices.find((i) => i.status !== "PAID");
        if (unpaid) {
          setSelectedInvoiceId(unpaid.id);
          setTransferAmount(String(Math.max(0, unpaid.total_amount - unpaid.paid_amount)));
        }
      }
      if (res.payment_gateways.length > 0) {
        setSelectedGateway((prev) => prev || res.payment_gateways[0].provider);
      }
      if (res.teacher_profile) {
        setHolderName(res.teacher_profile.payout_method?.account_holder_name || res.teacher_profile.full_name_en);
        setBankName(res.teacher_profile.payout_method?.bank_name || "");
        setIban(res.teacher_profile.payout_method?.iban_or_account || "");
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load portal data.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadOverview();
    clientApiFetch<{
      institution_type?: string;
      sector_type?: CanonicalSectorType;
      institution_sector?: CanonicalSectorType;
      policy?: SectorInstitutionPolicy;
      enabled_modules?: Record<string, boolean>;
    }>("/api/v1/tenant/bootstrap", { locale })
      .then((res) => {
        const inst = res?.institution_type || brand.institution_type || "K12_SCHOOL";
        const sec = (res?.sector_type || res?.institution_sector || "PRIVATE") as CanonicalSectorType;
        setInstitutionType(inst);
        setSectorType(sec);
        const fallback = getSectorInstitutionPolicyClient(inst, sec);
        const mergedPolicy = res?.policy ? { ...fallback, ...res.policy } : fallback;
        setTenantPolicy(mergedPolicy);
        if (res?.enabled_modules && typeof res.enabled_modules === "object") {
          setEnabledModules(res.enabled_modules);
        } else {
          setEnabledModules(mergedPolicy.default_enabled_modules);
        }
        if (mergedPolicy.portal_mode === "PARENT_CARE_LOG") {
          setPortalTab((prev) => (prev === "overview" ? "care_log" : prev));
        }
      })
      .catch(() => {});
  }, [loadOverview, locale, brand.institution_type]);

  useEffect(() => {
    if (portalTab !== "messages") return;
    clientApiFetch<ChatThreadRow[]>("/api/v1/communications/chat/threads", { locale })
      .then((rows) => {
        const list = Array.isArray(rows) ? rows : [];
        setThreads(list);
        if (list[0]?.id && !activeThreadId) setActiveThreadId(list[0].id);
      })
      .catch(() => setThreads([]));
  }, [portalTab, locale, activeThreadId]);

  useEffect(() => {
    if (!activeThreadId || portalTab !== "messages") return;
    clientApiFetch<ChatMessageRow[]>(`/api/v1/communications/chat/threads/${activeThreadId}/messages`, { locale })
      .then((rows) => setMessages(Array.isArray(rows) ? rows : []))
      .catch(() => setMessages([]));
  }, [activeThreadId, portalTab, locale]);

  const activeChild = data?.children.find((c) => c.id === activeChildId) || data?.children[0] || null;
  const isStaff = Boolean(data?.user.roles?.some((r) => !["PARENT", "STUDENT"].includes(r)));
  const isStudentRole = Boolean(data?.user.roles?.includes("STUDENT"));
  const liveNowSessions = (data?.live_sessions || []).filter((s) => s.status === "LIVE");
  const portalMode: PortalMode = tenantPolicy.portal_mode || "PARENT_AND_STUDENT";

  // Load University Credit-Hour Transcript Summary when in STUDENT_SELF_SERVICE mode
  useEffect(() => {
    if (!activeChild?.id || portalMode !== "STUDENT_SELF_SERVICE") {
      setStudentTranscript(null);
      return;
    }
    clientApiFetch<NonNullable<typeof studentTranscript>>(
      `/api/v1/academics/students/${activeChild.id}/transcript-summary`,
      { locale },
    )
      .then((res) => setStudentTranscript(res))
      .catch(() => setStudentTranscript(null));
  }, [activeChild?.id, portalMode, locale]);

  // Sync live nursery daily care logs for PARENT_CARE_LOG mode
  useEffect(() => {
    if (!activeChild?.id || (portalMode !== "PARENT_CARE_LOG" && !enabledModules.nursery_care_log)) {
      setLiveCareLogs([]);
      return;
    }
    if (Array.isArray(activeChild.nursery_care_logs) && activeChild.nursery_care_logs.length > 0) {
      setLiveCareLogs(activeChild.nursery_care_logs);
    }
    clientApiFetch<NonNullable<PortalChild["nursery_care_logs"]>>(
      `/api/v1/academics/nursery-care-logs?student_id=${activeChild.id}`,
      { locale },
    )
      .then((rows) => {
        if (Array.isArray(rows)) setLiveCareLogs(rows);
      })
      .catch(() => {});
  }, [activeChild?.id, activeChild?.nursery_care_logs, portalMode, enabledModules.nursery_care_log, locale]);

  useEffect(() => {
    if (!activeLiveModal?.session_id || !isStudentRole) return;
    const timer = window.setInterval(() => {
      clientApiFetch(`/api/v1/lms/live-sessions/${activeLiveModal.session_id}/heartbeat`, {
        method: "POST",
        locale,
        body: JSON.stringify({}),
      }).catch(() => {});
    }, 30000);
    return () => window.clearInterval(timer);
  }, [activeLiveModal?.session_id, isStudentRole, locale]);

  async function handleJoinLiveSession(sess: { id: string; title_en: string; title_ar: string; provider: string }) {
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        session_id: string;
        mode: "EMBED" | "EXTERNAL_LINK";
        provider: string;
        launch_url: string;
        embed_config?: { iframe_allow?: string } | null;
      }>(`/api/v1/lms/live-sessions/${sess.id}/join`, {
        method: "POST",
        locale,
      });
      setActiveLiveModal({
        session_id: res.session_id,
        title_en: sess.title_en,
        title_ar: sess.title_ar,
        mode: res.mode,
        provider: res.provider,
        launch_url: res.launch_url,
        iframe_allow: res.embed_config?.iframe_allow,
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to join live class.");
    }
  }

  async function handleLeaveLiveModal() {
    const sid = activeLiveModal?.session_id;
    setActiveLiveModal(null);
    if (sid && isStudentRole) {
      clientApiFetch(`/api/v1/lms/live-sessions/${sid}/leave`, {
        method: "POST",
        locale,
        body: JSON.stringify({}),
      }).catch(() => {});
    }
  }

  const loadPortalSchedule = useCallback(async () => {
    if (!activeChild?.id || portalTab !== "fees") return;
    try {
      const res = await clientApiFetch<typeof portalSchedule>(
        `/api/v1/finance/tuition/portal/students/${activeChild.id}/schedule`,
        { locale },
      );
      setPortalSchedule(res);
    } catch {
      setPortalSchedule(null);
    }
  }, [activeChild?.id, portalTab, locale]);

  useEffect(() => {
    loadPortalSchedule();
  }, [loadPortalSchedule]);

  async function handleUploadBankReceipt(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedInvoiceId || !bankRef.trim() || !transferAmount) return;
    setNotice(null);
    setErrorMsg(null);
    try {
      const idempotencyKey =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
      const receipt = await clientApiFetch<{ receipt_id?: string; id?: string }>(
        "/api/v1/finance/tuition/portal/bank-transfer",
        {
          method: "POST",
          locale,
          headers: { "Idempotency-Key": idempotencyKey },
          body: JSON.stringify({
            invoice_id: selectedInvoiceId,
            installment_id: selectedInstallmentId || null,
            amount: Number(transferAmount),
            external_reference: bankRef.trim(),
            currency_code: activeChild?.invoices.find((i) => i.id === selectedInvoiceId)?.currency_code || data?.currency_code || "USD",
          }),
        },
      );
      const rid = receipt.receipt_id || receipt.id;
      if (proofFile && rid) {
        const fd = new FormData();
        fd.append("file", proofFile);
        await clientApiFetch(`/api/v1/finance/receipts/${rid}/proof`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      setBankRef("");
      setProofFile(null);
      setNotice(isAr ? "تم إرسال إيصال التحويل البنكي للمراجعة بنجاح." : "Bank transfer receipt submitted for verification.");
      await loadOverview();
      await loadPortalSchedule();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit bank transfer.");
    }
  }

  async function handleOnlineCheckout(ikey: string) {
    if (!activeChild || !selectedInvoiceId || !selectedGateway) return;
    setNotice(null);
    setErrorMsg(null);
    const inv = activeChild.invoices.find((i) => i.id === selectedInvoiceId);
    if (!inv) return;
    const entered = Number(transferAmount);
    const due = entered > 0 ? entered : Math.max(0, inv.total_amount - inv.paid_amount);
    try {
      const res = await createStudentOnlineCheckoutApi(
        {
          provider: selectedGateway,
          payment_purpose: "TUITION_INVOICE",
          amount: due,
          currency_code: inv.currency_code,
          student_id: activeChild.id,
          invoice_id: inv.id,
          campus_id: activeChild.campus_id,
          return_url: window.location.href,
        },
        ikey,
        locale,
      );
      const checkoutUrl = typeof res.checkout_url === "string" ? res.checkout_url : "";
      if (checkoutUrl && /^https?:\/\//i.test(checkoutUrl)) {
        window.location.assign(checkoutUrl);
        return;
      }
      setNotice(
        isAr
          ? `تم إنشاء معاملة الدفع الإلكتروني (${res.status || "PENDING"}).`
          : `Online checkout initiated (${res.status || "PENDING"}).`,
      );
      await loadOverview();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Online checkout failed.");
    }
  }

  async function handleSavePayout(ikey: string) {
    if (!data?.teacher_profile) return;
    setNotice(null);
    setErrorMsg(null);
    try {
      await upsertStaffPayoutMethodApi(
        data.teacher_profile.id,
        {
          payout_method: payoutMethod,
          account_holder_name: holderName.trim(),
          currency_code: data.teacher_profile.currency_code || "USD",
          bank_name: bankName.trim() || undefined,
          iban: iban.trim() || undefined,
        },
        ikey,
        locale,
      );
      setNotice(isAr ? "تم حفظ طريقة استلام الراتب بنجاح." : "Payout method saved.");
      await loadOverview();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save payout method.");
    }
  }

  async function handleSendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!activeThreadId || !newMessage.trim()) return;
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/communications/chat/threads/${activeThreadId}/messages`, {
        method: "POST",
        locale,
        body: JSON.stringify({ body: newMessage.trim() }),
      });
      setNewMessage("");
      const updated = await clientApiFetch<ChatMessageRow[]>(
        `/api/v1/communications/chat/threads/${activeThreadId}/messages`,
        { locale },
      );
      setMessages(Array.isArray(updated) ? updated : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to send message.");
    }
  }

  const termsAr = getInstitutionTerms(institutionType, "ar");
  const termsEn = getInstitutionTerms(institutionType, "en");
  const sectorMeta = SECTOR_CATALOG.find((s) => s.code === sectorType) || SECTOR_CATALOG[0];
  const portalModeMeta = POLICY_LABELS.portal_mode[portalMode];

  const portalGreeting = (() => {
    const uName = data?.user
      ? isAr
        ? data.user.full_name_ar || data.user.full_name_en
        : data.user.full_name_en || data.user.full_name_ar
      : "";
    if (portalMode === "STUDENT_SELF_SERVICE") {
      return {
        title: isAr
          ? `أهلاً بك ${uName ? `يا ${uName}` : ""} — بوابة الخدمة الذاتية للطالب الجامعي`
          : `Welcome${uName ? `, ${uName}` : ""} — University Student Self-Service`,
        subtitle: isAr
          ? "تابع مقررات الفصل، الساعات المعتمدة، المعدل التراكمي، السجل الأكاديمي الرسمي، والمكتبة الرقمية."
          : "Manage semester courses, credit hours, cumulative GPA, official transcripts, LMS & digital library.",
      };
    }
    if (portalMode === "TRAINEE_PORTAL") {
      return {
        title: isAr
          ? `مرحباً ${uName || ""} — بوابة المتدرب والدورات المهنية`
          : `Welcome${uName ? `, ${uName}` : ""} — Trainee & Cohort Portal`,
        subtitle: isAr
          ? "الوصول إلى الدورات المسجلة، الفصول المباشرة، سجل الحضور، شهادات الإتمام الموثقة بـ QR، ومدفوعات الدورات."
          : "Access enrolled cohorts, live classrooms, attendance, QR completion certificates & course payments.",
      };
    }
    if (portalMode === "PARENT_CARE_LOG") {
      return {
        title: isAr
          ? `مرحباً ${uName || ""} — بوابة ولي الأمر وسجل الرعاية اليومي`
          : `Welcome${uName ? `, ${uName}` : ""} — Parent Daily Care Log`,
        subtitle: isAr
          ? "متابعة فورية لوجبات الطفل، القيلولة، المزاج، الأنشطة، وتوثيق الشخص المخوّل بالاستلام وإيصالات الاشتراك الشهري."
          : "Live daily care timeline (meals, naps, mood, activities), authorized pickup verification & monthly subscription receipts.",
      };
    }
    return {
      title: isAr
        ? `مرحباً ${uName || ""} — ${termsAr.portalTitle}`
        : `Welcome${uName ? `, ${uName}` : ""} — ${termsEn.portalTitle}`,
      subtitle: isAr
        ? "متابعة الحضور، الجدول الدراسي، الدرجات والاختبارات، الدروس الإلكترونية، والرسوم الدراسية."
        : "Track attendance, timetables, grades & exams, online learning, library books & tuition fees.",
    };
  })();

  const visiblePortalTabs = (() => {
    const list: Array<[typeof portalTab, string, string]> = [];
    if (portalMode === "PARENT_CARE_LOG") {
      list.push(["care_log", "Daily Care & Pickup Log", "سجل الرعاية اليومي والاستلام"]);
      list.push(["overview", "Attendance & Profile", "الحضور وملف الطفل"]);
      list.push(["fees", "Monthly Subscriptions", "الاشتراكات الشهرية والإيصالات"]);
      list.push(["documents", "Documents & Downloads", "الوثائق والملفات"]);
      if (enabledModules.library === true) list.push(["library", "Library", "المكتبة"]);
      if (enabledModules.lms === true) list.push(["lms", "Learning Activities", "الأنشطة التعليمية"]);
    } else if (portalMode === "STUDENT_SELF_SERVICE") {
      list.push(["overview", "Semester Courses & Credits", "المقررات والساعات المعتمدة"]);
      list.push(["student_affairs", "Academic & Student Affairs", "الخدمات الأكاديمية وشؤون الطلاب"]);
      list.push(["timetable", "Class Schedule", "جدول المحاضرات"]);
      list.push(["grades", "GPA, Transcript & Exams", "المعدل والسجل الأكاديمي والاختبارات"]);
      if (enabledModules.lms !== false) {
        list.push(["lms", "LMS & Live Lectures", "المقررات والمحاضرات المباشرة"]);
        list.push(["credentials", "My Programs & Certificates", "الشهادات والبرامج التراكمية"]);
        list.push(["cefr", "CEFR Language & Placement", "اختبارات تحديد المستوى واللغات (CEFR)"]);
      }
      if (enabledModules.library !== false) list.push(["library", "Digital Library OPAC", "المكتبة الرقمية (OPAC)"]);
      list.push(["fees", "Tuition & Installments", "الرسوم والأقساط الجامعية"]);
      list.push(["documents", "Official Documents", "الوثائق والشهادات"]);
    } else if (portalMode === "TRAINEE_PORTAL") {
      list.push(["overview", "Enrolled Courses & Attendance", "الدورات المسجلة والحضور"]);
      if (enabledModules.lms !== false) {
        list.push(["lms", "Courses & Live Classes", "الدورات والفصول المباشرة"]);
        list.push(["credentials", "My Programs & Certificates", "الشهادات والبرامج التراكمية"]);
        list.push(["cefr", "CEFR Language & Placement", "اختبارات تحديد المستوى واللغات (CEFR)"]);
      }
      list.push(["timetable", "Training Schedule", "جدول الدورات"]);
      if (enabledModules.remote_exams !== false) list.push(["grades", "Assessments & Grades", "التقييمات والاختبارات"]);
      list.push(["documents", "QR Completion Certificates", "شهادات الإتمام (QR) والوثائق"]);
      list.push(["fees", "Course Payments", "رسوم الدورات والمدفوعات"]);
      if (enabledModules.library !== false) list.push(["library", "Reference Library", "مكتبة المراجع"]);
    } else {
      // PARENT_AND_STUDENT (K-12 / Group — preserves 100% of alwaha functionality)
      list.push(["overview", "Overview & Attendance", "الملخص والحضور"]);
      if (enabledModules.nursery_care_log === true) {
        list.push(["care_log", "Daily Care Log", "سجل الرعاية اليومي"]);
      }
      list.push(["timetable", "Timetable", "الجدول الدراسي"]);
      if (enabledModules.textbook_kits !== false) {
        list.push(["textbooks", "Textbooks & Resources", "الكتب والمصادر"]);
      }
      if (enabledModules.library !== false) {
        list.push(["library", "School Library & Issued Books", "المكتبة والكتب المسلّمة"]);
      }
      if (enabledModules.remote_exams !== false) {
        list.push(["grades", "Grades & Exams", "الدرجات والاختبارات"]);
      }
      list.push(["fees", "Fees & Receipts", "الرسوم والإيصالات"]);
      list.push(["documents", "My Documents & Downloads", "الوثائق والملفات"]);
      if (enabledModules.lms !== false) {
        list.push(["lms", "LMS & Live Classes", "الدروس والفصول المباشرة"]);
        list.push(["credentials", "My Programs & Certificates", "الشهادات والبرامج التراكمية"]);
        list.push(["cefr", "CEFR Language & Placement", "اختبارات تحديد المستوى واللغات (CEFR)"]);
      }
    }
    if (hasManagedTeamLicense) {
      list.push(["my_team", "My Team", "فريقي (مقاعد المؤسسة)"]);
    }
    if (isStaff || data?.teacher_profile) {
      list.push(["teacher", "Faculty Schedule, Payslips & Maintenance", "بوابة المعلم والرواتب والصيانة"]);
    }
    list.push(["messages", "Messages", "المحادثات والتنبيهات"]);
    return list;
  })();

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <NextPersistentTopbar
        titleAr={`${brand.brand_name_ar} — ${portalModeMeta.ar}`}
        titleEn={`${brand.brand_name_en} — ${portalModeMeta.en}`}
        subtitleAr={`${termsAr.entityTypeLabel} • ${sectorMeta.short_ar}`}
        subtitleEn={`${termsEn.entityTypeLabel} • ${sectorMeta.short_en}`}
        hideTenantSelectors
        enableAiCopilot
        aiSurface="portal"
        aiModuleScope={portalTab}
        aiInstitutionType={institutionType}
        aiUserRoleHint={portalMode === "STUDENT_SELF_SERVICE" ? "STUDENT" : "PARENT"}
        onNavigateModule={(tab) => {
          const validTabs = new Set([
            "overview",
            "care_log",
            "timetable",
            "textbooks",
            "library",
            "grades",
            "fees",
            "documents",
            "credentials",
            "cefr",
            "my_team",
            "student_affairs",
            "lms",
            "teacher",
            "messages",
          ]);
          const aliasMap: Record<string, string> = {
            academics: "grades",
            finance: "fees",
          };
          const mapped = aliasMap[tab] || tab;
          if (validTabs.has(mapped)) {
            setPortalTab(mapped as typeof portalTab);
          }
        }}
        rightSlot={
          isStaff ? (
            <Link
              href="/dashboard"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-white/10"
            >
              {isAr ? "لوحة الإدارة" : "Admin Dashboard"}
            </Link>
          ) : undefined
        }
      />

      <main className="mx-auto max-w-6xl space-y-6 p-6">
        {/* Adaptive Portal Welcome Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-2xs dark:border-white/10 dark:bg-slate-900">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200/80 bg-white p-1.5 shadow-2xs dark:border-white/15">
              <img
                src={
                  brand.logo_light_url &&
                  !brand.logo_light_url.endsWith("/default-school-logo.svg") &&
                  !brand.logo_light_url.endsWith("/logo-light.svg")
                    ? brand.logo_light_url
                    : "/brand/eduerp-logo-128.png"
                }
                alt={isAr ? brand.brand_name_ar : brand.brand_name_en}
                referrerPolicy="no-referrer"
                onError={(e) => {
                  const img = e.currentTarget;
                  if (!img.dataset.fallback) {
                    img.dataset.fallback = "1";
                    img.src = "/brand/eduerp-logo-128.png";
                  }
                }}
                className="h-full w-full object-contain"
              />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-extrabold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/50 dark:text-indigo-200">
                  <span>{isAr ? termsAr.entityTypeLabel : termsEn.entityTypeLabel}</span>
                  <span>•</span>
                  <span>{isAr ? sectorMeta.short_ar : sectorMeta.short_en}</span>
                </span>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  {isAr ? portalModeMeta.ar : portalModeMeta.en}
                </span>
              </div>
              <h1 className="mt-1.5 text-base font-extrabold text-slate-900 dark:text-white">
                {portalGreeting.title}
              </h1>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {portalGreeting.subtitle}
              </p>
            </div>
          </div>
          {activeChild && portalMode === "STUDENT_SELF_SERVICE" && (
            <a
              href={`/api/v1/academics/students/${activeChild.id}/transcript-pdf?lang=${locale}`}
              target="_blank"
              rel="noreferrer"
              className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white shadow-xs hover:bg-indigo-700"
            >
              🎓 {isAr ? "تحميل السجل الأكاديمي الرسمي PDF" : "Download Official Transcript PDF"}
            </a>
          )}
        </div>
        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
            {errorMsg}
          </div>
        )}

        {loading ? (
          <div className="rounded-xl border bg-white p-10 text-center text-xs text-slate-500">
            {isAr ? "جاري تحميل بيانات البوابة من قاعدة البيانات..." : "Loading live portal data..."}
          </div>
        ) : (
          <>
            {/* Global LIVE Class Banner whenever a class is LIVE */}
            {liveNowSessions.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-rose-500/50 bg-gradient-to-r from-rose-600 to-indigo-700 p-4 text-white shadow-lg">
                <div className="flex items-center gap-3">
                  <span className="inline-flex h-3 w-3 animate-ping rounded-full bg-white" />
                  <div>
                    <div className="text-[11px] font-extrabold uppercase tracking-wider text-rose-100">
                      {isAr ? "حصة مباشرة قيد البث الآن!" : "LIVE CLASS IN PROGRESS"}
                    </div>
                    <div className="text-sm font-extrabold">
                      {isAr ? liveNowSessions[0].title_ar : liveNowSessions[0].title_en}
                      {liveNowSessions[0].teacher_name_en
                        ? ` · ${isAr ? liveNowSessions[0].teacher_name_ar || liveNowSessions[0].teacher_name_en : liveNowSessions[0].teacher_name_en}`
                        : ""}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => handleJoinLiveSession(liveNowSessions[0])}
                  className="rounded-xl bg-white px-5 py-2 text-xs font-extrabold text-rose-700 shadow-sm hover:bg-rose-50"
                >
                  {isAr ? "🎥 انضمام للحصة المباشرة" : "🎥 Join Live Class"}
                </button>
              </div>
            )}

            {/* Child / Student Selector & Official PDF CTA */}
            {data && data.children.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  {portalMode === "STUDENT_SELF_SERVICE" || portalMode === "TRAINEE_PORTAL" ? (
                    activeChild && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="rounded-lg bg-indigo-600 px-3 py-1.5 font-extrabold text-white">
                          {isAr ? activeChild.name_ar : activeChild.name_en} ({activeChild.admission_no})
                        </span>
                        <span className="font-semibold text-slate-500">
                          {isAr ? activeChild.grade_ar : activeChild.grade_en} {activeChild.section_name}
                        </span>
                        {activeChild.ministry_record?.grade9_or_12_candidate_seat_no && (
                          <span className="rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800">
                            {isAr
                              ? `رقم الجلوس الوزاري: ${activeChild.ministry_record.grade9_or_12_candidate_seat_no}`
                              : `MoE Seat No: ${activeChild.ministry_record.grade9_or_12_candidate_seat_no}`}
                          </span>
                        )}
                        {activeChild.ministry_record?.oas_coordination_no && (
                          <span className="rounded-full border border-blue-300 bg-blue-50 px-2.5 py-0.5 text-[11px] font-bold text-blue-800">
                            {isAr
                              ? `التنسيق الموحد (OAS): ${activeChild.ministry_record.oas_coordination_no}`
                              : `OAS No: ${activeChild.ministry_record.oas_coordination_no}`}
                          </span>
                        )}
                        {activeChild.ministry_record?.ministry_graduation_attestation_no && (
                          <span className="rounded-full border border-indigo-300 bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-800">
                            {isAr
                              ? `التصديق الوزاري: ${activeChild.ministry_record.ministry_graduation_attestation_no}`
                              : `Attestation: ${activeChild.ministry_record.ministry_graduation_attestation_no}`}
                          </span>
                        )}
                      </div>
                    )
                  ) : (
                    data.children.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => setActiveChildId(c.id)}
                        className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                          activeChild?.id === c.id
                            ? "bg-indigo-600 text-white"
                            : "border border-slate-200 text-slate-700 dark:border-white/10 dark:text-slate-300"
                        }`}
                      >
                        {isAr ? c.name_ar : c.name_en} ({c.admission_no})
                      </button>
                    ))
                  )}
                </div>
                {activeChild && (
                  <div className="flex flex-wrap gap-2">
                    {portalMode === "STUDENT_SELF_SERVICE" ? (
                      <a
                        href={`/api/v1/academics/students/${activeChild.id}/transcript-pdf?lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                      >
                        {isAr ? "السجل الأكاديمي PDF" : "Official Transcript PDF"}
                      </a>
                    ) : activeChild.current_term_id ? (
                      <a
                        href={`/api/v1/academics/students/${activeChild.id}/report-card?term_id=${activeChild.current_term_id}&lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                      >
                        {isAr ? "تحميل كشف الدرجات PDF" : "Download Report Card"}
                      </a>
                    ) : null}
                  </div>
                )}
              </div>
            )}

            {/* Adaptive Portal Navigation Tabs */}
            <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
              {visiblePortalTabs.map(([id, en, ar]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setPortalTab(id)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-bold ${
                    portalTab === id
                      ? "bg-indigo-600 text-white"
                      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
                  }`}
                >
                  {isAr ? ar : en}
                </button>
              ))}
            </div>

            {/* Kindergarten / Nursery Daily Care Timeline Tab (PARENT_CARE_LOG) */}
            {portalTab === "care_log" && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50/70 p-4 dark:border-teal-500/30 dark:bg-teal-950/30">
                  <div>
                    <h2 className="text-sm font-extrabold text-teal-950 dark:text-teal-100">
                      🧸 {isAr ? "الخط الزمني للرعاية اليومية وتوثيق الاستلام" : "Child Daily Care Timeline & Authorized Pickup"}
                    </h2>
                    <p className="mt-0.5 text-xs text-teal-800 dark:text-teal-200">
                      {isAr
                        ? "تحديثات مباشرة من مربية الروضة حول الوجبات والقيلولة والمزاج والأنشطة واستلام الطفل."
                        : "Live caregiver updates covering meals, naps, mood, activities & authorized pickup verification."}
                    </p>
                  </div>
                  {activeChild && (
                    <span className="rounded-full bg-white px-3 py-1 text-xs font-bold text-teal-900 shadow-2xs dark:bg-slate-900 dark:text-teal-200">
                      {isAr ? activeChild.name_ar : activeChild.name_en} · {activeChild.section_name || (isAr ? "الروضة" : "Nursery")}
                    </span>
                  )}
                </div>

                {liveCareLogs.length === 0 ? (
                  <div className="rounded-xl border border-dashed bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
                    {isAr
                      ? "لا توجد تحديثات رعاية يومية مسجلة لهذا الطفل حتى الآن."
                      : "No daily care updates have been logged for this child yet."}
                  </div>
                ) : (
                  <div className="space-y-3">
                    {liveCareLogs.map((log) => (
                      <div
                        key={log.id}
                        className="rounded-2xl border bg-white p-4 text-xs shadow-2xs dark:border-white/10 dark:bg-slate-900"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2.5 dark:border-white/10">
                          <div className="flex items-center gap-2">
                            <span className="rounded-lg bg-indigo-50 px-2.5 py-1 font-mono font-bold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-200">
                              📅 {log.log_date}
                            </span>
                            <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-bold text-emerald-800">
                              {log.mood}
                            </span>
                          </div>
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-extrabold ${
                              log.pickup_verified
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {log.pickup_verified
                              ? isAr
                                ? `✓ تم الاستلام (${log.pickup_authorized_person || "ولي الأمر"})`
                                : `✓ Picked up (${log.pickup_authorized_person || "Guardian"})`
                              : isAr
                                ? `المخوّل بالاستلام: ${log.pickup_authorized_person || "ولي الأمر المسجل"}`
                                : `Authorized Pickup: ${log.pickup_authorized_person || "Registered Guardian"}`}
                          </span>
                        </div>
                        <div className="mt-3 grid gap-3 sm:grid-cols-3">
                          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                            <div className="font-bold text-slate-600 dark:text-slate-300">
                              🍽 {isAr ? "الوجبات" : "Meals"}
                            </div>
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {(log.meals_json || []).length === 0 ? (
                                <span className="text-slate-400">—</span>
                              ) : (
                                log.meals_json.map((m, idx) => (
                                  <span key={idx} className="rounded border bg-white px-2 py-0.5 text-[10px] font-semibold dark:border-white/10 dark:bg-slate-900">
                                    {m.meal_type}: {m.status}
                                  </span>
                                ))
                              )}
                            </div>
                          </div>
                          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                            <div className="font-bold text-slate-600 dark:text-slate-300">
                              😴 {isAr ? "القيلولة والراحة" : "Nap Time"}
                            </div>
                            <div className="mt-1.5 font-mono font-semibold">
                              {log.nap_start_time?.slice(0, 5) || "—"} – {log.nap_end_time?.slice(0, 5) || "—"}
                              {log.nap_duration_minutes ? ` (${log.nap_duration_minutes}m)` : ""}
                            </div>
                            {log.nap_notes && <div className="mt-1 text-[11px] text-slate-500">{log.nap_notes}</div>}
                          </div>
                          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                            <div className="font-bold text-slate-600 dark:text-slate-300">
                              🎨 {isAr ? "الأنشطة وملاحظات المربية" : "Activities & Notes"}
                            </div>
                            <div className="mt-1 text-[11px] text-slate-700 dark:text-slate-200">
                              {log.activities_text || "—"}
                            </div>
                            {log.caregiver_notes && (
                              <div className="mt-1 text-[11px] text-slate-500">{log.caregiver_notes}</div>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {portalTab === "overview" && (
              activeChild ? (
                <div className="space-y-6">
                  <div className="grid gap-4 sm:grid-cols-4">
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "نسبة الحضور" : "Attendance Rate"}</div>
                      <div className="mt-1 text-2xl font-extrabold">{activeChild.attendance_rate}%</div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">
                        {portalMode === "STUDENT_SELF_SERVICE"
                          ? isAr ? "المعدل التراكمي (CGPA)" : "Cumulative GPA"
                          : isAr ? "المعدل الأكاديمي" : "Academic Average"}
                      </div>
                      <div className="mt-1 text-2xl font-extrabold">
                        {portalMode === "STUDENT_SELF_SERVICE" && studentTranscript
                          ? `${studentTranscript.cumulative_gpa.toFixed(2)} / 4.00`
                          : activeChild.gpa_pct !== null
                            ? `${activeChild.gpa_pct}%`
                            : "—"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">
                        {portalMode === "STUDENT_SELF_SERVICE"
                          ? isAr ? "الساعات المعتمدة المسجلة" : "Enrolled Credit Hours"
                          : portalMode === "TRAINEE_PORTAL"
                            ? isAr ? "الدورات النشطة" : "Active Courses"
                            : isAr ? "رصيد محفظة المقصف" : "Canteen Wallet"}
                      </div>
                      <div className="mt-1 text-2xl font-extrabold">
                        {portalMode === "STUDENT_SELF_SERVICE" && studentTranscript
                          ? `${studentTranscript.enrolled_credit_hours.toFixed(1)} Cr`
                          : portalMode === "TRAINEE_PORTAL"
                            ? String(data?.courses?.length || 0)
                            : activeChild.wallet
                              ? `${activeChild.wallet.balance.toLocaleString()} ${data?.currency_code}`
                              : "—"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">
                        {isAr ? termsAr.academicUnits : termsEn.academicUnits}
                      </div>
                      <div className="mt-1 text-sm font-bold">
                        {(isAr ? activeChild.grade_ar : activeChild.grade_en) || "—"} {activeChild.section_name}
                      </div>
                    </div>
                  </div>

                  {/* P10-P15 Self-Service Cards: Exam Seating & QR Permits, Smart Passes, Clearance Progress & Custody */}
                  {((activeChild.exam_seating?.length || 0) > 0 ||
                    (activeChild.campus_passes?.length || 0) > 0 ||
                    (activeChild.clearance_requests?.length || 0) > 0 ||
                    (activeChild.library_loans?.length || 0) > 0 ||
                    (activeChild.lab_custody_items?.length || 0) > 0) && (
                    <div className="grid gap-4 lg:grid-cols-2">
                      {((activeChild.exam_seating?.length || 0) > 0 || (activeChild.campus_passes?.length || 0) > 0) && (
                        <div className="rounded-xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
                          <h3 className="text-sm font-bold">
                            🪪 {isAr ? "بطاقة الدخول الذكية وتصاريح قاعات الاختبارات (QR)" : "Smart Campus ID & QR Exam Entry Permits"}
                          </h3>
                          {(activeChild.exam_seating || []).length > 0 && (
                            <div className="mt-3 space-y-2">
                              {(activeChild.exam_seating || []).map((es) => (
                                <div key={es.seat_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-indigo-50/50 p-2.5 dark:border-indigo-500/20 dark:bg-indigo-950/25">
                                  <div>
                                    <div className="font-bold text-indigo-900 dark:text-indigo-200">
                                      {es.course_code} — {isAr ? es.exam_title_ar : es.exam_title_en}
                                    </div>
                                    <div className="text-[11px] text-slate-600 dark:text-slate-300">
                                      {isAr ? es.room_display_ar : es.room_display_en} · {isAr ? "المقعد" : "Seat"}: <span className="font-mono font-bold">{es.seat_number}</span> · {es.exam_date} ({es.start_time}–{es.end_time})
                                    </div>
                                  </div>
                                  <a
                                    href={`${es.permit_pdf_url}?locale=${locale}`}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
                                  >
                                    🖨️ {isAr ? "تصريح الاختبار PDF" : "Exam Permit PDF"}
                                  </a>
                                </div>
                              ))}
                            </div>
                          )}
                          {(activeChild.campus_passes || []).length > 0 && (
                            <div className="mt-3 space-y-2">
                              {(activeChild.campus_passes || []).map((cp) => (
                                <div key={cp.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2.5 dark:border-white/10">
                                  <div>
                                    <span className="font-mono font-bold">{cp.pass_code}</span>
                                    <span className="mx-2 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
                                      {cp.status}
                                    </span>
                                    {(cp.room_display_ar || cp.seat_number) && (
                                      <div className="mt-0.5 text-[11px] text-slate-500">
                                        {isAr ? cp.room_display_ar : cp.room_display_en} {cp.seat_number ? `• ${cp.seat_number}` : ""}
                                      </div>
                                    )}
                                  </div>
                                  <a
                                    href={`${cp.badge_pdf_url}?locale=${locale}`}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
                                  >
                                    🪪 {isAr ? "بطاقة الحرم PDF" : "Campus Pass PDF"}
                                  </a>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {((activeChild.clearance_requests?.length || 0) > 0 ||
                        (activeChild.library_loans?.length || 0) > 0 ||
                        (activeChild.lab_custody_items?.length || 0) > 0) && (
                        <div className="rounded-xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
                          <h3 className="text-sm font-bold">
                            📋 {isAr ? "متابعة إخلاء الطرف وعُهد المكتبة والمعامل" : "Digital Clearance Tracker & Library/Lab Custody"}
                          </h3>
                          {(activeChild.clearance_requests || []).map((cr) => (
                            <div key={cr.id} className="mt-3 rounded-lg border p-3 dark:border-white/10">
                              <div className="flex items-center justify-between">
                                <span className="font-mono font-bold">{cr.request_number}</span>
                                <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${cr.status === "APPROVED_COMPLETED" ? "bg-emerald-100 text-emerald-800" : cr.status === "ON_HOLD" ? "bg-rose-100 text-rose-800" : "bg-amber-100 text-amber-800"}`}>
                                  {cr.status}
                                </span>
                              </div>
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {cr.signoffs.map((sg) => (
                                  <span
                                    key={sg.station_code}
                                    className={`rounded-md border px-2 py-0.5 text-[10px] font-semibold ${
                                      sg.decision === "CLEARED" || sg.decision === "WAIVED_OVERRIDE"
                                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                        : sg.decision === "HOLD_ACTIVE"
                                          ? "border-rose-200 bg-rose-50 text-rose-800"
                                          : "border-slate-200 bg-slate-50 text-slate-600"
                                    }`}
                                  >
                                    {isAr ? sg.station_name_ar : sg.station_name_en}: {sg.decision}
                                  </span>
                                ))}
                              </div>
                            </div>
                          ))}
                          {(activeChild.library_loans || []).length > 0 && (
                            <div className="mt-3">
                              <div className="font-bold text-slate-600 dark:text-slate-300">
                                📚 {isAr ? "إعارات المكتبة" : "Library Loans"} ({activeChild.library_loans?.length})
                              </div>
                              <div className="mt-1.5 space-y-1">
                                {(activeChild.library_loans || []).slice(0, 5).map((ln) => (
                                  <div key={ln.id} className="flex items-center justify-between rounded border px-2.5 py-1.5 dark:border-white/10">
                                    <span>{isAr ? ln.title_ar : ln.title_en} (<span className="font-mono">{ln.barcode}</span>)</span>
                                    <span className="font-mono text-[10px] font-bold">{ln.status}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                          {(activeChild.lab_custody_items || []).length > 0 && (
                            <div className="mt-3">
                              <div className="font-bold text-slate-600 dark:text-slate-300">
                                🔬 {isAr ? "عُهد المعامل والأجهزة" : "Lab Equipment Custody"} ({activeChild.lab_custody_items?.length})
                              </div>
                              <div className="mt-1.5 space-y-1">
                                {(activeChild.lab_custody_items || []).slice(0, 5).map((ci) => (
                                  <div key={ci.id} className="flex items-center justify-between rounded border px-2.5 py-1.5 dark:border-white/10">
                                    <span>{isAr ? ci.name_ar : ci.name_en} (<span className="font-mono">{ci.asset_tag}</span>)</span>
                                    <span className="font-mono text-[10px] font-bold">{ci.status}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {/* University Semester Courses & Credit Hours Table */}
                  {portalMode === "STUDENT_SELF_SERVICE" && studentTranscript && (
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h2 className="text-sm font-bold">
                          🎓 {isAr ? "المقررات المسجلة والساعات المعتمدة" : "Semester Courses & Credit Hours"}
                        </h2>
                        <a
                          href={`/api/v1/academics/students/${activeChild.id}/transcript-pdf?lang=${locale}`}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
                        >
                          🖨️ {isAr ? "السجل الأكاديمي PDF" : "Official Transcript PDF"}
                        </a>
                      </div>
                      {studentTranscript.courses.length === 0 ? (
                        <div className="mt-3 text-xs text-slate-500">
                          {isAr ? "لا توجد مقررات مسجلة حالياً." : "No courses registered yet."}
                        </div>
                      ) : (
                        <div className="mt-3 overflow-x-auto text-xs">
                          <table className="w-full text-start">
                            <thead className="border-b bg-slate-50 dark:bg-slate-800">
                              <tr>
                                <th className="px-3 py-2">{isAr ? "الرمز" : "Code"}</th>
                                <th className="px-3 py-2">{isAr ? "المقرر" : "Course"}</th>
                                <th className="px-3 py-2">{isAr ? "الساعات" : "Credits"}</th>
                                <th className="px-3 py-2">{isAr ? "التقدير" : "Grade"}</th>
                                <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y dark:divide-white/5">
                              {studentTranscript.courses.map((c, idx) => (
                                <tr key={`${c.subject_id}-${idx}`}>
                                  <td className="px-3 py-2 font-mono font-bold">{c.course_code}</td>
                                  <td className="px-3 py-2 font-semibold">{isAr ? c.course_name_ar : c.course_name_en}</td>
                                  <td className="px-3 py-2 font-mono">{c.credit_hours.toFixed(1)}</td>
                                  <td className="px-3 py-2 font-mono font-bold">{c.letter_grade}</td>
                                  <td className="px-3 py-2 font-mono text-[11px]">{c.status}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  )}

                  {Array.isArray(activeChild.lecture_deprivation) && activeChild.lecture_deprivation.length > 0 && (
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <h2 className="text-sm font-bold">
                        {isAr ? "⚠️ نسب الغياب والإنذارات الأكاديمية والحرمان (DN)" : "⚠️ Course Absence % & Exam Deprivation (DN)"}
                      </h2>
                      <div className="mt-3 overflow-x-auto">
                        <table className="w-full text-start text-xs">
                          <thead className="border-b bg-slate-50 dark:bg-slate-800">
                            <tr>
                              <th className="px-3 py-2">{isAr ? "المقرر" : "Course"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "المحاضرات" : "Sessions"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "الغياب" : "Absent"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "النسبة %" : "Absence %"}</th>
                              <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y dark:divide-white/5">
                            {activeChild.lecture_deprivation.map((d, idx) => (
                              <tr key={`${d.course_code}-${idx}`}>
                                <td className="px-3 py-2 font-semibold">
                                  <span className="font-mono">{d.course_code}</span> — {isAr ? d.course_name_ar : d.course_name_en}
                                </td>
                                <td className="px-3 py-2 text-center font-mono">{d.total_sessions}</td>
                                <td className="px-3 py-2 text-center font-mono font-bold text-rose-700">{d.absent_sessions}</td>
                                <td className="px-3 py-2 text-center font-mono font-extrabold">{d.absence_percent}%</td>
                                <td className="px-3 py-2">
                                  <span
                                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                      d.deprivation_status === "DEPRIVED_DN"
                                        ? "bg-rose-100 text-rose-800"
                                        : d.deprivation_status === "WARNING_15"
                                          ? "bg-amber-100 text-amber-800"
                                          : "bg-emerald-100 text-emerald-800"
                                    }`}
                                  >
                                    {d.deprivation_status === "DEPRIVED_DN"
                                      ? isAr
                                        ? "محروم من الامتحان (DN)"
                                        : "Deprived (DN)"
                                      : d.deprivation_status === "WARNING_15"
                                        ? isAr
                                          ? "إنذار غياب (15%+)"
                                          : "Warning (15%+)"
                                        : isAr
                                          ? "منتظم"
                                          : "Good Standing"}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "سجل الحضور الأخير" : "Recent Attendance"}</h2>
                    {activeChild.recent_attendance.length === 0 ? (
                      <div className="mt-3 text-xs text-slate-500">
                        {isAr ? "لا توجد سجلات حضور مسجلة بعد." : "No attendance records logged yet."}
                      </div>
                    ) : (
                      <div className="mt-3 divide-y text-xs">
                        {activeChild.recent_attendance.map((a, idx) => (
                          <div key={idx} className="flex items-center justify-between py-2">
                            <span className="font-mono">{a.date}</span>
                            <span className="font-bold">{a.status}</span>
                            <span className="text-slate-500">{a.note || "—"}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="rounded-xl border border-dashed bg-white p-10 text-center text-sm text-slate-500 dark:border-white/10 dark:bg-slate-900">
                  {isAr
                    ? "لا يوجد طلاب مرتبطون بهذا الحساب حالياً. تواصل مع إدارة المدرسة لربط ملف الطالب."
                    : "No students are linked to this account yet. Contact school administration to link a student profile."}
                </div>
              )
            )}

            {portalTab === "timetable" && (() => {
              const ttSlots = activeChild?.timetable?.length
                ? activeChild.timetable
                : data?.teacher_profile?.timetable || [];
              const dayLabels = [
                { day: 0, en: "Sunday", ar: "الأحد" },
                { day: 1, en: "Monday", ar: "الإثنين" },
                { day: 2, en: "Tuesday", ar: "الثلاثاء" },
                { day: 3, en: "Wednesday", ar: "الأربعاء" },
                { day: 4, en: "Thursday", ar: "الخميس" },
                { day: 5, en: "Friday", ar: "الجمعة" },
                { day: 6, en: "Saturday", ar: "السبت" },
              ];
              const extraDays = new Set(ttSlots.map((s) => s.day_of_week));
              const visDays = dayLabels.filter((d) => d.day <= 4 || extraDays.has(d.day));
              const bands = Array.from(
                new Set(ttSlots.map((s) => `${s.start_time.slice(0, 5)}-${s.end_time.slice(0, 5)}`)),
              ).sort();

              return (
                <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-bold">{isAr ? "الجدول الدراسي الأسبوعي المباشر" : "Live Weekly Timetable"}</h2>
                      <p className="text-[11px] text-slate-500">
                        {activeChild
                          ? `${isAr ? activeChild.grade_ar : activeChild.grade_en} — ${activeChild.section_name}`
                          : data?.teacher_profile
                            ? isAr
                              ? `جدول المعلم: ${data.teacher_profile.full_name_ar}`
                              : `Teacher Schedule: ${data.teacher_profile.full_name_en}`
                            : ""}
                      </p>
                    </div>
                    {activeChild && (
                      <a
                        href={`/api/v1/portal/documents/pdf/${activeChild.id}/timetable?lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-500"
                      >
                        🖨️ {isAr ? "طباعة الجدول PDF" : "Print Timetable PDF"}
                      </a>
                    )}
                  </div>

                  {ttSlots.length === 0 ? (
                    <div className="py-6 text-center text-xs text-slate-500">
                      {isAr ? "لم يتم نشر جدول دراسي للشعبة بعد." : "No timetable slots published yet."}
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[680px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b bg-slate-50 dark:border-white/10 dark:bg-slate-800">
                            <th className="border-e px-3 py-2 text-start font-bold dark:border-white/10">
                              {isAr ? "اليوم" : "Day"}
                            </th>
                            {bands.map((b, idx) => (
                              <th key={b} className="border-e px-2 py-2 text-center dark:border-white/10">
                                <div className="font-bold">P{idx + 1}</div>
                                <div className="font-mono text-[10px] text-slate-400">{b}</div>
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/10">
                          {visDays.map((d) => (
                            <tr key={d.day}>
                              <td className="border-e bg-slate-50/60 px-3 py-2.5 font-bold dark:border-white/10 dark:bg-slate-800/40">
                                {isAr ? d.ar : d.en}
                              </td>
                              {bands.map((b) => {
                                const matches = ttSlots.filter(
                                  (s) => s.day_of_week === d.day && `${s.start_time.slice(0, 5)}-${s.end_time.slice(0, 5)}` === b,
                                );
                                return (
                                  <td key={b} className="border-e p-1.5 align-top dark:border-white/10">
                                    {matches.length === 0 ? (
                                      <div className="py-3 text-center text-slate-300">—</div>
                                    ) : (
                                      <div className="space-y-1">
                                        {matches.map((slot, i) => (
                                          <div
                                            key={slot.id || i}
                                            style={{ borderInlineStartColor: slot.subject_color_hex || "#4F46E5" }}
                                            className="rounded-lg border border-s-4 bg-slate-50 p-2 dark:border-white/10 dark:bg-slate-800/70"
                                          >
                                            <div className="font-bold">
                                              {slot.slot_type === "BREAK"
                                                ? isAr
                                                  ? "استراحة"
                                                  : "Break"
                                                : isAr
                                                  ? slot.subject_ar || slot.subject_en
                                                  : slot.subject_en || slot.subject_ar}
                                            </div>
                                            {(slot.teacher_name_en || slot.section_name_en) && (
                                              <div className="text-[10px] text-slate-500">
                                                {slot.section_name_en
                                                  ? isAr
                                                    ? slot.section_name_ar
                                                    : slot.section_name_en
                                                  : isAr
                                                    ? slot.substitute_teacher_name_ar || slot.teacher_name_ar
                                                    : slot.substitute_teacher_name_en || slot.teacher_name_en}
                                              </div>
                                            )}
                                            <div className="mt-1 flex flex-wrap gap-1 text-[10px]">
                                              {(slot.room_name || slot.room_code) && (
                                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono font-semibold text-indigo-700">
                                                  {slot.room_name || slot.room_code}
                                                </span>
                                              )}
                                              {(slot.substitute_teacher_name_en || slot.is_substitute) && (
                                                <span className="rounded bg-amber-100 px-1.5 py-0.5 font-bold text-amber-800">
                                                  {isAr ? "احتياط" : "Sub"}
                                                </span>
                                              )}
                                            </div>
                                          </div>
                                        ))}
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
                  )}
                </div>
              );
            })()}

            {portalTab === "textbooks" && (() => {
              const resList = activeChild?.study_resources?.length
                ? activeChild.study_resources
                : data?.teacher_profile?.study_resources || [];
              return (
                <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <div>
                    <h2 className="text-sm font-bold">
                      {isAr ? "الكتب المدرسية ومصادر المواد الدراسية" : "Assigned Textbooks & Subject Resources"}
                    </h2>
                    <p className="text-[11px] text-slate-500">
                      {isAr
                        ? "اضغط على «قراءة الكتاب» لمعاينة الكتب والمذكرات مباشرة داخل المتصفح."
                        : "Click Read / Preview to open assigned textbooks and syllabi inline in the reader."}
                    </p>
                  </div>
                  {resList.length === 0 ? (
                    <div className="py-8 text-center text-xs text-slate-500">
                      {isAr ? "لا توجد كتب أو مصادر منشورة لهذا الصف حالياً." : "No textbooks or subject resources published yet."}
                    </div>
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
                      {resList.map((r) => (
                        <div
                          key={r.id}
                          className="flex flex-col justify-between rounded-xl border p-3.5 shadow-xs dark:border-white/10"
                        >
                          <div className="flex items-start gap-3">
                            {r.cover_image_url ? (
                              /* eslint-disable-next-line @next/next/no-img-element */
                              <img
                                src={r.cover_image_url}
                                alt={r.title_en}
                                className="h-14 w-11 shrink-0 rounded-lg object-cover ring-1 ring-slate-200"
                              />
                            ) : (
                              <div
                                className="flex h-14 w-11 shrink-0 items-center justify-center rounded-lg text-lg text-white"
                                style={{ backgroundColor: r.subject_color_hex || "#4F46E5" }}
                              >
                                📖
                              </div>
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1">
                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-700">
                                  {r.resource_type}
                                </span>
                                {r.subject_en && (
                                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                    {isAr ? r.subject_ar || r.subject_en : r.subject_en}
                                  </span>
                                )}
                              </div>
                              <div className="mt-1 truncate font-extrabold">
                                {isAr ? r.title_ar : r.title_en}
                              </div>
                              <div className="mt-0.5 text-[10px] text-slate-400">
                                {r.page_count ? `${r.page_count} ${isAr ? "صفحة" : "pages"}` : r.original_filename || "Resource"}
                              </div>
                            </div>
                          </div>
                          <div className="mt-3 flex items-center justify-between border-t pt-2.5 dark:border-white/10">
                            <button
                              type="button"
                              onClick={() => setPreviewDoc(r)}
                              className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
                            >
                              📖 {isAr ? "قراءة ومعاينة" : "Read / Preview"}
                            </button>
                            {!r.is_downloadable && (
                              <span className="text-[10px] font-semibold text-amber-600">
                                {isAr ? "قراءة فقط" : "Read-Only"}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })()}

            {portalTab === "library" && (
              <PortalLibraryTextbooksTab
                studentId={activeChild?.id}
                isAr={isAr}
                locale={locale}
              />
            )}

            {portalTab === "grades" && (
              <div className="space-y-5">
                {/* Online Proctored Exams Player & Results */}
                <PortalExamPlayer studentId={activeChild?.id} isAr={isAr} />

                {/* Published Weighted Gradebook Summary */}
                {activeChild && (
                  <PortalWeightedGradebookCard
                    studentId={activeChild.id}
                    isAr={isAr}
                    data={portalGradebook}
                    onLoaded={setPortalGradebook}
                  />
                )}

                {/* Legacy Exam Results Table */}
                <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "نتائج الاختبارات والدرجات" : "Exam Results & Grades"}</h2>
                  {!activeChild || activeChild.grades.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد درجات منشورة بعد." : "No exam results published yet."}
                    </div>
                  ) : (
                    <div className="mt-4 divide-y text-xs">
                      {activeChild.grades.map((g, i) => (
                        <div key={i} className="flex items-center justify-between py-2.5">
                          <span className="font-semibold">{isAr ? g.exam_ar : g.exam_en}</span>
                          <span className="font-mono font-bold">
                            {g.marks_obtained ?? "—"} / {g.max_marks ?? "—"} {g.grade_letter ? `(${g.grade_letter})` : ""}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {portalTab === "fees" && (
              <div className="space-y-6">
                {/* Summary + Statement Exports */}
                {activeChild && (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                    <div className="flex flex-wrap gap-6 text-xs">
                      <div>
                        <div className="text-slate-500">{isAr ? "إجمالي الرسوم" : "Total Billed"}</div>
                        <div className="font-mono text-sm font-bold">
                          {(portalSchedule?.total_invoiced ?? 0).toFixed(2)} {portalSchedule?.currency_code || data?.currency_code || "USD"}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">{isAr ? "المدفوع" : "Paid"}</div>
                        <div className="font-mono text-sm font-bold text-emerald-700">
                          {(portalSchedule?.total_paid ?? 0).toFixed(2)}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">{isAr ? "المتبقي المستحق" : "Balance Due"}</div>
                        <div className="font-mono text-sm font-bold text-indigo-600">
                          {(portalSchedule?.closing_ar_balance ?? 0).toFixed(2)}
                        </div>
                      </div>
                      {(portalSchedule?.advance_credit_balance ?? 0) > 0 && (
                        <div>
                          <div className="text-slate-500">{isAr ? "رصيد دائن مقدم" : "Advance Credit"}</div>
                          <div className="font-mono text-sm font-bold text-emerald-600">
                            {portalSchedule?.advance_credit_balance.toFixed(2)}
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2 text-xs">
                      <a
                        href={`/api/v1/finance/tuition/students/${activeChild.id}/statement/export?format=pdf&lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-100"
                      >
                        {isAr ? "تحميل كشف الحساب (PDF)" : "Statement (PDF)"}
                      </a>
                      <a
                        href={`/api/v1/finance/tuition/students/${activeChild.id}/statement/export?format=csv&lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50"
                      >
                        {isAr ? "كشف الحساب (CSV)" : "Statement (CSV)"}
                      </a>
                    </div>
                  </div>
                )}

                {/* Multi-Part Installment Schedule */}
                {portalSchedule && portalSchedule.installments.length > 0 && (
                  <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      {isAr ? "جدول الأقساط الدراسية متعددة الدفعات" : "Multi-Part Installment Schedule"}
                    </h2>
                    <div className="mt-3 overflow-x-auto text-xs">
                      <table className="w-full text-start">
                        <thead className="border-b bg-slate-50 dark:bg-slate-800">
                          <tr>
                            <th className="px-2.5 py-2">#</th>
                            <th className="px-2.5 py-2">{isAr ? "القسط" : "Installment"}</th>
                            <th className="px-2.5 py-2">{isAr ? "الاستحقاق" : "Due Date"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المدفوع" : "Paid"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المتبقي" : "Due"}</th>
                            <th className="px-2.5 py-2">{isAr ? "الحالة" : "Status"}</th>
                            <th className="px-2.5 py-2">{isAr ? "إجراء" : "Action"}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/5">
                          {portalSchedule.installments.map((inst) => (
                            <tr key={inst.id}>
                              <td className="px-2.5 py-2 font-mono">{inst.installment_no}</td>
                              <td className="px-2.5 py-2 font-semibold">{isAr ? inst.label_ar : inst.label_en}</td>
                              <td className="px-2.5 py-2 font-mono">{inst.due_date}</td>
                              <td className="px-2.5 py-2 font-mono">{inst.amount.toFixed(2)} {inst.currency_code}</td>
                              <td className="px-2.5 py-2 font-mono text-emerald-700">{inst.paid_amount.toFixed(2)}</td>
                              <td className="px-2.5 py-2 font-mono font-bold">{inst.remaining_amount.toFixed(2)}</td>
                              <td className="px-2.5 py-2">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                    inst.status === "PAID"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : inst.status === "PARTIALLY_PAID"
                                        ? "bg-amber-100 text-amber-800"
                                        : inst.status === "OVERDUE"
                                          ? "bg-rose-100 text-rose-800"
                                          : "bg-slate-100 text-slate-700"
                                  }`}
                                >
                                  {inst.status}
                                </span>
                              </td>
                              <td className="px-2.5 py-2">
                                {inst.status !== "PAID" && (
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedInvoiceId(inst.invoice_id);
                                        setSelectedInstallmentId(inst.id);
                                        setTransferAmount(String(inst.remaining_amount));
                                      }}
                                      className="rounded bg-indigo-600 px-2.5 py-1 font-bold text-white"
                                    >
                                      {isAr ? "سداد القسط" : "Pay Full"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedInvoiceId(inst.invoice_id);
                                        setSelectedInstallmentId(inst.id);
                                        setTransferAmount(String(Number((inst.remaining_amount / 2).toFixed(2))));
                                      }}
                                      className="rounded border px-2 py-1 font-semibold"
                                    >
                                      {isAr ? "دفعة جزئية" : "Partial"}
                                    </button>
                                  </div>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "تفاصيل الرسوم والفواتير" : "Itemized Tuition & Invoices"}</h2>
                    {portalSchedule && portalSchedule.itemized_lines.length > 0 && (
                      <div className="space-y-1.5 border-b pb-3 text-xs dark:border-white/10">
                        {portalSchedule.itemized_lines.map((ln) => (
                          <div key={ln.id} className="flex items-center justify-between">
                            <span>{isAr ? ln.description_ar : ln.description_en}</span>
                            <span className="font-mono font-semibold">{ln.line_total.toFixed(2)} {ln.currency_code}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {!activeChild || activeChild.invoices.length === 0 ? (
                      <div className="text-xs text-slate-500">
                        {isAr ? "لا توجد فواتير رسوم مستحقة حالياً." : "No tuition invoices issued yet."}
                      </div>
                    ) : (
                      <div className="space-y-2 text-xs">
                        {activeChild.invoices.map((inv) => {
                          const remaining = Math.max(0, Number(inv.total_amount) - Number(inv.paid_amount));
                          const canPay = inv.status !== "PAID" && inv.status !== "CANCELLED" && inv.status !== "VOIDED" && remaining > 0;
                          return (
                            <div key={inv.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 dark:border-white/10">
                              <div>
                                <div className="font-mono font-bold">{inv.invoice_no}</div>
                                <div className="text-slate-500">{inv.status} · Due: {inv.due_date || "—"}</div>
                              </div>
                              <div className="flex items-center gap-3">
                                <div className="text-end font-mono font-bold">
                                  {inv.paid_amount} / {inv.total_amount} {inv.currency_code}
                                </div>
                                {canPay && (
                                  <button
                                    type="button"
                                    onClick={() => setCheckoutInvoice(inv)}
                                    className="rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white shadow-xs hover:bg-indigo-700"
                                  >
                                    {isAr ? "💳 سداد الآن" : "💳 Pay Now"}
                                  </button>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      {isAr ? "سداد قسط / رفع إيصال حوالة بنكية أو دفع إلكتروني" : "Pay Installment / Upload Bank Slip or Pay Online"}
                    </h2>
                    {!activeChild || activeChild.invoices.length === 0 ? (
                      <div className="text-xs text-slate-500">
                        {isAr ? "اختر فاتورة مستحقة عند صدورها." : "No invoices available for payment."}
                      </div>
                    ) : (
                      <form onSubmit={handleUploadBankReceipt} className="space-y-3 text-xs">
                        <select
                          value={selectedInvoiceId}
                          onChange={(e) => {
                            setSelectedInvoiceId(e.target.value);
                            setSelectedInstallmentId("");
                          }}
                          className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                        >
                          {activeChild.invoices.map((inv) => (
                            <option key={inv.id} value={inv.id}>
                              {inv.invoice_no} ({inv.total_amount - inv.paid_amount} {inv.currency_code} due)
                            </option>
                          ))}
                        </select>
                        {portalSchedule && portalSchedule.installments.some((i) => i.status !== "PAID") && (
                          <select
                            value={selectedInstallmentId}
                            onChange={(e) => {
                              const id = e.target.value;
                              setSelectedInstallmentId(id);
                              const m = portalSchedule.installments.find((x) => x.id === id);
                              if (m) {
                                setSelectedInvoiceId(m.invoice_id);
                                setTransferAmount(String(m.remaining_amount));
                              }
                            }}
                            className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                          >
                            <option value="">{isAr ? "توزيع تلقائي على أقدم قسط" : "Auto-allocate to oldest unpaid installment"}</option>
                            {portalSchedule.installments
                              .filter((i) => i.status !== "PAID")
                              .map((inst) => (
                                <option key={inst.id} value={inst.id}>
                                  #{inst.installment_no} {isAr ? inst.label_ar : inst.label_en} — {inst.remaining_amount.toFixed(2)} ({inst.due_date})
                                </option>
                              ))}
                          </select>
                        )}
                        <input
                          required
                          type="number"
                          step="0.01"
                          min="0.01"
                          value={transferAmount}
                          onChange={(e) => setTransferAmount(e.target.value)}
                          placeholder={isAr ? "المبلغ (كامل القسط أو دفعة جزئية)" : "Amount (Full installment or custom partial)"}
                          className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                        />
                        <input
                          required
                          value={bankRef}
                          onChange={(e) => setBankRef(e.target.value)}
                          placeholder={isAr ? "رقم المرجع البنكي / الحوالة" : "Bank Reference / Wire Number"}
                          className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                        />
                        <input
                          type="file"
                          accept="image/*,application/pdf"
                          onChange={(e) => setProofFile(e.target.files?.[0] || null)}
                          className="w-full text-xs"
                        />
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="submit"
                            className="rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:opacity-90"
                          >
                            {isAr ? "إرسال إيصال الحوالة" : "Submit Bank Transfer Slip"}
                          </button>
                          {data && data.payment_gateways.length > 0 && (
                            <NextActionButton variant="secondary" onAction={handleOnlineCheckout}>
                              {isAr ? `دفع إلكتروني (${selectedGateway})` : `Pay Online (${selectedGateway})`}
                            </NextActionButton>
                          )}
                        </div>
                      </form>
                    )}
                  </div>
                </div>

                {/* Track electronic payment submissions & download QR-verified Official Receipts */}
                <PortalPaymentSubmissionsTracker
                  studentId={activeChild?.id}
                  refreshKey={submissionsRefreshKey}
                />

                <PortalPaymentCheckoutDrawer
                  open={Boolean(checkoutInvoice)}
                  invoice={checkoutInvoice}
                  onClose={() => setCheckoutInvoice(null)}
                  onSubmitted={async () => {
                    setSubmissionsRefreshKey((k) => k + 1);
                    await loadOverview();
                    await loadPortalSchedule();
                  }}
                />
              </div>
            )}

            {portalTab === "lms" && (
              <PortalLmsCoursePlayer
                activeChildId={activeChild?.id}
                isStudent={isStudentRole}
                fallbackCourses={data?.courses || []}
                liveSessions={data?.live_sessions || []}
                onPreviewDocument={(doc) => setPreviewDoc(doc)}
                onJoinLiveSession={handleJoinLiveSession}
              />
            )}

            {portalTab === "teacher" && (isStaff || data?.teacher_profile) && (
              <div className="space-y-6">
                {/* P14 Workload & Quorum Summary */}
                {facultySelfService?.workload_summary && (
                  <div className="grid gap-3 sm:grid-cols-4 text-xs">
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-slate-500">{isAr ? "رقم العقد" : "Contract No."}</div>
                      <div className="mt-1 font-mono text-sm font-extrabold">{facultySelfService.workload_summary.contract_number}</div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-slate-500">{isAr ? "النصاب الأسبوعي" : "Weekly Quorum"}</div>
                      <div className="mt-1 font-mono text-lg font-extrabold">{facultySelfService.workload_summary.weekly_quorum_hours} h</div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-slate-500">{isAr ? "الساعات المجدولة (P11)" : "Scheduled Hours (P11)"}</div>
                      <div className="mt-1 font-mono text-lg font-extrabold text-indigo-700 dark:text-indigo-300">
                        {facultySelfService.workload_summary.scheduled_weekly_hours} h
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-slate-500">{isAr ? "ساعات إضافية مستحقة" : "Overload Hours"}</div>
                      <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700 dark:text-emerald-400">
                        +{facultySelfService.workload_summary.overload_weekly_hours} h
                      </div>
                    </div>
                  </div>
                )}

                {/* P11 Live Teaching Schedule */}
                {facultySelfService && facultySelfService.teaching_schedule.length > 0 && (
                  <div className="rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      📅 {isAr ? "جدول التدريس والمحاضرات المعتمد (P11)" : "Official Teaching Schedule (P11)"}
                    </h2>
                    <div className="mt-3 overflow-x-auto">
                      <table className="w-full text-start">
                        <thead className="border-b bg-slate-50 dark:bg-slate-800">
                          <tr>
                            <th className="px-3 py-2">{isAr ? "المقرر" : "Course"}</th>
                            <th className="px-3 py-2">{isAr ? "الشعبة" : "Section"}</th>
                            <th className="px-3 py-2">{isAr ? "الوقت" : "Time"}</th>
                            <th className="px-3 py-2">{isAr ? "القاعة" : "Room"}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/5">
                          {facultySelfService.teaching_schedule.map((sl) => (
                            <tr key={sl.id}>
                              <td className="px-3 py-2 font-semibold">{sl.course_code} — {isAr ? sl.course_name_ar : sl.course_name_en}</td>
                              <td className="px-3 py-2 font-mono">{sl.section_code}</td>
                              <td className="px-3 py-2 font-mono">{sl.start_time}–{sl.end_time}</td>
                              <td className="px-3 py-2">{isAr ? sl.room_display_ar : sl.room_display_en}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="grid gap-6 md:grid-cols-2">
                  {/* P14 + Legacy Payslips with PDF Download */}
                  <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "قسائم الراتب الشهرية (PDF)" : "My Official Payslips (PDF)"}</h2>
                    {(facultySelfService?.payslips?.length || 0) > 0 ? (
                      <div className="mt-4 space-y-2 text-xs">
                        {facultySelfService!.payslips.map((ps) => (
                          <div key={ps.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 dark:border-white/10">
                            <div>
                              <div className="font-mono font-bold">{ps.period_month} • {ps.payslip_serial}</div>
                              <div className="text-[11px] text-slate-500">{ps.run_status}</div>
                            </div>
                            <div className="flex items-center gap-2">
                              <span className="font-mono font-bold text-emerald-700">
                                {ps.net_pay.toLocaleString()} {ps.currency_code}
                              </span>
                              <a
                                href={`${ps.pdf_url}?locale=${locale}`}
                                target="_blank"
                                rel="noreferrer"
                                className="rounded-lg bg-indigo-600 px-2.5 py-1 font-bold text-white hover:bg-indigo-700"
                              >
                                PDF
                              </a>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : data?.teacher_profile && data.teacher_profile.payslips.length > 0 ? (
                      <div className="mt-4 space-y-2 text-xs">
                        {data.teacher_profile.payslips.map((ps) => (
                          <div key={ps.id} className="flex items-center justify-between rounded-lg border p-3 dark:border-white/10">
                            <span className="font-mono font-bold">{ps.month_year} ({ps.run_status})</span>
                            <span className="font-mono font-bold text-emerald-700">
                              {ps.net_salary.toLocaleString()} {data.teacher_profile?.currency_code}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="mt-4 text-xs text-slate-500">
                        {isAr ? "لا توجد قسائم راتب مسجلة بعد." : "No payslips generated yet."}
                      </div>
                    )}
                  </div>

                  {/* P15 Classroom/Lab QR Maintenance Ticket Reporter */}
                  <div className="space-y-3 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      🛠️ {isAr ? "الإبلاغ عن عطل أو صيانة قاعة / معمل (P15)" : "Report Classroom / Lab Maintenance Issue (P15)"}
                    </h2>
                    <form onSubmit={handleSubmitFacultyTicket} className="space-y-2.5">
                      <select
                        value={ticketRoomId}
                        onChange={(e) => setTicketRoomId(e.target.value)}
                        className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                        required
                      >
                        <option value="">{isAr ? "اختر القاعة أو المعمل..." : "Select Room / Lab..."}</option>
                        {(facultySelfService?.rooms || []).map((rm) => (
                          <option key={rm.id} value={rm.id}>
                            {rm.room_code} — {isAr ? rm.name_ar : rm.name_en}
                          </option>
                        ))}
                      </select>
                      <div className="grid grid-cols-2 gap-2">
                        <select
                          value={ticketCategory}
                          onChange={(e) => setTicketCategory(e.target.value)}
                          className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                        >
                          <option value="PROJECTOR">{isAr ? "بروجكتر / صوتيات" : "Projector / AV"}</option>
                          <option value="AC_HVAC">{isAr ? "تكييف وتبريد" : "AC / HVAC"}</option>
                          <option value="ELECTRICAL">{isAr ? "كهرباء وإضاءة" : "Electrical"}</option>
                          <option value="LAB_INSTRUMENT">{isAr ? "أجهزة معملية" : "Lab Equipment"}</option>
                          <option value="IT_NETWORK">{isAr ? "شبكة وحاسوب" : "IT / Network"}</option>
                          <option value="FURNITURE">{isAr ? "أثاث ومقاعد" : "Furniture"}</option>
                          <option value="PLUMBING">{isAr ? "سباكة ومياه" : "Plumbing"}</option>
                        </select>
                        <select
                          value={ticketPriority}
                          onChange={(e) => setTicketPriority(e.target.value as typeof ticketPriority)}
                          className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                        >
                          <option value="LOW">{isAr ? "أولوية منخفضة" : "Low"}</option>
                          <option value="MEDIUM">{isAr ? "أولوية متوسطة" : "Medium"}</option>
                          <option value="HIGH">{isAr ? "أولوية عالية" : "High"}</option>
                          <option value="CRITICAL_SAFETY">{isAr ? "عاجل / سلامة" : "Critical / Safety"}</option>
                        </select>
                      </div>
                      <textarea
                        value={ticketDesc}
                        onChange={(e) => setTicketDesc(e.target.value)}
                        rows={2}
                        required
                        placeholder={isAr ? "صف العطل بدقة (مثلاً: البروجكتر لا يعمل في القاعة)..." : "Describe the maintenance issue..."}
                        className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                      />
                      <button
                        type="submit"
                        disabled={submittingTicket || !ticketRoomId}
                        className="w-full rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                      >
                        {submittingTicket
                          ? isAr ? "جاري الإرسال..." : "Submitting..."
                          : isAr ? "إرسال بلاغ الصيانة" : "Submit Maintenance Ticket"}
                      </button>
                    </form>
                    {(facultySelfService?.reported_tickets?.length || 0) > 0 && (
                      <div className="mt-3 space-y-1.5 border-t pt-2.5 dark:border-white/10">
                        <div className="font-bold text-slate-600 dark:text-slate-300">
                          {isAr ? "بلاغاتي الأخيرة" : "My Recent Tickets"}
                        </div>
                        {facultySelfService!.reported_tickets.slice(0, 4).map((tk) => (
                          <div key={tk.id} className="flex items-center justify-between rounded border px-2.5 py-1.5 dark:border-white/10">
                            <span className="truncate font-mono">{tk.ticket_number} ({tk.room_code || "—"})</span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-bold dark:bg-slate-800">{tk.status}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                {data?.teacher_profile && (
                  <div className="space-y-3 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "طريقة استلام الراتب" : "Salary Payout Method"}</h2>
                    <div className="grid gap-2 md:grid-cols-2">
                      <select
                        value={payoutMethod}
                        onChange={(e) => setPayoutMethod(e.target.value as typeof payoutMethod)}
                        className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                      >
                        <option value="BANK_TRANSFER_WPS">Bank Transfer (WPS)</option>
                        <option value="MOBILE_WALLET">Mobile Wallet</option>
                        <option value="CASH">Cash</option>
                      </select>
                      <input value={holderName} onChange={(e) => setHolderName(e.target.value)} placeholder="Account Holder Name" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
                      <input value={bankName} onChange={(e) => setBankName(e.target.value)} placeholder="Bank / Wallet Provider" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
                      <input dir="ltr" value={iban} onChange={(e) => setIban(e.target.value)} placeholder="IBAN / Account / Wallet Number" className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                    </div>
                    <NextActionButton variant="primary" pill onAction={handleSavePayout}>
                      {isAr ? "حفظ تفضيل الراتب" : "Save Payout Preference"}
                    </NextActionButton>
                  </div>
                )}
              </div>
            )}

            {portalTab === "documents" && (
              <PortalDocumentsTab activeChildId={activeChild?.id} />
            )}

            {portalTab === "credentials" && (
              <PortalStackableCredentialsTab
                onOpenCourseInLms={() => setPortalTab("lms")}
              />
            )}

            {portalTab === "cefr" && <PortalCefrPlacementTab />}

            {portalTab === "my_team" && <CorporateTeamWorkspacePanel mode="manager" />}

            {portalTab === "student_affairs" && (
              <StudentAffairsPortalTab studentId={activeChild?.id} />
            )}

            {portalTab === "messages" && (
              <div className="grid gap-6 md:grid-cols-3">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "المحادثات" : "Threads"}</h2>
                  {threads.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد محادثات حالياً." : "No active chat threads yet."}
                    </div>
                  ) : (
                    <div className="mt-3 space-y-2 text-xs">
                      {threads.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setActiveThreadId(t.id)}
                          className={`block w-full rounded-lg border p-2.5 text-start ${
                            activeThreadId === t.id ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-500/15" : ""
                          }`}
                        >
                          {t.subject || t.title || t.id.slice(0, 8)}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-col rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900 md:col-span-2">
                  <h2 className="text-sm font-bold">{isAr ? "الرسائل" : "Messages"}</h2>
                  <div className="mt-3 flex-1 space-y-2 text-xs">
                    {messages.length === 0 ? (
                      <div className="text-slate-500">{isAr ? "اختر محادثة لعرض الرسائل." : "Select a thread to view messages."}</div>
                    ) : (
                      messages.map((m) => (
                        <div key={m.id} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800">
                          <div className="font-semibold">{m.sender_name || "User"}</div>
                          <div>{m.body}</div>
                        </div>
                      ))
                    )}
                  </div>
                  {activeThreadId && (
                    <form onSubmit={handleSendMessage} className="mt-4 flex gap-2">
                      <input
                        value={newMessage}
                        onChange={(e) => setNewMessage(e.target.value)}
                        placeholder={isAr ? "اكتب رسالتك..." : "Type a message..."}
                        className="flex-1 rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                      />
                      <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
                        {isAr ? "إرسال" : "Send"}
                      </button>
                    </form>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </main>
      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        onClose={() => setPreviewDoc(null)}
      />

      {/* Embedded Live Classroom Modal for Students/Parents/Teachers */}
      {activeLiveModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-4 backdrop-blur-sm">
          <div className="flex h-[88vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 text-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3 text-xs">
              <div className="flex items-center gap-2">
                <span className="inline-flex h-2.5 w-2.5 animate-pulse rounded-full bg-rose-500" />
                <span className="text-sm font-extrabold">
                  {isAr ? activeLiveModal.title_ar : activeLiveModal.title_en}
                </span>
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px]">
                  {activeLiveModal.provider}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {activeLiveModal.launch_url.startsWith("https://") && (
                  <a
                    href={activeLiveModal.launch_url.split("#")[0]}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-xl border border-sky-400/40 bg-sky-500/20 px-3.5 py-1.5 font-bold text-sky-200 hover:bg-sky-500/30"
                  >
                    {isAr ? "فتح القاعة في نافذة مستقلة ↗" : "Open Room in New Tab ↗"}
                  </a>
                )}
                <button
                  type="button"
                  onClick={handleLeaveLiveModal}
                  className="rounded-xl bg-rose-600 px-3.5 py-1.5 font-bold text-white hover:bg-rose-500"
                >
                  {isAr ? "مغادرة القاعة وتسجيل الخروج" : "Leave Classroom"}
                </button>
              </div>
            </div>
            <div className="flex-1 bg-black">
              {activeLiveModal.mode === "EMBED" && activeLiveModal.launch_url.startsWith("https://") ? (
                <iframe
                  src={activeLiveModal.launch_url}
                  title={activeLiveModal.title_en}
                  allow={
                    activeLiveModal.iframe_allow ||
                    "camera; microphone; fullscreen; display-capture; autoplay; clipboard-write"
                  }
                  allowFullScreen
                  className="h-full w-full border-0"
                />
              ) : (
                <div className="flex h-full flex-col items-center justify-center gap-4 p-8 text-center">
                  <div className="text-5xl">🎥</div>
                  <div className="text-base font-bold">
                    {isAr ? activeLiveModal.title_ar : activeLiveModal.title_en}
                  </div>
                  <p className="max-w-md text-xs text-slate-400">
                    {isAr
                      ? "تم تسجيل حضورك تلقائياً. اضغط أدناه لفتح رابط الحصة الخارجي الآمن."
                      : "Your attendance has been recorded automatically. Click below to open the secure live link."}
                  </p>
                  <a
                    href={activeLiveModal.launch_url}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-xl bg-emerald-600 px-6 py-2.5 text-xs font-extrabold text-white hover:bg-emerald-500"
                  >
                    {isAr ? "فتح الحصة المباشرة ↗" : "Launch Live Meeting ↗"}
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}


function PortalWeightedGradebookCard({
  studentId,
  isAr,
  data,
  onLoaded,
}: {
  studentId: string;
  isAr: boolean;
  data: {
    overall_percentage: number;
    overall_gpa: number;
    overall_letter: string;
    subjects: Array<{
      subject_id: string;
      subject_code: string;
      subject_name_en: string;
      subject_name_ar: string;
      weighted_percentage: number;
      letter_grade: string;
      gpa_points: number;
      categories: Array<{
        category_id: string;
        name_en: string;
        name_ar: string;
        weight_pct: number;
        average_pct: number | null;
      }>;
    }>;
  } | null;
  onLoaded: (
    val: {
      overall_percentage: number;
      overall_gpa: number;
      overall_letter: string;
      subjects: Array<{
        subject_id: string;
        subject_code: string;
        subject_name_en: string;
        subject_name_ar: string;
        weighted_percentage: number;
        letter_grade: string;
        gpa_points: number;
        categories: Array<{
          category_id: string;
          name_en: string;
          name_ar: string;
          weight_pct: number;
          average_pct: number | null;
        }>;
      }>;
    } | null,
  ) => void;
}) {
  useEffect(() => {
    let active = true;
    clientApiFetch<NonNullable<typeof data>>(`/api/v1/academics/gradebook/portal/student/${studentId}`)
      .then((res) => {
        if (active) onLoaded(res);
      })
      .catch(() => {
        if (active) onLoaded(null);
      });
    return () => {
      active = false;
    };
  }, [studentId, onLoaded]);

  if (!data || data.subjects.length === 0) return null;

  return (
    <div className="rounded-2xl border border-emerald-200 bg-white p-5 space-y-4 dark:border-white/10 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-extrabold">
          📊 {isAr ? "سجل الدرجات الموزون المنشور" : "Published Weighted Gradebook"}
        </h3>
        <div className="flex items-center gap-2 text-xs font-mono font-extrabold">
          <span className="rounded-lg bg-emerald-100 px-2.5 py-1 text-emerald-800">
            {data.overall_percentage.toFixed(1)}% ({data.overall_letter})
          </span>
          <span className="rounded-lg bg-indigo-100 px-2.5 py-1 text-indigo-800">
            GPA {data.overall_gpa.toFixed(2)}
          </span>
        </div>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {data.subjects.map((sub) => (
          <div key={sub.subject_id} className="rounded-xl border border-slate-200 p-3.5 text-xs space-y-2 dark:border-white/10">
            <div className="flex items-center justify-between font-bold">
              <span>{isAr ? sub.subject_name_ar : sub.subject_name_en} ({sub.subject_code})</span>
              <span className="font-mono text-emerald-700">
                {sub.weighted_percentage.toFixed(1)}% · {sub.letter_grade} ({sub.gpa_points.toFixed(2)})
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {sub.categories.map((cat) => (
                <span key={cat.category_id} className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                  {isAr ? cat.name_ar : cat.name_en} ({cat.weight_pct}%):{" "}
                  {cat.average_pct !== null ? `${cat.average_pct}%` : "—"}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
