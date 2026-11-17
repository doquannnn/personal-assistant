import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';

/// What the assistant did for a reply: its thinking and each tool call, with
/// the websites a search found. Open while the reply streams and after it,
/// under a one-line summary; a tap on the summary folds it.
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
    final open = _open ?? true; // finished replies keep every step listed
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
                    child: s.isWeb ? _WebStep(s) : _StepRow(s),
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
              ? const _Spinner()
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
              if (step.params.isNotEmpty && !step.isWeb)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: SelectableText(
                    step.params.join('\n'),
                    style: AppType.small.copyWith(color: p.textFaint),
                  ),
                ),
              if (step.kind == StepKind.thinking)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: SelectableText(
                    step.text,
                    style: AppType.small.copyWith(color: p.textMuted),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _Spinner extends StatelessWidget {
  const _Spinner();

  @override
  Widget build(BuildContext context) => SizedBox(
        width: 16,
        height: 16,
        child: Padding(
          padding: const EdgeInsets.all(2),
          child: CircularProgressIndicator(strokeWidth: 1.6, color: context.palette.accent),
        ),
      );
}

/// A web search or page read: an outlined line with what was looked up
/// ("Đã tìm trên web" + the question), and under it a card listing the pages
/// found. A tap on the line folds the card.
class _WebStep extends StatefulWidget {
  const _WebStep(this.step);
  final ReplyStep step;

  @override
  State<_WebStep> createState() => _WebStepState();
}

class _WebStepState extends State<_WebStep> {
  bool _open = true;

  /// Wide screens: keep titles and hosts within reading distance.
  static const _maxWidth = 720.0;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final step = widget.step;
    final running = step.status == StepStatus.running;
    final detail = step.detail;
    final sources = step.sources;
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: _maxWidth),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            button: sources.isNotEmpty,
            child: Pressable(
              onTap: sources.isEmpty ? null : () => setState(() => _open = !_open),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: p.hairline),
                ),
                child: Row(
                  children: [
                    if (running) ...[const _Spinner(), const SizedBox(width: 8)],
                    Flexible(
                      child: Text.rich(
                        TextSpan(
                          text: step.label,
                          style: TextStyle(color: p.textMuted),
                          children: [
                            if (detail != null)
                              TextSpan(text: '  $detail', style: TextStyle(color: p.textPrimary)),
                            if (step.status == StepStatus.failed)
                              TextSpan(text: '  · lỗi', style: TextStyle(color: p.textFaint)),
                          ],
                        ),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: AppType.small,
                      ),
                    ),
                    if (sources.isNotEmpty) ...[
                      const SizedBox(width: 4),
                      Icon(
                        _open ? Icons.expand_more_rounded : Icons.chevron_right_rounded,
                        size: 18,
                        color: p.textFaint,
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
          if (_open && sources.isNotEmpty)
            Container(
              margin: const EdgeInsets.only(top: 6),
              padding: const EdgeInsets.fromLTRB(6, 10, 6, 6),
              decoration: BoxDecoration(
                color: p.surface,
                borderRadius: BorderRadius.circular(14),
                boxShadow: p.ring,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(8, 0, 8, 4),
                    child: Text(step.isSearch ? 'Kết quả' : 'Trang đã đọc',
                        style: AppType.small.copyWith(color: p.textMuted)),
                  ),
                  for (final s in sources) _SourceRow(s),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// One website: its icon, the page title and, on the right, the host. A tap
/// copies the link (the app has no link-opening plugin).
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
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
          child: ExcludeSemantics(
            child: Row(
              children: [
                _SiteIcon(source),
                const SizedBox(width: 10),
                Expanded(
                  flex: 5,
                  child: Text(
                    title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.small.copyWith(color: p.textPrimary),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  flex: 3,
                  child: Text(
                    source.host,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.small.copyWith(color: p.textFaint),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// The site's own favicon, fetched straight from the site; a globe when it
/// has none or it can't be loaded.
class _SiteIcon extends StatelessWidget {
  const _SiteIcon(this.source);
  final WebSource source;

  static const _size = 18.0;

  @override
  Widget build(BuildContext context) {
    final globe = Icon(Icons.language_rounded, size: _size, color: context.palette.textFaint);
    final uri = Uri.tryParse(source.url);
    if (uri == null || !uri.hasAuthority || !uri.scheme.startsWith('http')) return globe;
    return ClipRRect(
      borderRadius: BorderRadius.circular(4),
      child: Image.network(
        uri.replace(path: '/favicon.ico', query: null, fragment: null).toString(),
        width: _size,
        height: _size,
        fit: BoxFit.contain,
        gaplessPlayback: true,
        // Other sites don't send CORS headers: let the browser draw the <img>.
        webHtmlElementStrategy: WebHtmlElementStrategy.prefer,
        errorBuilder: (_, _, _) => globe,
        frameBuilder: (_, child, frame, sync) => frame == null && !sync ? globe : child,
      ),
    );
  }
}
