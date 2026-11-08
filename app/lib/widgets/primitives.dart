import 'package:flutter/material.dart';

import '../theme/tokens.dart';
import '../theme/typography.dart';

/// Floating circular control (back, search, compose, +, mic).
/// Surface fill + hairline ring, never a drop shadow.
class CircleButton extends StatelessWidget {
  const CircleButton({
    super.key,
    required this.icon,
    required this.onPressed,
    this.size = 44,
    this.filled = false,
    this.semanticLabel,
  });

  final Widget icon;
  final VoidCallback? onPressed;
  final double size;
  final bool filled;
  final String? semanticLabel;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      button: true,
      label: semanticLabel,
      child: Pressable(
        onTap: onPressed,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          width: size,
          height: size,
          decoration: BoxDecoration(
            color: filled ? p.inverted : p.surface,
            shape: BoxShape.circle,
            boxShadow: filled ? null : p.ring,
          ),
          alignment: Alignment.center,
          child: IconTheme(
            data: IconThemeData(
              color: filled ? p.onInverted : p.textPrimary,
              size: size * 0.45,
            ),
            child: icon,
          ),
        ),
      ),
    );
  }
}

/// Scale-down press feedback instead of ink splashes.
class Pressable extends StatefulWidget {
  const Pressable({super.key, required this.child, this.onTap});
  final Widget child;
  final VoidCallback? onTap;

  @override
  State<Pressable> createState() => _PressableState();
}

class _PressableState extends State<Pressable> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTapDown: widget.onTap == null ? null : (_) => setState(() => _down = true),
      onTapCancel: () => setState(() => _down = false),
      onTapUp: (_) => setState(() => _down = false),
      onTap: widget.onTap,
      child: AnimatedScale(
        scale: _down ? 0.94 : 1,
        duration: const Duration(milliseconds: 120),
        child: AnimatedOpacity(
          opacity: widget.onTap == null ? 0.4 : 1,
          duration: const Duration(milliseconds: 120),
          child: widget.child,
        ),
      ),
    );
  }
}

/// Mono uppercase stamp used for section headers and metadata.
class Eyebrow extends StatelessWidget {
  const Eyebrow(this.text, {super.key, this.color});
  final String text;
  final Color? color;

  @override
  Widget build(BuildContext context) => Text(
        text.toUpperCase(),
        style: AppType.eyebrow.copyWith(color: color ?? context.palette.textMuted),
      );
}

class Hairline extends StatelessWidget {
  const Hairline({super.key, this.indent = 0});
  final double indent;

  @override
  Widget build(BuildContext context) => Container(
        margin: EdgeInsets.only(left: indent),
        height: 1,
        color: context.palette.hairline,
      );
}
