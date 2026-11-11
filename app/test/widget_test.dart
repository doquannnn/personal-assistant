import 'package:flutter_test/flutter_test.dart';
import 'package:personal_assistant/data/assistant_client.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:flutter/material.dart';
import 'package:personal_assistant/features/chat/chat_screen.dart';
import 'package:personal_assistant/main.dart';

void main() {
  testWidgets('home lists conversations and opens a new chat', (tester) async {
    final store = ConversationStore(MockAssistantClient());
    await tester.pumpWidget(AssistantApp(store: store));
    await store.load();
    await tester.pumpAndSettle();

    expect(find.text('Hội thoại'), findsOneWidget);
    expect(find.text('Đổi tiền tệ'), findsOneWidget);

    await tester.tap(find.bySemanticsLabel('Hội thoại mới'));
    await tester.pumpAndSettle();
    expect(find.text('Hỏi bất cứ điều gì'), findsOneWidget);
  });

  testWidgets('light swipe right parks the row on X; tapping X deletes', (tester) async {
    final store = await _home(tester);
    final before = store.items.length;

    await tester.drag(find.text('Đổi tiền tệ'), const Offset(80, 0));
    await tester.pumpAndSettle();
    final x = find.bySemanticsLabel('Xoá hội thoại');
    expect(x, findsOneWidget);
    expect(find.text('Đổi tiền tệ'), findsOneWidget); // still there

    await tester.tap(x);
    await tester.pumpAndSettle();
    expect(find.text('Đổi tiền tệ'), findsNothing);
    expect(store.items.length, before - 1);
  });

  testWidgets('tiny swipe snaps back; tapping a parked row closes it', (tester) async {
    final store = await _home(tester);
    await tester.drag(find.text('Đổi tiền tệ'), const Offset(40, 0));
    await tester.pumpAndSettle();
    expect(find.bySemanticsLabel('Xoá hội thoại'), findsNothing);

    await tester.drag(find.text('Đổi tiền tệ'), const Offset(90, 0));
    await tester.pumpAndSettle();
    expect(find.bySemanticsLabel('Xoá hội thoại'), findsOneWidget);
    // The parked row absorbs taps on its content, hence warnIfMissed.
    await tester.tap(find.text('Đổi tiền tệ'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.bySemanticsLabel('Xoá hội thoại'), findsNothing);
    expect(find.text('Hỏi bất cứ điều gì'), findsNothing); // didn't open the chat
    expect(store.items.any((c) => c.title == 'Đổi tiền tệ'), isTrue);
  });

  testWidgets('hard fling right deletes immediately', (tester) async {
    final store = await _home(tester);
    final before = store.items.length;
    await tester.fling(find.text('Đổi tiền tệ'), const Offset(120, 0), 2000);
    await tester.pumpAndSettle();
    expect(find.text('Đổi tiền tệ'), findsNothing);
    expect(store.items.length, before - 1);
  });

  testWidgets('long drag past the threshold deletes', (tester) async {
    final store = await _home(tester);
    final before = store.items.length;
    await tester.timedDrag(
        find.text('Đổi tiền tệ'), const Offset(300, 0), const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(store.items.length, before - 1);
  });

  testWidgets('reply shows a response time bar', (tester) async {
    final store = await _home(tester);
    await tester.tap(find.text('Đổi tiền tệ'));
    await tester.pumpAndSettle();
    // Stored reply: final time, no ticking.
    expect(find.byType(ResponseTimeBar), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'thời tiết');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(ResponseTimeBar), findsNWidgets(2)); // live one ticking
    await tester.pumpAndSettle(const Duration(milliseconds: 100), EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 30));
    final reply = store.items.firstWhere((c) => c.title == 'Đổi tiền tệ').messages.last;
    expect(reply.responseTime, isNotNull);
  });

  testWidgets('thinking picker changes the level sent with the next message', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final client = MockAssistantClient();
    ThinkingLevel? saved;
    final store = ConversationStore(client, onThinkingChanged: (l) => saved = l);
    await tester.pumpWidget(AssistantApp(store: store));
    await store.load();
    await tester.pumpAndSettle();
    await tester.tap(find.bySemanticsLabel('Hội thoại mới'));
    await tester.pumpAndSettle();

    expect(find.text('Suy nghĩ · Tự động'), findsOneWidget); // default
    await tester.tap(find.bySemanticsLabel('Mức suy nghĩ: Tự động'));
    await tester.pumpAndSettle();
    expect(find.text('Mức suy nghĩ'), findsOneWidget);
    expect(find.text('Đề xuất'), findsOneWidget);
    await tester.tap(find.text('Tắt'));
    await tester.pumpAndSettle();

    expect(store.thinking, ThinkingLevel.off);
    expect(saved, ThinkingLevel.off);
    expect(find.text('Suy nghĩ · Tắt'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'chào');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle(const Duration(milliseconds: 100), EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 30));
    expect(client.lastThinking, ThinkingLevel.off);
  });

  test('thinking level wire format', () {
    expect(ThinkingLevel.off.modelOptions, {
      'reasoning': {'enabled': false}
    });
    expect(ThinkingLevel.auto.modelOptions, {
      'reasoning': {'enabled': true, 'effort': 'minimal'}
    });
    expect(ThinkingLevel.parse('nope'), ThinkingLevel.auto);
    expect(ThinkingLevel.parse('high'), ThinkingLevel.high);
  });

  test('response time format', () {
    expect(ResponseTimeBar.format(const Duration(milliseconds: 820)), '0,8s');
    expect(ResponseTimeBar.format(const Duration(milliseconds: 12300)), '12s');
    expect(ResponseTimeBar.format(const Duration(seconds: 75)), '1p 15s');
  });
}

Future<ConversationStore> _home(WidgetTester tester) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final store = ConversationStore(MockAssistantClient());
  await tester.pumpWidget(AssistantApp(store: store));
  await store.load();
  await tester.pumpAndSettle();
  return store;
}
