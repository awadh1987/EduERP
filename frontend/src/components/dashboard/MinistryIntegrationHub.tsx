"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface Governorate {
  code: string;
  name_ar: string;
  name_en: string;
}

interface MinistryProfile {
  id: string;
  ministry_authority: "MOE_YEMEN" | "MOHESR_YEMEN" | "TEVT_YEMEN" | "DUAL";
  statistical_institution_code: string | null;
  license_number: string | null;
  license_issue_date: string | null;
  license_expiry_date: string | null;
  license_days_remaining: number | null;
  governorate_code: string | null;
  governorate_name_ar: string | null;
  governorate_name_en: string | null;
  directorate_code: string | null;
  directorate_name_ar: string | null;
  directorate_name_en: string | null;
  accreditation_status: string;
  sync_transport_mode: "OFFICIAL_BATCH" | "DIRECT_API" | "HYBRID";
  api_base_url: string | null;
  has_api_credentials: boolean;
  has_hmac_secret: boolean;
  api_credentials_masked: string | null;
  hmac_secret_masked: string | null;
  enforce_ministry_seat_quota: boolean;
  notes: string | null;
}

interface QuotaRow {
  id: string;
  academic_year_id: string;
  specialization_id: string | null;
  program_grade_id: string | null;
  ministry_program_code: string;
  program_name_ar: string;
  program_name_en: string;
  approved_seat_capacity: number;
  enrolled_count: number;
  remaining_seats: number;
  utilization_pct: number;
  ministry_scholarship_seats: number;
  scholarship_used: number;
  min_high_school_average: number;
  allowed_secondary_streams: string[];
  caqay_accreditation_ref: string | null;
  caqay_nars_mapped: boolean;
}

interface SyncBatch {
  id: string;
  batch_code: string;
  direction: string;
  exchange_type: string;
  status: string;
  transport_mode: string;
  total_records: number;
  valid_records: number;
  error_records: number;
  created_at: string;
}

interface ApiClientRow {
  id: string;
  client_name: string;
  authority_code: string;
  api_key_prefix: string;
  allowed_scopes: string[];
  ip_allowlist: string[];
  is_active: boolean;
  last_used_at: string | null;
}

type HubTab =
  | "profile"
  | "quotas"
  | "oas"
  | "graduation"
  | "caqay"
  | "moe_exams"
  | "moe_census"
  | "gateway";

export function MinistryIntegrationHub() {
  const { locale } = useLocale();
  const isAr = locale !== "en";

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [isHigherEd, setIsHigherEd] = useState(false);
  const [sector, setSector] = useState("PRIVATE");
  const [activeTab, setActiveTab] = useState<HubTab>("profile");

  const [profile, setProfile] = useState<MinistryProfile | null>(null);
  const [governorates, setGovernorates] = useState<Governorate[]>([]);
  const [quotas, setQuotas] = useState<QuotaRow[]>([]);
  const [specializations, setSpecializations] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string }>>([]);
  const [grades, setGrades] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string }>>([]);
  const [batches, setBatches] = useState<SyncBatch[]>([]);
  const [apiClients, setApiClients] = useState<ApiClientRow[]>([]);

  // Profile form state
  const [profForm, setProfForm] = useState({
    ministry_authority: "MOE_YEMEN" as "MOE_YEMEN" | "MOHESR_YEMEN" | "TEVT_YEMEN" | "DUAL",
    statistical_institution_code: "",
    license_number: "",
    license_issue_date: "",
    license_expiry_date: "",
    governorate_code: "SANAA_CAPITAL",
    directorate_code: "",
    directorate_name_ar: "",
    directorate_name_en: "",
    accreditation_status: "LICENSED",
    sync_transport_mode: "OFFICIAL_BATCH" as "OFFICIAL_BATCH" | "DIRECT_API" | "HYBRID",
    api_base_url: "",
    api_credentials_raw: "",
    hmac_secret_raw: "",
    enforce_ministry_seat_quota: true,
    notes: "",
  });

  // Quota form state
  const [quotaForm, setQuotaForm] = useState({
    specialization_id: "",
    program_grade_id: "",
    ministry_program_code: "",
    approved_seat_capacity: 60,
    ministry_scholarship_seats: 5,
    min_high_school_average: 65,
    caqay_accreditation_ref: "",
    caqay_nars_mapped: false,
  });

  // OAS dry-run state
  const [oasJson, setOasJson] = useState("");
  const [oasResult, setOasResult] = useState<Record<string, unknown> | null>(null);

  // Graduation roster state
  const [gradPreview, setGradPreview] = useState<{ eligible_count: number; blocked_count: number; eligible: Array<Record<string, unknown>>; blocked: Array<Record<string, unknown>> } | null>(null);
  const [lastGradBatchId, setLastGradBatchId] = useState<string | null>(null);
  const [attestJson, setAttestJson] = useState("");

  // CAQAY state
  const [caqay, setCaqay] = useState<Record<string, unknown> | null>(null);

  // K-12 Exam Candidates & Census state
  const [examGradeLevel, setExamGradeLevel] = useState<"GRADE_9" | "GRADE_12">("GRADE_12");
  const [examCandidates, setExamCandidates] = useState<Array<Record<string, unknown>>>([]);
  const [lastExamBatchId, setLastExamBatchId] = useState<string | null>(null);
  const [seatImportJson, setSeatImportJson] = useState("");
  const [census, setCensus] = useState<Record<string, unknown> | null>(null);

  // API Client state
  const [newClientForm, setNewClientForm] = useState({
    client_name: "",
    authority_code: "MOHESR_YEMEN",
    scopes: ["VERIFY_CREDENTIAL", "PULL_CENSUS"],
  });
  const [issuedSecretModal, setIssuedSecretModal] = useState<{ api_key: string; hmac_secret: string } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const ov = await clientApiFetch<{
        is_higher_ed: boolean;
        institution_sector: string;
        profile: MinistryProfile | null;
        governorates: Governorate[];
        recent_batches: SyncBatch[];
        caqay_readiness: Record<string, unknown> | null;
      }>("/api/v1/ministry-integration/overview", { locale });

      setIsHigherEd(Boolean(ov.is_higher_ed));
      setSector(ov.institution_sector || "PRIVATE");
      setGovernorates(ov.governorates || []);
      setBatches(ov.recent_batches || []);
      if (ov.caqay_readiness) setCaqay(ov.caqay_readiness);

      if (ov.profile) {
        setProfile(ov.profile);
        setProfForm((prev) => ({
          ...prev,
          ministry_authority: ov.profile!.ministry_authority,
          statistical_institution_code: ov.profile!.statistical_institution_code || "",
          license_number: ov.profile!.license_number || "",
          license_issue_date: ov.profile!.license_issue_date || "",
          license_expiry_date: ov.profile!.license_expiry_date || "",
          governorate_code: ov.profile!.governorate_code || "SANAA_CAPITAL",
          directorate_code: ov.profile!.directorate_code || "",
          directorate_name_ar: ov.profile!.directorate_name_ar || "",
          directorate_name_en: ov.profile!.directorate_name_en || "",
          accreditation_status: ov.profile!.accreditation_status || "LICENSED",
          sync_transport_mode: ov.profile!.sync_transport_mode || "OFFICIAL_BATCH",
          api_base_url: ov.profile!.api_base_url || "",
          api_credentials_raw: "",
          hmac_secret_raw: "",
          enforce_ministry_seat_quota: Boolean(ov.profile!.enforce_ministry_seat_quota),
          notes: ov.profile!.notes || "",
        }));
      } else {
        setProfForm((prev) => ({
          ...prev,
          ministry_authority: ov.is_higher_ed ? "MOHESR_YEMEN" : "MOE_YEMEN",
        }));
      }

      const qr = await clientApiFetch<{
        quotas: QuotaRow[];
        specializations: Array<{ id: string; code: string; name_ar: string; name_en: string }>;
        programs_or_grades: Array<{ id: string; code: string; name_ar: string; name_en: string }>;
      }>("/api/v1/ministry-integration/quotas", { locale });
      setQuotas(qr.quotas || []);
      setSpecializations(qr.specializations || []);
      setGrades(qr.programs_or_grades || []);

      try {
        const cr = await clientApiFetch<{ clients: ApiClientRow[] }>("/api/v1/ministry-integration/api-clients", { locale });
        setApiClients(cr.clients || []);
      } catch {
        setApiClients([]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load ministry integration hub.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const flash = (msg: string) => {
    setBanner(msg);
    setTimeout(() => setBanner(null), 5000);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const gov = governorates.find((g) => g.code === profForm.governorate_code);
    try {
      const res = await clientApiFetch<{ profile: MinistryProfile }>("/api/v1/ministry-integration/profile", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          ...profForm,
          license_issue_date: profForm.license_issue_date || null,
          license_expiry_date: profForm.license_expiry_date || null,
          governorate_name_ar: gov?.name_ar || null,
          governorate_name_en: gov?.name_en || null,
          api_base_url: profForm.api_base_url || null,
          api_credentials_raw: profForm.api_credentials_raw || null,
          hmac_secret_raw: profForm.hmac_secret_raw || null,
        }),
      });
      setProfile(res.profile);
      setProfForm((p) => ({ ...p, api_credentials_raw: "", hmac_secret_raw: "" }));
      flash(isAr ? "تم حفظ الملف الوزاري والترخيص بنجاح." : "Ministry profile saved successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile.");
    }
  };

  const handleCreateQuota = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await clientApiFetch("/api/v1/ministry-integration/quotas", {
        method: "POST",
        locale,
        body: JSON.stringify({
          specialization_id: quotaForm.specialization_id || null,
          program_grade_id: quotaForm.program_grade_id || null,
          ministry_program_code: quotaForm.ministry_program_code,
          approved_seat_capacity: Number(quotaForm.approved_seat_capacity),
          ministry_scholarship_seats: Number(quotaForm.ministry_scholarship_seats),
          min_high_school_average: Number(quotaForm.min_high_school_average),
          caqay_accreditation_ref: quotaForm.caqay_accreditation_ref || null,
          caqay_nars_mapped: quotaForm.caqay_nars_mapped,
        }),
      });
      flash(isAr ? "تم حفظ الطاقة الاستيعابية المعتمدة." : "Approved seat quota saved.");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create quota.");
    }
  };

  const handleValidateOasFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await fetch("/api/v1/ministry-integration/oas/validate-file", {
        method: "POST",
        body: fd,
        credentials: "include",
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Validation failed");
      setOasResult(json);
      flash(isAr ? "تم فحص كشف التنسيق الموحد بنجاح." : "OAS nomination file validated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "OAS validation failed.");
    }
  };

  const handleValidateOasJson = async () => {
    setError(null);
    try {
      const parsed = JSON.parse(oasJson);
      const rows = Array.isArray(parsed) ? parsed : parsed.rows;
      const res = await clientApiFetch<Record<string, unknown>>("/api/v1/ministry-integration/oas/validate", {
        method: "POST",
        locale,
        body: JSON.stringify({ rows }),
      });
      setOasResult(res);
      flash(isAr ? "تم التحقق المبدئي من بيانات OAS." : "OAS JSON dry-run validated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid OAS JSON payload.");
    }
  };

  const handleImportOasBatch = async (batchId: string) => {
    setError(null);
    try {
      const res = await clientApiFetch<{ imported_count: number; skipped_count: number }>(
        `/api/v1/ministry-integration/oas/import/${batchId}`,
        { method: "POST", locale }
      );
      flash(
        isAr
          ? `تم استيراد ${res.imported_count} طالب (تخطي ${res.skipped_count}).`
          : `Imported ${res.imported_count} students (skipped ${res.skipped_count}).`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "OAS import failed.");
    }
  };

  const handleLoadGraduationPreview = async () => {
    setError(null);
    try {
      const res = await clientApiFetch<{
        eligible_count: number;
        blocked_count: number;
        eligible: Array<Record<string, unknown>>;
        blocked: Array<Record<string, unknown>>;
      }>("/api/v1/ministry-integration/graduation-roster/preview", { locale });
      setGradPreview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load graduation preview.");
    }
  };

  const handleCompileGraduationRoster = async () => {
    setError(null);
    try {
      const res = await clientApiFetch<{ batch_id: string; batch_code: string; eligible_count: number; blocked_count: number }>(
        "/api/v1/ministry-integration/graduation-roster/compile",
        { method: "POST", locale, body: JSON.stringify({}) }
      );
      setLastGradBatchId(res.batch_id);
      flash(
        isAr
          ? `تم تجميع كشف الخريجين ${res.batch_code} (${res.eligible_count} معتمد، ${res.blocked_count} محجوب).`
          : `Compiled graduation roster ${res.batch_code} (${res.eligible_count} cleared, ${res.blocked_count} blocked).`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compile graduation roster.");
    }
  };

  const handleImportAttestations = async () => {
    setError(null);
    try {
      const parsed = JSON.parse(attestJson);
      const entries = Array.isArray(parsed) ? parsed : parsed.entries;
      const res = await clientApiFetch<{ updated_count: number }>(
        "/api/v1/ministry-integration/graduation-roster/attestations/import",
        { method: "POST", locale, body: JSON.stringify({ batch_id: lastGradBatchId, entries }) }
      );
      flash(isAr ? `تم تسجيل أرقام التصديق الوزاري لعدد ${res.updated_count} خريج.` : `Recorded attestation numbers for ${res.updated_count} graduates.`);
      setAttestJson("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import attestation numbers.");
    }
  };

  const handleLoadExamCandidates = useCallback(async () => {
    try {
      const res = await clientApiFetch<{ candidates: Array<Record<string, unknown>> }>(
        `/api/v1/ministry-integration/moe/exam-candidates?grade_level=${examGradeLevel}`,
        { locale }
      );
      setExamCandidates(res.candidates || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load exam candidates.");
    }
  }, [examGradeLevel, locale]);

  const handleLockAndCompileExams = async () => {
    setError(null);
    try {
      const res = await clientApiFetch<{ batch_id: string; batch_code: string; total_candidates: number }>(
        "/api/v1/ministry-integration/moe/exam-candidates/lock-and-compile",
        {
          method: "POST",
          locale,
          body: JSON.stringify({ grade_level: examGradeLevel, lock_scores: true, score_updates: [] }),
        }
      );
      setLastExamBatchId(res.batch_id);
      flash(
        isAr
          ? `تم قفل وتصدير كشف مرشحي ${examGradeLevel} (${res.batch_code}).`
          : `Locked & compiled ${examGradeLevel} candidate roster (${res.batch_code}).`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to lock exam candidates.");
    }
  };

  const handleImportSeatNumbers = async () => {
    setError(null);
    try {
      const parsed = JSON.parse(seatImportJson);
      const entries = Array.isArray(parsed) ? parsed : parsed.entries;
      const res = await clientApiFetch<{ updated_count: number }>(
        "/api/v1/ministry-integration/moe/seat-numbers/import",
        { method: "POST", locale, body: JSON.stringify({ batch_id: lastExamBatchId, entries }) }
      );
      flash(isAr ? `تم استيراد أرقام الجلوس لعدد ${res.updated_count} طالب.` : `Imported seat numbers for ${res.updated_count} students.`);
      setSeatImportJson("");
      await handleLoadExamCandidates();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import seat numbers.");
    }
  };

  const handleLoadCensus = useCallback(async () => {
    try {
      const res = await clientApiFetch<{ census: Record<string, unknown> }>(
        "/api/v1/ministry-integration/moe/annual-census",
        { locale }
      );
      setCensus(res.census);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load annual census.");
    }
  }, [locale]);

  const handleCreateApiClient = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await clientApiFetch<{ api_key: string; hmac_secret: string }>(
        "/api/v1/ministry-integration/api-clients",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            client_name: newClientForm.client_name,
            authority_code: newClientForm.authority_code,
            allowed_scopes: newClientForm.scopes,
            ip_allowlist: [],
          }),
        }
      );
      setIssuedSecretModal({ api_key: res.api_key, hmac_secret: res.hmac_secret });
      setNewClientForm((p) => ({ ...p, client_name: "" }));
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create API client.");
    }
  };

  const handleRevokeClient = async (id: string) => {
    try {
      await clientApiFetch(`/api/v1/ministry-integration/api-clients/${id}`, {
        method: "DELETE",
        locale,
      });
      flash(isAr ? "تم إلغاء تفعيل مفتاح الربط." : "API client revoked.");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke client.");
    }
  };

  useEffect(() => {
    if (activeTab === "graduation") void handleLoadGraduationPreview();
    if (activeTab === "moe_exams") void handleLoadExamCandidates();
    if (activeTab === "moe_census") void handleLoadCensus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab]);

  const tabs: Array<{ id: HubTab; ar: string; en: string }> = isHigherEd
    ? [
        { id: "profile", ar: "الملف الوزاري والترخيص", en: "Regulatory Profile & License" },
        { id: "quotas", ar: "الطاقة الاستيعابية والمنح", en: "Seat Quotas & Scholarships" },
        { id: "oas", ar: "التنسيق الموحد OAS", en: "OAS Admission Intake" },
        { id: "graduation", ar: "كشوفات الخريجين والتصديق", en: "Graduation Attestation" },
        { id: "caqay", ar: "حقيبة الاعتماد CAQAY", en: "CAQAY Readiness Pack" },
        { id: "gateway", ar: "مفاتيح الربط والدفعات", en: "API Gateway & Batches" },
      ]
    : [
        { id: "profile", ar: "الرقم الإحصائي ومكتب التربية", en: "Statistical Code & Directorate" },
        { id: "moe_exams", ar: "مرشحو التاسع/الثانوية وأرقام الجلوس", en: "G9/G12 Candidates & Seat No." },
        { id: "moe_census", ar: "الإحصاء التربوي السنوي", en: "Annual Statistical Census" },
        { id: "gateway", ar: "مفاتيح الربط والدفعات", en: "API Gateway & Batches" },
      ];

  return (
    <div className="space-y-5">
      {/* Header Banner */}
      <div className="rounded-2xl border border-indigo-200 bg-gradient-to-r from-indigo-950 via-blue-900 to-slate-900 p-5 text-white shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-wider text-indigo-200">
              {isHigherEd
                ? isAr
                  ? "الجمهورية اليمنية — بوابة الربط الوزاري والاعتماد الأكاديمي"
                  : "Yemen MoHESR / YCIT-HE OAS & CAQAY Accreditation Hub"
                : isAr
                ? "الجمهورية اليمنية — بوابة وزارة التربية والتعليم ومكتب التربية"
                : "Yemen Ministry of Education (MoE) & Directorate Hub"}
            </div>
            <h2 className="mt-1 text-xl font-extrabold">
              {isHigherEd
                ? isAr
                  ? "وزارة التعليم العالي والبحث العلمي (YCIT-HE / OAS) ومجلس الاعتماد (CAQAY)"
                  : "Ministry of Higher Education (OAS) & CAQAY Hub"
                : isAr
                ? "وزارة التربية والتعليم ومكتب التربية بالمحافظة/المديرية"
                : "Ministry of Education Integration Hub"}
            </h2>
          </div>
          {profile && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full bg-white/15 px-3 py-1 font-bold">
                {profile.ministry_authority}
              </span>
              <span className="rounded-full bg-emerald-500/25 px-3 py-1 font-bold text-emerald-100">
                {profile.accreditation_status}
              </span>
              {profile.license_days_remaining !== null && (
                <span
                  className={`rounded-full px-3 py-1 font-bold ${
                    profile.license_days_remaining <= 90
                      ? "bg-amber-500/30 text-amber-100"
                      : "bg-sky-500/25 text-sky-100"
                  }`}
                >
                  {isAr
                    ? `الترخيص: ${profile.license_days_remaining} يوم متبقٍ`
                    : `License: ${profile.license_days_remaining}d left`}
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {banner && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {banner}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
              activeTab === t.id
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
            }`}
          >
            {isAr ? t.ar : t.en}
          </button>
        ))}
      </div>

      {loading && (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل بيانات الربط الوزاري..." : "Loading ministry integration data..."}
        </div>
      )}

      {/* 1. Profile Tab */}
      {!loading && activeTab === "profile" && (
        <form onSubmit={handleSaveProfile} className="grid grid-cols-1 gap-4 rounded-2xl border border-slate-200 bg-white p-5 md:grid-cols-2 dark:border-white/10 dark:bg-slate-900">
          <div>
            <label htmlFor="min-authority" className="mb-1 block text-xs font-bold">
              {isAr ? "الجهة الوزارية الإشرافية" : "Ministry Authority"}
            </label>
            <select
              id="min-authority"
              value={profForm.ministry_authority}
              onChange={(e) => setProfForm((p) => ({ ...p, ministry_authority: e.target.value as MinistryProfile["ministry_authority"] }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="MOHESR_YEMEN">MOHESR_YEMEN — وزارة التعليم العالي والبحث العلمي</option>
              <option value="MOE_YEMEN">MOE_YEMEN — وزارة التربية والتعليم</option>
              <option value="TEVT_YEMEN">TEVT_YEMEN — التعليم الفني والتدريب المهني</option>
              <option value="DUAL">DUAL — مزدوج</option>
            </select>
          </div>
          <div>
            <label htmlFor="min-stat-code" className="mb-1 block text-xs font-bold">
              {isAr ? "الرقم الإحصائي الوزاري" : "Statistical Institution Code"}
            </label>
            <input
              id="min-stat-code"
              type="text"
              value={profForm.statistical_institution_code}
              onChange={(e) => setProfForm((p) => ({ ...p, statistical_institution_code: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-lic-no" className="mb-1 block text-xs font-bold">
              {isAr ? "رقم الترخيص الوزاري" : "License Number"}
            </label>
            <input
              id="min-lic-no"
              type="text"
              value={profForm.license_number}
              onChange={(e) => setProfForm((p) => ({ ...p, license_number: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-lic-exp" className="mb-1 block text-xs font-bold">
              {isAr ? "تاريخ انتهاء الترخيص" : "License Expiry Date"}
            </label>
            <input
              id="min-lic-exp"
              type="date"
              value={profForm.license_expiry_date}
              onChange={(e) => setProfForm((p) => ({ ...p, license_expiry_date: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-gov" className="mb-1 block text-xs font-bold">
              {isAr ? "المحافظة" : "Governorate"}
            </label>
            <select
              id="min-gov"
              value={profForm.governorate_code}
              onChange={(e) => setProfForm((p) => ({ ...p, governorate_code: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              {governorates.map((g) => (
                <option key={g.code} value={g.code}>
                  {isAr ? g.name_ar : g.name_en}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="min-dir-ar" className="mb-1 block text-xs font-bold">
              {isAr ? "المديرية التعليمية" : "Directorate (Arabic)"}
            </label>
            <input
              id="min-dir-ar"
              type="text"
              value={profForm.directorate_name_ar}
              onChange={(e) => setProfForm((p) => ({ ...p, directorate_name_ar: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-accred" className="mb-1 block text-xs font-bold">
              {isAr ? "حالة الاعتماد" : "Accreditation Status"}
            </label>
            <select
              id="min-accred"
              value={profForm.accreditation_status}
              onChange={(e) => setProfForm((p) => ({ ...p, accreditation_status: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="LICENSED">LICENSED</option>
              <option value="PROVISIONAL">PROVISIONAL</option>
              <option value="CAQAY_INSTITUTIONAL_ACCREDITED">CAQAY_INSTITUTIONAL_ACCREDITED</option>
              <option value="RENEWAL_PENDING">RENEWAL_PENDING</option>
            </select>
          </div>
          <div>
            <label htmlFor="min-transport" className="mb-1 block text-xs font-bold">
              {isAr ? "نمط التبادل الوزاري" : "Sync Transport Mode"}
            </label>
            <select
              id="min-transport"
              value={profForm.sync_transport_mode}
              onChange={(e) => setProfForm((p) => ({ ...p, sync_transport_mode: e.target.value as MinistryProfile["sync_transport_mode"] }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="OFFICIAL_BATCH">OFFICIAL_BATCH (Excel / PDF / JSON)</option>
              <option value="DIRECT_API">DIRECT_API (HTTPS + HMAC)</option>
              <option value="HYBRID">HYBRID</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <label htmlFor="min-api-url" className="mb-1 block text-xs font-bold">
              {isAr ? "رابط API الوزاري (HTTPS فقط - محمي ضد SSRF)" : "Outbound Ministry API Base URL (HTTPS only)"}
            </label>
            <input
              id="min-api-url"
              type="url"
              dir="ltr"
              placeholder="https://api.oasyemen.net/v1"
              value={profForm.api_base_url}
              onChange={(e) => setProfForm((p) => ({ ...p, api_base_url: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-api-creds" className="mb-1 block text-xs font-bold">
              {isAr ? "بيانات اعتماد API (مشفّرة)" : "API Credentials (encrypted at rest)"}
            </label>
            <input
              id="min-api-creds"
              type="password"
              placeholder={profile?.has_api_credentials ? (profile.api_credentials_masked || "••••••••") : ""}
              value={profForm.api_credentials_raw}
              onChange={(e) => setProfForm((p) => ({ ...p, api_credentials_raw: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="min-hmac-secret" className="mb-1 block text-xs font-bold">
              {isAr ? "مفتاح التوقيع HMAC (مشفّر)" : "Outbound HMAC Secret (encrypted at rest)"}
            </label>
            <input
              id="min-hmac-secret"
              type="password"
              placeholder={profile?.has_hmac_secret ? (profile.hmac_secret_masked || "••••••••") : ""}
              value={profForm.hmac_secret_raw}
              onChange={(e) => setProfForm((p) => ({ ...p, hmac_secret_raw: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div className="flex items-center gap-2 md:col-span-2">
            <input
              id="min-enforce-quota"
              type="checkbox"
              checked={profForm.enforce_ministry_seat_quota}
              onChange={(e) => setProfForm((p) => ({ ...p, enforce_ministry_seat_quota: e.target.checked }))}
            />
            <label htmlFor="min-enforce-quota" className="text-xs font-semibold">
              {isAr
                ? "إلزام النظام بعدم تجاوز الطاقة الاستيعابية المعتمدة من الوزارة عند القبول"
                : "Strictly enforce approved Ministry seat quotas on admission"}
            </label>
          </div>
          <div className="md:col-span-2">
            <button type="submit" className="rounded-xl bg-indigo-600 px-5 py-2 text-xs font-bold text-white hover:bg-indigo-700">
              {isAr ? "حفظ الملف الوزاري" : "Save Ministry Profile"}
            </button>
          </div>
        </form>
      )}

      {/* 2. Quotas Tab (Higher Ed) */}
      {!loading && activeTab === "quotas" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {quotas.map((q) => (
              <div key={q.id} className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-extrabold text-indigo-700">{q.ministry_program_code}</div>
                    <div className="text-sm font-bold">{isAr ? q.program_name_ar : q.program_name_en}</div>
                  </div>
                  {q.caqay_nars_mapped && (
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">NARS</span>
                  )}
                </div>
                <div className="mt-3">
                  <div className="mb-1 flex justify-between text-[11px] font-semibold">
                    <span>{isAr ? `المسجلون: ${q.enrolled_count} / ${q.approved_seat_capacity}` : `Enrolled: ${q.enrolled_count} / ${q.approved_seat_capacity}`}</span>
                    <span>{isAr ? `متبقٍ: ${q.remaining_seats}` : `Left: ${q.remaining_seats}`}</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full ${q.remaining_seats === 0 ? "bg-rose-600" : "bg-indigo-600"}`}
                      style={{ width: `${Math.min(100, q.utilization_pct)}%` }}
                    />
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                  <span>{isAr ? `منح الوزارة: ${q.scholarship_used}/${q.ministry_scholarship_seats}` : `Scholarships: ${q.scholarship_used}/${q.ministry_scholarship_seats}`}</span>
                  <span>•</span>
                  <span>{isAr ? `الحد الأدنى: ${q.min_high_school_average}%` : `Min GPA: ${q.min_high_school_average}%`}</span>
                </div>
              </div>
            ))}
          </div>

          <form onSubmit={handleCreateQuota} className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-5 md:grid-cols-4 dark:border-white/10 dark:bg-slate-900">
            <h3 className="text-sm font-extrabold md:col-span-4">
              {isAr ? "+ إضافة طاقة استيعابية معتمدة لتخصص" : "+ Add Approved Ministry Program Quota"}
            </h3>
            <div>
              <label htmlFor="q-spec" className="mb-1 block text-xs font-bold">{isAr ? "التخصص الجامعي" : "Specialization"}</label>
              <select
                id="q-spec"
                value={quotaForm.specialization_id}
                onChange={(e) => setQuotaForm((p) => ({ ...p, specialization_id: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— اختر تخصص —" : "— Select —"}</option>
                {specializations.map((s) => (
                  <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en} ({s.code})</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="q-grade" className="mb-1 block text-xs font-bold">{isAr ? "أو البرنامج / الصف" : "Or Program/Grade"}</label>
              <select
                id="q-grade"
                value={quotaForm.program_grade_id}
                onChange={(e) => setQuotaForm((p) => ({ ...p, program_grade_id: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— اختر برنامج —" : "— Select —"}</option>
                {grades.map((g) => (
                  <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en} ({g.code})</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="q-code" className="mb-1 block text-xs font-bold">{isAr ? "رمز التخصص الوزاري (OAS)" : "Ministry Program Code"}</label>
              <input
                id="q-code"
                required
                type="text"
                value={quotaForm.ministry_program_code}
                onChange={(e) => setQuotaForm((p) => ({ ...p, ministry_program_code: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="q-cap" className="mb-1 block text-xs font-bold">{isAr ? "الطاقة الاستيعابية" : "Approved Seats"}</label>
              <input
                id="q-cap"
                type="number"
                min={0}
                value={quotaForm.approved_seat_capacity}
                onChange={(e) => setQuotaForm((p) => ({ ...p, approved_seat_capacity: Number(e.target.value) }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="q-schol" className="mb-1 block text-xs font-bold">{isAr ? "مقاعد منح الوزارة" : "Scholarship Seats"}</label>
              <input
                id="q-schol"
                type="number"
                min={0}
                value={quotaForm.ministry_scholarship_seats}
                onChange={(e) => setQuotaForm((p) => ({ ...p, ministry_scholarship_seats: Number(e.target.value) }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="q-avg" className="mb-1 block text-xs font-bold">{isAr ? "الحد الأدنى للمعدل %" : "Min Secondary Avg %"}</label>
              <input
                id="q-avg"
                type="number"
                step="0.5"
                min={0}
                max={100}
                value={quotaForm.min_high_school_average}
                onChange={(e) => setQuotaForm((p) => ({ ...p, min_high_school_average: Number(e.target.value) }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="q-caqay" className="mb-1 block text-xs font-bold">{isAr ? "مرجع CAQAY" : "CAQAY Ref"}</label>
              <input
                id="q-caqay"
                type="text"
                value={quotaForm.caqay_accreditation_ref}
                onChange={(e) => setQuotaForm((p) => ({ ...p, caqay_accreditation_ref: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div className="flex items-end gap-2">
              <label htmlFor="q-nars" className="flex items-center gap-1.5 text-xs font-semibold">
                <input
                  id="q-nars"
                  type="checkbox"
                  checked={quotaForm.caqay_nars_mapped}
                  onChange={(e) => setQuotaForm((p) => ({ ...p, caqay_nars_mapped: e.target.checked }))}
                />
                NARS
              </label>
              <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
                {isAr ? "إضافة" : "Save Quota"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* 3. OAS Intake Tab */}
      {!loading && activeTab === "oas" && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <h3 className="text-sm font-extrabold">
            {isAr ? "معالج استيراد مرشحي بوابة التنسيق الموحد (oasyemen)" : "OAS Unified Admission Intake Wizard"}
          </h3>
          <div>
            <label htmlFor="oas-file" className="mb-1 block text-xs font-bold">
              {isAr ? "رفع كشف التنسيق (.xlsx أو .csv)" : "Upload OAS Nomination Sheet (.xlsx / .csv)"}
            </label>
            <input id="oas-file" type="file" accept=".xlsx,.csv" onChange={handleValidateOasFile} className="text-xs" />
          </div>
          <div>
            <label htmlFor="oas-json" className="mb-1 block text-xs font-bold">
              {isAr ? "أو لصق بيانات JSON للتحقق المبدئي" : "Or paste OAS JSON array for dry-run"}
            </label>
            <textarea
              id="oas-json"
              rows={4}
              dir="ltr"
              value={oasJson}
              onChange={(e) => setOasJson(e.target.value)}
              className="w-full rounded-lg border border-slate-300 p-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <button type="button" onClick={handleValidateOasJson} className="mt-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
              {isAr ? "فحص مبدئي (Dry-Run)" : "Validate Dry-Run"}
            </button>
          </div>
          {oasResult && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs dark:border-white/10 dark:bg-slate-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <strong>{String(oasResult.batch_code)}</strong> — {isAr ? "صالح" : "Valid"}: {String(oasResult.valid_records)} | {isAr ? "أخطاء" : "Errors"}: {String(oasResult.error_records)}
                </div>
                {Number(oasResult.valid_records || 0) > 0 && (
                  <button
                    type="button"
                    onClick={() => handleImportOasBatch(String(oasResult.batch_id))}
                    className="rounded-lg bg-emerald-600 px-4 py-1.5 font-bold text-white"
                  >
                    {isAr ? "اعتماد واستيراد الطلاب الصالحين" : "Import Valid Nominees"}
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 4. Graduation Attestation Tab */}
      {!loading && activeTab === "graduation" && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold">
              {isAr ? "كشوفات الخريجين للتصديق الوزاري (مقيدة بإخلاء الطرف P12)" : "Sealed Graduation Attestation Roster (P12 Clearance Gate)"}
            </h3>
            <div className="flex gap-2">
              <button type="button" onClick={handleCompileGraduationRoster} className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
                {isAr ? "تجميع الكشف الرسمي" : "Compile Official Roster"}
              </button>
              {lastGradBatchId && (
                <>
                  <a href={`/api/v1/ministry-integration/graduation-roster/${lastGradBatchId}/export.pdf?locale=${locale}`} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-bold text-white">PDF</a>
                  <a href={`/api/v1/ministry-integration/graduation-roster/${lastGradBatchId}/export.xlsx?locale=${locale}`} className="rounded-lg bg-emerald-700 px-3 py-2 text-xs font-bold text-white">XLSX</a>
                </>
              )}
            </div>
          </div>
          {gradPreview && (
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                <div className="font-bold text-emerald-900">{isAr ? "المستوفون لإخلاء الطرف P12" : "P12 Cleared Graduates"}</div>
                <div className="mt-1 text-2xl font-extrabold text-emerald-700">{gradPreview.eligible_count}</div>
              </div>
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                <div className="font-bold text-amber-900">{isAr ? "محجوبون (إخلاء غير مكتمل)" : "Blocked (Incomplete P12)"}</div>
                <div className="mt-1 text-2xl font-extrabold text-amber-700">{gradPreview.blocked_count}</div>
              </div>
            </div>
          )}
          <div>
            <label htmlFor="attest-json" className="mb-1 block text-xs font-bold">
              {isAr ? "استيراد أرقام التصديق الوزاري العائدة من الوزارة (JSON)" : "Import Returned Ministry Attestation Numbers (JSON)"}
            </label>
            <textarea id="attest-json" rows={3} dir="ltr" value={attestJson} onChange={(e) => setAttestJson(e.target.value)} className="w-full rounded-lg border border-slate-300 p-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950" />
            <button type="button" onClick={handleImportAttestations} className="mt-2 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white">
              {isAr ? "تسجيل أرقام التصديق" : "Record Attestations"}
            </button>
          </div>
        </div>
      )}

      {/* 5. CAQAY Tab */}
      {!loading && activeTab === "caqay" && caqay && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold">{isAr ? "مؤشرات الجاهزية لمجلس الاعتماد الأكاديمي (CAQAY)" : "CAQAY Accreditation Readiness Scorecard"}</h3>
            <div className="flex gap-2">
              <a href={`/api/v1/ministry-integration/caqay/evidence-pack.pdf?locale=${locale}`} className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white">
                {isAr ? "تصدير الحقيبة PDF" : "Evidence Pack PDF"}
              </a>
              <a href={`/api/v1/ministry-integration/caqay/evidence-pack.xlsx?locale=${locale}`} className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white">
                XLSX
              </a>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[11px] text-slate-500">{isAr ? "الجاهزية الكلية" : "Overall Readiness"}</div>
              <div className="text-2xl font-extrabold text-indigo-700">{String(caqay.overall_readiness_pct)}%</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[11px] text-slate-500">{isAr ? "نسبة الطلاب للتدريس" : "Student:Faculty Ratio"}</div>
              <div className="text-2xl font-extrabold">{String(caqay.student_to_faculty_ratio)}:1</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[11px] text-slate-500">{isAr ? "نسبة المقاعد الدراسية" : "Facility Seat Ratio"}</div>
              <div className="text-2xl font-extrabold">{String(caqay.facility_seat_ratio)}x</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[11px] text-slate-500">{isAr ? "تغطية NARS" : "NARS Coverage"}</div>
              <div className="text-2xl font-extrabold">{String(caqay.nars_completeness_pct)}%</div>
            </div>
          </div>
        </div>
      )}

      {/* 6. K-12 MoE Exams Tab */}
      {!loading && activeTab === "moe_exams" && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <label htmlFor="moe-gl" className="text-xs font-bold">{isAr ? "المرحلة الامتحانية:" : "Exam Level:"}</label>
              <select id="moe-gl" value={examGradeLevel} onChange={(e) => setExamGradeLevel(e.target.value as "GRADE_9" | "GRADE_12")} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs dark:bg-slate-950">
                <option value="GRADE_9">{isAr ? "التاسع أساسي (الشهادة الأساسية)" : "Grade 9 Basic Certificate"}</option>
                <option value="GRADE_12">{isAr ? "الثالث الثانوي (الثانوية العامة)" : "Grade 12 Secondary"}</option>
              </select>
              <button type="button" onClick={handleLoadExamCandidates} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-bold">{isAr ? "تحديث" : "Refresh"}</button>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={handleLockAndCompileExams} className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-bold text-white">
                {isAr ? "قفل أعمال السنة وتجميع الكشف" : "Lock Scores & Compile"}
              </button>
              {lastExamBatchId && (
                <>
                  <a href={`/api/v1/ministry-integration/moe/exam-candidates/${lastExamBatchId}/export.pdf?locale=${locale}`} className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white">PDF</a>
                  <a href={`/api/v1/ministry-integration/moe/exam-candidates/${lastExamBatchId}/export.xlsx?locale=${locale}`} className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white">XLSX</a>
                  <a href={`/api/v1/ministry-integration/moe/exam-candidates/${lastExamBatchId}/export.csv?locale=${locale}`} className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-bold text-white">CSV</a>
                </>
              )}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="p-2">{isAr ? "رقم القيد" : "Student No"}</th>
                  <th className="p-2">{isAr ? "الاسم الرباعي" : "4-Part Name"}</th>
                  <th className="p-2">{isAr ? "أعمال السنة" : "Continuous Score"}</th>
                  <th className="p-2">{isAr ? "رقم الجلوس الوزاري" : "MoE Seat No"}</th>
                  <th className="p-2">{isAr ? "الدرجة الوزارية" : "Final Score"}</th>
                </tr>
              </thead>
              <tbody>
                {examCandidates.map((c, idx) => (
                  <tr key={String(c.student_id || idx)} className="border-b border-slate-100">
                    <td className="p-2 font-mono">{String(c.admission_no || "—")}</td>
                    <td className="p-2 font-semibold">{String(c.full_name_ar || "—")}</td>
                    <td className="p-2">{c.continuous_assessment_score !== null && c.continuous_assessment_score !== undefined ? String(c.continuous_assessment_score) : "—"}</td>
                    <td className="p-2 font-bold text-indigo-700">{String(c.grade9_or_12_candidate_seat_no || "—")}</td>
                    <td className="p-2">{c.ministry_final_exam_score !== null && c.ministry_final_exam_score !== undefined ? String(c.ministry_final_exam_score) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div>
            <label htmlFor="seat-json" className="mb-1 block text-xs font-bold">
              {isAr ? "استيراد أرقام الجلوس والدرجات الوزارية (JSON)" : "Import MoE Seat Numbers & Scores (JSON)"}
            </label>
            <textarea id="seat-json" rows={3} dir="ltr" value={seatImportJson} onChange={(e) => setSeatImportJson(e.target.value)} className="w-full rounded-lg border border-slate-300 p-2 font-mono text-xs dark:bg-slate-950" />
            <button type="button" onClick={handleImportSeatNumbers} className="mt-2 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white">
              {isAr ? "استيراد أرقام الجلوس" : "Import Seat Numbers"}
            </button>
          </div>
        </div>
      )}

      {/* 7. K-12 Annual Census Tab */}
      {!loading && activeTab === "moe_census" && (
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold">{isAr ? "الإحصاء التربوي السنوي لوزارة التربية والتعليم" : "MoE Annual Educational Statistical Census"}</h3>
            <div className="flex gap-2">
              <a href={`/api/v1/ministry-integration/moe/annual-census/export.pdf?locale=${locale}`} className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white">PDF</a>
              <a href={`/api/v1/ministry-integration/moe/annual-census/export.xlsx?locale=${locale}`} className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-bold text-white">XLSX</a>
              {sector === "PUBLIC" && (
                <a href={`/api/v1/ministry-integration/moe/civil-service-attendance/export.xlsx?locale=${locale}`} className="rounded-lg bg-indigo-700 px-3 py-1.5 text-xs font-bold text-white">
                  {isAr ? "كشف دوام الخدمة المدنية XLSX" : "Civil Service XLSX"}
                </a>
              )}
            </div>
          </div>
          {census && (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4 text-xs">
              <div className="rounded-xl border border-slate-200 p-3">
                <div className="text-slate-500">{isAr ? "إجمالي الطلاب" : "Total Students"}</div>
                <div className="text-2xl font-extrabold">{String(census.total_students)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <div className="text-slate-500">{isAr ? "ذكور" : "Male"}</div>
                <div className="text-2xl font-extrabold">{String(census.total_male)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <div className="text-slate-500">{isAr ? "إناث" : "Female"}</div>
                <div className="text-2xl font-extrabold">{String(census.total_female)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <div className="text-slate-500">{isAr ? "الكتب المصروفة" : "Textbooks Issued"}</div>
                <div className="text-2xl font-extrabold">{String(census.textbooks_distributed)}</div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 8. Sovereign Gateway API Clients & Batches */}
      {!loading && activeTab === "gateway" && (
        <div className="space-y-4">
          <form onSubmit={handleCreateApiClient} className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-5 md:grid-cols-4 dark:border-white/10 dark:bg-slate-900">
            <h3 className="text-sm font-extrabold md:col-span-4">{isAr ? "إنشاء مفتاح ربط سيادي (HMAC-SHA256)" : "Create Scoped Ministry API Client"}</h3>
            <div>
              <label htmlFor="cli-name" className="mb-1 block text-xs font-bold">{isAr ? "اسم الجهة المستفيدة" : "Client Name"}</label>
              <input id="cli-name" required value={newClientForm.client_name} onChange={(e) => setNewClientForm((p) => ({ ...p, client_name: e.target.value }))} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:bg-slate-950" />
            </div>
            <div>
              <label htmlFor="cli-auth" className="mb-1 block text-xs font-bold">{isAr ? "الجهة" : "Authority"}</label>
              <select id="cli-auth" value={newClientForm.authority_code} onChange={(e) => setNewClientForm((p) => ({ ...p, authority_code: e.target.value }))} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:bg-slate-950">
                <option value="MOHESR_YEMEN">MOHESR_YEMEN</option>
                <option value="YCIT_HE_OAS">YCIT_HE_OAS</option>
                <option value="CAQAY">CAQAY</option>
                <option value="MOE_YEMEN">MOE_YEMEN</option>
                <option value="GOVERNORATE_OFFICE">GOVERNORATE_OFFICE</option>
              </select>
            </div>
            <div className="flex items-end md:col-span-2">
              <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
                {isAr ? "إصدار مفتاح API وسر HMAC" : "Issue API Key & HMAC Secret"}
              </button>
            </div>
          </form>

          {issuedSecretModal && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs">
              <div className="font-extrabold text-amber-900">
                {isAr ? "احفظ هذه المفاتيح الآن — لن تظهر مرة أخرى!" : "Save these credentials now — they will not be shown again!"}
              </div>
              <div className="mt-2 font-mono" dir="ltr">
                <div><strong>X-Ministry-Api-Key:</strong> {issuedSecretModal.api_key}</div>
                <div><strong>HMAC Secret:</strong> {issuedSecretModal.hmac_secret}</div>
              </div>
              <button type="button" onClick={() => setIssuedSecretModal(null)} className="mt-2 rounded bg-amber-900 px-3 py-1 font-bold text-white">
                {isAr ? "إغلاق" : "Dismiss"}
              </button>
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
            <h4 className="mb-3 text-xs font-extrabold">{isAr ? "المفاتيح الصادرة" : "Issued API Clients"}</h4>
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="p-2">{isAr ? "العميل" : "Client"}</th>
                  <th className="p-2">{isAr ? "البادئة" : "Key Prefix"}</th>
                  <th className="p-2">{isAr ? "الصلاحيات" : "Scopes"}</th>
                  <th className="p-2">{isAr ? "الحالة" : "Status"}</th>
                  <th className="p-2"></th>
                </tr>
              </thead>
              <tbody>
                {apiClients.map((c) => (
                  <tr key={c.id} className="border-b border-slate-100">
                    <td className="p-2 font-bold">{c.client_name} ({c.authority_code})</td>
                    <td className="p-2 font-mono">{c.api_key_prefix}…</td>
                    <td className="p-2">{c.allowed_scopes.join(", ")}</td>
                    <td className="p-2">{c.is_active ? "ACTIVE" : "REVOKED"}</td>
                    <td className="p-2">
                      {c.is_active && (
                        <button type="button" onClick={() => handleRevokeClient(c.id)} className="text-rose-600 font-bold hover:underline">
                          {isAr ? "إلغاء" : "Revoke"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
            <h4 className="mb-3 text-xs font-extrabold">{isAr ? "سجل دفعات التبادل الوزاري الأخيرة" : "Recent Ministry Sync Batches"}</h4>
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="p-2">{isAr ? "رمز الدفعة" : "Batch Code"}</th>
                  <th className="p-2">{isAr ? "النوع" : "Exchange Type"}</th>
                  <th className="p-2">{isAr ? "الاتجاه" : "Direction"}</th>
                  <th className="p-2">{isAr ? "السجلات" : "Valid / Total"}</th>
                  <th className="p-2">{isAr ? "الحالة" : "Status"}</th>
                </tr>
              </thead>
              <tbody>
                {batches.map((b) => (
                  <tr key={b.id} className="border-b border-slate-100">
                    <td className="p-2 font-mono">{b.batch_code}</td>
                    <td className="p-2">{b.exchange_type}</td>
                    <td className="p-2">{b.direction}</td>
                    <td className="p-2">{b.valid_records} / {b.total_records}</td>
                    <td className="p-2 font-bold">{b.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
