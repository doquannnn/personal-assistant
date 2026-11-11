import 'package:flutter/material.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';

/// Small pill above the composer: "Suy nghĩ · Tự động ▾". Tapping it opens
/// [showThinkingSheet] to pick a [ThinkingLevel].
class ThinkingButton extends StatelessWidget {
  const ThinkingButton({super.key, required this.level, required this.onChanged});

  final ThinkingLevel level;
  final ValueChanged<ThinkingLevel> onChanged;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final on = level != ThinkingLevel.off;
    final fg = on ? p.textPrimary : p.textMuted;
    return Semantics(
      button: true,
      label: 'Mức suy nghĩ: ${level.label}',
      excludeSemantics: true,
      child: Pressable(
        onTap: () async {
          final picked = await showThinkingSheet(context, level);
          if (picked != null) onChanged(picked);
        },
        child: Container(
          height: 32,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(
            color: p.surface,
            borderRadius: BorderRadius.circular(AppRadius.pill),
            boxShadow: p.ring,
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(on ? Icons.psychology_outlined : Icons.bolt_outlined, size: 16, color: fg),
              const SizedBox(width: 6),
              Flexible(
                child: Text('Suy nghĩ · ${level.label}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.caption.copyWith(color: fg)),
              ),
              const SizedBox(width: 2),
              Icon(Icons.expand_more_rounded, size: 16, color: p.textMuted),
            ],
          ),
        ),
      ),
    );
  }
}

/// Claude-style picker: circular close button + centred title, the levels in
/// one rounded card (hairline dividers, check on the current one, a badge on
/// the recommended and the slowest level) and a footnote under the card.
Future<ThinkingLevel?> showThinkingSheet(BuildContext context, ThinkingLevel current) {
  final p = context.palette;
  return showModalBottomSheet<ThinkingLevel>(
    context: context,
    backgroundColor: p.canvas,
    showDragHandle: true,
    isScrollControlled: true, // scrolls on short screens
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(_sheetRadius)),
    ),
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _Header(onClose: () => Navigator.of(context).pop()),
            const SizedBox(height: 20),
            DecoratedBox(
              decoration: BoxDecoration(
                color: p.surface,
                borderRadius: BorderRadius.circular(_cardRadius),
                boxShadow: p.ring,
              ),
              child: Column(
                children: [
                  for (final (i, l) in ThinkingLevel.values.indexed) ...[
                    if (i > 0) const Padding(
                      padding: EdgeInsets.symmetric(horizontal: 20),
                      child: Hairline(),
                    ),
                    _Option(
                      level: l,
                      selected: l == current,
                      onTap: () => Navigator.of(context).pop(l),
                    ),
                  ],
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 12, 20, 0),
              child: Text(
                'Suy nghĩ càng nhiều thì trả lời càng kỹ, nhưng chậm hơn.',
                style: AppType.small.copyWith(color: p.textMuted),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

const _sheetRadius = 24.0;
const _cardRadius = 20.0;

class _Header extends StatelessWidget {
  const _Header({required this.onClose});
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return SizedBox(
      height: 44,
      child: Stack(
        alignment: Alignment.center,
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: CircleButton(
              semanticLabel: 'Đóng',
              onPressed: onClose,
              icon: const Icon(Icons.close_rounded),
            ),
          ),
          Text(
            'Mức suy nghĩ',
            style: AppType.bodyLg.copyWith(color: p.textPrimary, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }
}

class _Option extends StatelessWidget {
  const _Option({required this.level, required this.selected, required this.onTap});

  final ThinkingLevel level;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final badge = switch (level) {
      ThinkingLevel.fallback => const _Badge('Đề xuất'),
      ThinkingLevel.high => const _Badge('Chậm nhất', icon: Icons.warning_amber_rounded),
      _ => null,
    };
    return Semantics(
      button: true,
      selected: selected,
      label: '${level.label}. ${level.hint}',
      excludeSemantics: true,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 58),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
            child: Row(
              children: [
                Text(level.label, style: AppType.bodyLg.copyWith(color: p.textPrimary)),
                if (badge != null) ...[const SizedBox(width: 8), badge],
                const Spacer(),
                AnimatedOpacity(
                  opacity: selected ? 1 : 0,
                  duration: const Duration(milliseconds: 120),
                  child: Icon(Icons.check_rounded, size: 22, color: p.textPrimary),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Badge extends StatelessWidget {
  const _Badge(this.text, {this.icon});
  final String text;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(
        color: p.hairline,
        borderRadius: BorderRadius.circular(AppRadius.pill),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: 13, color: p.textBody),
            const SizedBox(width: 3),
          ],
          Text(text,
              style: AppType.caption.copyWith(color: p.textBody, fontWeight: FontWeight.w500)),
        ],
      ),
    );
  }
}
