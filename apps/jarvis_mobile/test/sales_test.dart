import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis_mobile/main.dart' show routeForLink;
import 'package:jarvis_mobile/state/sales.dart';

void main() {
  test('lead-tool link only when the phone can reach it', () {
    expect(salesLeadToolLink('http://127.0.0.1:3100', '/outbox'), isNull);
    expect(salesLeadToolLink('http://localhost:3100'), isNull);
    expect(salesLeadToolLink(null), isNull);
    expect(salesLeadToolLink('kein url'), isNull);
    expect(salesLeadToolLink('https://leads.pje.example/', '/review?lead=x'), 'https://leads.pje.example/review?lead=x');
    expect(salesLeadToolLink('https://leads.pje.example', 'outbox'), 'https://leads.pje.example/outbox');
  });

  test('leads query leaves empty filters out', () {
    expect(salesLeadsPath(), '/api/sales/leads?limit=50');
    expect(salesLeadsPath(campaignId: 'c1', status: 'AWAITING_APPROVAL', limit: 20),
        '/api/sales/leads?limit=20&campaign_id=c1&status=AWAITING_APPROVAL');
    expect(salesLeadsPath(campaignId: '', status: ''), '/api/sales/leads?limit=50');
  });

  test('action answers: an approval is never reported as done', () {
    expect(salesActionText({'status': 'approval_required'}, 'Erledigt'), 'Freigabe nötig – unter Aktivität bestätigen');
    expect(salesActionText({'status': 'ok'}, 'Erledigt'), 'Erledigt');
    expect(salesActionText({'status': 'duplicate'}, 'Erledigt'), 'Wurde bereits ausgeführt');
  });

  test('tones, scores and request ids', () {
    expect(salesStageTone('review'), 'warn');
    expect(salesStageTone('error'), 'bad');
    expect(salesStageTone(null), 'idle');
    expect(salesScore(null), '–');
    expect(salesScore(78, 'A'), '78 · A');
    final id = salesRequestId();
    expect(RegExp(r'^[A-Za-z0-9_-]{8,64}$').hasMatch(id), isTrue);
    expect(salesRequestId(), isNot(id));
  });

  test('notification deep link opens the Kundensuche', () {
    expect(routeForLink('jarvis://sales'), '/sales');
  });

  test('export path: scope, id and status, empty values left out', () {
    expect(salesExportPath('xlsx', const SalesExportTarget.all()), '/api/sales/leads/export?format=xlsx&scope=all');
    expect(salesExportPath('pdf', const SalesExportTarget.all(status: 'DISCOVERED', statusLabel: 'Gefunden')),
        '/api/sales/leads/export?format=pdf&scope=all&status=DISCOVERED');
    expect(salesExportPath('csv', const SalesExportTarget.campaign('c1', 'Elektriker München')),
        '/api/sales/leads/export?format=csv&scope=campaign&id=c1');
    expect(salesExportPath('pdf', const SalesExportTarget.lead('l1', 'Elektro Huber')),
        '/api/sales/leads/export?format=pdf&scope=lead&id=l1');
  });

  test('export target: switching the status filter off keeps the scope', () {
    const t = SalesExportTarget.campaign('c1', 'Elektriker', status: 'DISCOVERED', statusLabel: 'Gefunden');
    expect(t.description, 'Alle Leads dieser Kampagne mit Status „Gefunden“');
    final off = t.withoutStatus();
    expect(off.scope, 'campaign');
    expect(off.id, 'c1');
    expect(off.status, isNull);
    expect(const SalesExportTarget.all().title, 'Alle Leads');
    expect(const SalesExportTarget.lead('l1', 'Müller').title, 'Müller');
  });

  test('export file names: from the Core header, safe, or built like the Core does', () {
    expect(salesFilenameFromDisposition('attachment; filename="leads_alle_2026-12-11.xlsx"'), 'leads_alle_2026-12-11.xlsx');
    expect(salesFilenameFromDisposition("attachment; filename*=UTF-8''lead_m%C3%BCller.csv"), 'lead_m-ller.csv');
    expect(salesFilenameFromDisposition('attachment; filename="../../etc/passwd"'), 'passwd'); // never a path
    expect(salesFilenameFromDisposition('attachment; filename="..hidden"'), 'hidden');
    expect(salesFilenameFromDisposition(null), isNull);
    final now = DateTime(2026, 12, 11);
    expect(salesFallbackExportName('xlsx', const SalesExportTarget.all(), now), 'leads_alle_2026-12-11.xlsx');
    expect(salesFallbackExportName('pdf', const SalesExportTarget.lead('l1', 'Strauß Elektro'), now),
        'lead_strauss-elektro_2026-12-11.pdf');
    expect(salesFallbackExportName('csv', const SalesExportTarget.campaign('c1', 'Elektriker München'), now),
        'leads_elektriker-muenchen_2026-12-11.csv');
    expect(salesFallbackExportName('xlsx', const SalesExportTarget.all(status: 'X', statusLabel: 'Wartet auf Freigabe'), now),
        'leads_alle_wartet-auf-freigabe_2026-12-11.xlsx');
    expect(salesFileSlug('Müller & Söhne GmbH'), 'mueller-soehne-gmbh');
    expect(salesFileSlug('   '), 'lead');
  });

  test('export: Excel is the default format, an empty export is recognised', () {
    expect(salesExportFormats.first.id, 'xlsx');
    expect(salesExportMime('pdf'), 'application/pdf');
    expect(salesExportMime('csv'), 'text/csv');
    expect(salesIsEmptyExport(404, 'Keine Leads dieser Kampagne – es gibt nichts zu exportieren.'), isTrue);
    expect(salesIsEmptyExport(404, 'Lead nicht gefunden.'), isFalse);
    expect(salesIsEmptyExport(0, 'nichts zu exportieren'), isFalse);
  });
}
