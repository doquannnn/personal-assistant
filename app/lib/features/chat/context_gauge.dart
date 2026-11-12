import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';

/// Context-window fill, icon first: a ring that fills clockwise with the
/// percent inside ("23%"). Tap it for the token counts ("15.2K / 65.5K").
/// From [nearlyFull] it turns solid (inverted), the only
/// warning in a monochrome theme: Hermes starts compacting old turns soon.
class ContextGauge extends StatelessWidget {
  const ContextGauge({super.key, required this.usage, this.size = 44});

  final ContextUsage usage;
  final double size;

  /// Above this the gauge turns solid.
  static const nearlyFull = 0.8;

  /// 950 → "950", 15234 → "15.2K", 131072 → "131K".
  static String tokens(int n) {
    if (n < 1000) return '$n';
    final k = n / 1000;
    final s = k < 100 ? k.toStringAsFixed(1) : k.toStringAsFixed(0);
    return '${s.endsWith('.0') ? s.substring(0, s.length - 2) : s}K';
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final full = usage.fraction >= nearlyFull;
    final fg = full ? p.onInverted : p.textPrimary;
    final detail = '${tokens(usage.used)} / ${tokens(usage.total)}';

    return Tooltip(
      triggerMode: TooltipTriggerMode.tap,
      showDuration: const Duration(seconds: 3),
      preferBelow: true,
      verticalOffset: size / 2 + 6,
      richMessage: TextSpan(children: [
        WidgetSpan(
          alignment: PlaceholderAlignment.middle,
          child: Padding(
            padding: const EdgeInsets.only(right: 6),
            child: Icon(Icons.memory_rounded, size: 14, color: p.onInverted),
          ),
        ),
        TextSpan(text: detail),
      ]),
      textStyle: AppType.monoSmall.copyWith(color: p.onInverted),
      decoration: BoxDecoration(
        color: p.inverted,
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      child: Semantics(
        button: true,
        label: 'Context đã dùng ${usage.percent}%, $detail token',
        excludeSemantics: true,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          width: size,
          height: size,
          decoration: BoxDecoration(
            color: full ? p.inverted : p.surface,
            shape: BoxShape.circle,
            boxShadow: full ? null : p.ring,
          ),
          child: TweenAnimationBuilder<double>(
            tween: Tween(end: usage.fraction),
            duration: const Duration(milliseconds: 500),
            curve: Curves.easeOutCubic,
            builder: (context, f, _) => CustomPaint(
              painter: _RingPainter(
                fraction: f,
                color: fg,
                track: full ? p.onInverted.withValues(alpha: 0.25) : p.hairline,
              ),
              child: Center(
                child: Text.rich(
                  TextSpan(children: [
                    TextSpan(text: '${usage.percent}'),
                    TextSpan(text: '%', style: TextStyle(fontSize: size * 0.18)),
                  ]),
                  style: AppType.monoSmall.copyWith(
                    color: fg,
                    fontSize: size * 0.25,
                    height: 1,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  _RingPainter({required this.fraction, required this.color, required this.track});

  final double fraction;
  final Color color;
  final Color track;

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = size.width * 0.06;
    final rect = Rect.fromCircle(
      center: size.center(Offset.zero),
      radius: size.width / 2 - stroke / 2 - size.width * 0.08,
    );
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, 0, 2 * math.pi, false, paint..color = track);
    if (fraction > 0) {
      // A sliver stays visible at 1%; starts at 12 o'clock like a clock hand.
      final sweep = math.max(fraction, 0.02) * 2 * math.pi;
      canvas.drawArc(rect, -math.pi / 2, sweep, false, paint..color = color);
    }
  }

  @override
  bool shouldRepaint(_RingPainter old) =>
      old.fraction != fraction || old.color != color || old.track != track;
}
