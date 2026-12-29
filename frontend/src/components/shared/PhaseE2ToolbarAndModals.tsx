"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { setDraftSessionUserId, setDraftTenantSlug } from "@/lib/useFormDraft";
import { NextAICopilotDrawer } from "@/components/shared/NextAICopilotDrawer";
import { BulkImportExportWizard } from "@/components/shared/BulkImportExportWizard";
import {
  NextMyProfileDrawer,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { OfflineSyncStatusPill } from "@/components/shared/OfflineSyncStatusPill";

export interface CampusOption {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
}

export interface AcademicYearOption {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  is_current?: boolean;
}

interface SearchHit {
  module: string;
  id: string;
  code: string;
  label_en: string;
  label_ar: string;
  status?: string;
}

interface NextPersistentTopbarProps {
  titleAr: string;
  titleEn: string;
  subtitleAr?: string;
  subtitleEn?: string;
  rightSlot?: React.ReactNode;
  extraCommands?: Array<{ id: string; labelAr: string; labelEn: string; onRun: () => void }>;
  onNavigateModule?: (moduleId: string) => void;
  aiModuleScope?: string;
  aiMode?: "staff" | "student_tutor";
  aiSurface?: "admin" | "portal" | "super_admin";
  aiInstitutionType?: string;
  aiUserRoleHint?: string;
  enableAiCopilot?: boolean;
  aiHubLabelEn?: string;
  aiHubLabelAr?: string;
  pendingApprovalsCount?: number;
  onOpenApprovals?: () => void;
  hideTenantSelectors?: boolean;
  activeCampusId?: string;
  onCampusChange?: (campusId: string) => void;
  activeYearId?: string;
  onYearChange?: (yearId: string) => void;
  onToggleMobileMenu?: () => void;
}

export function NextPersistentTopbar({
  titleAr,
  titleEn,
  subtitleAr,
  subtitleEn,
  rightSlot,
  extraCommands = [],
  onNavigateModule,
  aiModuleScope = "general",
  aiMode = "staff",
  aiSurface = "admin",
  aiInstitutionType,
  aiUserRoleHint,
  enableAiCopilot,
  aiHubLabelEn,
  aiHubLabelAr,
  pendingApprovalsCount = 0,
  onOpenApprovals,
  hideTenantSelectors = false,
  activeCampusId,
  onCampusChange,
  activeYearId,
  onYearChange,
  onToggleMobileMenu,
}: NextPersistentTopbarProps) {
  const { isAr, dir, locale, brand, toggleLocale } = useLocale();
  const [campuses, setCampuses] = useState<CampusOption[]>([]);
  const [years, setYears] = useState<AcademicYearOption[]>([]);
  const [selectedCampus, setSelectedCampus] = useState(activeCampusId || "");
  const [selectedYear, setSelectedYear] = useState(activeYearId || "");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searching, setSearching] = useState(false);

  const [chatOpen, setChatOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const showAiCopilot = enableAiCopilot ?? !hideTenantSelectors;
  const [profileOpen, setProfileOpen] = useState(false);
  const [meAvatarUrl, setMeAvatarUrl] = useState<string | null>(null);
  const [meDisplayName, setMeDisplayName] = useState<string>("");
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [forcePwdModalOpen, setForcePwdModalOpen] = useState(false);
  const [forceNewPwd, setForceNewPwd] = useState("");
  const [forceConfirmPwd, setForceConfirmPwd] = useState("");
  const [forcePwdErr, setForcePwdErr] = useState<string | null>(null);
  const [forcePwdBusy, setForcePwdBusy] = useState(false);

  const refreshMeHeader = useCallback(() => {
    if (brand?.slug) {
      setDraftTenantSlug(brand.slug);
    }
    const endpoint = hideTenantSelectors ? "/api/v1/auth/me/profile" : "/api/v1/users/me/profile";
    clientApiFetch<{
      id?: string;
      email?: string;
      avatar_url?: string | null;
      full_name_ar?: string;
      full_name_en?: string;
      must_change_password?: boolean;
    }>(endpoint, { locale })
      .then((me) => {
        if (me.id || me.email) {
          setDraftSessionUserId(me.id || me.email);
        }
        setMeAvatarUrl(me.avatar_url || null);
        setMeDisplayName((isAr ? me.full_name_ar || me.full_name_en : me.full_name_en || me.full_name_ar) || "");
        setMustChangePassword(Boolean(me.must_change_password));
      })
      .catch(() => {});
  }, [hideTenantSelectors, locale, isAr, brand?.slug]);

  useEffect(() => {
    refreshMeHeader();
    const handler = () => refreshMeHeader();
    window.addEventListener("erp:profile-updated", handler);
    return () => window.removeEventListener("erp:profile-updated", handler);
  }, [refreshMeHeader]);

  async function handleCompleteForcedPassword(e: React.FormEvent) {
    e.preventDefault();
    setForcePwdErr(null);
    if (forceNewPwd !== forceConfirmPwd) {
      setForcePwdErr(isAr ? "كلمتا المرور غير متطابقتين." : "Passwords do not match.");
      return;
    }
    setForcePwdBusy(true);
    try {
      await clientApiFetch("/api/v1/auth/complete-first-login-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ new_password: forceNewPwd }),
      });
      setMustChangePassword(false);
      setForcePwdModalOpen(false);
      setForceNewPwd("");
      setForceConfirmPwd("");
      window.dispatchEvent(new Event("erp:profile-updated"));
    } catch (err: unknown) {
      setForcePwdErr(err instanceof Error ? err.message : "Failed to update password.");
    } finally {
      setForcePwdBusy(false);
    }
  }

  const [chatThreads, setChatThreads] = useState<Array<{ id: string; subject?: string; title?: string }>>([]);
  const [activeThreadId, setActiveThreadId] = useState("");
  const [chatMessages, setChatMessages] = useState<Array<{ id: string; body: string; sender_name?: string }>>([]);
  const [outboxItems, setOutboxItems] = useState<Array<{ id: string; channel: string; recipient: string; status: string; body?: string }>>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatErr, setChatErr] = useState<string | null>(null);

  useEffect(() => {
    if (hideTenantSelectors) return;
    let active = true;
    Promise.all([
      clientApiFetch<CampusOption[]>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<AcademicYearOption[]>("/api/v1/academics/years", { locale }).catch(() => []),
    ]).then(([cList, yList]) => {
      if (!active) return;
      if (Array.isArray(cList) && cList.length > 0) {
        setCampuses(cList);
        setSelectedCampus((prev) => {
          const val = prev || cList[0].id;
          onCampusChange?.(val);
          return val;
        });
      }
      if (Array.isArray(yList) && yList.length > 0) {
        setYears(yList);
        const cur = yList.find((y) => y.is_current) || yList[0];
        setSelectedYear((prev) => {
          const val = prev || cur.id;
          onYearChange?.(val);
          return val;
        });
      }
    });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hideTenantSelectors, locale]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (!paletteOpen || hideTenantSelectors) return;
    const q = searchQuery.trim();
    if (q.length < 2) {
      setSearchHits([]);
      return;
    }
    const t = window.setTimeout(() => {
      setSearching(true);
      clientApiFetch<{ results?: SearchHit[] }>(
        `/api/v1/documents/search?q=${encodeURIComponent(q)}`,
        { locale },
      )
        .then((res) => setSearchHits(Array.isArray(res.results) ? res.results : []))
        .catch(() => setSearchHits([]))
        .finally(() => setSearching(false));
    }, 220);
    return () => window.clearTimeout(t);
  }, [searchQuery, paletteOpen, hideTenantSelectors, locale]);

  useEffect(() => {
    if (!chatOpen || hideTenantSelectors) return;
    setChatErr(null);
    Promise.all([
      clientApiFetch<Array<{ id: string; subject?: string; title?: string }>>(
        "/api/v1/communications/chat/threads",
        { locale },
      ).catch(() => []),
      clientApiFetch<Array<{ id: string; channel: string; recipient: string; status: string; body?: string }>>(
        "/api/v1/communications/outbox",
        { locale },
      ).catch(() => []),
    ]).then(([tRows, oRows]) => {
      const threads = Array.isArray(tRows) ? tRows : [];
      setChatThreads(threads);
      if (threads[0]?.id && !activeThreadId) setActiveThreadId(threads[0].id);
      setOutboxItems(Array.isArray(oRows) ? oRows.slice(0, 10) : []);
    });
  }, [chatOpen, hideTenantSelectors, locale, activeThreadId]);

  useEffect(() => {
    if (!chatOpen || !activeThreadId) return;
    clientApiFetch<Array<{ id: string; body: string; sender_name?: string }>>(
      `/api/v1/communications/chat/threads/${activeThreadId}/messages`,
      { locale },
    )
      .then((rows) => setChatMessages(Array.isArray(rows) ? rows : []))
      .catch(() => setChatMessages([]));
  }, [chatOpen, activeThreadId, locale]);

  async function handleSendChat() {
    if (!chatInput.trim() || !activeThreadId) return;
    setChatErr(null);
    try {
      await clientApiFetch(`/api/v1/communications/chat/threads/${activeThreadId}/messages`, {
        method: "POST",
        locale,
        body: JSON.stringify({ body: chatInput.trim() }),
      });
      setChatInput("");
      const rows = await clientApiFetch<Array<{ id: string; body: string; sender_name?: string }>>(
        `/api/v1/communications/chat/threads/${activeThreadId}/messages`,
        { locale },
      );
      setChatMessages(Array.isArray(rows) ? rows : []);
    } catch (err: unknown) {
      setChatErr(err instanceof Error ? err.message : "Failed to send message.");
    }
  }

  const filteredCommands = extraCommands.filter((c) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return c.labelEn.toLowerCase().includes(q) || c.labelAr.toLowerCase().includes(q);
  });

  return (
    <>
      <header
        dir={dir}
        className="erp-sticky-topbar sticky top-0 z-40 isolate shrink-0 border-b border-slate-200 bg-white/95 shadow-xs backdrop-blur-md dark:border-white/10 dark:bg-slate-900/95"
      >
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            {onToggleMobileMenu && (
              <button
                type="button"
                onClick={onToggleMobileMenu}
                aria-label="Toggle Menu"
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-bold lg:hidden dark:border-white/15"
              >
                ☰
              </button>
            )}
            {brand?.logo_light_url && (
              <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200/80 bg-white p-1 shadow-2xs dark:border-white/15 dark:bg-white/95">
                <img
                  src={
                    brand.logo_light_url.endsWith("/default-school-logo.svg") ||
                    brand.logo_light_url.endsWith("/logo-light.svg")
                      ? "/brand/eduerp-logo-128.png"
                      : brand.logo_light_url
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
            )}
            <div>
              <div className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {isAr ? titleAr : titleEn}
              </div>
              {(subtitleAr || subtitleEn) && (
                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                  {isAr ? subtitleAr : subtitleEn}
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {!hideTenantSelectors && campuses.length > 0 && (
              <select
                id="topbar-campus-select"
                name="campus_id"
                aria-label={isAr ? "تبديل الفرع" : "Switch Campus"}
                value={selectedCampus}
                onChange={(e) => {
                  setSelectedCampus(e.target.value);
                  onCampusChange?.(e.target.value);
                }}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-medium text-slate-700 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              >
                <option value="">{isAr ? "جميع الفروع" : "All Campuses"}</option>
                {campuses.map((c) => (
                  <option key={c.id} value={c.id}>
                    {isAr ? c.name_ar : c.name_en} ({c.code})
                  </option>
                ))}
              </select>
            )}

            {!hideTenantSelectors && years.length > 0 && (
              <select
                id="topbar-academic-year-select"
                name="academic_year_id"
                aria-label={isAr ? "السنة الدراسية" : "Academic Year"}
                value={selectedYear}
                onChange={(e) => {
                  setSelectedYear(e.target.value);
                  onYearChange?.(e.target.value);
                }}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono font-medium text-slate-700 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              >
                {years.map((y) => (
                  <option key={y.id} value={y.id}>
                    {y.code}
                  </option>
                ))}
              </select>
            )}

            {!hideTenantSelectors && (
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              >
                {isAr ? "بحث سريع (Ctrl+K)" : "Quick Search (Ctrl+K)"}
              </button>
            )}

            <OfflineSyncStatusPill tenantSlug={hideTenantSelectors ? "platform" : brand?.slug} />

            <NextThemeSwitcher compact />

            {showAiCopilot && (
              <button
                type="button"
                onClick={() => setAiOpen(true)}
                className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 font-semibold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
              >
                ✨ {isAr ? "المساعد الذكي AI" : "AI Copilot"}
              </button>
            )}

            {onOpenApprovals && (
              <button
                type="button"
                onClick={onOpenApprovals}
                className="relative rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 font-semibold text-amber-900 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
              >
                {isAr ? "الاعتمادات" : "Approvals"}
                {pendingApprovalsCount > 0 && (
                  <span className="ms-1.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            )}

            {!hideTenantSelectors && (
              <button
                type="button"
                onClick={() => setChatOpen(true)}
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200"
              >
                {isAr ? "المحادثة والتنبيهات" : "Chat & Alerts"}
              </button>
            )}

            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200"
            >
              {isAr ? "English" : "العربية"}
            </button>

            <button
              type="button"
              onClick={() => setProfileOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-semibold text-slate-800 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-100"
            >
              {meAvatarUrl ? (
                <img
                  src={meAvatarUrl}
                  alt={meDisplayName || "Avatar"}
                  className="h-5 w-5 rounded-full border border-slate-300 object-cover"
                />
              ) : (
                <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-indigo-100 text-[10px] font-extrabold text-indigo-700 dark:bg-indigo-500/30 dark:text-indigo-200">
                  {(meDisplayName || "U").slice(0, 1).toUpperCase()}
                </span>
              )}
              <span>{isAr ? "حسابي" : "My Account"}</span>
            </button>

            {rightSlot}
          </div>
        </div>
        {mustChangePassword && !hideTenantSelectors && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/60 dark:text-amber-100">
            <span className="font-semibold">
              ⚠️{" "}
              {isAr
                ? "تم تسجيل دخولك بكلمة مرور مؤقتة. يرجى تعيين كلمة مرورك الخاصة الآن لتأمين حسابك."
                : "You signed in with a temporary password. Please set your personal password now to secure your account."}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setForcePwdModalOpen(true)}
                className="rounded-lg bg-amber-600 px-3 py-1 font-bold text-white hover:bg-amber-700"
              >
                {isAr ? "تحديث كلمة المرور الآن" : "Update Password Now"}
              </button>
              <Link href="/profile" className="font-bold underline">
                {isAr ? "فتح حسابي" : "Open Profile"}
              </Link>
            </div>
          </div>
        )}
      </header>

      {forcePwdModalOpen && (
        <div
          dir={dir}
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
          onClick={() => setForcePwdModalOpen(false)}
        >
          <form
            onSubmit={handleCompleteForcedPassword}
            onClick={(e) => e.stopPropagation()}
            className="erp-thin-scroll max-h-[88vh] w-full max-w-md space-y-3 overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 text-xs shadow-2xl dark:border-slate-700 dark:bg-slate-900"
          >
            <div className="flex items-center justify-between border-b pb-2.5 dark:border-slate-800">
              <h3 className="text-sm font-extrabold">{isAr ? "تعيين كلمة مرورك الجديدة" : "Set Your Personal Password"}</h3>
              <button type="button" onClick={() => setForcePwdModalOpen(false)} className="text-slate-500">✕</button>
            </div>
            {forcePwdErr && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-2.5 text-rose-700">{forcePwdErr}</div>
            )}
            <input
              id="topbar-force-new-password"
              name="new_password"
              required
              type="password"
              value={forceNewPwd}
              onChange={(e) => setForceNewPwd(e.target.value)}
              placeholder={isAr ? "كلمة المرور الجديدة (8+ أحرف، كبير، صغير، رقم، رمز)" : "New password (8+ chars, Upper, lower, digit, symbol)"}
              className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
            <input
              id="topbar-force-confirm-password"
              name="confirm_password"
              required
              type="password"
              value={forceConfirmPwd}
              onChange={(e) => setForceConfirmPwd(e.target.value)}
              placeholder={isAr ? "تأكيد كلمة المرور الجديدة" : "Confirm new password"}
              className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
            <button
              type="submit"
              disabled={forcePwdBusy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 font-bold text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {forcePwdBusy ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "حفظ كلمة المرور" : "Save Password"}
            </button>
          </form>
        </div>
      )}

      {/* Command Palette & Live Search (Ctrl+K) */}
      {paletteOpen && (
        <div
          dir={dir}
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-start justify-center bg-slate-900/50 px-4 pt-20 pb-6 backdrop-blur-xs"
          onClick={() => setPaletteOpen(false)}
        >
          <div
            className="w-full max-w-xl overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
              <input
                id="topbar-quick-search"
                name="quick_search"
                aria-label={isAr ? "بحث سريع" : "Quick Search"}
                autoFocus
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={
                  isAr
                    ? "ابحث في الوحدات، الطلاب، الطلبات، الموظفين، الفواتير..."
                    : "Search modules, students, admissions, staff, invoices..."
                }
                className="flex-1 bg-transparent text-sm outline-none"
              />
              <button
                type="button"
                onClick={() => setPaletteOpen(false)}
                className="rounded border px-2 py-0.5 text-[11px] text-slate-500"
              >
                ESC
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto p-3 space-y-3 text-xs">
              {searching && (
                <div className="px-2 text-slate-400">{isAr ? "جاري البحث..." : "Searching..."}</div>
              )}
              {searchHits.length > 0 && (
                <div>
                  <div className="px-2 pb-1 text-[10px] font-bold uppercase text-indigo-600">
                    {isAr ? "سجلات قاعدة البيانات" : "Live Records"}
                  </div>
                  {searchHits.map((hit) => (
                    <button
                      key={`${hit.module}-${hit.id}`}
                      type="button"
                      onClick={() => {
                        onNavigateModule?.(hit.module);
                        setPaletteOpen(false);
                      }}
                      className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-start hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                      <span>
                        <strong className="font-mono">{hit.code}</strong> — {isAr ? hit.label_ar : hit.label_en}
                      </span>
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] dark:bg-slate-700">
                        {hit.module}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              <div>
                <div className="px-2 pb-1 text-[10px] font-bold uppercase text-slate-500">
                  {isAr ? "الوحدات والأوامر" : "Modules & Actions"}
                </div>
                {filteredCommands.map((cmd) => (
                  <button
                    key={cmd.id}
                    type="button"
                    onClick={() => {
                      cmd.onRun();
                      setPaletteOpen(false);
                    }}
                    className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-start hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    <span>{isAr ? cmd.labelAr : cmd.labelEn}</span>
                    <span className="font-mono text-[10px] text-slate-400">↵</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Live Notifications & Chat Drawer */}
      {chatOpen && (
        <div
          dir={dir}
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex justify-end bg-slate-900/40 backdrop-blur-xs"
          onClick={() => setChatOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-md flex-col border-s border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b px-4 py-3 dark:border-slate-800">
              <div className="text-sm font-bold">{isAr ? "المحادثة والتنبيهات" : "Chat & Notifications"}</div>
              <button type="button" onClick={() => setChatOpen(false)} className="text-xs text-slate-500">
                ✕
              </button>
            </div>
            <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
              {chatErr && <div className="rounded bg-rose-50 p-2 text-rose-700">{chatErr}</div>}
              <div>
                <div className="font-bold text-slate-600">{isAr ? "أحدث الإشعارات (Outbox)" : "Recent Outbox Notifications"}</div>
                {outboxItems.length === 0 ? (
                  <div className="mt-1 text-slate-400">{isAr ? "لا توجد تنبيهات بعد." : "No notifications queued yet."}</div>
                ) : (
                  <div className="mt-2 space-y-1.5">
                    {outboxItems.map((o) => (
                      <div key={o.id} className="rounded border p-2 dark:border-white/10">
                        <div className="flex justify-between font-mono text-[10px]">
                          <span>{o.channel} → {o.recipient}</span>
                          <span className="font-bold">{o.status}</span>
                        </div>
                        {o.body && <div className="mt-0.5 text-slate-600 dark:text-slate-300">{o.body.slice(0, 100)}</div>}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="border-t pt-3 dark:border-slate-800">
                <div className="font-bold text-slate-600">{isAr ? "المحادثات المباشرة" : "Direct Chat Threads"}</div>
                {chatThreads.length === 0 ? (
                  <div className="mt-1 text-slate-400">{isAr ? "لا توجد محادثات مفتوحة." : "No open chat threads yet."}</div>
                ) : (
                  <>
                    <div className="mt-2 flex flex-wrap gap-1">
                      {chatThreads.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setActiveThreadId(t.id)}
                          className={`rounded border px-2 py-1 ${activeThreadId === t.id ? "bg-indigo-600 text-white" : ""}`}
                        >
                          {t.subject || t.title || t.id.slice(0, 8)}
                        </button>
                      ))}
                    </div>
                    <div className="mt-3 space-y-2">
                      {chatMessages.map((m) => (
                        <div key={m.id} className="rounded-lg bg-slate-100 p-2 dark:bg-slate-800">
                          <div className="font-bold">{m.sender_name || "User"}</div>
                          <div>{m.body}</div>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>
            </div>
            {activeThreadId && (
              <div className="flex gap-2 border-t p-3 dark:border-slate-800">
                <input
                  id="topbar-chat-message"
                  name="chat_message"
                  aria-label={isAr ? "اكتب رسالة" : "Write a message"}
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder={isAr ? "اكتب رسالة..." : "Write a message..."}
                  className="flex-1 rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                />
                <button
                  type="button"
                  onClick={handleSendChat}
                  className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white"
                >
                  {isAr ? "إرسال" : "Send"}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Floating AI Hub Button — hidden whenever AI Drawer is open so it NEVER overlaps Send/Backdrop */}
      {showAiCopilot && !aiOpen && (
        <button
          type="button"
          onClick={() => setAiOpen(true)}
          className="fixed bottom-5 end-5 z-40 flex items-center gap-2 rounded-full bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white shadow-lg transition hover:bg-indigo-700"
        >
          <span>✨</span>
          <span>{isAr ? aiHubLabelAr || "مركز الذكاء AI" : aiHubLabelEn || "AI Copilot Hub"}</span>
        </button>
      )}

      <NextAICopilotDrawer
        isOpen={aiOpen}
        onClose={() => setAiOpen(false)}
        activeModule={aiModuleScope}
        mode={aiMode}
        surface={aiSurface}
        institutionType={aiInstitutionType}
        userRoleHint={aiUserRoleHint}
        onNavigateModule={onNavigateModule}
        hubTitleEn={aiHubLabelEn}
        hubTitleAr={aiHubLabelAr}
      />

      <NextMyProfileDrawer isOpen={profileOpen} onClose={() => setProfileOpen(false)} />
    </>
  );
}

export function NextBulkImportExportModal({
  isOpen,
  onClose,
  activeCampusId,
  activeYearId,
}: {
  isOpen: boolean;
  onClose: () => void;
  activeCampusId?: string;
  activeYearId?: string;
}) {
  return (
    <BulkImportExportWizard
      isOpen={isOpen}
      onClose={onClose}
      activeCampusId={activeCampusId}
      activeYearId={activeYearId}
    />
  );
}
