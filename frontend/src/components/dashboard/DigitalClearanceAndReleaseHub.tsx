"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { normalizeInstitutionType } from "@/lib/institutionTerms";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

type ClearanceHubTab = "pipeline" | "signoff_desk" | "document_release" | "stations_config";

type ClearanceType =
  | "GRADUATION"
  | "TRANSFER_OUT"
  | "WITHDRAWAL"
  | "TERM_COMPLETION"
  | "CERTIFICATE_RELEASE";

type DocumentType =
  | "OFFICIAL_TRANSCRIPT"
  | "GRADUATION_CERTIFICATE"
  | "TRANSFER_CERTIFICATE"
  | "CLEARANCE_CERTIFICATE"
  | "TRAINING_DIPLOMA";

type SignoffDecision = "PENDING" | "CLEARED" | "HOLD_ACTIVE" | "WAIVED_OVERRIDE";

interface ClearanceStation {
  id: string;
  station_code: string;
  name_ar: string;
  name_en: string;
  responsible_org_unit_id: string | null;
  org_unit_name_ar?: string | null;
  org_unit_name_en?: string | null;
  required_role_code: string | null;
  auto_probe_type: "NONE" | "FINANCE_BALANCE" | "LIBRARY_LOANS" | "SECURITY_PASSES";
  applies_to_types: ClearanceType[];
  sort_order: number;
  is_mandatory: boolean;
  is_active: boolean;
}

interface ClearanceSignoff {
  id: string;
  clearance_request_id: string;
  station_id: string;
  station_code: string;
  station_name_ar: string;
  station_name_en: string;
  required_role_code?: string | null;
  auto_probe_type: string;
  is_mandatory: boolean;
  sort_order: number;
  decision: SignoffDecision;
  auto_detected_hold_detail: string | null;
  hold_amount: number;
  officer_notes: string | null;
  decided_by_name_ar?: string | null;
  decided_by_name_en?: string | null;
  decided_at: string | null;
}

interface ClearanceRequestItem {
  id: string;
  request_number: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  student_status: string;
  clearance_type: ClearanceType;
  clearance_type_ar: string;
  clearance_type_en: string;
  target_destination: string | null;
  reason_notes: string | null;
  status: "PENDING_STATIONS" | "ON_HOLD" | "APPROVED_COMPLETED" | "CANCELLED";
  finance_snapshot_due: number;
  security_passes_revoked: boolean;
  completed_at: string | null;
  created_at: string | null;
  signoffs: ClearanceSignoff[];
  progress: {
    total_stations: number;
    total_mandatory: number;
    cleared_mandatory: number;
    hold_count: number;
    pending_mandatory: number;
    percent: number;
    is_ready_for_release: boolean;
  };
  released_documents_count: number;
}

interface SignoffQueueItem {
  id: string;
  clearance_request_id: string;
  request_number: string;
  clearance_type: ClearanceType;
  clearance_type_ar: string;
  clearance_type_en: string;
  request_status: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  station_code: string;
  station_name_ar: string;
  station_name_en: string;
  auto_probe_type: string;
  is_mandatory: boolean;
  decision: SignoffDecision;
  auto_detected_hold_detail: string | null;
  hold_amount: number;
  officer_notes: string | null;
  decided_by_name_ar?: string | null;
  decided_by_name_en?: string | null;
  decided_at: string | null;
}

interface OfficialReleasedDoc {
  id: string;
  certificate_serial: string;
  student_id: string;
  clearance_request_id: string;
  request_number: string;
  document_type: DocumentType;
  title_ar: string;
  title_en: string;
  hmac_signature_hint: string | null;
  hmac_sig: string;
  verify_url: string;
  status: "VALID" | "REVOKED";
  issued_at: string | null;
  revoked_reason: string | null;
  student_name_ar: string;
  student_name_en: string;
  admission_no: string;
  issued_by_name_ar?: string | null;
  issued_by_name_en?: string | null;
}

interface OverviewPayload {
  sector: {
    institution_type: string;
    hub_title_ar: string;
    hub_title_en: string;
    student_term_ar: string;
    student_term_en: string;
    recommended_clearance_types: Array<{ code: ClearanceType; ar: string; en: string }>;
    recommended_document_types: DocumentType[];
  };
  tenant_slug: string;
  kpis: {
    total_requests: number;
    pending_requests: number;
    on_hold_requests: number;
    completed_requests: number;
    revoked_security_requests: number;
    valid_documents_count: number;
    revoked_documents_count: number;
    active_stations_count: number;
  };
  stations: ClearanceStation[];
  students: Array<{
    id: string;
    admission_no: string;
    full_name_ar: string;
    full_name_en: string;
    status: string;
  }>;
  org_units: Array<{
    id: string;
    code: string;
    name_ar: string;
    name_en: string;
    unit_type: string;
  }>;
}

const ALL_CLEARANCE_TYPES: Array<{ code: ClearanceType; ar: string; en: string }> = [
  { code: "GRADUATION", ar: "إخلاء طرف تخرج", en: "Graduation Clearance" },
  { code: "TRANSFER_OUT", ar: "إخلاء طرف وانتقال", en: "Transfer-Out Clearance" },
  { code: "WITHDRAWAL", ar: "انسحاب / تأجيل قيد", en: "Withdrawal / Deferral" },
  { code: "TERM_COMPLETION", ar: "إتمام مرحلة / فصل دراسي", en: "Term / Stage Completion" },
  { code: "CERTIFICATE_RELEASE", ar: "إصدار شهادة / سجل رسمي", en: "Certificate Release" },
];

const DOC_TYPE_META: Record<DocumentType, { ar: string; en: string; icon: string }> = {
  OFFICIAL_TRANSCRIPT: { ar: "كشف الدرجات الرسمي النهائي", en: "Official Final Transcript", icon: "📊" },
  GRADUATION_CERTIFICATE: { ar: "وثيقة وشهادة التخرج", en: "Graduation Certificate", icon: "🎓" },
  TRANSFER_CERTIFICATE: { ar: "شهادة انتقال / ملف طالب", en: "School Transfer Certificate", icon: "📂" },
  CLEARANCE_CERTIFICATE: { ar: "شهادة إخلاء الطرف المعتمدة", en: "Official Clearance Certificate", icon: "✅" },
  TRAINING_DIPLOMA: { ar: "شهادة إتمام البرنامج التدريبي", en: "Training Completion Diploma", icon: "🏅" },
};

function decisionBadge(decision: SignoffDecision, isAr: boolean) {
  switch (decision) {
    case "CLEARED":
      return {
        cls: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200",
        label: isAr ? "🟢 مُخلى" : "🟢 Cleared",
      };
    case "WAIVED_OVERRIDE":
      return {
        cls: "border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-200",
        label: isAr ? "🟣 استثناء موثّق" : "🟣 Waived Override",
      };
    case "HOLD_ACTIVE":
      return {
        cls: "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200",
        label: isAr ? "🔴 محجوب بذمة/عهدة" : "🔴 Hold Active",
      };
    default:
      return {
        cls: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-200",
        label: isAr ? "🟡 بانتظار التوقيع" : "🟡 Pending Sign-Off",
      };
  }
}

function requestStatusBadge(status: ClearanceRequestItem["status"], isAr: boolean) {
  switch (status) {
    case "APPROVED_COMPLETED":
      return {
        cls: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200",
        label: isAr ? "مكتمل ومعتمد للإصدار" : "Approved & Completed",
      };
    case "ON_HOLD":
      return {
        cls: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-200",
        label: isAr ? "محجوب (ذمم/عهد نشطة)" : "On Hold",
      };
    case "CANCELLED":
      return {
        cls: "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
        label: isAr ? "ملغى" : "Cancelled",
      };
    default:
      return {
        cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
        label: isAr ? "قيد استكمال التواقيع" : "Pending Stations",
      };
  }
}

export function DigitalClearanceAndReleaseHub() {
  const { locale, isAr, brand } = useLocale();
  const [activeTab, setActiveTab] = useState<ClearanceHubTab>("pipeline");
  const [loading, setLoading] = useState(true);
  const [banner, setBanner] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const [overview, setOverview] = useState<OverviewPayload | null>(null);
  const [requests, setRequests] = useState<ClearanceRequestItem[]>([]);
  const [queue, setQueue] = useState<SignoffQueueItem[]>([]);
  const [documents, setDocuments] = useState<OfficialReleasedDoc[]>([]);

  // Filters
  const [reqSearch, setReqSearch] = useState("");
  const [reqStatusFilter, setReqStatusFilter] = useState<string>("ALL");
  const [queueStationFilter, setQueueStationFilter] = useState<string>("ALL");
  const [queueDecisionFilter, setQueueDecisionFilter] = useState<string>("ALL");
  const [reprobingId, setReprobingId] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const instType = normalizeInstitutionType(overview?.sector?.institution_type || "K12_SCHOOL");

  // New Clearance Request Modal + Persisted Draft
  const [newReqOpen, setNewReqOpen] = useState(false);
  const [savingReq, setSavingReq] = useState(false);
  const [newReqErr, setNewReqErr] = useState<string | null>(null);
  const initialNewReq = useMemo(
    () => ({
      student_id: "",
      clearance_type: (
        instType === "COLLEGE_UNIVERSITY"
          ? "GRADUATION"
          : instType === "TRAINING_INSTITUTE"
            ? "CERTIFICATE_RELEASE"
            : instType === "KINDERGARTEN_NURSERY"
              ? "WITHDRAWAL"
              : "TRANSFER_OUT"
      ) as ClearanceType,
      target_destination: "",
      reason_notes: "",
    }),
    [instType],
  );
  const newReqDraft = usePersistedFormDraft("p12_new_clearance_request", initialNewReq, {
    enabled: true,
    tenantSlug: brand.slug,
  });

  // Station Sign-Off Modal
  const [signoffTarget, setSignoffTarget] = useState<{
    request_id: string;
    request_number: string;
    student_label: string;
    station_code: string;
    station_label: string;
    auto_probe_type: string;
    current_decision: SignoffDecision;
    auto_detail: string | null;
    hold_amount: number;
    officer_notes: string;
  } | null>(null);
  const [signoffDecision, setSignoffDecision] = useState<SignoffDecision>("CLEARED");
  const [signoffNotes, setSignoffNotes] = useState("");
  const [signoffHoldAmt, setSignoffHoldAmt] = useState("0");
  const [savingSignoff, setSavingSignoff] = useState(false);
  const [signoffErr, setSignoffErr] = useState<string | null>(null);

  // Official Document Issue Form
  const [issueReqId, setIssueReqId] = useState("");
  const [issueDocType, setIssueDocType] = useState<DocumentType>("OFFICIAL_TRANSCRIPT");
  const [issueTitleAr, setIssueTitleAr] = useState("");
  const [issueTitleEn, setIssueTitleEn] = useState("");
  const [issueGpaOrGrade, setIssueGpaOrGrade] = useState("");
  const [issueHonors, setIssueHonors] = useState("");
  const [issueNotes, setIssueNotes] = useState("");
  const [issuingDoc, setIssuingDoc] = useState(false);
  const [issueErr, setIssueErr] = useState<string | null>(null);

  // Revoke Modal
  const [revokeTarget, setRevokeTarget] = useState<OfficialReleasedDoc | null>(null);
  const [revokeReason, setRevokeReason] = useState("");
  const [revokingDoc, setRevokingDoc] = useState(false);
  const [revokeErr, setRevokeErr] = useState<string | null>(null);

  // Station Config Modal
  const [stationModalOpen, setStationModalOpen] = useState(false);
  const [editingStationId, setEditingStationId] = useState<string | null>(null);
  const [stationForm, setStationForm] = useState({
    station_code: "",
    name_ar: "",
    name_en: "",
    responsible_org_unit_id: "",
    required_role_code: "REGISTRAR",
    auto_probe_type: "NONE" as ClearanceStation["auto_probe_type"],
    applies_to_types: ALL_CLEARANCE_TYPES.map((t) => t.code) as ClearanceType[],
    sort_order: 70,
    is_mandatory: true,
    is_active: true,
  });
  const [savingStation, setSavingStation] = useState(false);
  const [stationErr, setStationErr] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, rq, q, docs] = await Promise.all([
        clientApiFetch<OverviewPayload>("/api/v1/clearance-release/overview", { locale }),
        clientApiFetch<{ items: ClearanceRequestItem[] }>("/api/v1/clearance-release/requests", {
          locale,
        }),
        clientApiFetch<{ items: SignoffQueueItem[] }>("/api/v1/clearance-release/signoffs/queue", {
          locale,
        }),
        clientApiFetch<{ items: OfficialReleasedDoc[] }>("/api/v1/clearance-release/documents", {
          locale,
        }),
      ]);
      setOverview(ov);
      setRequests(rq.items || []);
      setQueue(q.items || []);
      setDocuments(docs.items || []);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : isAr ? "تعذر تحميل بيانات إخلاء الطرف." : "Failed to load clearance data.",
      });
    } finally {
      setLoading(false);
    }
  }, [locale, isAr]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const filteredRequests = useMemo(() => {
    const q = reqSearch.trim().toLowerCase();
    return requests.filter((r) => {
      if (reqStatusFilter !== "ALL" && r.status !== reqStatusFilter) return false;
      if (!q) return true;
      return (
        r.request_number.toLowerCase().includes(q) ||
        r.admission_no.toLowerCase().includes(q) ||
        r.student_name_ar.toLowerCase().includes(q) ||
        r.student_name_en.toLowerCase().includes(q)
      );
    });
  }, [requests, reqSearch, reqStatusFilter]);

  const filteredQueue = useMemo(() => {
    return queue.filter((item) => {
      if (queueStationFilter !== "ALL" && item.station_code !== queueStationFilter) return false;
      if (queueDecisionFilter !== "ALL" && item.decision !== queueDecisionFilter) return false;
      return true;
    });
  }, [queue, queueStationFilter, queueDecisionFilter]);

  const selectedIssueRequest = useMemo(
    () => requests.find((r) => r.id === issueReqId) || null,
    [requests, issueReqId],
  );

  const selectedBlockingStations = useMemo(() => {
    if (!selectedIssueRequest) return [];
    return selectedIssueRequest.signoffs.filter(
      (s) => s.is_mandatory && s.decision !== "CLEARED" && s.decision !== "WAIVED_OVERRIDE",
    );
  }, [selectedIssueRequest]);

  // Handlers
  const handleCreateRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    setNewReqErr(null);
    if (!newReqDraft.values.student_id) {
      setNewReqErr(isAr ? "يرجى اختيار الطالب أولاً." : "Please select a student.");
      return;
    }
    setSavingReq(true);
    try {
      const created = await clientApiFetch<ClearanceRequestItem>("/api/v1/clearance-release/requests", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: newReqDraft.values.student_id,
          clearance_type: newReqDraft.values.clearance_type,
          target_destination: newReqDraft.values.target_destination || null,
          reason_notes: newReqDraft.values.reason_notes || null,
        }),
      });
      newReqDraft.clearDraft();
      setNewReqOpen(false);
      setBanner({
        tone: "ok",
        text: isAr
          ? `تم فتح طلب إخلاء الطرف (${created.request_number}) وتشغيل الفحص الآلي للذمم والمكتبة والأمن.`
          : `Clearance request ${created.request_number} opened with live Finance, Library & Security probes.`,
      });
      await loadAll();
    } catch (err: unknown) {
      setNewReqErr(err instanceof Error ? err.message : "Failed to open clearance request.");
    } finally {
      setSavingReq(false);
    }
  };

  const handleReprobe = async (reqId: string) => {
    setReprobingId(reqId);
    setBanner(null);
    try {
      const res = await clientApiFetch<ClearanceRequestItem>(
        `/api/v1/clearance-release/requests/${reqId}/reprobe`,
        { method: "POST", locale },
      );
      setBanner({
        tone: "ok",
        text: isAr
          ? `تمت إعادة الفحص الآلي للطلب ${res.request_number} — الذمة الحالية: ${res.finance_snapshot_due.toLocaleString()}`
          : `Live re-probe completed for ${res.request_number} — Finance Due: ${res.finance_snapshot_due.toLocaleString()}`,
      });
      await loadAll();
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : "Live re-probe failed.",
      });
    } finally {
      setReprobingId(null);
    }
  };

  const handleDownloadClearancePdf = async (req: ClearanceRequestItem) => {
    setDownloadingId(req.id);
    try {
      await downloadBulkBinary(
        `/api/v1/clearance-release/requests/${req.id}/clearance-form.pdf?locale=${locale}`,
        {
          method: "GET",
          locale,
          fallbackFilename: `clearance-${req.request_number}.pdf`,
          openInTab: true,
        },
      );
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : "PDF download failed.",
      });
    } finally {
      setDownloadingId(null);
    }
  };

  const openSignoffModal = (target: NonNullable<typeof signoffTarget>) => {
    setSignoffTarget(target);
    setSignoffDecision(target.current_decision === "HOLD_ACTIVE" ? "CLEARED" : "CLEARED");
    setSignoffNotes(target.officer_notes || "");
    setSignoffHoldAmt(String(target.hold_amount || 0));
    setSignoffErr(null);
  };

  const handleSubmitSignoff = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!signoffTarget) return;
    setSignoffErr(null);
    setSavingSignoff(true);
    try {
      const res = await clientApiFetch<
        ClearanceRequestItem & {
          automation?: { revoked_passes_count?: number; deactivated_escorts_count?: number };
        }
      >(
        `/api/v1/clearance-release/requests/${signoffTarget.request_id}/stations/${signoffTarget.station_code}/decide`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            decision: signoffDecision,
            officer_notes: signoffNotes || null,
            hold_amount: Number(signoffHoldAmt || 0),
          }),
        },
      );
      const revCnt = res.automation?.revoked_passes_count || 0;
      const escCnt = res.automation?.deactivated_escorts_count || 0;
      setSignoffTarget(null);
      setBanner({
        tone: "ok",
        text:
          res.status === "APPROVED_COMPLETED"
            ? isAr
              ? `✅ اكتمل إخلاء الطرف ${res.request_number} بالكامل! (إلغاء ${revCnt} بطاقة دخول و ${escCnt} مفوّض استلام آلياً).`
              : `✅ Clearance ${res.request_number} is now APPROVED_COMPLETED! (${revCnt} access pass(es) & ${escCnt} escort(s) auto-revoked).`
            : isAr
              ? `تم تحديث قرار محطة ${signoffTarget.station_label} بنجاح.`
              : `Station ${signoffTarget.station_label} decision recorded.`,
      });
      await loadAll();
    } catch (err: unknown) {
      setSignoffErr(err instanceof Error ? err.message : "Failed to save station decision.");
    } finally {
      setSavingSignoff(false);
    }
  };

  const handleIssueOfficialDocument = async (e: React.FormEvent) => {
    e.preventDefault();
    setIssueErr(null);
    if (!selectedIssueRequest) {
      setIssueErr(isAr ? "يرجى اختيار طلب إخلاء طرف أولاً." : "Please select a clearance request.");
      return;
    }
    setIssuingDoc(true);
    try {
      const academicSummary: Record<string, string> = {};
      if (issueGpaOrGrade.trim()) {
        academicSummary[isAr ? "المعدل / التقدير" : "GPA / Final Grade"] = issueGpaOrGrade.trim();
      }
      if (issueHonors.trim()) {
        academicSummary[isAr ? "مرتبة الشرف / الملاحظة" : "Honors / Distinction"] = issueHonors.trim();
      }
      const created = await clientApiFetch<OfficialReleasedDoc>(
        "/api/v1/clearance-release/documents/issue",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            student_id: selectedIssueRequest.student_id,
            clearance_request_id: selectedIssueRequest.id,
            document_type: issueDocType,
            title_ar: issueTitleAr.trim() || null,
            title_en: issueTitleEn.trim() || null,
            notes: issueNotes.trim() || null,
            academic_summary: academicSummary,
          }),
        },
      );
      setIssueTitleAr("");
      setIssueTitleEn("");
      setIssueGpaOrGrade("");
      setIssueHonors("");
      setIssueNotes("");
      setBanner({
        tone: "ok",
        text: isAr
          ? `📜 تم إصدار الوثيقة الرسمية المختومة برقم تسلسلي ${created.certificate_serial} ورمز تحقق QR مشفّر.`
          : `📜 Official sealed document ${created.certificate_serial} issued with cryptographic QR verification.`,
      });
      await loadAll();
    } catch (err: unknown) {
      setIssueErr(err instanceof Error ? err.message : "Failed to issue official document.");
    } finally {
      setIssuingDoc(false);
    }
  };

  const handleDownloadOfficialDocPdf = async (doc: OfficialReleasedDoc) => {
    setDownloadingId(doc.id);
    try {
      await downloadBulkBinary(
        `/api/v1/clearance-release/documents/${doc.id}/official.pdf?locale=${locale}`,
        {
          method: "GET",
          locale,
          fallbackFilename: `official-${doc.certificate_serial}.pdf`,
          openInTab: true,
        },
      );
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : "Official PDF download failed.",
      });
    } finally {
      setDownloadingId(null);
    }
  };

  const handleRevokeDocument = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!revokeTarget) return;
    setRevokeErr(null);
    setRevokingDoc(true);
    try {
      await clientApiFetch(`/api/v1/clearance-release/documents/${revokeTarget.id}/revoke`, {
        method: "POST",
        locale,
        body: JSON.stringify({ revoked_reason: revokeReason }),
      });
      setRevokeTarget(null);
      setRevokeReason("");
      setBanner({
        tone: "ok",
        text: isAr
          ? `⛔ تم إلغاء الوثيقة ${revokeTarget.certificate_serial} وتحديث سجل التحقق العام فوراً.`
          : `⛔ Document ${revokeTarget.certificate_serial} has been revoked in the public verification registry.`,
      });
      await loadAll();
    } catch (err: unknown) {
      setRevokeErr(err instanceof Error ? err.message : "Revocation failed.");
    } finally {
      setRevokingDoc(false);
    }
  };

  const openStationModal = (st?: ClearanceStation) => {
    setStationErr(null);
    if (st) {
      setEditingStationId(st.id);
      setStationForm({
        station_code: st.station_code,
        name_ar: st.name_ar,
        name_en: st.name_en,
        responsible_org_unit_id: st.responsible_org_unit_id || "",
        required_role_code: st.required_role_code || "REGISTRAR",
        auto_probe_type: st.auto_probe_type,
        applies_to_types: st.applies_to_types || ALL_CLEARANCE_TYPES.map((t) => t.code),
        sort_order: st.sort_order,
        is_mandatory: st.is_mandatory,
        is_active: st.is_active,
      });
    } else {
      setEditingStationId(null);
      setStationForm({
        station_code: "",
        name_ar: "",
        name_en: "",
        responsible_org_unit_id: "",
        required_role_code: "REGISTRAR",
        auto_probe_type: "NONE",
        applies_to_types: ALL_CLEARANCE_TYPES.map((t) => t.code),
        sort_order: 70,
        is_mandatory: true,
        is_active: true,
      });
    }
    setStationModalOpen(true);
  };

  const handleSaveStation = async (e: React.FormEvent) => {
    e.preventDefault();
    setStationErr(null);
    setSavingStation(true);
    try {
      if (editingStationId) {
        await clientApiFetch(`/api/v1/clearance-release/stations/${editingStationId}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_ar: stationForm.name_ar,
            name_en: stationForm.name_en,
            responsible_org_unit_id: stationForm.responsible_org_unit_id || null,
            required_role_code: stationForm.required_role_code || null,
            auto_probe_type: stationForm.auto_probe_type,
            applies_to_types: stationForm.applies_to_types,
            sort_order: Number(stationForm.sort_order),
            is_mandatory: stationForm.is_mandatory,
            is_active: stationForm.is_active,
          }),
        });
      } else {
        await clientApiFetch("/api/v1/clearance-release/stations", {
          method: "POST",
          locale,
          body: JSON.stringify({
            station_code: stationForm.station_code.trim().toUpperCase(),
            name_ar: stationForm.name_ar,
            name_en: stationForm.name_en,
            responsible_org_unit_id: stationForm.responsible_org_unit_id || null,
            required_role_code: stationForm.required_role_code || null,
            auto_probe_type: stationForm.auto_probe_type,
            applies_to_types: stationForm.applies_to_types,
            sort_order: Number(stationForm.sort_order),
            is_mandatory: stationForm.is_mandatory,
            is_active: stationForm.is_active,
          }),
        });
      }
      setStationModalOpen(false);
      setBanner({
        tone: "ok",
        text: isAr ? "تم حفظ إعدادات محطة إخلاء الطرف بنجاح." : "Clearance workflow station saved.",
      });
      await loadAll();
    } catch (err: unknown) {
      setStationErr(err instanceof Error ? err.message : "Failed to save station.");
    } finally {
      setSavingStation(false);
    }
  };

  const toggleStationClearanceType = (code: ClearanceType) => {
    setStationForm((prev) => {
      const exists = prev.applies_to_types.includes(code);
      const next = exists
        ? prev.applies_to_types.filter((c) => c !== code)
        : [...prev.applies_to_types, code];
      return { ...prev, applies_to_types: next.length > 0 ? next : [code] };
    });
  };

  const kpis = overview?.kpis;
  const stations = overview?.stations || [];
  const students = overview?.students || [];
  const orgUnits = overview?.org_units || [];

  return (
    <div className="space-y-5 text-xs">
      {/* Executive Header */}
      <div className="relative overflow-hidden rounded-2xl border border-indigo-200/70 bg-gradient-to-br from-indigo-950 via-indigo-900 to-slate-900 p-5 text-white shadow-lg dark:border-indigo-500/30">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-0.5 text-[11px] font-bold tracking-wide text-indigo-100">
              <span>🎓</span>
              <span>
                {isAr
                  ? "بوابة إخلاء الطرف الرقمي وحجب وإصدار الوثائق الرسمية (HMAC QR)"
                  : "Digital Multi-Department Clearance & Hard Document Release Gate (HMAC QR)"}
              </span>
            </div>
            <h2 className="text-lg font-black tracking-tight sm:text-xl">
              {isAr
                ? overview?.sector?.hub_title_ar || "إخلاء الطرف وإصدار الوثائق الرسمية"
                : overview?.sector?.hub_title_en || "Digital Clearance & Official Document Release"}
            </h2>
            <p className="max-w-3xl text-xs text-indigo-100/80">
              {isAr
                ? "فحص آلي مباشر للذمم المالية وإعارات المكتبة وبطاقات الأمن الجامعي/المدرسي — مع منع إصدار كشوف الدرجات أو الشهادات قبل إتمام جميع محطات الإخلاء وتوثيقها برمز QR مقاوم للتزوير."
                : "Automated live hold probes against Student Finance GL, Library Loans, and Campus Security Passes — strictly gating official transcript & degree issuance until clearance completes with tamper-evident HMAC QR sealing."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadAll()}
              className="rounded-xl border border-white/20 bg-white/10 px-3.5 py-2 font-bold text-white transition hover:bg-white/20"
            >
              {isAr ? "🔄 تحديث مباشر" : "🔄 Refresh"}
            </button>
            <button
              type="button"
              onClick={() => {
                setNewReqErr(null);
                setNewReqOpen(true);
              }}
              className="rounded-xl bg-amber-400 px-4 py-2 font-black text-slate-950 shadow-sm transition hover:bg-amber-300"
            >
              {isAr ? "+ فتح طلب إخلاء طرف جديد" : "+ New Clearance Request"}
            </button>
          </div>
        </div>

        {/* KPI Cards */}
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-200">{isAr ? "طلبات إخلاء الطرف الجارية" : "Active / Pending Requests"}</div>
            <div className="mt-1 text-xl font-black">
              {(kpis?.pending_requests || 0) + (kpis?.on_hold_requests || 0)}
            </div>
            <div className="mt-0.5 text-[10px] text-rose-200">
              {isAr ? `منها ${kpis?.on_hold_requests || 0} محجوب بذمة/عهدة` : `${kpis?.on_hold_requests || 0} currently ON HOLD`}
            </div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-200">{isAr ? "إخلاءات مكتملة ومعتمدة" : "Approved & Completed"}</div>
            <div className="mt-1 text-xl font-black text-emerald-300">{kpis?.completed_requests || 0}</div>
            <div className="mt-0.5 text-[10px] text-emerald-100/80">
              {isAr
                ? `إلغاء بطاقات البوابات لـ ${kpis?.revoked_security_requests || 0} حالة`
                : `${kpis?.revoked_security_requests || 0} with revoked gate badges`}
            </div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-200">{isAr ? "الوثائق الرسمية الموثّقة (سارية)" : "Sealed Valid Documents"}</div>
            <div className="mt-1 text-xl font-black text-amber-300">{kpis?.valid_documents_count || 0}</div>
            <div className="mt-0.5 text-[10px] text-indigo-100/80">
              {isAr ? `ملغاة: ${kpis?.revoked_documents_count || 0}` : `Revoked: ${kpis?.revoked_documents_count || 0}`}
            </div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-200">{isAr ? "محطات الإخلاء المفعّلة" : "Active Workflow Stations"}</div>
            <div className="mt-1 text-xl font-black">{kpis?.active_stations_count || 0}</div>
            <div className="mt-0.5 text-[10px] text-indigo-100/80">
              {isAr ? "فحص آلي للمالية والمكتبة والأمن" : "Live Finance, Library & Security probes"}
            </div>
          </div>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 font-semibold ${
            banner.tone === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200"
              : "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="text-xs opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}

      {/* 4 Tabs */}
      <div className="flex flex-wrap gap-2 rounded-2xl border border-slate-200/80 bg-white p-2 shadow-sm dark:border-white/10 dark:bg-slate-900">
        {(
          [
            {
              id: "pipeline",
              ar: "📋 طلبات إخلاء الطرف الجارية",
              en: "📋 Active Clearance Pipeline",
            },
            {
              id: "signoff_desk",
              ar: "✍️ منصة توقيع الأقسام والجهات",
              en: "✍️ Department Sign-Off Desk",
            },
            {
              id: "document_release",
              ar: "📜 إصدار الشهادات وكشوف الدرجات الموثقة",
              en: "📜 Official Sealed Document Release",
            },
            {
              id: "stations_config",
              ar: "⚙️ محطات ومسارات إخلاء الطرف",
              en: "⚙️ Clearance Stations Config",
            },
          ] as Array<{ id: ClearanceHubTab; ar: string; en: string }>
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`rounded-xl px-4 py-2 font-bold transition ${
              activeTab === t.id
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            {isAr ? t.ar : t.en}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل مسارات إخلاء الطرف والوثائق الرسمية..." : "Loading digital clearance pipelines..."}
        </div>
      ) : (
        <>
          {/* TAB 1: Active Clearance Pipeline */}
          {activeTab === "pipeline" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={reqSearch}
                    onChange={(e) => setReqSearch(e.target.value)}
                    placeholder={
                      isAr
                        ? "بحث برقم الطلب أو اسم الطالب أو رقم القيد..."
                        : "Search request #, student name, or admission #..."
                    }
                    className="w-64 rounded-lg border border-slate-200 px-3 py-1.5 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <select
                    value={reqStatusFilter}
                    onChange={(e) => setReqStatusFilter(e.target.value)}
                    className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="ALL">{isAr ? "كل الحالات" : "All Statuses"}</option>
                    <option value="ON_HOLD">{isAr ? "محجوب (ON HOLD)" : "On Hold"}</option>
                    <option value="PENDING_STATIONS">{isAr ? "قيد التوقيع" : "Pending Stations"}</option>
                    <option value="APPROVED_COMPLETED">{isAr ? "مكتمل ومعتمد" : "Approved & Completed"}</option>
                    <option value="CANCELLED">{isAr ? "ملغى" : "Cancelled"}</option>
                  </select>
                </div>
                <div className="text-slate-500">
                  {isAr ? `إجمالي المعروض: ${filteredRequests.length}` : `Showing ${filteredRequests.length} request(s)`}
                </div>
              </div>

              {filteredRequests.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد طلبات إخلاء طرف مطابقة"
                  titleEn="No matching clearance requests"
                  descAr="افتح أول طلب إخلاء طرف ليقوم النظام بفحص الذمم المالية وإعارات المكتبة والبطاقات الأمنية آلياً."
                  descEn="Open a clearance request to automatically probe Finance GL, Library Loans, and Security Passes."
                  ctaLabelAr="فتح طلب إخلاء طرف"
                  ctaLabelEn="Open Clearance Request"
                  onAdd={() => setNewReqOpen(true)}
                />
              ) : (
                <div className="space-y-4">
                  {filteredRequests.map((req) => {
                    const stBadge = requestStatusBadge(req.status, isAr);
                    return (
                      <div
                        key={req.id}
                        className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm transition hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3 dark:border-white/10">
                          <div className="space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-black text-indigo-700 dark:text-indigo-300">
                                {req.request_number}
                              </span>
                              <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${stBadge.cls}`}>
                                {stBadge.label}
                              </span>
                              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                {isAr ? req.clearance_type_ar : req.clearance_type_en}
                              </span>
                              {req.security_passes_revoked && (
                                <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
                                  {isAr ? "🔒 بطاقات البوابات ملغاة آلياً" : "🔒 Gate Passes Auto-Revoked"}
                                </span>
                              )}
                            </div>
                            <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                              {isAr ? req.student_name_ar : req.student_name_en}{" "}
                              <span className="font-mono text-xs font-normal text-slate-500">
                                ({req.admission_no})
                              </span>
                            </div>
                            <div className="flex flex-wrap gap-3 text-[11px] text-slate-500">
                              <span>
                                {isAr ? "الذمة المالية وقت الفحص:" : "Finance Snapshot:"}{" "}
                                <strong className={req.finance_snapshot_due > 0 ? "text-rose-600" : "text-emerald-600"}>
                                  {req.finance_snapshot_due.toLocaleString()}
                                </strong>
                              </span>
                              {req.target_destination && (
                                <span>
                                  {isAr ? "الجهة:" : "Destination:"} <strong>{req.target_destination}</strong>
                                </span>
                              )}
                              <span>
                                {isAr
                                  ? `الإنجاز: ${req.progress.cleared_mandatory} / ${req.progress.total_mandatory} محطة إلزامية (${req.progress.percent}%)`
                                  : `Progress: ${req.progress.cleared_mandatory} / ${req.progress.total_mandatory} mandatory (${req.progress.percent}%)`}
                              </span>
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              disabled={reprobingId === req.id || req.status === "CANCELLED"}
                              onClick={() => void handleReprobe(req.id)}
                              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-bold text-indigo-800 transition hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-200"
                            >
                              {reprobingId === req.id
                                ? isAr
                                  ? "⏳ جاري الفحص..."
                                  : "⏳ Probing..."
                                : isAr
                                  ? "🔄 إعادة فحص الذمم الآلي"
                                  : "🔄 Live Re-Probe"}
                            </button>
                            <button
                              type="button"
                              disabled={downloadingId === req.id}
                              onClick={() => void handleDownloadClearancePdf(req)}
                              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-bold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-100"
                            >
                              {isAr ? "🖨️ استمارة PDF" : "🖨️ Clearance PDF"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setIssueReqId(req.id);
                                setActiveTab("document_release");
                              }}
                              className={`rounded-lg px-3 py-1.5 font-bold text-white transition ${
                                req.status === "APPROVED_COMPLETED"
                                  ? "bg-emerald-600 hover:bg-emerald-700"
                                  : "bg-slate-500 hover:bg-slate-600"
                              }`}
                            >
                              {req.status === "APPROVED_COMPLETED"
                                ? isAr
                                  ? "📜 إصدار الوثائق الرسمية"
                                  : "📜 Issue Official Docs"
                                : isAr
                                  ? "🔒 الوثائق محجوبة"
                                  : "🔒 Docs Gated"}
                            </button>
                          </div>
                        </div>

                        {/* Horizontal Visual Station Pipeline */}
                        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
                          {req.signoffs.map((sg) => {
                            const badge = decisionBadge(sg.decision, isAr);
                            return (
                              <button
                                key={sg.id}
                                type="button"
                                onClick={() =>
                                  openSignoffModal({
                                    request_id: req.id,
                                    request_number: req.request_number,
                                    student_label: isAr ? req.student_name_ar : req.student_name_en,
                                    station_code: sg.station_code,
                                    station_label: isAr ? sg.station_name_ar : sg.station_name_en,
                                    auto_probe_type: sg.auto_probe_type,
                                    current_decision: sg.decision,
                                    auto_detail: sg.auto_detected_hold_detail,
                                    hold_amount: sg.hold_amount,
                                    officer_notes: sg.officer_notes || "",
                                  })
                                }
                                className={`flex flex-col justify-between rounded-xl border p-2.5 text-start transition hover:shadow-md ${badge.cls}`}
                              >
                                <div className="space-y-1">
                                  <div className="flex items-center justify-between gap-1">
                                    <span className="text-[10px] font-black uppercase opacity-75">
                                      {sg.station_code}
                                    </span>
                                    {sg.auto_probe_type !== "NONE" && (
                                      <span className="rounded bg-black/10 px-1.5 py-0.5 text-[9px] font-bold">
                                        AUTO
                                      </span>
                                    )}
                                  </div>
                                  <div className="font-bold leading-snug">
                                    {isAr ? sg.station_name_ar : sg.station_name_en}
                                  </div>
                                </div>
                                <div className="mt-2 space-y-1">
                                  <div className="text-[11px] font-extrabold">{badge.label}</div>
                                  {sg.hold_amount > 0 && (
                                    <div className="font-mono text-[10px] font-bold">
                                      {isAr ? "مبلغ:" : "Due:"} {sg.hold_amount.toLocaleString()}
                                    </div>
                                  )}
                                  {(sg.officer_notes || sg.auto_detected_hold_detail) && (
                                    <div className="line-clamp-2 text-[10px] opacity-80">
                                      {sg.officer_notes || sg.auto_detected_hold_detail}
                                    </div>
                                  )}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: Department Sign-Off Desk */}
          {activeTab === "signoff_desk" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setQueueStationFilter("ALL")}
                    className={`rounded-lg px-2.5 py-1 font-bold ${
                      queueStationFilter === "ALL"
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200"
                    }`}
                  >
                    {isAr ? "كل الأقسام" : "All Departments"}
                  </button>
                  {stations.map((st) => (
                    <button
                      key={st.id}
                      type="button"
                      onClick={() => setQueueStationFilter(st.station_code)}
                      className={`rounded-lg px-2.5 py-1 font-bold ${
                        queueStationFilter === st.station_code
                          ? "bg-indigo-600 text-white"
                          : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200"
                      }`}
                    >
                      {isAr ? st.name_ar : st.name_en}
                    </button>
                  ))}
                </div>
                <select
                  value={queueDecisionFilter}
                  onChange={(e) => setQueueDecisionFilter(e.target.value)}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="ALL">{isAr ? "كل القرارات" : "All Decisions"}</option>
                  <option value="HOLD_ACTIVE">{isAr ? "🔴 محجوب بذمة/عهدة" : "🔴 Hold Active"}</option>
                  <option value="PENDING">{isAr ? "🟡 بانتظار التوقيع" : "🟡 Pending"}</option>
                  <option value="CLEARED">{isAr ? "🟢 مُخلى" : "🟢 Cleared"}</option>
                  <option value="WAIVED_OVERRIDE">{isAr ? "🟣 استثناء موثّق" : "🟣 Waived Override"}</option>
                </select>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start">
                  <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold text-slate-600 dark:border-white/10 dark:bg-slate-800/60 dark:text-slate-300">
                    <tr>
                      <th className="px-3 py-2.5">{isAr ? "الطلب / الطالب" : "Request / Student"}</th>
                      <th className="px-3 py-2.5">{isAr ? "المحطة / القسم" : "Station / Dept"}</th>
                      <th className="px-3 py-2.5">{isAr ? "الحالة" : "Decision"}</th>
                      <th className="px-3 py-2.5">{isAr ? "الفحص الآلي / الملاحظات" : "Live Probe / Officer Notes"}</th>
                      <th className="px-3 py-2.5">{isAr ? "إجراء التوقيع" : "Sign-Off Action"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                    {filteredQueue.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                          {isAr ? "لا توجد مهام توقيع مطابقة للفلتر." : "No sign-off queue items match your filter."}
                        </td>
                      </tr>
                    ) : (
                      filteredQueue.map((item) => {
                        const badge = decisionBadge(item.decision, isAr);
                        return (
                          <tr key={item.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                            <td className="px-3 py-2.5">
                              <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                                {item.request_number}
                              </div>
                              <div className="font-bold text-slate-900 dark:text-white">
                                {isAr ? item.student_name_ar : item.student_name_en}
                              </div>
                              <div className="text-[10px] text-slate-500">
                                {item.admission_no} · {isAr ? item.clearance_type_ar : item.clearance_type_en}
                              </div>
                            </td>
                            <td className="px-3 py-2.5">
                              <div className="font-bold">{isAr ? item.station_name_ar : item.station_name_en}</div>
                              <div className="font-mono text-[10px] text-slate-500">{item.station_code}</div>
                            </td>
                            <td className="px-3 py-2.5">
                              <span className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${badge.cls}`}>
                                {badge.label}
                              </span>
                              {item.hold_amount > 0 && (
                                <div className="mt-1 font-mono text-[10px] font-bold text-rose-600">
                                  {item.hold_amount.toLocaleString()}
                                </div>
                              )}
                            </td>
                            <td className="max-w-xs px-3 py-2.5 text-[11px] text-slate-600 dark:text-slate-300">
                              {item.officer_notes && (
                                <div className="font-semibold text-slate-900 dark:text-white">{item.officer_notes}</div>
                              )}
                              {item.auto_detected_hold_detail && (
                                <div className="text-[10px] text-slate-500">{item.auto_detected_hold_detail}</div>
                              )}
                            </td>
                            <td className="px-3 py-2.5">
                              <button
                                type="button"
                                onClick={() =>
                                  openSignoffModal({
                                    request_id: item.clearance_request_id,
                                    request_number: item.request_number,
                                    student_label: isAr ? item.student_name_ar : item.student_name_en,
                                    station_code: item.station_code,
                                    station_label: isAr ? item.station_name_ar : item.station_name_en,
                                    auto_probe_type: item.auto_probe_type,
                                    current_decision: item.decision,
                                    auto_detail: item.auto_detected_hold_detail,
                                    hold_amount: item.hold_amount,
                                    officer_notes: item.officer_notes || "",
                                  })
                                }
                                className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
                              >
                                {isAr ? "✍️ توقيع / قرار" : "✍️ Decide"}
                              </button>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* TAB 3: Official Sealed Document Release */}
          {activeTab === "document_release" && (
            <div className="grid gap-4 lg:grid-cols-12">
              {/* Issue New Sealed Document Panel */}
              <form
                onSubmit={handleIssueOfficialDocument}
                className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900 lg:col-span-5"
              >
                <div className="border-b border-slate-100 pb-2 dark:border-white/10">
                  <h3 className="text-sm font-black text-slate-900 dark:text-white">
                    {isAr ? "📜 بوابة إصدار الوثائق الرسمية المختومة" : "📜 Hard-Gated Official Document Release"}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    {isAr
                      ? "مقفلة آلياً برمز HTTP 409 حتى يصبح إخلاء الطرف مكتملاً ومعتمداً بالكامل."
                      : "Strictly locked (HTTP 409 CLEARANCE_INCOMPLETE) until clearance reaches APPROVED_COMPLETED."}
                  </p>
                </div>

                <div className="space-y-1">
                  <label className="font-bold text-slate-700 dark:text-slate-200">
                    {isAr ? "طلب إخلاء الطرف المرتبط" : "Linked Clearance Request"}
                  </label>
                  <select
                    value={issueReqId}
                    onChange={(e) => {
                      setIssueReqId(e.target.value);
                      setIssueErr(null);
                    }}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "— اختر طلب إخلاء طرف —" : "— Select Clearance Request —"}</option>
                    {requests
                      .filter((r) => r.status !== "CANCELLED")
                      .map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.status === "APPROVED_COMPLETED" ? "🔓 " : "🔒 "}
                          {r.request_number} — {isAr ? r.student_name_ar : r.student_name_en} ({r.status})
                        </option>
                      ))}
                  </select>
                </div>

                {/* Live Gate Status Preview */}
                {selectedIssueRequest && (
                  <div
                    className={`rounded-xl border p-3 ${
                      selectedIssueRequest.status === "APPROVED_COMPLETED"
                        ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200"
                        : "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200"
                    }`}
                  >
                    <div className="font-extrabold">
                      {selectedIssueRequest.status === "APPROVED_COMPLETED"
                        ? isAr
                          ? "🔓 البوابة مفتوحة — إخلاء الطرف مكتمل ومعتمد للإصدار"
                          : "🔓 Gate Unlocked — Clearance APPROVED_COMPLETED"
                        : isAr
                          ? "🔒 الإصدار محجوب — بانتظار استكمال الجهات التالية:"
                          : "🔒 Release Locked — Blocking Departments:"}
                    </div>
                    {selectedBlockingStations.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {selectedBlockingStations.map((bs) => (
                          <span
                            key={bs.id}
                            className="rounded-md bg-rose-200/80 px-2 py-0.5 text-[10px] font-bold text-rose-950 dark:bg-rose-900/60 dark:text-rose-100"
                          >
                            {isAr ? bs.station_name_ar : bs.station_name_en} ({bs.decision})
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                <div className="space-y-1">
                  <label className="font-bold text-slate-700 dark:text-slate-200">
                    {isAr ? "نوع الوثيقة الرسمية" : "Official Document Type"}
                  </label>
                  <select
                    value={issueDocType}
                    onChange={(e) => setIssueDocType(e.target.value as DocumentType)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    {(Object.keys(DOC_TYPE_META) as DocumentType[]).map((dt) => (
                      <option key={dt} value={dt}>
                        {DOC_TYPE_META[dt].icon} {isAr ? DOC_TYPE_META[dt].ar : DOC_TYPE_META[dt].en}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    value={issueTitleAr}
                    onChange={(e) => setIssueTitleAr(e.target.value)}
                    placeholder={isAr ? "عنوان مخصص (عربي — اختياري)" : "Custom Title AR (optional)"}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    value={issueTitleEn}
                    onChange={(e) => setIssueTitleEn(e.target.value)}
                    placeholder={isAr ? "عنوان مخصص (إنجليزي — اختياري)" : "Custom Title EN (optional)"}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    value={issueGpaOrGrade}
                    onChange={(e) => setIssueGpaOrGrade(e.target.value)}
                    placeholder={isAr ? "المعدل / النتيجة النهائية (مثال: 3.85 / 96%)" : "GPA / Final Grade (e.g. 3.85 / 96%)"}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    value={issueHonors}
                    onChange={(e) => setIssueHonors(e.target.value)}
                    placeholder={isAr ? "التقدير / مرتبة الشرف (اختياري)" : "Honors / Distinction (optional)"}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <textarea
                  rows={2}
                  value={issueNotes}
                  onChange={(e) => setIssueNotes(e.target.value)}
                  placeholder={isAr ? "ملاحظات المسجل الأكاديمي..." : "Registrar notes..."}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />

                {issueErr && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 p-2.5 font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
                    {issueErr}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={issuingDoc || !selectedIssueRequest}
                  className="w-full rounded-xl bg-indigo-600 px-4 py-2.5 font-black text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
                >
                  {issuingDoc
                    ? isAr
                      ? "⏳ جاري الختم والإصدار..."
                      : "⏳ Sealing & Issuing..."
                    : isAr
                      ? "🛡️ إصدار وختم الوثيقة الرسمية (HMAC QR)"
                      : "🛡️ Issue & Seal Official Document (HMAC QR)"}
                </button>
              </form>

              {/* Issued Official Documents Registry */}
              <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900 lg:col-span-7">
                <div className="flex items-center justify-between border-b border-slate-100 pb-2 dark:border-white/10">
                  <h3 className="text-sm font-black text-slate-900 dark:text-white">
                    {isAr
                      ? `سجل الوثائق الرسمية الصادرة والموثّقة (${documents.length})`
                      : `Issued Sealed Official Documents (${documents.length})`}
                  </h3>
                </div>

                {documents.length === 0 ? (
                  <div className="py-10 text-center text-slate-400">
                    {isAr
                      ? "لم يتم إصدار أي وثائق رسمية بعد. أكمل إخلاء الطرف ثم أصدر أول شهادة أو كشف درجات."
                      : "No official documents issued yet. Complete a clearance request to unlock release."}
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {documents.map((doc) => {
                      const localVerifyPath = `/verify-document?tenant=${encodeURIComponent(
                        overview?.tenant_slug || brand.slug || "",
                      )}&serial=${encodeURIComponent(doc.certificate_serial)}&sig=${encodeURIComponent(
                        doc.hmac_sig,
                      )}`;
                      return (
                        <div
                          key={doc.id}
                          className="rounded-xl border border-slate-200/80 p-3 transition hover:border-indigo-300 dark:border-white/10"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-xs font-black text-indigo-700 dark:text-indigo-300">
                                  {doc.certificate_serial}
                                </span>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                    doc.status === "VALID"
                                      ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200"
                                      : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
                                  }`}
                                >
                                  {doc.status === "VALID"
                                    ? isAr
                                      ? "✅ سارية ومعتمدة"
                                      : "✅ VALID"
                                    : isAr
                                      ? "⛔ ملغاة"
                                      : "⛔ REVOKED"}
                                </span>
                                <span className="text-[10px] text-slate-500">
                                  {DOC_TYPE_META[doc.document_type]?.icon}{" "}
                                  {isAr ? doc.title_ar : doc.title_en}
                                </span>
                              </div>
                              <div className="font-bold text-slate-900 dark:text-white">
                                {isAr ? doc.student_name_ar : doc.student_name_en}{" "}
                                <span className="font-mono text-[11px] font-normal text-slate-500">
                                  ({doc.admission_no}) · {doc.request_number}
                                </span>
                              </div>
                              {doc.revoked_reason && (
                                <div className="text-[11px] font-semibold text-rose-600">
                                  {isAr ? "سبب الإلغاء:" : "Revocation Reason:"} {doc.revoked_reason}
                                </div>
                              )}
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                disabled={downloadingId === doc.id}
                                onClick={() => void handleDownloadOfficialDocPdf(doc)}
                                className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
                              >
                                {isAr ? "📄 PDF مختوم" : "📄 Sealed PDF"}
                              </button>
                              <a
                                href={localVerifyPath}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200"
                              >
                                {isAr ? "🔍 رابط التحقق QR" : "🔍 Verify QR"}
                              </a>
                              {doc.status === "VALID" && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setRevokeTarget(doc);
                                    setRevokeReason("");
                                    setRevokeErr(null);
                                  }}
                                  className="rounded-lg border border-rose-200 px-2.5 py-1.5 font-bold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30 dark:text-rose-300"
                                >
                                  {isAr ? "⛔ إلغاء" : "⛔ Revoke"}
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 4: Clearance Stations Config */}
          {activeTab === "stations_config" && (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                <div>
                  <h3 className="text-sm font-black text-slate-900 dark:text-white">
                    {isAr ? "⚙️ تهيئة محطات ومسارات إخلاء الطرف" : "⚙️ Clearance Workflow Stations Configuration"}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    {isAr
                      ? "حدّد المحطات الإلزامية والاختيارية وربط الفحص الآلي (المالية، المكتبة، الأمن) حسب نوع الإخلاء."
                      : "Configure mandatory/optional stations, live database probes, and applicable clearance types."}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => openStationModal()}
                  className="rounded-xl bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-700"
                >
                  {isAr ? "+ إضافة محطة إخلاء" : "+ Add Station"}
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-start">
                  <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold text-slate-600 dark:border-white/10 dark:bg-slate-800/60 dark:text-slate-300">
                    <tr>
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">{isAr ? "الرمز والاسم" : "Code & Name"}</th>
                      <th className="px-3 py-2">{isAr ? "الفحص الآلي" : "Auto-Probe"}</th>
                      <th className="px-3 py-2">{isAr ? "الدور المسؤول" : "Role"}</th>
                      <th className="px-3 py-2">{isAr ? "ينطبق على" : "Applies To"}</th>
                      <th className="px-3 py-2">{isAr ? "إلزامي / نشط" : "Mandatory / Active"}</th>
                      <th className="px-3 py-2">{isAr ? "تعديل" : "Edit"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                    {stations.map((st) => (
                      <tr key={st.id}>
                        <td className="px-3 py-2 font-mono">{st.sort_order}</td>
                        <td className="px-3 py-2">
                          <div className="font-bold text-slate-900 dark:text-white">
                            {isAr ? st.name_ar : st.name_en}
                          </div>
                          <div className="font-mono text-[10px] text-slate-500">{st.station_code}</div>
                        </td>
                        <td className="px-3 py-2">
                          <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-200">
                            {st.auto_probe_type}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px]">{st.required_role_code || "—"}</td>
                        <td className="px-3 py-2">
                          <div className="flex flex-wrap gap-1">
                            {(st.applies_to_types || []).map((t) => (
                              <span
                                key={t}
                                className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold dark:bg-slate-800"
                              >
                                {t}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          <span className="font-bold">
                            {st.is_mandatory ? (isAr ? "إلزامي" : "Mandatory") : isAr ? "اختياري" : "Optional"}
                          </span>{" "}
                          ·{" "}
                          <span className={st.is_active ? "text-emerald-600" : "text-slate-400"}>
                            {st.is_active ? (isAr ? "نشط" : "Active") : isAr ? "معطّل" : "Inactive"}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          <button
                            type="button"
                            onClick={() => openStationModal(st)}
                            className="rounded-lg border border-slate-200 px-2.5 py-1 font-bold hover:bg-slate-50 dark:border-white/15 dark:hover:bg-slate-800"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}

      {/* Modal 1: New Clearance Request (with usePersistedFormDraft) */}
      <CrudModal
        open={newReqOpen}
        isAr={isAr}
        title={isAr ? "فتح طلب إخلاء طرف إلكتروني جديد" : "Open New Digital Clearance Request"}
        subtitle={
          isAr
            ? "سيقوم النظام فور الحفظ بفحص الذمم المالية والمكتبة والبطاقات الأمنية آلياً."
            : "Live probes against Finance GL, Library Loans, and Security Passes run automatically upon creation."
        }
        onClose={() => setNewReqOpen(false)}
        onSubmit={handleCreateRequest}
        submitLabelAr="فتح الطلب وتشغيل الفحص الآلي"
        submitLabelEn="Create & Run Live Probes"
        hasUnsavedDraft={newReqDraft.isDirty}
        busy={savingReq}
        error={newReqErr}
      >
        <div className="space-y-3 text-xs">
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={newReqDraft.hasRestoredDraft}
            isDirty={newReqDraft.isDirty}
            lastSavedAt={newReqDraft.lastSavedAt}
            onReset={() => newReqDraft.clearDraft()}
          />
          <div className="space-y-1">
            <label className="font-bold">
              {isAr ? overview?.sector?.student_term_ar || "الطالب" : overview?.sector?.student_term_en || "Student"} *
            </label>
            <select
              required
              value={newReqDraft.values.student_id}
              onChange={(e) =>
                newReqDraft.setValues({ ...newReqDraft.values, student_id: e.target.value })
              }
              className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              <option value="">{isAr ? "— اختر من السجل —" : "— Select Student —"}</option>
              {students.map((st) => (
                <option key={st.id} value={st.id}>
                  {st.admission_no} — {isAr ? st.full_name_ar : st.full_name_en}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="font-bold">{isAr ? "نوع إخلاء الطرف" : "Clearance Type"} *</label>
            <select
              value={newReqDraft.values.clearance_type}
              onChange={(e) =>
                newReqDraft.setValues({
                  ...newReqDraft.values,
                  clearance_type: e.target.value as ClearanceType,
                })
              }
              className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(overview?.sector?.recommended_clearance_types || ALL_CLEARANCE_TYPES).map((ct) => (
                <option key={ct.code} value={ct.code}>
                  {isAr ? ct.ar : ct.en}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="font-bold">
              {isAr ? "الجهة المحوّل إليها / الغرض (اختياري)" : "Target Destination / Institution (Optional)"}
            </label>
            <input
              value={newReqDraft.values.target_destination}
              onChange={(e) =>
                newReqDraft.setValues({ ...newReqDraft.values, target_destination: e.target.value })
              }
              placeholder={
                isAr ? "مثال: مدارس النهضة / استلام وثيقة التخرج" : "e.g., Target School / Degree Release"
              }
              className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label className="font-bold">{isAr ? "ملاحظات الطلب" : "Reason / Notes"}</label>
            <textarea
              rows={3}
              value={newReqDraft.values.reason_notes}
              onChange={(e) =>
                newReqDraft.setValues({ ...newReqDraft.values, reason_notes: e.target.value })
              }
              className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </div>
        </div>
      </CrudModal>

      {/* Modal 2: Department Station Sign-Off */}
      <CrudModal
        open={Boolean(signoffTarget)}
        isAr={isAr}
        title={
          signoffTarget
            ? isAr
              ? `توقيع محطة: ${signoffTarget.station_label}`
              : `Station Sign-Off: ${signoffTarget.station_label}`
            : ""
        }
        subtitle={
          signoffTarget
            ? `${signoffTarget.request_number} — ${signoffTarget.student_label}`
            : ""
        }
        onClose={() => setSignoffTarget(null)}
        onSubmit={handleSubmitSignoff}
        submitLabelAr="اعتماد قرار المحطة"
        submitLabelEn="Save Station Decision"
        busy={savingSignoff}
        error={signoffErr}
      >
        {signoffTarget && (
          <div className="space-y-3 text-xs">
            {signoffTarget.auto_detail && (
              <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-indigo-900 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-200">
                <div className="font-extrabold">
                  {isAr ? "نتيجة الفحص الآلي المباشر:" : "Live Automated Probe Result:"}
                </div>
                <div className="mt-1">{signoffTarget.auto_detail}</div>
              </div>
            )}

            <div className="space-y-1">
              <label className="font-bold">{isAr ? "القرار" : "Decision"}</label>
              <select
                value={signoffDecision}
                onChange={(e) => setSignoffDecision(e.target.value as SignoffDecision)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="CLEARED">{isAr ? "🟢 إخلاء وموافقة (CLEARED)" : "🟢 Cleared"}</option>
                <option value="HOLD_ACTIVE">{isAr ? "🔴 وضع حجب / عهدة (HOLD_ACTIVE)" : "🔴 Place Hold"}</option>
                <option value="WAIVED_OVERRIDE">
                  {isAr ? "🟣 استثناء إداري/مالي موثّق (WAIVED_OVERRIDE)" : "🟣 Audited Waiver Override"}
                </option>
                <option value="PENDING">{isAr ? "🟡 إعادة للانتظار (PENDING)" : "🟡 Reset to Pending"}</option>
              </select>
            </div>

            {signoffDecision === "HOLD_ACTIVE" && (
              <div className="space-y-1">
                <label className="font-bold">
                  {isAr ? "مبلغ الذمة / قيمة العهدة التقديرية" : "Assessed Hold / Damage Amount"}
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={signoffHoldAmt}
                  onChange={(e) => setSignoffHoldAmt(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
              </div>
            )}

            <div className="space-y-1">
              <label className="font-bold">
                {signoffDecision === "WAIVED_OVERRIDE"
                  ? isAr
                    ? "مبرر الاستثناء الموثّق (إلزامي) *"
                    : "Mandatory Audited Waiver Justification *"
                  : isAr
                    ? "ملاحظات مسؤول القسم"
                    : "Department Officer Notes"}
              </label>
              <textarea
                rows={3}
                required={signoffDecision === "WAIVED_OVERRIDE"}
                value={signoffNotes}
                onChange={(e) => setSignoffNotes(e.target.value)}
                placeholder={
                  signoffDecision === "WAIVED_OVERRIDE"
                    ? isAr
                      ? "مثال: بموجب توجيه رئيس الجامعة / تقسيط معتمد رقم ..."
                      : "e.g., Approved payment plan waiver ref #..."
                    : isAr
                      ? "تفاصيل العهدة أو التوقيع..."
                      : "Custody check or sign-off notes..."
                }
                className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          </div>
        )}
      </CrudModal>

      {/* Modal 3: Revoke Official Document */}
      <CrudModal
        open={Boolean(revokeTarget)}
        isAr={isAr}
        title={isAr ? "⛔ إلغاء وثيقة رسمية صادرة" : "⛔ Revoke Official Released Document"}
        subtitle={revokeTarget ? revokeTarget.certificate_serial : ""}
        onClose={() => setRevokeTarget(null)}
        onSubmit={handleRevokeDocument}
        submitLabelAr="تأكيد الإلغاء الفوري"
        submitLabelEn="Confirm Revocation"
        busy={revokingDoc}
        error={revokeErr}
      >
        <div className="space-y-3 text-xs">
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-rose-900 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
            {isAr
              ? "سيؤدي الإلغاء إلى ظهور شارة (⛔ وثيقة ملغاة) فوراً لكل من يقوم بمسح رمز QR المطبوع عليها."
              : "Revoking this document immediately updates the public QR verification page to show REVOKED."}
          </div>
          <textarea
            rows={3}
            required
            value={revokeReason}
            onChange={(e) => setRevokeReason(e.target.value)}
            placeholder={isAr ? "سبب الإلغاء الرسمي (مثال: تعديل درجات / إصدار بديل)..." : "Official revocation reason..."}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
          />
        </div>
      </CrudModal>

      {/* Modal 4: Create / Edit Workflow Station */}
      <CrudModal
        open={stationModalOpen}
        isAr={isAr}
        title={
          editingStationId
            ? isAr
              ? "تعديل محطة إخلاء الطرف"
              : "Edit Clearance Station"
            : isAr
              ? "إضافة محطة إخلاء طرف جديدة"
              : "Add Clearance Workflow Station"
        }
        onClose={() => setStationModalOpen(false)}
        onSubmit={handleSaveStation}
        submitLabelAr="حفظ المحطة"
        submitLabelEn="Save Station"
        busy={savingStation}
        error={stationErr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="font-bold">{isAr ? "رمز المحطة (CODE)" : "Station Code"} *</label>
              <input
                required
                disabled={Boolean(editingStationId)}
                value={stationForm.station_code}
                onChange={(e) => setStationForm({ ...stationForm, station_code: e.target.value.toUpperCase() })}
                placeholder="SPORTS_CLUB"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono disabled:opacity-60 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div className="space-y-1">
              <label className="font-bold">{isAr ? "الترتيب" : "Sort Order"}</label>
              <input
                type="number"
                value={stationForm.sort_order}
                onChange={(e) => setStationForm({ ...stationForm, sort_order: Number(e.target.value) })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <input
              required
              value={stationForm.name_ar}
              onChange={(e) => setStationForm({ ...stationForm, name_ar: e.target.value })}
              placeholder={isAr ? "الاسم بالعربية *" : "Arabic Name *"}
              className="rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
            <input
              required
              value={stationForm.name_en}
              onChange={(e) => setStationForm({ ...stationForm, name_en: e.target.value })}
              placeholder={isAr ? "الاسم بالإنجليزية *" : "English Name *"}
              className="rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="font-bold">{isAr ? "الفحص الآلي المرتبط" : "Automated Live Probe"}</label>
              <select
                value={stationForm.auto_probe_type}
                onChange={(e) =>
                  setStationForm({
                    ...stationForm,
                    auto_probe_type: e.target.value as ClearanceStation["auto_probe_type"],
                  })
                }
                className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="NONE">NONE ({isAr ? "توقيع بشري فقط" : "Manual Sign-Off"})</option>
                <option value="FINANCE_BALANCE">FINANCE_BALANCE ({isAr ? "فحص الذمم المالية" : "Finance GL"})</option>
                <option value="LIBRARY_LOANS">LIBRARY_LOANS ({isAr ? "فحص إعارات المكتبة" : "Library Loans"})</option>
                <option value="SECURITY_PASSES">SECURITY_PASSES ({isAr ? "فحص بطاقات الأمن" : "Security Passes"})</option>
              </select>
            </div>
            <div className="space-y-1">
              <label className="font-bold">{isAr ? "الوحدة التنظيمية (اختياري)" : "Responsible Org Unit"}</label>
              <select
                value={stationForm.responsible_org_unit_id}
                onChange={(e) => setStationForm({ ...stationForm, responsible_org_unit_id: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— بدون ربط محدد —" : "— None —"}</option>
                {orgUnits.map((ou) => (
                  <option key={ou.id} value={ou.id}>
                    {ou.code} — {isAr ? ou.name_ar : ou.name_en}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="font-bold">{isAr ? "أنواع الإخلاء المشمولة" : "Applicable Clearance Types"}</label>
            <div className="flex flex-wrap gap-1.5">
              {ALL_CLEARANCE_TYPES.map((ct) => {
                const active = stationForm.applies_to_types.includes(ct.code);
                return (
                  <button
                    key={ct.code}
                    type="button"
                    onClick={() => toggleStationClearanceType(ct.code)}
                    className={`rounded-lg border px-2.5 py-1 font-bold ${
                      active
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-600 dark:border-white/15 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {isAr ? ct.ar : ct.en}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap gap-4 pt-1">
            <label className="flex items-center gap-2 font-bold">
              <input
                type="checkbox"
                checked={stationForm.is_mandatory}
                onChange={(e) => setStationForm({ ...stationForm, is_mandatory: e.target.checked })}
              />
              <span>{isAr ? "محطة إلزامية قبل إصدار الوثائق" : "Mandatory for Document Release"}</span>
            </label>
            <label className="flex items-center gap-2 font-bold">
              <input
                type="checkbox"
                checked={stationForm.is_active}
                onChange={(e) => setStationForm({ ...stationForm, is_active: e.target.checked })}
              />
              <span>{isAr ? "مفعّلة" : "Active"}</span>
            </label>
          </div>
        </div>
      </CrudModal>
    </div>
  );
}
