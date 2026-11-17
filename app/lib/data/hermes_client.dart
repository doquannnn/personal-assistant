import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'assistant_client.dart';
import 'local_store.dart';
import 'models.dart';

/// Thrown when the server rejects the API key (HTTP 401/403).
class AuthRequired implements Exception {
  @override
  String toString() => 'API key không hợp lệ';
}

/// The reply stream ended without a complete answer: connection dropped, an
/// `error` / `run.failed` frame, or no text at all. The agent may still have
/// finished the turn server-side, so the transcript is worth refetching.
class ReplyInterrupted implements Exception {
  ReplyInterrupted(this.reason);
  final String reason;
  @override
  String toString() => 'Câu trả lời bị ngắt: $reason';
}

/// Talks to Hermes Agent's API server, reached same-origin via the `/api`
/// prefix (Caddy strips it and proxies to 127.0.0.1:8642).
///
/// Conversations live server-side as Hermes sessions (`/api/sessions`, in
/// ~/.hermes/state.db), so the web app, the iPhone PWA and any other client
/// share one history. Only the API key is kept on-device ([LocalStore]).
class HermesAssistantClient extends AssistantClient {
  HermesAssistantClient(this._local,
      {Uri? base,
      Uri? contextBase,
      Uri? memoryBase,
      http.Client? httpClient,
      this.retryDelays = defaultRetryDelays,
      this.idleTimeout = const Duration(seconds: 45)})
      : _base = base ?? Uri.base.resolve('/api/'),
        _contextBase = contextBase ?? Uri.base.resolve('/_ctx/'),
        _memoryBase = memoryBase ?? Uri.base.resolve('/_mem/'),
        _http = httpClient ?? http.Client();

  final LocalStore _local;
  final Uri _base;
  /// Caddy → infra/pa-watch.py → llm-proxy: same origin on every build.
  final Uri _contextBase;
  /// Caddy → infra/pa-watch.py: per-conversation mem0 switch (flag file the
  /// patched mem0 plugin reads, infra/mem0-patch-toggle.py).
  final Uri _memoryBase;
  final http.Client _http;

  /// Waits between attempts when the server turns a message away before
  /// taking it (agent restarting: Caddy 502, Hermes `runtime_draining`).
  /// ~15 s in all, longer than an agent restart (~12 s measured).
  final List<Duration> retryDelays;
  /// A reply stream with no bytes at all (not even keepalives) for this
  /// long is treated as dead.
  final Duration idleTimeout;

  static const defaultRetryDelays = [
    Duration(seconds: 1),
    Duration(seconds: 2),
    Duration(seconds: 4),
    Duration(seconds: 8),
  ];

  Map<String, String> _headers({bool json = false, bool sse = false}) {
    final key = _local.apiKey;
    if (key == null) throw AuthRequired();
    return {
      'Authorization': 'Bearer $key',
      if (json) 'Content-Type': 'application/json',
      'Accept': sse ? 'text/event-stream' : 'application/json',
      // Free ngrok shows an HTML interstitial to browsers without this.
      'ngrok-skip-browser-warning': '1',
    };
  }

  Uri _sessions([String path = '']) => _base.resolve('api/sessions$path');

  /// Only 401 means a bad key; Hermes also answers 403 for a disallowed
  /// browser Origin (API_SERVER_CORS_ORIGINS), which is a server config issue.
  void _check(int status, String body, Uri url) {
    if (status == 401) throw AuthRequired();
    if (status < 200 || status >= 300) {
      throw http.ClientException('HTTP $status: $body', url);
    }
  }

  Future<Map<String, dynamic>> _getJson(Uri url) async {
    final res = await _http.get(url, headers: _headers());
    _check(res.statusCode, res.body, url);
    return jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
  }

  static DateTime _time(Object? epochSeconds) => epochSeconds is num
      ? DateTime.fromMillisecondsSinceEpoch((epochSeconds * 1000).round())
      : DateTime.now();

  @override
  Future<List<Conversation>> listConversations() async {
    final json = await _getJson(
        _sessions().replace(queryParameters: {'source': 'api_server', 'limit': '200'}));
    return [
      for (final s in (json['data'] as List).cast<Map<String, dynamic>>())
        if (s['hidden'] != true && s['archived'] != true && (s['message_count'] ?? 0) > 0)
          Conversation(
            id: s['id'] as String,
            title: (s['title'] as String?)?.trim().isNotEmpty == true
                ? s['title'] as String
                : (_preview(s) ?? 'Hội thoại'),
            updatedAt: _time(s['last_active'] ?? s['started_at']),
            summary: _preview(s) ?? '',
            remote: true,
            loaded: false,
          ),
    ];
  }

  /// The server's one-line preview, without photo file paths (see
  /// [splitImageHints]); a photo-only turn reads as "Ảnh".
  static String? _preview(Map<String, dynamic> s) {
    final raw = s['preview'];
    if (raw is! String) return null;
    final (text, images) = splitImageHints(raw);
    // The server cuts previews short, often in the middle of a path.
    var cut = false;
    final t = text.replaceFirstMapped(_cutImageHint, (_) {
      cut = true;
      return '';
    }).trim();
    if (t == _defaultImagePrompt) return 'Ảnh'; // only Hermes writes it
    return t.isEmpty && (images.isNotEmpty || cut) ? 'Ảnh' : t;
  }

  static final _cutImageHint = RegExp(r'\s*\[Image attached[^\]]*$');

  @override
  Future<List<Message>> loadMessages(Conversation conversation) async {
    if (!conversation.remote) return conversation.messages;
    final json = await _getJson(_sessions('/${Uri.encodeComponent(conversation.id)}/messages')
        .replace(queryParameters: {'limit': '500', 'order': 'latest'}));
    final out = <Message>[];
    DateTime? askedAt;
    // Thinking and tool rows belong to the next assistant text.
    final steps = StepCollector();
    for (final m in (json['data'] as List).cast<Map<String, dynamic>>()) {
      final failed = m['display_kind'] == 'failed_turn';
      if (!failed && m['role'] == 'tool') steps.addTool(m);
      if (!failed && m['role'] == 'assistant') steps.addThinking(m);
      final role = switch (m['role']) {
        'user' => Role.user,
        'assistant' => Role.assistant,
        _ => null,
      };
      final content = m['content'];
      // Tool calls/results became steps above; skip them, session metadata
      // and interrupted turns.
      if (role == null || content is! String || content.trim().isEmpty || failed) {
        if (!failed && role == Role.assistant) steps.addCalls(m);
        continue;
      }
      final at = _time(m['timestamp']);
      Duration? took;
      if (role == Role.user) {
        askedAt = at;
      } else if (askedAt != null) {
        // First reply after a question: answer time minus question time.
        final d = at.difference(askedAt);
        if (!d.isNegative) took = d;
        askedAt = null;
      }
      if (role == Role.user) {
        steps.take(); // leftovers of a turn that never answered
        final (text, images) = splitImageHints(content);
        out.add(Message(role: role, text: text, at: at, images: images));
      } else {
        out.add(Message(
            role: role, text: content, at: at, responseTime: took, steps: steps.take()));
        steps.addCalls(m); // text alongside tool calls: they belong to the next text
      }
    }
    return out;
  }

  /// Results of the newest finished call of [tool], from the stored rows:
  /// Hermes saves each tool round as it goes, so a search's pages can be
  /// shown before the reply ends. Null when not stored (yet).
  Future<List<WebSource>?> _storedSources(
      Conversation conversation, String tool, Set<String> seen) async {
    try {
      final json = await _getJson(_sessions('/${Uri.encodeComponent(conversation.id)}/messages')
          .replace(queryParameters: {'limit': '12', 'order': 'latest'})).timeout(const Duration(seconds: 4));
      final collector = StepCollector();
      for (final m in (json['data'] as List).cast<Map<String, dynamic>>()) {
        collector.add(m);
      }
      final step = collector
          .take()
          .where((s) => s.tool == tool && s.callId != null && s.sources.isNotEmpty && !seen.contains(s.callId))
          .lastOrNull;
      if (step == null) return null;
      seen.add(step.callId!);
      return step.sources;
    } catch (_) {
      return null;
    }
  }

  @override
  Future<void> deleteConversation(Conversation conversation) async {
    if (!conversation.remote) return;
    final url = _sessions('/${Uri.encodeComponent(conversation.id)}');
    final res = await _http.delete(url, headers: _headers());
    if (res.statusCode == 404) return; // already gone (another device)
    _check(res.statusCode, res.body, url);
    // Drop its "memory off" flag; a leftover is harmless, so errors are too.
    if (!conversation.memory) unawaited(setMemory(conversation, true).catchError((_) {}));
  }

  Uri _memory(Conversation c) => _memoryBase.resolve(Uri.encodeComponent(c.id));

  @override
  Future<bool?> memoryEnabled(Conversation conversation) async {
    if (!conversation.remote) return null;
    final json = await _getJson(_memory(conversation));
    final on = json['on'];
    return on is bool ? on : null;
  }

  @override
  Future<void> setMemory(Conversation conversation, bool on) async {
    final url = _memory(conversation);
    final res = await _http.put(url,
        headers: _headers(json: true), body: jsonEncode({'on': on}));
    _check(res.statusCode, res.body, url);
  }

  @override
  Future<ContextUsage?> contextUsage(Conversation conversation,
      {bool justAnswered = false}) async {
    if (!conversation.remote) return null;
    // Hermes tags model calls with an opaque scope, not the session id: the
    // proxy learns which scope is ours from a request sent right after our
    // own reply (`bind=1`, infra/llm-proxy.py).
    final url = _contextBase.resolve(Uri.encodeComponent(conversation.id)).replace(
        queryParameters: justAnswered ? {'bind': '1'} : null);
    final res = await _http.get(url, headers: _headers());
    if (res.statusCode == 404) return null; // no turn seen since the proxy started
    _check(res.statusCode, res.body, url);
    final json = jsonDecode(res.body);
    if (json is! Map) return null;
    final used = json['used'], total = json['total'];
    if (used is! int || total is! int || total <= 0) return null;
    return ContextUsage(used, total);
  }

  /// True when the server turned the request away before taking it, so
  /// sending it again cannot duplicate a turn: Caddy's 502/503/504 while the
  /// agent container restarts, or Hermes refusing with `runtime_draining`
  /// (check_api_turn, before admission). A bare 500 may come after the turn
  /// was admitted, so it is not retried.
  static bool _refusedBeforeTaking(int status, String body) =>
      status == 502 || status == 503 || status == 504 ||
      (status == 500 && body.contains('runtime_draining'));

  /// Sends `build()`, retrying on [_refusedBeforeTaking] per [retryDelays].
  /// Returns a 2xx response, or a [okStatuses] one; otherwise throws.
  Future<http.StreamedResponse> _sendRetrying(http.BaseRequest Function() build,
      {Set<int> okStatuses = const {}}) async {
    for (var attempt = 0;; attempt++) {
      final req = build();
      final res = await _http.send(req);
      if ((res.statusCode >= 200 && res.statusCode < 300) ||
          okStatuses.contains(res.statusCode)) {
        return res;
      }
      final body = await res.stream.bytesToString();
      if (attempt < retryDelays.length && _refusedBeforeTaking(res.statusCode, body)) {
        await Future<void>.delayed(retryDelays[attempt]);
        continue;
      }
      _check(res.statusCode, body, req.url);
    }
  }

  Future<void> _create(Conversation c) async {
    final url = _sessions();
    // Hermes titles are unique per profile (400 `invalid_title`), and the
    // title is the first question, so a second "xin chào" chat would never
    // start: number it like Hermes' own lineage titles, then go untitled.
    for (var n = 1;; n++) {
      final title = n == 1 ? c.title : '${c.title} ($n)';
      // 409: already created (e.g. a retry after a dropped response).
      final res = await _sendRetrying(
          () => http.Request('POST', url)
            ..headers.addAll(_headers(json: true))
            ..body = jsonEncode({
              'id': c.id,
              if (n <= _maxTitleTries) 'title': title,
              'source': 'api_server',
            }),
          okStatuses: {400, 409});
      final body = await res.stream.bytesToString();
      if (res.statusCode == 400) {
        if (body.contains('invalid_title') && n <= _maxTitleTries) continue;
        _check(res.statusCode, body, url);
      }
      if (n > 1 && n <= _maxTitleTries) c.title = title;
      c.remote = true;
      return;
    }
  }

  static const _maxTitleTries = 20;

  /// Hermes stores a photo turn as its text plus one line per picture,
  /// `[Image attached at: .../native-inputs/<sha256>/api_<...>.jpg]`, each
  /// followed by a `[screenshot]` replay marker. Splits those off the text and
  /// matches them to the photos this device sent ([SentImages]).
  static (String, List<ImageAttachment?>) splitImageHints(String content) {
    final images = <ImageAttachment?>[];
    final text = content.replaceAllMapped(_imageHint, (m) {
      final hash = m[1];
      images.add(hash == null ? null : SentImages.lookup(hash));
      return '';
    }).trim();
    // Photo sent without a question: Hermes fills in its own English prompt.
    if (images.isNotEmpty && text == _defaultImagePrompt) return ('', images);
    return (text, images);
  }

  static final _imageHint = RegExp(
      r'\s*\[Image attached(?: at)?: [^\]\n]*?(?:/([0-9a-f]{64})/[^\]\n]*)?\](?:\s*\[screenshot[^\]\n]*\])?');
  static const _defaultImagePrompt = 'What do you see in this image?';

  @override
  Stream<ReplyEvent> send(Conversation conversation, String text,
      {List<ImageAttachment> images = const [],
      ThinkingLevel thinking = ThinkingLevel.fallback}) async* {
    if (!conversation.remote) {
      await _create(conversation);
      // Memory turned off before the first message: off before the agent
      // sees it, or the turn would be remembered.
      if (!conversation.memory) {
        try {
          await setMemory(conversation, false);
        } on AuthRequired {
          rethrow;
        } catch (_) {
          throw MemorySwitchFailed();
        }
      }
    }

    // Photos go inline as OpenAI-style content parts; Hermes hands them to the
    // model natively (config: model.supports_vision, llama-server --mmproj).
    final Object message = images.isEmpty
        ? text
        : [
            if (text.isNotEmpty) {'type': 'text', 'text': text},
            for (final img in images)
              {'type': 'image_url', 'image_url': {'url': img.dataUrl}},
          ];
    images.forEach(SentImages.remember);
    final body = jsonEncode({'message': message, 'model_options': thinking.modelOptions});
    final url = _sessions('/${Uri.encodeComponent(conversation.id)}/chat/stream');
    final res = await _sendRetrying(() => http.Request('POST', url)
      ..headers.addAll(_headers(json: true, sse: true))
      ..body = body);

    // Hermes session SSE: `event: <name>` + `data: <json>` frames, always
    // ending with `done` (sent from a finally block, failed runs included).
    // Anything else ending the stream means the reply was cut short.
    var event = '';
    var gotText = false;
    var failure = '';
    final seenCalls = <String>{};
    // Hermes sends a `: keepalive` line every 10 s while the agent works, so
    // a silent stream means the turn is stuck: give up instead of spinning.
    final lines = res.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .timeout(idleTimeout, onTimeout: (sink) {
      sink.addError(ReplyInterrupted('no data for ${idleTimeout.inSeconds} s'));
      sink.close();
    });
    try {
      await for (final line in lines) {
        if (line.startsWith('event:')) {
          event = line.substring(6).trim();
          continue;
        }
        if (!line.startsWith('data:')) continue;
        final Object? data;
        try {
          data = jsonDecode(line.substring(5).trim());
        } catch (_) {
          continue;
        }
        if (data is! Map) continue;
        switch (event) {
          case 'assistant.delta':
            final d = data['delta'];
            if (d is String && d.isNotEmpty) {
              gotText = true;
              yield ReplyText(d);
            }
          case 'assistant.completed':
            // Models that don't stream deltas only deliver the final text here.
            final content = data['content'];
            if (!gotText && content is String && content.isNotEmpty) {
              gotText = true;
              yield ReplyText(content);
            }
          case 'tool.progress':
            // The model's thinking, as a (possibly shortened) finished block.
            final d = data['delta'];
            if (data['tool_name'] == '_thinking' && d is String && d.trim().isNotEmpty) {
              yield ReplyThinking(d.trim());
            }
          case 'tool.started':
            final name = data['tool_name'], args = data['args'], preview = data['preview'];
            if (name is String && name.isNotEmpty) {
              yield ReplyToolStarted(name,
                  args: args is Map ? args.cast<String, dynamic>() : const {},
                  preview: preview is String ? preview : null);
            }
          case 'tool.completed' || 'tool.failed':
            final name = data['tool_name'];
            if (name is String && name.isNotEmpty) {
              yield ReplyToolEnded(name, failed: event == 'tool.failed');
              if (event == 'tool.completed' && ReplyStep.tool(name).isSearch) {
                final found = await _storedSources(conversation, name, seenCalls);
                if (found != null) yield ReplyToolSources(name, found);
              }
            }
          case 'run.completed':
            // This turn's rows, with full thinking text and tool results.
            final rows = data['messages'];
            if (rows is List) {
              final steps = StepCollector();
              rows.whereType<Map>().forEach(steps.add);
              final all = steps.take();
              if (all.isNotEmpty) yield ReplyTranscript(all);
            }
          case 'error':
            failure = '${data['message'] ?? 'lỗi máy chủ'}';
          case 'run.failed' || 'run.cancelled':
            if (failure.isEmpty) failure = event;
          case 'done':
            if (failure.isNotEmpty) throw ReplyInterrupted(failure);
            if (!gotText) throw ReplyInterrupted('empty reply');
            return;
        }
      }
    } on http.ClientException catch (e) {
      throw ReplyInterrupted(e.message);
    }
    throw ReplyInterrupted(failure.isEmpty ? 'stream closed before done' : failure);
  }
}
