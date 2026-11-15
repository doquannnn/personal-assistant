import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_assistant/features/chat/markdown_message.dart';
import 'package:personal_assistant/theme/app_theme.dart';

Future<void> _pump(WidgetTester tester, String text,
    {bool live = false, double width = 800, void Function(String)? onTapLink}) async {
  tester.view.physicalSize = Size(width, 1200);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    theme: AppTheme.light(),
    home: Scaffold(
      body: SingleChildScrollView(
        child: AssistantMarkdown(text, live: live, onTapLink: onTapLink),
      ),
    ),
  ));
  await tester.pump();
}

/// Everything the user can read, as one string.
String _shown(WidgetTester tester) => tester
    .widgetList<RichText>(find.byType(RichText))
    .map((r) => r.text.toPlainText())
    .join('\n');

void main() {
  testWidgets('a 3-column table renders one cell per value', (tester) async {
    await _pump(tester, '''
| Mẫu | Pin | Giá |
|---|---|---|
| Pixel 10 | 4.970 mAh | 19.990.000 ₫ |
| iPhone 17 | 3.692 mAh | 24.990.000 ₫ |
''');
    expect(tester.takeException(), isNull);
    final table = tester.widget<Table>(find.byType(Table));
    expect(table.children, hasLength(3)); // header + 2 rows
    for (final row in table.children) {
      expect(row.children, hasLength(3));
    }
    expect(find.byType(TableCell), findsNWidgets(9));
    expect(find.text('Pixel 10'), findsOneWidget);
    expect(find.text('24.990.000 ₫'), findsOneWidget);
    expect(_shown(tester), isNot(contains('|')));
  });

  testWidgets('bold text loses its stars and gets a heavier weight', (tester) async {
    await _pump(tester, 'Đây là **đậm** và *nghiêng*.');
    final shown = _shown(tester);
    expect(shown, contains('Đây là đậm và nghiêng.'));
    expect(shown, isNot(contains('*')));

    FontWeight? weightOf(String word) {
      FontWeight? found;
      for (final r in tester.widgetList<RichText>(find.byType(RichText))) {
        r.text.visitChildren((span) {
          if (span is TextSpan && span.text == word) found = span.style?.fontWeight;
          return true;
        });
      }
      return found;
    }

    expect(weightOf('đậm'), FontWeight.w700);
  });

  testWidgets('half-streamed Markdown never throws', (tester) async {
    const full = '''
## Kết quả

Có **ba mẫu** và `code` cùng [nguồn](https://example.com).

| Mẫu | Pin | Giá |
|---|---|---|
| Pixel 10 | 4.970 mAh | 19.990.000 ₫ |
| iPhone 17 | 3.692

1. Một
2. **Hai

```dart
void main() {
''';
    // Every prefix is a state the UI can be in while the reply streams.
    for (var i = 0; i <= full.length; i++) {
      await _pump(tester, full.substring(0, i), live: true);
      expect(tester.takeException(), isNull, reason: 'prefix of length $i');
    }
  });

  testWidgets('a table wider than the screen scrolls inside its frame', (tester) async {
    await _pump(
      tester,
      '''
| Mẫu | Màn hình | Pin | Giá tham khảo | Ghi chú |
|---|---|---|---|---|
| Pixel 10 | 6,3" OLED 120Hz | 4.970 mAh | 19.990.000 ₫ | Camera tốt, cập nhật 7 năm |
''',
      width: 360,
    );
    expect(tester.takeException(), isNull); // no overflow
    final scroll = find.ancestor(
      of: find.byType(Table),
      matching: find.byWidgetPredicate(
          (w) => w is SingleChildScrollView && w.scrollDirection == Axis.horizontal),
    );
    expect(scroll, findsOneWidget);
    expect(tester.getSize(scroll).width, lessThanOrEqualTo(360));
    expect(tester.getSize(find.byType(Table)).width, greaterThan(360));
  });

  testWidgets('links are tappable; lists, headings and code render', (tester) async {
    String? opened;
    await _pump(
      tester,
      '# Tiêu đề\n\n- một\n- hai\n\n1. ba\n\nXem [nguồn](https://example.com) và `mã`.\n\n```\nkhối\n```',
      onTapLink: (href) => opened = href,
    );
    final shown = _shown(tester);
    expect(shown, contains('Tiêu đề'));
    expect(shown, isNot(contains('#')));
    expect(shown, isNot(contains('`')));
    expect(shown, contains('khối'));
    await tester.tapOnText(find.textRange.ofSubstring('nguồn'));
    expect(opened, 'https://example.com');
  });

  test('settleStreaming closes or drops a dangling bold marker', () {
    const s = AssistantMarkdown.settleStreaming;
    expect(s('a **b'), 'a **b**');
    expect(s('a **b*'), 'a **b**');
    expect(s('a **'), 'a ');
    expect(s('a **b** c'), 'a **b** c');
    expect(s('x\n`a **b`'), 'x\n`a **b`');
  });
}
