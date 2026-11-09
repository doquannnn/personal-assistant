enum Role { user, assistant }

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
