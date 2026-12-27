"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";

export interface SetupReadinessStep {
  key: string;
  order: number;
  completed: boolean;
  count: number;
  meta_count?: number;
  title_ar: string;
  title_en: string;
  description_ar: string;
  description_en: string;
  target_module: string;
  recommended_pack_type: "COA" | "FEE_STRUCTURES" | "CHECKLISTS" | "CERT_LAYOUTS" | null;
}

export interface SetupReadinessData {
  tenant_id: string;
  slug: string;
  institution_type: string;
  sector_type: string;
  overall_readiness_pct: number;
  completed_steps: number;
  total_steps: number;
  steps: SetupReadinessStep[];
}

interface InstitutionSetupGuideBannerProps {
  open: boolean;
  onToggleOpen: () => void;
  onNavigateModule: (moduleId: string) => void;
  onReadinessLoaded?: (pct: number, completed: number, total: number) => void;
  refreshTrigger?: number;
}

export default function InstitutionSetupGuideBanner({
  open,
  onToggleOpen,
  onNavigateModule,
  onReadinessLoaded,
  refreshTrigger = 0,
}: InstitutionSetupGuideBannerProps) {
  const { locale, isAr, brand } = useLocale();
  const [data, setData] = useState<SetupReadinessData | null>(null);
  const [loading, setLoading] = useState(true);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const onReadinessLoadedRef = useRef(onReadinessLoaded);
  useEffect(() => {
    onReadinessLoadedRef.current = onReadinessLoaded;
  }, [onReadinessLoaded]);

  const loadReadiness = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await clientApiFetch<SetupReadinessData>(
        "/api/v1/tenant/setup-readiness",
        { locale },
      );
      setData(res);
      onReadinessLoadedRef.current?.(
        res.overall_readiness_pct,
        res.completed_steps,
        res.total_steps,
      );
    } catch {
      // Non-blocking banner: silently skip if user lacks access or during auth redirect
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadReadiness();
  }, [loadReadiness, refreshTrigger]);

  async function applyRecommendedPack(step: SetupReadinessStep) {
    if (!step.recommended_pack_type) return;
    setApplyingKey(step.key);
    setNotice(null);
    setErr(null);
    try {
      const packs = await clientApiFetch<Array<{ id: string; code: string; name_ar: string; name_en: string }>>(
        `/api/v1/documents/vault/template-packs?pack_type=${step.recommended_pack_type}`,
        { locale },
      );
      const pack = Array.isArray(packs) ? packs[0] : null;
      if (!pack) {
        throw new Error(
          isAr
            ? "لم يتم العثور على حزمة قوالب متوافقة لهذا النوع."
            : "No compatible starter template pack found for this step.",
        );
      }
      const res = await clientApiFetch<{ applied_count: number; skipped_count: number }>(
        `/api/v1/documents/vault/template-packs/${pack.id}/apply`,
        { method: "POST", locale },
      );
      setNotice(
        isAr
          ? `تم تطبيق حزمة (${pack.name_ar}): تم إنشاء ${res.applied_count} عنصر وتحديث الجاهزية.`
          : `Applied starter pack (${pack.name_en}): ${res.applied_count} created.`,
      );
      await loadReadiness();
    } catch (e: unknown) {
      setErr(
        e instanceof Error
          ? e.message
          : isAr
            ? "تعذر تطبيق حزمة البداية."
            : "Failed to apply starter template pack.",
      );
    } finally {
      setApplyingKey(null);
    }
  }

  if (!open) return null;

  const terms = getInstitutionTerms(data?.institution_type || brand.institution_type, locale);
  const pct = data?.overall_readiness_pct ?? 0;

  return (
    <section
      aria-label={isAr ? "دليل التهيئة الذكي" : "Smart Setup Readiness Guide"}
      className="rounded-2xl border border-indigo-200/90 bg-gradient-to-br from-white via-indigo-50/40 to-emerald-50/30 p-4 shadow-xs dark:border-indigo-500/30 dark:from-slate-900 dark:via-indigo-950/30 dark:to-slate-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-600 px-2.5 py-0.5 text-[10px] font-extrabold text-white">
              <span>✦</span>
              <span>{isAr ? "دليل التهيئة الذكي" : "Smart Setup Guide"}</span>
            </span>
            <span className="text-xs font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? `جاهزية إطلاق ${terms.entityDefiniteAr}`
                : `${terms.entityName} Launch Readiness`}
            </span>
            {data && (
              <span
                className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-extrabold ${
                  pct === 100
                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                    : "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200"
                }`}
              >
                {pct}% ({data.completed_steps}/{data.total_steps})
              </span>
            )}
          </div>
          <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
            {isAr
              ? `قائمة تحقق تفاعلية مرتبطة ببيانات ${terms.possessiveEntityAr} الحقيقية — أكمل الخطوات أو طبّق حزم البداية الجاهزة بنقرة واحدة.`
              : `Live interactive readiness checklist backed by ${terms.possessiveEntityEn}'s PostgreSQL data — jump directly to any module or apply 1-click starter packs.`}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadReadiness()}
            disabled={loading}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-bold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
          >
            {loading ? "..." : isAr ? "تحديث" : "Refresh"}
          </button>
          <button
            type="button"
            onClick={onToggleOpen}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-bold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300"
          >
            {isAr ? "طيّ الدليل ✕" : "Collapse ✕"}
          </button>
        </div>
      </div>

      {/* Progress Bar */}
      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-200/80 dark:bg-slate-800">
        <div
          className={`h-full rounded-full transition-all duration-500 ${
            pct === 100 ? "bg-emerald-500" : "bg-indigo-600"
          }`}
          style={{ width: `${Math.max(4, pct)}%` }}
        />
      </div>

      {notice && (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11px] font-bold text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {err && (
        <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] font-bold text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-200">
          {err}
        </div>
      )}

      {loading && !data ? (
        <div className="mt-3 py-4 text-center text-xs text-slate-500">
          {isAr ? "جاري فحص جاهزية المنشأة..." : "Checking live tenant setup readiness..."}
        </div>
      ) : (
        <div className="mt-4 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {(data?.steps || []).map((step) => (
            <div
              key={step.key}
              className={`flex flex-col justify-between rounded-xl border p-3 text-xs transition ${
                step.completed
                  ? "border-emerald-200/90 bg-emerald-50/60 dark:border-emerald-500/30 dark:bg-emerald-500/10"
                  : "border-slate-200 bg-white/90 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-950/70"
              }`}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-extrabold ${
                        step.completed
                          ? "bg-emerald-600 text-white"
                          : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                      }`}
                    >
                      {step.completed ? "✓" : step.order}
                    </span>
                    <span className="font-extrabold text-slate-900 dark:text-white">
                      {isAr ? step.title_ar : step.title_en}
                    </span>
                  </div>
                  <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    {step.count}
                  </span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
                  {isAr ? step.description_ar : step.description_en}
                </p>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t border-slate-100 dark:border-white/5">
                <button
                  type="button"
                  onClick={() => onNavigateModule(step.target_module)}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                    step.completed
                      ? "border border-emerald-200 bg-white text-emerald-700 hover:bg-emerald-50 dark:border-emerald-500/30 dark:bg-slate-900 dark:text-emerald-300"
                      : "bg-indigo-600 text-white hover:bg-indigo-700"
                  }`}
                >
                  {step.completed
                    ? isAr
                      ? "مراجعة ←"
                      : "Review →"
                    : isAr
                      ? "انتقل للتهيئة ←"
                      : "Configure Now →"}
                </button>

                {!step.completed && step.recommended_pack_type && (
                  <button
                    type="button"
                    disabled={applyingKey === step.key}
                    onClick={() => void applyRecommendedPack(step)}
                    className="rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-[11px] font-bold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
                  >
                    {applyingKey === step.key
                      ? isAr
                        ? "جاري التطبيق..."
                        : "Applying..."
                      : isAr
                        ? "✦ حزمة البداية"
                        : "✦ Starter Pack"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
