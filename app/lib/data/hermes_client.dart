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

/// Talks to Hermes Agent's OpenAI-compatible API server, reached same-origin
/// via the `/api` prefix (Caddy strips it and proxies to 127.0.0.1:8642).
/// Conversations are kept on-device in [LocalStore].
class HermesAssistantClient extends AssistantClient {
  HermesAssistantClient(this._local, {Uri? base})
      : _base = base ?? Uri.base.resolve('/api/');

  final LocalStore _local;
  final Uri _base;
  final _http = http.Client();

  @override
  Future<List<Conversation>> listConversations() async =>
      _local.loadConversations();

  @override
  Future<void> saveConversations(List<Conversation> items) =>
      _local.saveConversations(items);

  @override
  Stream<String> send(Conversation conversation, String text) async* {
    final key = _local.apiKey;
    if (key == null) throw AuthRequired();

    // The store has already appended the user turn and an empty assistant
    // placeholder; send everything except that placeholder.
    final history = [
      for (final m in conversation.messages)
        if (m.text.trim().isNotEmpty)
          {'role': m.role == Role.user ? 'user' : 'assistant', 'content': m.text},
    ];

    final req = http.Request('POST', _base.resolve('v1/chat/completions'))
      ..headers.addAll({
        'Authorization': 'Bearer $key',
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        // Free ngrok shows an HTML interstitial to browsers without this.
        'ngrok-skip-browser-warning': '1',
      })
      ..body = jsonEncode({'model': 'hermes-agent', 'stream': true, 'messages': history});

    final res = await _http.send(req);
    // Only 401 means a bad key; Hermes also answers 403 for a disallowed
    // browser Origin (API_SERVER_CORS_ORIGINS), which is a server config issue.
    if (res.statusCode == 401) throw AuthRequired();
    if (res.statusCode != 200) {
      final body = await res.stream.bytesToString();
      throw http.ClientException('HTTP ${res.statusCode}: $body', req.url);
    }

    final lines = res.stream.transform(utf8.decoder).transform(const LineSplitter());
    await for (final line in lines) {
      if (!line.startsWith('data:')) continue;
      final data = line.substring(5).trim();
      if (data == '[DONE]') break;
      if (data.isEmpty) continue;
      final Object? json;
      try {
        json = jsonDecode(data);
      } catch (_) {
        continue;
      }
      if (json is! Map) continue;
      final choices = json['choices'];
      if (choices is! List || choices.isEmpty) continue;
      final delta = (choices.first as Map)['delta'];
      final content = delta is Map ? delta['content'] : null;
      if (content is String && content.isNotEmpty) yield content;
    }
  }
}
