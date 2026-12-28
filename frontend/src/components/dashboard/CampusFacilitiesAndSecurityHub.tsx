"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { normalizeInstitutionType } from "@/lib/institutionTerms";
import {
  evaluateOfflineLease,
  executeOrQueueOfflineMutation,
  generateUuidV7,
  haltOfflineLease,
  OFFLINE_LEASE_EVENT,
  recordAuthenticatedOfflineLease,
  type OfflineLeaseEvaluation,
} from "@/lib/offlineOutbox";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

type HubTab = "gatekeeper" | "facilities" | "gates" | "passes" | "visitors";

interface FacilityBuilding {
  id: string;
  campus_id: string | null;
  org_unit_id: string | null;
  code: string;
  name_ar: string;
  name_en: string;
  floors_count: number;
  gender_policy: "COED" | "MALE_ONLY" | "FEMALE_ONLY";
  is_active: boolean;
  org_unit_code?: string | null;
  org_unit_name_ar?: string | null;
  org_unit_name_en?: string | null;
  rooms_count?: number;
  total_seating_capacity?: number;
  total_exam_capacity?: number;
}

interface FacilityRoom {
  id: string;
  building_id: string;
  org_unit_id: string | null;
  room_code: string;
  name_ar: string;
  name_en: string;
  room_type: string;
  floor_number: number;
  seating_capacity: number;
  exam_capacity: number;
  equipment_tags: string[];
  access_level: string;
  maintenance_status: "OPERATIONAL" | "MAINTENANCE" | "CLOSED";
  is_active: boolean;
  building_code?: string | null;
  building_name_ar?: string | null;
  building_name_en?: string | null;
  org_unit_name_ar?: string | null;
  org_unit_name_en?: string | null;
}

interface SecurityGate {
  id: string;
  campus_id: string | null;
  building_id: string | null;
  room_id: string | null;
  gate_code: string;
  name_ar: string;
  name_en: string;
  gate_type: string;
  direction_mode: "BIDIRECTIONAL" | "ENTRY_ONLY" | "EXIT_ONLY";
  enforce_financial_clearance: boolean;
  enforce_deprivation_check: boolean;
  enforce_guardian_pickup: boolean;
  enforce_early_exit_pass: boolean;
  school_day_end_local_time: string | null;
  device_serial: string | null;
  is_active: boolean;
  building_name_ar?: string | null;
  building_name_en?: string | null;
  room_code?: string | null;
  room_name_ar?: string | null;
  room_name_en?: string | null;
}

interface AccessPass {
  id: string;
  subject_type: "STUDENT" | "STAFF" | "VISITOR" | "VEHICLE" | "EARLY_EXIT";
  student_id: string | null;
  user_id: string | null;
  assigned_room_id: string | null;
  seat_number: string | null;
  pass_code: string;
  hmac_token_hint: string | null;
  vehicle_plate: string | null;
  valid_from: string | null;
  valid_until: string | null;
  status: "ACTIVE" | "SUSPENDED" | "EXPIRED" | "USED";
  reason_notes: string | null;
  admission_no?: string | null;
  student_name_ar?: string | null;
  student_name_en?: string | null;
  staff_name_ar?: string | null;
  staff_name_en?: string | null;
  assigned_room_code?: string | null;
  assigned_room_name_ar?: string | null;
  assigned_room_name_en?: string | null;
  signed_qr_token: string;
}

interface PickupEscort {
  id: string;
  student_id: string;
  full_name: string;
  relation_ar: string;
  phone: string;
  national_id_masked: string | null;
  qr_pass_code: string;
  is_active: boolean;
  student_name_ar?: string | null;
  student_name_en?: string | null;
  admission_no?: string | null;
  signed_qr_token: string;
}

interface GateLogRow {
  id: string;
  gate_id: string;
  direction: "ENTRY" | "EXIT";
  subject_type: string;
  scan_method: string;
  decision: string;
  denial_reason: string | null;
  client_event_uuid: string;
  scanned_at: string;
  gate_code?: string | null;
  gate_name_ar?: string | null;
  gate_name_en?: string | null;
  student_name_ar?: string | null;
  student_name_en?: string | null;
  staff_name_ar?: string | null;
  staff_name_en?: string | null;
  visitor_name?: string | null;
  escort_name?: string | null;
  escort_relation_ar?: string | null;
}

interface VisitorRow {
  id: string;
  full_name: string;
  phone: string;
  national_id: string | null;
  visitor_type: "PARENT" | "GUEST" | "CONTRACTOR" | "OFFICIAL";
  host_org_unit_id: string | null;
  purpose: string;
  vehicle_plate: string | null;
  qr_badge_code: string;
  checked_in_at: string | null;
  checked_out_at: string | null;
  status: "INSIDE" | "CHECKED_OUT" | "OVERSTAYED";
  host_unit_name_ar?: string | null;
  host_unit_name_en?: string | null;
  signed_qr_token: string;
}

interface SecurityIncident {
  id: string;
  gate_id: string | null;
  room_id: string | null;
  severity: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  category: string;
  title: string;
  description: string | null;
  status: "OPEN" | "INVESTIGATING" | "RESOLVED";
  resolved_at: string | null;
  created_at: string | null;
  gate_name_ar?: string | null;
  gate_name_en?: string | null;
  room_code?: string | null;
}

interface VerifyScanResponse {
  allowed: boolean;
  decision: string;
  reason_ar: string;
  reason_en: string;
  idempotent_replay?: boolean;
  queued_offline?: boolean;
  subject?: {
    name_ar?: string;
    name_en?: string;
    admission_no?: string;
    assigned_room_code?: string;
    seat_number?: string;
    pass_code?: string;
  };
  escort?: {
    full_name?: string;
    relation_ar?: string;
  } | null;
}

const ROOM_TYPE_META: Record<string, { ar: string; en: string }> = {
  LECTURE_HALL: { ar: "مدرج محاضرات", en: "Lecture Amphitheater" },
  CLASSROOM: { ar: "فصل دراسي", en: "Classroom" },
  SCIENCE_LAB: { ar: "معمل علوم", en: "Science Lab" },
  COMPUTER_LAB: { ar: "معمل حاسوب", en: "Computer Lab" },
  EXAM_HALL: { ar: "قاعة اختبارات", en: "Exam Hall" },
  LIBRARY: { ar: "مكتبة", en: "Library" },
  CONTROL_ROOM: { ar: "غرفة كنترول محظورة", en: "Restricted Control Room" },
  NURSERY_ROOM: { ar: "قاعة روضة وحضانة", en: "Nursery Room" },
  ADMIN_OFFICE: { ar: "مكتب إداري", en: "Admin Office" },
};

const GATE_TYPE_META: Record<string, { ar: string; en: string }> = {
  MAIN_PEDESTRIAN: { ar: "بوابة رئيسية للمشاة", en: "Main Pedestrian Gate" },
  VEHICLE_PARKING: { ar: "بوابة المركبات والمواقف", en: "Vehicle & Parking Gate" },
  COLLEGE_ENTRANCE: { ar: "مدخل كلية / مبنى", en: "College / Block Entrance" },
  EXAM_HALL_CHECKPOINT: { ar: "نقطة تفتيش قاعة اختبار", en: "Exam Hall Checkpoint" },
  DISMISSAL_PICKUP: { ar: "بوابة استلام وانصراف", en: "Safe Dismissal & Pickup Gate" },
  RESTRICTED_DOOR: { ar: "باب محظور (الكنترول/الكادر)", en: "Restricted Staff Door" },
};

const DECISION_LABELS: Record<string, { ar: string; en: string }> = {
  GRANTED: { ar: "مسموح بالعبور", en: "ACCESS GRANTED" },
  DENIED_SUSPENDED: { ar: "مرفوض — بطاقة موقوفة/منتهية", en: "DENIED — SUSPENDED / EXPIRED" },
  DENIED_FINANCIAL_HOLD: { ar: "مرفوض — إيقاف مالي (رسوم متأخرة)", en: "DENIED — FINANCIAL HOLD" },
  DENIED_DEPRIVED_DN: { ar: "مرفوض — محروم أكاديمياً (DN)", en: "DENIED — DEPRIVED (DN)" },
  DENIED_WRONG_EXAM_HALL: { ar: "مرفوض — قاعة اختبار خاطئة", en: "DENIED — WRONG EXAM HALL" },
  DENIED_NO_EARLY_EXIT_PASS: { ar: "مرفوض — لا يوجد تصريح خروج مبكر", en: "DENIED — NO EARLY-EXIT PASS" },
  DENIED_UNAUTHORIZED_ESCORT: { ar: "مرفوض — مستلم غير مفوّض", en: "DENIED — UNAUTHORIZED ESCORT" },
  DENIED_STAFF_ONLY: { ar: "مرفوض — للكادر المصرح فقط", en: "DENIED — STAFF RESTRICTED" },
  DENIED_INVALID_SIGNATURE: { ar: "مرفوض — توقيع QR مزوّر/غير صالح", en: "DENIED — INVALID SIGNATURE" },
};

export function CampusFacilitiesAndSecurityHub({ campusId }: { campusId?: string }) {
  const { locale, isAr, brand } = useLocale();
  const inst = normalizeInstitutionType(brand.institution_type);
  const isUni = inst === "COLLEGE_UNIVERSITY";
  const isInst = inst === "TRAINING_INSTITUTE";
  const isKg = inst === "KINDERGARTEN_NURSERY";
  const isK12 = !isUni && !isInst && !isKg;

  const showExamWorkflow = isUni || isInst;
  const showEarlyExitWorkflow = isK12 || isKg;
  const showGuardianPickupWorkflow = isKg || isK12;

  const [tab, setTab] = useState<HubTab>("gatekeeper");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // Overview KPIs
  const [kpis, setKpis] = useState({
    buildings_count: 0,
    rooms_count: 0,
    total_seating_capacity: 0,
    total_exam_capacity: 0,
    gates_count: 0,
    active_passes_count: 0,
    active_visitors_count: 0,
    currently_inside_students_staff: 0,
    currently_inside_total: 0,
    open_incidents_count: 0,
    today_granted_scans: 0,
    today_denied_scans: 0,
  });

  // Lookups & entities
  const [campuses, setCampuses] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string }>>([]);
  const [orgUnits, setOrgUnits] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string; unit_type: string }>>([]);
  const [students, setStudents] = useState<Array<{ id: string; admission_no: string; full_name_ar: string; full_name_en: string }>>([]);
  const [staffUsers, setStaffUsers] = useState<Array<{ id: string; username: string; full_name_ar: string; full_name_en: string }>>([]);

  const [buildings, setBuildings] = useState<FacilityBuilding[]>([]);
  const [rooms, setRooms] = useState<FacilityRoom[]>([]);
  const [gates, setGates] = useState<SecurityGate[]>([]);
  const [passes, setPasses] = useState<AccessPass[]>([]);
  const [escorts, setEscorts] = useState<PickupEscort[]>([]);
  const [logs, setLogs] = useState<GateLogRow[]>([]);
  const [visitors, setVisitors] = useState<VisitorRow[]>([]);
  const [incidents, setIncidents] = useState<SecurityIncident[]>([]);

  // Offline Lease & Manifest Cache State
  const [leaseEval, setLeaseEval] = useState<OfflineLeaseEvaluation>(() =>
    evaluateOfflineLease(brand.slug),
  );
  const [manifestSyncedAt, setManifestSyncedAt] = useState<string | null>(null);
  const [manifestPassCount, setManifestPassCount] = useState<number>(0);

  // Tab 1: Live Gatekeeper Console State
  const [selectedGateId, setSelectedGateId] = useState<string>("");
  const [scanDirection, setScanDirection] = useState<"ENTRY" | "EXIT">("ENTRY");
  const [scanMethod, setScanMethod] = useState<"QR_BADGE" | "BIOMETRIC" | "PIN_OTP" | "MANUAL_GUARD">("QR_BADGE");
  const [scanToken, setScanToken] = useState("");
  const [escortQrInput, setEscortQrInput] = useState("");
  const [escortPinInput, setEscortPinInput] = useState("");
  const [scanning, setScanning] = useState(false);
  const [lastDecision, setLastDecision] = useState<VerifyScanResponse | null>(null);
  const scanInputRef = useRef<HTMLInputElement | null>(null);

  // Tab 2: Facilities filters & modals (with usePersistedFormDraft)
  const [roomBuildingFilter, setRoomBuildingFilter] = useState("");
  const [roomTypeFilter, setRoomTypeFilter] = useState("");
  const [roomSearch, setRoomSearch] = useState("");
  const [bldModalOpen, setBldModalOpen] = useState(false);
  const [editingBld, setEditingBld] = useState<FacilityBuilding | null>(null);
  const initialBldForm = useMemo(
    () => ({
      code: "",
      name_ar: "",
      name_en: "",
      campus_id: campusId || "",
      org_unit_id: "",
      floors_count: 2,
      gender_policy: "COED" as "COED" | "MALE_ONLY" | "FEMALE_ONLY",
    }),
    [campusId],
  );
  const bldDraft = usePersistedFormDraft("p10_facility_building", initialBldForm, {
    enabled: true,
    tenantSlug: brand.slug,
  });

  const [roomModalOpen, setRoomModalOpen] = useState(false);
  const [editingRoom, setEditingRoom] = useState<FacilityRoom | null>(null);
  const initialRoomForm = useMemo(
    () => ({
      building_id: "",
      org_unit_id: "",
      room_code: "",
      name_ar: "",
      name_en: "",
      room_type: isUni ? "LECTURE_HALL" : isKg ? "NURSERY_ROOM" : isInst ? "COMPUTER_LAB" : "CLASSROOM",
      floor_number: 1,
      seating_capacity: isUni ? 80 : 30,
      exam_capacity: isUni ? 40 : 15,
      equipment_csv: "projector, ac",
      access_level: "ENROLLED_ONLY",
      maintenance_status: "OPERATIONAL" as "OPERATIONAL" | "MAINTENANCE" | "CLOSED",
    }),
    [isUni, isKg, isInst],
  );
  const roomDraft = usePersistedFormDraft("p10_facility_room", initialRoomForm, {
    enabled: true,
    tenantSlug: brand.slug,
  });

  // Tab 3: Gates modal
  const [gateModalOpen, setGateModalOpen] = useState(false);
  const [editingGate, setEditingGate] = useState<SecurityGate | null>(null);
  const [gateForm, setGateForm] = useState({
    gate_code: "",
    name_ar: "",
    name_en: "",
    campus_id: campusId || "",
    building_id: "",
    room_id: "",
    gate_type: isUni ? "EXAM_HALL_CHECKPOINT" : isKg ? "DISMISSAL_PICKUP" : "MAIN_PEDESTRIAN",
    direction_mode: "BIDIRECTIONAL" as "BIDIRECTIONAL" | "ENTRY_ONLY" | "EXIT_ONLY",
    enforce_financial_clearance: isUni || isInst,
    enforce_deprivation_check: isUni,
    enforce_guardian_pickup: isKg,
    enforce_early_exit_pass: isK12,
    school_day_end_local_time: isK12 || isKg ? "13:30" : "",
    device_serial: "",
  });

  // Tab 4: Pass & Escort modals
  const [passModalOpen, setPassModalOpen] = useState(false);
  const [passForm, setPassForm] = useState({
    subject_type: "STUDENT" as "STUDENT" | "STAFF" | "VISITOR" | "VEHICLE" | "EARLY_EXIT",
    student_id: "",
    user_id: "",
    assigned_room_id: "",
    seat_number: "",
    vehicle_plate: "",
    valid_hours: 720,
    reason_notes: "",
  });
  const [escortModalOpen, setEscortModalOpen] = useState(false);
  const [escortForm, setEscortForm] = useState({
    student_id: "",
    full_name: "",
    relation_ar: "الأب",
    phone: "",
    national_id_masked: "",
    pickup_pin: "",
  });

  // Tab 5: Visitor & Incident modals
  const [visitorModalOpen, setVisitorModalOpen] = useState(false);
  const [visitorForm, setVisitorForm] = useState({
    full_name: "",
    phone: "",
    national_id: "",
    visitor_type: "GUEST" as "PARENT" | "GUEST" | "CONTRACTOR" | "OFFICIAL",
    host_org_unit_id: "",
    purpose: "",
    vehicle_plate: "",
    entry_gate_id: "",
  });
  const [incidentModalOpen, setIncidentModalOpen] = useState(false);
  const [incidentForm, setIncidentForm] = useState({
    gate_id: "",
    room_id: "",
    severity: "MEDIUM" as "LOW" | "MEDIUM" | "HIGH" | "CRITICAL",
    category: "UNAUTHORIZED_ACCESS",
    title: "",
    description: "",
  });

  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Sync offline lease listener
  useEffect(() => {
    const refreshLease = () => setLeaseEval(evaluateOfflineLease(brand.slug));
    refreshLease();
    const manifestKey = `eduerp_gate_manifest_meta:${(brand.slug || "default").toLowerCase()}`;
    try {
      const saved = window.localStorage.getItem(manifestKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        setManifestSyncedAt(parsed.generated_at || null);
        setManifestPassCount(Number(parsed.pass_count || 0));
      }
    } catch {
      // ignore
    }
    window.addEventListener(OFFLINE_LEASE_EVENT, refreshLease);
    return () => window.removeEventListener(OFFLINE_LEASE_EVENT, refreshLease);
  }, [brand.slug]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const q = campusId ? `?campus_id=${encodeURIComponent(campusId)}` : "";
      const [ov, lk, blds, rms, gts, pss, escs, lgs, vis, incs] = await Promise.all([
        clientApiFetch<{ kpis: typeof kpis }>(`/api/v1/facilities-security/overview${q}`, { locale }),
        clientApiFetch<{
          campuses: typeof campuses;
          org_units: typeof orgUnits;
          students: typeof students;
          staff_users: typeof staffUsers;
        }>("/api/v1/facilities-security/lookups", { locale }),
        clientApiFetch<FacilityBuilding[]>(`/api/v1/facilities-security/buildings${q}`, { locale }),
        clientApiFetch<FacilityRoom[]>("/api/v1/facilities-security/rooms", { locale }),
        clientApiFetch<SecurityGate[]>(`/api/v1/facilities-security/gates${q}`, { locale }),
        clientApiFetch<AccessPass[]>("/api/v1/facilities-security/passes", { locale }),
        clientApiFetch<PickupEscort[]>("/api/v1/facilities-security/pickup-escorts", { locale }),
        clientApiFetch<GateLogRow[]>("/api/v1/facilities-security/logs?limit=40", { locale }),
        clientApiFetch<VisitorRow[]>("/api/v1/facilities-security/visitors", { locale }),
        clientApiFetch<SecurityIncident[]>("/api/v1/facilities-security/incidents", { locale }),
      ]);
      if (ov?.kpis) setKpis(ov.kpis);
      if (lk) {
        setCampuses(lk.campuses || []);
        setOrgUnits(lk.org_units || []);
        setStudents(lk.students || []);
        setStaffUsers(lk.staff_users || []);
      }
      setBuildings(blds || []);
      setRooms(rms || []);
      setGates(gts || []);
      setPasses(pss || []);
      setEscorts(escs || []);
      setLogs(lgs || []);
      setVisitors(vis || []);
      setIncidents(incs || []);
      if (!selectedGateId && gts && gts.length > 0) {
        setSelectedGateId(gts[0].id);
      }
      recordAuthenticatedOfflineLease(brand.slug);
      setLeaseEval(evaluateOfflineLease(brand.slug));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : isAr ? "تعذر تحميل بيانات القاعات والأمن" : "Failed to load facilities & security data");
    } finally {
      setLoading(false);
    }
  }, [campusId, locale, brand.slug, isAr, selectedGateId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const selectedGate = useMemo(
    () => gates.find((g) => g.id === selectedGateId) || gates[0] || null,
    [gates, selectedGateId],
  );

  // Cache offline-clearance-manifest locally under Phase P9.1 14-day lease
  const handleSyncOfflineManifest = async () => {
    setError(null);
    const currentLease = evaluateOfflineLease(brand.slug);
    if (!currentLease.allowed && typeof navigator !== "undefined" && !navigator.onLine) {
      setError(isAr ? currentLease.message_ar : currentLease.message_en);
      return;
    }
    try {
      const manifest = await clientApiFetch<{
        generated_at: string;
        passes: Array<Record<string, unknown>>;
        gates: Array<Record<string, unknown>>;
      }>("/api/v1/facilities-security/offline-clearance-manifest", { locale });
      const slugKey = (brand.slug || "default").toLowerCase();
      window.localStorage.setItem(`eduerp_gate_manifest:${slugKey}`, JSON.stringify(manifest));
      window.localStorage.setItem(
        `eduerp_gate_manifest_meta:${slugKey}`,
        JSON.stringify({
          generated_at: manifest.generated_at,
          pass_count: (manifest.passes || []).length,
        }),
      );
      recordAuthenticatedOfflineLease(brand.slug);
      setLeaseEval(evaluateOfflineLease(brand.slug));
      setManifestSyncedAt(manifest.generated_at);
      setManifestPassCount((manifest.passes || []).length);
      setNotice(
        isAr
          ? `تم تحديث قائمة التحقق المحلية للبوابات (${(manifest.passes || []).length} بطاقة نشطة، صالحة ضمن رخصة 14 يوماً).`
          : `Offline gate clearance manifest cached (${(manifest.passes || []).length} active passes, compliant with 14-day lease).`,
      );
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to sync manifest";
      if (msg.includes("(401)")) {
        haltOfflineLease(brand.slug, "UNAUTHORIZED_401", msg);
        setLeaseEval(evaluateOfflineLease(brand.slug));
      } else if (msg.includes("(402)")) {
        haltOfflineLease(brand.slug, "PAYMENT_REQUIRED_402", msg);
        setLeaseEval(evaluateOfflineLease(brand.slug));
      }
      setError(msg);
    }
  };

  // Tab 1: Execute Gate Scan (online or IndexedDB offline outbox)
  const handleVerifyScan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedGate) {
      setError(isAr ? "يرجى اختيار البوابة أولاً." : "Please select a gate first.");
      return;
    }
    if (!scanToken.trim()) {
      setError(isAr ? "امسح رمز QR أو أدخل رقم التصريح." : "Scan QR code or enter pass code.");
      return;
    }
    setScanning(true);
    setError(null);
    setNotice(null);
    const eventUuid = generateUuidV7();
    const payload: Record<string, unknown> = {
      qr_token: scanToken.trim(),
      direction: scanDirection,
      scan_method: scanMethod,
      client_event_uuid: eventUuid,
    };
    if (escortQrInput.trim()) payload.escort_qr_token = escortQrInput.trim();
    if (escortPinInput.trim()) payload.escort_pin = escortPinInput.trim();

    try {
      const result = await executeOrQueueOfflineMutation<VerifyScanResponse>({
        tenantSlug: brand.slug,
        category: "mutation",
        label_ar: `مسح بوابة (${selectedGate.name_ar})`,
        label_en: `Gate scan (${selectedGate.name_en})`,
        endpoint: `/api/v1/facilities-security/gates/${selectedGate.id}/verify-scan`,
        method: "POST",
        payload,
        locale,
      });

      if (result.queued) {
        setLastDecision({
          allowed: true,
          decision: "QUEUED_OFFLINE",
          reason_ar: "تم حفظ المسح في الطابور المحلي (IndexedDB) وسيُرسل تلقائياً عند عودة الاتصال.",
          reason_en: "Scan queued locally in IndexedDB outbox and will sync idempotently upon reconnection.",
          queued_offline: true,
        });
        setScanToken("");
        setEscortQrInput("");
        setEscortPinInput("");
      } else {
        setLastDecision(result.data);
        setScanToken("");
        setEscortQrInput("");
        setEscortPinInput("");
        await loadAll();
      }
      scanInputRef.current?.focus();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : isAr ? "فشل التحقق من المسح" : "Scan verification failed");
    } finally {
      setScanning(false);
    }
  };

  // Tab 2: Save Building
  const handleSaveBuilding = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      const body = {
        code: bldDraft.values.code.trim(),
        name_ar: bldDraft.values.name_ar.trim(),
        name_en: bldDraft.values.name_en.trim(),
        campus_id: bldDraft.values.campus_id || null,
        org_unit_id: bldDraft.values.org_unit_id || null,
        floors_count: Number(bldDraft.values.floors_count || 1),
        gender_policy: bldDraft.values.gender_policy,
      };
      if (editingBld) {
        await clientApiFetch(`/api/v1/facilities-security/buildings/${editingBld.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
      } else {
        await clientApiFetch("/api/v1/facilities-security/buildings", {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        });
      }
      bldDraft.clearDraft();
      setBldModalOpen(false);
      setEditingBld(null);
      setNotice(isAr ? "تم حفظ بيانات المبنى بنجاح." : "Building saved successfully.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save building");
    } finally {
      setSaving(false);
    }
  };

  // Tab 2: Save Room
  const handleSaveRoom = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      const tags = roomDraft.values.equipment_csv
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const body = {
        building_id: roomDraft.values.building_id || buildings[0]?.id,
        org_unit_id: roomDraft.values.org_unit_id || null,
        room_code: roomDraft.values.room_code.trim(),
        name_ar: roomDraft.values.name_ar.trim(),
        name_en: roomDraft.values.name_en.trim(),
        room_type: roomDraft.values.room_type,
        floor_number: Number(roomDraft.values.floor_number || 0),
        seating_capacity: Number(roomDraft.values.seating_capacity || 0),
        exam_capacity: Number(roomDraft.values.exam_capacity || 0),
        equipment_tags: tags,
        access_level: roomDraft.values.access_level,
        maintenance_status: roomDraft.values.maintenance_status,
      };
      if (editingRoom) {
        await clientApiFetch(`/api/v1/facilities-security/rooms/${editingRoom.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
      } else {
        await clientApiFetch("/api/v1/facilities-security/rooms", {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        });
      }
      roomDraft.clearDraft();
      setRoomModalOpen(false);
      setEditingRoom(null);
      setNotice(isAr ? "تم حفظ بيانات القاعة/الفصل بنجاح." : "Room saved successfully.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save room");
    } finally {
      setSaving(false);
    }
  };

  // Tab 3: Save Gate & Live Rule Toggle
  const handleSaveGate = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      const body = {
        gate_code: gateForm.gate_code.trim(),
        name_ar: gateForm.name_ar.trim(),
        name_en: gateForm.name_en.trim(),
        campus_id: gateForm.campus_id || null,
        building_id: gateForm.building_id || null,
        room_id: gateForm.room_id || null,
        gate_type: gateForm.gate_type,
        direction_mode: gateForm.direction_mode,
        enforce_financial_clearance: gateForm.enforce_financial_clearance,
        enforce_deprivation_check: gateForm.enforce_deprivation_check,
        enforce_guardian_pickup: gateForm.enforce_guardian_pickup,
        enforce_early_exit_pass: gateForm.enforce_early_exit_pass,
        school_day_end_local_time: gateForm.school_day_end_local_time.trim() || null,
        device_serial: gateForm.device_serial.trim() || null,
      };
      if (editingGate) {
        await clientApiFetch(`/api/v1/facilities-security/gates/${editingGate.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
      } else {
        await clientApiFetch("/api/v1/facilities-security/gates", {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        });
      }
      setGateModalOpen(false);
      setEditingGate(null);
      setNotice(isAr ? "تم حفظ إعدادات البوابة بنجاح." : "Security gate saved.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save gate");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleGateRule = async (
    gate: SecurityGate,
    field:
      | "enforce_financial_clearance"
      | "enforce_deprivation_check"
      | "enforce_guardian_pickup"
      | "enforce_early_exit_pass",
  ) => {
    try {
      await clientApiFetch(`/api/v1/facilities-security/gates/${gate.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ [field]: !gate[field] }),
      });
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to toggle gate rule");
    }
  };

  // Tab 4: Issue Pass & Register Escort
  const handleCreatePass = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/facilities-security/passes", {
        method: "POST",
        locale,
        body: JSON.stringify({
          subject_type: passForm.subject_type,
          student_id: passForm.student_id || null,
          user_id: passForm.user_id || null,
          assigned_room_id: passForm.assigned_room_id || null,
          seat_number: passForm.seat_number.trim() || null,
          vehicle_plate: passForm.vehicle_plate.trim() || null,
          valid_hours: Number(passForm.valid_hours || 720),
          reason_notes: passForm.reason_notes.trim() || null,
        }),
      });
      setPassModalOpen(false);
      setNotice(isAr ? "تم إصدار البطاقة/التصريح الموقّع رقمياً بنجاح." : "Cryptographic smart pass issued.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to issue pass");
    } finally {
      setSaving(false);
    }
  };

  const handleRevokePass = async (passId: string) => {
    try {
      await clientApiFetch(`/api/v1/facilities-security/passes/${passId}/revoke`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم إيقاف البطاقة فوراً." : "Access pass suspended.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to revoke pass");
    }
  };

  const handleCreateEscort = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/facilities-security/pickup-escorts", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: escortForm.student_id,
          full_name: escortForm.full_name.trim(),
          relation_ar: escortForm.relation_ar.trim(),
          phone: escortForm.phone.trim(),
          national_id_masked: escortForm.national_id_masked.trim() || null,
          pickup_pin: escortForm.pickup_pin.trim(),
        }),
      });
      setEscortModalOpen(false);
      setEscortForm({
        student_id: "",
        full_name: "",
        relation_ar: "الأب",
        phone: "",
        national_id_masked: "",
        pickup_pin: "",
      });
      setNotice(isAr ? "تم اعتماد مفوض استلام الطفل وحفظ رمز PIN مشفراً." : "Authorized guardian escort added.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to add pickup escort");
    } finally {
      setSaving(false);
    }
  };

  // Tab 5: Visitor Check-in/out & Incidents
  const handleCheckInVisitor = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/facilities-security/visitors/check-in", {
        method: "POST",
        locale,
        body: JSON.stringify({
          full_name: visitorForm.full_name.trim(),
          phone: visitorForm.phone.trim(),
          national_id: visitorForm.national_id.trim() || null,
          visitor_type: visitorForm.visitor_type,
          host_org_unit_id: visitorForm.host_org_unit_id || null,
          purpose: visitorForm.purpose.trim(),
          vehicle_plate: visitorForm.vehicle_plate.trim() || null,
          entry_gate_id: visitorForm.entry_gate_id || selectedGate?.id || null,
        }),
      });
      setVisitorModalOpen(false);
      setVisitorForm({
        full_name: "",
        phone: "",
        national_id: "",
        visitor_type: "GUEST",
        host_org_unit_id: "",
        purpose: "",
        vehicle_plate: "",
        entry_gate_id: "",
      });
      setNotice(isAr ? "تم تسجيل دخول الزائر وإصدار تصريح QR مؤقت." : "Visitor checked in with signed QR badge.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to check in visitor");
    } finally {
      setSaving(false);
    }
  };

  const handleCheckOutVisitor = async (visitorId: string) => {
    try {
      await clientApiFetch(`/api/v1/facilities-security/visitors/${visitorId}/check-out`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم تسجيل خروج الزائر." : "Visitor checked out.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to check out visitor");
    }
  };

  const handleCreateIncident = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/facilities-security/incidents", {
        method: "POST",
        locale,
        body: JSON.stringify({
          gate_id: incidentForm.gate_id || null,
          room_id: incidentForm.room_id || null,
          severity: incidentForm.severity,
          category: incidentForm.category,
          title: incidentForm.title.trim(),
          description: incidentForm.description.trim() || null,
        }),
      });
      setIncidentModalOpen(false);
      setIncidentForm({
        gate_id: "",
        room_id: "",
        severity: "MEDIUM",
        category: "UNAUTHORIZED_ACCESS",
        title: "",
        description: "",
      });
      setNotice(isAr ? "تم تسجيل البلاغ الأمني." : "Security incident logged.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to log incident");
    } finally {
      setSaving(false);
    }
  };

  const handleUpdateIncidentStatus = async (id: string, nextStatus: "INVESTIGATING" | "RESOLVED") => {
    try {
      await clientApiFetch(`/api/v1/facilities-security/incidents/${id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update incident");
    }
  };

  const filteredRooms = useMemo(() => {
    const q = roomSearch.trim().toLowerCase();
    return rooms.filter((r) => {
      if (roomBuildingFilter && r.building_id !== roomBuildingFilter) return false;
      if (roomTypeFilter && r.room_type !== roomTypeFilter) return false;
      if (q) {
        const hay = `${r.room_code} ${r.name_ar} ${r.name_en} ${r.building_name_ar || ""} ${r.building_name_en || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rooms, roomBuildingFilter, roomTypeFilter, roomSearch]);

  const hubTitle = isUni
    ? isAr
      ? "القاعات والأمن الجامعي والبوابات"
      : "Lecture Halls, Exam Security & Campus Gates"
    : isKg
      ? isAr
        ? "قاعات الروضة وأمن استلام الأطفال"
        : "Nursery Rooms & Safe Child Pickup Security"
      : isInst
        ? isAr
          ? "قاعات التدريب والمعامل وأمن البوابات"
          : "Training Rooms, Labs & Gate Access"
        : isAr
          ? "الفصول والمعامل وأمن البوابات المدرسية"
          : "Classrooms, Labs & School Gate Security";

  const facilitiesTabLabel = isUni
    ? isAr
      ? "🏢 مباني الكليات والمدرجات والمعامل"
      : "🏢 Colleges, Amphitheaters & Labs"
    : isKg
      ? isAr
        ? "🏢 أجنحة وقاعات الروضة"
        : "🏢 Nursery Wings & Rooms"
      : isInst
        ? isAr
          ? "🏢 مباني وقاعات التدريب والمعامل"
          : "🏢 Training Wings & Tech Labs"
        : isAr
          ? "🏢 المباني والفصول والمعامل"
          : "🏢 School Blocks, Classrooms & Labs";

  const passesTabLabel = showGuardianPickupWorkflow
    ? isAr
      ? "🪪 البطاقات والخروج المبكر ومفوضو الاستلام"
      : "🪪 Badges, Early-Exit & Pickup Escorts"
    : isAr
      ? "🪪 البطاقات الذكية وتصاريح قاعات الاختبار"
      : "🪪 Smart IDs & Exam Hall Permits";

  return (
    <div className="space-y-5 text-xs">
      {/* Header Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-gradient-to-l from-indigo-950 via-slate-900 to-slate-900 p-5 text-white shadow-sm dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-lg bg-indigo-500/20 px-2.5 py-1 text-[11px] font-bold text-indigo-200 ring-1 ring-indigo-400/30">
              {isUni
                ? isAr
                  ? "أمن الحرم وقاعات الاختبار"
                  : "University Campus Security"
                : isKg
                  ? isAr
                    ? "حماية استلام الأطفال"
                    : "Nursery Safe-Pickup"
                  : isInst
                    ? isAr
                      ? "التحكم بقاعات التدريب"
                      : "Institute Access Control"
                    : isAr
                      ? "أمن المدرسة والبوابات"
                      : "School Gate Security"}
            </span>
            <span className="rounded-lg bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-200">
              HMAC-SHA256 QR
            </span>
          </div>
          <h2 className="mt-2 text-lg font-extrabold tracking-tight">{hubTitle}</h2>
          <p className="mt-1 text-xs text-slate-300">
            {isAr
              ? "إدارة المباني والقاعات والبوابات الإلكترونية مع تحقق فوري مشفّر للبطاقات والزوار والتواجد الحي داخل الحرم."
              : "Unified physical facilities registry, HMAC-signed QR gatekeeper console, live occupancy muster, and incident control."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="rounded-xl bg-white/10 px-3.5 py-2 text-center backdrop-blur-sm">
            <div className="text-[10px] text-slate-300">
              {isAr ? "المتواجدون حالياً بالحرم" : "Currently Inside Campus"}
            </div>
            <div className="text-lg font-black text-emerald-300">{kpis.currently_inside_total}</div>
          </div>
          <button
            type="button"
            onClick={() => void handleSyncOfflineManifest()}
            className="rounded-xl border border-indigo-400/40 bg-indigo-600/30 px-3 py-2 text-xs font-bold text-white hover:bg-indigo-600/50"
          >
            {isAr ? "تحديث قائمة عدم الاتصال (14 يوماً)" : "Sync Offline Manifest (14d)"}
          </button>
          <button
            type="button"
            onClick={() => void loadAll()}
            disabled={loading}
            className="rounded-xl border border-white/20 bg-white/10 px-3 py-2 text-xs font-bold text-white hover:bg-white/20"
          >
            {loading ? (isAr ? "تحديث..." : "Refreshing...") : isAr ? "تحديث" : "Refresh"}
          </button>
        </div>
      </div>

      {/* Notices & Offline Lease Banner */}
      {!leaseEval.allowed && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-semibold text-amber-900 dark:border-amber-800/50 dark:bg-amber-950/40 dark:text-amber-200">
          {isAr ? leaseEval.message_ar : leaseEval.message_en}
        </div>
      )}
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

      {/* 5 Tabs */}
      <div className="flex flex-wrap gap-1.5 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        {(
          [
            {
              id: "gatekeeper" as const,
              label: isAr ? "🖥️ شاشة حارس البوابة الفورية" : "🖥️ Live Gatekeeper Console",
            },
            { id: "facilities" as const, label: facilitiesTabLabel },
            {
              id: "gates" as const,
              label: isAr ? "🚧 البوابات ونقاط التفتيش" : "🚧 Gates & Security Rules",
            },
            { id: "passes" as const, label: passesTabLabel },
            {
              id: "visitors" as const,
              label: isAr ? "🚗 الزوار والمركبات والبلاغات الأمنية" : "🚗 Visitors, Occupancy & Incidents",
            },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => {
              setTab(t.id);
              setNotice(null);
              setError(null);
            }}
            className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              tab === t.id
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ================================================================= */}
      {/* TAB 1: LIVE GATEKEEPER CONSOLE                                     */}
      {/* ================================================================= */}
      {tab === "gatekeeper" && (
        <div className="grid gap-4 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-5">
            <form
              onSubmit={handleVerifyScan}
              className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-white p-1 dark:border-white/15">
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
                  <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                    {isAr ? "محطة التحقق الفوري للبوابة (QR / Barcode)" : "Live Gate Verification Terminal"}
                  </h3>
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  {leaseEval.allowed
                    ? isAr
                      ? `رخصة محلية: ${leaseEval.remainingDays} يوم`
                      : `Offline lease: ${leaseEval.remainingDays}d`
                    : isAr
                      ? "رخصة محلية موقوفة"
                      : "Offline halted"}
                </span>
              </div>

              <div>
                <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                  {isAr ? "البوابة / نقطة التفتيش النشطة" : "Active Gate / Checkpoint"}
                </label>
                <select
                  value={selectedGate?.id || ""}
                  onChange={(e) => setSelectedGateId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                >
                  {gates.map((g) => (
                    <option key={g.id} value={g.id}>
                      [{g.gate_code}] {isAr ? g.name_ar : g.name_en}
                    </option>
                  ))}
                </select>
                {selectedGate && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {selectedGate.enforce_financial_clearance && (
                      <span className="rounded-md bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-900 dark:bg-amber-950/60 dark:text-amber-200">
                        {isAr ? "فحص الذمة المالية" : "Financial Clearance"}
                      </span>
                    )}
                    {selectedGate.enforce_deprivation_check && (
                      <span className="rounded-md bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-900 dark:bg-rose-950/60 dark:text-rose-200">
                        {isAr ? "فحص الحرمان (DN)" : "DN Deprivation Check"}
                      </span>
                    )}
                    {selectedGate.enforce_early_exit_pass && (
                      <span className="rounded-md bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-200">
                        {isAr
                          ? `حماية الخروج المبكر حتى ${selectedGate.school_day_end_local_time || "13:30"}`
                          : `Early-Exit Guard until ${selectedGate.school_day_end_local_time || "13:30"}`}
                      </span>
                    )}
                    {selectedGate.enforce_guardian_pickup && (
                      <span className="rounded-md bg-teal-100 px-2 py-0.5 text-[10px] font-bold text-teal-900 dark:bg-teal-950/60 dark:text-teal-200">
                        {isAr ? "تحقق إلزامي من مفوض استلام الطفل" : "Mandatory Guardian Pickup"}
                      </span>
                    )}
                    {selectedGate.gate_type === "RESTRICTED_DOOR" && (
                      <span className="rounded-md bg-purple-100 px-2 py-0.5 text-[10px] font-bold text-purple-900 dark:bg-purple-950/60 dark:text-purple-200">
                        {isAr ? "منطقة محظورة للكادر فقط" : "Staff Restricted Door"}
                      </span>
                    )}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                    {isAr ? "اتجاه العبور" : "Direction"}
                  </label>
                  <div className="grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
                    {(["ENTRY", "EXIT"] as const).map((dirOpt) => (
                      <button
                        key={dirOpt}
                        type="button"
                        onClick={() => setScanDirection(dirOpt)}
                        className={`rounded-lg py-1.5 text-xs font-extrabold ${
                          scanDirection === dirOpt
                            ? dirOpt === "ENTRY"
                              ? "bg-emerald-600 text-white"
                              : "bg-amber-600 text-white"
                            : "text-slate-600 dark:text-slate-300"
                        }`}
                      >
                        {dirOpt === "ENTRY" ? (isAr ? "دخول (ENTRY)" : "ENTRY") : isAr ? "خروج (EXIT)" : "EXIT"}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                    {isAr ? "وسيلة المسح" : "Scan Method"}
                  </label>
                  <select
                    value={scanMethod}
                    onChange={(e) => setScanMethod(e.target.value as typeof scanMethod)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="QR_BADGE">{isAr ? "قارئ QR / باركود" : "QR / Barcode Wedge"}</option>
                    <option value="BIOMETRIC">{isAr ? "بصمة" : "Biometric"}</option>
                    <option value="PIN_OTP">{isAr ? "رمز PIN" : "PIN / OTP"}</option>
                    <option value="MANUAL_GUARD">{isAr ? "إدخال حارس يدوي" : "Manual Guard"}</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                  {isAr ? "مسح رمز البطاقة (USB Barcode / QR Payload)" : "Scan Badge QR / Pass Code"}
                </label>
                <input
                  ref={scanInputRef}
                  type="text"
                  dir="ltr"
                  value={scanToken}
                  onChange={(e) => setScanToken(e.target.value)}
                  placeholder="eduerp-pass://v1/... or PASS-STD-..."
                  className="w-full rounded-xl border-2 border-indigo-300 bg-white px-3 py-2.5 font-mono text-xs focus:border-indigo-600 focus:outline-none dark:border-indigo-700 dark:bg-slate-950"
                />
              </div>

              {selectedGate?.enforce_guardian_pickup && scanDirection === "EXIT" && (
                <div className="space-y-2 rounded-xl border border-teal-200 bg-teal-50/70 p-3 dark:border-teal-800/50 dark:bg-teal-950/30">
                  <div className="font-extrabold text-teal-900 dark:text-teal-200">
                    {isAr ? "التحقق الإلزامي من هوية مستلم الطفل" : "Mandatory Guardian Escort Verification"}
                  </div>
                  <input
                    type="text"
                    dir="ltr"
                    value={escortQrInput}
                    onChange={(e) => setEscortQrInput(e.target.value)}
                    placeholder={isAr ? "رمز QR لمفوض الاستلام (اختياري مع PIN)" : "Authorized Escort QR Token"}
                    className="w-full rounded-lg border border-teal-300 bg-white px-2.5 py-2 font-mono text-xs dark:border-teal-700 dark:bg-slate-950"
                  />
                  <input
                    type="password"
                    dir="ltr"
                    maxLength={6}
                    value={escortPinInput}
                    onChange={(e) => setEscortPinInput(e.target.value)}
                    placeholder={isAr ? "أو رمز PIN السري للمفوض (4-6 أرقام)" : "Or Escort Pickup PIN (4-6 digits)"}
                    className="w-full rounded-lg border border-teal-300 bg-white px-2.5 py-2 font-mono text-xs dark:border-teal-700 dark:bg-slate-950"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={scanning || !selectedGate}
                className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-black text-white shadow hover:bg-indigo-700 disabled:opacity-50"
              >
                {scanning
                  ? isAr
                    ? "جاري التحقق التشفيري..."
                    : "Verifying Clearance..."
                  : isAr
                    ? "تحقق وسجّل العبور الآن"
                    : "Verify & Log Passage"}
              </button>

              {manifestSyncedAt && (
                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                  {isAr
                    ? `الكاش المحلي جاهز: ${manifestPassCount} بطاقة (${manifestSyncedAt.slice(0, 16).replace("T", " ")})`
                    : `Local cache ready: ${manifestPassCount} passes (${manifestSyncedAt.slice(0, 16).replace("T", " ")})`}
                </div>
              )}
            </form>

            {/* Giant Decision Banner */}
            {lastDecision && (
              <div
                className={`rounded-2xl border-2 p-5 shadow-md ${
                  lastDecision.queued_offline
                    ? "border-amber-400 bg-amber-50 text-amber-950 dark:bg-amber-950/40 dark:text-amber-100"
                    : lastDecision.allowed
                      ? "border-emerald-500 bg-emerald-50 text-emerald-950 dark:bg-emerald-950/40 dark:text-emerald-100"
                      : "border-rose-500 bg-rose-50 text-rose-950 dark:bg-rose-950/40 dark:text-rose-100"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xl font-black">
                    {lastDecision.queued_offline
                      ? isAr
                        ? "🕒 محفوظ دون اتصال"
                        : "🕒 QUEUED OFFLINE"
                      : lastDecision.allowed
                        ? isAr
                          ? "✅ مسموح بالعبور"
                          : "✅ ACCESS GRANTED"
                        : isAr
                          ? "⛔ مرفوض الدخول/الخروج"
                          : "⛔ ACCESS DENIED"}
                  </div>
                  <span className="rounded-lg bg-black/10 px-2 py-1 font-mono text-[10px] font-bold">
                    {lastDecision.decision}
                  </span>
                </div>
                <p className="mt-2 text-xs font-bold leading-relaxed">
                  {isAr ? lastDecision.reason_ar : lastDecision.reason_en}
                </p>
                {lastDecision.subject?.name_ar && (
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-black/10 pt-2.5 text-[11px] font-semibold">
                    <span>
                      {isAr ? "الاسم:" : "Subject:"}{" "}
                      {isAr ? lastDecision.subject.name_ar : lastDecision.subject.name_en}
                    </span>
                    {lastDecision.subject.assigned_room_code && (
                      <span className="rounded bg-white/70 px-2 py-0.5 text-slate-900">
                        {isAr ? "القاعة:" : "Hall:"} {lastDecision.subject.assigned_room_code}
                        {lastDecision.subject.seat_number ? ` (#${lastDecision.subject.seat_number})` : ""}
                      </span>
                    )}
                    {lastDecision.escort?.full_name && (
                      <span className="rounded bg-white/70 px-2 py-0.5 text-teal-900">
                        {isAr ? "المفوض:" : "Escort:"} {lastDecision.escort.full_name} ({lastDecision.escort.relation_ar})
                      </span>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Live Recent Gate Scans Feed */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 lg:col-span-7">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? "سجل عمليات البوابات المباشر (اليوم)" : "Live Gatekeeper Audit Feed"}
              </h3>
              <div className="flex gap-2 text-[11px] font-bold">
                <span className="rounded-lg bg-emerald-100 px-2.5 py-1 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200">
                  {isAr ? `مسموح اليوم: ${kpis.today_granted_scans}` : `Granted Today: ${kpis.today_granted_scans}`}
                </span>
                <span className="rounded-lg bg-rose-100 px-2.5 py-1 text-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                  {isAr ? `مرفوض اليوم: ${kpis.today_denied_scans}` : `Denied Today: ${kpis.today_denied_scans}`}
                </span>
              </div>
            </div>
            {logs.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد عمليات مسح مسجلة بعد"
                titleEn="No gate scans recorded yet"
                descAr="استخدم شاشة حارس البوابة لمسح البطاقات الذكية أو تصاريح الاختبار."
                descEn="Use the live console to scan smart QR badges or exam permits."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start">
                  <thead>
                    <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-slate-800">
                      <th className="py-2 text-start">{isAr ? "الوقت" : "Time"}</th>
                      <th className="py-2 text-start">{isAr ? "البوابة" : "Gate"}</th>
                      <th className="py-2 text-start">{isAr ? "الشخص" : "Subject"}</th>
                      <th className="py-2 text-start">{isAr ? "الاتجاه" : "Dir"}</th>
                      <th className="py-2 text-start">{isAr ? "القرار" : "Decision"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {logs.map((lg) => {
                      const granted = lg.decision === "GRANTED";
                      const decLbl = DECISION_LABELS[lg.decision];
                      const subjectName =
                        (isAr ? lg.student_name_ar : lg.student_name_en) ||
                        (isAr ? lg.staff_name_ar : lg.staff_name_en) ||
                        lg.visitor_name ||
                        lg.subject_type;
                      return (
                        <tr key={lg.id} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/40">
                          <td className="py-2 font-mono text-[11px] text-slate-500">
                            {lg.scanned_at?.slice(11, 19) || "-"}
                          </td>
                          <td className="py-2 font-semibold">
                            {isAr ? lg.gate_name_ar : lg.gate_name_en}
                          </td>
                          <td className="py-2">
                            <div className="font-bold text-slate-900 dark:text-slate-100">{subjectName}</div>
                            {lg.escort_name && (
                              <div className="text-[10px] text-teal-700 dark:text-teal-300">
                                {isAr ? "المستلم:" : "Escort:"} {lg.escort_name} ({lg.escort_relation_ar})
                              </div>
                            )}
                          </td>
                          <td className="py-2">
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                                lg.direction === "ENTRY"
                                  ? "bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-200"
                                  : "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
                              }`}
                            >
                              {lg.direction === "ENTRY" ? (isAr ? "دخول" : "IN") : isAr ? "خروج" : "OUT"}
                            </span>
                          </td>
                          <td className="py-2">
                            <span
                              className={`inline-block rounded-lg px-2 py-0.5 text-[10px] font-extrabold ${
                                granted
                                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200"
                                  : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
                              }`}
                            >
                              {decLbl ? (isAr ? decLbl.ar : decLbl.en) : lg.decision}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* TAB 2: BUILDINGS, HALLS, CLASSROOMS & LABS                         */}
      {/* ================================================================= */}
      {tab === "facilities" && (
        <div className="space-y-4">
          {/* Summary KPIs */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-bold text-slate-500">
                {isUni ? (isAr ? "مباني الكليات" : "College Buildings") : isAr ? "المباني والأجنحة" : "Buildings & Wings"}
              </div>
              <div className="mt-1 text-2xl font-black text-indigo-700 dark:text-indigo-300">
                {kpis.buildings_count}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-bold text-slate-500">
                {isUni ? (isAr ? "المدرجات والمعامل والقاعات" : "Halls & Labs") : isAr ? "الفصول والمعامل" : "Rooms & Labs"}
              </div>
              <div className="mt-1 text-2xl font-black text-slate-900 dark:text-white">{kpis.rooms_count}</div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-bold text-slate-500">
                {isAr ? "السعة الاستيعابية الدراسية" : "Regular Seating Capacity"}
              </div>
              <div className="mt-1 text-2xl font-black text-emerald-700 dark:text-emerald-300">
                {kpis.total_seating_capacity.toLocaleString()}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-bold text-slate-500">
                {isAr ? "سعة الاختبارات المتباعدة" : "Spaced Exam Capacity"}
              </div>
              <div className="mt-1 text-2xl font-black text-amber-700 dark:text-amber-300">
                {kpis.total_exam_capacity.toLocaleString()}
              </div>
            </div>
          </div>

          {/* Buildings Directory */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isUni
                  ? isAr
                    ? "مباني الكليات والمرافق الجامعية"
                    : "University College Buildings"
                  : isAr
                    ? "المباني والأجنحة الدراسية"
                    : "Campus Buildings & Blocks"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setEditingBld(null);
                  setModalErr(null);
                  setBldModalOpen(true);
                }}
                className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
              >
                {isAr ? "+ إضافة مبنى" : "+ Add Building"}
              </button>
            </div>
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {buildings.map((b) => (
                <div
                  key={b.id}
                  className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-700 dark:bg-slate-800/40"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="font-mono text-[10px] font-bold text-indigo-600 dark:text-indigo-300">
                        {b.code}
                      </span>
                      <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                        {isAr ? b.name_ar : b.name_en}
                      </div>
                      {(b.org_unit_name_ar || b.org_unit_name_en) && (
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          {isAr ? "الوحدة التنظيمية:" : "Org Unit:"}{" "}
                          {isAr ? b.org_unit_name_ar : b.org_unit_name_en}
                        </div>
                      )}
                    </div>
                    <span className="rounded bg-slate-200 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                      {b.floors_count} {isAr ? "طوابق" : "Floors"}
                    </span>
                  </div>
                  <div className="mt-3 flex items-center justify-between border-t border-slate-200 pt-2 text-[11px] dark:border-slate-700">
                    <span>
                      {b.rooms_count || 0} {isAr ? "قاعة" : "rooms"} · {b.total_seating_capacity || 0}{" "}
                      {isAr ? "مقعد" : "seats"}
                    </span>
                    <div className="flex gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingBld(b);
                          bldDraft.setValues({
                            code: b.code,
                            name_ar: b.name_ar,
                            name_en: b.name_en,
                            campus_id: b.campus_id || "",
                            org_unit_id: b.org_unit_id || "",
                            floors_count: b.floors_count,
                            gender_policy: b.gender_policy,
                          });
                          setModalErr(null);
                          setBldModalOpen(true);
                        }}
                        className="rounded border border-slate-300 px-2 py-0.5 font-bold hover:bg-white dark:border-slate-600"
                      >
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setDeleting({
                            url: `/api/v1/facilities-security/buildings/${b.id}`,
                            label: `${b.code} — ${isAr ? b.name_ar : b.name_en}`,
                          })
                        }
                        className="rounded border border-rose-200 px-2 py-0.5 font-bold text-rose-700 hover:bg-rose-50"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Filterable Rooms Directory */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isUni
                  ? isAr
                    ? "دليل المدرجات والمعامل وقاعات الاختبار والكنترول"
                    : "Amphitheaters, Labs, Exam Halls & Control Rooms"
                  : isAr
                    ? "دليل الفصول والمعامل والقاعات"
                    : "Classrooms, Labs & Rooms Directory"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setEditingRoom(null);
                  setModalErr(null);
                  if (!roomDraft.values.building_id && buildings[0]?.id) {
                    roomDraft.patchValues({ building_id: buildings[0].id });
                  }
                  setRoomModalOpen(true);
                }}
                disabled={buildings.length === 0}
                className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                {isAr ? "+ إضافة قاعة / فصل / معمل" : "+ Add Room / Hall / Lab"}
              </button>
            </div>

            <div className="mb-3 grid gap-2 sm:grid-cols-3">
              <input
                type="text"
                value={roomSearch}
                onChange={(e) => setRoomSearch(e.target.value)}
                placeholder={isAr ? "بحث برمز أو اسم القاعة..." : "Search room code or name..."}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <select
                value={roomBuildingFilter}
                onChange={(e) => setRoomBuildingFilter(e.target.value)}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "كل المباني" : "All Buildings"}</option>
                {buildings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {isAr ? b.name_ar : b.name_en}
                  </option>
                ))}
              </select>
              <select
                value={roomTypeFilter}
                onChange={(e) => setRoomTypeFilter(e.target.value)}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "كل أنواع القاعات" : "All Room Types"}</option>
                {Object.entries(ROOM_TYPE_META).map(([k, v]) => (
                  <option key={k} value={k}>
                    {isAr ? v.ar : v.en}
                  </option>
                ))}
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-start">
                <thead>
                  <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-slate-800">
                    <th className="py-2 text-start">{isAr ? "الرمز" : "Code"}</th>
                    <th className="py-2 text-start">{isAr ? "القاعة / المبنى" : "Room / Building"}</th>
                    <th className="py-2 text-start">{isAr ? "النوع" : "Type"}</th>
                    <th className="py-2 text-start">{isAr ? "السعة (دراسي / اختبار)" : "Capacity (Seat / Exam)"}</th>
                    <th className="py-2 text-start">{isAr ? "مستوى الدخول" : "Access Level"}</th>
                    <th className="py-2 text-end">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredRooms.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2 font-mono font-bold text-indigo-700 dark:text-indigo-300">
                        {r.room_code}
                      </td>
                      <td className="py-2">
                        <div className="font-bold text-slate-900 dark:text-white">
                          {isAr ? r.name_ar : r.name_en}
                        </div>
                        <div className="text-[10px] text-slate-500">
                          {isAr ? r.building_name_ar : r.building_name_en} ·{" "}
                          {isAr ? `الدور ${r.floor_number}` : `Floor ${r.floor_number}`}
                        </div>
                      </td>
                      <td className="py-2">
                        {ROOM_TYPE_META[r.room_type]
                          ? isAr
                            ? ROOM_TYPE_META[r.room_type].ar
                            : ROOM_TYPE_META[r.room_type].en
                          : r.room_type}
                      </td>
                      <td className="py-2 font-semibold">
                        {r.seating_capacity} / <span className="text-amber-700 dark:text-amber-300">{r.exam_capacity}</span>
                      </td>
                      <td className="py-2">
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-bold ${
                            r.access_level === "STAFF_RESTRICTED"
                              ? "bg-purple-100 text-purple-800 dark:bg-purple-950/60 dark:text-purple-200"
                              : r.access_level === "EXAM_PERMIT_ONLY"
                                ? "bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-200"
                                : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          }`}
                        >
                          {r.access_level}
                        </span>
                      </td>
                      <td className="py-2 text-end">
                        <div className="inline-flex gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingRoom(r);
                              roomDraft.setValues({
                                building_id: r.building_id,
                                org_unit_id: r.org_unit_id || "",
                                room_code: r.room_code,
                                name_ar: r.name_ar,
                                name_en: r.name_en,
                                room_type: r.room_type,
                                floor_number: r.floor_number,
                                seating_capacity: r.seating_capacity,
                                exam_capacity: r.exam_capacity,
                                equipment_csv: (r.equipment_tags || []).join(", "),
                                access_level: r.access_level,
                                maintenance_status: r.maintenance_status,
                              });
                              setModalErr(null);
                              setRoomModalOpen(true);
                            }}
                            className="rounded border border-slate-300 px-2 py-0.5 font-bold hover:bg-slate-50 dark:border-slate-600"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setDeleting({
                                url: `/api/v1/facilities-security/rooms/${r.id}`,
                                label: `${r.room_code} — ${isAr ? r.name_ar : r.name_en}`,
                              })
                            }
                            className="rounded border border-rose-200 px-2 py-0.5 font-bold text-rose-700 hover:bg-rose-50"
                          >
                            {isAr ? "حذف" : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* TAB 3: GATES & SECURITY RULES                                      */}
      {/* ================================================================= */}
      {tab === "gates" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? "البوابات ونقاط التفتيش وقواعد التحقق التلقائية" : "Gates, Checkpoints & Enforcement Rules"}
              </h3>
              <p className="text-[11px] text-slate-500">
                {isAr
                  ? "فعّل أو عطّل قواعد الذمة المالية والحرمان والخروج المبكر ومفوضي الاستلام لكل بوابة بشكل فوري."
                  : "Toggle financial clearance, DN deprivation, early-exit pass, and guardian pickup enforcement per gate."}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setEditingGate(null);
                setModalErr(null);
                setGateModalOpen(true);
              }}
              className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
            >
              {isAr ? "+ إضافة بوابة / نقطة تفتيش" : "+ Add Security Gate"}
            </button>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            {gates.map((g) => (
              <div
                key={g.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[10px] font-bold text-indigo-600 dark:text-indigo-300">
                        {g.gate_code}
                      </span>
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {GATE_TYPE_META[g.gate_type]
                          ? isAr
                            ? GATE_TYPE_META[g.gate_type].ar
                            : GATE_TYPE_META[g.gate_type].en
                          : g.gate_type}
                      </span>
                    </div>
                    <h4 className="mt-1 text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? g.name_ar : g.name_en}
                    </h4>
                    {(g.room_code || g.building_name_ar) && (
                      <div className="text-[11px] text-slate-500">
                        {g.building_name_ar ? (isAr ? g.building_name_ar : g.building_name_en) : ""}
                        {g.room_code ? ` · ${g.room_code}` : ""}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedGateId(g.id);
                      setTab("gatekeeper");
                    }}
                    className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                  >
                    {isAr ? "فتح شاشة الحارس" : "Open Console"}
                  </button>
                </div>

                {/* Rule switches */}
                <div className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                  {showExamWorkflow && (
                    <>
                      <label className="flex cursor-pointer items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800/60">
                        <span className="font-semibold">{isAr ? "فحص الذمة المالية" : "Financial Clearance"}</span>
                        <input
                          type="checkbox"
                          checked={g.enforce_financial_clearance}
                          onChange={() => void handleToggleGateRule(g, "enforce_financial_clearance")}
                        />
                      </label>
                      <label className="flex cursor-pointer items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800/60">
                        <span className="font-semibold">{isAr ? "فحص الحرمان (DN)" : "DN Deprivation"}</span>
                        <input
                          type="checkbox"
                          checked={g.enforce_deprivation_check}
                          onChange={() => void handleToggleGateRule(g, "enforce_deprivation_check")}
                        />
                      </label>
                    </>
                  )}
                  {showEarlyExitWorkflow && (
                    <label className="flex cursor-pointer items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800/60">
                      <span className="font-semibold">
                        {isAr ? "تصريح الخروج المبكر" : "Early-Exit Pass"}
                      </span>
                      <input
                        type="checkbox"
                        checked={g.enforce_early_exit_pass}
                        onChange={() => void handleToggleGateRule(g, "enforce_early_exit_pass")}
                      />
                    </label>
                  )}
                  {showGuardianPickupWorkflow && (
                    <label className="flex cursor-pointer items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800/60">
                      <span className="font-semibold">
                        {isAr ? "مفوض استلام الطفل" : "Guardian Pickup"}
                      </span>
                      <input
                        type="checkbox"
                        checked={g.enforce_guardian_pickup}
                        onChange={() => void handleToggleGateRule(g, "enforce_guardian_pickup")}
                      />
                    </label>
                  )}
                </div>

                <div className="mt-2.5 flex items-center justify-between text-[11px] text-slate-500">
                  <span>
                    {g.direction_mode}
                    {g.school_day_end_local_time ? ` · ${isAr ? "نهاية الدوام:" : "Dismissal:"} ${g.school_day_end_local_time}` : ""}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setDeleting({
                        url: `/api/v1/facilities-security/gates/${g.id}`,
                        label: `${g.gate_code} — ${isAr ? g.name_ar : g.name_en}`,
                      })
                    }
                    className="font-bold text-rose-600 hover:underline"
                  >
                    {isAr ? "حذف البوابة" : "Delete"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* TAB 4: SMART BADGES, EARLY-EXIT PASSES & PICKUP ESCORTS            */}
      {/* ================================================================= */}
      {tab === "passes" && (
        <div className="space-y-5">
          {/* Smart Passes Table */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {isUni
                    ? isAr
                      ? "البطاقات الجامعية الذكية وتصاريح دخول قاعات الاختبار"
                      : "Smart Campus IDs, Staff Badges & Exam Hall Permits"
                    : isAr
                      ? "البطاقات الذكية وتصاريح الخروج المبكر المعتمدة"
                      : "Smart Badges & Approved Digital Early-Exit Passes"}
                </h3>
                <p className="text-[11px] text-slate-500">
                  {isAr
                    ? "كل بطاقة موقّعة تشفيرياً بـ HMAC-SHA256 ومحمية ضد التزوير مع طباعة PDF فورية."
                    : "Every badge carries a per-tenant HMAC-SHA256 anti-forgery QR token with printable WeasyPrint PDF."}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  setPassModalOpen(true);
                }}
                className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
              >
                {isAr ? "+ إصدار بطاقة / تصريح ذكي" : "+ Issue Smart Pass"}
              </button>
            </div>

            {passes.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد بطاقات أو تصاريح صادرة بعد"
                titleEn="No access passes issued yet"
                descAr="أصدر بطاقة طالب أو تصريح اختبار أو تصريح خروج مبكر موقّع بـ QR."
                descEn="Issue a student badge, exam permit, staff pass, or early-exit permit."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start">
                  <thead>
                    <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-slate-800">
                      <th className="py-2 text-start">{isAr ? "رقم التصريح" : "Pass Code"}</th>
                      <th className="py-2 text-start">{isAr ? "النوع" : "Type"}</th>
                      <th className="py-2 text-start">{isAr ? "حامل البطاقة" : "Holder"}</th>
                      <th className="py-2 text-start">{isAr ? "القاعة / المقعد / اللوحة" : "Hall / Seat / Plate"}</th>
                      <th className="py-2 text-start">{isAr ? "الحالة" : "Status"}</th>
                      <th className="py-2 text-end">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {passes.map((p) => {
                      const holder =
                        (isAr ? p.student_name_ar : p.student_name_en) ||
                        (isAr ? p.staff_name_ar : p.staff_name_en) ||
                        p.vehicle_plate ||
                        "-";
                      return (
                        <tr key={p.id}>
                          <td className="py-2 font-mono font-bold text-indigo-700 dark:text-indigo-300">
                            {p.pass_code}
                          </td>
                          <td className="py-2 font-semibold">{p.subject_type}</td>
                          <td className="py-2 font-bold">{holder}</td>
                          <td className="py-2 text-[11px] text-slate-600 dark:text-slate-300">
                            {p.assigned_room_code ? `${p.assigned_room_code}` : ""}
                            {p.seat_number ? ` (#${p.seat_number})` : ""}
                            {p.vehicle_plate ? ` 🚗 ${p.vehicle_plate}` : ""}
                            {!p.assigned_room_code && !p.vehicle_plate ? "—" : ""}
                          </td>
                          <td className="py-2">
                            <span
                              className={`rounded-md px-2 py-0.5 text-[10px] font-bold ${
                                p.status === "ACTIVE"
                                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200"
                                  : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                              }`}
                            >
                              {p.status}
                            </span>
                          </td>
                          <td className="py-2 text-end">
                            <div className="inline-flex flex-wrap gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setScanToken(p.signed_qr_token);
                                  setTab("gatekeeper");
                                }}
                                className="rounded bg-indigo-50 px-2 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950/50 dark:text-indigo-200"
                              >
                                {isAr ? "اختبار بالبوابة" : "Test Scan"}
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  void downloadBulkBinary(
                                    `/api/v1/facilities-security/passes/${p.id}/badge.pdf?locale=${locale}`,
                                    { method: "GET", locale, fallbackFilename: `${p.pass_code}.pdf`, openInTab: true },
                                  )
                                }
                                className="rounded bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                              >
                                PDF QR
                              </button>
                              {p.status === "ACTIVE" && (
                                <button
                                  type="button"
                                  onClick={() => void handleRevokePass(p.id)}
                                  className="rounded border border-rose-200 px-2 py-1 text-[11px] font-bold text-rose-700 hover:bg-rose-50"
                                >
                                  {isAr ? "إيقاف" : "Revoke"}
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Authorized Guardian Pickup Escorts (K-12 & Kindergarten/Nursery) */}
          {showGuardianPickupWorkflow && (
            <div className="rounded-2xl border border-teal-200 bg-white p-5 shadow-sm dark:border-teal-900/50 dark:bg-slate-900">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-extrabold text-teal-900 dark:text-teal-200">
                    {isAr
                      ? "قائمة المفوضين المعتمدين لاستلام الأطفال (QR + PIN)"
                      : "Authorized Guardian Pickup Escorts Whitelist (QR + PIN)"}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    {isAr
                      ? "يُمنع تسليم أي طفل عند بوابة الاستلام إلا بمطابقة رمز QR أو PIN السري لأحد المفوضين."
                      : "Blocks release to non-whitelisted adults unless escort QR or hashed PIN matches."}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setModalErr(null);
                    setEscortModalOpen(true);
                  }}
                  className="rounded-xl bg-teal-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-teal-700"
                >
                  {isAr ? "+ إضافة مفوض استلام معتمد" : "+ Add Authorized Escort"}
                </button>
              </div>
              {escorts.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا يوجد مفوضو استلام مسجلون بعد"
                  titleEn="No authorized pickup escorts registered"
                  descAr="أضف ولي الأمر أو المفوض المعتمد لاستلام الطالب مع رمز PIN مشفّر."
                  descEn="Register whitelisted guardians with an encrypted 4-6 digit pickup PIN."
                />
              ) : (
                <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
                  {escorts.map((esc) => (
                    <div
                      key={esc.id}
                      className="rounded-xl border border-teal-200/70 bg-teal-50/40 p-3.5 dark:border-teal-900/40 dark:bg-teal-950/20"
                    >
                      <div className="flex items-start justify-between">
                        <div>
                          <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                            {esc.full_name}
                          </div>
                          <div className="text-[11px] font-semibold text-teal-800 dark:text-teal-300">
                            {esc.relation_ar} · {esc.phone}
                          </div>
                          <div className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                            {isAr ? "الطالب:" : "Child:"}{" "}
                            <strong>{isAr ? esc.student_name_ar : esc.student_name_en}</strong>
                          </div>
                        </div>
                        <span className="font-mono text-[10px] font-bold text-teal-700 dark:text-teal-300">
                          {esc.qr_pass_code}
                        </span>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-teal-200/50 pt-2">
                        <button
                          type="button"
                          onClick={() => {
                            setEscortQrInput(esc.signed_qr_token);
                            setScanDirection("EXIT");
                            setTab("gatekeeper");
                          }}
                          className="rounded bg-teal-600 px-2 py-1 text-[10px] font-bold text-white hover:bg-teal-700"
                        >
                          {isAr ? "استخدام رمز المفوض بالبوابة" : "Use Escort QR"}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setDeleting({
                              url: `/api/v1/facilities-security/pickup-escorts/${esc.id}`,
                              label: esc.full_name,
                            })
                          }
                          className="text-[11px] font-bold text-rose-600 hover:underline"
                        >
                          {isAr ? "حذف" : "Remove"}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* TAB 5: VISITORS, LIVE OCCUPANCY & SECURITY INCIDENTS               */}
      {/* ================================================================= */}
      {tab === "visitors" && (
        <div className="space-y-5">
          {/* Live Occupancy Muster Strip */}
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-900/50 dark:bg-emerald-950/30">
              <div className="text-[11px] font-bold text-emerald-800 dark:text-emerald-300">
                {isAr ? "إجمالي المتواجدين داخل الحرم الآن" : "Total Currently Inside Campus"}
              </div>
              <div className="mt-1 text-3xl font-black text-emerald-900 dark:text-emerald-100">
                {kpis.currently_inside_total}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-bold text-slate-500">
                {isAr ? "الزوار المتواجدون حالياً" : "Active Visitors Inside"}
              </div>
              <div className="mt-1 text-3xl font-black text-indigo-700 dark:text-indigo-300">
                {kpis.active_visitors_count}
              </div>
            </div>
            <div className="rounded-2xl border border-rose-200 bg-rose-50/60 p-4 dark:border-rose-900/50 dark:bg-rose-950/30">
              <div className="text-[11px] font-bold text-rose-800 dark:text-rose-300">
                {isAr ? "البلاغات الأمنية المفتوحة" : "Open Security Incidents"}
              </div>
              <div className="mt-1 text-3xl font-black text-rose-700 dark:text-rose-200">
                {kpis.open_incidents_count}
              </div>
            </div>
          </div>

          {/* Visitors Table */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? "سجل الزوار والمركبات وتصاريح الدخول المؤقتة" : "Campus Visitors & Temporary QR Badges"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  setVisitorModalOpen(true);
                }}
                className="rounded-xl bg-teal-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-teal-700"
              >
                {isAr ? "+ تسجيل دخول زائر" : "+ Check-In Visitor"}
              </button>
            </div>
            {visitors.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا يوجد زوار مسجلون"
                titleEn="No visitors checked in"
                descAr="سجّل دخول زائر لإصدار تصريح QR مؤقت وتتبع التواجد داخل الحرم."
                descEn="Check in a visitor to issue a temporary signed QR pass."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start">
                  <thead>
                    <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-slate-800">
                      <th className="py-2 text-start">{isAr ? "الزائر" : "Visitor"}</th>
                      <th className="py-2 text-start">{isAr ? "النوع والغرض" : "Type & Purpose"}</th>
                      <th className="py-2 text-start">{isAr ? "المركبة" : "Vehicle"}</th>
                      <th className="py-2 text-start">{isAr ? "الحالة" : "Status"}</th>
                      <th className="py-2 text-end">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {visitors.map((v) => (
                      <tr key={v.id}>
                        <td className="py-2">
                          <div className="font-bold">{v.full_name}</div>
                          <div className="text-[10px] text-slate-500">
                            {v.phone} · <span className="font-mono">{v.qr_badge_code}</span>
                          </div>
                        </td>
                        <td className="py-2">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                            {v.visitor_type}
                          </span>{" "}
                          {v.purpose}
                        </td>
                        <td className="py-2 font-mono">{v.vehicle_plate || "—"}</td>
                        <td className="py-2">
                          <span
                            className={`rounded-md px-2 py-0.5 text-[10px] font-bold ${
                              v.status === "INSIDE"
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200"
                                : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                            }`}
                          >
                            {v.status === "INSIDE"
                              ? isAr
                                ? "داخل الحرم"
                                : "INSIDE"
                              : isAr
                                ? "غادر الحرم"
                                : "CHECKED OUT"}
                          </span>
                        </td>
                        <td className="py-2 text-end">
                          <div className="inline-flex gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                void downloadBulkBinary(
                                  `/api/v1/facilities-security/visitors/${v.id}/badge.pdf?locale=${locale}`,
                                  { method: "GET", locale, fallbackFilename: `${v.qr_badge_code}.pdf`, openInTab: true },
                                )
                              }
                              className="rounded bg-indigo-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-indigo-700"
                            >
                              PDF QR
                            </button>
                            {v.status === "INSIDE" && (
                              <button
                                type="button"
                                onClick={() => void handleCheckOutVisitor(v.id)}
                                className="rounded bg-amber-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-amber-700"
                              >
                                {isAr ? "تسجيل خروج" : "Check Out"}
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

          {/* Security Incidents Log */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? "سجل البلاغات والحوادث الأمنية" : "Campus Security Incident Log"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  setIncidentModalOpen(true);
                }}
                className="rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-rose-700"
              >
                {isAr ? "+ تسجيل بلاغ أمني" : "+ Report Security Incident"}
              </button>
            </div>
            {incidents.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد بلاغات أمنية"
                titleEn="No security incidents reported"
                descAr="الحرم آمن — يمكنك توثيق أي مخالفة بوابة أو محاولة دخول غير مصرح بها هنا."
                descEn="Log any gate breach, forged pass attempt, or facility incident here."
              />
            ) : (
              <div className="space-y-2">
                {incidents.map((inc) => (
                  <div
                    key={inc.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3 dark:border-slate-800"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`rounded px-2 py-0.5 text-[10px] font-black ${
                            inc.severity === "CRITICAL" || inc.severity === "HIGH"
                              ? "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
                              : "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
                          }`}
                        >
                          {inc.severity}
                        </span>
                        <span className="font-bold text-slate-900 dark:text-white">{inc.title}</span>
                      </div>
                      {inc.description && (
                        <p className="mt-1 text-[11px] text-slate-500">{inc.description}</p>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                        {inc.status}
                      </span>
                      {inc.status !== "RESOLVED" && (
                        <button
                          type="button"
                          onClick={() => void handleUpdateIncidentStatus(inc.id, "RESOLVED")}
                          className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                        >
                          {isAr ? "إغلاق البلاغ" : "Resolve"}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* MODALS                                                             */}
      {/* ================================================================= */}
      <CrudModal
        open={bldModalOpen}
        onClose={() => setBldModalOpen(false)}
        onSubmit={handleSaveBuilding}
        busy={saving}
        error={modalErr}
        hasUnsavedDraft={bldDraft.isDirty}
        submitLabelAr="حفظ المبنى"
        submitLabelEn="Save Building"
        title={
          editingBld
            ? isAr
              ? "تعديل مبنى"
              : "Edit Building"
            : isAr
              ? "إضافة مبنى جديد"
              : "Add Facility Building"
        }
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={bldDraft.hasRestoredDraft}
            isDirty={bldDraft.isDirty}
            lastSavedAt={bldDraft.lastSavedAt}
            onReset={bldDraft.clearDraft}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رمز المبنى" : "Building Code"}</label>
              <input
                required
                dir="ltr"
                value={bldDraft.values.code}
                onChange={(e) => bldDraft.patchValues({ code: e.target.value })}
                placeholder="BLD-SCI"
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "عدد الطوابق" : "Floors"}</label>
              <input
                type="number"
                min={1}
                max={200}
                value={bldDraft.values.floors_count}
                onChange={(e) => bldDraft.patchValues({ floors_count: Number(e.target.value) })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</label>
              <input
                required
                value={bldDraft.values.name_ar}
                onChange={(e) => bldDraft.patchValues({ name_ar: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</label>
              <input
                required
                dir="ltr"
                value={bldDraft.values.name_en}
                onChange={(e) => bldDraft.patchValues({ name_en: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">
                {isUni ? (isAr ? "الكلية / الوحدة التنظيمية" : "Faculty / Org Unit") : isAr ? "المرحلة / الوحدة التنظيمية" : "Stage / Org Unit"}
              </label>
              <select
                value={bldDraft.values.org_unit_id}
                onChange={(e) => bldDraft.patchValues({ org_unit_id: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— غير مرتبط —" : "— Unassigned —"}</option>
                {orgUnits.map((ou) => (
                  <option key={ou.id} value={ou.id}>
                    [{ou.code}] {isAr ? ou.name_ar : ou.name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "سياسة الدخول" : "Gender Policy"}</label>
              <select
                value={bldDraft.values.gender_policy}
                onChange={(e) =>
                  bldDraft.patchValues({
                    gender_policy: e.target.value as "COED" | "MALE_ONLY" | "FEMALE_ONLY",
                  })
                }
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="COED">{isAr ? "مختلط / عام" : "Co-ed / Shared"}</option>
                <option value="MALE_ONLY">{isAr ? "بنين / طلاب فقط" : "Male Only"}</option>
                <option value="FEMALE_ONLY">{isAr ? "بنات / طالبات فقط" : "Female Only"}</option>
              </select>
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={roomModalOpen}
        onClose={() => setRoomModalOpen(false)}
        onSubmit={handleSaveRoom}
        busy={saving}
        error={modalErr}
        hasUnsavedDraft={roomDraft.isDirty}
        submitLabelAr="حفظ القاعة"
        submitLabelEn="Save Room"
        title={
          editingRoom
            ? isAr
              ? "تعديل قاعة / فصل"
              : "Edit Room"
            : isAr
              ? "إضافة قاعة / فصل / معمل"
              : "Add Room / Hall / Lab"
        }
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={roomDraft.hasRestoredDraft}
            isDirty={roomDraft.isDirty}
            lastSavedAt={roomDraft.lastSavedAt}
            onReset={roomDraft.clearDraft}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "المبنى" : "Building"}</label>
              <select
                required
                value={roomDraft.values.building_id}
                onChange={(e) => roomDraft.patchValues({ building_id: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "اختر المبنى" : "Select Building"}</option>
                {buildings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {isAr ? b.name_ar : b.name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رمز القاعة" : "Room Code"}</label>
              <input
                required
                dir="ltr"
                value={roomDraft.values.room_code}
                onChange={(e) => roomDraft.patchValues({ room_code: e.target.value })}
                placeholder="HALL-105"
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</label>
              <input
                required
                value={roomDraft.values.name_ar}
                onChange={(e) => roomDraft.patchValues({ name_ar: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</label>
              <input
                required
                dir="ltr"
                value={roomDraft.values.name_en}
                onChange={(e) => roomDraft.patchValues({ name_en: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "النوع" : "Room Type"}</label>
              <select
                value={roomDraft.values.room_type}
                onChange={(e) => roomDraft.patchValues({ room_type: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                {Object.entries(ROOM_TYPE_META).map(([k, v]) => (
                  <option key={k} value={k}>
                    {isAr ? v.ar : v.en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "مستوى الدخول" : "Access Level"}</label>
              <select
                value={roomDraft.values.access_level}
                onChange={(e) => roomDraft.patchValues({ access_level: e.target.value })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="OPEN_CAMPUS">OPEN_CAMPUS</option>
                <option value="ENROLLED_ONLY">ENROLLED_ONLY</option>
                <option value="EXAM_PERMIT_ONLY">EXAM_PERMIT_ONLY</option>
                <option value="STAFF_RESTRICTED">STAFF_RESTRICTED</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "السعة الدراسية" : "Seating Capacity"}</label>
              <input
                type="number"
                min={0}
                value={roomDraft.values.seating_capacity}
                onChange={(e) => roomDraft.patchValues({ seating_capacity: Number(e.target.value) })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "سعة الاختبار المتباعدة" : "Exam Capacity"}</label>
              <input
                type="number"
                min={0}
                value={roomDraft.values.exam_capacity}
                onChange={(e) => roomDraft.patchValues({ exam_capacity: Number(e.target.value) })}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={gateModalOpen}
        onClose={() => setGateModalOpen(false)}
        onSubmit={handleSaveGate}
        busy={saving}
        error={modalErr}
        submitLabelAr="حفظ البوابة"
        submitLabelEn="Save Gate"
        title={isAr ? "إضافة بوابة / نقطة تفتيش أمنية" : "Add Security Gate / Checkpoint"}
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رمز البوابة" : "Gate Code"}</label>
              <input
                required
                dir="ltr"
                value={gateForm.gate_code}
                onChange={(e) => setGateForm((p) => ({ ...p, gate_code: e.target.value }))}
                placeholder="GATE-EXAM-2"
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "نوع البوابة" : "Gate Type"}</label>
              <select
                value={gateForm.gate_type}
                onChange={(e) => setGateForm((p) => ({ ...p, gate_type: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                {Object.entries(GATE_TYPE_META).map(([k, v]) => (
                  <option key={k} value={k}>
                    {isAr ? v.ar : v.en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</label>
              <input
                required
                value={gateForm.name_ar}
                onChange={(e) => setGateForm((p) => ({ ...p, name_ar: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</label>
              <input
                required
                dir="ltr"
                value={gateForm.name_en}
                onChange={(e) => setGateForm((p) => ({ ...p, name_en: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "القاعة المرتبطة (اختياري)" : "Linked Room (Optional)"}</label>
              <select
                value={gateForm.room_id}
                onChange={(e) => setGateForm((p) => ({ ...p, room_id: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— بوابة حرم عامة —" : "— Campus-Wide Gate —"}</option>
                {rooms.map((r) => (
                  <option key={r.id} value={r.id}>
                    [{r.room_code}] {isAr ? r.name_ar : r.name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "وقت نهاية الدوام (HH:MM)" : "Dismissal Time (HH:MM)"}</label>
              <input
                dir="ltr"
                value={gateForm.school_day_end_local_time}
                onChange={(e) => setGateForm((p) => ({ ...p, school_day_end_local_time: e.target.value }))}
                placeholder="13:30"
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={passModalOpen}
        onClose={() => setPassModalOpen(false)}
        onSubmit={handleCreatePass}
        busy={saving}
        error={modalErr}
        submitLabelAr="إصدار البطاقة الموقّعة"
        submitLabelEn="Issue Signed Pass"
        title={isAr ? "إصدار بطاقة ذكية / تصريح خروج / تصريح اختبار" : "Issue Smart Pass / Exam Permit / Early-Exit"}
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "نوع التصريح" : "Pass Type"}</label>
              <select
                value={passForm.subject_type}
                onChange={(e) => setPassForm((p) => ({ ...p, subject_type: e.target.value as typeof passForm.subject_type }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="STUDENT">{isAr ? "بطاقة طالب / تصريح قاعة اختبار" : "Student ID / Exam Permit"}</option>
                {showEarlyExitWorkflow && (
                  <option value="EARLY_EXIT">{isAr ? "تصريح خروج مبكر إلكتروني" : "Digital Early-Exit Pass"}</option>
                )}
                <option value="STAFF">{isAr ? "بطاقة موظف / عضو هيئة تدريس" : "Faculty / Staff Badge"}</option>
                <option value="VEHICLE">{isAr ? "تصريح مركبة" : "Vehicle Permit"}</option>
              </select>
            </div>
            {(passForm.subject_type === "STUDENT" || passForm.subject_type === "EARLY_EXIT") && (
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الطالب" : "Student"}</label>
                <select
                  required
                  value={passForm.student_id}
                  onChange={(e) => setPassForm((p) => ({ ...p, student_id: e.target.value }))}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "اختر الطالب" : "Select Student"}</option>
                  {students.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {passForm.subject_type === "STAFF" && (
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الموظف / عضو هيئة التدريس" : "Staff User"}</label>
                <select
                  required
                  value={passForm.user_id}
                  onChange={(e) => setPassForm((p) => ({ ...p, user_id: e.target.value }))}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "اختر الموظف" : "Select Staff"}</option>
                  {staffUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {isAr ? u.full_name_ar : u.full_name_en} ({u.username})
                    </option>
                  ))}
                </select>
              </div>
            )}
            {showExamWorkflow && passForm.subject_type === "STUDENT" && (
              <>
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "قاعة الاختبار المخصصة" : "Assigned Exam Hall"}</label>
                  <select
                    value={passForm.assigned_room_id}
                    onChange={(e) => setPassForm((p) => ({ ...p, assigned_room_id: e.target.value }))}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "— بدون تخصيص قاعة —" : "— None —"}</option>
                    {rooms.map((r) => (
                      <option key={r.id} value={r.id}>
                        [{r.room_code}] {isAr ? r.name_ar : r.name_en}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "رقم المقعد" : "Seat Number"}</label>
                  <input
                    dir="ltr"
                    value={passForm.seat_number}
                    onChange={(e) => setPassForm((p) => ({ ...p, seat_number: e.target.value }))}
                    placeholder="A-14"
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
              </>
            )}
            {passForm.subject_type === "VEHICLE" && (
              <div>
                <label className="mb-1 block font-bold">{isAr ? "رقم لوحة المركبة" : "Vehicle Plate"}</label>
                <input
                  required
                  dir="ltr"
                  value={passForm.vehicle_plate}
                  onChange={(e) => setPassForm((p) => ({ ...p, vehicle_plate: e.target.value }))}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
            )}
            <div className="sm:col-span-2">
              <label className="mb-1 block font-bold">{isAr ? "سبب / ملاحظات التصريح" : "Reason / Notes"}</label>
              <input
                value={passForm.reason_notes}
                onChange={(e) => setPassForm((p) => ({ ...p, reason_notes: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={escortModalOpen}
        onClose={() => setEscortModalOpen(false)}
        onSubmit={handleCreateEscort}
        busy={saving}
        error={modalErr}
        submitLabelAr="اعتماد المفوض"
        submitLabelEn="Save Escort"
        title={isAr ? "إضافة مفوض معتمد لاستلام الطفل" : "Register Authorized Pickup Escort"}
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block font-bold">{isAr ? "الطفل / الطالب" : "Student / Child"}</label>
              <select
                required
                value={escortForm.student_id}
                onChange={(e) => setEscortForm((p) => ({ ...p, student_id: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "اختر الطالب" : "Select Student"}</option>
                {students.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "اسم المفوض الكامل" : "Escort Full Name"}</label>
              <input
                required
                value={escortForm.full_name}
                onChange={(e) => setEscortForm((p) => ({ ...p, full_name: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "صلة القرابة" : "Relationship"}</label>
              <input
                required
                value={escortForm.relation_ar}
                onChange={(e) => setEscortForm((p) => ({ ...p, relation_ar: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رقم الهاتف" : "Phone"}</label>
              <input
                required
                dir="ltr"
                value={escortForm.phone}
                onChange={(e) => setEscortForm((p) => ({ ...p, phone: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رمز PIN السري للاستلام (4-6 أرقام)" : "Pickup PIN (4-6 digits)"}</label>
              <input
                required
                dir="ltr"
                pattern="\d{4,6}"
                maxLength={6}
                value={escortForm.pickup_pin}
                onChange={(e) => setEscortForm((p) => ({ ...p, pickup_pin: e.target.value }))}
                placeholder="4829"
                className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={visitorModalOpen}
        onClose={() => setVisitorModalOpen(false)}
        onSubmit={handleCheckInVisitor}
        busy={saving}
        error={modalErr}
        submitLabelAr="تسجيل الدخول"
        submitLabelEn="Check In"
        title={isAr ? "تسجيل دخول زائر وإصدار تصريح QR" : "Check-In Campus Visitor"}
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "اسم الزائر" : "Visitor Name"}</label>
              <input
                required
                value={visitorForm.full_name}
                onChange={(e) => setVisitorForm((p) => ({ ...p, full_name: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الهاتف" : "Phone"}</label>
              <input
                required
                dir="ltr"
                value={visitorForm.phone}
                onChange={(e) => setVisitorForm((p) => ({ ...p, phone: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الفئة" : "Visitor Type"}</label>
              <select
                value={visitorForm.visitor_type}
                onChange={(e) => setVisitorForm((p) => ({ ...p, visitor_type: e.target.value as typeof visitorForm.visitor_type }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="PARENT">{isAr ? "ولي أمر" : "Parent"}</option>
                <option value="GUEST">{isAr ? "ضيف / مراجع" : "Guest"}</option>
                <option value="CONTRACTOR">{isAr ? "مقاول صيانة" : "Contractor"}</option>
                <option value="OFFICIAL">{isAr ? "مسؤول رسمي / وزارة" : "Official"}</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "رقم لوحة المركبة (اختياري)" : "Vehicle Plate"}</label>
              <input
                dir="ltr"
                value={visitorForm.vehicle_plate}
                onChange={(e) => setVisitorForm((p) => ({ ...p, vehicle_plate: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block font-bold">{isAr ? "الغرض من الزيارة" : "Purpose of Visit"}</label>
              <input
                required
                value={visitorForm.purpose}
                onChange={(e) => setVisitorForm((p) => ({ ...p, purpose: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <CrudModal
        open={incidentModalOpen}
        onClose={() => setIncidentModalOpen(false)}
        onSubmit={handleCreateIncident}
        busy={saving}
        error={modalErr}
        submitLabelAr="حفظ البلاغ"
        submitLabelEn="Submit Incident"
        title={isAr ? "تسجيل بلاغ أمني جديد" : "Report Security Incident"}
        isAr={isAr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold">{isAr ? "الخطورة" : "Severity"}</label>
              <select
                value={incidentForm.severity}
                onChange={(e) => setIncidentForm((p) => ({ ...p, severity: e.target.value as typeof incidentForm.severity }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
                <option value="CRITICAL">CRITICAL</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold">{isAr ? "البوابة المرتبطة" : "Related Gate"}</label>
              <select
                value={incidentForm.gate_id}
                onChange={(e) => setIncidentForm((p) => ({ ...p, gate_id: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— عام —" : "— General —"}</option>
                {gates.map((g) => (
                  <option key={g.id} value={g.id}>
                    {isAr ? g.name_ar : g.name_en}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block font-bold">{isAr ? "عنوان البلاغ" : "Incident Title"}</label>
              <input
                required
                value={incidentForm.title}
                onChange={(e) => setIncidentForm((p) => ({ ...p, title: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block font-bold">{isAr ? "التفاصيل" : "Description"}</label>
              <textarea
                rows={3}
                value={incidentForm.description}
                onChange={(e) => setIncidentForm((p) => ({ ...p, description: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        onCancel={() => setDeleting(null)}
        onConfirm={async () => {
          if (!deleting) return;
          await clientApiFetch(deleting.url, { method: "DELETE", locale });
          setDeleting(null);
          await loadAll();
        }}
      />
    </div>
  );
}

export default CampusFacilitiesAndSecurityHub;
