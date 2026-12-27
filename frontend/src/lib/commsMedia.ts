/**
 * Next.js App Router API client wrappers for Omnichannel Communications,
 * Signed Webhooks, In-App Messaging, and the Chunked/Signed Media Pipeline.
 */
import { clientApiFetch } from "./api";

export interface WebhookSubscriptionPayload {
  campus_id?: string | null;
  name: string;
  target_url: string;
  signing_secret: string;
  subscribed_events: string[];
  max_retries?: number;
}

export interface ExternalShareRequest {
  channel: "WHATSAPP" | "SMS" | "EMAIL" | "PUSH" | "TELEGRAM";
  recipient: string;
  locale: "ar" | "en";
  subject?: string;
  body: string;
  thread_ref?: string;
  attachments: Array<{
    asset_id?: string;
    filename: string;
    url: string;
    mime_type: string;
    size_bytes: number;
  }>;
}

export interface ChunkInitRequest {
  folder: string;
  filename: string;
  total_size_bytes: number;
  chunk_size_bytes: number;
  expected_sha256?: string;
}

export async function createWebhookSubscriptionApi(payload: WebhookSubscriptionPayload) {
  return clientApiFetch("/api/v1/communications/webhooks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function replayWebhookDeliveryApi(deliveryId: string) {
  return clientApiFetch(`/api/v1/communications/webhooks/deliveries/${deliveryId}/replay`, {
    method: "POST",
  });
}

export async function enqueueExternalShareApi(payload: ExternalShareRequest) {
  return clientApiFetch("/api/v1/communications/share", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function postChatMessageApi(
  threadId: string,
  body: string,
  attachments: ExternalShareRequest["attachments"],
  isUrgent: boolean,
) {
  return clientApiFetch(`/api/v1/communications/chat/threads/${threadId}/messages`, {
    method: "POST",
    body: JSON.stringify({ body, attachments, is_urgent: isUrgent }),
  });
}

export async function markChatThreadReadApi(threadId: string) {
  return clientApiFetch(`/api/v1/communications/chat/threads/${threadId}/read`, {
    method: "POST",
  });
}

export async function initChunkedUploadApi(payload: ChunkInitRequest) {
  return clientApiFetch("/api/v1/media/uploads/init", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function requestSignedMediaUrlApi(assetId: string, expiresInSeconds = 300) {
  return clientApiFetch(
    `/api/v1/media/${assetId}/signed-url?expires_in_seconds=${expiresInSeconds}`,
    { method: "GET" },
  );
}
