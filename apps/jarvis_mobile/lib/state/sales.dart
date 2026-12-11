import 'dart:io';
import 'dart:math';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path_provider/path_provider.dart';

import '../core/api.dart';
import 'providers.dart';

/// Kundensuche (PJE-Sales-AI Lead-Tool in Jarvis): data of /api/sales and the pure helpers the screen uses. Same
/// endpoints as the Mac app. „Neu formulieren“ goes through the Core's approvals; approving and sending a draft stay
/// in the Lead-Tool itself on the Mac.

/// "ok" | "warn" | "bad" | "idle" | "info" – colour meaning as in the Lead-Tool (needs a human = amber).
String salesStageTone(Object? stage) => switch ('$stage') {
      'review' => 'warn',
      'error' => 'bad',
      'contact' => 'ok',
      'out' || 'null' => 'idle',
      _ => 'info',
    };

String salesScore(Object? score, [Object? priority]) {
  if (score == null) return '–';
  return priority == null ? '$score' : '$score · $priority';
}

/// The Lead-Tool's own interface, if the phone can reach it (a loopback address only works on the Mac itself).
String? salesLeadToolLink(Object? webUrl, [String path = '']) {
  final raw = webUrl is String ? webUrl.trim() : '';
  final u = Uri.tryParse(raw);
  if (raw.isEmpty || u == null || !u.hasScheme || u.host.isEmpty) return null;
  if (u.host == 'localhost' || u.host == '::1' || u.host.startsWith('127.')) return null;
  final base = raw.replaceFirst(RegExp(r'/+$'), '');
  return path.isEmpty ? base : '$base${path.startsWith('/') ? path : '/$path'}';
}

/// What the Core answered to an action, as one line for a snackbar.
String salesActionText(Object? result, String done) {
  final r = result is Map ? result : const {};
  return switch (r['status']) {
    'approval_required' => 'Freigabe nötig – unter Aktivität bestätigen',
    'duplicate' => 'Wurde bereits ausgeführt',
    'in_progress' => 'Läuft bereits',
    _ => done,
  };
}

final _rnd = Random.secure();

/// A fresh id per submission: a retried request does not run twice on the Core, a new submission does.
String salesRequestId() => 'req-${List.generate(16, (_) => _rnd.nextInt(16).toRadixString(16)).join()}';

/// Query of /api/sales/leads (empty filters are left out).
String salesLeadsPath({String? campaignId, String? status, int limit = 50}) {
  final q = <String, String>{'limit': '$limit', 'campaign_id': ?_blank(campaignId), 'status': ?_blank(status)};
  return Uri(path: '/api/sales/leads', queryParameters: q).toString();
}

String? _blank(String? v) => (v == null || v.isEmpty) ? null : v;

Map<String, dynamic> _map(Object? o) => (o as Map).cast<String, dynamic>();
List<Map<String, dynamic>> _list(Object? o) => ((o as List?) ?? const []).map(_map).toList();

final salesStatusProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  return _map(await ref.read(apiProvider).get('/api/sales/status'));
});

final salesAnalyticsProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  return _map(await ref.read(apiProvider).get('/api/sales/analytics'));
});

final salesStatusesProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return _list(await ref.read(apiProvider).get('/api/sales/statuses'));
});

final salesCampaignsProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return _list(await ref.read(apiProvider).get('/api/sales/campaigns'));
});

final salesReviewProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return _list(await ref.read(apiProvider).get('/api/sales/review'));
});

final salesOutboxProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  return _map(await ref.read(apiProvider).get('/api/sales/outbox'));
});

/// Leads for (campaign id, status); '' = no filter.
final salesLeadsProvider = FutureProvider.autoDispose.family<Map<String, dynamic>, (String, String)>((ref, f) async {
  return _map(await ref.read(apiProvider).get(salesLeadsPath(campaignId: f.$1, status: f.$2)));
});

final salesLeadProvider = FutureProvider.autoDispose.family<Map<String, dynamic>, String>((ref, id) async {
  return _map(await ref.read(apiProvider).get('/api/sales/leads/${Uri.encodeComponent(id)}'));
});

// ------------------------------------------------------------------ export (Excel, CSV, PDF)

/// The formats of the lead export, Excel first (Sir's CRM).
const salesExportFormats = <({String id, String label, String hint, String mime})>[
  (id: 'xlsx', label: 'Excel', hint: '.xlsx · Standard, als einfaches CRM', mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
  (id: 'csv', label: 'CSV', hint: '.csv · für deutsches Excel', mime: 'text/csv'),
  (id: 'pdf', label: 'PDF', hint: '.pdf · Übersicht im PJE-Design', mime: 'application/pdf'),
];

String salesExportMime(String format) =>
    salesExportFormats.firstWhere((f) => f.id == format, orElse: () => salesExportFormats.first).mime;

/// What one export covers: 'lead' (one lead file), 'campaign' (every lead of one campaign) or 'all' (every lead of
/// every campaign). [status] narrows campaign/all; [name] is the company or campaign, for the file name and title.
class SalesExportTarget {
  const SalesExportTarget.lead(String this.id, this.name)
      : scope = 'lead',
        status = null,
        statusLabel = null;
  const SalesExportTarget.campaign(String this.id, this.name, {this.status, this.statusLabel}) : scope = 'campaign';
  const SalesExportTarget.all({this.status, this.statusLabel})
      : scope = 'all',
        id = null,
        name = null;

  final String scope;
  final String? id;
  final String? name;
  final String? status;
  final String? statusLabel;

  SalesExportTarget withoutStatus() => switch (scope) {
        'campaign' => SalesExportTarget.campaign(id!, name),
        'all' => const SalesExportTarget.all(),
        _ => this,
      };

  /// Heading of the export sheet.
  String get title => switch (scope) {
        'lead' => name?.isNotEmpty == true ? name! : 'Lead',
        'campaign' => 'Kampagne ${name ?? ''}'.trim(),
        _ => 'Alle Leads',
      };

  /// One line under the heading: what exactly goes into the file.
  String get description => switch (scope) {
        'lead' => 'Lead-Akte mit allen Feldern, Bewertung, Belegen und Verlauf',
        'campaign' => statusLabel != null ? 'Alle Leads dieser Kampagne mit Status „$statusLabel“' : 'Alle Leads dieser Kampagne',
        _ => statusLabel != null ? 'Alle Leads aller Kampagnen mit Status „$statusLabel“' : 'Alle Leads aller Kampagnen',
      };
}

/// GET /api/sales/leads/export with scope, id and status (empty values left out).
String salesExportPath(String format, SalesExportTarget t) {
  final q = <String, String>{'format': format, 'scope': t.scope, 'id': ?_blank(t.id), 'status': ?_blank(t.status)};
  return Uri(path: '/api/sales/leads/export', queryParameters: q).toString();
}

/// ASCII file-name part, same rules as the Core (umlauts become ae/oe/ue/ss).
String salesFileSlug(String text, [String fallback = 'lead']) {
  var t = text.trim().toLowerCase();
  for (final (a, b) in const [('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss')]) {
    t = t.replaceAll(a, b);
  }
  t = t.replaceAll(RegExp(r'[^a-z0-9]+'), '-').replaceAll(RegExp(r'^-+|-+$'), '');
  if (t.length > 60) t = t.substring(0, 60).replaceAll(RegExp(r'-+$'), '');
  return t.isEmpty ? fallback : t;
}

/// The Core's name when it sends none we can read: `lead_<firma>_<datum>`, `leads_<kampagne>_<datum>`, `leads_alle_<datum>`.
String salesFallbackExportName(String format, SalesExportTarget t, DateTime now) {
  String two(int n) => n.toString().padLeft(2, '0');
  final day = '${now.year}-${two(now.month)}-${two(now.day)}';
  final status = t.statusLabel != null ? '_${salesFileSlug(t.statusLabel!)}' : '';
  return switch (t.scope) {
    'lead' => 'lead_${salesFileSlug(t.name ?? '')}_$day.$format',
    'campaign' => 'leads_${salesFileSlug(t.name ?? '', 'kampagne')}${status}_$day.$format',
    _ => 'leads_alle${status}_$day.$format',
  };
}

/// The file name of a Content-Disposition header (plain or RFC 5987), reduced to safe characters – never a path.
String? salesFilenameFromDisposition(String? header) {
  if (header == null || header.isEmpty) return null;
  String? name;
  final star = RegExp(r"filename\*\s*=\s*UTF-8''([^;]+)", caseSensitive: false).firstMatch(header);
  if (star != null) {
    try {
      name = Uri.decodeComponent(star.group(1)!.trim().replaceAll('+', '%20'));
    } catch (_) {}
  }
  name ??= RegExp(r'filename\s*=\s*"([^"]*)"', caseSensitive: false).firstMatch(header)?.group(1) ??
      RegExp(r'filename\s*=\s*([^;]+)', caseSensitive: false).firstMatch(header)?.group(1)?.trim();
  final base = name?.split(RegExp(r'[\\/]')).last.trim() ?? '';
  final safe = base.replaceAll(RegExp(r'[^A-Za-z0-9._-]'), '-').replaceAll(RegExp(r'^\.+'), '');
  return safe.isEmpty ? null : safe;
}

/// The Core answers 404 "… nichts zu exportieren" instead of sending an empty file.
bool salesIsEmptyExport(int status, String message) => status == 404 && message.toLowerCase().contains('nichts zu exportieren');

/// A finished export on the phone: the file in cache/exports, ready for the share sheet.
class SalesExportFile {
  const SalesExportFile(this.path, this.name, this.mime, this.count);
  final String path;
  final String name;
  final String mime;
  final int? count;
}

/// Downloads the export from the Core and keeps it in the app's cache (cache/exports – the only folder the share
/// sheet may read). Older exports are removed first: lead data does not pile up on the phone.
Future<SalesExportFile> downloadSalesExport(Api api, String format, SalesExportTarget t, {DateTime? now}) async {
  final res = await api.download(salesExportPath(format, t));
  final when = now ?? DateTime.now();
  final name = salesFilenameFromDisposition(res.headers['content-disposition']) ?? salesFallbackExportName(format, t, when);
  final dir = Directory('${(await getTemporaryDirectory()).path}/exports');
  await dir.create(recursive: true);
  await for (final old in dir.list()) {
    if (old is File && when.difference(await old.lastModified()) > const Duration(hours: 24)) {
      try {
        await old.delete();
      } catch (_) {}
    }
  }
  final file = File('${dir.path}/$name');
  await file.writeAsBytes(res.bytes, flush: true);
  return SalesExportFile(file.path, name, salesExportMime(format), int.tryParse(res.headers['x-lead-count'] ?? ''));
}
