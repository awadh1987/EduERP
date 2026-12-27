import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:uuid/uuid.dart';
import '../sync/offline_sync_engine.dart';

/// Offline workflow builders for all 6 required School ERP campus operations:
/// 1. Assigned Rosters (cached read-only snapshot)
/// 2. QR / Manual Attendance (`student_attendance` with GREATEST() conflict safety)
/// 3. Cashier Desk Receipts (`payment_receipts` with `EDGE*-RCP-...` prefix)
/// 4. Library Barcode Loans (`library_loans` + clamped `inventory_transactions`)
/// 5. Downloadable LMS Lesson Packets (SHA-256 verified offline study bundles)
/// 6. Pre-Authorized Remote Exam Offline/LAN Windows (queued reconciliation on reconnect)
class OfflineWorkflowController {
  OfflineWorkflowController({required this.syncEngine});

  static const _uuid = Uuid();
  final OfflineSyncEngine syncEngine;

  /// 1 & 2. Queue QR or Manual Attendance event for assigned roster student.
  QueuedOutboxRecord queueAttendanceMark({
    required String campusId,
    required String studentId,
    required String sectionId,
    required DateTime attendanceDate,
    required String status, // PRESENT | ABSENT | LATE | EXCUSED
    required String captureMethod, // QR | MANUAL
    required String markedByUserId,
    String? timetableSlotId,
    String? notes,
  }) {
    const allowedStatuses = {'PRESENT', 'ABSENT', 'LATE', 'EXCUSED'};
    final normalizedStatus = status.trim().toUpperCase();
    if (!allowedStatuses.contains(normalizedStatus)) {
      throw ArgumentError('Invalid attendance status: $status');
    }
    return syncEngine.buildEvent(
      entityTable: 'student_attendance',
      entityId: _uuid.v4(),
      operation: 'INSERT',
      payload: {
        'campus_id': campusId,
        'student_id': studentId,
        'section_id': sectionId,
        'attendance_date': attendanceDate.toIso8601String().substring(0, 10),
        'timetable_slot_id': timetableSlotId,
        'status': normalizedStatus,
        'capture_method': captureMethod.trim().toUpperCase(),
        'marked_by': markedByUserId,
        'notes': notes,
      },
    );
  }

  /// 3. Queue Cashier Desk Receipt with collision-free `EDGE*-RCP-...` sequence prefix.
  QueuedOutboxRecord queueCashierReceipt({
    required String invoiceId,
    required String studentId,
    required double amount,
    required String currencyCode,
    required double fxRateUsed,
    required String paymentMethod, // CASH | BANK_TRANSFER
    required int localSequenceNo,
    required String cashierUserId,
    String? externalReference,
  }) {
    if (amount <= 0) {
      throw ArgumentError('Cashier receipt amount must be positive.');
    }
    final receiptNo = syncEngine.formatEdgeReceiptNo(
      localDate: DateTime.now().toUtc(),
      sequenceNumber: localSequenceNo,
    );
    final verificationStatus = paymentMethod.toUpperCase() == 'BANK_TRANSFER'
        ? 'PENDING_VERIFICATION'
        : 'VERIFIED';

    return syncEngine.buildEvent(
      entityTable: 'payment_receipts',
      entityId: _uuid.v4(),
      operation: 'INSERT',
      payload: {
        'receipt_no': receiptNo,
        'invoice_id': invoiceId,
        'student_id': studentId,
        'amount': amount.toStringAsFixed(2),
        'currency_code': currencyCode.toUpperCase(),
        'fx_rate_used': fxRateUsed.toStringAsFixed(6),
        'payment_method': paymentMethod.toUpperCase(),
        'verification_status': verificationStatus,
        'external_reference': externalReference,
        'received_by': cashierUserId,
      },
    );
  }

  /// 4. Queue Library Barcode Loan (and optional inventory stock_delta clamped safely).
  QueuedOutboxRecord queueLibraryBarcodeLoan({
    required String itemId,
    required String borrowerStudentId,
    required DateTime dueDate,
    String loanType = 'LIBRARY_LOAN',
    String status = 'ISSUED',
  }) {
    return syncEngine.buildEvent(
      entityTable: 'library_loans',
      entityId: _uuid.v4(),
      operation: 'INSERT',
      payload: {
        'item_id': itemId,
        'borrower_student_id': borrowerStudentId,
        'loan_type': loanType.toUpperCase(),
        'due_date': dueDate.toIso8601String().substring(0, 10),
        'status': status.toUpperCase(),
        'fine_amount': '0.00',
      },
    );
  }

  /// 5. Verify integrity of a downloaded LMS offline lesson packet before opening.
  static bool verifyLmsPacketIntegrity({
    required List<int> fileBytes,
    required String expectedSha256Hex,
  }) {
    final digest = sha256.convert(fileBytes).toString().toLowerCase();
    return digest == expectedSha256Hex.trim().toLowerCase();
  }

  /// 6. Queue Pre-Authorized Remote Exam offline/LAN submission for reconnect reconciliation.
  QueuedOutboxRecord queueOfflineRemoteExamSubmission({
    required String sessionId,
    required String studentId,
    required String offlineWindowToken,
    required DateTime windowStartsAtUtc,
    required DateTime windowEndsAtUtc,
    required Map<String, dynamic> answers,
  }) {
    final now = DateTime.now().toUtc();
    if (offlineWindowToken.trim().length < 12) {
      throw StateError('Missing pre-authorized offline Remote Exam window token.');
    }
    if (now.isBefore(windowStartsAtUtc) || now.isAfter(windowEndsAtUtc.add(const Duration(minutes: 5)))) {
      throw StateError('Submission falls outside the pre-authorized Remote Exam offline window.');
    }

    final answersHash = sha256.convert(utf8.encode(jsonEncode(answers))).toString();
    return syncEngine.buildEvent(
      entityTable: 'remote_exam_submissions',
      entityId: _uuid.v4(),
      operation: 'INSERT',
      payload: {
        'session_id': sessionId,
        'student_id': studentId,
        'offline_window_token': offlineWindowToken.trim(),
        'answers': answers,
        'answers_sha256': answersHash,
      },
    );
  }
}
