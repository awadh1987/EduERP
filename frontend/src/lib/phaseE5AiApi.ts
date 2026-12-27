import { clientApiFetch } from "@/lib/api";

export type NextAIRoutingPolicy =
  | "CLOUD_GEMINI"
  | "SELF_HOSTED_OLLAMA"
  | "EDGE_OLLAMA_ONLY"
  | "HYBRID_FALLBACK";

export interface NextAiPolicyResponse {
  tenant_id: string;
  institution_sector: string;
  edge_mode: boolean;
  effective_routing_policy: NextAIRoutingPolicy;
  zero_external_egress: boolean;
  enforce_pii_redaction: boolean;
  gemini_model: string;
  ollama_model: string;
  daily_request_quota: number;
  daily_token_quota: number;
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
  prompt_sha256: string;
}

export async function getAiPolicyApi(): Promise<NextAiPolicyResponse> {
  return clientApiFetch<NextAiPolicyResponse>("/api/v1/ai/policy");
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
  locale: "ar" | "en";
}): Promise<NextCopilotQueryResponse> {
  return clientApiFetch<NextCopilotQueryResponse>("/api/v1/ai/copilot/query", {
    method: "POST",
    body: JSON.stringify(payload),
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
