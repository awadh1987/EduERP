"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { downloadBulkBinary } from "@/components/shared/CrudPrimitives";

type AssetsMaintenanceTab = "assets" | "custody" | "store" | "qr_maintenance";

interface OverviewData {
  sector: {
    institution_type: string;
    hub_title_ar: string;
    hub_title_en: string;
    assets_tab_ar: string;
    assets_tab_en: string;
    custody_tab_ar: string;
    custody_tab_en: string;
    store_tab_ar: string;
    store_tab_en: string;
    maintenance_tab_ar: string;
    maintenance_tab_en: string;
    room_term_ar: string;
    room_term_en: string;
    student_term_ar: string;
    student_term_en: string;
  };
  tenant_slug: string;
  currency_code: string;
  capabilities: {
    can_manage_assets: boolean;
    can_manage_custody: boolean;
    can_manage_store: boolean;
    can_report_tickets: boolean;
    can_manage_tickets: boolean;
  };
  kpis: {
    total_assets: number;
    operational_assets: number;
    under_maintenance_assets: number;
    total_purchase_cost: number;
    total_accumulated_depreciation: number;
    total_net_book_value: number;
    active_custody_count: number;
    unsettled_damage_count: number;
    clearance_blocking_custody_count: number;
    store_items_count: number;
    low_stock_items_count: number;
    open_tickets_count: number;
    critical_safety_tickets_count: number;
    qr_reported_tickets_count: number;
    total_repair_cost: number;
  };
  rooms: Array<{
    id: string;
    room_code: string;
    name_ar: string;
    name_en: string;
    room_type: string;
    seating_capacity: number;
    maintenance_status: string;
    building_code: string | null;
    building_name_ar: string | null;
    building_name_en: string | null;
  }>;
  students: Array<{
    id: string;
    admission_no: string;
    full_name_ar: string;
    full_name_en: string;
    status: string;
  }>;
  users: Array<{
    id: string;
    username: string;
    full_name_ar: string | null;
    full_name_en: string | null;
  }>;
}

interface FixedAssetItem {
  id: string;
  asset_tag: string;
  serial_number: string | null;
  name_ar: string;
  name_en: string;
  category: string;
  room_id: string | null;
  room_code: string | null;
  room_name_ar: string | null;
  room_name_en: string | null;
  building_name_ar: string | null;
  building_name_en: string | null;
  purchase_date: string | null;
  purchase_cost: number;
  salvage_value: number;
  useful_life_months: number;
  months_elapsed: number;
  monthly_depreciation: number;
  accumulated_depreciation: number;
  net_book_value: number;
  condition_status: "OPERATIONAL" | "UNDER_MAINTENANCE" | "DAMAGED" | "RETIRED";
  custody_eligible: boolean;
  active_custody_id: string | null;
  active_holder_name_ar: string | null;
  active_holder_name_en: string | null;
}

interface CustodyItem {
  id: string;
  asset_id: string;
  asset_tag: string;
  asset_name_ar: string;
  asset_name_en: string;
  asset_category: string;
  holder_type: "STUDENT" | "STAFF";
  student_id: string | null;
  student_admission_no: string | null;
  student_name_ar: string | null;
  student_name_en: string | null;
  user_id: string | null;
  staff_username: string | null;
  staff_name_ar: string | null;
  staff_name_en: string | null;
  assigned_at: string | null;
  due_back_at: string | null;
  returned_at: string | null;
  return_condition: string | null;
  damage_fee_due: number;
  damage_fee_paid: boolean;
  status: "ACTIVE" | "RETURNED" | "DAMAGED_UNSETTLED";
  blocks_clearance: boolean;
  notes: string | null;
}

interface StoreItem {
  id: string;
  sku: string;
  name_ar: string;
  name_en: string;
  item_category: string;
  unit_price: number;
  stock_on_hand: number;
  reorder_threshold: number;
  is_low_stock: boolean;
  is_active: boolean;
}

interface StoreMovement {
  id: string;
  item_id: string;
  sku: string;
  item_name_ar: string;
  item_name_en: string;
  movement_type: string;
  quantity: number;
  recipient_student_name_ar: string | null;
  recipient_student_name_en: string | null;
  recipient_user_name_ar: string | null;
  recipient_user_name_en: string | null;
  ticket_number: string | null;
  notes: string | null;
  created_at: string | null;
}

interface RoomQrTokenPayload {
  room_id: string;
  room_code: string;
  room_name_ar: string;
  room_name_en: string;
  building_name_ar: string | null;
  building_name_en: string | null;
  seating_capacity: number;
  qr_token: string;
  sig_hint: string;
  qr_data_uri: string;
}

interface MaintenanceTicket {
  id: string;
  ticket_number: string;
  room_id: string;
  room_code: string | null;
  room_name_ar: string | null;
  room_name_en: string | null;
  building_name_ar: string | null;
  building_name_en: string | null;
  asset_id: string | null;
  asset_tag: string | null;
  asset_name_ar: string | null;
  asset_name_en: string | null;
  issue_category: string;
  priority: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL_SAFETY";
  title: string;
  description: string | null;
  reported_via_qr: boolean;
  reporter_name: string | null;
  assigned_to_user_id: string | null;
  assigned_to_name_ar: string | null;
  assigned_to_name_en: string | null;
  repair_cost: number;
  status: "OPEN" | "IN_PROGRESS" | "RESOLVED" | "VERIFIED_CLOSED";
  resolved_at: string | null;
  resolution_notes: string | null;
  created_at: string | null;
}

const ASSET_CATEGORIES = [
  { code: "LAB_EQUIPMENT", ar: "أجهزة ومعدات المعامل", en: "Lab Equipment" },
  { code: "IT_AUDIOVISUAL", ar: "تقنية وعرض وبروجكتر", en: "IT & Audiovisual" },
  { code: "FURNITURE", ar: "أثاث قاعات ومكاتب", en: "Furniture" },
  { code: "HVAC_ELECTRICAL", ar: "تكييف وكهرباء", en: "HVAC & Electrical" },
  { code: "VEHICLE", ar: "مركبات وحافلات", en: "Vehicles" },
  { code: "SAFETY_MEDICAL", ar: "سلامة وإسعافات", en: "Safety & Medical" },
] as const;

const STORE_CATEGORIES = [
  { code: "TEXTBOOK", ar: "كتب ومراجع دراسية", en: "Textbooks & Manuals" },
  { code: "UNIFORM", ar: "الزي الرسمي", en: "School / Institutional Uniforms" },
  { code: "LAB_CONSUMABLE", ar: "مستهلكات المعامل", en: "Lab Consumables" },
  { code: "STATIONERY", ar: "قرطاسية وحقائب", en: "Stationery & Kits" },
  { code: "MAINTENANCE_SPARE", ar: "قطع غيار الصيانة", en: "Maintenance Spares" },
] as const;

const ISSUE_CATEGORIES = [
  { code: "PROJECTOR", ar: "جهاز عرض / بروجكتر", en: "Projector / AV" },
  { code: "AC_HVAC", ar: "تكييف وتبريد", en: "AC / HVAC" },
  { code: "LAB_INSTRUMENT", ar: "جهاز معملي", en: "Lab Instrument" },
  { code: "ELECTRICAL", ar: "كهرباء وإضاءة", en: "Electrical" },
  { code: "FURNITURE", ar: "أثاث ومقاعد", en: "Furniture" },
  { code: "PLUMBING", ar: "سباكة ومياه", en: "Plumbing" },
  { code: "IT_NETWORK", ar: "شبكة وإنترنت", en: "IT & Network" },
] as const;

const INITIAL_ASSET_DRAFT = {
  asset_tag: "",
  serial_number: "",
  name_ar: "",
  name_en: "",
  category: "LAB_EQUIPMENT",
  room_id: "",
  purchase_date: new Date().toISOString().slice(0, 10),
  purchase_cost: "250000",
  salvage_value: "25000",
  useful_life_months: "60",
  custody_eligible: true,
};

function fmtMoney(n: number | undefined | null, currency: string): string {
  const val = Number(n ?? 0);
  return `${val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;
}

function makeUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `evt-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export function AssetsCustodyAndMaintenanceHub() {
  const { locale } = useLocale();
  const isAr = locale === "ar";

  const [activeTab, setActiveTab] = useState<AssetsMaintenanceTab>("assets");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [assets, setAssets] = useState<FixedAssetItem[]>([]);
  const [custodyList, setCustodyList] = useState<CustodyItem[]>([]);
  const [storeItems, setStoreItems] = useState<StoreItem[]>([]);
  const [storeMovements, setStoreMovements] = useState<StoreMovement[]>([]);
  const [tickets, setTickets] = useState<MaintenanceTicket[]>([]);

  // Tab 1: Fixed Assets draft form (persisted via usePersistedFormDraft)
  const assetDraft = usePersistedFormDraft("p15_fixed_asset_create", INITIAL_ASSET_DRAFT);

  // Tab 2: Custody forms
  const [custodyForm, setCustodyForm] = useState({
    asset_id: "",
    holder_type: "STUDENT" as "STUDENT" | "STAFF",
    student_id: "",
    user_id: "",
    due_back_at: "",
    notes: "",
  });
  const [returnTargetId, setReturnTargetId] = useState<string | null>(null);
  const [returnCondition, setReturnCondition] = useState("GOOD");
  const [returnDamageFee, setReturnDamageFee] = useState("0");
  const [returnNotes, setReturnNotes] = useState("");

  // Tab 3: Store SKU & Movement forms
  const [skuForm, setSkuForm] = useState({
    sku: "",
    name_ar: "",
    name_en: "",
    item_category: "TEXTBOOK",
    unit_price: "5000",
    stock_on_hand: "25",
    reorder_threshold: "10",
  });
  const [movementForm, setMovementForm] = useState({
    item_id: "",
    movement_type: "ISSUE_SALE" as "STOCK_IN" | "ISSUE_SALE" | "MAINTENANCE_CONSUME" | "ADJUSTMENT",
    quantity: "1",
    recipient_student_id: "",
    recipient_user_id: "",
    ticket_id: "",
    notes: "",
  });

  // Tab 4: Room QR Plaque & Scan-to-Report Maintenance forms
  const [selectedQrRoomId, setSelectedQrRoomId] = useState("");
  const [roomQr, setRoomQr] = useState<RoomQrTokenPayload | null>(null);
  const [scanForm, setScanForm] = useState({
    qr_token: "",
    asset_id: "",
    issue_category: "PROJECTOR",
    priority: "HIGH" as "LOW" | "MEDIUM" | "HIGH" | "CRITICAL_SAFETY",
    title: "",
    description: "",
  });
  const [ticketEdits, setTicketEdits] = useState<
    Record<string, { assigned_to_user_id: string; repair_cost: string; resolution_notes: string; spare_item_id: string; spare_quantity: string }>
  >({});

  const flash = (kind: "ok" | "err", text: string) => {
    setNotice({ kind, text });
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, asRes, cuRes, stRes, mvRes, tkRes] = await Promise.all([
        clientApiFetch<OverviewData>("/api/v1/assets-maintenance/overview"),
        clientApiFetch<{ items: FixedAssetItem[] }>("/api/v1/assets-maintenance/assets"),
        clientApiFetch<{ items: CustodyItem[] }>("/api/v1/assets-maintenance/custody"),
        clientApiFetch<{ items: StoreItem[] }>("/api/v1/assets-maintenance/store/items"),
        clientApiFetch<{ items: StoreMovement[] }>("/api/v1/assets-maintenance/store/movements"),
        clientApiFetch<{ items: MaintenanceTicket[] }>("/api/v1/assets-maintenance/tickets"),
      ]);
      setOverview(ov);
      setAssets(asRes.items || []);
      setCustodyList(cuRes.items || []);
      setStoreItems(stRes.items || []);
      setStoreMovements(mvRes.items || []);
      setTickets(tkRes.items || []);
      if (!selectedQrRoomId && ov.rooms?.length) {
        setSelectedQrRoomId(ov.rooms[0].id);
      }
      if (!movementForm.item_id && stRes.items?.length) {
        setMovementForm((prev) => ({ ...prev, item_id: stRes.items[0].id }));
      }
    } catch (e) {
      flash("err", e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [selectedQrRoomId, movementForm.item_id]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const currency = overview?.currency_code || "YER";
  const sector = overview?.sector;

  const eligibleOperationalAssets = useMemo(
    () =>
      assets.filter(
        (a) => a.custody_eligible && a.condition_status === "OPERATIONAL" && !a.active_custody_id,
      ),
    [assets],
  );

  // ------------------------------------------------------------------
  // Handlers: Tab 1 (Fixed Assets & Register PDF)
  // ------------------------------------------------------------------
  const handleCreateAsset = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/assets-maintenance/assets", {
        method: "POST",
        body: JSON.stringify({
          asset_tag: assetDraft.values.asset_tag.trim(),
          serial_number: assetDraft.values.serial_number.trim() || null,
          name_ar: assetDraft.values.name_ar.trim(),
          name_en: assetDraft.values.name_en.trim(),
          category: assetDraft.values.category,
          room_id: assetDraft.values.room_id || null,
          purchase_date: assetDraft.values.purchase_date || null,
          purchase_cost: Number(assetDraft.values.purchase_cost || 0),
          salvage_value: Number(assetDraft.values.salvage_value || 0),
          useful_life_months: Number(assetDraft.values.useful_life_months || 60),
          custody_eligible: Boolean(assetDraft.values.custody_eligible),
        }),
      });
      assetDraft.clearDraft(INITIAL_ASSET_DRAFT);
      flash("ok", isAr ? "تم تسجيل الأصل الثابت وحساب إهلاكه بنجاح." : "Fixed asset registered with straight-line valuation.");
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadRegisterPdf = async () => {
    setBusy(true);
    try {
      await downloadBulkBinary(
        `/api/v1/assets-maintenance/assets/register.pdf?locale=${isAr ? "ar" : "en"}`,
        {
          method: "GET",
          locale: isAr ? "ar" : "en",
          fallbackFilename: `fixed-assets-register-${overview?.tenant_slug || "campus"}.pdf`,
        },
      );
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handlePatchAssetCondition = async (assetId: string, conditionStatus: string) => {
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/assets-maintenance/assets/${assetId}`, {
        method: "PATCH",
        body: JSON.stringify({ condition_status: conditionStatus }),
      });
      flash("ok", isAr ? "تم تحديث حالة الأصل." : "Asset condition updated.");
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  // ------------------------------------------------------------------
  // Handlers: Tab 2 (Lab & Equipment Custody — P12 Clearance Hold)
  // ------------------------------------------------------------------
  const handleCheckoutCustody = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/assets-maintenance/custody/checkout", {
        method: "POST",
        body: JSON.stringify({
          asset_id: custodyForm.asset_id,
          holder_type: custodyForm.holder_type,
          student_id: custodyForm.holder_type === "STUDENT" ? custodyForm.student_id || null : null,
          user_id: custodyForm.holder_type === "STAFF" ? custodyForm.user_id || null : null,
          due_back_at: custodyForm.due_back_at ? new Date(custodyForm.due_back_at).toISOString() : null,
          notes: custodyForm.notes.trim() || null,
        }),
      });
      setCustodyForm((prev) => ({ ...prev, asset_id: "", notes: "" }));
      flash(
        "ok",
        isAr
          ? "تم صرف العهدة بنجاح وتفعيل ارتباطها المباشر بإخلاء الطرف (P12)."
          : "Equipment custody checked out and wired live to Phase-P12 Clearance.",
      );
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleReturnCustody = async (custodyId: string) => {
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/assets-maintenance/custody/${custodyId}/return`, {
        method: "POST",
        body: JSON.stringify({
          return_condition: returnCondition,
          damage_fee_due: Number(returnDamageFee || 0),
          notes: returnNotes.trim() || null,
        }),
      });
      setReturnTargetId(null);
      setReturnCondition("GOOD");
      setReturnDamageFee("0");
      setReturnNotes("");
      flash(
        "ok",
        Number(returnDamageFee || 0) > 0
          ? isAr
            ? "تم استلام الجهاز مع قيد رسوم تلفيات (يبقى حجب إخلاء الطرف مفعلاً حتى التسوية)."
            : "Asset returned with damage fee due (P12 LABS hold remains active until settled)."
          : isAr
            ? "تم استلام العهدة وإبراء الذمة المعملية بنجاح."
            : "Equipment custody returned cleanly.",
      );
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSettleDamage = async (custodyId: string) => {
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/assets-maintenance/custody/${custodyId}/settle-damage`, {
        method: "POST",
        body: JSON.stringify({
          payment_reference: `DMG-${Date.now().toString().slice(-6)}`,
          notes: isAr ? "تمت تسوية رسوم التلفيات بالكامل" : "Damage fee settled in full",
        }),
      });
      flash(
        "ok",
        isAr
          ? "تمت تسوية رسوم التلفيات وتحرير حجب إخلاء طرف المعامل (P12)."
          : "Damage fee settled — student P12 LABS clearance hold can now clear on reprobe.",
      );
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  // ------------------------------------------------------------------
  // Handlers: Tab 3 (Textbook, Uniform & Consumables Store)
  // ------------------------------------------------------------------
  const handleCreateStoreItem = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/assets-maintenance/store/items", {
        method: "POST",
        body: JSON.stringify({
          sku: skuForm.sku.trim(),
          name_ar: skuForm.name_ar.trim(),
          name_en: skuForm.name_en.trim(),
          item_category: skuForm.item_category,
          unit_price: Number(skuForm.unit_price || 0),
          stock_on_hand: Number(skuForm.stock_on_hand || 0),
          reorder_threshold: Number(skuForm.reorder_threshold || 10),
        }),
      });
      setSkuForm({
        sku: "",
        name_ar: "",
        name_en: "",
        item_category: "TEXTBOOK",
        unit_price: "5000",
        stock_on_hand: "25",
        reorder_threshold: "10",
      });
      flash("ok", isAr ? "تمت إضافة الصنف للمخزن بنجاح." : "Store SKU added.");
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateStoreMovement = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/assets-maintenance/store/movements", {
        method: "POST",
        body: JSON.stringify({
          item_id: movementForm.item_id,
          movement_type: movementForm.movement_type,
          quantity: Number(movementForm.quantity || 1),
          recipient_student_id: movementForm.recipient_student_id || null,
          recipient_user_id: movementForm.recipient_user_id || null,
          ticket_id: movementForm.ticket_id || null,
          client_event_uuid: makeUuid(),
          notes: movementForm.notes.trim() || null,
        }),
      });
      setMovementForm((prev) => ({ ...prev, quantity: "1", notes: "" }));
      flash("ok", isAr ? "تم تسجيل حركة المخزون وتحديث الرصيد الفوري." : "Store movement recorded and stock updated.");
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  // ------------------------------------------------------------------
  // Handlers: Tab 4 (QR Room Maintenance Helpdesk)
  // ------------------------------------------------------------------
  const handleLoadRoomQr = async (roomId: string) => {
    if (!roomId) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await clientApiFetch<RoomQrTokenPayload>(
        `/api/v1/assets-maintenance/rooms/${roomId}/qr-token`,
      );
      setRoomQr(res);
      setScanForm((prev) => ({ ...prev, qr_token: res.qr_token }));
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadRoomPlaquePdf = async (roomId: string, roomCode?: string) => {
    if (!roomId) return;
    setBusy(true);
    try {
      await downloadBulkBinary(
        `/api/v1/assets-maintenance/rooms/${roomId}/qr-plaque.pdf?locale=${isAr ? "ar" : "en"}`,
        {
          method: "GET",
          locale: isAr ? "ar" : "en",
          fallbackFilename: `room-qr-plaque-${roomCode || roomId}.pdf`,
        },
      );
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitQrScanTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      const created = await clientApiFetch<MaintenanceTicket>(
        "/api/v1/assets-maintenance/tickets/scan-report",
        {
          method: "POST",
          body: JSON.stringify({
            qr_token: scanForm.qr_token.trim(),
            asset_id: scanForm.asset_id || null,
            issue_category: scanForm.issue_category,
            priority: scanForm.priority,
            title: scanForm.title.trim(),
            description: scanForm.description.trim() || null,
          }),
        },
      );
      setScanForm((prev) => ({ ...prev, title: "", description: "", asset_id: "" }));
      flash(
        "ok",
        isAr
          ? `تم فتح بلاغ الصيانة بالـ QR رقم ${created.ticket_number} بنجاح.`
          : `QR Maintenance Ticket ${created.ticket_number} opened successfully.`,
      );
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateTicketStatus = async (
    ticket: MaintenanceTicket,
    nextStatus: "OPEN" | "IN_PROGRESS" | "RESOLVED" | "VERIFIED_CLOSED",
  ) => {
    setBusy(true);
    setNotice(null);
    const ed = ticketEdits[ticket.id];
    try {
      await clientApiFetch(`/api/v1/assets-maintenance/tickets/${ticket.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({
          status: nextStatus,
          assigned_to_user_id: ed?.assigned_to_user_id || ticket.assigned_to_user_id || null,
          repair_cost: ed?.repair_cost !== undefined && ed.repair_cost !== "" ? Number(ed.repair_cost) : undefined,
          resolution_notes: ed?.resolution_notes?.trim() || ticket.resolution_notes || null,
          spare_item_id: ed?.spare_item_id || null,
          spare_quantity: ed?.spare_item_id ? Number(ed?.spare_quantity || 1) : null,
        }),
      });
      flash(
        "ok",
        isAr
          ? `تم تحديث البلاغ ${ticket.ticket_number} إلى ${nextStatus}.`
          : `Ticket ${ticket.ticket_number} updated to ${nextStatus}.`,
      );
      await loadAll();
    } catch (err) {
      flash("err", err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5" dir={isAr ? "rtl" : "ltr"}>
      {/* Header Banner */}
      <div className="rounded-2xl border border-indigo-200/80 bg-gradient-to-br from-slate-900 via-indigo-950 to-teal-950 p-5 text-white shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-[11px] font-bold tracking-wide text-teal-200">
              <span>🛠️</span>
              <span>
                {isAr
                  ? "المرحلة P15 · الأصول والعهد والمخازن وصيانة القاعات بالـ QR"
                  : "Phase P15 · Fixed Assets, Lab Custody, Store & QR Maintenance"}
              </span>
            </div>
            <h2 className="mt-2 text-lg font-extrabold tracking-tight sm:text-xl">
              {isAr
                ? sector?.hub_title_ar || "الأصول الثابتة وعهد المعامل والمخازن وصيانة القاعات"
                : sector?.hub_title_en || "Fixed Assets, Lab Custody, Store & QR Maintenance"}
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleDownloadRegisterPdf}
              disabled={busy}
              className="rounded-xl bg-white/15 px-3.5 py-2 text-xs font-bold text-white backdrop-blur transition hover:bg-white/25 disabled:opacity-50"
            >
              {isAr ? "📄 تحميل سجل الأصول PDF" : "📄 Asset Register PDF"}
            </button>
            <button
              type="button"
              onClick={() => void loadAll()}
              disabled={loading || busy}
              className="rounded-xl bg-teal-500 px-3.5 py-2 text-xs font-bold text-slate-950 transition hover:bg-teal-400 disabled:opacity-50"
            >
              {isAr ? "تحديث البيانات" : "Refresh"}
            </button>
          </div>
        </div>

        {/* KPI Cards */}
        <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-100">
              {isAr ? "صافي القيمة الدفترية للأصول" : "Total Net Book Value"}
            </div>
            <div className="mt-1 text-base font-extrabold" dir="ltr">
              {fmtMoney(overview?.kpis.total_net_book_value, currency)}
            </div>
            <div className="mt-0.5 text-[11px] text-teal-200">
              {isAr
                ? `${overview?.kpis.total_assets ?? 0} أصل (${overview?.kpis.operational_assets ?? 0} جاهز)`
                : `${overview?.kpis.total_assets ?? 0} assets (${overview?.kpis.operational_assets ?? 0} operational)`}
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-100">
              {isAr ? "عهد المعامل المعلقة (إخلاء الطرف P12)" : "Lab Custody (P12 Holds)"}
            </div>
            <div className="mt-1 text-base font-extrabold">
              {overview?.kpis.active_custody_count ?? 0}{" "}
              <span className="text-xs font-semibold text-amber-300">
                ({overview?.kpis.clearance_blocking_custody_count ?? 0} {isAr ? "حجب P12" : "P12 hold"})
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-amber-200">
              {isAr
                ? `تلفيات غير مسواة: ${overview?.kpis.unsettled_damage_count ?? 0}`
                : `Unsettled damage: ${overview?.kpis.unsettled_damage_count ?? 0}`}
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-100">
              {isAr ? "أصناف المخزن والتنبيهات" : "Store SKUs & Reorder Alerts"}
            </div>
            <div className="mt-1 text-base font-extrabold">
              {overview?.kpis.store_items_count ?? 0}{" "}
              <span className="text-xs font-semibold text-rose-300">
                ({overview?.kpis.low_stock_items_count ?? 0} {isAr ? "منخفض" : "low"})
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-indigo-200">
              {isAr ? "كتب · زي · مستهلكات · قطع غيار" : "Textbooks · Uniforms · Spares"}
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-white/10 p-3 backdrop-blur">
            <div className="text-[11px] text-indigo-100">
              {isAr ? "بلاغات صيانة القاعات المفتوحة" : "Open Maintenance Tickets"}
            </div>
            <div className="mt-1 text-base font-extrabold">
              {overview?.kpis.open_tickets_count ?? 0}{" "}
              <span className="text-xs font-semibold text-emerald-300">
                ({overview?.kpis.qr_reported_tickets_count ?? 0} QR)
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-rose-200">
              {isAr
                ? `حرجة للسلامة: ${overview?.kpis.critical_safety_tickets_count ?? 0}`
                : `Critical safety: ${overview?.kpis.critical_safety_tickets_count ?? 0}`}
            </div>
          </div>
        </div>
      </div>

      {/* Notice */}
      {notice && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-bold ${
            notice.kind === "ok"
              ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
              : "border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200"
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* 4 Sector-Adaptive Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2 dark:border-white/10">
        {(
          [
            {
              id: "assets" as const,
              icon: "🏛️",
              ar: sector?.assets_tab_ar || "سجل الأصول الثابتة والإهلاك",
              en: sector?.assets_tab_en || "Fixed Assets & Book Value",
            },
            {
              id: "custody" as const,
              icon: "🔬",
              ar: sector?.custody_tab_ar || "عهد المعامل والأجهزة (مربوط بإخلاء الطرف)",
              en: sector?.custody_tab_en || "Lab & Equipment Custody (P12 Clearance)",
            },
            {
              id: "store" as const,
              icon: "🎒",
              ar: sector?.store_tab_ar || "مخزن الكتب والزي والمستلزمات",
              en: sector?.store_tab_en || "Textbook, Uniform & Consumables Store",
            },
            {
              id: "qr_maintenance" as const,
              icon: "📲",
              ar: sector?.maintenance_tab_ar || "بلاغات صيانة القاعات بالـ QR",
              en: sector?.maintenance_tab_en || "Scan-to-Report QR Room Maintenance",
            },
          ]
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              activeTab === t.id
                ? "bg-indigo-600 text-white shadow-sm"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            }`}
          >
            <span className="me-1.5">{t.icon}</span>
            {isAr ? t.ar : t.en}
          </button>
        ))}
      </div>

      {/* ============================================================
          TAB 1: FIXED ASSETS & STRAIGHT-LINE BOOK VALUE
         ============================================================ */}
      {activeTab === "assets" && (
        <div className="space-y-4">
          {overview?.capabilities.can_manage_assets && (
            <form
              onSubmit={handleCreateAsset}
              className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold">
                  {isAr ? "تسجيل أصل ثابت / جهاز جديد" : "Register New Fixed Asset / Equipment"}
                </h3>
                <button
                  type="button"
                  onClick={handleDownloadRegisterPdf}
                  disabled={busy}
                  className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
                >
                  {isAr ? "تحميل سجل الأصول PDF" : "Download Asset Register PDF"}
                </button>
              </div>

              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={assetDraft.hasRestoredDraft}
                isDirty={assetDraft.isDirty}
                lastSavedAt={assetDraft.lastSavedAt}
                onReset={() => assetDraft.clearDraft(INITIAL_ASSET_DRAFT)}
              />

              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <input
                  required
                  value={assetDraft.values.asset_tag}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, asset_tag: e.target.value }))}
                  placeholder={isAr ? "رمز الأصل (مثل AST-LAB-010)" : "Asset Tag (e.g. AST-LAB-010)"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  value={assetDraft.values.serial_number}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, serial_number: e.target.value }))}
                  placeholder={isAr ? "الرقم التسلسلي (اختياري)" : "Serial Number (optional)"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  required
                  value={assetDraft.values.name_ar}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, name_ar: e.target.value }))}
                  placeholder={isAr ? "اسم الأصل بالعربية" : "Asset Name (Arabic)"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  required
                  value={assetDraft.values.name_en}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, name_en: e.target.value }))}
                  placeholder={isAr ? "اسم الأصل بالإنجليزية" : "Asset Name (English)"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <select
                  value={assetDraft.values.category}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, category: e.target.value }))}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  {ASSET_CATEGORIES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {isAr ? c.ar : c.en}
                    </option>
                  ))}
                </select>
                <select
                  value={assetDraft.values.room_id}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, room_id: e.target.value }))}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="">
                    {isAr ? `— ربط بـ ${sector?.room_term_ar || "القاعة"} (اختياري) —` : `— Bind to ${sector?.room_term_en || "Room"} (optional) —`}
                  </option>
                  {(overview?.rooms || []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.room_code} — {isAr ? r.name_ar : r.name_en}
                    </option>
                  ))}
                </select>
                <input
                  type="date"
                  value={assetDraft.values.purchase_date}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, purchase_date: e.target.value }))}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  value={assetDraft.values.purchase_cost}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, purchase_cost: e.target.value }))}
                  placeholder={isAr ? "تكلفة الشراء" : "Purchase Cost"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  value={assetDraft.values.salvage_value}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, salvage_value: e.target.value }))}
                  placeholder={isAr ? "قيمة الخردة" : "Salvage Value"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="number"
                  min={1}
                  max={600}
                  value={assetDraft.values.useful_life_months}
                  onChange={(e) => assetDraft.setValues((p) => ({ ...p, useful_life_months: e.target.value }))}
                  placeholder={isAr ? "العمر الإنتاجي (أشهر)" : "Useful Life (Months)"}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold dark:border-white/10">
                  <input
                    type="checkbox"
                    checked={Boolean(assetDraft.values.custody_eligible)}
                    onChange={(e) => assetDraft.setValues((p) => ({ ...p, custody_eligible: e.target.checked }))}
                  />
                  <span>{isAr ? "قابل لصرف العهدة للطلاب/الكادر" : "Custody Eligible"}</span>
                </label>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {isAr ? "حفظ الأصل" : "Save Asset"}
                </button>
              </div>
            </form>
          )}

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                <tr>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الرمز والأصل" : "Tag & Asset"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الموقع" : "Room"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "التكلفة" : "Cost"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "مجمع الإهلاك" : "Accum. Depr."}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "القيمة الدفترية" : "Net Book Value"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الحالة / العهدة" : "Condition / Holder"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                {assets.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/70 dark:hover:bg-white/5">
                    <td className="px-3 py-2.5">
                      <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">{a.asset_tag}</div>
                      <div className="font-bold">{isAr ? a.name_ar : a.name_en}</div>
                      <div className="text-[11px] text-slate-500">{a.category}{a.serial_number ? ` · SN: ${a.serial_number}` : ""}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      {a.room_code ? (
                        <div>
                          <div className="font-semibold">{a.room_code}</div>
                          <div className="text-[11px] text-slate-500">{isAr ? a.room_name_ar : a.room_name_en}</div>
                        </div>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono" dir="ltr">
                      {fmtMoney(a.purchase_cost, currency)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-amber-700 dark:text-amber-300" dir="ltr">
                      {fmtMoney(a.accumulated_depreciation, currency)}
                      <div className="text-[10px] text-slate-400">{a.months_elapsed}/{a.useful_life_months}m</div>
                    </td>
                    <td className="px-3 py-2.5 font-mono font-bold text-emerald-700 dark:text-emerald-300" dir="ltr">
                      {fmtMoney(a.net_book_value, currency)}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            a.condition_status === "OPERATIONAL"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                              : a.condition_status === "UNDER_MAINTENANCE"
                                ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                                : "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                          }`}
                        >
                          {a.condition_status}
                        </span>
                        {a.active_custody_id && (
                          <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                            {isAr ? `بعهدة: ${a.active_holder_name_ar || ""}` : `Held by: ${a.active_holder_name_en || ""}`}
                          </span>
                        )}
                        {overview?.capabilities.can_manage_assets && a.condition_status !== "OPERATIONAL" && (
                          <button
                            type="button"
                            onClick={() => void handlePatchAssetCondition(a.id, "OPERATIONAL")}
                            className="rounded border border-emerald-300 px-2 py-0.5 text-[10px] font-bold text-emerald-700 hover:bg-emerald-50"
                          >
                            {isAr ? "إعادة للخدمة" : "Mark Operational"}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {assets.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد أصول ثابتة مسجلة حالياً." : "No fixed assets registered yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ============================================================
          TAB 2: LAB & EQUIPMENT CUSTODY (WIRED TO P12 CLEARANCE)
         ============================================================ */}
      {activeTab === "custody" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-amber-300/80 bg-amber-50/90 px-4 py-3 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            <strong>{isAr ? "🔗 ربط حي مع إخلاء الطرف (Phase P12):" : "🔗 Live Phase-P12 Clearance Gate:"}</strong>{" "}
            {isAr
              ? "أي عهدة معملية نشطة أو رسوم تلفيات غير مسواة على طالب تمنع تلقائياً توقيع محطة المعامل (LABS / LABS_CUSTODY) برمز HTTP 409 LAB_CUSTODY_UNRETURNED حتى الاستلام وتسوية الرسوم وإعادة الفحص."
              : "Any ACTIVE or DAMAGED_UNSETTLED student equipment custody automatically blocks Phase-P12 LABS / LABS_CUSTODY clearance sign-off (HTTP 409 LAB_CUSTODY_UNRETURNED) until returned & settled."}
          </div>

          {overview?.capabilities.can_manage_custody && (
            <form
              onSubmit={handleCheckoutCustody}
              className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5 dark:border-white/10 dark:bg-slate-900"
            >
              <select
                required
                value={custodyForm.asset_id}
                onChange={(e) => setCustodyForm((p) => ({ ...p, asset_id: e.target.value }))}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">{isAr ? "— اختر جهازاً متاحاً للعهدة —" : "— Select Available Asset —"}</option>
                {eligibleOperationalAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.asset_tag} — {isAr ? a.name_ar : a.name_en}
                  </option>
                ))}
              </select>

              <select
                value={custodyForm.holder_type}
                onChange={(e) =>
                  setCustodyForm((p) => ({ ...p, holder_type: e.target.value as "STUDENT" | "STAFF" }))
                }
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              >
                <option value="STUDENT">{isAr ? sector?.student_term_ar || "طالب" : sector?.student_term_en || "Student"}</option>
                <option value="STAFF">{isAr ? "عضو هيئة / موظف" : "Faculty / Staff"}</option>
              </select>

              {custodyForm.holder_type === "STUDENT" ? (
                <select
                  required
                  value={custodyForm.student_id}
                  onChange={(e) => setCustodyForm((p) => ({ ...p, student_id: e.target.value }))}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "— اختر الطالب —" : "— Select Student —"}</option>
                  {(overview?.students || []).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}
                    </option>
                  ))}
                </select>
              ) : (
                <select
                  required
                  value={custodyForm.user_id}
                  onChange={(e) => setCustodyForm((p) => ({ ...p, user_id: e.target.value }))}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "— اختر الموظف / المحاضر —" : "— Select Staff —"}</option>
                  {(overview?.users || []).map((u) => (
                    <option key={u.id} value={u.id}>
                      {isAr ? u.full_name_ar || u.username : u.full_name_en || u.username}
                    </option>
                  ))}
                </select>
              )}

              <input
                value={custodyForm.notes}
                onChange={(e) => setCustodyForm((p) => ({ ...p, notes: e.target.value }))}
                placeholder={isAr ? "ملاحظات تسليم العهدة" : "Checkout notes"}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
              />

              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {isAr ? "صرف عهدة جهاز" : "Checkout Custody"}
              </button>
            </form>
          )}

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                <tr>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الجهاز / الأصل" : "Asset"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "المستلم" : "Custody Holder"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الحالة وحجب P12" : "Status & P12 Clearance"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "رسوم التلفيات" : "Damage Fee"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الإجراء" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                {custodyList.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50/70 dark:hover:bg-white/5">
                    <td className="px-3 py-2.5">
                      <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">{c.asset_tag}</div>
                      <div className="font-bold">{isAr ? c.asset_name_ar : c.asset_name_en}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="font-bold">
                        {c.holder_type === "STUDENT"
                          ? isAr
                            ? c.student_name_ar
                            : c.student_name_en
                          : isAr
                            ? c.staff_name_ar || c.staff_username
                            : c.staff_name_en || c.staff_username}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {c.holder_type}
                        {c.student_admission_no ? ` · ${c.student_admission_no}` : ""}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            c.status === "RETURNED"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                              : c.status === "DAMAGED_UNSETTLED"
                                ? "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                                : "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                          }`}
                        >
                          {c.status}
                        </span>
                        {c.blocks_clearance && (
                          <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-extrabold text-white">
                            {isAr ? "🚫 يحجب إخلاء الطرف P12" : "🚫 Blocks P12 LABS Clearance"}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 font-mono" dir="ltr">
                      {c.damage_fee_due > 0 ? (
                        <span className={c.damage_fee_paid ? "text-emerald-600 line-through" : "font-bold text-rose-600"}>
                          {fmtMoney(c.damage_fee_due, currency)}
                        </span>
                      ) : (
                        <span className="text-slate-400">0.00</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      {overview?.capabilities.can_manage_custody && c.status === "ACTIVE" && (
                        returnTargetId === c.id ? (
                          <div className="flex flex-wrap items-center gap-1.5">
                            <select
                              value={returnCondition}
                              onChange={(e) => setReturnCondition(e.target.value)}
                              className="rounded border px-2 py-1 text-[11px] dark:bg-slate-950"
                            >
                              <option value="GOOD">GOOD</option>
                              <option value="MINOR_WEAR">MINOR_WEAR</option>
                              <option value="DAMAGED">DAMAGED</option>
                            </select>
                            <input
                              type="number"
                              min={0}
                              step="0.01"
                              value={returnDamageFee}
                              onChange={(e) => setReturnDamageFee(e.target.value)}
                              placeholder={isAr ? "رسوم تلفيات" : "Damage fee"}
                              className="w-24 rounded border px-2 py-1 text-[11px] dark:bg-slate-950"
                            />
                            <button
                              type="button"
                              onClick={() => void handleReturnCustody(c.id)}
                              disabled={busy}
                              className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white"
                            >
                              {isAr ? "تأكيد الاستلام" : "Confirm"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setReturnTargetId(null)}
                              className="rounded border px-2 py-1 text-[11px]"
                            >
                              {isAr ? "إلغاء" : "Cancel"}
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => {
                              setReturnTargetId(c.id);
                              setReturnCondition("GOOD");
                              setReturnDamageFee("0");
                            }}
                            className="rounded-lg bg-teal-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-teal-700"
                          >
                            {isAr ? "استلام العهدة" : "Return Asset"}
                          </button>
                        )
                      )}
                      {overview?.capabilities.can_manage_custody &&
                        (c.status === "DAMAGED_UNSETTLED" || (c.damage_fee_due > 0 && !c.damage_fee_paid)) && (
                          <button
                            type="button"
                            onClick={() => void handleSettleDamage(c.id)}
                            disabled={busy}
                            className="rounded-lg bg-rose-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-rose-700"
                          >
                            {isAr ? "تسوية رسوم التلفيات" : "Settle Damage Fee"}
                          </button>
                        )}
                    </td>
                  </tr>
                ))}
                {custodyList.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد عهد معامل مسجلة حالياً." : "No equipment custody records yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ============================================================
          TAB 3: TEXTBOOK, UNIFORM & CONSUMABLES STORE
         ============================================================ */}
      {activeTab === "store" && (
        <div className="space-y-4">
          {overview?.capabilities.can_manage_store && (
            <div className="grid gap-4 lg:grid-cols-2">
              <form
                onSubmit={handleCreateStoreItem}
                className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
              >
                <h3 className="text-sm font-extrabold">
                  {isAr ? "إضافة صنف جديد (كتاب / زي / مستلزمات / قطع غيار)" : "Add Store SKU"}
                </h3>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <input
                    required
                    value={skuForm.sku}
                    onChange={(e) => setSkuForm((p) => ({ ...p, sku: e.target.value }))}
                    placeholder="SKU (e.g. UNI-XL-01)"
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <select
                    value={skuForm.item_category}
                    onChange={(e) => setSkuForm((p) => ({ ...p, item_category: e.target.value }))}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    {STORE_CATEGORIES.map((c) => (
                      <option key={c.code} value={c.code}>
                        {isAr ? c.ar : c.en}
                      </option>
                    ))}
                  </select>
                  <input
                    required
                    value={skuForm.name_ar}
                    onChange={(e) => setSkuForm((p) => ({ ...p, name_ar: e.target.value }))}
                    placeholder={isAr ? "اسم الصنف بالعربية" : "Item Name (AR)"}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    required
                    value={skuForm.name_en}
                    onChange={(e) => setSkuForm((p) => ({ ...p, name_en: e.target.value }))}
                    placeholder={isAr ? "اسم الصنف بالإنجليزية" : "Item Name (EN)"}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    value={skuForm.unit_price}
                    onChange={(e) => setSkuForm((p) => ({ ...p, unit_price: e.target.value }))}
                    placeholder={isAr ? "سعر الوحدة" : "Unit Price"}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      min={0}
                      value={skuForm.stock_on_hand}
                      onChange={(e) => setSkuForm((p) => ({ ...p, stock_on_hand: e.target.value }))}
                      placeholder={isAr ? "الرصيد" : "Stock"}
                      className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                    />
                    <input
                      type="number"
                      min={0}
                      value={skuForm.reorder_threshold}
                      onChange={(e) => setSkuForm((p) => ({ ...p, reorder_threshold: e.target.value }))}
                      placeholder={isAr ? "حد الطلب" : "Reorder"}
                      className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-indigo-700"
                >
                  {isAr ? "إضافة الصنف" : "Create SKU"}
                </button>
              </form>

              <form
                onSubmit={handleCreateStoreMovement}
                className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
              >
                <h3 className="text-sm font-extrabold">
                  {isAr ? "تسجيل حركة مخزون (توريد / صرف / استهلاك صيانة)" : "Record Stock Movement"}
                </h3>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <select
                    required
                    value={movementForm.item_id}
                    onChange={(e) => setMovementForm((p) => ({ ...p, item_id: e.target.value }))}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "— اختر الصنف —" : "— Select SKU —"}</option>
                    {storeItems.map((it) => (
                      <option key={it.id} value={it.id}>
                        {it.sku} — {isAr ? it.name_ar : it.name_en} ({it.stock_on_hand})
                      </option>
                    ))}
                  </select>
                  <select
                    value={movementForm.movement_type}
                    onChange={(e) =>
                      setMovementForm((p) => ({
                        ...p,
                        movement_type: e.target.value as "STOCK_IN" | "ISSUE_SALE" | "MAINTENANCE_CONSUME" | "ADJUSTMENT",
                      }))
                    }
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="STOCK_IN">{isAr ? "توريد للمخزن (STOCK_IN)" : "Stock In"}</option>
                    <option value="ISSUE_SALE">{isAr ? "صرف / بيع لطالب (ISSUE_SALE)" : "Issue / Sale"}</option>
                    <option value="MAINTENANCE_CONSUME">{isAr ? "استهلاك لصيانة قاعة (MAINTENANCE_CONSUME)" : "Maintenance Consume"}</option>
                    <option value="ADJUSTMENT">{isAr ? "تسوية جرد (ADJUSTMENT)" : "Adjustment"}</option>
                  </select>
                  <input
                    type="number"
                    required
                    value={movementForm.quantity}
                    onChange={(e) => setMovementForm((p) => ({ ...p, quantity: e.target.value }))}
                    placeholder={isAr ? "الكمية" : "Quantity"}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                  <select
                    value={movementForm.recipient_student_id}
                    onChange={(e) => setMovementForm((p) => ({ ...p, recipient_student_id: e.target.value }))}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "— طالب مستلم (اختياري) —" : "— Recipient Student (optional) —"}</option>
                    {(overview?.students || []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}
                      </option>
                    ))}
                  </select>
                  <input
                    value={movementForm.notes}
                    onChange={(e) => setMovementForm((p) => ({ ...p, notes: e.target.value }))}
                    placeholder={isAr ? "ملاحظات الحركة" : "Movement notes"}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-xs sm:col-span-2 dark:border-white/15 dark:bg-slate-950"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-teal-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-teal-700"
                >
                  {isAr ? "تنفيذ الحركة المخزنية" : "Post Stock Movement"}
                </button>
              </form>
            </div>
          )}

          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {storeItems.map((it) => (
              <div
                key={it.id}
                className={`rounded-2xl border p-4 shadow-sm ${
                  it.is_low_stock
                    ? "border-rose-300 bg-rose-50/50 dark:border-rose-500/40 dark:bg-rose-500/10"
                    : "border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-mono text-[11px] font-bold text-indigo-700 dark:text-indigo-300">
                      {it.sku} · {it.item_category}
                    </div>
                    <div className="mt-0.5 text-sm font-extrabold">{isAr ? it.name_ar : it.name_en}</div>
                  </div>
                  {it.is_low_stock && (
                    <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-extrabold text-white">
                      {isAr ? "⚠️ مخزون منخفض" : "⚠️ Low Stock"}
                    </span>
                  )}
                </div>
                <div className="mt-3 flex items-center justify-between text-xs">
                  <span className="font-mono font-bold" dir="ltr">
                    {fmtMoney(it.unit_price, currency)}
                  </span>
                  <span>
                    {isAr ? "المتاح:" : "On hand:"}{" "}
                    <strong className={it.is_low_stock ? "text-rose-600" : "text-emerald-600"}>
                      {it.stock_on_hand}
                    </strong>{" "}
                    <span className="text-slate-400">({isAr ? "حد الطلب" : "min"}: {it.reorder_threshold})</span>
                  </span>
                </div>
              </div>
            ))}
          </div>

          {storeMovements.length > 0 && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
              <div className="border-b border-slate-100 px-4 py-2.5 text-xs font-extrabold dark:border-white/10">
                {isAr ? "آخر حركات المخزن" : "Recent Store Stock Movements"}
              </div>
              <table className="w-full text-xs">
                <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  <tr>
                    <th className="px-3 py-2 text-start">SKU</th>
                    <th className="px-3 py-2 text-start">{isAr ? "الحركة" : "Type"}</th>
                    <th className="px-3 py-2 text-start">{isAr ? "الكمية" : "Qty"}</th>
                    <th className="px-3 py-2 text-start">{isAr ? "المستلم / البلاغ" : "Recipient / Ticket"}</th>
                    <th className="px-3 py-2 text-start">{isAr ? "ملاحظات" : "Notes"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                  {storeMovements.slice(0, 15).map((m) => (
                    <tr key={m.id}>
                      <td className="px-3 py-2 font-mono font-bold">{m.sku}</td>
                      <td className="px-3 py-2">{m.movement_type}</td>
                      <td className="px-3 py-2 font-mono font-bold">{m.quantity}</td>
                      <td className="px-3 py-2">
                        {m.recipient_student_name_ar || m.recipient_user_name_ar || m.ticket_number || "—"}
                      </td>
                      <td className="px-3 py-2 text-slate-500">{m.notes || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ============================================================
          TAB 4: SCAN-TO-REPORT QR ROOM MAINTENANCE HELPDESK
         ============================================================ */}
      {activeTab === "qr_maintenance" && (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            {/* Room QR Plaque & Token Generator */}
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
              <h3 className="text-sm font-extrabold">
                {isAr
                  ? `🏷️ لوحة QR الصيانة لـ ${sector?.room_term_ar || "القاعة / الفصل"} (HMAC-SHA256)`
                  : `🏷️ ${sector?.room_term_en || "Room"} Maintenance QR Plaque (HMAC-SHA256)`}
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={selectedQrRoomId}
                  onChange={(e) => setSelectedQrRoomId(e.target.value)}
                  className="min-w-[200px] flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "— اختر القاعة —" : "— Select Room —"}</option>
                  {(overview?.rooms || []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.room_code} — {isAr ? r.name_ar : r.name_en} ({r.seating_capacity})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!selectedQrRoomId || busy}
                  onClick={() => void handleLoadRoomQr(selectedQrRoomId)}
                  className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {isAr ? "توليد QR القاعة" : "Generate Room QR"}
                </button>
                <button
                  type="button"
                  disabled={!selectedQrRoomId || busy}
                  onClick={() => {
                    const rm = overview?.rooms.find((x) => x.id === selectedQrRoomId);
                    void handleDownloadRoomPlaquePdf(selectedQrRoomId, rm?.room_code);
                  }}
                  className="rounded-lg border border-teal-300 bg-teal-50 px-3 py-2 text-xs font-bold text-teal-800 hover:bg-teal-100 dark:border-teal-500/30 dark:bg-teal-500/15 dark:text-teal-200"
                >
                  {isAr ? "🖨️ طباعة لوحة QR PDF" : "🖨️ Room QR Plaque PDF"}
                </button>
              </div>

              {roomQr && (
                <div className="flex flex-wrap items-center gap-4 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 dark:border-indigo-500/30 dark:bg-indigo-500/10">
                  <img
                    src={roomQr.qr_data_uri}
                    alt={roomQr.room_code}
                    className="h-28 w-28 rounded-lg border border-slate-200 bg-white p-1"
                  />
                  <div className="min-w-0 flex-1 space-y-1 text-xs">
                    <div className="font-extrabold text-indigo-900 dark:text-indigo-200">
                      {roomQr.room_code} — {isAr ? roomQr.room_name_ar : roomQr.room_name_en}
                    </div>
                    <div className="text-[11px] text-slate-600 dark:text-slate-300">
                      {isAr ? roomQr.building_name_ar : roomQr.building_name_en} ·{" "}
                      {isAr ? `السعة: ${roomQr.seating_capacity}` : `Capacity: ${roomQr.seating_capacity}`}
                    </div>
                    <div className="break-all rounded bg-white/80 p-1.5 font-mono text-[10px] text-slate-700 dark:bg-slate-950 dark:text-slate-300" dir="ltr">
                      {roomQr.qr_token}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Scan-to-Report QR Ticket Submission */}
            {overview?.capabilities.can_report_tickets && (
              <form
                onSubmit={handleSubmitQrScanTicket}
                className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
              >
                <h3 className="text-sm font-extrabold">
                  {isAr ? "📲 فتح بلاغ صيانة فوري بمسح QR القاعة" : "📲 Scan-to-Report QR Maintenance Ticket"}
                </h3>
                <input
                  required
                  value={scanForm.qr_token}
                  onChange={(e) => setScanForm((p) => ({ ...p, qr_token: e.target.value }))}
                  placeholder="eduerp-room-mnt://v1/{tenant}/{room_id}?sig=..."
                  dir="ltr"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <div className="grid gap-2.5 sm:grid-cols-3">
                  <select
                    value={scanForm.issue_category}
                    onChange={(e) => setScanForm((p) => ({ ...p, issue_category: e.target.value }))}
                    className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    {ISSUE_CATEGORIES.map((c) => (
                      <option key={c.code} value={c.code}>
                        {isAr ? c.ar : c.en}
                      </option>
                    ))}
                  </select>
                  <select
                    value={scanForm.priority}
                    onChange={(e) =>
                      setScanForm((p) => ({
                        ...p,
                        priority: e.target.value as "LOW" | "MEDIUM" | "HIGH" | "CRITICAL_SAFETY",
                      }))
                    }
                    className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="LOW">LOW</option>
                    <option value="MEDIUM">MEDIUM</option>
                    <option value="HIGH">HIGH</option>
                    <option value="CRITICAL_SAFETY">CRITICAL_SAFETY</option>
                  </select>
                  <select
                    value={scanForm.asset_id}
                    onChange={(e) => setScanForm((p) => ({ ...p, asset_id: e.target.value }))}
                    className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "— أصل مرتبط (اختياري) —" : "— Linked Asset (opt.) —"}</option>
                    {assets.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.asset_tag} — {isAr ? a.name_ar : a.name_en}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  required
                  value={scanForm.title}
                  onChange={(e) => setScanForm((p) => ({ ...p, title: e.target.value }))}
                  placeholder={isAr ? "عنوان العطل (مثال: تعطل جهاز العرض)" : "Issue title (e.g. Projector lamp failure)"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <textarea
                  rows={2}
                  value={scanForm.description}
                  onChange={(e) => setScanForm((p) => ({ ...p, description: e.target.value }))}
                  placeholder={isAr ? "تفاصيل العطل والملاحظات" : "Details & observations"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  {isAr ? "إرسال بلاغ الصيانة بالـ QR" : "Submit QR Maintenance Report"}
                </button>
              </form>
            )}
          </div>

          {/* Maintenance Tickets Table */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                <tr>
                  <th className="px-3 py-2.5 text-start">{isAr ? "البلاغ والقاعة" : "Ticket & Room"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الأولوية والتصنيف" : "SLA & Category"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "الحالة والتكلفة" : "Status & Cost"}</th>
                  <th className="px-3 py-2.5 text-start">{isAr ? "تعيين فني وإغلاق الصيانة" : "Technician & Resolution"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                {tickets.map((t) => {
                  const ed = ticketEdits[t.id] || {
                    assigned_to_user_id: t.assigned_to_user_id || "",
                    repair_cost: String(t.repair_cost || 0),
                    resolution_notes: t.resolution_notes || "",
                    spare_item_id: "",
                    spare_quantity: "1",
                  };
                  const setEd = (patch: Partial<typeof ed>) =>
                    setTicketEdits((prev) => ({ ...prev, [t.id]: { ...ed, ...patch } }));
                  return (
                    <tr key={t.id} className="align-top hover:bg-slate-50/70 dark:hover:bg-white/5">
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                            {t.ticket_number}
                          </span>
                          {t.reported_via_qr && (
                            <span className="rounded bg-teal-100 px-1.5 py-0.5 text-[10px] font-extrabold text-teal-800 dark:bg-teal-500/20 dark:text-teal-200">
                              QR
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 font-bold">{t.title}</div>
                        <div className="text-[11px] text-slate-500">
                          {t.room_code} — {isAr ? t.room_name_ar : t.room_name_en}
                          {t.asset_tag ? ` · ${t.asset_tag}` : ""}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                            t.priority === "CRITICAL_SAFETY"
                              ? "bg-rose-600 text-white"
                              : t.priority === "HIGH"
                                ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                                : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                          }`}
                        >
                          {t.priority}
                        </span>
                        <div className="mt-1 text-[11px] text-slate-500">{t.issue_category}</div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            t.status === "VERIFIED_CLOSED" || t.status === "RESOLVED"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                              : t.status === "IN_PROGRESS"
                                ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200"
                                : "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                          }`}
                        >
                          {t.status}
                        </span>
                        <div className="mt-1 font-mono text-[11px]" dir="ltr">
                          {fmtMoney(t.repair_cost, currency)}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        {overview?.capabilities.can_manage_tickets ? (
                          <div className="space-y-1.5">
                            <div className="flex flex-wrap gap-1.5">
                              <select
                                value={ed.assigned_to_user_id}
                                onChange={(e) => setEd({ assigned_to_user_id: e.target.value })}
                                className="rounded border px-2 py-1 text-[11px] dark:bg-slate-950"
                              >
                                <option value="">{isAr ? "— تعيين فني —" : "— Assign Tech —"}</option>
                                {(overview?.users || []).map((u) => (
                                  <option key={u.id} value={u.id}>
                                    {isAr ? u.full_name_ar || u.username : u.full_name_en || u.username}
                                  </option>
                                ))}
                              </select>
                              <input
                                type="number"
                                min={0}
                                step="0.01"
                                value={ed.repair_cost}
                                onChange={(e) => setEd({ repair_cost: e.target.value })}
                                placeholder={isAr ? "تكلفة الصيانة" : "Repair cost"}
                                className="w-24 rounded border px-2 py-1 text-[11px] dark:bg-slate-950"
                              />
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              {t.status === "OPEN" && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleUpdateTicketStatus(t, "IN_PROGRESS")}
                                  className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-bold text-white"
                                >
                                  {isAr ? "بدء الصيانة" : "Start Repair"}
                                </button>
                              )}
                              {(t.status === "OPEN" || t.status === "IN_PROGRESS") && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleUpdateTicketStatus(t, "RESOLVED")}
                                  className="rounded bg-teal-600 px-2.5 py-1 text-[11px] font-bold text-white"
                                >
                                  {isAr ? "تم الإصلاح" : "Resolve"}
                                </button>
                              )}
                              {t.status === "RESOLVED" && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleUpdateTicketStatus(t, "VERIFIED_CLOSED")}
                                  className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white"
                                >
                                  {isAr ? "اعتماد وإغلاق" : "Verify & Close"}
                                </button>
                              )}
                            </div>
                          </div>
                        ) : (
                          <span className="text-slate-400">
                            {isAr ? t.assigned_to_name_ar || "—" : t.assigned_to_name_en || "—"}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {tickets.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد بلاغات صيانة حالياً." : "No maintenance tickets yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
