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

Future<ThinkingLevel?> showThinkingSheet(BuildContext context, ThinkingLevel current) {
  final p = context.palette;
  return showModalBottomSheet<ThinkingLevel>(
    context: context,
    backgroundColor: p.surface,
    showDragHandle: true,
    isScrollControlled: true, // fit all five options; scrolls on short screens
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
    ),
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Eyebrow('Mức suy nghĩ'),
            const SizedBox(height: 8),
            for (final l in ThinkingLevel.values)
              _Option(
                level: l,
                selected: l == current,
                onTap: () => Navigator.of(context).pop(l),
              ),
          ],
        ),
      ),
    ),
  );
}

class _Option extends StatelessWidget {
  const _Option({required this.level, required this.selected, required this.onTap});

  final ThinkingLevel level;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      button: true,
      selected: selected,
      label: '${level.label}. ${level.hint}',
      excludeSemantics: true,
      child: Pressable(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 12),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(level.label, style: AppType.bodyStrong.copyWith(color: p.textPrimary)),
                    const SizedBox(height: 2),
                    Text(level.hint, style: AppType.small.copyWith(color: p.textMuted)),
                  ],
                ),
              ),
              AnimatedOpacity(
                opacity: selected ? 1 : 0,
                duration: const Duration(milliseconds: 120),
                child: Icon(Icons.check_rounded, size: 20, color: p.textPrimary),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
