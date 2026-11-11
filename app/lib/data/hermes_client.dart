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

/// Talks to Hermes Agent's API server, reached same-origin via the `/api`
/// prefix (Caddy strips it and proxies to 127.0.0.1:8642).
///
/// Conversations live server-side as Hermes sessions (`/api/sessions`, in
/// ~/.hermes/state.db), so the web app, the iPhone PWA and any other client
/// share one history. Only the API key is kept on-device ([LocalStore]).
class HermesAssistantClient extends AssistantClient {
  HermesAssistantClient(this._local, {Uri? base})
      : _base = base ?? Uri.base.resolve('/api/');

  final LocalStore _local;
  final Uri _base;
  final _http = http.Client();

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
                : (s['preview'] as String? ?? 'Hội thoại'),
            updatedAt: _time(s['last_active'] ?? s['started_at']),
            summary: s['preview'] as String? ?? '',
            remote: true,
            loaded: false,
          ),
    ];
  }

  @override
  Future<List<Message>> loadMessages(Conversation conversation) async {
    if (!conversation.remote) return conversation.messages;
    final json = await _getJson(_sessions('/${Uri.encodeComponent(conversation.id)}/messages')
        .replace(queryParameters: {'limit': '500', 'order': 'latest'}));
    final out = <Message>[];
    DateTime? askedAt;
    for (final m in (json['data'] as List).cast<Map<String, dynamic>>()) {
      final role = switch (m['role']) {
        'user' => Role.user,
        'assistant' => Role.assistant,
        _ => null,
      };
      final content = m['content'];
      // Skip tool calls/results, session metadata and interrupted turns.
      if (role == null || content is! String || content.trim().isEmpty) continue;
      if (m['display_kind'] == 'failed_turn') continue;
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
      out.add(Message(role: role, text: content, at: at, responseTime: took));
    }
    return out;
  }

  @override
  Future<void> deleteConversation(Conversation conversation) async {
    if (!conversation.remote) return;
    final url = _sessions('/${Uri.encodeComponent(conversation.id)}');
    final res = await _http.delete(url, headers: _headers());
    if (res.statusCode == 404) return; // already gone (another device)
    _check(res.statusCode, res.body, url);
  }

  Future<void> _create(Conversation c) async {
    final url = _sessions();
    final res = await _http.post(url,
        headers: _headers(json: true),
        body: jsonEncode({'id': c.id, 'title': c.title, 'source': 'api_server'}));
    // 409: already created (e.g. a retry after a dropped response).
    if (res.statusCode != 409) _check(res.statusCode, res.body, url);
    c.remote = true;
  }

  @override
  Stream<String> send(Conversation conversation, String text,
      {ThinkingLevel thinking = ThinkingLevel.fallback}) async* {
    if (!conversation.remote) await _create(conversation);

    final url = _sessions('/${Uri.encodeComponent(conversation.id)}/chat/stream');
    final req = http.Request('POST', url)
      ..headers.addAll(_headers(json: true, sse: true))
      ..body = jsonEncode({'message': text, 'model_options': thinking.modelOptions});

    final res = await _http.send(req);
    if (res.statusCode != 200) {
      _check(res.statusCode, await res.stream.bytesToString(), url);
    }

    // Hermes session SSE: `event: <name>` + `data: <json>` frames.
    var event = '';
    var streamed = false;
    final lines = res.stream.transform(utf8.decoder).transform(const LineSplitter());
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
            streamed = true;
            yield d;
          }
        case 'assistant.completed':
          // Models that don't stream deltas only deliver the final text here.
          final content = data['content'];
          if (!streamed && content is String && content.isNotEmpty) yield content;
        case 'error':
          throw http.ClientException('${data['message'] ?? 'Lỗi máy chủ'}', url);
        case 'done':
          return;
      }
    }
  }
}
