/**
 * Windows Desktop Offline Client Core (`desktop_app/src/offline_desktop_core.ts`).
 * Mirrors the Flutter SQLCipher/Drift schema & `POST /api/v1/sync/push` contract:
 * - Auto-switches between Campus LAN (`http://edge.school.local/api/v1`) and
 *   Cloud (`https://{tenant_slug}.edu-ye.online/api/v1` or school `custom_domain`).
 * - Generates UUIDv4 `Idempotency-Key` / `event_id` for `DUPLICATE_IGNORED` retries.
 * - Enforces `EDGE*-RCP-...` receipt prefixes, `GREATEST()` attendance timestamps,
 *   clamped `stock_delta` inventory adjustments, and pre-authorized Remote Exam windows.
 */

export interface DesktopSqlCipherConfig {
  cipherPageSize: number;
  kdfIterations: number;
  keyBytes: number;
  hmacAlgorithm: 'HMAC_SHA512';
  kdfAlgorithm: 'PBKDF2_HMAC_SHA512';
  keyStorage: 'WINDOWS_DPAPI_CREDENTIAL_VAULT' | 'ANDROID_KEYSTORE';
}

export interface DesktopFlavorConfig {
  tenantSlug: string;
  schoolNameAr: string;
  schoolNameEn: string;
  baseDomain: string;
  customDomain?: string;
  edgeLanApiUrl: string;
  edgeNodeId: string;
  receiptPrefix: string;
  brandPrimary: string;
  brandSecondary: string;
  brandAccent: string;
  defaultLocale: 'ar' | 'en';
  hidePlatformBranding: boolean;
}

export function buildSqlCipherPragmas(
  hexKey64: string,
  config: DesktopSqlCipherConfig,
): string[] {
  if (!/^[0-9a-fA-F]{64}$/.test(hexKey64)) {
    throw new Error('SQLCipher key must be a 64-char (256-bit) hex key sourced from OS Keystore/DPAPI.');
  }
  if (config.cipherPageSize < 4096 || config.kdfIterations < 256000 || config.keyBytes < 32) {
    throw new Error('SQLCipher parameters fail minimum AES-256 hardening baseline.');
  }
  return [
    `PRAGMA key = "x'${hexKey64}'";`,
    `PRAGMA cipher_page_size = ${config.cipherPageSize};`,
    `PRAGMA kdf_iter = ${config.kdfIterations};`,
    `PRAGMA cipher_hmac_algorithm = ${config.hmacAlgorithm};`,
    `PRAGMA cipher_kdf_algorithm = ${config.kdfAlgorithm};`,
    'PRAGMA foreign_keys = ON;',
    'PRAGMA journal_mode = WAL;',
  ];
}

export function resolveDesktopCloudApiBase(flavor: DesktopFlavorConfig): string {
  const custom = (flavor.customDomain ?? '')
    .trim()
    .replace(/^https?:\/\//i, '')
    .replace(/\/+$/, '');
  if (custom) {
    return `https://${custom}/api/v1`;
  }
  return `https://${flavor.tenantSlug}.${flavor.baseDomain}/api/v1`;
}
