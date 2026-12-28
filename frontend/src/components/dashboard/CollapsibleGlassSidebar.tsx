"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { normalizeInstitutionType } from "@/lib/institutionTerms";

export type SidebarMode = "RAIL_AUTOHIDE" | "EDGE_AUTOHIDE" | "PINNED";

export type SidebarSectionId =
  | "executive_setup"
  | "admissions_students"
  | "academics_lms"
  | "finance_budget"
  | "hr_payroll"
  | "campus_ops_platform";

export interface SidebarNavItem<TId extends string = string> {
  id: TId;
  sectionId: SidebarSectionId;
  labelAr: string;
  labelEn: string;
  badgeCount?: number;
  badgeTone?: "rose" | "amber" | "indigo" | "emerald";
  keywords?: string;
}

export interface SidebarSectionMeta {
  id: SidebarSectionId;
  titleAr: string;
  titleEn: string;
  shortAr: string;
  shortEn: string;
}

export const SIDEBAR_MODE_STORAGE_KEY = "eduerp_sidebar_mode";

export function getSidebarSectionsMeta(institutionType?: string | null): SidebarSectionMeta[] {
  const inst = normalizeInstitutionType(institutionType);
  const isUni = inst === "COLLEGE_UNIVERSITY";
  const isInst = inst === "TRAINING_INSTITUTE";
  const isKg = inst === "KINDERGARTEN_NURSERY";

  return [
    {
      id: "executive_setup",
      titleAr: "القيادة والتهيئة المؤسسية",
      titleEn: "Executive & Setup",
      shortAr: "القيادة",
      shortEn: "Executive",
    },
    {
      id: "admissions_students",
      titleAr: isUni
        ? "القبول وشؤون الطلاب الجامعيين"
        : isInst
          ? "القبول وشؤون المتدربين"
          : isKg
            ? "التسجيل وشؤون الأطفال والرعاية"
            : "القبول وشؤون الطلاب",
      titleEn: isUni
        ? "Admissions & University Students"
        : isInst
          ? "Admissions & Trainees"
          : isKg
            ? "Enrollment & Child Care"
            : "Admissions & Student Affairs",
      shortAr: isInst ? "المتدربون" : isKg ? "الأطفال" : "الطلاب",
      shortEn: isInst ? "Trainees" : isKg ? "Children" : "Students",
    },
    {
      id: "academics_lms",
      titleAr: isUni
        ? "الشؤون الأكاديمية والتعليم الإلكتروني"
        : isInst
          ? "البرامج التدريبية والتعلم الإلكتروني"
          : isKg
            ? "الأنشطة التعليمية والمناهج"
            : "الشؤون الأكاديمية والتعليم الإلكتروني",
      titleEn: isInst
        ? "Training, LMS & Credentials"
        : "Academics, LMS & Credentials",
      shortAr: isInst ? "التدريب" : "الأكاديمية",
      shortEn: isInst ? "Training" : "Academics",
    },
    {
      id: "finance_budget",
      titleAr: "الإدارة المالية والموازنة",
      titleEn: "Finance, GL & Budget",
      shortAr: "المالية",
      shortEn: "Finance",
    },
    {
      id: "hr_payroll",
      titleAr: isUni
        ? "هيئة التدريس والموارد والرواتب"
        : isInst
          ? "المدربون والموارد البشرية والرواتب"
          : "الموارد البشرية والرواتب",
      titleEn: isUni
        ? "Faculty, HR & Biometric Payroll"
        : "HR & Biometric Payroll",
      shortAr: "الموارد",
      shortEn: "HR & Payroll",
    },
    {
      id: "campus_ops_platform",
      titleAr: "الخدمات المساندة والبنية التحتية",
      titleEn: "Campus Operations & Platform",
      shortAr: "الخدمات",
      shortEn: "Operations",
    },
  ];
}

export function SidebarSectionIcon({
  sectionId,
  className = "h-4 w-4 shrink-0",
}: {
  sectionId: SidebarSectionId | "favorites";
  className?: string;
}) {
  switch (sectionId) {
    case "favorites":
      return (
        <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
          <path d="M12 2.75l2.78 5.63 6.22.9-4.5 4.39 1.06 6.19L12 16.93l-5.56 2.93 1.06-6.19-4.5-4.39 6.22-.9L12 2.75z" />
        </svg>
      );
    case "executive_setup":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <path d="M3 10.5L12 4l9 6.5" />
          <path d="M5 10.5V19h14v-8.5" />
          <path d="M9 19v-5h6v5" />
          <path d="M3 20h18" />
        </svg>
      );
    case "admissions_students":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <path d="M22 10L12 5 2 10l10 5 10-5z" />
          <path d="M6 12.2v5.1c0 1.4 2.7 2.7 6 2.7s6-1.3 6-2.7v-5.1" />
          <path d="M22 10v6" />
        </svg>
      );
    case "academics_lms":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
          <path d="M8 7h8" />
          <path d="M8 11h6" />
        </svg>
      );
    case "finance_budget":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <rect x="2.5" y="5" width="19" height="14" rx="2.5" />
          <path d="M2.5 10h19" />
          <circle cx="16.5" cy="14.5" r="1.5" />
          <path d="M6.5 14.5h5" />
        </svg>
      );
    case "hr_payroll":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
          <circle cx="9" cy="7" r="3.5" />
          <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
          <path d="M16 3.13a3.5 3.5 0 0 1 0 6.75" />
        </svg>
      );
    case "campus_ops_platform":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
        </svg>
      );
  }
}

function highlightMatch(text: string, query: string): React.ReactNode {
  const q = query.trim();
  if (!q) return text;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx === -1) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="rounded bg-amber-300/70 px-0.5 text-slate-950 dark:bg-amber-400/35 dark:text-amber-100">
        {text.slice(idx, idx + q.length)}
      </mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export interface CollapsibleGlassSidebarProps<TId extends string = string> {
  items: Array<SidebarNavItem<TId>>;
  activeId: TId;
  onSelect: (id: TId) => void;
  institutionType?: string | null;
  tenantSlug?: string | null;
  isAr: boolean;
  dir: "rtl" | "ltr";
  brandName: string;
  brandLogoUrl?: string | null;
  logoScalePct?: number;
  sidebarBgHex?: string | null;
  entityTypeLabel: string;
  sectorShortLabel: string;
  publicSiteLabel: string;
  portalTitle: string;
  mobileOpen: boolean;
  onMobileClose: () => void;
  mode: SidebarMode;
  onModeChange: (next: SidebarMode) => void;
  /** Controlled external reveal signal (e.g., header trigger pill in EDGE_AUTOHIDE mode) */
  forcePeekOpen?: boolean;
  onForcePeekClose?: () => void;
}

export function CollapsibleGlassSidebar<TId extends string = string>({
  items,
  activeId,
  onSelect,
  institutionType,
  tenantSlug,
  isAr,
  dir,
  brandName,
  brandLogoUrl,
  logoScalePct = 100,
  sidebarBgHex,
  entityTypeLabel,
  sectorShortLabel,
  publicSiteLabel,
  portalTitle,
  mobileOpen,
  onMobileClose,
  mode,
  onModeChange,
  forcePeekOpen = false,
  onForcePeekClose,
}: CollapsibleGlassSidebarProps<TId>) {
  const [isHovered, setIsHovered] = useState(false);
  const [filterQuery, setFilterQuery] = useState("");
  const [favorites, setFavorites] = useState<string[]>([]);
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    favorites: true,
    executive_setup: true,
    admissions_students: true,
    academics_lms: false,
    finance_budget: false,
    hr_payroll: false,
    campus_ops_platform: false,
  });

  const leaveTimerRef = useRef<number | null>(null);
  const filterInputRef = useRef<HTMLInputElement | null>(null);

  const favStorageKey = useMemo(
    () => `eduerp_sidebar_favorites_${(tenantSlug || "default").toLowerCase()}`,
    [tenantSlug],
  );

  // Load persisted favorites on mount / tenant change
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(favStorageKey);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          setFavorites(parsed.filter((x): x is string => typeof x === "string"));
          return;
        }
      }
      setFavorites([]);
    } catch {
      setFavorites([]);
    }
  }, [favStorageKey]);

  const toggleFavorite = useCallback(
    (id: string) => {
      setFavorites((prev) => {
        const next = prev.includes(id) ? prev.filter((x) => x !== id) : [id, ...prev].slice(0, 10);
        try {
          window.localStorage.setItem(favStorageKey, JSON.stringify(next));
        } catch {
          // ignore storage quota errors
        }
        return next;
      });
    },
    [favStorageKey],
  );

  const sectionsMeta = useMemo(
    () => getSidebarSectionsMeta(institutionType),
    [institutionType],
  );

  const activeItem = useMemo(
    () => items.find((it) => it.id === activeId) || items[0],
    [items, activeId],
  );

  // Auto-expand the section containing activeId whenever activeId changes
  useEffect(() => {
    if (!activeItem?.sectionId) return;
    setExpandedSections((prev) => {
      if (prev[activeItem.sectionId]) return prev;
      return { ...prev, [activeItem.sectionId]: true };
    });
  }, [activeItem?.sectionId]);

  // Cleanup hover leave timer on unmount
  useEffect(() => {
    return () => {
      if (leaveTimerRef.current !== null) {
        window.clearTimeout(leaveTimerRef.current);
      }
    };
  }, []);

  const cancelLeaveTimer = useCallback(() => {
    if (leaveTimerRef.current !== null) {
      window.clearTimeout(leaveTimerRef.current);
      leaveTimerRef.current = null;
    }
  }, []);

  const handleMouseEnter = useCallback(() => {
    cancelLeaveTimer();
    setIsHovered(true);
  }, [cancelLeaveTimer]);

  const handleMouseLeave = useCallback(() => {
    cancelLeaveTimer();
    leaveTimerRef.current = window.setTimeout(() => {
      setIsHovered(false);
      onForcePeekClose?.();
      leaveTimerRef.current = null;
    }, 180);
  }, [cancelLeaveTimer, onForcePeekClose]);

  const handleSelectItem = useCallback(
    (id: TId) => {
      onSelect(id);
      onMobileClose();
      if (mode !== "PINNED") {
        cancelLeaveTimer();
        setIsHovered(false);
        onForcePeekClose?.();
      }
    },
    [onSelect, onMobileClose, mode, cancelLeaveTimer, onForcePeekClose],
  );

  const normalizedQuery = filterQuery.trim().toLowerCase();

  const groupedSections = useMemo(() => {
    return sectionsMeta
      .map((sec) => {
        const secItems = items.filter((it) => it.sectionId === sec.id);
        if (!normalizedQuery) {
          return { meta: sec, items: secItems, totalInSection: secItems.length };
        }
        const sectionMatches =
          sec.titleAr.toLowerCase().includes(normalizedQuery) ||
          sec.titleEn.toLowerCase().includes(normalizedQuery);
        const matched = sectionMatches
          ? secItems
          : secItems.filter(
              (it) =>
                it.labelAr.toLowerCase().includes(normalizedQuery) ||
                it.labelEn.toLowerCase().includes(normalizedQuery) ||
                it.id.toLowerCase().includes(normalizedQuery) ||
                (it.keywords || "").toLowerCase().includes(normalizedQuery),
            );
        return { meta: sec, items: matched, totalInSection: secItems.length };
      })
      .filter((g) => g.items.length > 0);
  }, [sectionsMeta, items, normalizedQuery]);

  const favoriteItems = useMemo(() => {
    const byId = new Map(items.map((it) => [it.id as string, it]));
    const resolved = favorites
      .map((fid) => byId.get(fid))
      .filter((x): x is SidebarNavItem<TId> => Boolean(x));
    if (!normalizedQuery) return resolved;
    return resolved.filter(
      (it) =>
        it.labelAr.toLowerCase().includes(normalizedQuery) ||
        it.labelEn.toLowerCase().includes(normalizedQuery) ||
        it.id.toLowerCase().includes(normalizedQuery),
    );
  }, [items, favorites, normalizedQuery]);

  const allExpanded = useMemo(
    () => sectionsMeta.every((sec) => expandedSections[sec.id] !== false),
    [sectionsMeta, expandedSections],
  );

  const toggleAllSections = useCallback(() => {
    const nextVal = !allExpanded;
    setExpandedSections((prev) => {
      const updated: Record<string, boolean> = { ...prev, favorites: true };
      for (const sec of sectionsMeta) {
        updated[sec.id] = nextVal;
      }
      return updated;
    });
  }, [allExpanded, sectionsMeta]);

  const toggleSection = useCallback((secId: string) => {
    setExpandedSections((prev) => ({ ...prev, [secId]: !prev[secId] }));
  }, []);

  const isExpandedDesktop = mode === "PINNED" || isHovered || forcePeekOpen;
  const isEdgeHiddenCollapsed = mode === "EDGE_AUTOHIDE" && !isHovered && !forcePeekOpen;
  const isRailCollapsed = mode === "RAIL_AUTOHIDE" && !isHovered && !forcePeekOpen;

  const effectiveLogoUrl =
    brandLogoUrl &&
    !brandLogoUrl.endsWith("/default-school-logo.svg") &&
    !brandLogoUrl.endsWith("/logo-light.svg")
      ? brandLogoUrl
      : "/brand/eduerp-logo-128.png";
  const clampedLogoScale = Math.min(150, Math.max(50, Number(logoScalePct) || 100)) / 100;
  const sidebarCustomStyle: React.CSSProperties | undefined = sidebarBgHex
    ? { backgroundColor: `${sidebarBgHex}EB` }
    : undefined;

  const modeOptions: Array<{
    value: SidebarMode;
    icon: string;
    labelAr: string;
    labelEn: string;
    shortAr: string;
    shortEn: string;
  }> = useMemo(
    () => [
      {
        value: "PINNED",
        icon: "📌",
        labelAr: "تثبيت",
        labelEn: "Pin Open",
        shortAr: "تثبيت",
        shortEn: "Pin",
      },
      {
        value: "RAIL_AUTOHIDE",
        icon: "👁️",
        labelAr: "إخفاء تلقائي عند إبعاد الماوس",
        labelEn: "Auto-Hide Rail on Mouse Leave",
        shortAr: "تلقائي",
        shortEn: "Auto",
      },
      {
        value: "EDGE_AUTOHIDE",
        icon: "↔",
        labelAr: "إخفاء كامل للحافة",
        labelEn: "Full Edge Auto-Hide",
        shortAr: "حافة",
        shortEn: "Edge",
      },
    ],
    [],
  );

  const renderExpandedTree = (isMobileDrawer: boolean) => (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header: Brand + 1-Click Mode Switcher */}
      <div className="shrink-0 border-b border-slate-200/60 px-3.5 pb-3 pt-3.5 dark:border-white/10">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2.5">
              <div
                className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-indigo-400/25 bg-white/90 p-1 shadow-sm dark:bg-slate-900/90"
              >
                <img
                  src={effectiveLogoUrl}
                  alt={brandName}
                  style={{ transform: `scale(${clampedLogoScale})` }}
                  onError={(e) => {
                    const img = e.currentTarget;
                    if (!img.dataset.fallback) {
                      img.dataset.fallback = "1";
                      img.src = "/brand/eduerp-logo-128.png";
                    }
                  }}
                  className="h-full w-full object-contain transition-transform"
                />
              </div>
              <div className="min-w-0">
                <div
                  className="truncate text-xs font-extrabold leading-tight"
                  style={{ color: "var(--brand-primary)" }}
                  title={brandName}
                >
                  {brandName}
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                  <span className="truncate">{entityTypeLabel}</span>
                  <span className="opacity-50">•</span>
                  <span className="truncate">{sectorShortLabel}</span>
                </div>
              </div>
            </div>
          </div>

          {isMobileDrawer && (
            <button
              type="button"
              onClick={onMobileClose}
              aria-label={isAr ? "إغلاق القائمة" : "Close sidebar"}
              className="rounded-lg border border-slate-200/70 px-2 py-1 text-xs font-bold text-slate-600 hover:bg-slate-200/50 dark:border-white/15 dark:text-slate-300 dark:hover:bg-white/10"
            >
              ✕
            </button>
          )}
        </div>

        {/* 1-Click Mode Switcher (Desktop) */}
        {!isMobileDrawer && (
          <div
            role="radiogroup"
            aria-label={isAr ? "وضع القائمة الجانبية" : "Sidebar display mode"}
            className="mt-2.5 grid grid-cols-3 gap-1 rounded-xl border border-slate-200/70 bg-slate-100/70 p-1 dark:border-white/10 dark:bg-slate-900/60"
          >
            {modeOptions.map((opt) => {
              const active = mode === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  title={`${isAr ? opt.labelAr : opt.labelEn} (Ctrl+B)`}
                  onClick={() => onModeChange(opt.value)}
                  className={`flex items-center justify-center gap-1 rounded-lg px-1.5 py-1 text-[10px] font-bold transition-all ${
                    active
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "text-slate-600 hover:bg-white/70 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-white/10 dark:hover:text-white"
                  }`}
                >
                  <span className="text-[11px] leading-none">{opt.icon}</span>
                  <span className="truncate">{isAr ? opt.shortAr : opt.shortEn}</span>
                </button>
              );
            })}
          </div>
        )}

        {/* Quick-Filter Input */}
        <div className="relative mt-2.5">
          <input
            ref={isMobileDrawer ? undefined : filterInputRef}
            id={isMobileDrawer ? "sidebar-nav-filter-mobile" : "sidebar-nav-filter"}
            name={isMobileDrawer ? "sidebar_nav_filter_mobile" : "sidebar_nav_filter"}
            type="search"
            value={filterQuery}
            onChange={(e) => setFilterQuery(e.target.value)}
            placeholder={isAr ? "🔍 ابحث في الأقسام..." : "🔍 Filter sections & modules..."}
            aria-label={isAr ? "ابحث في الأقسام" : "Filter sections"}
            className="w-full rounded-xl border border-slate-200/80 bg-white/75 py-1.5 pe-7 ps-3 text-xs text-slate-900 outline-none backdrop-blur-md transition placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-white/15 dark:bg-slate-900/70 dark:text-slate-100 dark:placeholder:text-slate-400"
          />
          {filterQuery && (
            <button
              type="button"
              onClick={() => setFilterQuery("")}
              aria-label={isAr ? "مسح البحث" : "Clear filter"}
              className="absolute end-2 top-1/2 -translate-y-1/2 rounded px-1 text-[11px] font-bold text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
            >
              ✕
            </button>
          )}
        </div>

        {/* Expand/Collapse All + Quick Links */}
        <div className="mt-2 flex items-center justify-between gap-2 text-[10px] text-slate-500 dark:text-slate-400">
          <div className="flex items-center gap-1.5 truncate">
            <Link href="/" target="_blank" className="truncate hover:text-indigo-600 hover:underline dark:hover:text-indigo-300">
              {publicSiteLabel} ↗
            </Link>
            <span>·</span>
            <Link href="/portal" className="truncate hover:text-indigo-600 hover:underline dark:hover:text-indigo-300">
              {portalTitle}
            </Link>
          </div>
          <button
            type="button"
            onClick={toggleAllSections}
            className="shrink-0 rounded-md px-1.5 py-0.5 font-bold text-indigo-700 hover:bg-indigo-500/10 dark:text-indigo-300"
          >
            {allExpanded
              ? isAr
                ? "طي الكل"
                : "Collapse"
              : isAr
                ? "توسيع الكل"
                : "Expand"}
          </button>
        </div>
      </div>

      {/* Scrollable Hierarchical Tree */}
      <nav
        aria-label={isAr ? "التنقل الرئيسي للوحة التحكم" : "Dashboard Navigation"}
        className="erp-thin-scroll flex-1 space-y-2 overflow-y-auto px-2.5 py-3"
      >
        {/* 0. Favorites Section */}
        {favoriteItems.length > 0 && (
          <div className="rounded-xl border border-amber-300/40 bg-amber-50/45 p-1.5 dark:border-amber-400/20 dark:bg-amber-500/10">
            <button
              type="button"
              onClick={() => toggleSection("favorites")}
              className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-start text-[11px] font-extrabold text-amber-800 transition hover:bg-amber-500/10 dark:text-amber-200"
            >
              <span className="flex min-w-0 items-center gap-2">
                <SidebarSectionIcon sectionId="favorites" className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                <span className="truncate">
                  {isAr ? "المفضلة والوصول السريع" : "Favorites & Quick Access"}
                </span>
              </span>
              <span className="flex shrink-0 items-center gap-1.5">
                <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold">
                  {favoriteItems.length}
                </span>
                <span className="text-[10px] opacity-70">
                  {expandedSections.favorites !== false ? "▾" : isAr ? "◂" : "▸"}
                </span>
              </span>
            </button>
            {(expandedSections.favorites !== false || Boolean(normalizedQuery)) && (
              <div className="mt-1 space-y-0.5">
                {favoriteItems.map((item) => {
                  const isActive = activeId === item.id;
                  const label = isAr ? item.labelAr : item.labelEn;
                  return (
                    <div
                      key={`fav-${item.id}`}
                      className={`group flex items-center gap-1 rounded-lg transition ${
                        isActive
                          ? "bg-indigo-600 text-white shadow-sm"
                          : "text-slate-700 hover:bg-white/75 dark:text-slate-200 dark:hover:bg-white/10"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => handleSelectItem(item.id)}
                        className="flex min-w-0 flex-1 items-center justify-between gap-2 px-2.5 py-1.5 text-start text-xs font-semibold"
                      >
                        <span className="truncate">{highlightMatch(label, filterQuery)}</span>
                        {item.badgeCount && item.badgeCount > 0 ? (
                          <span className="shrink-0 rounded-full bg-rose-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                            {item.badgeCount}
                          </span>
                        ) : null}
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleFavorite(item.id);
                        }}
                        title={isAr ? "إزالة من المفضلة" : "Remove from favorites"}
                        aria-label={isAr ? "إزالة من المفضلة" : "Remove from favorites"}
                        className={`px-2 py-1 text-xs transition ${
                          isActive
                            ? "text-amber-200 hover:text-white"
                            : "text-amber-500 hover:text-amber-600"
                        }`}
                      >
                        ★
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* 1..6 Collapsible Hierarchical Sections */}
        {groupedSections.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300/70 px-3 py-6 text-center text-xs text-slate-500 dark:border-white/15 dark:text-slate-400">
            {isAr ? "لا توجد أقسام مطابقة لبحثك." : "No sections match your filter."}
          </div>
        ) : (
          groupedSections.map(({ meta, items: secItems }) => {
            const hasActiveChild = secItems.some((it) => it.id === activeId);
            const isOpen = Boolean(normalizedQuery) || expandedSections[meta.id] === true;
            const totalBadges = secItems.reduce((sum, it) => sum + (it.badgeCount || 0), 0);
            const secTitle = isAr ? meta.titleAr : meta.titleEn;

            return (
              <div
                key={meta.id}
                className={`rounded-xl border transition-colors ${
                  hasActiveChild
                    ? "border-indigo-400/40 bg-indigo-50/40 dark:border-indigo-400/25 dark:bg-indigo-500/10"
                    : "border-transparent bg-white/35 hover:border-slate-200/70 dark:bg-white/[0.03] dark:hover:border-white/10"
                }`}
              >
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => toggleSection(meta.id)}
                  className="flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-start transition hover:bg-white/60 dark:hover:bg-white/5"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg transition ${
                        hasActiveChild
                          ? "bg-indigo-600 text-white shadow-xs"
                          : "bg-slate-200/70 text-slate-700 dark:bg-white/10 dark:text-slate-200"
                      }`}
                    >
                      <SidebarSectionIcon sectionId={meta.id} className="h-3.5 w-3.5" />
                    </span>
                    <span className="min-w-0 truncate text-[11px] font-extrabold text-slate-800 dark:text-slate-100">
                      {highlightMatch(secTitle, filterQuery)}
                    </span>
                  </span>

                  <span className="flex shrink-0 items-center gap-1.5">
                    {hasActiveChild && !isOpen && (
                      <span
                        className="h-2 w-2 rounded-full bg-indigo-500 shadow-[0_0_8px_rgba(99,102,241,0.8)]"
                        title={isAr ? "يحتوي القسم النشط" : "Contains active screen"}
                      />
                    )}
                    {totalBadges > 0 && !isOpen && (
                      <span className="rounded-full bg-rose-600 px-1.5 py-0.5 font-mono text-[9px] font-bold text-white">
                        {totalBadges}
                      </span>
                    )}
                    <span className="rounded-full bg-slate-200/70 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-600 dark:bg-white/10 dark:text-slate-300">
                      {secItems.length}
                    </span>
                    <span className="text-[10px] text-slate-400">
                      {isOpen ? "▾" : isAr ? "◂" : "▸"}
                    </span>
                  </span>
                </button>

                {isOpen && (
                  <div className="space-y-0.5 px-1.5 pb-2 pt-0.5">
                    {secItems.map((item) => {
                      const isActive = activeId === item.id;
                      const isFav = favorites.includes(item.id);
                      const label = isAr ? item.labelAr : item.labelEn;

                      return (
                        <div
                          key={item.id}
                          className={`group flex items-center gap-0.5 rounded-lg transition ${
                            isActive
                              ? "bg-indigo-600 text-white shadow-sm"
                              : "text-slate-700 hover:bg-white/80 dark:text-slate-300 dark:hover:bg-white/10"
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => handleSelectItem(item.id)}
                            className="flex min-w-0 flex-1 items-center justify-between gap-2 px-2.5 py-1.5 text-start text-xs font-semibold"
                          >
                            <span className="flex min-w-0 items-center gap-2">
                              <span
                                className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                                  isActive
                                    ? "bg-white"
                                    : "bg-slate-400/60 group-hover:bg-indigo-500 dark:bg-slate-500"
                                }`}
                              />
                              <span className="truncate">{highlightMatch(label, filterQuery)}</span>
                            </span>
                            {item.badgeCount && item.badgeCount > 0 ? (
                              <span className="shrink-0 rounded-full bg-rose-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                                {item.badgeCount}
                              </span>
                            ) : null}
                          </button>

                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleFavorite(item.id);
                            }}
                            title={
                              isFav
                                ? isAr
                                  ? "إزالة من المفضلة"
                                  : "Remove from favorites"
                                : isAr
                                  ? "تثبيت في المفضلة"
                                  : "Pin to favorites"
                            }
                            aria-label={
                              isFav
                                ? isAr
                                  ? "إزالة من المفضلة"
                                  : "Remove from favorites"
                                : isAr
                                  ? "تثبيت في المفضلة"
                                  : "Pin to favorites"
                            }
                            className={`px-1.5 py-1 text-xs transition ${
                              isFav
                                ? isActive
                                  ? "text-amber-200 opacity-100"
                                  : "text-amber-500 opacity-100"
                                : isActive
                                  ? "text-white/60 opacity-0 hover:text-white group-hover:opacity-100"
                                  : "text-slate-400 opacity-0 hover:text-amber-500 group-hover:opacity-100"
                            }`}
                          >
                            {isFav ? "★" : "☆"}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })
        )}
      </nav>

      {/* Footer Shortcut Hint */}
      {!isMobileDrawer && (
        <div className="shrink-0 border-t border-slate-200/60 px-3.5 py-2 text-[10px] text-slate-500 dark:border-white/10 dark:text-slate-400">
          <div className="flex items-center justify-between gap-2">
            <span>{isAr ? "تبديل سريع للقائمة" : "Quick Toggle"}</span>
            <kbd className="rounded border border-slate-300/70 bg-white/70 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-700 dark:border-white/15 dark:bg-slate-800/80 dark:text-slate-200">
              Ctrl+B
            </kbd>
          </div>
        </div>
      )}
    </div>
  );

  const renderCollapsedRail = () => (
    <div className="flex h-full flex-col items-center justify-between py-3">
      {/* Brand Initials */}
      <div className="flex flex-col items-center gap-2.5">
        <button
          type="button"
          onClick={handleMouseEnter}
          title={brandName}
          className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl border border-indigo-400/25 bg-white/90 p-1 shadow-md transition hover:scale-105 dark:bg-slate-900/90"
        >
          <img
            src={effectiveLogoUrl}
            alt={brandName}
            style={{ transform: `scale(${clampedLogoScale})` }}
            onError={(e) => {
              const img = e.currentTarget;
              if (!img.dataset.fallback) {
                img.dataset.fallback = "1";
                img.src = "/brand/eduerp-logo-128.png";
              }
            }}
            className="h-full w-full object-contain"
          />
        </button>

        {/* Search shortcut icon */}
        <button
          type="button"
          onClick={() => {
            handleMouseEnter();
            window.setTimeout(() => filterInputRef.current?.focus(), 160);
          }}
          title={isAr ? "ابحث في الأقسام" : "Filter sections"}
          aria-label={isAr ? "ابحث في الأقسام" : "Filter sections"}
          className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/70 bg-white/60 text-xs text-slate-600 transition hover:border-indigo-400 hover:text-indigo-600 dark:border-white/10 dark:bg-white/5 dark:text-slate-300 dark:hover:text-indigo-300"
        >
          🔍
        </button>

        <div className="h-px w-7 bg-slate-300/60 dark:bg-white/10" />

        {/* Favorites Icon if any */}
        {favoriteItems.length > 0 && (
          <button
            type="button"
            onClick={handleMouseEnter}
            title={isAr ? `المفضلة (${favoriteItems.length})` : `Favorites (${favoriteItems.length})`}
            aria-label={isAr ? "المفضلة" : "Favorites"}
            className="relative flex h-9 w-9 items-center justify-center rounded-xl bg-amber-500/15 text-amber-500 transition hover:bg-amber-500/25"
          >
            <SidebarSectionIcon sectionId="favorites" className="h-4 w-4" />
            <span className="absolute -end-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 font-mono text-[9px] font-bold text-white">
              {favoriteItems.length}
            </span>
          </button>
        )}

        {/* Section Dock Icons */}
        <div className="flex flex-col items-center gap-1.5">
          {sectionsMeta.map((sec) => {
            const secItems = items.filter((it) => it.sectionId === sec.id);
            if (secItems.length === 0) return null;
            const hasActive = secItems.some((it) => it.id === activeId);
            const totalBadges = secItems.reduce((sum, it) => sum + (it.badgeCount || 0), 0);
            return (
              <button
                key={sec.id}
                type="button"
                onClick={() => {
                  setExpandedSections((prev) => ({ ...prev, [sec.id]: true }));
                  handleMouseEnter();
                }}
                title={isAr ? sec.titleAr : sec.titleEn}
                aria-label={isAr ? sec.titleAr : sec.titleEn}
                className={`relative flex h-10 w-10 items-center justify-center rounded-xl transition ${
                  hasActive
                    ? "bg-indigo-600 text-white shadow-[0_6px_18px_rgba(79,70,229,0.45)]"
                    : "text-slate-600 hover:bg-white/75 hover:text-indigo-700 dark:text-slate-300 dark:hover:bg-white/10 dark:hover:text-white"
                }`}
              >
                {hasActive && (
                  <span className="absolute start-0 top-2 bottom-2 w-1 rounded-e-full bg-white/90" />
                )}
                <SidebarSectionIcon sectionId={sec.id} className="h-4 w-4" />
                {totalBadges > 0 && (
                  <span className="absolute -end-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 font-mono text-[9px] font-bold text-white">
                    {totalBadges}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Bottom Pin Toggle Shortcut */}
      <button
        type="button"
        onClick={() => onModeChange("PINNED")}
        title={isAr ? "تثبيت القائمة الجانبية (Ctrl+B)" : "Pin sidebar open (Ctrl+B)"}
        aria-label={isAr ? "تثبيت القائمة الجانبية" : "Pin sidebar open"}
        className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/70 bg-white/60 text-xs text-slate-600 transition hover:border-indigo-400 hover:text-indigo-600 dark:border-white/10 dark:bg-white/5 dark:text-slate-300"
      >
        📌
      </button>
    </div>
  );

  const glassSurfaceClasses =
    "erp-glass-sidebar bg-white/60 backdrop-blur-2xl border-slate-200/60 shadow-[0_8px_32px_rgba(15,23,42,0.08)] dark:bg-slate-950/50 dark:border-white/10 dark:shadow-[0_12px_40px_rgba(0,0,0,0.45)]";

  return (
    <>
      {/* Desktop Layout Spacer (reserves 288px when PINNED, 64px when RAIL_AUTOHIDE, 0px when EDGE_AUTOHIDE) */}
      <div
        aria-hidden="true"
        className={`hidden shrink-0 transition-all duration-250 ease-out lg:block ${
          mode === "PINNED" ? "w-72" : mode === "RAIL_AUTOHIDE" ? "w-16" : "w-0"
        }`}
      />

      {/* EDGE_AUTOHIDE Glowing Edge Trigger Zone + Floating Pill */}
      {isEdgeHiddenCollapsed && (
        <div
          onMouseEnter={handleMouseEnter}
          className="fixed bottom-0 start-0 top-0 z-[54] hidden w-2 lg:block"
        >
          <button
            type="button"
            onClick={handleMouseEnter}
            title={isAr ? "إظهار القائمة الجانبية (Ctrl+B)" : "Reveal Sidebar (Ctrl+B)"}
            aria-label={isAr ? "إظهار القائمة الجانبية" : "Reveal Sidebar"}
            className="erp-glass-sidebar group fixed start-0 top-1/2 z-[55] flex -translate-y-1/2 flex-col items-center gap-1 rounded-e-2xl border border-s-0 border-indigo-400/40 bg-white/70 px-1.5 py-3.5 text-indigo-700 shadow-[0_0_24px_rgba(99,102,241,0.28)] backdrop-blur-2xl transition-all duration-200 hover:px-2.5 hover:bg-indigo-600 hover:text-white dark:border-indigo-400/35 dark:bg-slate-950/65 dark:text-indigo-300 dark:shadow-[0_0_26px_rgba(99,102,241,0.4)]"
          >
            <span className="h-5 w-1 rounded-full bg-indigo-500/80 transition group-hover:bg-white" />
            <span className="text-[11px] font-extrabold leading-none">{isAr ? "◂" : "▸"}</span>
            <span className="h-5 w-1 rounded-full bg-indigo-500/80 transition group-hover:bg-white" />
          </button>
        </div>
      )}

      {/* Desktop Translucent Frosted-Glass Sidebar */}
      <aside
        dir={dir}
        style={sidebarCustomStyle}
        onMouseEnter={mode !== "PINNED" ? handleMouseEnter : undefined}
        onMouseLeave={mode !== "PINNED" ? handleMouseLeave : undefined}
        data-sidebar-mode={mode}
        data-sidebar-expanded={isExpandedDesktop ? "true" : "false"}
        className={`fixed bottom-0 start-0 top-0 z-[55] hidden flex-col border-e transition-all duration-250 ease-out lg:flex ${glassSurfaceClasses} ${
          isEdgeHiddenCollapsed
            ? "pointer-events-none w-72 opacity-0 ltr:-translate-x-full rtl:translate-x-full"
            : isRailCollapsed
              ? "w-16 translate-x-0 opacity-100"
              : "w-72 translate-x-0 opacity-100"
        }`}
      >
        {isRailCollapsed ? renderCollapsedRail() : renderExpandedTree(false)}
      </aside>

      {/* Mobile Slide-Over Frosted-Glass Drawer (< lg) */}
      {mobileOpen && (
        <div
          dir={dir}
          className="fixed inset-0 z-[105] flex bg-slate-950/50 backdrop-blur-xs lg:hidden"
          onClick={onMobileClose}
        >
          <aside
            style={sidebarCustomStyle}
            onClick={(e) => e.stopPropagation()}
            className={`h-full w-72 max-w-[85vw] border-e ${glassSurfaceClasses}`}
          >
            {renderExpandedTree(true)}
          </aside>
        </div>
      )}
    </>
  );
}

export default CollapsibleGlassSidebar;
