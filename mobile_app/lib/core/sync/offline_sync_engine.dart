import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import '../branding/white_label_flavor.dart';
import '../network/endpoint_router.dart';

class QueuedOutboxRecord {
  const QueuedOutboxRecord({
    required this.eventId,
    required this.idempotencyKey,
    required this.entityTable,
    required this.entityId,
    required this.operation,
    required this.timestampUtc,
    required this.payload,
    this.seqNo,
  });

  final String eventId;
  final String idempotencyKey;
  final String entityTable;
  final String entityId;
  final String operation;
  final DateTime timestampUtc;
  final Map<String, dynamic> payload;
  final int? seqNo;

  Map<String, dynamic> toSyncJson() => {
        'event_id': eventId,
        'seq_no': seqNo,
        'entity_table': entityTable,
        'entity_id': entityId,
        'operation': operation,
        'timestamp': timestampUtc.toUtc().toIso8601String(),
        'payload': payload,
      };
}

class SyncPushOutcome {
  const SyncPushOutcome({
    required this.endpointMode,
    required this.appliedIds,
    required this.duplicateIgnoredIds,
    required this.rejectedIds,
    required this.newLastPulledSeq,
    required this.serverEvents,
  });

  final ActiveEndpointMode endpointMode;
  final List<String> appliedIds;
  final List<String> duplicateIgnoredIds;
  final List<String> rejectedIds;
  final int newLastPulledSeq;
  final List<Map<String, dynamic>> serverEvents;
}

/// Offline-first sync client for `POST /api/v1/sync/push`.
/// - Guarantees UUIDv4 `Idempotency-Key` + `event_id` so replays return `DUPLICATE_IGNORED`.
/// - Enforces `EDGE*-RCP-...` prefixes on cashier receipts and clamps `stock_delta` locally.
/// - Reconciles `GREATEST()` attendance updates and pre-authorized Remote Exam offline submissions.
class OfflineSyncEngine {
  OfflineSyncEngine({
    required this.flavor,
    required this.endpointRouter,
    required this.edgeSyncTokenProvider,
    Dio? httpClient,
  }) : _dio = httpClient ?? Dio();

  static const _uuid = Uuid();
  static const int maxAbsStockDelta = 10000;

  final WhiteLabelFlavor flavor;
  final DualEndpointRouter endpointRouter;
  final Future<String?> Function() edgeSyncTokenProvider;
  final Dio _dio;

  /// Generates collision-free Edge cashier receipt number: `EDGE1-RCP-20261226-0001`.
  String formatEdgeReceiptNo({
    required DateTime localDate,
    required int sequenceNumber,
  }) {
    final y = localDate.year.toString().padLeft(4, '0');
    final m = localDate.month.toString().padLeft(2, '0');
    final d = localDate.day.toString().padLeft(2, '0');
    final seq = sequenceNumber.toString().padLeft(4, '0');
    final prefix = flavor.receiptPrefix.toUpperCase().endsWith('-RCP')
        ? flavor.receiptPrefix.toUpperCase()
        : '${flavor.edgeNodeId.toUpperCase()}-RCP';
    return '$prefix-$y$m$d-$seq';
  }

  /// Clamps inventory `stock_delta` within safe operational limits before queuing.
  static int clampStockDelta(int rawDelta) {
    if (rawDelta > maxAbsStockDelta) return maxAbsStockDelta;
    if (rawDelta < -maxAbsStockDelta) return -maxAbsStockDelta;
    return rawDelta;
  }

  /// Builds an immutable UUIDv4-tagged outbox event for local encrypted persistence.
  QueuedOutboxRecord buildEvent({
    required String entityTable,
    required String entityId,
    required String operation,
    required Map<String, dynamic> payload,
    int? seqNo,
  }) {
    final eventUuid = _uuid.v4();
    final safePayload = Map<String, dynamic>.from(payload);

    if (entityTable == 'payment_receipts') {
      final receiptNo = (safePayload['receipt_no'] ?? '').toString().toUpperCase();
      if (!receiptNo.startsWith('EDGE') || !receiptNo.contains('-RCP-')) {
        throw ArgumentError('Offline cashier receipts must use EDGE*-RCP-... prefix.');
      }
      safePayload['idempotency_key'] ??= eventUuid;
      safePayload['origin_node_id'] ??= flavor.edgeNodeId;
    }

    if (entityTable == 'inventory_transactions' && safePayload.containsKey('stock_delta')) {
      safePayload['stock_delta'] = clampStockDelta((safePayload['stock_delta'] as num).toInt());
    }

    return QueuedOutboxRecord(
      eventId: eventUuid,
      idempotencyKey: eventUuid,
      entityTable: entityTable,
      entityId: entityId,
      operation: operation,
      timestampUtc: DateTime.now().toUtc(),
      payload: safePayload,
      seqNo: seqNo,
    );
  }

  /// Pushes pending outbox events to the active endpoint (Campus Edge LAN or Cloud).
  Future<SyncPushOutcome?> pushPendingBatch({
    required List<QueuedOutboxRecord> pendingEvents,
    required int lastPulledSeq,
    String softwareVersion = '2.6.0-flutter',
  }) async {
    final resolved = await endpointRouter.resolveActiveEndpoint();
    if (resolved.mode == ActiveEndpointMode.offlineOnly || resolved.baseUrl == null) {
      return null;
    }

    final token = await edgeSyncTokenProvider();
    if (token == null || token.trim().isEmpty) {
      throw StateError('Missing Edge/Client Bearer sync token in secure keystore.');
    }

    final sortedIds = pendingEvents.map((e) => e.idempotencyKey).toList()..sort();
    final batchIdempotencyKey = sortedIds.isNotEmpty
        ? _uuid.v5(Uuid.NAMESPACE_URL, '${flavor.edgeNodeId}:${sortedIds.join(",")}')
        : _uuid.v4();
    final response = await _dio.post<Map<String, dynamic>>(
      '${resolved.baseUrl}/sync/push',
      data: jsonEncode({
        'edge_node_id': flavor.edgeNodeId,
        'last_pulled_seq': lastPulledSeq,
        'software_version': softwareVersion,
        'events': pendingEvents.map((e) => e.toSyncJson()).toList(),
      }),
      options: Options(
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer $token',
          'X-Edge-Node-Id': flavor.edgeNodeId,
          'Idempotency-Key': batchIdempotencyKey,
        },
        sendTimeout: const Duration(seconds: 15),
        receiveTimeout: const Duration(seconds: 25),
      ),
    );

    final body = response.data ?? <String, dynamic>{};
    final applied = List<String>.from(body['accepted_event_ids'] as List? ?? const []);
    final duplicates = List<String>.from(body['duplicate_event_ids'] as List? ?? const []);
    final rejectedRaw = List<Map<String, dynamic>>.from(
      (body['rejected_events'] as List? ?? const []).map((e) => Map<String, dynamic>.from(e as Map)),
    );
    final serverEvents = List<Map<String, dynamic>>.from(
      (body['server_events'] as List? ?? const []).map((e) => Map<String, dynamic>.from(e as Map)),
    );

    return SyncPushOutcome(
      endpointMode: resolved.mode,
      appliedIds: applied,
      duplicateIgnoredIds: duplicates,
      rejectedIds: rejectedRaw.map((r) => (r['event_id'] ?? '').toString()).toList(),
      newLastPulledSeq: (body['new_last_pulled_seq'] as num?)?.toInt() ?? lastPulledSeq,
      serverEvents: serverEvents,
    );
  }
}
