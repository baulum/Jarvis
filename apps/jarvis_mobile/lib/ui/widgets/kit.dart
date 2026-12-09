import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/theme.dart';
import 'hud.dart';

/// State of one piece of work. Every state has its own shape, so it reads without colour too.
enum WorkStatus { running, queued, waiting, paused, ok, error, aborted }

WorkStatus workStatus(String? s) => switch (s) {
      'running' || 'retrying' || 'in_progress' => WorkStatus.running,
      'queued' => WorkStatus.queued,
      'waiting_approval' || 'waiting_for_user' || 'waiting_input' || 'pending' => WorkStatus.waiting,
      'paused' || 'waiting_external' => WorkStatus.paused,
      'completed' || 'ok' || 'executed' || 'done' => WorkStatus.ok,
      'cancelled' || 'aborted' || 'skipped' => WorkStatus.aborted,
      _ => WorkStatus.error,
    };

const workLabel = {
  WorkStatus.running: 'Läuft',
  WorkStatus.queued: 'Wartet',
  WorkStatus.waiting: 'Wartet auf Sie',
  WorkStatus.paused: 'Pausiert',
  WorkStatus.ok: 'Erledigt',
  WorkStatus.error: 'Fehler',
  WorkStatus.aborted: 'Abgebrochen',
};

/// Linear-style status symbol. Running spins, done pops in with a check.
class StatusRing extends StatefulWidget {
  const StatusRing(this.status, {super.key, this.progress, this.size = 20});
  final WorkStatus status;
  final double? progress;
  final double size;
  @override
  State<StatusRing> createState() => _StatusRingState();
}

class _StatusRingState extends State<StatusRing> with TickerProviderStateMixin {
  late final AnimationController _spin = AnimationController(vsync: this, duration: const Duration(milliseconds: 1600));
  late final AnimationController _pop = AnimationController(vsync: this, duration: const Duration(milliseconds: 420), value: 1);

  @override
  void didUpdateWidget(StatusRing old) {
    super.didUpdateWidget(old);
    if (old.status != widget.status && (widget.status == WorkStatus.ok || widget.status == WorkStatus.error)) {
      _pop.forward(from: 0);
    }
  }

  @override
  void dispose() {
    _spin.dispose();
    _pop.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final still = MediaQuery.of(context).disableAnimations;
    if (widget.status == WorkStatus.running && !still) {
      if (!_spin.isAnimating) _spin.repeat();
    } else if (_spin.isAnimating) {
      _spin.stop();
    }
    return Semantics(
      label: workLabel[widget.status],
      child: SizedBox.square(
        dimension: widget.size,
        child: AnimatedBuilder(
          animation: Listenable.merge([_spin, _pop]),
          builder: (_, _) => CustomPaint(
            painter: _RingPainter(widget.status, widget.progress, _spin.value, Curves.elasticOut.transform(_pop.value.clamp(0, 1))),
          ),
        ),
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  _RingPainter(this.status, this.progress, this.turn, this.pop);
  final WorkStatus status;
  final double? progress;
  final double turn;
  final double pop;

  @override
  void paint(Canvas c, Size s) {
    final o = Offset(s.width / 2, s.height / 2);
    final r = s.width / 2 - 2;
    Paint stroke(Color col, [double w = 2]) => Paint()
      ..color = col
      ..style = PaintingStyle.stroke
      ..strokeWidth = w
      ..strokeCap = StrokeCap.round;
    switch (status) {
      case WorkStatus.running:
        c.drawCircle(o, r, stroke(const Color(0xFF444444)));
        final rect = Rect.fromCircle(center: o, radius: r);
        if (progress != null) {
          c.drawArc(rect, -math.pi / 2, 2 * math.pi * progress!.clamp(0.06, 1), false, stroke(J.blue));
        } else {
          c.drawArc(rect, turn * 2 * math.pi - math.pi / 2, 2 * math.pi * 0.32, false, stroke(J.blue));
        }
      case WorkStatus.queued:
        for (var i = 0; i < 12; i++) {
          final a = i * math.pi / 6;
          c.drawArc(Rect.fromCircle(center: o, radius: r), a, math.pi / 12, false, stroke(const Color(0xFF7A7A7A), 1.75));
        }
      case WorkStatus.waiting:
        c.drawCircle(o, r, stroke(J.amber));
        c.drawCircle(o, r * 0.38, Paint()..color = J.amber);
      case WorkStatus.paused:
        c.drawCircle(o, r, stroke(J.amber));
        final p = Paint()..color = J.amber;
        c.drawRRect(RRect.fromRectAndRadius(Rect.fromCenter(center: o.translate(-2, 0), width: 2, height: r), const Radius.circular(1)), p);
        c.drawRRect(RRect.fromRectAndRadius(Rect.fromCenter(center: o.translate(2, 0), width: 2, height: r), const Radius.circular(1)), p);
      case WorkStatus.ok:
      case WorkStatus.error:
        c.save();
        c.translate(o.dx, o.dy);
        c.scale(pop);
        c.translate(-o.dx, -o.dy);
        c.drawCircle(o, s.width / 2 - 1, Paint()..color = status == WorkStatus.ok ? J.green : J.red);
        final mark = stroke(const Color(0xFF141414), 1.9);
        if (status == WorkStatus.ok) {
          final path = Path()
            ..moveTo(o.dx - r * 0.45, o.dy + 0.2)
            ..relativeLineTo(r * 0.3, r * 0.3)
            ..relativeLineTo(r * 0.6, -r * 0.62);
          c.drawPath(path, mark);
        } else {
          final d = r * 0.36;
          c.drawLine(o.translate(-d, -d), o.translate(d, d), mark);
          c.drawLine(o.translate(d, -d), o.translate(-d, d), mark);
        }
        c.restore();
      case WorkStatus.aborted:
        final p = stroke(const Color(0xFF7A7A7A), 1.75);
        c.drawCircle(o, r, p);
        c.drawLine(o.translate(-r * 0.5, r * 0.5), o.translate(r * 0.5, -r * 0.5), p);
    }
  }

  @override
  bool shouldRepaint(covariant _RingPainter old) =>
      old.status != status || old.progress != progress || old.turn != turn || old.pop != pop;
}

/// "Working on it": a light sweeps through the text (ChatGPT's thinking shimmer). Still text when motion is reduced.
class ShimmerText extends StatefulWidget {
  const ShimmerText(this.text, {super.key, this.style, this.maxLines = 1});
  final String text;
  final TextStyle? style;
  final int maxLines;
  @override
  State<ShimmerText> createState() => _ShimmerTextState();
}

class _ShimmerTextState extends State<ShimmerText> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 2200))..repeat();
  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final style = (widget.style ?? J.bodyDim).copyWith(color: J.text2);
    final text = Text(widget.text, style: style, maxLines: widget.maxLines, overflow: TextOverflow.ellipsis);
    if (MediaQuery.of(context).disableAnimations) return text;
    return AnimatedBuilder(
      animation: _c,
      builder: (_, child) => ShaderMask(
        blendMode: BlendMode.srcIn,
        shaderCallback: (rect) {
          final x = -1.0 + _c.value * 3; // sweep from left of the text to right of it
          return LinearGradient(
            colors: const [J.text2, Colors.white, J.text2],
            stops: [(x - 0.25).clamp(0, 1), x.clamp(0, 1), (x + 0.25).clamp(0, 1)],
          ).createShader(rect);
        },
        child: child,
      ),
      child: text,
    );
  }
}

/// Amber dot with a ring that keeps expanding: something waits for Sir.
class WaitDot extends StatefulWidget {
  const WaitDot({super.key, this.size = 9});
  final double size;
  @override
  State<WaitDot> createState() => _WaitDotState();
}

class _WaitDotState extends State<WaitDot> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1600))..repeat();
  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final dot = Container(width: widget.size, height: widget.size, decoration: const BoxDecoration(color: J.amber, shape: BoxShape.circle));
    if (MediaQuery.of(context).disableAnimations) return dot;
    return SizedBox.square(
      dimension: widget.size * 3,
      child: AnimatedBuilder(
        animation: _c,
        builder: (_, _) {
          final t = J.expo.transform(_c.value);
          return Stack(alignment: Alignment.center, children: [
            Container(
              width: widget.size * (1 + t * 2),
              height: widget.size * (1 + t * 2),
              decoration: BoxDecoration(shape: BoxShape.circle, color: J.amber.withValues(alpha: 0.45 * (1 - t))),
            ),
            dot,
          ]);
        },
      ),
    );
  }
}

/// Pill button: primary is ChatGPT's white pill with dark text, ghost is an outlined pill.
class PillButton extends StatelessWidget {
  const PillButton(this.text, {super.key, this.onTap, this.primary = true, this.icon, this.busy = false, this.expand = false, this.danger = false});
  final String text;
  final VoidCallback? onTap;
  final bool primary;
  final IconData? icon;
  final bool busy;
  final bool expand;
  final bool danger;
  @override
  Widget build(BuildContext context) {
    final fg = primary ? J.void_ : (danger ? J.red : J.text);
    final child = Container(
      height: 46,
      padding: const EdgeInsets.symmetric(horizontal: J.s5),
      decoration: BoxDecoration(
        color: primary ? (danger ? J.red : J.ice) : Colors.transparent,
        borderRadius: BorderRadius.circular(J.radiusPill),
        border: primary ? null : Border.all(color: danger ? J.red.withValues(alpha: 0.5) : J.lineBright),
      ),
      child: Row(mainAxisSize: expand ? MainAxisSize.max : MainAxisSize.min, mainAxisAlignment: MainAxisAlignment.center, children: [
        if (busy)
          SizedBox.square(dimension: 16, child: CircularProgressIndicator(strokeWidth: 2, color: fg))
        else if (icon != null)
          Icon(icon, size: 18, color: fg),
        if (busy || icon != null) const SizedBox(width: J.s2),
        Flexible(child: Text(text, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: fg))),
      ]),
    );
    return Pressable(onTap: busy ? null : onTap, semantics: text, child: child);
  }
}

/// Tap target in the shape of a list row (≥ 56 dp), with a light highlight on press.
class RowTap extends StatelessWidget {
  const RowTap({super.key, required this.child, this.onTap, this.semantics});
  final Widget child;
  final VoidCallback? onTap;
  final String? semantics;
  @override
  Widget build(BuildContext context) => Semantics(
        button: onTap != null,
        label: semantics,
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            onTap: onTap == null
                ? null
                : () {
                    HapticFeedback.selectionClick();
                    onTap!();
                  },
            highlightColor: J.raised,
            splashColor: Colors.white10,
            child: child,
          ),
        ),
      );
}
