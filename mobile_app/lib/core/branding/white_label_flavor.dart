import 'package:flutter/material.dart';

/// Compile-time white-label flavor configuration injected via `--dart-define-from-file=flavors/<slug>.json`.
/// Maps 1:1 to web `--brand-*` CSS variables and `BASE_DOMAIN=edu-ye.online`.
class WhiteLabelFlavor {
  const WhiteLabelFlavor({
    required this.tenantSlug,
    required this.schoolNameAr,
    required this.schoolNameEn,
    required this.baseDomain,
    required this.customDomain,
    required this.edgeLanBaseUrl,
    required this.edgeNodeId,
    required this.receiptPrefix,
    required this.primaryHex,
    required this.secondaryHex,
    required this.accentHex,
    required this.logoAssetPath,
    required this.defaultLocale,
    required this.hidePlatformBranding,
  });

  final String tenantSlug;
  final String schoolNameAr;
  final String schoolNameEn;
  final String baseDomain;
  final String customDomain;
  final String edgeLanBaseUrl;
  final String edgeNodeId;
  final String receiptPrefix;
  final String primaryHex;
  final String secondaryHex;
  final String accentHex;
  final String logoAssetPath;
  final String defaultLocale;
  final bool hidePlatformBranding;

  /// Loads compile-time flavor values safely via `String.fromEnvironment` (zero hardcoded secrets).
  factory WhiteLabelFlavor.fromEnvironment() {
    return const WhiteLabelFlavor(
      tenantSlug: String.fromEnvironment('TENANT_SLUG', defaultValue: 'future-academy-ye'),
      schoolNameAr: String.fromEnvironment('SCHOOL_NAME_AR', defaultValue: 'أكاديمية المستقبل النموذجية'),
      schoolNameEn: String.fromEnvironment('SCHOOL_NAME_EN', defaultValue: 'Future Model Academy'),
      baseDomain: String.fromEnvironment('BASE_DOMAIN', defaultValue: 'edu-ye.online'),
      customDomain: String.fromEnvironment('CUSTOM_DOMAIN', defaultValue: ''),
      edgeLanBaseUrl: String.fromEnvironment('EDGE_LAN_URL', defaultValue: 'http://edge.school.local/api/v1'),
      edgeNodeId: String.fromEnvironment('EDGE_NODE_ID', defaultValue: 'EDGE1'),
      receiptPrefix: String.fromEnvironment('RECEIPT_PREFIX', defaultValue: 'EDGE1-RCP'),
      primaryHex: String.fromEnvironment('BRAND_PRIMARY', defaultValue: '#3730A3'),
      secondaryHex: String.fromEnvironment('BRAND_SECONDARY', defaultValue: '#1E1B4B'),
      accentHex: String.fromEnvironment('BRAND_ACCENT', defaultValue: '#6366F1'),
      logoAssetPath: String.fromEnvironment('BRAND_LOGO_ASSET', defaultValue: 'assets/branding/eduerp_logo.png'),
      defaultLocale: String.fromEnvironment('DEFAULT_LOCALE', defaultValue: 'ar'),
      hidePlatformBranding: bool.fromEnvironment('HIDE_PLATFORM_BRANDING', defaultValue: true),
    );
  }

  /// Resolves Cloud API base URL (`custom_domain` takes precedence over `{tenant_slug}.edu-ye.online` or apex `edu-ye.online`).
  String get cloudApiBaseUrl {
    final cleanCustom = customDomain.trim().replaceAll(RegExp(r'^https?://'), '').replaceAll(RegExp(r'/$'), '');
    if (cleanCustom.isNotEmpty) {
      return 'https://$cleanCustom/api/v1';
    }
    final cleanSlug = tenantSlug.trim().toLowerCase();
    if (cleanSlug.isEmpty || cleanSlug == 'platform' || cleanSlug == 'www') {
      return 'https://$baseDomain/api/v1';
    }
    return 'https://$cleanSlug.$baseDomain/api/v1';
  }

  Color get primaryColor => _parseHexColor(primaryHex, const Color(0xFF3730A3));
  Color get secondaryColor => _parseHexColor(secondaryHex, const Color(0xFF1E1B4B));
  Color get accentColor => _parseHexColor(accentHex, const Color(0xFF6366F1));

  ThemeData buildTheme() {
    return ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(
        seedColor: primaryColor,
        primary: primaryColor,
        secondary: secondaryColor,
        tertiary: accentColor,
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: primaryColor,
        foregroundColor: Colors.white,
        elevation: 0,
      ),
    );
  }

  static Color _parseHexColor(String raw, Color fallback) {
    final cleaned = raw.trim().replaceFirst('#', '');
    if (cleaned.length != 6 && cleaned.length != 8) return fallback;
    final parsed = int.tryParse(cleaned.length == 6 ? 'FF$cleaned' : cleaned, radix: 16);
    return parsed != null ? Color(parsed) : fallback;
  }
}
