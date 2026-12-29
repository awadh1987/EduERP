import 'dart:io';
import 'package:dio/dio.dart';
import 'package:dio/io.dart';
import '../branding/white_label_flavor.dart';

enum ActiveEndpointMode {
  campusEdgeLan,
  cloudPrimary,
  offlineOnly,
}

class EndpointResolutionResult {
  const EndpointResolutionResult({
    required this.mode,
    required this.baseUrl,
    required this.latencyMs,
    required this.checkedAtUtc,
  });

  final ActiveEndpointMode mode;
  final String? baseUrl;
  final int? latencyMs;
  final DateTime checkedAtUtc;
}

/// Automatically switches between Campus LAN Edge (`https://edge.school.local/api/v1`)
/// and Cloud SaaS (`https://{tenant_slug}.edu-ye.online/api/v1` or school `custom_domain`).
class DualEndpointRouter {
  DualEndpointRouter({
    required this.flavor,
    Dio? probeClient,
    this.edgeProbeTimeout = const Duration(milliseconds: 1200),
    this.cloudProbeTimeout = const Duration(milliseconds: 3500),
    this.allowCleartextLanInDebug = false,
    this.trustedCertPinValidator,
  }) : _dio = probeClient ?? Dio() {
    if (trustedCertPinValidator != null && _dio.httpClientAdapter is IOHttpClientAdapter) {
      final adapter = _dio.httpClientAdapter as IOHttpClientAdapter;
      adapter.createHttpClient = () {
        final client = HttpClient(context: SecurityContext(withTrustedRoots: true));
        client.badCertificateCallback = (X509Certificate cert, String host, int port) {
          return trustedCertPinValidator!(cert, host, port);
        };
        return client;
      };
    }
  }

  final WhiteLabelFlavor flavor;
  final Dio _dio;
  final Duration edgeProbeTimeout;
  final Duration cloudProbeTimeout;
  final bool allowCleartextLanInDebug;
  final bool Function(X509Certificate cert, String host, int port)? trustedCertPinValidator;

  bool _isAllowedEndpointUrl(String rawUrl) {
    final uri = Uri.tryParse(rawUrl.trim());
    if (uri == null || uri.host.isEmpty) return false;
    if (uri.scheme == 'https') return true;
    const isDebugBuild = !bool.fromEnvironment('dart.vm.product');
    return isDebugBuild && allowCleartextLanInDebug && uri.scheme == 'http';
  }

  /// Probes Campus Edge LAN first for zero-bandwidth local sync; falls back to Cloud HTTPS.
  Future<EndpointResolutionResult> resolveActiveEndpoint() async {
    final now = DateTime.now().toUtc();

    if (_isAllowedEndpointUrl(flavor.edgeLanBaseUrl)) {
      final edgeLatency = await _probeHealth(
        _healthUrlFromApiBase(flavor.edgeLanBaseUrl),
        edgeProbeTimeout,
      );
      if (edgeLatency != null) {
        return EndpointResolutionResult(
          mode: ActiveEndpointMode.campusEdgeLan,
          baseUrl: flavor.edgeLanBaseUrl,
          latencyMs: edgeLatency,
          checkedAtUtc: now,
        );
      }
    }

    if (_isAllowedEndpointUrl(flavor.cloudApiBaseUrl)) {
      final cloudLatency = await _probeHealth(
        _healthUrlFromApiBase(flavor.cloudApiBaseUrl),
        cloudProbeTimeout,
      );
      if (cloudLatency != null) {
        return EndpointResolutionResult(
          mode: ActiveEndpointMode.cloudPrimary,
          baseUrl: flavor.cloudApiBaseUrl,
          latencyMs: cloudLatency,
          checkedAtUtc: now,
        );
      }
    }

    return EndpointResolutionResult(
      mode: ActiveEndpointMode.offlineOnly,
      baseUrl: null,
      latencyMs: null,
      checkedAtUtc: now,
    );
  }

  String _healthUrlFromApiBase(String apiBase) {
    final trimmed = apiBase.replaceAll(RegExp(r'/+$'), '');
    if (trimmed.endsWith('/api/v1')) {
      return '${trimmed.substring(0, trimmed.length - '/api/v1'.length)}/health';
    }
    return '$trimmed/health';
  }

  Future<int?> _probeHealth(String healthUrl, Duration timeout) async {
    final sw = Stopwatch()..start();
    try {
      final response = await _dio.get<dynamic>(
        healthUrl,
        options: Options(
          sendTimeout: timeout,
          receiveTimeout: timeout,
          validateStatus: (code) => code != null && code >= 200 && code < 300,
        ),
      );
      sw.stop();
      if (response.statusCode != null && response.statusCode! >= 200 && response.statusCode! < 300) {
        return sw.elapsedMilliseconds;
      }
      return null;
    } catch (_) {
      return null;
    }
  }
}
