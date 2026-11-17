import 'dart:convert';

/// What the agent did before (or while) answering: a block of model
/// thinking, or one tool call (web search, memory, an MCP tool, ...).
enum StepKind { thinking, tool }

enum StepStatus { running, done, failed }

/// A web page the agent found or read.
class WebSource {
  const WebSource({required this.url, this.title = ''});
  final String url;
  final String title;

  /// "vnexpress.net" for "https://www.vnexpress.net/a/b".
  String get host {
    final h = Uri.tryParse(url)?.host ?? '';
    if (h.isEmpty) return url;
    return h.startsWith('www.') ? h.substring(4) : h;
  }
}

class ReplyStep {
  ReplyStep.thinking(this.text)
      : kind = StepKind.thinking,
        tool = '',
        args = const {},
        preview = null,
        callId = null,
        status = StepStatus.done;

  ReplyStep.tool(this.tool,
      {this.args = const {}, this.preview, this.callId, this.status = StepStatus.running})
      : kind = StepKind.tool,
        text = '';

  final StepKind kind;

  /// Thinking only: the model's reasoning text.
  String text;

  /// Tool only: Hermes tool name (`web_search`, `memory`, `mcp_...`).
  final String tool;
  final Map<String, dynamic> args;

  /// Tool only: the server's one-line summary of the arguments.
  final String? preview;
  final String? callId;
  StepStatus status;

  /// id → title of the objects this step's result named (a task list, a
  /// task...), and, on every step of a turn, of all the turn's results: the
  /// arguments only carry opaque ids.
  Map<String, String> names = {};

  /// Pages a web tool returned (search hits, pages read).
  List<WebSource> sources = const [];

  /// A web search: Hermes' own `web_search`, or an MCP one such as
  /// `mcp_research_search_web` (mcp_servers/research).
  bool get isSearch => tool.endsWith('web_search') || tool.endsWith('search_web');

  /// Reading given pages: `web_extract`, `mcp_research_read_page`.
  bool get isRead => tool.endsWith('web_extract') || tool.endsWith('read_page');

  bool get isWeb => isSearch || isRead;

  /// What the step is, in the app's language.
  String get label {
    if (kind == StepKind.thinking) return 'Suy nghĩ';
    if (isSearch) return status == StepStatus.running ? 'Tìm trên web' : 'Đã tìm trên web';
    if (isRead) return status == StepStatus.running ? 'Đọc trang web' : 'Đã đọc trang web';
    switch (tool) {
      case 'session_search':
        return 'Tìm lại hội thoại cũ';
      case 'memory':
        return args['target'] == 'user' ? 'Cập nhật hồ sơ' : 'Ghi sổ tay';
      case 'todo':
        return 'Danh sách việc';
      case 'tool_search':
        return 'Tìm công cụ';
    }
    if (tool.startsWith('cronjob')) return 'Hẹn giờ';
    if (tool.startsWith('browser_')) return 'Dùng trình duyệt';
    // MCP and anything else: "mcp_calendar_list_events" → "calendar list events".
    final name = tool.replaceFirst(RegExp(r'^mcp_+'), '').replaceAll('_', ' ').trim();
    return name.isEmpty ? 'Dùng công cụ' : 'Dùng công cụ: $name';
  }

  /// The argument worth showing next to [label] (search query, saved note).
  String? get detail {
    if (kind == StepKind.thinking) return null;
    if (isRead) return null; // the pages are listed as sources
    for (final key in _detailKeys) {
      final v = args[key];
      if (v is String && v.trim().isNotEmpty) return _oneLine(v);
    }
    final p = preview?.trim();
    return p == null || p.isEmpty ? null : _oneLine(p);
  }

  static const _detailKeys = ['query', 'question', 'content', 'prompt', 'name', 'title'];

  /// The remaining arguments as "key: value" lines, so a tool call shows what
  /// it was asked (`find tasklists` → `title: Work`). Long values are cut.
  List<String> get params {
    if (kind == StepKind.thinking) return const [];
    final shown = _detailKeys.firstWhere(
      (k) => args[k] is String && (args[k] as String).trim().isNotEmpty,
      orElse: () => '',
    );
    return [
      for (final e in args.entries)
        if (e.key != shown && e.value != null && '${e.value}'.trim().isNotEmpty)
          '${e.key}: ${_cut(_oneLine(_named(e.value)))}',
    ];
  }

  String _named(Object? v) {
    if (v is String) {
      final n = names[v];
      return n == null ? v : '$n ($v)';
    }
    return jsonEncode(v);
  }

  static void _harvest(Object? node, Map<String, String> out) {
    if (node is String) {
      final t = node.trim();
      if (t.startsWith('{') || t.startsWith('[')) {
        try {
          _harvest(jsonDecode(t), out);
        } catch (_) {}
      }
    } else if (node is List) {
      for (final e in node) {
        _harvest(e, out);
      }
    } else if (node is Map) {
      final id = node['id'], title = node['title'];
      if (id is String && title is String && title.isNotEmpty) out[id] = title;
      for (final v in node.values) {
        _harvest(v, out);
      }
    }
  }

  static String _cut(String s) => s.length <= 120 ? s : '${s.substring(0, 120)}…';

  static String _oneLine(String s) => s.replaceAll(RegExp(r'\s+'), ' ').trim();

  /// Fills [sources] and [status] from the tool's result text (JSON for the
  /// built-in tools). Unknown shapes just mark the step done.
  void applyResult(Object? content) {
    status = StepStatus.done;
    Object? json;
    var text = '';
    if (content is String) {
      text = content;
      var t = content.trim();
      // Hermes wraps an MCP tool's result:
      // <untrusted_tool_result source="...">\n(a warning)\n\n{json}\n</untrusted_tool_result>
      if (t.startsWith('<untrusted_tool_result')) {
        final end = t.lastIndexOf('</untrusted_tool_result>');
        if (end > 0) t = t.substring(0, end);
        final start = t.indexOf(RegExp(r'\n\s*[{\[]'));
        t = (start >= 0 ? t.substring(start) : t.substring(t.indexOf('>') + 1)).trim();
        text = t;
      }
      if (t.startsWith('{') || t.startsWith('[')) {
        try {
          json = jsonDecode(t);
        } catch (_) {}
      }
    } else {
      json = content;
    }
    if (json != null) _harvest(json, names);
    if (json is Map) {
      // An MCP tool's text may come wrapped: {"result": "..."}.
      for (final key in const ['result', 'content', 'text', 'output']) {
        if (json[key] is String) text = json[key] as String;
      }
      if (json['success'] == false || (json['error'] is String && json['results'] == null)) {
        status = StepStatus.failed;
      }
      if (isWeb) {
        // web_search: {data: {web: [{title, url}]}}; web_extract: {results: [{url, title}]}.
        final data = json['data'];
        final found = _sourcesOf(data is Map ? data['web'] : null) + _sourcesOf(json['results']);
        if (found.isNotEmpty) sources = found;
      }
    }
    if (isWeb && sources.isEmpty) sources = _listedSources(text);
    if (sources.isEmpty) sources = _argSources();
  }

  /// A page-reading tool names its pages in the arguments, known before any
  /// result.
  List<WebSource> _argSources() {
    if (!isRead) return const [];
    final urls = args['urls'] ?? [args['url']];
    if (urls is! List) return const [];
    return [
      for (final u in urls)
        if (u is String && u.isNotEmpty) WebSource(url: u),
    ];
  }

  /// The research MCP server ends its report with a source list, one per
  /// line: `[1] Page title - https://...` (mcp_servers/research/loop.py).
  static final _listed = RegExp(r'^\s*\[\d+\]\s+(.*?)\s+-\s+(https?://\S+)\s*$', multiLine: true);

  static List<WebSource> _listedSources(String text) {
    final seen = <String>{};
    return [
      for (final m in _listed.allMatches(text))
        if (seen.add(m[2]!)) WebSource(url: m[2]!, title: m[1]!.trim()),
    ];
  }

  static List<WebSource> _sourcesOf(Object? list) {
    if (list is! List) return const [];
    final seen = <String>{};
    return [
      for (final e in list)
        if (e is Map && e['url'] is String && (e['url'] as String).isNotEmpty && seen.add(e['url'] as String))
          WebSource(url: e['url'] as String, title: e['title'] is String ? (e['title'] as String).trim() : ''),
    ];
  }
}

/// Turns Hermes transcript rows (assistant rows with `reasoning` /
/// `tool_calls`, `tool` rows with results) into [ReplyStep]s, in order.
/// Used for stored history (`GET .../messages`) and for the per-turn
/// transcript a live reply ends with (`run.completed.messages`).
class StepCollector {
  final _steps = <ReplyStep>[];
  final _byCallId = <String, ReplyStep>{};

  /// Thinking of an assistant row; it comes before the row's text.
  void addThinking(Map<dynamic, dynamic> m) {
    final r = m['reasoning'] ?? m['reasoning_content'];
    if (r is String && r.trim().isNotEmpty) _steps.add(ReplyStep.thinking(r.trim()));
  }

  /// Tool calls of an assistant row; they run after the row's text.
  void addCalls(Map<dynamic, dynamic> m) {
    var calls = m['tool_calls'];
    if (calls is String) {
      try {
        calls = jsonDecode(calls);
      } catch (_) {}
    }
    if (calls is! List) return;
    for (final call in calls) {
      if (call is! Map) continue;
      final fn = call['function'];
      final name = (fn is Map ? fn['name'] : null) ?? call['name'];
      if (name is! String || name.isEmpty) continue;
      Object? args = (fn is Map ? fn['arguments'] : null) ?? call['arguments'] ?? call['args'];
      if (args is String) {
        try {
          args = jsonDecode(args);
        } catch (_) {}
      }
      final id = call['id'] ?? call['call_id'];
      // A call with no result row (history cut, turn interrupted) is over.
      final step = ReplyStep.tool(name,
          args: args is Map ? args.cast<String, dynamic>() : const {},
          callId: id is String ? id : null,
          status: StepStatus.done);
      step.sources = step._argSources();
      _steps.add(step);
      if (id is String) _byCallId[id] = step;
    }
  }

  /// Result row of an earlier tool call.
  void addTool(Map<dynamic, dynamic> m) {
    final id = m['tool_call_id'];
    final step = id is String ? _byCallId[id] : null;
    step?.applyResult(m['content']);
  }

  /// Adds any transcript row; other roles are ignored.
  void add(Map<dynamic, dynamic> m) {
    if (m['role'] == 'assistant') {
      addThinking(m);
      addCalls(m);
    }
    if (m['role'] == 'tool') addTool(m);
  }

  /// The steps collected so far; the collector starts over.
  List<ReplyStep> take() {
    final out = List<ReplyStep>.of(_steps);
    final all = <String, String>{for (final s in out) ...s.names};
    for (final s in out) {
      s.names = all;
    }
    _steps.clear();
    _byCallId.clear();
    return out;
  }
}

/// One piece of a streamed reply.
sealed class ReplyEvent {
  const ReplyEvent();
}

/// Answer text to append.
class ReplyText extends ReplyEvent {
  const ReplyText(this.text);
  final String text;
}

/// A block of model thinking.
class ReplyThinking extends ReplyEvent {
  const ReplyThinking(this.text);
  final String text;
}

class ReplyToolStarted extends ReplyEvent {
  const ReplyToolStarted(this.tool, {this.args = const {}, this.preview});
  final String tool;
  final Map<String, dynamic> args;
  final String? preview;
}

class ReplyToolEnded extends ReplyEvent {
  const ReplyToolEnded(this.tool, {this.failed = false});
  final String tool;
  final bool failed;
}

/// The pages a finished web tool returned, read from the session's stored
/// rows while the turn still runs (the stream itself carries no results).
class ReplyToolSources extends ReplyEvent {
  const ReplyToolSources(this.tool, this.sources);
  final String tool;
  final List<WebSource> sources;
}

/// The turn's full step list, replacing what the live events built (it has
/// the complete thinking text and each tool's results).
class ReplyTranscript extends ReplyEvent {
  const ReplyTranscript(this.steps);
  final List<ReplyStep> steps;
}

extension ReplyEventStream on Stream<ReplyEvent> {
  /// Only the answer text.
  Stream<String> get text => where((e) => e is ReplyText).map((e) => (e as ReplyText).text);
}
