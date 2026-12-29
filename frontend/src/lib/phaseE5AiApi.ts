import { clientApiFetch } from "@/lib/api";

export type NextAIRoutingPolicy =
  | "CLOUD_GEMINI"
  | "SELF_HOSTED_OLLAMA"
  | "EDGE_OLLAMA_ONLY"
  | "HYBRID_FALLBACK";

export interface NextCopilotKpiCard {
  label: string;
  value: string;
  tone?: "info" | "ok" | "warn" | "danger";
}

export interface NextCopilotTable {
  title: string;
  columns: string[];
  rows: string[][];
}

export interface NextCopilotSuggestedAction {
  id: string;
  kind: "module" | "portal_tab" | "super_admin_section" | "pdf";
  label: string;
  target: string;
}

export interface NextCopilotPendingAction {
  proposal_id: string;
  action_kind: string;
  title: string;
  summary: string;
  target_module: string;
  target_endpoint: string;
  target_queue?: string;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | string;
  requires_confirmation: boolean;
  auto_posted_to_gl?: boolean;
  preview_payload: Record<string, unknown>;
  status?: string;
}

export interface NextCopilotStarterPrompt {
  id: string;
  label: string;
  prompt: string;
}

export interface NextAiPolicyResponse {
  tenant_id: string;
  institution_sector: string;
  institution_type?: string;
  edge_mode: boolean;
  effective_routing_policy: NextAIRoutingPolicy;
  zero_external_egress: boolean;
  enforce_pii_redaction: boolean;
  live_gemini_configured?: boolean;
  gemini_model: string;
  ollama_model: string;
  daily_request_quota: number;
  daily_token_quota: number;
  role_scope?: string;
  starter_prompts?: NextCopilotStarterPrompt[];
}

export interface NextCopilotQueryResponse {
  answer: string;
  provider?: string;
  model?: string;
  routing_policy: NextAIRoutingPolicy;
  latency_ms?: number;
  pii_redacted_count: number;
  citations: Array<{
    source_id: string;
    module_scope: string;
    title_ar: string;
    title_en: string;
    route_hint: string;
  }>;
  maker_checker_required: boolean;
  autonomous_commit_blocked?: boolean;
  rbac_blocked?: boolean;
  configuration_required?: boolean;
  prompt_sha256?: string;
  session_id?: string;
  intent_category?: string;
  intent_code?: string;
  role_scope?: string;
  institution_type?: string;
  active_module?: string;
  reasoning_steps?: string[];
  follow_up_suggestions?: string[];
  tools_used?: string[];
  requires_confirmation?: boolean;
  kpis?: NextCopilotKpiCard[];
  kpi_cards?: NextCopilotKpiCard[];
  table?: NextCopilotTable | null;
  structured_tables?: NextCopilotTable[];
  suggested_actions?: NextCopilotSuggestedAction[];
  pending_action?: NextCopilotPendingAction | null;
  starter_prompts?: NextCopilotStarterPrompt[];
  transcript?: string;
  cross_tenant_db_accessed?: boolean;
}

export interface NextCopilotMultimodalResponse {
  answer: string;
  provider?: string;
  model?: string;
  routing_policy?: NextAIRoutingPolicy;
  session_id?: string;
  role_scope?: string;
  multimodal_extraction?: {
    document_type: string;
    confidence_pct: number;
    summary_ar: string;
    summary_en: string;
    extracted_fields: Record<string, unknown>;
    warnings: string[];
    auto_posted_to_gl: boolean;
    requires_confirmation: boolean;
  };
  pending_action?: NextCopilotPendingAction | null;
  maker_checker_required?: boolean;
  auto_posted_to_gl?: boolean;
}

export async function getAiPolicyApi(locale: "ar" | "en" = "ar"): Promise<NextAiPolicyResponse> {
  return clientApiFetch<NextAiPolicyResponse>(`/api/v1/ai/policy?locale=${locale}`, { locale });
}

export async function updateAiPolicyApi(payload: {
  routing_policy: NextAIRoutingPolicy;
  gemini_model?: string;
  ollama_model?: string;
  daily_request_quota?: number;
  daily_token_quota?: number;
}): Promise<Record<string, unknown>> {
  return clientApiFetch<Record<string, unknown>>("/api/v1/ai/policy", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function queryAiCopilotApi(payload: {
  prompt: string;
  module_scope?: string;
  active_module?: string;
  locale: "ar" | "en";
  session_id?: string | null;
  input_mode?: "text" | "voice";
}): Promise<NextCopilotQueryResponse> {
  return clientApiFetch<NextCopilotQueryResponse>("/api/v1/ai/copilot/query", {
    method: "POST",
    locale: payload.locale,
    body: JSON.stringify(payload),
  });
}

export async function querySuperAdminAiCopilotApi(payload: {
  prompt: string;
  locale: "ar" | "en";
  conversation_history?: Array<{ role: string; text: string }>;
}): Promise<NextCopilotQueryResponse> {
  return clientApiFetch<NextCopilotQueryResponse>("/api/v1/super-admin/ai/copilot/query", {
    method: "POST",
    locale: payload.locale,
    body: JSON.stringify(payload),
  });
}

export async function confirmAiProposalApi(payload: {
  proposal_id: string;
  decision: "CONFIRM" | "REJECT";
  note?: string;
  edited_payload?: Record<string, unknown>;
}): Promise<{
  status: string;
  proposal_id: string;
  approval_request_id?: string | null;
  approval_instance_id?: string | null;
  audit_logged: boolean;
}> {
  return clientApiFetch("/api/v1/ai/copilot/confirm-proposal", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function sendAiVoiceIntentApi(
  payload:
    | FormData
    | {
        transcript?: string;
        audio_base64?: string;
        audio_mime_type?: string;
        locale: "ar" | "en";
        module_scope?: string;
        active_module?: string;
        session_id?: string | null;
      },
): Promise<NextCopilotQueryResponse> {
  if (payload instanceof FormData) {
    return clientApiFetch<NextCopilotQueryResponse>("/api/v1/ai/copilot/voice-intent", {
      method: "POST",
      body: payload,
    });
  }
  return clientApiFetch<NextCopilotQueryResponse>("/api/v1/ai/copilot/voice-intent", {
    method: "POST",
    locale: payload.locale,
    body: JSON.stringify(payload),
  });
}

export async function sendAiMultimodalAssistApi(
  payload: FormData,
): Promise<NextCopilotMultimodalResponse> {
  return clientApiFetch<NextCopilotMultimodalResponse>("/api/v1/ai/copilot/multimodal-assist", {
    method: "POST",
    body: payload,
  });
}

export async function deleteAiCopilotSessionApi(sessionId: string): Promise<{ deleted: boolean }> {
  return clientApiFetch<{ deleted: boolean }>(`/api/v1/ai/copilot/sessions/${sessionId}`, {
    method: "DELETE",
  });
}

export async function ocrBankSlipToMakerCheckerApi(payload: {
  ocr_text: string;
  media_asset_url: string;
  currency_code?: string;
}): Promise<Record<string, unknown>> {
  return clientApiFetch<Record<string, unknown>>("/api/v1/ai/finance/ocr-bank-slip", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function askSocraticTutorApi(payload: {
  course_code: string;
  question: string;
  locale: "ar" | "en";
}): Promise<Record<string, unknown>> {
  return clientApiFetch<Record<string, unknown>>("/api/v1/ai/tutor/socratic", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function parseNlReportFiltersApi(query: string): Promise<Record<string, unknown>> {
  return clientApiFetch<Record<string, unknown>>("/api/v1/ai/system/nl-report-filters", {
    method: "POST",
    body: JSON.stringify({ query }),
  });
}

export type NextAiTtsDialect = "ar-YE" | "ar-SA" | "en-US";
export type NextAiTtsVoiceGender = "FEMALE" | "MALE";

export interface NextCopilotTtsResult {
  blob: Blob;
  mimeType: string;
  provider: string;
  voice: string;
  cache: string;
  dialect: string;
}

export class AiTtsFallbackError extends Error {
  code: "EDGE_LOCAL_TTS_ONLY" | "NETWORK_OFFLINE";
  status: number;

  constructor(code: "EDGE_LOCAL_TTS_ONLY" | "NETWORK_OFFLINE", status: number, message: string) {
    super(message);
    this.name = "AiTtsFallbackError";
    this.code = code;
    this.status = status;
  }
}

export async function synthesizeAiCopilotTtsApi(payload: {
  text: string;
  dialect?: NextAiTtsDialect;
  voice_gender?: NextAiTtsVoiceGender;
  surface?: "admin" | "portal" | "super_admin";
  locale?: "ar" | "en";
  signal?: AbortSignal;
}): Promise<NextCopilotTtsResult> {
  const endpoint =
    payload.surface === "super_admin"
      ? "/api/v1/super-admin/ai/copilot/tts"
      : "/api/v1/ai/copilot/tts";
  const locale = payload.locale || "ar";

  let res: Response;
  try {
    res = await fetch(endpoint, {
      method: "POST",
      credentials: "include",
      signal: payload.signal,
      headers: {
        "Content-Type": "application/json",
        "Accept-Language": locale,
        "X-Requested-With": "school-erp-web",
      },
      body: JSON.stringify({
        text: payload.text,
        dialect: payload.dialect,
        voice_gender: payload.voice_gender || "FEMALE",
      }),
    });
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new AiTtsFallbackError(
      "NETWORK_OFFLINE",
      0,
      locale === "ar"
        ? "تعذر الاتصال بخدمة النطق السحابية — سيتم التبديل للنطق المحلي."
        : "Server TTS unreachable — falling back to local browser speech.",
    );
  }

  if (!res.ok) {
    let message = `TTS request failed (${res.status})`;
    let detailCode = "";
    try {
      const errJson = await res.json();
      const detail = errJson?.detail;
      if (typeof detail === "string") {
        message = detail;
      } else if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        detailCode = String(detail.code || "");
        message =
          (locale === "ar" ? detail.message_ar : detail.message_en) ||
          detail.message_en ||
          detail.message_ar ||
          message;
      }
    } catch {
      // ignore json parse error
    }
    if (res.status === 422 && detailCode === "EDGE_LOCAL_TTS_ONLY") {
      throw new AiTtsFallbackError("EDGE_LOCAL_TTS_ONLY", 422, message);
    }
    throw new Error(message);
  }

  const blob = await res.blob();
  return {
    blob,
    mimeType: res.headers.get("Content-Type") || blob.type || "audio/mpeg",
    provider: res.headers.get("X-TTS-Provider") || "",
    voice: res.headers.get("X-TTS-Voice") || "",
    cache: res.headers.get("X-TTS-Cache") || "",
    dialect: res.headers.get("X-TTS-Dialect") || "",
  };
}
