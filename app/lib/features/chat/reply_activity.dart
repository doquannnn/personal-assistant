import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';

/// What the assistant did for a reply: its thinking and each tool call, with
/// the websites a search found. Open while the reply streams, folded into a
/// one-line summary afterwards; a tap on the summary toggles it.
class ReplyActivity extends StatefulWidget {
  const ReplyActivity({super.key, required this.steps, required this.live});

  final List<ReplyStep> steps;

  /// The reply is still streaming.
  final bool live;

  /// "Đã suy nghĩ · 2 công cụ · 5 nguồn".
  static String summary(List<ReplyStep> steps) {
    final tools = steps.where((s) => s.kind == StepKind.tool).length;
    final sources = steps.expand((s) => s.sources).map((s) => s.url).toSet().length;
    return [
      if (steps.any((s) => s.kind == StepKind.thinking)) 'Đã suy nghĩ',
      if (tools > 0) '$tools công cụ',
      if (sources > 0) '$sources nguồn',
    ].join(' · ');
  }

  /// Header line for a reply that has no text yet.
  static String liveLabel(List<ReplyStep> steps) {
    final running = steps.where((s) => s.status == StepStatus.running).lastOrNull;
    return running == null ? 'Đang suy nghĩ…' : '${running.label}…';
  }

  @override
  State<ReplyActivity> createState() => _ReplyActivityState();
}

class _ReplyActivityState extends State<ReplyActivity> {
  /// Null until the user taps: then their choice wins over [ReplyActivity.live].
  bool? _open;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final open = _open ?? widget.live;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          button: true,
          label: open ? 'Thu gọn hoạt động' : 'Xem hoạt động',
          child: Pressable(
            onTap: () => setState(() => _open = !open),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Flexible(
                    child: Text(
                      widget.live ? 'Đang làm việc' : ReplyActivity.summary(widget.steps),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AppType.label.copyWith(color: p.textMuted),
                    ),
                  ),
                  const SizedBox(width: 2),
                  Icon(
                    open ? Icons.expand_less_rounded : Icons.expand_more_rounded,
                    size: 20,
                    color: p.textFaint,
                  ),
                ],
              ),
            ),
          ),
        ),
        if (open)
          Container(
            margin: const EdgeInsets.only(top: 4, left: 2),
            padding: const EdgeInsets.only(left: 12),
            decoration: BoxDecoration(border: Border(left: BorderSide(color: p.hairline, width: 2))),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final (i, s) in widget.steps.indexed)
                  Padding(
                    padding: EdgeInsets.only(top: i == 0 ? 0 : 10),
                    child: _StepRow(s),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}

class _StepRow extends StatelessWidget {
  const _StepRow(this.step);
  final ReplyStep step;

  IconData get _icon {
    if (step.kind == StepKind.thinking) return Icons.lightbulb_outline_rounded;
    return switch (step.tool) {
      'web_search' => Icons.search_rounded,
      'web_extract' => Icons.language_rounded,
      'session_search' => Icons.history_rounded,
      'memory' => Icons.bookmark_border_rounded,
      'todo' => Icons.checklist_rounded,
      final t when t.startsWith('cronjob') => Icons.alarm_rounded,
      _ => Icons.build_outlined,
    };
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final failed = step.status == StepStatus.failed;
    final detail = step.detail;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 1),
          child: step.status == StepStatus.running
              ? SizedBox(
                  width: 16,
                  height: 16,
                  child: Padding(
                    padding: const EdgeInsets.all(2),
                    child: CircularProgressIndicator(strokeWidth: 1.6, color: p.accent),
                  ),
                )
              : Icon(_icon, size: 16, color: p.textFaint),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text.rich(
                TextSpan(
                  text: step.label,
                  children: [
                    if (detail != null)
                      TextSpan(text: '  $detail', style: TextStyle(color: p.textMuted, fontWeight: FontWeight.w400)),
                    if (failed) TextSpan(text: '  · lỗi', style: TextStyle(color: p.textFaint)),
                  ],
                ),
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
                style: AppType.small.copyWith(color: p.textBody, fontWeight: FontWeight.w600),
              ),
              if (step.kind == StepKind.thinking)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: SelectableText(
                    step.text,
                    style: AppType.small.copyWith(color: p.textMuted),
                  ),
                ),
              for (final s in step.sources) _SourceRow(s),
            ],
          ),
        ),
      ],
    );
  }
}

/// One website: title and host. A tap copies the link (the app has no
/// link-opening plugin).
class _SourceRow extends StatelessWidget {
  const _SourceRow(this.source);
  final WebSource source;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final title = source.title.isEmpty ? source.host : source.title;
    return Semantics(
      link: true,
      label: '$title, ${source.host}',
      child: Pressable(
        onTap: () async {
          await Clipboard.setData(ClipboardData(text: source.url));
          if (!context.mounted) return;
          ScaffoldMessenger.of(context)
            ..hideCurrentSnackBar()
            ..showSnackBar(const SnackBar(
                content: Text('Đã chép đường dẫn'), behavior: SnackBarBehavior.floating));
        },
        child: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: ExcludeSemantics(
            child: Text.rich(
              TextSpan(
                text: title,
                children: [
                  if (source.title.isNotEmpty)
                    TextSpan(text: '  ${source.host}', style: TextStyle(color: p.textFaint)),
                ],
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: AppType.small.copyWith(color: p.textBody),
            ),
          ),
        ),
      ),
    );
  }
}
