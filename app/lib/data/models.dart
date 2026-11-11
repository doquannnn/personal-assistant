enum Role { user, assistant }

/// How much the model may "think" before answering. Sent to Hermes as
/// `model_options.reasoning`; infra/llm-proxy.py turns the effort into a
/// thinking on/off switch plus a token budget for the local model.
enum ThinkingLevel {
  off('none', 'Tắt', 'Trả lời ngay, nhanh nhất'),
  auto('minimal', 'Tự động', 'Câu đơn giản trả lời ngay, câu khó thì nghĩ thêm'),
  low('low', 'Thấp', 'Nghĩ ngắn trước khi trả lời'),
  medium('medium', 'Vừa', 'Nghĩ kỹ hơn, chậm hơn'),
  high('high', 'Cao', 'Nghĩ không giới hạn, chậm nhất');

  const ThinkingLevel(this.effort, this.label, this.hint);

  /// Hermes reasoning effort for this level (see llm-proxy.py for the mapping).
  final String effort;
  final String label;
  final String hint;

  static const fallback = ThinkingLevel.auto;

  static ThinkingLevel parse(String? name) =>
      values.where((l) => l.name == name).firstOrNull ?? fallback;

  /// Request body fragment for Hermes' API server.
  Map<String, Object> get modelOptions => {
        'reasoning': this == off ? {'enabled': false} : {'enabled': true, 'effort': effort},
      };
}

class Message {
  Message({required this.role, required this.text, DateTime? at, this.responseTime})
      : at = at ?? DateTime.now();

  final Role role;
  String text; // mutable while streaming
  final DateTime at;

  /// Assistant only: how long the reply took, from send to the last token.
  /// Null while streaming, or when the server didn't give enough timestamps.
  Duration? responseTime;
}

class Conversation {
  Conversation({
    required this.id,
    required this.title,
    required this.updatedAt,
    List<Message>? messages,
    this.hasAttachment = false,
    this.remote = false,
    this.loaded = true,
    this.summary = '',
  }) : messages = messages ?? [];

  final String id;
  String title;
  DateTime updatedAt;
  final List<Message> messages;
  final bool hasAttachment;

  /// True once the conversation exists on the server (Hermes session row).
  bool remote;

  /// False while [messages] hasn't been fetched from the server yet.
  bool loaded;

  /// Server-provided one-line preview, used until [messages] is loaded.
  String summary;

  String get preview {
    if (messages.isEmpty) return summary.replaceAll('\n', ' ');
    final last = messages.lastWhere(
      (m) => m.role == Role.assistant,
      orElse: () => messages.isEmpty ? Message(role: Role.user, text: '') : messages.last,
    );
    return last.text.replaceAll('\n', ' ');
  }
}
