import 'dart:async';

import 'package:flutter/foundation.dart';

import 'assistant_client.dart';
import 'hermes_client.dart';
import 'models.dart';

/// In-memory app state: conversation list + the one in-flight reply.
class ConversationStore extends ChangeNotifier {
  ConversationStore(this._client);

  final AssistantClient _client;
  final List<Conversation> _items = [];
  bool loading = true;

  StreamSubscription<String>? _sub;
  String? streamingId;
  bool awaitingFirstToken = false;

  /// Set when the server rejected the API key; the app root shows the
  /// connect screen while this is true.
  bool authError = false;

  List<Conversation> get items =>
      List.unmodifiable([..._items]..sort((a, b) => b.updatedAt.compareTo(a.updatedAt)));

  Future<void> load() async {
    _items
      ..clear()
      ..addAll(await _client.listConversations());
    loading = false;
    notifyListeners();
  }

  Conversation create() => Conversation(
        id: DateTime.now().microsecondsSinceEpoch.toString(),
        title: 'Hội thoại mới',
        updatedAt: DateTime.now(),
      );

  bool isStreaming(Conversation c) => streamingId == c.id;

  void send(Conversation c, String text) {
    if (streamingId != null) return;
    if (!_items.contains(c)) {
      c.title = _titleFrom(text);
      _items.add(c);
    }
    c.messages.add(Message(role: Role.user, text: text));
    final reply = Message(role: Role.assistant, text: '');
    c.messages.add(reply);
    c.updatedAt = DateTime.now();
    streamingId = c.id;
    awaitingFirstToken = true;
    notifyListeners();

    _sub = _client.send(c, text).listen(
      (chunk) {
        awaitingFirstToken = false;
        reply.text += chunk;
        notifyListeners();
      },
      onDone: _finish,
      onError: (Object e) {
        if (e is AuthRequired) {
          authError = true;
          reply.text = 'API key không hợp lệ hoặc chưa nhập. Hãy nhập lại key.';
        } else if (reply.text.isEmpty) {
          reply.text = 'Không kết nối được tới trợ lý.';
        }
        _finish();
      },
    );
  }

  void stop() {
    _sub?.cancel();
    final c = _items.where((c) => c.id == streamingId).firstOrNull;
    if (c != null && c.messages.last.text.trim().isEmpty) c.messages.removeLast();
    _finish();
  }

  void clearAuthError() {
    authError = false;
    notifyListeners();
  }

  void _finish() {
    _client.saveConversations(_items);
    _sub = null;
    streamingId = null;
    awaitingFirstToken = false;
    notifyListeners();
  }

  static String _titleFrom(String text) {
    final t = text.trim();
    if (t.length <= 32) return t;
    return '${t.substring(0, 32).trimRight()}…';
  }

  @override
  void dispose() {
    _sub?.cancel();
    super.dispose();
  }
}
