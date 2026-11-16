// Memory (mem0) switch per conversation: on by default, sent to pa-watch
// (/_mem/<id>) before a new conversation's first message, toggled on stored
// ones, put back when the server can't be told.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/assistant_client.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/data/hermes_client.dart';
import 'package:personal_assistant/data/local_store.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:personal_assistant/features/chat/composer.dart';
import 'package:personal_assistant/theme/app_theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Fake server: records every request in order; [memStatus] answers /_mem.
class _Server {
  _Server({this.memStatus = 200});
  int memStatus;
  final log = <String>[];
  final memory = <String, bool>{};

  late final client = MockClient.streaming((req, body) async {
    final path = req.url.path;
    final text = await utf8.decodeStream(body);
    log.add('${req.method} $path');
    http.StreamedResponse ok(String s) => http.StreamedResponse(Stream.value(utf8.encode(s)), 200);
    if (path.startsWith('/_mem/')) {
      final id = path.substring(6);
      if (memStatus != 200) return http.StreamedResponse(const Stream.empty(), memStatus);
      if (req.method == 'PUT') memory[id] = (jsonDecode(text) as Map)['on'] as bool;
      return ok(jsonEncode({'on': memory[id] ?? true}));
    }
    if (path.endsWith('/chat/stream')) {
      return ok('event: assistant.delta\ndata: {"delta":"ok"}\n\nevent: done\ndata: {}\n\n');
    }
    if (path.endsWith('/messages')) return ok('{"data":[]}');
    return ok('{}');
  });
}

Future<(ConversationStore, HermesAssistantClient)> _store(_Server s) async {
  SharedPreferences.setMockInitialValues({'api_key': 'k'});
  final client = HermesAssistantClient(await LocalStore.open(),
      base: Uri.parse('http://h/api/'),
      contextBase: Uri.parse('http://h/_ctx/'),
      memoryBase: Uri.parse('http://h/_mem/'),
      httpClient: s.client,
      retryDelays: const []);
  return (ConversationStore(client, reconcileDelays: const []), client);
}

Future<void> _settle(ConversationStore store) async {
  for (var i = 0; i < 200 && store.streamingId != null; i++) {
    await Future<void>.delayed(const Duration(milliseconds: 1));
  }
  await Future<void>.delayed(const Duration(milliseconds: 5));
}

void main() {
  test('new conversation: memory on, no switch call', () async {
    final s = _Server();
    final (store, _) = await _store(s);
    final c = store.create();
    expect(c.memory, isTrue);
    store.send(c, 'xin chào');
    await _settle(store);
    expect(s.log.where((l) => l.startsWith('PUT')), isEmpty);
    expect(c.messages.last.text, 'ok');
  });

  test('turned off before the first message: off before the agent sees it', () async {
    final s = _Server();
    final (store, _) = await _store(s);
    final c = store.create();
    expect(await store.setMemory(c, false), isTrue);
    expect(s.log, isEmpty); // nothing on the server yet
    store.send(c, 'bí mật');
    await _settle(store);
    final put = s.log.indexOf('PUT /_mem/${c.id}');
    expect(put, greaterThan(s.log.indexOf('POST /api/api/sessions')));
    expect(put, lessThan(s.log.indexWhere((l) => l.endsWith('/chat/stream'))));
    expect(s.memory[c.id], isFalse);
    expect(c.messages.last.text, 'ok');
  });

  test('switch fails on a new conversation: message not sent, memory back on', () async {
    final s = _Server(memStatus: 404); // old pa-watch without /_mem
    final (store, _) = await _store(s);
    final c = store.create();
    await store.setMemory(c, false);
    store.send(c, 'bí mật');
    await _settle(store);
    expect(s.log.where((l) => l.endsWith('/chat/stream')), isEmpty);
    expect(c.memory, isTrue);
    expect(c.messages.last.text, contains('Không tắt được bộ nhớ'));
    expect(store.streamingId, isNull);
  });

  test('stored conversation: toggles on the server, reverts on failure', () async {
    final s = _Server();
    final (store, _) = await _store(s);
    final c = store.create();
    store.send(c, 'xin chào');
    await _settle(store);
    expect(await store.setMemory(c, false), isTrue);
    expect(s.memory[c.id], isFalse);
    s.memStatus = 500;
    expect(await store.setMemory(c, true), isFalse);
    expect(c.memory, isFalse);
  });

  test('opening a stored conversation reads its switch', () async {
    final s = _Server()..memory['pa_1'] = false;
    final (store, _) = await _store(s);
    final c = Conversation(id: 'pa_1', title: 't', updatedAt: DateTime.now(), remote: true, loaded: false);
    await store.open(c);
    await Future<void>.delayed(const Duration(milliseconds: 5));
    expect(c.memory, isFalse);
  });

  test('mock client keeps the switch like the server', () async {
    final mock = MockAssistantClient();
    final store = ConversationStore(mock);
    final c = store.create();
    await store.setMemory(c, false);
    store.send(c, 'xin chào');
    await _settle(store);
    expect(mock.lastMemory, isFalse);
  });

  testWidgets('composer shows the icon-only memory button', (tester) async {
    var taps = 0;
    Widget composer(bool on) => MaterialApp(
          theme: AppTheme.light(),
          home: Scaffold(
            body: Composer(
              controller: TextEditingController(),
              focusNode: FocusNode(),
              streaming: false,
              onSend: () {},
              onStop: () {},
              onPickImage: (_) {},
              attachments: const [],
              onRemoveAttachment: (_) {},
              onVoice: () {},
              thinking: ThinkingLevel.fallback,
              onThinking: (_) {},
              memory: on,
              onMemory: () => taps++,
            ),
          ),
        );
    await tester.pumpWidget(composer(true));
    expect(find.bySemanticsLabel('Bộ nhớ: bật'), findsOneWidget);
    await tester.tap(find.byType(MemoryButton));
    expect(taps, 1);
    await tester.pumpWidget(composer(false));
    expect(find.bySemanticsLabel('Bộ nhớ: tắt'), findsOneWidget);
  });
}
