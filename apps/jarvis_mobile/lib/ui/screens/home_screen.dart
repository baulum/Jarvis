import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/attachments.dart';
import '../../core/live.dart';
import '../../core/theme.dart';
import '../../state/activity.dart';
import '../../state/app_update.dart';
import '../../state/chat.dart';
import '../../state/live_model.dart';
import '../../state/providers.dart';
import '../widgets/composer.dart';
import '../widgets/hud.dart';
import '../widgets/jarvis_drawer.dart';
import '../widgets/kit.dart';
import '../widgets/model_picker.dart';

/// Start: ChatGPT's empty page turned into a situation report. The question, what waits for Sir,
/// what runs now and what got done today; the composer stays at the bottom. Navigation lives in the drawer.
class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});
  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _Work {
  _Work({required this.title, required this.status, required this.detail, required this.started, this.finished, this.progress, required this.open});
  final String title;
  final WorkStatus status;
  final String detail;
  final DateTime started;
  final DateTime? finished;
  final double? progress;
  final VoidCallback open;
}

class _HomeScreenState extends ConsumerState<HomeScreen> {
  final _scaffold = GlobalKey<ScaffoldState>();
  LevelOf? _level;

  @override
  void dispose() {
    _level?.dispose();
    super.dispose();
  }

  void _send(String text, [List<Attachment> files = const []]) {
    final chat = ref.read(chatProvider.notifier);
    chat.fresh();
    chat.send(text, files: files);
    context.push('/chat');
  }

  static String _plain(String s) => s
      .replaceAll(RegExp(r'```[\s\S]*?```'), ' ')
      .replaceAll(RegExp(r'^\s{0,3}(#{1,6}|[-*+]|\d+\.)\s+', multiLine: true), '')
      .replaceAll(RegExp(r'(\*\*|__|\*|`)'), '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();

  List<_Work> _work(ActivityData data, BuildContext context) {
    DateTime at(dynamic v) => DateTime.tryParse('${v ?? ''}')?.toLocal() ?? DateTime.now();
    final out = <_Work>[];
    for (final j in data.jobs) {
      final st = workStatus('${j['status']}');
      final result = (j['result'] as Map?)?.cast<String, dynamic>() ?? const {};
      final detail = switch (st) {
        WorkStatus.running => 'Claude Code arbeitet',
        WorkStatus.queued => 'Wartet auf einen freien Platz',
        WorkStatus.error => '${result['error'] ?? 'Fehlgeschlagen'}',
        _ => '${result['summary'] ?? 'Fertig'}',
      };
      final id = '${j['id']}';
      out.add(_Work(
        title: '${j['title'] ?? 'Coding-Job'}',
        status: st,
        detail: _plain(detail),
        started: at(j['created_at']),
        finished: j['finished_at'] == null ? null : at(j['finished_at']),
        open: () => context.push('/job/$id'),
      ));
    }
    for (final t in data.tasks) {
      final raw = '${t['status']}';
      final st = workStatus(raw);
      final steps = (t['steps'] as List?) ?? const [];
      final agent = (t['agent'] as Map?)?.cast<String, dynamic>();
      final total = (agent?['plan_total'] as num?)?.toInt() ?? steps.length;
      final done = (agent?['plan_done'] as num?)?.toInt() ??
          steps.where((s) => s is Map && (s['status'] == 'completed' || s['status'] == 'skipped')).length;
      final detail = raw == 'waiting_input'
          ? '${t['question'] ?? 'Braucht eine Angabe von Ihnen'}'
          : raw == 'waiting_approval'
              ? 'Wartet auf Ihre Freigabe'
              : st == WorkStatus.error
                  ? '${t['error'] ?? 'Fehlgeschlagen'}'
                  : '${agent?['activity'] ?? (total > 0 ? 'Schritt ${(done + 1).clamp(1, total)} von $total' : '')}';
      final id = '${t['id']}';
      final finished = st == WorkStatus.ok || st == WorkStatus.error || st == WorkStatus.aborted;
      out.add(_Work(
        title: '${t['title'] ?? 'Aufgabe'}',
        status: st,
        detail: _plain(detail),
        started: at(t['created_at']),
        finished: finished ? at(t['updated_at']) : null,
        progress: total > 0 ? done / total : null,
        open: () => context.push(Uri(path: '/activity', queryParameters: {'task': id}).toString()),
      ));
    }
    return out;
  }

  @override
  Widget build(BuildContext context) {
    final mode = ref.watch(modeProvider);
    final live = ref.watch(liveProvider);
    final link = ref.watch(linkProvider).valueOrNull ?? Link.connecting;
    final activity = ref.watch(activityProvider);
    _level ??= LevelOf(ref.read(levelsProvider), mic: true, boost: 1.4);

    final data = activity.valueOrNull;
    final work = data == null ? <_Work>[] : _work(data, context);
    final today = DateTime.now();
    bool isToday(DateTime? d) => d != null && d.year == today.year && d.month == today.month && d.day == today.day;
    final running = work.where((w) => w.status == WorkStatus.running || w.status == WorkStatus.queued).toList()
      ..sort((a, b) => b.started.compareTo(a.started));
    final waitingWork = work.where((w) => w.status == WorkStatus.waiting || w.status == WorkStatus.paused).toList();
    final done = work.where((w) => (w.status == WorkStatus.ok || w.status == WorkStatus.error) && isToday(w.finished)).toList()
      ..sort((a, b) => b.finished!.compareTo(a.finished!));
    final approvals = data?.approvals.where((a) => (a['status'] ?? 'pending') == 'pending').toList() ?? const [];
    final busy = mode != Mode.idle && mode != Mode.offline;

    return Scaffold(
      key: _scaffold,
      backgroundColor: J.void_,
      resizeToAvoidBottomInset: true,
      drawer: const JarvisDrawer(),
      drawerEdgeDragWidth: 32,
      body: SafeArea(
        child: Column(children: [
          SizedBox(
            height: 56,
            child: Row(children: [
              IconButton(
                tooltip: 'Menü',
                onPressed: () {
                  HapticFeedback.selectionClick();
                  _scaffold.currentState?.openDrawer();
                },
                icon: Badge(
                  isLabelVisible: live.pendingApprovals > 0,
                  backgroundColor: J.amber,
                  smallSize: 9,
                  child: const Icon(Icons.menu_rounded, color: J.text, size: 24),
                ),
              ),
              const Expanded(child: Align(alignment: Alignment.centerLeft, child: ModelChip())),
              IconButton(
                tooltip: 'Neues Gespräch',
                onPressed: () {
                  ref.read(chatProvider.notifier).fresh();
                  context.push('/chat');
                },
                icon: const Icon(Icons.edit_square, color: J.text, size: 22),
              ),
            ]),
          ),
          const _UpdateBanner(),
          Expanded(
            child: RefreshIndicator(
              color: J.text,
              backgroundColor: J.panel,
              onRefresh: () => ref.read(activityProvider.notifier).reload(),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(J.s4, J.s5, J.s4, J.s5),
                children: [
                  _FadeUp(
                    child: Text('Was soll ich tun, Sir?', style: J.display),
                  ),
                  const SizedBox(height: J.s2),
                  _FadeUp(
                    delay: 60,
                    child: _Readiness(link: link, mode: mode, level: _level!),
                  ),
                  _Section(
                    title: 'Wartet auf Sie',
                    count: approvals.length + waitingWork.length,
                    delay: 120,
                    empty: 'Nichts wartet auf Sie.',
                    children: [
                      for (final a in approvals) _ApprovalRow(a),
                      for (final w in waitingWork) _WorkRow(w),
                    ],
                  ),
                  _Section(
                    title: 'Läuft gerade',
                    count: running.length + (busy ? 1 : 0),
                    delay: 180,
                    loading: activity.isLoading && data == null,
                    empty: mode == Mode.offline ? 'Der Mac schläft oder ist offline. Ich melde mich, sobald ich wieder da bin.' : 'Gerade läuft nichts.',
                    children: [
                      if (busy)
                        _Row(
                          onTap: () => context.push('/chat'),
                          leading: const StatusRing(WorkStatus.running),
                          title: 'Jarvis',
                          detail: ShimmerText(live.lines.isEmpty ? modeLabel[mode]! : live.lines.first.text, style: J.bodyDim.copyWith(fontSize: 14)),
                        ),
                      for (final w in running) _WorkRow(w),
                    ],
                  ),
                  if (done.isNotEmpty)
                    _Section(
                      title: 'Heute erledigt',
                      count: done.length,
                      delay: 240,
                      children: [for (final w in done.take(5)) _WorkRow(w)],
                    ),
                  if (activity.hasError && data == null)
                    Padding(
                      padding: const EdgeInsets.only(top: J.s4),
                      child: Text('Aufträge nicht geladen. Zum Aktualisieren nach unten ziehen.', style: J.bodyDim),
                    ),
                ],
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(J.s3, J.s1, J.s3, J.s3),
            child: Composer(onSend: _send, onSendFiles: _send),
          ),
        ]),
      ),
    );
  }
}

class _FadeUp extends StatelessWidget {
  const _FadeUp({required this.child, this.delay = 0});
  final Widget child;
  final int delay;
  @override
  Widget build(BuildContext context) {
    if (MediaQuery.of(context).disableAnimations) return child;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: Duration(milliseconds: 600 + delay),
      curve: Interval(delay / (600 + delay), 1, curve: J.expo),
      builder: (_, t, c) => Opacity(opacity: t, child: Transform.translate(offset: Offset(0, (1 - t) * 14), child: c)),
      child: child,
    );
  }
}

class _Readiness extends StatelessWidget {
  const _Readiness({required this.link, required this.mode, required this.level});
  final Link link;
  final Mode mode;
  final LevelOf level;
  @override
  Widget build(BuildContext context) {
    final (text, live) = switch (link) {
      Link.offline => ('Mac nicht erreichbar', false),
      Link.connecting => ('Verbinde mit dem Mac …', false),
      Link.online => (mode == Mode.idle ? 'Bereit · „Hey Jarvis“ oder unten schreiben' : modeLabel[mode]!, true),
    };
    return Row(children: [
      ValueListenableBuilder<double>(
        valueListenable: level,
        builder: (_, v, _) => Row(mainAxisSize: MainAxisSize.min, children: [
          for (final f in const [0.7, 1.0, 0.55])
            AnimatedContainer(
              duration: const Duration(milliseconds: 90),
              width: 3,
              height: 4 + (live ? v * 12 * f : 0),
              margin: const EdgeInsets.only(right: 2),
              decoration: BoxDecoration(color: live ? J.green : J.text3, borderRadius: BorderRadius.circular(2)),
            ),
        ]),
      ),
      const SizedBox(width: J.s2),
      Expanded(child: Text(text, style: J.label.copyWith(fontSize: 13.5, color: J.text3))),
    ]);
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.title, required this.count, required this.children, this.empty, this.delay = 0, this.loading = false});
  final String title;
  final int count;
  final List<Widget> children;
  final String? empty;
  final int delay;
  final bool loading;
  @override
  Widget build(BuildContext context) {
    final rows = <Widget>[];
    for (var i = 0; i < children.length; i++) {
      if (i > 0) rows.add(const Divider(height: 1, thickness: 1, color: J.line, indent: J.s4 + 32));
      rows.add(children[i]);
    }
    return _FadeUp(
      delay: delay,
      child: Padding(
        padding: const EdgeInsets.only(top: J.s6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(
            padding: const EdgeInsets.only(left: J.s1, bottom: J.s2),
            child: Row(children: [
              Text(title, style: J.body.copyWith(fontWeight: FontWeight.w600, fontSize: 15)),
              const SizedBox(width: J.s2),
              AnimatedSwitcher(
                duration: J.base,
                transitionBuilder: (c, a) => FadeTransition(opacity: a, child: SlideTransition(position: Tween(begin: const Offset(0, -0.4), end: Offset.zero).animate(a), child: c)),
                child: Text('$count', key: ValueKey(count), style: J.mono(14, color: J.text3)),
              ),
            ]),
          ),
          Container(
            decoration: BoxDecoration(color: J.abyss, borderRadius: BorderRadius.circular(J.radiusLg), border: Border.all(color: J.line)),
            clipBehavior: Clip.antiAlias,
            child: AnimatedSize(
              duration: J.slow,
              curve: J.expo,
              alignment: Alignment.topCenter,
              child: Column(children: [
                if (loading)
                  const Padding(padding: EdgeInsets.all(J.s5), child: Center(child: StatusRing(WorkStatus.running, size: 22)))
                else if (rows.isEmpty && empty != null)
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(J.s4),
                    child: Text(empty!, style: J.bodyDim.copyWith(fontSize: 14, color: J.text3)),
                  )
                else
                  ...rows,
              ]),
            ),
          ),
        ]),
      ),
    );
  }
}

class _Row extends StatelessWidget {
  const _Row({required this.leading, required this.title, required this.detail, this.trailing, this.onTap, this.tint});
  final Widget leading;
  final String title;
  final Widget detail;
  final Widget? trailing;
  final VoidCallback? onTap;
  final Color? tint;
  @override
  Widget build(BuildContext context) => RowTap(
        onTap: onTap,
        semantics: title,
        child: Container(
          color: tint,
          constraints: const BoxConstraints(minHeight: 64),
          padding: const EdgeInsets.symmetric(horizontal: J.s4, vertical: J.s3),
          child: Row(children: [
            SizedBox(width: 24, child: Center(child: leading)),
            const SizedBox(width: J.s3),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: J.body.copyWith(fontSize: 15, fontWeight: FontWeight.w600)),
                const SizedBox(height: 2),
                detail,
              ]),
            ),
            if (trailing != null) ...[const SizedBox(width: J.s3), trailing!],
          ]),
        ),
      );
}

class _ApprovalRow extends StatelessWidget {
  const _ApprovalRow(this.a);
  final Map<String, dynamic> a;
  @override
  Widget build(BuildContext context) {
    final id = '${a['id']}';
    final risk = '${a['risk'] ?? ''}';
    final riskText = const {'read': 'Lesen', 'low': 'Gering', 'medium': 'Mittel', 'high': 'Hoch', 'critical': 'Kritisch'}[risk] ?? risk;
    void open() => context.push(Uri(path: '/activity', queryParameters: {'approval': id}).toString());
    return _Row(
      tint: J.amber.withValues(alpha: 0.05),
      onTap: open,
      leading: const WaitDot(),
      title: '${a['summary'] ?? a['tool'] ?? 'Freigabe'}',
      detail: Text('Risiko $riskText · ${a['tool'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis, style: J.bodyDim.copyWith(fontSize: 14)),
      trailing: PillButton('Prüfen', onTap: open),
    );
  }
}

class _WorkRow extends StatelessWidget {
  const _WorkRow(this.w);
  final _Work w;
  @override
  Widget build(BuildContext context) {
    final running = w.status == WorkStatus.running;
    final style = J.bodyDim.copyWith(fontSize: 14, color: w.status == WorkStatus.error ? J.red : J.text2);
    return _Row(
      onTap: w.open,
      leading: StatusRing(w.status, progress: w.progress),
      title: w.title,
      detail: running ? ShimmerText(w.detail, style: style) : Text(w.detail, maxLines: 1, overflow: TextOverflow.ellipsis, style: style),
      trailing: w.finished != null ? Text(clock(w.finished!), style: J.mono(13, color: J.text3)) : w.status == WorkStatus.queued ? null : _Elapsed(w.started),
    );
  }
}

/// Running time that counts up every second while the row is on screen.
class _Elapsed extends StatefulWidget {
  const _Elapsed(this.from);
  final DateTime from;
  @override
  State<_Elapsed> createState() => _ElapsedState();
}

class _ElapsedState extends State<_Elapsed> {
  late final Timer _t = Timer.periodic(const Duration(seconds: 1), (_) => mounted ? setState(() {}) : null);
  @override
  void dispose() {
    _t.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = DateTime.now().difference(widget.from).inSeconds.clamp(0, 1 << 31);
    final text = s < 60 ? '$s s' : s < 3600 ? '${s ~/ 60} min' : '${s ~/ 3600} h ${(s % 3600) ~/ 60} min';
    return Text(text, style: J.mono(13, color: J.text3));
  }
}

/// A downloaded app update that needs Sir once (confirm / allow); everything else happens without a word.
class _UpdateBanner extends ConsumerWidget {
  const _UpdateBanner();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final u = ref.watch(appUpdateProvider);
    if (u == null || !u.worthABanner) return const SizedBox.shrink();
    return Pressable(
      onTap: () => context.push('/settings'),
      semantics: u.headline,
      child: Container(
        margin: const EdgeInsets.fromLTRB(J.s4, J.s1, J.s4, J.s1),
        padding: const EdgeInsets.symmetric(horizontal: J.s4, vertical: J.s3),
        decoration: BoxDecoration(color: J.panel, borderRadius: BorderRadius.circular(J.radius), border: Border.all(color: J.line)),
        child: Row(children: [
          const Icon(Icons.system_update_rounded, size: 20, color: J.blue),
          const SizedBox(width: J.s3),
          Expanded(child: Text(u.headline, style: J.body.copyWith(fontSize: 14.5))),
          const Icon(Icons.chevron_right_rounded, color: J.text3),
        ]),
      ),
    );
  }
}
