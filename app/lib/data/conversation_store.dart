import 'dart:async';

import 'package:flutter/foundation.dart';

import 'assistant_client.dart';
import 'hermes_client.dart';
import 'models.dart';

/// In-memory app state: conversation list + the one in-flight reply.
/// The server is the source of truth; [load] re-syncs (on start, on resume,
/// when returning to the list) so every device shows the same history.
class ConversationStore extends ChangeNotifier {
  ConversationStore(this._client,
      {ThinkingLevel thinking = ThinkingLevel.fallback, this.onThinkingChanged})
      // ignore: prefer_initializing_formals — keeps the public parameter name.
      : _thinking = thinking;

  final AssistantClient _client;

  /// Thinking level for the next messages (all conversations); persisted by
  /// [onThinkingChanged] (LocalStore in the real app).
  ThinkingLevel _thinking;
  ThinkingLevel get thinking => _thinking;
  final void Function(ThinkingLevel)? onThinkingChanged;

  void setThinking(ThinkingLevel level) {
    if (level == _thinking) return;
    _thinking = level;
    onThinkingChanged?.call(level);
    notifyListeners();
  }
  final List<Conversation> _items = [];
  bool loading = true;

  StreamSubscription<String>? _sub;
  String? streamingId;
  bool awaitingFirstToken = false;

  /// The in-flight reply and when its question was sent, for the
  /// response-time readout.
  Message? _reply;
  DateTime? _replyStartedAt;
  DateTime? get replyStartedAt => _replyStartedAt;

  /// Set when the server rejected the API key; the app root shows the
  /// connect screen while this is true.
  bool authError = false;

  List<Conversation> get items =>
      List.unmodifiable([..._items]..sort((a, b) => b.updatedAt.compareTo(a.updatedAt)));

  /// Fetches the list and merges it into the existing objects, so a chat
  /// screen holding a [Conversation] keeps seeing the same instance.
  Future<void> load() async {
    try {
      final fresh = await _client.listConversations();
      final byId = {for (final c in _items) c.id: c};
      final keep = <Conversation>[];
      for (final f in fresh) {
        final old = byId.remove(f.id);
        if (old == null) {
          keep.add(f);
          continue;
        }
        // Another device added turns: refetch the transcript when opened.
        if (f.updatedAt.isAfter(old.updatedAt) && old.id != streamingId) {
          old.loaded = f.loaded;
        }
        old
          ..title = f.title
          ..summary = f.summary
          ..remote = true;
        if (f.updatedAt.isAfter(old.updatedAt)) old.updatedAt = f.updatedAt;
        keep.add(old);
      }
      // Local-only (not yet sent) or mid-stream conversations stay.
      keep.addAll(byId.values.where((c) => !c.remote || c.id == streamingId));
      _items
        ..clear()
        ..addAll(keep);
    } on AuthRequired {
      authError = true;
    } catch (_) {
      // Offline / server down: keep what we have.
    }
    loading = false;
    notifyListeners();
  }

  final _fetching = <String>{};

  /// Fetches [c]'s transcript when not loaded yet (or always with [force]);
  /// the cached messages stay on screen meanwhile.
  Future<void> open(Conversation c, {bool force = false}) async {
    if (!c.remote || c.id == streamingId || _fetching.contains(c.id)) return;
    if (c.loaded && !force) return;
    _fetching.add(c.id);
    try {
      final msgs = await _client.loadMessages(c);
      if (c.id == streamingId) return; // a send started meanwhile
      c.messages
        ..clear()
        ..addAll(msgs);
      c.loaded = true;
    } on AuthRequired {
      authError = true;
    } catch (_) {
      c.loaded = true; // offline: show what we have instead of refetch loops
    } finally {
      _fetching.remove(c.id);
    }
    notifyListeners();
  }

  Conversation create() => Conversation(
        id: 'pa_${DateTime.now().microsecondsSinceEpoch}',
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
    final asked = DateTime.now();
    c.messages.add(Message(role: Role.user, text: text, at: asked));
    final reply = Message(role: Role.assistant, text: '');
    _replyStartedAt = asked;
    _reply = reply;
    c.messages.add(reply);
    c.updatedAt = DateTime.now();
    streamingId = c.id;
    awaitingFirstToken = true;
    notifyListeners();

    _sub = _client.send(c, text, thinking: _thinking).listen(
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

  /// Removes [c] right away, then deletes it on the server; puts it back if
  /// that fails, so nothing silently reappears on the next sync.
  Future<bool> delete(Conversation c) async {
    if (streamingId == c.id) stop();
    final removed = _items.remove(c);
    notifyListeners();
    try {
      await _client.deleteConversation(c);
      return true;
    } on AuthRequired {
      authError = true;
    } catch (_) {}
    if (removed && !_items.contains(c)) _items.add(c);
    notifyListeners();
    return false;
  }

  void _finish() {
    final reply = _reply, started = _replyStartedAt;
    if (reply != null && started != null && reply.text.trim().isNotEmpty) {
      reply.responseTime = DateTime.now().difference(started);
    }
    _reply = null;
    _replyStartedAt = null;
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
