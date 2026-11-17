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
      {ThinkingLevel thinking = ThinkingLevel.fallback,
      this.onThinkingChanged,
      this.reconcileDelays = defaultReconcileDelays})
      // ignore: prefer_initializing_formals — keeps the public parameter name.
      : _thinking = thinking;

  final AssistantClient _client;

  /// Waits between transcript checks after a reply stream was cut. The
  /// agent keeps working server-side (iOS drops a backgrounded PWA's
  /// connection mid-turn; a slow photo turn takes ~40 s), so the answer
  /// usually lands a little later: ~3.5 min of checks in all.
  final List<Duration> reconcileDelays;
  static const defaultReconcileDelays = [
    Duration(seconds: 3),
    Duration(seconds: 5),
    Duration(seconds: 10),
    Duration(seconds: 15),
    Duration(seconds: 20),
    Duration(seconds: 30),
    Duration(seconds: 30),
    Duration(seconds: 30),
    Duration(seconds: 30),
    Duration(seconds: 30),
  ];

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

  StreamSubscription<ReplyEvent>? _sub;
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

  /// True while a transcript refetch after a cut-short reply is running.
  bool refreshing = false;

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
    refreshContext(c);
    _refreshMemory(c);
  }

  /// Reads [c]'s memory switch from the server (another device may have
  /// flipped it). Failures keep what the screen shows.
  Future<void> _refreshMemory(Conversation c) async {
    try {
      final on = await _client.memoryEnabled(c);
      if (on == null || on == c.memory) return;
      c.memory = on;
      notifyListeners();
    } catch (_) {}
  }

  /// Turns long-term memory (mem0) on/off for [c] from now on. A conversation
  /// not sent yet keeps it locally until its first message. Returns false
  /// (and puts the switch back) when the server could not be told.
  Future<bool> setMemory(Conversation c, bool on) async {
    if (c.memory == on) return true;
    c.memory = on;
    notifyListeners();
    if (!c.remote) return true;
    try {
      await _client.setMemory(c, on);
      return true;
    } on AuthRequired {
      authError = true;
    } catch (_) {}
    c.memory = !on;
    notifyListeners();
    return false;
  }

  /// Re-reads how full [c]'s context is (after a turn, on open). Failures
  /// keep the last value: the gauge is a hint, never an error.
  Future<void> refreshContext(Conversation c, {bool justAnswered = false}) async {
    try {
      final usage = await _client.contextUsage(c, justAnswered: justAnswered);
      if (usage == null || usage == c.context) return;
      c.context = usage;
      notifyListeners();
    } catch (_) {}
  }

  Conversation create() => Conversation(
        id: 'pa_${DateTime.now().microsecondsSinceEpoch}',
        title: 'Hội thoại mới',
        updatedAt: DateTime.now(),
      );

  bool isStreaming(Conversation c) => streamingId == c.id;

  void send(Conversation c, String text, {List<ImageAttachment> images = const []}) {
    if (streamingId != null) return;
    if (text.trim().isEmpty && images.isEmpty) return;
    if (!_items.contains(c)) {
      c.title = text.trim().isEmpty ? 'Ảnh' : _titleFrom(text);
      _items.add(c);
    }
    final asked = DateTime.now();
    c.messages.add(Message(role: Role.user, text: text, at: asked, images: images));
    final reply = Message(role: Role.assistant, text: '');
    _replyStartedAt = asked;
    _reply = reply;
    c.messages.add(reply);
    c.updatedAt = DateTime.now();
    streamingId = c.id;
    awaitingFirstToken = true;
    notifyListeners();

    _sub = _client.send(c, text, images: images, thinking: _thinking).listen(
      (event) {
        switch (event) {
          case ReplyText(:final text):
            awaitingFirstToken = false;
            reply.text += text;
          case ReplyThinking(:final text):
            reply.steps.add(ReplyStep.thinking(text));
          case ReplyToolStarted(:final tool, :final args, :final preview):
            final step = ReplyStep.tool(tool, args: args, preview: preview);
            if (step.isRead) step.applyResult(null); // lists the pages
            step.status = StepStatus.running;
            reply.steps.add(step);
          case ReplyToolEnded(:final tool, :final failed):
            // No call id on the wire: the oldest running call of that tool.
            final step = reply.steps
                .where((s) => s.tool == tool && s.status == StepStatus.running)
                .firstOrNull;
            step?.status = failed ? StepStatus.failed : StepStatus.done;
          case ReplyToolSources(:final tool, :final sources):
            final step = reply.steps
                .where((s) => s.tool == tool && s.sources.isEmpty && s.status != StepStatus.running)
                .firstOrNull;
            step?.sources = sources;
          case ReplyTranscript(:final steps):
            reply.steps = steps;
        }
        notifyListeners();
      },
      onDone: () {
        _finish();
        refreshContext(c, justAnswered: true);
      },
      onError: (Object e) {
        if (e is AuthRequired) {
          authError = true;
          reply.text = 'API key không hợp lệ hoặc chưa nhập. Hãy nhập lại key.';
          _finish();
          return;
        }
        if (e is MemorySwitchFailed) {
          // Created, but nothing sent: memory stays on there.
          c.memory = true;
          reply.text = 'Không tắt được bộ nhớ nên tin nhắn chưa được gửi. '
              'Tắt lại bộ nhớ rồi gửi lại nhé.';
          _finish();
          return;
        }
        final cut = e is ReplyInterrupted;
        final partial = reply.text.trimRight();
        final String failed;
        if (partial.isEmpty) {
          failed = cut
              ? 'Câu trả lời bị ngắt trước khi tới. Hãy gửi lại.'
              : 'Không kết nối được tới trợ lý.';
        } else {
          failed = '$partial\n\n— Câu trả lời bị ngắt giữa chừng.';
        }
        // The agent keeps running when only the stream died, and stores
        // the finished turn: fetch it instead of trusting the stub.
        if (c.remote) {
          refreshing = true;
          reply.text = partial.isEmpty
              ? 'Kết nối bị ngắt — đang lấy câu trả lời từ máy chủ…'
              : '$partial\n\n— Kết nối bị ngắt, đang lấy phần còn lại…';
          _finish();
          _reconcile(c, text, reply, failed);
        } else {
          reply.text = failed;
          _finish();
        }
      },
    );
  }

  /// Polls the server ([reconcileDelays]) until it holds a complete answer to
  /// [question], then shows its transcript. Gives up when a new message is
  /// sent in [c] or the delays run out: [reply] then gets the [failed] notice
  /// and [c] is refetched on the next open.
  Future<void> _reconcile(
      Conversation c, String question, Message reply, String failed) async {
    var done = false;
    try {
      for (var i = 0;; i++) {
        try {
          final msgs = await _client.loadMessages(c);
          if (streamingId == c.id || c.messages.lastOrNull != reply) return;
          final answered = msgs.length >= 2 &&
              msgs.last.role == Role.assistant &&
              msgs.last.text.trim().isNotEmpty &&
              msgs[msgs.length - 2].role == Role.user &&
              msgs[msgs.length - 2].text.trim() == question.trim();
          if (answered) {
            c.messages
              ..clear()
              ..addAll(msgs);
            c.loaded = true;
            done = true;
            refreshContext(c);
            return;
          }
        } on AuthRequired {
          authError = true;
          return;
        } catch (_) {
          // Offline for a moment: keep trying.
        }
        if (i >= reconcileDelays.length) return;
        await Future<void>.delayed(reconcileDelays[i]);
        if (streamingId == c.id || c.messages.lastOrNull != reply) return;
      }
    } finally {
      if (!done) {
        if (c.messages.isNotEmpty && c.messages.last == reply) reply.text = failed;
        c.loaded = false;
      }
      refreshing = false;
      notifyListeners();
    }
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
    // Stopped or cut mid-tool: nothing is running any more.
    for (final s in reply?.steps ?? const <ReplyStep>[]) {
      if (s.status == StepStatus.running) s.status = StepStatus.done;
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
