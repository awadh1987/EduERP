"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { downloadBulkBinary } from "@/components/shared/CrudPrimitives";

type CampusTab = "transport" | "library" | "dorms" | "clinic";

interface StudentOption {
  id: string;
  admission_no: string;
  full_name_ar: string;
  full_name_en: string;
  gender?: string | null;
  status: string;
  has_severe_allergy_badge?: boolean;
}

interface BuildingOption {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
}

interface OverviewData {
  sector: {
    institution_type: string;
    show_dorms: boolean;
    hub_title_ar: string;
    hub_title_en: string;
    transport_label_ar: string;
    transport_label_en: string;
    library_label_ar: string;
    library_label_en: string;
    dorms_label_ar: string;
    dorms_label_en: string;
    clinic_label_ar: string;
    clinic_label_en: string;
  };
  tenant_slug: string;
  capabilities: {
    can_manage_transport: boolean;
    can_manage_library: boolean;
    can_manage_dorms: boolean;
    can_view_clinic: boolean;
    can_manage_clinic: boolean;
  };
  kpis: {
    active_routes: number;
    active_transport_riders: number;
    boarding_scans_24h: number;
    total_barcodes: number;
    checked_out_barcodes: number;
    open_circulation_loans: number;
    open_dorm_rooms: number;
    occupied_dorm_beds: number;
    total_dorm_beds: number;
    health_profiles_count: number | null;
    severe_allergy_alerts_count: number | null;
    clinic_encounters_30d: number | null;
  };
  students: StudentOption[];
  buildings: BuildingOption[];
}

interface TransportRoute {
  id: string;
  route_code: string;
  name_ar: string;
  name_en: string;
  vehicle_plate: string | null;
  driver_name: string | null;
  driver_phone: string | null;
  capacity: number;
  monthly_fee: number;
  stops_json: string[];
  is_active: boolean;
  active_riders_count?: number;
  scans_24h?: number;
}

interface TransportAssignment {
  id: string;
  route_id: string;
  student_id: string;
  route_code: string;
  route_name_ar: string;
  route_name_en: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  pickup_stop: string | null;
  dropoff_stop: string | null;
  direction_scope: string;
  balance_due: number;
  status: string;
}

interface BoardingLogItem {
  id: string;
  route_code: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  direction: string;
  stop_name: string | null;
  client_event_uuid: string | null;
  scanned_at: string | null;
}

interface LibraryBarcodeItem {
  id: string;
  barcode: string;
  title_ar: string;
  title_en: string;
  call_number: string | null;
  status: "AVAILABLE" | "CHECKED_OUT" | "LOST" | "DAMAGED";
  active_loan_id?: string | null;
  borrower_name_ar?: string | null;
  borrower_name_en?: string | null;
  active_due_at?: string | null;
}

interface LibraryLoanItem {
  id: string;
  barcode: string;
  title_ar: string;
  title_en: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  checked_out_at: string | null;
  due_at: string | null;
  returned_at: string | null;
  fine_amount: number;
  fine_paid: boolean;
  status: "ACTIVE" | "RETURNED" | "OVERDUE" | "LOST";
}

interface DormRoomItem {
  id: string;
  building_id: string | null;
  building_name_ar?: string | null;
  building_name_en?: string | null;
  room_code: string;
  name_ar: string | null;
  name_en: string | null;
  gender_policy: "MALE_ONLY" | "FEMALE_ONLY" | "COED";
  bed_capacity: number;
  occupied_beds: number;
  term_fee: number;
  status: "OPEN" | "FULL" | "MAINTENANCE";
}

interface DormAllocationItem {
  id: string;
  dorm_room_id: string;
  room_code: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  bed_label: string;
  key_issued: boolean;
  key_returned: boolean;
  fee_due: number;
  fee_paid: boolean;
  status: "ACTIVE" | "CHECKED_OUT";
  allocated_at: string | null;
  checked_out_at: string | null;
}

interface HealthProfileItem {
  id: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  blood_type: string | null;
  allergies_summary: string | null;
  severe_allergy_flag: boolean;
  chronic_conditions: string | null;
  emergency_notes: string | null;
  emergency_contact_phone: string | null;
  updated_at: string | null;
}

interface ClinicEncounterItem {
  id: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  encounter_type: "VISIT" | "ALLERGY_ALERT" | "FIRST_AID" | "MEDICATION_ADMIN";
  chief_complaint: string;
  treatment_notes: string | null;
  referral_required: boolean;
  parent_notified: boolean;
  recorded_at: string | null;
}

interface StudentClinicSummary {
  student: StudentOption;
  severe_allergy_alert: boolean;
  health_profile: HealthProfileItem | null;
  encounters: ClinicEncounterItem[];
}

function extractErr(err: unknown, isAr: boolean): string {
  if (err && typeof err === "object") {
    const e = err as { detail?: unknown; message?: string };
    if (e.detail && typeof e.detail === "object") {
      const d = e.detail as { message_ar?: string; message_en?: string };
      if (isAr && d.message_ar) return d.message_ar;
      if (!isAr && d.message_en) return d.message_en;
      return d.message_ar || d.message_en || JSON.stringify(d);
    }
    if (typeof e.detail === "string") return e.detail;
    if (e.message) return e.message;
  }
  return isAr ? "تعذر إتمام العملية." : "Request failed.";
}

export function CampusServicesHub() {
  const { isAr, dir } = useLocale();
  const [activeTab, setActiveTab] = useState<CampusTab>("transport");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [routes, setRoutes] = useState<TransportRoute[]>([]);
  const [assignments, setAssignments] = useState<TransportAssignment[]>([]);
  const [boardingLogs, setBoardingLogs] = useState<BoardingLogItem[]>([]);
  const [barcodes, setBarcodes] = useState<LibraryBarcodeItem[]>([]);
  const [loans, setLoans] = useState<LibraryLoanItem[]>([]);
  const [dormRooms, setDormRooms] = useState<DormRoomItem[]>([]);
  const [dormAllocations, setDormAllocations] = useState<DormAllocationItem[]>([]);
  const [healthProfiles, setHealthProfiles] = useState<HealthProfileItem[]>([]);
  const [encounters, setEncounters] = useState<ClinicEncounterItem[]>([]);
  const [selectedSummary, setSelectedSummary] = useState<StudentClinicSummary | null>(null);

  // Persisted draft for Transport Route creation
  const routeDraft = usePersistedFormDraft("p13_transport_route_form", {
    route_code: "",
    name_ar: "",
    name_en: "",
    vehicle_plate: "",
    driver_name: "",
    driver_phone: "",
    capacity: 30,
    monthly_fee: 0,
    stops_csv: "",
  });

  // Transport Assignment & Boarding scan states
  const [assignForm, setAssignForm] = useState({
    route_id: "",
    student_id: "",
    pickup_stop: "",
    dropoff_stop: "",
    direction_scope: "BOTH",
    balance_due: 0,
  });
  const [scanForm, setScanForm] = useState({
    route_id: "",
    student_id: "",
    direction: "BOARD" as "BOARD" | "ALIGHT",
    stop_name: "",
    client_event_uuid: "",
  });

  // Library states
  const barcodeDraft = usePersistedFormDraft("p13_library_barcode_form", {
    barcode: "",
    title_ar: "",
    title_en: "",
    call_number: "",
  });
  const [checkoutForm, setCheckoutForm] = useState({
    barcode: "",
    student_id: "",
    due_days: 14,
  });
  const [returnForm, setReturnForm] = useState({
    barcode: "",
    fine_amount: 0,
    settle_fine: false,
    mark_lost: false,
  });

  // Dorm states
  const [dormRoomForm, setDormRoomForm] = useState({
    building_id: "",
    room_code: "",
    name_ar: "",
    name_en: "",
    gender_policy: "MALE_ONLY" as "MALE_ONLY" | "FEMALE_ONLY" | "COED",
    bed_capacity: 2,
    term_fee: 45000,
  });
  const [dormAllocForm, setDormAllocForm] = useState({
    dorm_room_id: "",
    student_id: "",
    bed_label: "A1",
    fee_paid: false,
  });

  // Clinic states
  const [profileForm, setProfileForm] = useState({
    student_id: "",
    blood_type: "O+",
    allergies_summary: "",
    severe_allergy_flag: false,
    chronic_conditions: "",
    emergency_contact_phone: "",
    emergency_notes: "",
  });
  const [encounterForm, setEncounterForm] = useState({
    student_id: "",
    encounter_type: "VISIT" as "VISIT" | "ALLERGY_ALERT" | "FIRST_AID" | "MEDICATION_ADMIN",
    chief_complaint: "",
    treatment_notes: "",
    referral_required: false,
    parent_notified: false,
  });

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const ov = await clientApiFetch<OverviewData>("/api/v1/campus-services/overview");
      setOverview(ov);

      const [rt, asg, bl, bc, ln, dr, da] = await Promise.all([
        clientApiFetch<{ items: TransportRoute[] }>("/api/v1/campus-services/transport/routes"),
        clientApiFetch<{ items: TransportAssignment[] }>("/api/v1/campus-services/transport/assignments"),
        clientApiFetch<{ items: BoardingLogItem[] }>("/api/v1/campus-services/transport/boarding-logs?limit=50"),
        clientApiFetch<{ items: LibraryBarcodeItem[] }>("/api/v1/campus-services/library/barcodes"),
        clientApiFetch<{ items: LibraryLoanItem[] }>("/api/v1/campus-services/library/loans"),
        clientApiFetch<{ items: DormRoomItem[] }>("/api/v1/campus-services/dorms/rooms"),
        clientApiFetch<{ items: DormAllocationItem[] }>("/api/v1/campus-services/dorms/allocations"),
      ]);
      setRoutes(rt.items || []);
      setAssignments(asg.items || []);
      setBoardingLogs(bl.items || []);
      setBarcodes(bc.items || []);
      setLoans(ln.items || []);
      setDormRooms(dr.items || []);
      setDormAllocations(da.items || []);

      if (ov.capabilities.can_view_clinic) {
        const [hp, enc] = await Promise.all([
          clientApiFetch<{ items: HealthProfileItem[] }>("/api/v1/campus-services/clinic/profiles"),
          clientApiFetch<{ items: ClinicEncounterItem[] }>("/api/v1/campus-services/clinic/encounters"),
        ]);
        setHealthProfiles(hp.items || []);
        setEncounters(enc.items || []);
      } else {
        setHealthProfiles([]);
        setEncounters([]);
      }
    } catch (err) {
      setErrorMsg(extractErr(err, isAr));
    } finally {
      setLoading(false);
    }
  }, [isAr]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const showDorms = overview?.sector?.show_dorms ?? false;
  useEffect(() => {
    if (!showDorms && activeTab === "dorms") {
      setActiveTab("transport");
    }
  }, [showDorms, activeTab]);

  const tabs = useMemo(() => {
    const list: Array<{ id: CampusTab; label: string; icon: string }> = [
      {
        id: "transport",
        icon: "🚌",
        label: isAr
          ? overview?.sector.transport_label_ar || "النقل والحافلات"
          : overview?.sector.transport_label_en || "Transport & Boarding",
      },
      {
        id: "library",
        icon: "📚",
        label: isAr
          ? overview?.sector.library_label_ar || "المكتبة والباركود"
          : overview?.sector.library_label_en || "Barcode Library",
      },
    ];
    if (showDorms) {
      list.push({
        id: "dorms",
        icon: "🛏️",
        label: isAr
          ? overview?.sector.dorms_label_ar || "السكن الطلابي"
          : overview?.sector.dorms_label_en || "University Dorms",
      });
    }
    list.push({
      id: "clinic",
      icon: "🩺",
      label: isAr
        ? overview?.sector.clinic_label_ar || "العيادة الصحية"
        : overview?.sector.clinic_label_en || "Clinic & Allergies",
    });
    return list;
  }, [isAr, overview, showDorms]);

  const runAction = async (fn: () => Promise<void>, successMsg: string) => {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      await fn();
      setNotice(successMsg);
      await refreshAll();
    } catch (err) {
      setErrorMsg(extractErr(err, isAr));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateRoute = async (e: React.FormEvent) => {
    e.preventDefault();
    const v = routeDraft.values;
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/transport/routes", {
          method: "POST",
          body: JSON.stringify({
            route_code: v.route_code,
            name_ar: v.name_ar,
            name_en: v.name_en,
            vehicle_plate: v.vehicle_plate || null,
            driver_name: v.driver_name || null,
            driver_phone: v.driver_phone || null,
            capacity: Number(v.capacity || 30),
            monthly_fee: Number(v.monthly_fee || 0),
            stops: v.stops_csv
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          }),
        });
        routeDraft.clearDraft();
      },
      isAr ? "تم إنشاء خط النقل بنجاح." : "Transport route created.",
    );
  };

  const handleAssignStudent = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/transport/assignments", {
          method: "POST",
          body: JSON.stringify({
            route_id: assignForm.route_id,
            student_id: assignForm.student_id,
            pickup_stop: assignForm.pickup_stop || null,
            dropoff_stop: assignForm.dropoff_stop || null,
            direction_scope: assignForm.direction_scope,
            balance_due: Number(assignForm.balance_due || 0),
          }),
        });
      },
      isAr ? "تم تعيين الطالب على الحافلة." : "Student assigned to transport route.",
    );
  };

  const handleBoardingScan = async (e: React.FormEvent) => {
    e.preventDefault();
    const uuid =
      scanForm.client_event_uuid.trim() ||
      `scan-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/transport/boarding-scans", {
          method: "POST",
          body: JSON.stringify({
            route_id: scanForm.route_id,
            student_id: scanForm.student_id,
            direction: scanForm.direction,
            stop_name: scanForm.stop_name || null,
            client_event_uuid: uuid,
          }),
        });
        setScanForm((prev) => ({ ...prev, client_event_uuid: "" }));
      },
      isAr ? "تم تسجيل مسح الصعود/النزول بنجاح." : "Boarding scan recorded.",
    );
  };

  const handleDownloadManifest = async (route: TransportRoute) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await downloadBulkBinary(
        `/api/v1/campus-services/transport/routes/${route.id}/manifest.pdf?locale=${isAr ? "ar" : "en"}`,
        {
          method: "GET",
          locale: isAr ? "ar" : "en",
          fallbackFilename: `transport_manifest_${route.route_code}.pdf`,
        },
      );
      setNotice(isAr ? "تم تنزيل كشف الحافلة PDF." : "Route manifest PDF downloaded.");
    } catch (err) {
      setErrorMsg(extractErr(err, isAr));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateBarcode = async (e: React.FormEvent) => {
    e.preventDefault();
    const v = barcodeDraft.values;
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/library/barcodes", {
          method: "POST",
          body: JSON.stringify({
            barcode: v.barcode,
            title_ar: v.title_ar,
            title_en: v.title_en,
            call_number: v.call_number || null,
          }),
        });
        barcodeDraft.clearDraft();
      },
      isAr ? "تم تسجيل باركود الكتاب في المكتبة." : "Library barcode registered.",
    );
  };

  const handleLibraryCheckout = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/library/loans/checkout", {
          method: "POST",
          body: JSON.stringify({
            barcode: checkoutForm.barcode,
            student_id: checkoutForm.student_id,
            due_days: Number(checkoutForm.due_days || 14),
            client_event_uuid: `chk-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          }),
        });
        setCheckoutForm((p) => ({ ...p, barcode: "" }));
      },
      isAr ? "تم إعارة النسخة بالباركود (مربوطة بإخلاء الطرف P12)." : "Barcode checked out (linked to P12 clearance).",
    );
  };

  const handleLibraryReturn = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/library/loans/return", {
          method: "POST",
          body: JSON.stringify({
            barcode: returnForm.barcode,
            fine_amount: Number(returnForm.fine_amount || 0),
            settle_fine: returnForm.settle_fine,
            mark_lost: returnForm.mark_lost,
            client_event_uuid: `ret-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          }),
        });
        setReturnForm({ barcode: "", fine_amount: 0, settle_fine: false, mark_lost: false });
      },
      isAr ? "تم استلام الكتاب وتحديث حالة المكتبة." : "Library return processed.",
    );
  };

  const handleSettleFine = async (loanId: string) => {
    await runAction(
      async () => {
        await clientApiFetch(`/api/v1/campus-services/library/loans/${loanId}/settle-fine`, {
          method: "POST",
        });
      },
      isAr ? "تم تسوية غرامة المكتبة بنجاح." : "Library fine settled.",
    );
  };

  const handleCreateDormRoom = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/dorms/rooms", {
          method: "POST",
          body: JSON.stringify({
            building_id: dormRoomForm.building_id || null,
            room_code: dormRoomForm.room_code,
            name_ar: dormRoomForm.name_ar || dormRoomForm.room_code,
            name_en: dormRoomForm.name_en || dormRoomForm.room_code,
            gender_policy: dormRoomForm.gender_policy,
            bed_capacity: Number(dormRoomForm.bed_capacity || 2),
            term_fee: Number(dormRoomForm.term_fee || 0),
          }),
        });
        setDormRoomForm((p) => ({ ...p, room_code: "", name_ar: "", name_en: "" }));
      },
      isAr ? "تم إضافة غرفة السكن الجامعي." : "Dormitory room created.",
    );
  };

  const handleAllocateDorm = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/dorms/allocations", {
          method: "POST",
          body: JSON.stringify({
            dorm_room_id: dormAllocForm.dorm_room_id,
            student_id: dormAllocForm.student_id,
            bed_label: dormAllocForm.bed_label,
            fee_paid: dormAllocForm.fee_paid,
          }),
        });
      },
      isAr ? "تم تسكين الطالب وإصدار مفتاح الغرفة." : "Student allocated to dorm room.",
    );
  };

  const handleCheckoutDorm = async (allocId: string) => {
    await runAction(
      async () => {
        await clientApiFetch(`/api/v1/campus-services/dorms/allocations/${allocId}/checkout`, {
          method: "POST",
          body: JSON.stringify({ key_returned: true, fee_paid: true }),
        });
      },
      isAr ? "تم إخلاء السكن واستلام المفتاح بنجاح." : "Dormitory checkout & key return completed.",
    );
  };

  const handleSaveHealthProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profileForm.student_id) return;
    await runAction(
      async () => {
        await clientApiFetch(
          `/api/v1/campus-services/clinic/students/${profileForm.student_id}/profile`,
          {
            method: "PUT",
            body: JSON.stringify({
              blood_type: profileForm.blood_type || null,
              allergies_summary: profileForm.allergies_summary || null,
              severe_allergy_flag: profileForm.severe_allergy_flag,
              chronic_conditions: profileForm.chronic_conditions || null,
              emergency_contact_phone: profileForm.emergency_contact_phone || null,
              emergency_notes: profileForm.emergency_notes || null,
            }),
          },
        );
      },
      isAr ? "تم حفظ الملف الصحي وتنبيهات الحساسية." : "Student health profile saved.",
    );
  };

  const handleLogEncounter = async (e: React.FormEvent) => {
    e.preventDefault();
    await runAction(
      async () => {
        await clientApiFetch("/api/v1/campus-services/clinic/encounters", {
          method: "POST",
          body: JSON.stringify(encounterForm),
        });
        setEncounterForm((p) => ({ ...p, chief_complaint: "", treatment_notes: "" }));
      },
      isAr ? "تم تسجيل زيارة العيادة بنجاح." : "Clinic encounter logged.",
    );
  };

  const handleLoadClinicSummary = async (studentId: string) => {
    if (!studentId) return;
    try {
      const data = await clientApiFetch<StudentClinicSummary>(
        `/api/v1/campus-services/clinic/students/${studentId}/summary`,
      );
      setSelectedSummary(data);
    } catch (err) {
      setErrorMsg(extractErr(err, isAr));
    }
  };

  const students = overview?.students || [];

  return (
    <div dir={dir} className="space-y-5">
      {/* Header Banner */}
      <div className="rounded-2xl border border-indigo-200/70 bg-gradient-to-br from-indigo-50 via-white to-teal-50/70 p-5 shadow-sm dark:border-indigo-500/20 dark:from-slate-900 dark:via-slate-900 dark:to-indigo-950/30">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
              {isAr ? "الخدمات الطلابية والميدانية الموحدة — المرحلة P13" : "Unified Campus Services — Phase P13"}
            </div>
            <h2 className="mt-1 text-lg font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? overview?.sector.hub_title_ar || "الخدمات الجامعية والمدرسية (النقل والمكتبة والسكن والعيادة)"
                : overview?.sector.hub_title_en || "Transport, Barcode Library, Dorms & Clinic"}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => void refreshAll()}
            disabled={loading || busy}
            className="rounded-xl border border-indigo-200 bg-white px-3.5 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50 dark:border-white/15 dark:bg-slate-800 dark:text-indigo-300"
          >
            {isAr ? "تحديث البيانات" : "Refresh"}
          </button>
        </div>

        {/* KPI Cards */}
        {overview && (
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200/80 bg-white/90 p-3 dark:border-white/10 dark:bg-slate-950/60">
              <div className="text-[11px] text-slate-500">{isAr ? "خطوط النقل / الركاب النشطون" : "Active Routes / Riders"}</div>
              <div className="mt-1 text-xl font-black text-indigo-700 dark:text-indigo-300">
                {overview.kpis.active_routes} / {overview.kpis.active_transport_riders}
              </div>
              <div className="text-[11px] text-slate-400">
                {isAr ? `${overview.kpis.boarding_scans_24h} مسح خلال 24 ساعة` : `${overview.kpis.boarding_scans_24h} scans (24h)`}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200/80 bg-white/90 p-3 dark:border-white/10 dark:bg-slate-950/60">
              <div className="text-[11px] text-slate-500">{isAr ? "الباركود / الإعارات المفتوحة" : "Barcodes / Open Loans"}</div>
              <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-300">
                {overview.kpis.total_barcodes} / {overview.kpis.open_circulation_loans}
              </div>
              <div className="text-[11px] text-slate-400">
                {isAr ? "مرتبطة تلقائياً بإخلاء الطرف P12" : "Auto-wired to P12 Clearance"}
              </div>
            </div>
            {showDorms && (
              <div className="rounded-xl border border-slate-200/80 bg-white/90 p-3 dark:border-white/10 dark:bg-slate-950/60">
                <div className="text-[11px] text-slate-500">{isAr ? "إشغال السكن الطلابي" : "Dorm Bed Occupancy"}</div>
                <div className="mt-1 text-xl font-black text-teal-700 dark:text-teal-300">
                  {overview.kpis.occupied_dorm_beds} / {overview.kpis.total_dorm_beds}
                </div>
                <div className="text-[11px] text-slate-400">
                  {isAr ? `${overview.kpis.open_dorm_rooms} غرفة نشطة` : `${overview.kpis.open_dorm_rooms} active rooms`}
                </div>
              </div>
            )}
            <div className="rounded-xl border border-slate-200/80 bg-white/90 p-3 dark:border-white/10 dark:bg-slate-950/60">
              <div className="text-[11px] text-slate-500">{isAr ? "العيادة وتنبيهات الحساسية" : "Clinic & Severe Allergies"}</div>
              <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-300">
                {overview.capabilities.can_view_clinic
                  ? `${overview.kpis.severe_allergy_alerts_count ?? 0} / ${overview.kpis.clinic_encounters_30d ?? 0}`
                  : "🔒 RBAC"}
              </div>
              <div className="text-[11px] text-slate-400">
                {overview.capabilities.can_view_clinic
                  ? isAr
                    ? "تنبيهات حساسية شديدة / زيارات (30 يوم)"
                    : "Severe alerts / 30d visits"
                  : isAr
                    ? "محمي بصلاحية العيادة"
                    : "Clinic RBAC protected"}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
              activeTab === t.id
                ? "bg-indigo-600 text-white shadow-sm"
                : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-900 dark:text-slate-200"
            }`}
          >
            <span className="me-1.5">{t.icon}</span>
            {t.label}
          </button>
        ))}
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* TAB 1: TRANSPORT & BUS BOARDING */}
      {activeTab === "transport" && (
        <div className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-2">
            {/* Route Form with persisted draft */}
            <form
              onSubmit={handleCreateRoute}
              className="space-y-3 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold text-slate-900 dark:text-white">
                {isAr ? "🚌 إضافة خط حافلة / مسار نقل" : "🚌 Create Bus Route"}
              </div>
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={routeDraft.hasRestoredDraft}
                isDirty={routeDraft.isDirty}
                lastSavedAt={routeDraft.lastSavedAt}
                onReset={() => routeDraft.clearDraft()}
              />
              <div className="grid gap-2.5 sm:grid-cols-2">
                <input
                  required
                  value={routeDraft.values.route_code}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, route_code: e.target.value })}
                  placeholder={isAr ? "رمز الخط (مثل BUS-01)" : "Route Code (e.g. BUS-01)"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  value={routeDraft.values.vehicle_plate}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, vehicle_plate: e.target.value })}
                  placeholder={isAr ? "رقم اللوحة" : "Vehicle Plate"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  required
                  dir="rtl"
                  value={routeDraft.values.name_ar}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, name_ar: e.target.value })}
                  placeholder={isAr ? "اسم الخط (عربي)" : "Route Name (AR)"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  required
                  value={routeDraft.values.name_en}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, name_en: e.target.value })}
                  placeholder={isAr ? "اسم الخط (إنجليزي)" : "Route Name (EN)"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  value={routeDraft.values.driver_name}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, driver_name: e.target.value })}
                  placeholder={isAr ? "اسم السائق" : "Driver Name"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  value={routeDraft.values.driver_phone}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, driver_phone: e.target.value })}
                  placeholder={isAr ? "هاتف السائق" : "Driver Phone"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={1}
                  value={routeDraft.values.capacity}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, capacity: Number(e.target.value) })}
                  placeholder={isAr ? "السعة" : "Capacity"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  value={routeDraft.values.monthly_fee}
                  onChange={(e) => routeDraft.setValues({ ...routeDraft.values, monthly_fee: Number(e.target.value) })}
                  placeholder={isAr ? "الرسوم الشهرية" : "Monthly Fee"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <input
                value={routeDraft.values.stops_csv}
                onChange={(e) => routeDraft.setValues({ ...routeDraft.values, stops_csv: e.target.value })}
                placeholder={isAr ? "المحطات مفصولة بفاصلة (جولة حدة, الستين, البوابة)" : "Stops comma-separated"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {isAr ? "حفظ خط النقل" : "Save Route"}
              </button>
            </form>

            {/* Assign & Boarding Scan */}
            <div className="space-y-4">
              <form
                onSubmit={handleAssignStudent}
                className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
              >
                <div className="font-extrabold">{isAr ? "تسكين طالب على حافلة" : "Assign Student to Route"}</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <select
                    required
                    value={assignForm.route_id}
                    onChange={(e) => setAssignForm({ ...assignForm, route_id: e.target.value })}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- اختر الخط --" : "-- Select Route --"}</option>
                    {routes.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.route_code} · {isAr ? r.name_ar : r.name_en}
                      </option>
                    ))}
                  </select>
                  <select
                    required
                    value={assignForm.student_id}
                    onChange={(e) => setAssignForm({ ...assignForm, student_id: e.target.value })}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- اختر الطالب --" : "-- Select Student --"}</option>
                    {students.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en}
                      </option>
                    ))}
                  </select>
                  <input
                    value={assignForm.pickup_stop}
                    onChange={(e) => setAssignForm({ ...assignForm, pickup_stop: e.target.value })}
                    placeholder={isAr ? "محطة الصعود" : "Pickup Stop"}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    value={assignForm.dropoff_stop}
                    onChange={(e) => setAssignForm({ ...assignForm, dropoff_stop: e.target.value })}
                    placeholder={isAr ? "محطة النزول" : "Dropoff Stop"}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-teal-600 px-4 py-2 font-bold text-white hover:bg-teal-700 disabled:opacity-50"
                >
                  {isAr ? "تعيين الطالب" : "Assign Rider"}
                </button>
              </form>

              <form
                onSubmit={handleBoardingScan}
                className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
              >
                <div className="font-extrabold">
                  {isAr ? "📡 مسح صعود / نزول الحافلة (Idempotent)" : "📡 Bus Boarding / Alighting Scan"}
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  <select
                    required
                    value={scanForm.route_id}
                    onChange={(e) => setScanForm({ ...scanForm, route_id: e.target.value })}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- الخط --" : "-- Route --"}</option>
                    {routes.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.route_code}
                      </option>
                    ))}
                  </select>
                  <select
                    required
                    value={scanForm.student_id}
                    onChange={(e) => setScanForm({ ...scanForm, student_id: e.target.value })}
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- الطالب --" : "-- Student --"}</option>
                    {students.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en}
                      </option>
                    ))}
                  </select>
                  <select
                    value={scanForm.direction}
                    onChange={(e) =>
                      setScanForm({ ...scanForm, direction: e.target.value as "BOARD" | "ALIGHT" })
                    }
                    className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="BOARD">{isAr ? "صعود (BOARD)" : "BOARD"}</option>
                    <option value="ALIGHT">{isAr ? "نزول (ALIGHT)" : "ALIGHT"}</option>
                  </select>
                </div>
                <div className="flex flex-wrap gap-2">
                  <input
                    value={scanForm.stop_name}
                    onChange={(e) => setScanForm({ ...scanForm, stop_name: e.target.value })}
                    placeholder={isAr ? "اسم المحطة" : "Stop Name"}
                    className="flex-1 rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <button
                    type="submit"
                    disabled={busy}
                    className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {isAr ? "تسجيل المسح" : "Record Scan"}
                  </button>
                </div>
              </form>
            </div>
          </div>

          {/* Routes Roster & Manifest PDF */}
          <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
            <div className="mb-3 font-extrabold">
              {isAr ? `خطوط النقل النشطة (${routes.length})` : `Transport Routes (${routes.length})`}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-start">
                <thead className="border-b text-[11px] text-slate-500 dark:border-white/10">
                  <tr>
                    <th className="py-2">{isAr ? "الرمز" : "Code"}</th>
                    <th className="py-2">{isAr ? "الخط" : "Route"}</th>
                    <th className="py-2">{isAr ? "السائق / اللوحة" : "Driver / Plate"}</th>
                    <th className="py-2">{isAr ? "الإشغال" : "Riders"}</th>
                    <th className="py-2">{isAr ? "الرسوم" : "Fee"}</th>
                    <th className="py-2">{isAr ? "كشف PDF" : "Manifest"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/10">
                  {routes.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2 font-mono font-bold">{r.route_code}</td>
                      <td className="py-2 font-semibold">{isAr ? r.name_ar : r.name_en}</td>
                      <td className="py-2 text-slate-500">
                        {r.driver_name || "—"} · {r.vehicle_plate || "—"}
                      </td>
                      <td className="py-2">
                        {r.active_riders_count ?? 0} / {r.capacity}
                      </td>
                      <td className="py-2 font-mono">{r.monthly_fee.toLocaleString()}</td>
                      <td className="py-2">
                        <button
                          type="button"
                          onClick={() => void handleDownloadManifest(r)}
                          className="rounded-lg border border-indigo-200 px-2.5 py-1 font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:text-indigo-300"
                        >
                          PDF
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Assignments & Recent Boarding Logs */}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">
                {isAr ? `الطلاب المسجلون بالنقل (${assignments.length})` : `Assigned Riders (${assignments.length})`}
              </div>
              <div className="max-h-60 space-y-1.5 overflow-y-auto">
                {assignments.map((a) => (
                  <div
                    key={a.id}
                    className="flex items-center justify-between rounded-lg border p-2 dark:border-white/10"
                  >
                    <div>
                      <div className="font-bold">
                        {isAr ? a.student_name_ar : a.student_name_en} ({a.admission_no})
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {a.route_code} · {a.pickup_stop || "—"} → {a.dropoff_stop || "—"}
                      </div>
                    </div>
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                      {a.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">
                {isAr ? `سجل صعود ونزول الحافلات (${boardingLogs.length})` : `Recent Boarding Logs (${boardingLogs.length})`}
              </div>
              <div className="max-h-60 space-y-1.5 overflow-y-auto">
                {boardingLogs.map((bl) => (
                  <div
                    key={bl.id}
                    className="flex items-center justify-between rounded-lg border p-2 dark:border-white/10"
                  >
                    <div>
                      <div className="font-bold">
                        {isAr ? bl.student_name_ar : bl.student_name_en} · {bl.route_code}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {bl.stop_name || "—"} · {bl.scanned_at?.slice(0, 16).replace("T", " ")}
                      </div>
                    </div>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        bl.direction === "BOARD" || bl.direction === "PICKUP"
                          ? "bg-indigo-100 text-indigo-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {bl.direction}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: BARCODE LIBRARY */}
      {activeTab === "library" && (
        <div className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-3">
            {/* Register Barcode */}
            <form
              onSubmit={handleCreateBarcode}
              className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold">{isAr ? "📚 تسجيل باركود نسخة جديدة" : "📚 Register Library Barcode"}</div>
              <input
                required
                value={barcodeDraft.values.barcode}
                onChange={(e) => barcodeDraft.setValues({ ...barcodeDraft.values, barcode: e.target.value })}
                placeholder={isAr ? "الباركود (مثل BC-2026-01)" : "Barcode (e.g. BC-2026-01)"}
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                required
                dir="rtl"
                value={barcodeDraft.values.title_ar}
                onChange={(e) => barcodeDraft.setValues({ ...barcodeDraft.values, title_ar: e.target.value })}
                placeholder={isAr ? "عنوان الكتاب (عربي)" : "Book Title (AR)"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <input
                required
                value={barcodeDraft.values.title_en}
                onChange={(e) => barcodeDraft.setValues({ ...barcodeDraft.values, title_en: e.target.value })}
                placeholder={isAr ? "عنوان الكتاب (إنجليزي)" : "Book Title (EN)"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <input
                value={barcodeDraft.values.call_number}
                onChange={(e) => barcodeDraft.setValues({ ...barcodeDraft.values, call_number: e.target.value })}
                placeholder={isAr ? "رقم التصنيف (Call Number)" : "Call Number"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700"
              >
                {isAr ? "تسجيل الباركود" : "Register Barcode"}
              </button>
            </form>

            {/* Checkout */}
            <form
              onSubmit={handleLibraryCheckout}
              className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold">{isAr ? "📤 إعارة بالباركود (Checkout)" : "📤 Barcode Checkout"}</div>
              <input
                required
                value={checkoutForm.barcode}
                onChange={(e) => setCheckoutForm({ ...checkoutForm, barcode: e.target.value })}
                placeholder={isAr ? "امسح أو أدخل الباركود" : "Scan / Enter Barcode"}
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <select
                required
                value={checkoutForm.student_id}
                onChange={(e) => setCheckoutForm({ ...checkoutForm, student_id: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "-- اختر الطالب المستعير --" : "-- Select Borrower --"}</option>
                {students.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en}
                  </option>
                ))}
              </select>
              <input
                type="number"
                min={1}
                value={checkoutForm.due_days}
                onChange={(e) => setCheckoutForm({ ...checkoutForm, due_days: Number(e.target.value) })}
                placeholder={isAr ? "مدة الإعارة (أيام)" : "Loan Days"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-lg bg-amber-600 px-4 py-2 font-bold text-white hover:bg-amber-700"
              >
                {isAr ? "تأكيد الإعارة" : "Check Out Book"}
              </button>
            </form>

            {/* Return */}
            <form
              onSubmit={handleLibraryReturn}
              className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold">{isAr ? "📥 إرجاع كتاب وتسوية الغرامة" : "📥 Return Book & Fine"}</div>
              <input
                required
                value={returnForm.barcode}
                onChange={(e) => setReturnForm({ ...returnForm, barcode: e.target.value })}
                placeholder={isAr ? "الباركود المعاد" : "Returned Barcode"}
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="number"
                min={0}
                step="0.01"
                value={returnForm.fine_amount}
                onChange={(e) => setReturnForm({ ...returnForm, fine_amount: Number(e.target.value) })}
                placeholder={isAr ? "غرامة التأخير (اختياري)" : "Late Fine Amount"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={returnForm.settle_fine}
                  onChange={(e) => setReturnForm({ ...returnForm, settle_fine: e.target.checked })}
                />
                <span>{isAr ? "تم تحصيل الغرامة (فك حظر إخلاء الطرف)" : "Fine settled now"}</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={returnForm.mark_lost}
                  onChange={(e) => setReturnForm({ ...returnForm, mark_lost: e.target.checked })}
                />
                <span>{isAr ? "تسجيل النسخة كمفقودة (LOST)" : "Mark copy as LOST"}</span>
              </label>
              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-lg bg-emerald-600 px-4 py-2 font-bold text-white hover:bg-emerald-700"
              >
                {isAr ? "تأكيد الإرجاع" : "Process Return"}
              </button>
            </form>
          </div>

          {/* Barcodes & Circulation Loans Tables */}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">
                {isAr ? `فهرس الباركود (${barcodes.length})` : `Barcode Catalog (${barcodes.length})`}
              </div>
              <div className="max-h-72 space-y-1.5 overflow-y-auto">
                {barcodes.map((b) => (
                  <div
                    key={b.id}
                    className="flex items-center justify-between rounded-lg border p-2 dark:border-white/10"
                  >
                    <div>
                      <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">{b.barcode}</div>
                      <div className="font-semibold">{isAr ? b.title_ar : b.title_en}</div>
                      {b.borrower_name_ar && (
                        <div className="text-[11px] text-amber-600">
                          {isAr ? `مستعار لدى: ${b.borrower_name_ar}` : `Borrower: ${b.borrower_name_en}`}
                        </div>
                      )}
                    </div>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        b.status === "AVAILABLE"
                          ? "bg-emerald-100 text-emerald-800"
                          : b.status === "CHECKED_OUT"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {b.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">
                {isAr ? `سجل الإعارات والغرامات — مربوط بإخلاء الطرف (${loans.length})` : `Circulation Loans & P12 Holds (${loans.length})`}
              </div>
              <div className="max-h-72 space-y-1.5 overflow-y-auto">
                {loans.map((l) => (
                  <div
                    key={l.id}
                    className="flex items-center justify-between rounded-lg border p-2 dark:border-white/10"
                  >
                    <div>
                      <div className="font-bold">
                        {l.barcode} · {isAr ? l.student_name_ar : l.student_name_en}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {isAr ? l.title_ar : l.title_en} · {isAr ? "غرامة:" : "Fine:"} {l.fine_amount}{" "}
                        {l.fine_amount > 0 ? (l.fine_paid ? "✅" : "⚠️ HOLD") : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {l.fine_amount > 0 && !l.fine_paid && (
                        <button
                          type="button"
                          onClick={() => void handleSettleFine(l.id)}
                          className="rounded bg-emerald-600 px-2 py-1 text-[10px] font-bold text-white"
                        >
                          {isAr ? "سداد الغرامة" : "Settle Fine"}
                        </button>
                      )}
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                        {l.status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: UNIVERSITY DORMS */}
      {activeTab === "dorms" && showDorms && (
        <div className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-2">
            <form
              onSubmit={handleCreateDormRoom}
              className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold">{isAr ? "🛏️ إضافة غرفة سكن جامعي" : "🛏️ Create Dorm Room"}</div>
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  required
                  value={dormRoomForm.room_code}
                  onChange={(e) => setDormRoomForm({ ...dormRoomForm, room_code: e.target.value })}
                  placeholder={isAr ? "رمز الغرفة (مثل DORM-A-101)" : "Room Code"}
                  className="rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
                />
                <select
                  value={dormRoomForm.gender_policy}
                  onChange={(e) =>
                    setDormRoomForm({
                      ...dormRoomForm,
                      gender_policy: e.target.value as "MALE_ONLY" | "FEMALE_ONLY" | "COED",
                    })
                  }
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="MALE_ONLY">{isAr ? "طلاب فقط (MALE_ONLY)" : "Male Only"}</option>
                  <option value="FEMALE_ONLY">{isAr ? "طالبات فقط (FEMALE_ONLY)" : "Female Only"}</option>
                  <option value="COED">{isAr ? "مختلط / عائلي (COED)" : "Co-Ed"}</option>
                </select>
                <input
                  dir="rtl"
                  value={dormRoomForm.name_ar}
                  onChange={(e) => setDormRoomForm({ ...dormRoomForm, name_ar: e.target.value })}
                  placeholder={isAr ? "وصف الغرفة (عربي)" : "Room Name (AR)"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  value={dormRoomForm.name_en}
                  onChange={(e) => setDormRoomForm({ ...dormRoomForm, name_en: e.target.value })}
                  placeholder={isAr ? "وصف الغرفة (إنجليزي)" : "Room Name (EN)"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={1}
                  value={dormRoomForm.bed_capacity}
                  onChange={(e) => setDormRoomForm({ ...dormRoomForm, bed_capacity: Number(e.target.value) })}
                  placeholder={isAr ? "عدد الأسرّة" : "Bed Capacity"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={0}
                  value={dormRoomForm.term_fee}
                  onChange={(e) => setDormRoomForm({ ...dormRoomForm, term_fee: Number(e.target.value) })}
                  placeholder={isAr ? "رسوم الفصل" : "Term Fee"}
                  className="rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700"
              >
                {isAr ? "حفظ الغرفة" : "Save Dorm Room"}
              </button>
            </form>

            <form
              onSubmit={handleAllocateDorm}
              className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-extrabold">{isAr ? "🔑 تسكين طالب وإصدار مفتاح" : "🔑 Allocate Bed & Issue Key"}</div>
              <select
                required
                value={dormAllocForm.dorm_room_id}
                onChange={(e) => setDormAllocForm({ ...dormAllocForm, dorm_room_id: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "-- اختر الغرفة --" : "-- Select Dorm Room --"}</option>
                {dormRooms.map((rm) => (
                  <option key={rm.id} value={rm.id}>
                    {rm.room_code} ({rm.occupied_beds}/{rm.bed_capacity}) · {rm.gender_policy} · {rm.status}
                  </option>
                ))}
              </select>
              <select
                required
                value={dormAllocForm.student_id}
                onChange={(e) => setDormAllocForm({ ...dormAllocForm, student_id: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "-- اختر الطالب --" : "-- Select Student --"}</option>
                {students.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en} ({s.gender || "—"})
                  </option>
                ))}
              </select>
              <div className="flex items-center gap-3">
                <input
                  required
                  value={dormAllocForm.bed_label}
                  onChange={(e) => setDormAllocForm({ ...dormAllocForm, bed_label: e.target.value })}
                  placeholder={isAr ? "رمز السرير (A1)" : "Bed Label (A1)"}
                  className="flex-1 rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={dormAllocForm.fee_paid}
                    onChange={(e) => setDormAllocForm({ ...dormAllocForm, fee_paid: e.target.checked })}
                  />
                  <span>{isAr ? "الرسوم مدفوعة" : "Fee Paid"}</span>
                </label>
              </div>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-teal-600 px-4 py-2 font-bold text-white hover:bg-teal-700"
              >
                {isAr ? "تأكيد التسكين" : "Allocate Bed"}
              </button>
            </form>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">{isAr ? `غرف السكن (${dormRooms.length})` : `Dorm Rooms (${dormRooms.length})`}</div>
              <div className="space-y-2">
                {dormRooms.map((rm) => (
                  <div key={rm.id} className="rounded-lg border p-2.5 dark:border-white/10">
                    <div className="flex items-center justify-between">
                      <div className="font-bold">
                        {rm.room_code} · {isAr ? rm.name_ar || rm.room_code : rm.name_en || rm.room_code}
                      </div>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          rm.status === "OPEN"
                            ? "bg-emerald-100 text-emerald-800"
                            : rm.status === "FULL"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {rm.status} · {rm.occupied_beds}/{rm.bed_capacity}
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-500">
                      {rm.gender_policy} · {isAr ? "رسوم الفصل:" : "Term Fee:"} {rm.term_fee.toLocaleString()}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="mb-2 font-extrabold">
                {isAr ? `تسكين الطلاب وعهد المفاتيح (${dormAllocations.length})` : `Active Allocations & Keys (${dormAllocations.length})`}
              </div>
              <div className="space-y-2">
                {dormAllocations.map((al) => (
                  <div
                    key={al.id}
                    className="flex items-center justify-between rounded-lg border p-2.5 dark:border-white/10"
                  >
                    <div>
                      <div className="font-bold">
                        {isAr ? al.student_name_ar : al.student_name_en} · {al.room_code} ({al.bed_label})
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {isAr ? "المفتاح:" : "Key:"} {al.key_returned ? "✅" : "🔑"} ·{" "}
                        {isAr ? "الرسوم:" : "Fee:"} {al.fee_due} ({al.fee_paid ? "✅" : "⚠️"})
                      </div>
                    </div>
                    {al.status === "ACTIVE" ? (
                      <button
                        type="button"
                        onClick={() => void handleCheckoutDorm(al.id)}
                        className="rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-rose-700"
                      >
                        {isAr ? "إخلاء وتسليم المفتاح" : "Checkout & Return Key"}
                      </button>
                    ) : (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                        CHECKED_OUT
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: CAMPUS CLINIC & ALLERGY ALERTS */}
      {activeTab === "clinic" && (
        <div className="space-y-5">
          {!overview?.capabilities.can_view_clinic ? (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-center text-xs font-semibold text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/30 dark:text-amber-200">
              🔒{" "}
              {isAr
                ? "البيانات الصحية وملفات الحساسية محمية بصلاحيات العيادة الطبية (clinic.view / clinic.manage / NURSE_DOCTOR)."
                : "Student medical records, allergies, and clinic encounters are strictly gated by clinic RBAC (clinic.view / clinic.manage / NURSE_DOCTOR)."}
            </div>
          ) : (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
                <form
                  onSubmit={handleSaveHealthProfile}
                  className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="font-extrabold">
                    {isAr ? "🩺 الملف الصحي وتنبيهات الحساسية" : "🩺 Student Health Profile & Allergies"}
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <select
                      required
                      value={profileForm.student_id}
                      onChange={(e) => {
                        setProfileForm({ ...profileForm, student_id: e.target.value });
                        void handleLoadClinicSummary(e.target.value);
                      }}
                      className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                    >
                      <option value="">{isAr ? "-- اختر الطالب --" : "-- Select Student --"}</option>
                      {students.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.has_severe_allergy_badge ? "⚠️ " : ""}
                          {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en}
                        </option>
                      ))}
                    </select>
                    <input
                      value={profileForm.blood_type}
                      onChange={(e) => setProfileForm({ ...profileForm, blood_type: e.target.value })}
                      placeholder={isAr ? "فصيلة الدم (O+, A-, ...)" : "Blood Type"}
                      className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                    />
                  </div>
                  <input
                    value={profileForm.allergies_summary}
                    onChange={(e) => setProfileForm({ ...profileForm, allergies_summary: e.target.value })}
                    placeholder={isAr ? "ملخص الحساسية (مثل: الفول السوداني، البنسلين)" : "Allergies Summary"}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <label className="flex items-center gap-2 font-bold text-rose-700 dark:text-rose-300">
                    <input
                      type="checkbox"
                      checked={profileForm.severe_allergy_flag}
                      onChange={(e) =>
                        setProfileForm({ ...profileForm, severe_allergy_flag: e.target.checked })
                      }
                    />
                    <span>{isAr ? "⚠️ تفعيل شارة تنبيه حساسية شديدة" : "⚠️ Severe Allergy Alert Flag"}</span>
                  </label>
                  <input
                    value={profileForm.chronic_conditions}
                    onChange={(e) => setProfileForm({ ...profileForm, chronic_conditions: e.target.value })}
                    placeholder={isAr ? "الأمراض المزمنة (الربو، السكري...)" : "Chronic Conditions"}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    value={profileForm.emergency_notes}
                    onChange={(e) => setProfileForm({ ...profileForm, emergency_notes: e.target.value })}
                    placeholder={isAr ? "ملاحظات الطوارئ / البروتوكول الإسعافي" : "Emergency Notes"}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <button
                    type="submit"
                    disabled={busy || !overview.capabilities.can_manage_clinic}
                    className="rounded-lg bg-rose-600 px-4 py-2 font-bold text-white hover:bg-rose-700 disabled:opacity-50"
                  >
                    {isAr ? "حفظ الملف الصحي" : "Save Health Profile"}
                  </button>
                </form>

                <form
                  onSubmit={handleLogEncounter}
                  className="space-y-2.5 rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="font-extrabold">
                    {isAr ? "🏥 تسجيل زيارة عيادة / حادث إسعافي" : "🏥 Log Clinic Encounter"}
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <select
                      required
                      value={encounterForm.student_id}
                      onChange={(e) => setEncounterForm({ ...encounterForm, student_id: e.target.value })}
                      className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                    >
                      <option value="">{isAr ? "-- اختر الطالب --" : "-- Select Student --"}</option>
                      {students.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.admission_no} · {isAr ? s.full_name_ar : s.full_name_en}
                        </option>
                      ))}
                    </select>
                    <select
                      value={encounterForm.encounter_type}
                      onChange={(e) =>
                        setEncounterForm({
                          ...encounterForm,
                          encounter_type: e.target.value as
                            | "VISIT"
                            | "ALLERGY_ALERT"
                            | "FIRST_AID"
                            | "MEDICATION_ADMIN",
                        })
                      }
                      className="rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                    >
                      <option value="VISIT">{isAr ? "زيارة عيادة (VISIT)" : "Clinic Visit"}</option>
                      <option value="ALLERGY_ALERT">{isAr ? "تنبيه حساسية (ALLERGY_ALERT)" : "Allergy Alert"}</option>
                      <option value="FIRST_AID">{isAr ? "إسعاف أولي (FIRST_AID)" : "First Aid"}</option>
                      <option value="MEDICATION_ADMIN">{isAr ? "إعطاء دواء (MEDICATION_ADMIN)" : "Medication Admin"}</option>
                    </select>
                  </div>
                  <input
                    required
                    value={encounterForm.chief_complaint}
                    onChange={(e) => setEncounterForm({ ...encounterForm, chief_complaint: e.target.value })}
                    placeholder={isAr ? "الشكوى الرئيسية / الأعراض" : "Chief Complaint"}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <textarea
                    rows={2}
                    value={encounterForm.treatment_notes}
                    onChange={(e) => setEncounterForm({ ...encounterForm, treatment_notes: e.target.value })}
                    placeholder={isAr ? "الإجراء العلاجي والملاحظات" : "Treatment Notes"}
                    className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                  />
                  <div className="flex flex-wrap gap-4">
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={encounterForm.referral_required}
                        onChange={(e) =>
                          setEncounterForm({ ...encounterForm, referral_required: e.target.checked })
                        }
                      />
                      <span>{isAr ? "يتطلب تحويل لمستشفى" : "Hospital Referral Required"}</span>
                    </label>
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={encounterForm.parent_notified}
                        onChange={(e) =>
                          setEncounterForm({ ...encounterForm, parent_notified: e.target.checked })
                        }
                      />
                      <span>{isAr ? "تم إشعار ولي الأمر" : "Parent Notified"}</span>
                    </label>
                  </div>
                  <button
                    type="submit"
                    disabled={busy || !overview.capabilities.can_manage_clinic}
                    className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {isAr ? "تسجيل الزيارة" : "Log Encounter"}
                  </button>
                </form>
              </div>

              {selectedSummary && (
                <div className="rounded-2xl border border-rose-200 bg-rose-50/40 p-4 text-xs dark:border-rose-500/20 dark:bg-rose-950/20">
                  <div className="flex items-center justify-between">
                    <div className="font-extrabold">
                      {isAr ? "الملخص الطبي للطالب:" : "Student Clinical Summary:"}{" "}
                      {isAr ? selectedSummary.student.full_name_ar : selectedSummary.student.full_name_en}
                    </div>
                    {selectedSummary.severe_allergy_alert && (
                      <span className="rounded-full bg-rose-600 px-2.5 py-0.5 text-[10px] font-bold text-white">
                        ⚠️ {isAr ? "حساسية شديدة" : "SEVERE ALLERGY"}
                      </span>
                    )}
                  </div>
                  {selectedSummary.health_profile ? (
                    <div className="mt-2 grid gap-2 sm:grid-cols-3">
                      <div>
                        <strong>{isAr ? "فصيلة الدم:" : "Blood:"}</strong> {selectedSummary.health_profile.blood_type || "—"}
                      </div>
                      <div>
                        <strong>{isAr ? "الحساسية:" : "Allergies:"}</strong>{" "}
                        {selectedSummary.health_profile.allergies_summary || "—"}
                      </div>
                      <div>
                        <strong>{isAr ? "أمراض مزمنة:" : "Chronic:"}</strong>{" "}
                        {selectedSummary.health_profile.chronic_conditions || "—"}
                      </div>
                    </div>
                  ) : (
                    <div className="mt-1 text-slate-500">
                      {isAr ? "لا يوجد ملف صحي مسجل بعد." : "No health profile recorded yet."}
                    </div>
                  )}
                </div>
              )}

              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
                  <div className="mb-2 font-extrabold">
                    {isAr ? `الملفات الصحية المسجلة (${healthProfiles.length})` : `Health Profiles (${healthProfiles.length})`}
                  </div>
                  <div className="max-h-64 space-y-2 overflow-y-auto">
                    {healthProfiles.map((hp) => (
                      <div key={hp.id} className="rounded-lg border p-2.5 dark:border-white/10">
                        <div className="flex items-center justify-between">
                          <span className="font-bold">
                            {isAr ? hp.student_name_ar : hp.student_name_en} ({hp.blood_type || "—"})
                          </span>
                          {hp.severe_allergy_flag && (
                            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                              ⚠️ {isAr ? "حساسية شديدة" : "SEVERE"}
                            </span>
                          )}
                        </div>
                        <div className="mt-1 text-[11px] text-slate-500">
                          {hp.allergies_summary || (isAr ? "لا توجد حساسية مسجلة" : "No allergies recorded")}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="rounded-2xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
                  <div className="mb-2 font-extrabold">
                    {isAr ? `سجل زيارات العيادة (${encounters.length})` : `Clinic Encounters (${encounters.length})`}
                  </div>
                  <div className="max-h-64 space-y-2 overflow-y-auto">
                    {encounters.map((en) => (
                      <div key={en.id} className="rounded-lg border p-2.5 dark:border-white/10">
                        <div className="flex items-center justify-between">
                          <span className="font-bold">
                            {isAr ? en.student_name_ar : en.student_name_en}
                          </span>
                          <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800">
                            {en.encounter_type}
                          </span>
                        </div>
                        <div className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                          {en.chief_complaint}
                        </div>
                        {en.treatment_notes && (
                          <div className="text-[11px] text-slate-400">{en.treatment_notes}</div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default CampusServicesHub;
