import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/live.dart';
import '../../core/theme.dart';
import '../../state/chat.dart';
import '../../state/providers.dart';
import 'kit.dart';

/// ChatGPT's left drawer: new conversation, the places, then the conversations by day, Sir at the bottom.
class JarvisDrawer extends ConsumerWidget {
  const JarvisDrawer({super.key});

  static const _channel = {'voice': 'Stimme', 'telegram': 'Telegram', 'phone': 'Telefon', 'scheduler': 'Zeitplan', 'desktop': 'Mac'};

  String _day(DateTime d) {
    final now = DateTime.now();
    final days = DateTime(now.year, now.month, now.day).difference(DateTime(d.year, d.month, d.day)).inDays;
    if (days <= 0) return 'Heute';
    if (days == 1) return 'Gestern';
    if (days < 7) return 'Letzte 7 Tage';
    return 'Älter';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final sessions = ref.watch(sessionsProvider);
    final link = ref.watch(linkProvider).valueOrNull ?? Link.connecting;
    final pending = ref.watch(liveProvider.select((l) => l.pendingApprovals));

    void go(String path) {
      Navigator.of(context).pop();
      context.push(path);
    }

    Widget item(IconData icon, String label, String path, {Widget? trailing}) => RowTap(
          onTap: () => go(path),
          semantics: label,
          child: Container(
            height: 48,
            padding: const EdgeInsets.symmetric(horizontal: J.s4),
            child: Row(children: [
              Icon(icon, size: 21, color: J.text2),
              const SizedBox(width: J.s4),
              Expanded(child: Text(label, style: J.body)),
              ?trailing,
            ]),
          ),
        );

    final rows = <Widget>[];
    final list = sessions.valueOrNull ?? const [];
    String? group;
    for (final s in list) {
      final at = DateTime.tryParse('${s['last_activity_at'] ?? s['created_at'] ?? ''}')?.toLocal() ?? DateTime.now();
      final g = _day(at);
      if (g != group) {
        group = g;
        rows.add(Padding(padding: const EdgeInsets.fromLTRB(J.s4, J.s5, J.s4, J.s2), child: Text(g, style: J.caps)));
      }
      final id = '${s['id']}';
      final title = '${s['title'] ?? ''}'.trim();
      final ch = _channel['${s['channel']}'];
      rows.add(RowTap(
        onTap: () {
          Navigator.of(context).pop();
          ref.read(chatProvider.notifier).open(id);
          context.push(Uri(path: '/chat', queryParameters: {'session': id}).toString());
        },
        child: Container(
          height: 44,
          padding: const EdgeInsets.symmetric(horizontal: J.s4),
          child: Row(children: [
            Expanded(child: Text(title.isEmpty ? 'Neues Gespräch' : title, maxLines: 1, overflow: TextOverflow.ellipsis, style: J.body.copyWith(fontSize: 15))),
            if (ch != null) Padding(padding: const EdgeInsets.only(left: J.s2), child: Text(ch, style: J.mono(12.5, color: J.text3))),
          ]),
        ),
      ));
    }

    final (dot, linkText) = switch (link) {
      Link.online => (J.green, 'Mac verbunden'),
      Link.connecting => (J.amber, 'Verbinde …'),
      Link.offline => (J.red, 'Mac nicht erreichbar'),
    };

    return Drawer(
      shape: const RoundedRectangleBorder(),
      child: SafeArea(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(J.s4, J.s3, J.s2, J.s2),
            child: Row(children: [
              Text('Jarvis', style: J.title),
              const Spacer(),
              IconButton(
                tooltip: 'Neues Gespräch',
                onPressed: () {
                  HapticFeedback.selectionClick();
                  ref.read(chatProvider.notifier).fresh();
                  go('/chat');
                },
                icon: const Icon(Icons.edit_square, size: 22, color: J.text),
              ),
            ]),
          ),
          Expanded(
            child: RefreshIndicator(
              color: J.text,
              backgroundColor: J.panel,
              onRefresh: () => ref.refresh(sessionsProvider.future),
              child: ListView(padding: EdgeInsets.zero, children: [
                item(Icons.home_outlined, 'Überblick', '/'),
                item(Icons.checklist_rounded, 'Aktivität', '/activity',
                    trailing: pending > 0
                        ? Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                            decoration: BoxDecoration(color: J.amber, borderRadius: BorderRadius.circular(10)),
                            child: Text('$pending', style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: J.void_)),
                          )
                        : null),
                item(Icons.call_outlined, 'Mit Jarvis telefonieren', '/call'),
                item(Icons.menu_book_outlined, 'Gedächtnis', '/memory'),
                item(Icons.track_changes_rounded, 'Kundensuche', '/sales'),
                item(Icons.movie_creation_outlined, 'Social Media', '/social'),
                item(Icons.send_outlined, 'UpTik', '/uptik'),
                item(Icons.settings_outlined, 'Einstellungen', '/settings'),
                if (sessions.isLoading && list.isEmpty)
                  const Padding(padding: EdgeInsets.all(J.s5), child: Center(child: StatusRing(WorkStatus.running, size: 22))),
                ...rows,
                const SizedBox(height: J.s5),
              ]),
            ),
          ),
          Container(
            padding: const EdgeInsets.fromLTRB(J.s4, J.s3, J.s4, J.s3),
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: J.line))),
            child: Row(children: [
              Container(
                width: 34,
                height: 34,
                alignment: Alignment.center,
                decoration: const BoxDecoration(color: Color(0xFF5B5BD6), shape: BoxShape.circle),
                child: const Text('S', style: TextStyle(fontWeight: FontWeight.w600, color: Colors.white)),
              ),
              const SizedBox(width: J.s3),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Sir', style: J.body.copyWith(height: 1.2)),
                  Row(children: [
                    Container(width: 7, height: 7, decoration: BoxDecoration(color: dot, shape: BoxShape.circle)),
                    const SizedBox(width: 6),
                    Text(linkText, style: J.mono(12.5, color: J.text3)),
                  ]),
                ]),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}
