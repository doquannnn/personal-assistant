import 'package:flutter/material.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../theme/tokens.dart';
import '../../theme/typography.dart';

/// An assistant reply rendered as GitHub-flavoured Markdown: tables, lists,
/// headings, emphasis, links, inline code and code blocks. Text stays
/// selectable across blocks. Tables and code blocks wider than the message
/// scroll sideways inside their own frame.
///
/// [live] marks a reply that is still streaming: an emphasis marker the model
/// has opened but not closed yet is closed for it, so the stars never flash.
class AssistantMarkdown extends StatelessWidget {
  const AssistantMarkdown(this.text, {super.key, this.live = false, this.onTapLink});

  final String text;
  final bool live;

  /// Overrides opening the link in the browser (tests).
  final void Function(String href)? onTapLink;

  /// Widest a table column may grow before its text wraps.
  static const _maxColumnWidth = 260.0;

  @override
  Widget build(BuildContext context) {
    return SelectionArea(
      child: MarkdownBody(
        data: live ? settleStreaming(text) : text,
        styleSheet: _styleSheet(context.palette),
        softLineBreak: true,
        // Never fetch a URL the model wrote on its own: show the image as text.
        imageBuilder: (uri, title, alt) => Text(alt?.isNotEmpty == true ? alt! : '$uri'),
        onTapLink: (_, href, _) {
          if (href == null) return;
          if (onTapLink != null) return onTapLink!(href);
          _open(href);
        },
      ),
    );
  }

  static Future<void> _open(String href) async {
    final uri = Uri.tryParse(href);
    if (uri == null || !const {'http', 'https', 'mailto'}.contains(uri.scheme)) return;
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  /// Closes a `**` left open on the last line of a streaming reply (or drops
  /// it when nothing follows it yet). Lines holding code are left alone.
  @visibleForTesting
  static String settleStreaming(String text) {
    final start = text.lastIndexOf('\n') + 1;
    final line = text.substring(start);
    if (line.contains('`') || '**'.allMatches(line).length.isEven) return text;
    final trimmed = line.trimRight();
    if (trimmed.endsWith('**')) {
      return text.substring(0, start) + trimmed.substring(0, trimmed.length - 2);
    }
    // A lone trailing star is half of the closing marker: complete it.
    return text.substring(0, start) + trimmed + (trimmed.endsWith('*') ? '*' : '**');
  }

  static TextStyle _weighted(TextStyle base, double weight, {double? size, double? height}) =>
      base.copyWith(
        fontSize: size,
        height: height,
        fontWeight: FontWeight.values[((weight / 100).round() - 1).clamp(0, 8)],
        fontVariations: [FontVariation.weight(weight)],
      );

  static MarkdownStyleSheet _styleSheet(Palette p) {
    final body = AppType.message.copyWith(color: p.textPrimary);
    final bold = _weighted(body, 700);
    final code = AppType.monoSmall.copyWith(
      fontSize: 15,
      height: 1.5,
      color: p.textPrimary,
      backgroundColor: p.hairline,
    );
    final line = BorderSide(color: p.hairline);
    const cell = EdgeInsets.symmetric(horizontal: AppSpacing.s12, vertical: AppSpacing.s8);
    return MarkdownStyleSheet(
      p: body,
      a: body.copyWith(
        color: p.accent,
        decoration: TextDecoration.underline,
        decorationColor: p.accent,
      ),
      strong: bold,
      em: const TextStyle(fontStyle: FontStyle.italic),
      del: const TextStyle(decoration: TextDecoration.lineThrough),
      h1: _weighted(body, 700, size: 26, height: 1.25),
      h2: _weighted(body, 700, size: 23, height: 1.25),
      h3: _weighted(body, 700, size: 20, height: 1.3),
      h4: bold,
      h5: bold,
      h6: bold,
      h1Padding: const EdgeInsets.only(top: AppSpacing.s8),
      h2Padding: const EdgeInsets.only(top: AppSpacing.s8),
      h3Padding: const EdgeInsets.only(top: AppSpacing.s4),
      blockSpacing: AppSpacing.s12,
      listIndent: AppSpacing.s24,
      listBullet: body.copyWith(color: p.textMuted),
      code: code,
      codeblockPadding: const EdgeInsets.all(AppSpacing.s12),
      // Same fill as the inline code highlight, so a block reads as one slab.
      codeblockDecoration: BoxDecoration(
        color: p.hairline,
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      blockquote: body.copyWith(color: p.textBody),
      blockquotePadding: const EdgeInsets.only(left: AppSpacing.s12),
      blockquoteDecoration: BoxDecoration(
        border: Border(left: BorderSide(color: p.hairline, width: 3)),
      ),
      horizontalRuleDecoration: BoxDecoration(border: Border(top: line)),
      tableHead: _weighted(body, 700, size: 16, height: 1.35),
      tableBody: body.copyWith(fontSize: 16, height: 1.35),
      tableHeadAlign: TextAlign.start,
      tableBorder: TableBorder.all(
        color: p.hairline,
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      // An intrinsic width makes the package wrap the table in a horizontal
      // scroll view, so a wide table scrolls instead of squeezing the message.
      tableColumnWidth: const _CappedIntrinsicColumnWidth(_maxColumnWidth),
      tableCellsPadding: cell,
      tableHeadCellsPadding: cell,
      tableHeadCellsDecoration: BoxDecoration(color: p.surface),
      tableVerticalAlignment: TableCellVerticalAlignment.top,
    );
  }
}

/// Column as wide as its widest cell, up to [cap]; longer cells wrap.
class _CappedIntrinsicColumnWidth extends IntrinsicColumnWidth {
  const _CappedIntrinsicColumnWidth(this.cap);
  final double cap;

  @override
  double minIntrinsicWidth(Iterable<RenderBox> cells, double containerWidth) =>
      super.minIntrinsicWidth(cells, containerWidth).clamp(0, cap);

  @override
  double maxIntrinsicWidth(Iterable<RenderBox> cells, double containerWidth) =>
      super.maxIntrinsicWidth(cells, containerWidth).clamp(0, cap);
}
