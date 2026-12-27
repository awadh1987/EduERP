import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'core/branding/white_label_flavor.dart';
import 'core/network/endpoint_router.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final flavor = WhiteLabelFlavor.fromEnvironment();
  runApp(SchoolErpOfflineApp(flavor: flavor));
}

class SchoolErpOfflineApp extends StatefulWidget {
  const SchoolErpOfflineApp({super.key, required this.flavor});
  final WhiteLabelFlavor flavor;

  @override
  State<SchoolErpOfflineApp> createState() => _SchoolErpOfflineAppState();
}

class _SchoolErpOfflineAppState extends State<SchoolErpOfflineApp> {
  late Locale _locale;
  ActiveEndpointMode _endpointMode = ActiveEndpointMode.offlineOnly;
  String? _activeUrl;

  @override
  void initState() {
    super.initState();
    _locale = Locale(widget.flavor.defaultLocale);
    _probeConnectivity();
  }

  Future<void> _probeConnectivity() async {
    final router = DualEndpointRouter(flavor: widget.flavor);
    final res = await router.resolveActiveEndpoint();
    if (!mounted) return;
    setState(() {
      _endpointMode = res.mode;
      _activeUrl = res.baseUrl;
    });
  }

  void _toggleLocale() {
    setState(() {
      _locale = _locale.languageCode == 'ar' ? const Locale('en') : const Locale('ar');
    });
  }

  @override
  Widget build(BuildContext context) {
    final isAr = _locale.languageCode == 'ar';
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      title: isAr ? widget.flavor.schoolNameAr : widget.flavor.schoolNameEn,
      theme: widget.flavor.buildTheme(),
      locale: _locale,
      supportedLocales: const [Locale('ar'), Locale('en')],
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: Directionality(
        textDirection: isAr ? TextDirection.rtl : TextDirection.ltr,
        child: Scaffold(
          appBar: AppBar(
            title: Text(isAr ? widget.flavor.schoolNameAr : widget.flavor.schoolNameEn),
            actions: [
              TextButton(
                onPressed: _toggleLocale,
                child: Text(
                  isAr ? 'EN' : 'العربية',
                  style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600),
                ),
              ),
              IconButton(
                onPressed: _probeConnectivity,
                icon: const Icon(Icons.sync),
                tooltip: isAr ? 'فحص الاتصال والمزامنة' : 'Probe & Sync',
              ),
            ],
          ),
          body: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Card(
                child: ListTile(
                  leading: Icon(
                    _endpointMode == ActiveEndpointMode.offlineOnly
                        ? Icons.cloud_off
                        : _endpointMode == ActiveEndpointMode.campusEdgeLan
                            ? Icons.router
                            : Icons.cloud_done,
                    color: widget.flavor.primaryColor,
                  ),
                  title: Text(
                    isAr ? 'مسار المزامنة التلقائي (Encrypted SQLCipher)' : 'Auto-Switch Sync Target (Encrypted SQLCipher)',
                  ),
                  subtitle: Text(_activeUrl ?? (isAr ? 'وضع العمل دون اتصال (طابور محلي مشفر)' : 'Offline Mode (Encrypted Local Outbox)')),
                ),
              ),
              const SizedBox(height: 12),
              _WorkflowTile(
                icon: Icons.groups,
                title: isAr ? 'قوائم الشعب والطلاب المخصصة' : 'Assigned Class Rosters',
                subtitle: isAr ? 'تصفح محلي مشفر بدون إنترنت' : 'Encrypted local roster snapshot',
                color: widget.flavor.primaryColor,
              ),
              _WorkflowTile(
                icon: Icons.qr_code_scanner,
                title: isAr ? 'تحضير QR والتحضير اليدوي' : 'QR & Manual Attendance',
                subtitle: isAr ? 'تحديث آمن عبر GREATEST() بدون تعارض' : 'Conflict-safe GREATEST() sync queue',
                color: widget.flavor.secondaryColor,
              ),
              _WorkflowTile(
                icon: Icons.receipt_long,
                title: isAr ? 'صندوق التحصيل وإيصالات EDGE' : 'Cashier Desk Receipts',
                subtitle: '${widget.flavor.receiptPrefix}-YYYYMMDD-0001',
                color: widget.flavor.accentColor,
              ),
              _WorkflowTile(
                icon: Icons.menu_book,
                title: isAr ? 'إعارات المكتبة بالباركود والمخزون' : 'Library Barcode Loans & Stock',
                subtitle: isAr ? 'مزامنة موحدة مع تقليم stock_delta' : 'Idempotent barcode loans & clamped stock_delta',
                color: widget.flavor.primaryColor,
              ),
              _WorkflowTile(
                icon: Icons.download_for_offline,
                title: isAr ? 'حزم الدروس غير المتصلة (LMS)' : 'Downloadable LMS Lesson Packets',
                subtitle: isAr ? 'التحقق التلقائي بـ SHA-256' : 'SHA-256 verified offline study packets',
                color: widget.flavor.secondaryColor,
              ),
              _WorkflowTile(
                icon: Icons.assignment_turned_in,
                title: isAr ? 'نوافذ الاختبارات عن بُعد (LAN / Offline)' : 'Pre-Authorized Remote Exam Windows',
                subtitle: isAr ? 'مصالحة تلقائية للإجابات فور عودة الاتصال' : 'Queued submission reconciliation upon reconnect',
                color: widget.flavor.accentColor,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _WorkflowTile extends StatelessWidget {
  const _WorkflowTile({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.color,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ListTile(
        leading: CircleAvatar(
          backgroundColor: color.withOpacity(0.12),
          child: Icon(icon, color: color),
        ),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(subtitle),
      ),
    );
  }
}
