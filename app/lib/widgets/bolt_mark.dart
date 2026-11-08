import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/tokens.dart';

enum BoltStyle {
  /// Hairline circle with a filled rounded bolt — the hero mark.
  ring,

  /// Solid circle with a knocked-out bolt — buttons, badges, avatars.
  filled,

  /// Bolt glyph only.
  bare,
}

/// The assistant's brand mark: a rounded lightning bolt, optionally in a circle.
///
/// With [thinking] the ring becomes a sweeping arc and the bolt breathes —
/// used while the assistant is generating.
class BoltMark extends StatefulWidget {
  const BoltMark({
    super.key,
    this.size = 24,
    this.style = BoltStyle.filled,
    this.color,
    this.knockout,
    this.thinking = false,
  });

  final double size;
  final BoltStyle style;
  final Color? color;
  final Color? knockout;
  final bool thinking;

  @override
  State<BoltMark> createState() => _BoltMarkState();
}

class _BoltMarkState extends State<BoltMark>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1400),
  );

  @override
  void initState() {
    super.initState();
    if (widget.thinking) _c.repeat();
  }

  @override
  void didUpdateWidget(BoltMark old) {
    super.didUpdateWidget(old);
    if (widget.thinking && !_c.isAnimating) {
      _c.repeat();
    } else if (!widget.thinking && _c.isAnimating) {
      _c.animateTo(1, duration: const Duration(milliseconds: 300)).then((_) {
        if (mounted && !widget.thinking) _c.reset();
      });
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return RepaintBoundary(
      child: AnimatedBuilder(
        animation: _c,
        builder: (context, _) => CustomPaint(
          size: Size.square(widget.size),
          painter: _BoltPainter(
            style: widget.style,
            color: widget.color ?? p.mark,
            knockout: widget.knockout ?? p.canvas,
            t: widget.thinking ? _c.value : null,
          ),
        ),
      ),
    );
  }
}

class _BoltPainter extends CustomPainter {
  _BoltPainter({
    required this.style,
    required this.color,
    required this.knockout,
    required this.t,
  });

  final BoltStyle style;
  final Color color;
  final Color knockout;
  final double? t; // null = idle

  // Classic bolt on a 24-unit grid; corners are rounded by a round-join stroke.
  static final _bolt = Path()
    ..moveTo(13, 2)
    ..lineTo(3, 14)
    ..lineTo(12, 14)
    ..lineTo(11, 22)
    ..lineTo(21, 10)
    ..lineTo(12, 10)
    ..close();

  @override
  void paint(Canvas canvas, Size size) {
    final s = size.width;
    final center = Offset(s / 2, s / 2);
    final r = s / 2;

    // Bolt scale: fills ~46% of the circle, or the whole box when bare.
    final boltBox = style == BoltStyle.bare ? s : s * 0.46;
    final breathe = t == null ? 1.0 : 0.82 + 0.18 * (0.5 + 0.5 * math.cos(t! * 2 * math.pi));

    void drawBolt(Color c) {
      final k = boltBox / 24;
      canvas.save();
      canvas.translate(center.dx, center.dy);
      canvas.scale(k * breathe);
      // Optical centring: the glyph's mass sits slightly right of 12,12.
      canvas.translate(-12.2, -12);
      final paint = Paint()
        ..color = c
        ..isAntiAlias = true
        ..strokeJoin = StrokeJoin.round
        ..strokeWidth = 2.6;
      canvas.drawPath(_bolt, paint..style = PaintingStyle.fill);
      canvas.drawPath(_bolt, paint..style = PaintingStyle.stroke);
      canvas.restore();
    }

    switch (style) {
      case BoltStyle.bare:
        drawBolt(color);
      case BoltStyle.filled:
        canvas.drawCircle(center, r, Paint()..color = color);
        drawBolt(knockout);
      case BoltStyle.ring:
        final stroke = math.max(1.5, s * 0.055);
        final ringPaint = Paint()
          ..color = color
          ..style = PaintingStyle.stroke
          ..strokeCap = StrokeCap.round
          ..strokeWidth = stroke;
        final rect = Rect.fromCircle(center: center, radius: r - stroke / 2);
        if (t == null) {
          canvas.drawCircle(center, r - stroke / 2, ringPaint);
        } else {
          // Faint full track + sweeping arc.
          canvas.drawCircle(center, r - stroke / 2,
              Paint()
                ..color = color.withValues(alpha: 0.12)
                ..style = PaintingStyle.stroke
                ..strokeWidth = stroke);
          final start = t! * 2 * math.pi - math.pi / 2;
          canvas.drawArc(rect, start, math.pi * 1.1, false, ringPaint);
        }
        drawBolt(color);
    }
  }

  @override
  bool shouldRepaint(_BoltPainter old) =>
      old.t != t ||
      old.color != color ||
      old.knockout != knockout ||
      old.style != style;
}
