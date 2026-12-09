import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/theme.dart';
import '../../state/live_model.dart';

/// Jarvis' presence as a row of voice bars instead of an orb. Every bar follows the real level when one is given:
/// idle breathes low, listening and calls follow the voice, thinking sends a wave across, ringing pulses,
/// offline lies flat. Drawn per frame on a canvas; no rebuilds.
class VoicePresence extends StatefulWidget {
  const VoicePresence({super.key, required this.mode, this.level, this.warn = false, this.ringing = false, this.size = 320, this.bars = 28});
  final Mode mode;
  final ValueListenable<double>? level;
  final bool warn;
  final bool ringing;
  final double size;
  final int bars;

  @override
  State<VoicePresence> createState() => _VoicePresenceState();
}

class _VoicePresenceState extends State<VoicePresence> with SingleTickerProviderStateMixin {
  late final AnimationController _clock = AnimationController(vsync: this, duration: const Duration(seconds: 60))..repeat();
  late List<double> _values = List.filled(widget.bars, 0.05);

  @override
  void didUpdateWidget(VoicePresence old) {
    super.didUpdateWidget(old);
    if (old.bars != widget.bars) _values = List.filled(widget.bars, 0.05);
  }

  @override
  void dispose() {
    _clock.dispose();
    super.dispose();
  }

  void _step(double t, bool still) {
    final m = widget.mode;
    final lv = widget.level?.value ?? 0;
    final n = _values.length;
    for (var i = 0; i < n; i++) {
      final x = n == 1 ? 0.5 : i / (n - 1);
      final centre = 1 - (x - 0.5).abs() * 1.4;
      double target;
      if (m == Mode.offline) {
        target = 0.04;
      } else if (widget.ringing) {
        target = 0.1 + 0.55 * math.max(0, math.sin(t * 7 - (x - 0.5).abs() * 8)) * centre;
      } else if (m == Mode.thinking || m == Mode.retrieving || m == Mode.tools) {
        target = 0.1 + 0.35 * math.max(0, math.sin(x * 9 - t * 5)) * centre;
      } else if (m == Mode.listening || m == Mode.speaking || m == Mode.calling) {
        target = 0.08 + lv.clamp(0, 1) * centre * (0.55 + 0.45 * math.sin(i * 1.7 + t * 9));
      } else {
        target = 0.07 + 0.05 * math.sin(t * 1.6 + x * 3) * centre;
      }
      _values[i] = still ? target : _values[i] + (target - _values[i]) * 0.22;
    }
  }

  @override
  Widget build(BuildContext context) {
    final still = MediaQuery.of(context).disableAnimations;
    final color = widget.warn ? J.amber : (widget.mode == Mode.offline ? const Color(0xFF5A5A5A) : J.text);
    return Semantics(
      label: modeLabel[widget.mode],
      child: SizedBox(
        width: widget.size,
        height: widget.size * 0.55,
        child: RepaintBoundary(
          child: AnimatedBuilder(
            animation: _clock,
            builder: (_, _) {
              _step(_clock.value * 60, still);
              return CustomPaint(painter: _BarsPainter(List.of(_values), color));
            },
          ),
        ),
      ),
    );
  }
}

class _BarsPainter extends CustomPainter {
  _BarsPainter(this.values, this.color);
  final List<double> values;
  final Color color;
  @override
  void paint(Canvas c, Size s) {
    final n = values.length;
    final gap = s.width / n;
    final bw = math.max(3.0, gap * 0.5);
    for (var i = 0; i < n; i++) {
      final v = values[i];
      final h = math.max(bw, v * s.height * 0.95);
      final x = i * gap + (gap - bw) / 2;
      final paint = Paint()..color = color.withValues(alpha: (0.35 + math.min(1, v * 2.4) * 0.65).clamp(0, 1));
      c.drawRRect(RRect.fromRectAndRadius(Rect.fromLTWH(x, (s.height - h) / 2, bw, h), Radius.circular(bw / 2)), paint);
    }
  }

  @override
  bool shouldRepaint(covariant _BarsPainter old) => true;
}
