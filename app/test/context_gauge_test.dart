import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/assistant_client.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/data/hermes_client.dart';
import 'package:personal_assistant/data/local_store.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:personal_assistant/features/chat/chat_screen.dart';
import 'package:personal_assistant/features/chat/context_gauge.dart';
import 'package:personal_assistant/theme/app_theme.dart';
import 'package:personal_assistant/theme/tokens.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FixedContext extends MockAssistantClient {
  ContextUsage? usage;
  final asked = <bool>[];
  @override
  Future<ContextUsage?> contextUsage(Conversation conversation,
      {bool justAnswered = false}) async {
    asked.add(justAnswered);
    return usage;
  }
}

Future<void> _chat(WidgetTester tester, ConversationStore store, Conversation c) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    theme: AppTheme.light(),
    home: ChatScreen(store: store, conversation: c),
  ));
  await tester.pump();
}

void main() {
  test('token counts read short', () {
    expect(ContextGauge.tokens(950), '950');
    expect(ContextGauge.tokens(15234), '15.2K');
    expect(ContextGauge.tokens(65536), '65.5K');
    expect(ContextGauge.tokens(131072), '131K');
    expect(ContextGauge.tokens(2000), '2K');
    expect(const ContextUsage(30, 65536).percent, 1); // never "0%" once used
    expect(const ContextUsage(0, 65536).percent, 0);
  });

  testWidgets('gauge appears after a reply; tap shows tokens; solid when nearly full',
      (tester) async {
    final client = _FixedContext()..usage = const ContextUsage(15234, 65536);
    final store = ConversationStore(client);
    final c = store.create();
    await _chat(tester, store, c);
    expect(find.byType(ContextGauge), findsNothing);

    await tester.enterText(find.byType(TextField), 'chào');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle(const Duration(milliseconds: 100), EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 30));
    expect(find.byType(ContextGauge), findsOneWidget);
    expect(find.text('23%', findRichText: true), findsOneWidget);
    expect(client.asked, [true]); // right after our reply: may bind

    await tester.tap(find.byType(ContextGauge));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('15.2K / 65.5K', findRichText: true), findsOneWidget);
    await tester.pump(const Duration(seconds: 4)); // tooltip hides itself
    await tester.pumpAndSettle();

    client.usage = const ContextUsage(60000, 65536);
    await store.refreshContext(c);
    await tester.pumpAndSettle();
    expect(find.text('92%', findRichText: true), findsOneWidget);
    final box = tester.widget<AnimatedContainer>(find.descendant(
        of: find.byType(ContextGauge), matching: find.byType(AnimatedContainer)));
    expect((box.decoration! as BoxDecoration).color, Palette.light.inverted);
  });

  group('HermesAssistantClient.contextUsage', () {
    Future<HermesAssistantClient> client(http.Response Function(http.Request) handler,
        List<Uri> seen) async {
      SharedPreferences.setMockInitialValues({'api_key': 'k'});
      return HermesAssistantClient(await LocalStore.open(),
          base: Uri.parse('http://x/api/'),
          contextBase: Uri.parse('http://x/_ctx/'),
          httpClient: MockClient((req) async {
            seen.add(req.url);
            expect(req.headers['Authorization'], 'Bearer k');
            return handler(req);
          }));
    }

    Conversation conv({bool remote = true}) =>
        Conversation(id: 'pa_1', title: 't', updatedAt: DateTime(2026), remote: remote);

    test('reads used / total', () async {
      final seen = <Uri>[];
      final h = await client((_) => http.Response('{"used": 1200, "total": 65536}', 200), seen);
      expect(await h.contextUsage(conv()), const ContextUsage(1200, 65536));
      expect(await h.contextUsage(conv(), justAnswered: true), const ContextUsage(1200, 65536));
      expect(seen.map((u) => '$u'), ['http://x/_ctx/pa_1', 'http://x/_ctx/pa_1?bind=1']);
    });

    test('unknown (404), never sent, or junk → null', () async {
      final seen = <Uri>[];
      final h404 = await client((_) => http.Response('', 404), seen);
      expect(await h404.contextUsage(conv()), isNull);
      expect(await h404.contextUsage(conv(remote: false)), isNull);
      expect(seen, hasLength(1)); // a local-only chat asks nothing
      final junk = await client((_) => http.Response('{"used": "x"}', 200), seen);
      expect(await junk.contextUsage(conv()), isNull);
    });
  });
}
