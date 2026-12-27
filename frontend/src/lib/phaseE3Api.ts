import { clientApiFetch } from "@/lib/api";

export type CurriculumFrameworkType = "NATIONAL" | "IB" | "BRITISH" | "AMERICAN" | "CUSTOM";
export type CurriculumPanelRole = "ministry" | "principal" | "teacher" | "parent-student";
export type ProctoringTier =
  | "LIGHT_GUIDED"
  | "BROWSER_LOCK_TELEMETRY"
  | "STRICT_IDENTITY_SEB";

export async function fetchCurriculumFrameworksApi() {
  return clientApiFetch<Record<string, unknown>[]>("/api/v1/curricula/frameworks");
}

export async function fetchCurriculumRolePanelApi(panelRole: CurriculumPanelRole) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/curricula/panels/${encodeURIComponent(panelRole)}`,
  );
}

export async function signOffCurriculumUnitApi(
  unitId: string,
  payload: { decision: "APPROVED" | "REJECTED"; notes?: string },
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/curricula/units/${encodeURIComponent(unitId)}/sign-off`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function fetchRemoteExamPoliciesApi() {
  return clientApiFetch<Record<string, unknown>[]>("/api/v1/remote-exams/policies");
}

export async function updateRemoteExamPolicyApi(
  gradeCode: string,
  payload: {
    proctoring_tier: ProctoringTier;
    default_iep_extra_pct?: number;
    public_ministry_exemption?: boolean;
  },
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/remote-exams/policies/${encodeURIComponent(gradeCode)}`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export async function issueExamAdmissionPermitApi(
  sessionId: string,
  payload: { student_no: string; seat_no: string; iep_extra_minutes: number },
) {
  return clientApiFetch<{ document_no: string; verification_token: string }>(
    `/api/v1/remote-exams/sessions/${encodeURIComponent(sessionId)}/permits`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function submitRemoteExamAttemptApi(
  submissionId: string,
  idempotencyKey: string,
  answers: Record<string, string>,
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/remote-exams/submissions/${encodeURIComponent(submissionId)}/submit`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ answers }),
    },
  );
}

export async function reviewFlaggedExamAttemptApi(
  submissionId: string,
  payload: { decision: "CLEAR_AND_ACCEPT" | "CONFIRM_INVALIDATION"; rationale: string },
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/remote-exams/submissions/${encodeURIComponent(submissionId)}/maker-checker-review`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function syncRemoteExamGradebookApi(sessionId: string) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/remote-exams/sessions/${encodeURIComponent(sessionId)}/sync-gradebook`,
    { method: "POST" },
  );
}
