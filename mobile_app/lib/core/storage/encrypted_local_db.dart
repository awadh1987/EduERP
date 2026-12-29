import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:drift/drift.dart';
import 'package:drift/native.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqlcipher_flutter_libs/sqlcipher_flutter_libs.dart';
import 'package:sqlite3/open.dart';

/// Encryption settings enforced on every SQLCipher database open.
class LocalVaultEncryptionConfig {
  const LocalVaultEncryptionConfig({
    this.cipherPageSize = 4096,
    this.kdfIterations = 256000,
    this.keyBytes = 32,
    this.hmacAlgorithm = 'HMAC_SHA512',
    this.kdfAlgorithm = 'PBKDF2_HMAC_SHA512',
  });

  final int cipherPageSize;
  final int kdfIterations;
  final int keyBytes;
  final String hmacAlgorithm;
  final String kdfAlgorithm;

  bool get isCompliant =>
      cipherPageSize >= 4096 && kdfIterations >= 256000 && keyBytes >= 32;
}

/// Manages a 256-bit SQLCipher encryption key inside Android Keystore / Windows Credential Vault.
/// Never stores plaintext keys in SharedPreferences, source code, or world-readable files.
class SecureVaultKeyManager {
  SecureVaultKeyManager({
    FlutterSecureStorage? storage,
    this.keyAlias = 'school_erp_sqlcipher_master_key_v1',
  }) : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
            );

  final FlutterSecureStorage _storage;
  final String keyAlias;

  Future<String> getOrCreateHexKey() async {
    final existing = await _storage.read(key: keyAlias);
    if (existing != null && RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(existing)) {
      return existing;
    }
    final rng = Random.secure();
    final bytes = List<int>.generate(32, (_) => rng.nextInt(256));
    final hexKey = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
    await _storage.write(key: keyAlias, value: hexKey);
    return hexKey;
  }
}

/// Drift table definitions for offline-first School ERP operations.
class CachedRosters extends Table {
  TextColumn get studentId => text()();
  TextColumn get tenantSlug => text()();
  TextColumn get sectionId => text()();
  TextColumn get campusId => text()();
  TextColumn get admissionNo => text()();
  TextColumn get fullNameAr => text()();
  TextColumn get fullNameEn => text()();
  TextColumn get qrToken => text()();
  DateTimeColumn get cachedAt => dateTime().withDefault(currentDateAndTime)();

  @override
  Set<Column<Object>> get primaryKey => {studentId};
}

class OfflineOutboxEvents extends Table {
  /// UUIDv4 idempotency event_id sent to POST /api/v1/sync/push.
  TextColumn get eventId => text()();
  TextColumn get idempotencyKey => text()();
  TextColumn get tenantSlug => text()();
  TextColumn get entityTable => text()();
  TextColumn get entityId => text()();
  TextColumn get operation => text()(); // INSERT | UPDATE
  TextColumn get payloadJson => text()();
  DateTimeColumn get clientTimestamp => dateTime()();
  TextColumn get status => text().withDefault(const Constant('PENDING'))(); // PENDING | SYNCED | DUPLICATE_IGNORED | FAILED
  IntColumn get retryCount => integer().withDefault(const Constant(0))();
  TextColumn get lastError => text().nullable()();

  @override
  Set<Column<Object>> get primaryKey => {eventId};
}

class DownloadedLmsPackets extends Table {
  TextColumn get packetId => text()();
  TextColumn get tenantSlug => text()();
  TextColumn get courseId => text()();
  TextColumn get titleAr => text()();
  TextColumn get titleEn => text()();
  TextColumn get localRelPath => text()();
  TextColumn get sha256Checksum => text()();
  IntColumn get sizeBytes => integer()();
  DateTimeColumn get downloadedAt => dateTime().withDefault(currentDateAndTime)();

  @override
  Set<Column<Object>> get primaryKey => {packetId};
}

class AuthorizedRemoteExamWindows extends Table {
  TextColumn get sessionId => text()();
  TextColumn get tenantSlug => text()();
  TextColumn get studentId => text()();
  TextColumn get offlineWindowToken => text()();
  TextColumn get questionsJson => text()();
  DateTimeColumn get windowStartsAt => dateTime()();
  DateTimeColumn get windowEndsAt => dateTime()();
  TextColumn get queuedAnswersJson => text().nullable()();
  TextColumn get submissionStatus => text().withDefault(const Constant('READY'))(); // READY | QUEUED_OFFLINE | RECONCILED

  @override
  Set<Column<Object>> get primaryKey => {sessionId, studentId};
}

class LocalReceiptSequences extends Table {
  TextColumn get nodePrefix => text()();
  TextColumn get yyyymmdd => text()();
  IntColumn get lastSeq => integer().withDefault(const Constant(0))();

  @override
  Set<Column<Object>> get primaryKey => {nodePrefix, yyyymmdd};
}

/// Encrypted SQLCipher/Drift database connector.
class EncryptedSchoolErpVault {
  EncryptedSchoolErpVault({
    required this.tenantSlug,
    this.config = const LocalVaultEncryptionConfig(),
    SecureVaultKeyManager? keyManager,
  }) : _keyManager = keyManager ??
            SecureVaultKeyManager(
              keyAlias:
                  'school_erp_sqlcipher_key_${tenantSlug.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_')}_v1',
            );

  final String tenantSlug;
  final LocalVaultEncryptionConfig config;
  final SecureVaultKeyManager _keyManager;

  /// Opens an isolated, tenant-scoped SQLCipher database file inside app private storage.
  Future<QueryExecutor> openEncryptedExecutor() async {
    if (!config.isCompliant) {
      throw StateError(
        'SQLCipher config must enforce >=4096 page size, >=256000 KDF iterations, and 256-bit key.',
      );
    }
    if (Platform.isAndroid) {
      open.overrideFor(OperatingSystem.android, openCipherOnAndroid);
    }

    final safeSlug = tenantSlug.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
    final appDir = await getApplicationDocumentsDirectory();
    final dbFile = File(p.join(appDir.path, 'vaults', 'erp_vault_$safeSlug.sqlite'));
    await dbFile.parent.create(recursive: true);

    final hexKey = await _keyManager.getOrCreateHexKey();

    return NativeDatabase.createInBackground(
      dbFile,
      setup: (rawDb) {
        // Bind SQLCipher key strictly via hex literal derived from OS Keystore.
        rawDb.execute("PRAGMA key = \"x'$hexKey'\";");
        rawDb.execute('PRAGMA cipher_page_size = ${config.cipherPageSize};');
        rawDb.execute('PRAGMA kdf_iter = ${config.kdfIterations};');
        rawDb.execute('PRAGMA cipher_hmac_algorithm = ${config.hmacAlgorithm};');
        rawDb.execute('PRAGMA cipher_kdf_algorithm = ${config.kdfAlgorithm};');
        final cipherRows = rawDb.select('PRAGMA cipher_version;');
        if (cipherRows.isEmpty || (cipherRows.first.values.first?.toString() ?? '').isEmpty) {
          throw StateError('SQLCipher encryption runtime is unavailable; refusing to open plaintext DB.');
        }
        rawDb.execute('PRAGMA foreign_keys = ON;');
        rawDb.execute('PRAGMA journal_mode = WAL;');
      },
    );
  }

  /// Helper to serialize an event payload deterministically for encrypted outbox persistence.
  static String serializePayload(Map<String, dynamic> payload) => jsonEncode(payload);
}
