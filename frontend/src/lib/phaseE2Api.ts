import { clientApiFetch } from "@/lib/api";

export type ExternalSslMode = "require" | "verify-full";
export type BulkEntityType =
  | "STUDENTS"
  | "GUARDIANS"
  | "GRADES"
  | "FEES"
  | "STAFF"
  | "TIMETABLES"
  | "EXAM_ROSTER"
  | "MINISTRY_INTAKE";
export type BulkImportFormat = "XLSX" | "CSV" | "JSON";
export type BulkExportFormat = "XLSX" | "CSV" | "JSON" | "PDF";
export type DocumentStatus = "DRAFT" | "REVIEW" | "APPROVED" | "SIGNED" | "ISSUED" | "ARCHIVED";

export interface ExternalDbPayload {
  db_host: string;
  db_port: number;
  db_name: string;
  db_user: string;
  db_password: string;
  db_ssl_mode: ExternalSslMode;
  ca_cert_pem?: string | null;
  pool_size: number;
  max_overflow: number;
  statement_cache_size: 0;
}

export async function testExternalDbApi(tenantId: string, payload: ExternalDbPayload) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/test-external-db`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function configureExternalDbApi(tenantId: string, payload: ExternalDbPayload) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/configure-external-db`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function rotateExternalDbCredentialsApi(
  tenantId: string,
  payload: { db_user: string; db_password: string; ca_cert_pem?: string | null },
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/rotate-db-credentials`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export async function runRemoteMigrationsApi(tenantId: string) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/run-remote-migrations`,
    { method: "POST" },
  );
}

export async function rollbackManagedDbApi(tenantId: string) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/rollback-managed-db`,
    { method: "POST" },
  );
}

export async function verifyTenantDomainApi(tenantId: string, customDomain?: string) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/tenants/${encodeURIComponent(tenantId)}/verify-domain`,
    { method: "POST", body: JSON.stringify({ custom_domain: customDomain ?? null }) },
  );
}

export async function transitionDocumentApi(
  docId: string,
  nextStatus: DocumentStatus,
  overlays?: { stamp_overlay_url?: string; signature_overlay_url?: string },
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(docId)}/transition`,
    {
      method: "POST",
      body: JSON.stringify({ next_status: nextStatus, ...overlays }),
    },
  );
}

export async function batchPrintDocumentsApi(documentIds: string[], outputFormat: "PDF" | "ZIP") {
  return clientApiFetch<Record<string, unknown>>("/api/v1/documents/batch-print", {
    method: "POST",
    body: JSON.stringify({ document_ids: documentIds, output_format: outputFormat }),
  });
}

export async function publicVerifyDocumentApi(token: string) {
  return clientApiFetch<{
    valid: boolean;
    reason?: string;
    document_no?: string;
    doc_type?: string;
    title_ar?: string;
    title_en?: string;
    status?: string;
    issued_at?: string | null;
    pdf_sha256_prefix?: string;
    school_slug?: string;
  }>(`/api/v1/documents/verify/${encodeURIComponent(token)}`);
}

export async function bulkImportEntitiesApi(payload: {
  entity_type: BulkEntityType;
  file_format: BulkImportFormat;
  mode: "DRY_RUN" | "COMMIT";
  raw_content: string;
}) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/documents/import-export/import", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function bulkExportEntitiesApi(payload: {
  entity_type: BulkEntityType;
  export_format: BulkExportFormat;
  rows: Record<string, unknown>[];
}) {
  return clientApiFetch<{ content: string; mime_type: string; sha256: string }>(
    "/api/v1/documents/import-export/export",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}
