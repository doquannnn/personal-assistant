enum Role { user, assistant }

class Message {
  Message({required this.role, required this.text, DateTime? at})
      : at = at ?? DateTime.now();

  final Role role;
  String text; // mutable while streaming
  final DateTime at;
}

class Conversation {
  Conversation({
    required this.id,
    required this.title,
    required this.updatedAt,
    List<Message>? messages,
    this.hasAttachment = false,
  }) : messages = messages ?? [];

  final String id;
  String title;
  DateTime updatedAt;
  final List<Message> messages;
  final bool hasAttachment;

  String get preview {
    final last = messages.lastWhere(
      (m) => m.role == Role.assistant,
      orElse: () => messages.isEmpty ? Message(role: Role.user, text: '') : messages.last,
    );
    return last.text.replaceAll('\n', ' ');
  }
}
