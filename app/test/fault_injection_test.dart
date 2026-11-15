// Fault injection for the chat path: every way the HTTP/SSE exchange with
// Hermes can break, run through the real HermesAssistantClient and
// ConversationStore. A turn counts as crashed when it ends with an empty
// reply bubble, stays "streaming" forever, or hides that it was cut short.
import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/data/hermes_client.dart';
import 'package:personal_assistant/data/local_store.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// One scripted server response: status + raw body chunks (SSE text).
/// [cut] ends the body with a connection error instead of a clean close.
class _Resp {
  const _Resp(this.status, [this.chunks = const [], this.cut = false, this.hang = false]);
  final int status;
  final List<String> chunks;
  final bool cut;

  /// Keep the connection open with no more bytes (stuck server).
  final bool hang;
}

String _frame(String event, Map<String, Object?> data) =>
    'event: $event\ndata: ${jsonEncode(data)}\n\n';
String _delta(String d) => _frame('assistant.delta', {'delta': d});
final _done = _frame('done', {});

/// Fake Hermes: POST /chat/stream answers from [stream] in order; GET
/// /messages answers with [transcript] (what the server stored).
class _FakeHermes {
  _FakeHermes(this.stream, {this.transcript = const [], this.transcriptSeq});
  final List<_Resp> stream;
  final List<Map<String, Object?>> transcript;

  /// What GET /messages returns on the 1st, 2nd, … call (last one repeats).
  final List<List<Map<String, Object?>>>? transcriptSeq;
  int streamCalls = 0;
  int transcriptCalls = 0;

  late final client = MockClient.streaming((req, body) async {
    final path = req.url.path;
    if (req.method == 'POST' && path.endsWith('/chat/stream')) {
      final r = stream[streamCalls < stream.length ? streamCalls : stream.length - 1];
      streamCalls++;
      final ctl = StreamController<List<int>>();
      () async {
        for (final c in r.chunks) {
          await Future<void>.delayed(Duration.zero);
          ctl.add(utf8.encode(c));
        }
        if (r.cut) ctl.addError(http.ClientException('Connection closed'));
        if (r.hang) return;
        await ctl.close();
      }();
      return http.StreamedResponse(ctl.stream, r.status);
    }
    if (req.method == 'POST' && path.endsWith('/api/sessions')) {
      return http.StreamedResponse(Stream.value(utf8.encode('{}')), 200);
    }
    if (req.method == 'GET' && path.endsWith('/messages')) {
      transcriptCalls++;
      final seq = transcriptSeq;
      final data = seq == null
          ? transcript
          : seq[transcriptCalls <= seq.length ? transcriptCalls - 1 : seq.length - 1];
      return http.StreamedResponse(Stream.value(utf8.encode(jsonEncode({'data': data}))), 200);
    }
    return http.StreamedResponse(Stream.value(utf8.encode('{"data":[]}')), 200);
  });
}

Future<(ConversationStore, Conversation, _FakeHermes)> _ask(_FakeHermes fake,
    {String q = 'Hôm nay có gì?', Duration idleTimeout = const Duration(seconds: 45)}) async {
  SharedPreferences.setMockInitialValues({'api_key': 'k'});
  final local = await LocalStore.open();
  final client = HermesAssistantClient(local,
      base: Uri.parse('http://h/api/'),
      httpClient: fake.client,
      retryDelays: const [Duration.zero, Duration.zero, Duration.zero, Duration.zero],
      idleTimeout: idleTimeout);
  final store = ConversationStore(client,
      reconcileDelays: const [Duration.zero, Duration.zero, Duration.zero, Duration.zero]);
  final c = store.create();
  store.send(c, q);
  // Let the stream, any retries and a transcript refetch run to the end.
  for (var i = 0; i < 200 && (store.streamingId != null || store.refreshing); i++) {
    await Future<void>.delayed(const Duration(milliseconds: 1));
  }
  return (store, c, fake);
}

/// The invariant every fault must keep.
void _expectSettled(ConversationStore store, Conversation c) {
  expect(store.streamingId, isNull, reason: 'turn still marked streaming');
  final last = c.messages.last;
  expect(last.role, Role.assistant);
  expect(last.text.trim(), isNotEmpty, reason: 'empty reply bubble');
}

const _interrupted = 'bị ngắt';

void main() {
  test('happy path: deltas then done', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [_delta('Chào '), _delta('bạn.'), _done]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, 'Chào bạn.');
  });

  test('agent restarting (Caddy 502) twice, then answers: no lost turn', () async {
    final (store, c, fake) = await _ask(_FakeHermes([
      const _Resp(502),
      const _Resp(502),
      _Resp(200, [_delta('Đây.'), _done]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, 'Đây.');
    expect(fake.streamCalls, 3);
  });

  test('Hermes runtime_draining (500), then answers', () async {
    final (store, c, fake) = await _ask(_FakeHermes([
      const _Resp(500, ['500 Internal Server Error\n\nRuntimeStoreError: runtime_draining']),
      _Resp(200, [_delta('Ok.'), _done]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, 'Ok.');
    expect(fake.streamCalls, 2);
  });

  test('a plain 500 is not retried (the turn may have been taken)', () async {
    final (store, c, fake) = await _ask(_FakeHermes([const _Resp(500, ['boom'])]));
    _expectSettled(store, c);
    expect(fake.streamCalls, 1);
  });

  test('server never comes back: says so, does not hang', () async {
    final (store, c, fake) = await _ask(_FakeHermes([const _Resp(502)]));
    _expectSettled(store, c);
    expect(fake.streamCalls, 5); // 1 + 4 retries
  });

  test('stream closes before any text and before done: no empty bubble', () async {
    final (store, c, _) = await _ask(_FakeHermes([const _Resp(200, [])]));
    _expectSettled(store, c);
  });

  test('connection drops mid-reply: partial text is marked as cut short', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [_delta('Một nửa câu')], true),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, startsWith('Một nửa câu'));
    expect(c.messages.last.text, contains(_interrupted));
  });

  test('clean close mid-reply without done is also marked as cut short', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [_delta('Một nửa câu')]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, contains(_interrupted));
  });

  test('SSE error frame after partial text is not hidden', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [_delta('Đang trả lời'), _frame('error', {'message': 'model crashed'})]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, contains(_interrupted));
  });

  // Hermes' real order on a failed run (api_server.py _run_and_signal):
  // `error` then always `done` from its finally block.
  test('error frame then done (Hermes order): not an empty bubble', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [_frame('error', {'message': 'model crashed'}), _done]),
    ]));
    _expectSettled(store, c);
  });

  // An unfinished run: empty assistant.completed, run.failed, done.
  test('run.failed with an empty completed reply is not a silent success', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [
        _frame('assistant.completed', {'content': ''}),
        _frame('run.failed', {}),
        _done,
      ]),
    ]));
    _expectSettled(store, c);
  });

  test('a "completed" run with no text at all is not an empty bubble', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [
        _frame('assistant.completed', {'content': ''}),
        _frame('run.completed', {}),
        _done,
      ]),
    ]));
    _expectSettled(store, c);
  });

  test('after a cut the server copy wins: the agent finished the turn', () async {
    final now = DateTime.now().millisecondsSinceEpoch / 1000;
    final (store, c, fake) = await _ask(_FakeHermes(
      [_Resp(200, [_delta('Một nửa')], true)],
      transcript: [
        {'role': 'user', 'content': 'Hôm nay có gì?', 'timestamp': now},
        {'role': 'assistant', 'content': 'Một nửa câu, và phần còn lại.', 'timestamp': now + 2},
      ],
    ));
    _expectSettled(store, c);
    expect(fake.transcriptCalls, greaterThan(0));
    expect(c.messages.last.text, 'Một nửa câu, và phần còn lại.');
  });

  test('malformed frames are skipped', () async {
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, ['event: assistant.delta\ndata: {not json\n\n', 'data: []\n\n', _delta('Ổn.'), _done]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, 'Ổn.');
  });

  test('frames split across chunks still parse', () async {
    final f = _delta('Liền mạch.');
    final (store, c, _) = await _ask(_FakeHermes([
      _Resp(200, [f.substring(0, 9), f.substring(9, 30), f.substring(30), _done]),
    ]));
    _expectSettled(store, c);
    expect(c.messages.last.text, 'Liền mạch.');
  });

  test('401 asks for the key again, no retry', () async {
    final (store, c, fake) = await _ask(_FakeHermes([const _Resp(401)]));
    _expectSettled(store, c);
    expect(store.authError, isTrue);
    expect(fake.streamCalls, 1);
  });

  test('a stream that goes silent ends the turn instead of spinning forever', () async {
    final (store, c, _) = await _ask(
        _FakeHermes([_Resp(200, [_delta('Đang ')], false, true)]),
        idleTimeout: const Duration(milliseconds: 50));
    _expectSettled(store, c);
    expect(c.messages.last.text, contains(_interrupted));
  });

  test('a second chat with the same first question still starts (unique titles)', () async {
    final taken = {'xin chào', 'xin chào (2)'};
    final titles = <Object?>[];
    final client = MockClient.streaming((req, body) async {
      final raw = await body.bytesToString();
      if (req.method == 'POST' && req.url.path.endsWith('/api/sessions')) {
        final title = (jsonDecode(raw) as Map)['title'];
        titles.add(title);
        if (taken.contains(title)) {
          return http.StreamedResponse(
              Stream.value(utf8.encode(
                  '{"error":{"message":"Title is already in use","code":"invalid_title"}}')),
              400);
        }
        return http.StreamedResponse(Stream.value(utf8.encode('{}')), 201);
      }
      return http.StreamedResponse(Stream.value(utf8.encode(_delta('Chào.') + _done)), 200);
    });
    SharedPreferences.setMockInitialValues({'api_key': 'k'});
    final hermes = HermesAssistantClient(await LocalStore.open(),
        base: Uri.parse('http://h/api/'), httpClient: client);
    final c = Conversation(id: 'x', title: 'xin chào', updatedAt: DateTime.now());

    expect(await hermes.send(c, 'xin chào').text.join(), 'Chào.');
    expect(titles, ['xin chào', 'xin chào (2)', 'xin chào (3)']);
    expect(c.title, 'xin chào (3)');
    expect(c.remote, isTrue);
  });

  test('after a cut, keeps checking until the server has the answer', () async {
    final now = DateTime.now().millisecondsSinceEpoch / 1000;
    final q = {'role': 'user', 'content': 'Hôm nay có gì?', 'timestamp': now};
    final (store, c, fake) = await _ask(_FakeHermes(
      [_Resp(200, [], true)], // connection dropped before any text (iOS backgrounding)
      transcriptSeq: [
        [q], // agent still working
        [q],
        [q, {'role': 'assistant', 'content': 'Lịch trống.', 'timestamp': now + 30}],
      ],
    ));
    _expectSettled(store, c);
    expect(fake.transcriptCalls, 3);
    expect(c.messages.last.text, 'Lịch trống.');
  });

  test('gives up after the last check with the interrupted notice', () async {
    final now = DateTime.now().millisecondsSinceEpoch / 1000;
    final (store, c, fake) = await _ask(_FakeHermes(
      [_Resp(200, [], true)],
      transcript: [
        {'role': 'user', 'content': 'Hôm nay có gì?', 'timestamp': now},
      ],
    ));
    _expectSettled(store, c);
    expect(fake.transcriptCalls, 5); // first check + one per delay
    expect(c.messages.last.text, 'Câu trả lời bị ngắt trước khi tới. Hãy gửi lại.');
    expect(store.refreshing, isFalse);
  });
}
