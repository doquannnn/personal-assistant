import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart' as crypto;

import 'reply_steps.dart';

export 'reply_steps.dart';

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

/// A photo attached to a user message (camera or photo library), already
/// downscaled by the picker. Sent to Hermes inline as a `data:` URL.
class ImageAttachment {
  ImageAttachment(this.bytes) : mime = sniffMime(bytes);

  final Uint8List bytes;
  final String mime;

  /// Hermes stores the upload under this digest (`.../<sha256>/api_....jpg`),
  /// which is how a transcript refetch finds the picture again.
  late final String sha256 = crypto.sha256.convert(bytes).toString();

  String get dataUrl => 'data:$mime;base64,${base64Encode(bytes)}';

  /// Type from the bytes, not the picker's label (iOS can label a JPEG as
  /// HEIC; Hermes also decides by the bytes).
  static String sniffMime(Uint8List b) => sniffKnownMime(b) ?? 'image/jpeg';

  /// The model's image loader (llama.cpp, stb_image) reads JPEG, PNG and GIF
  /// only: WebP / HEIC / AVIF fail with "Failed to load image". Null for
  /// anything else, which the app converts to PNG before sending.
  static String? sniffKnownMime(Uint8List b) {
    bool at(int i, List<int> sig) {
      if (b.length < i + sig.length) return false;
      for (var k = 0; k < sig.length; k++) {
        if (b[i + k] != sig[k]) return false;
      }
      return true;
    }

    if (at(0, [0xFF, 0xD8, 0xFF])) return 'image/jpeg';
    if (at(0, [0x89, 0x50, 0x4E, 0x47])) return 'image/png';
    if (at(0, [0x47, 0x49, 0x46, 0x38])) return 'image/gif';
    return null;
  }
}

/// Photos sent from this device, by sha256, so a refetched transcript (which
/// only names the server-side file) can show them again. In memory only: a
/// picture sent from another device, or before the app restarted, shows as a
/// placeholder.
abstract final class SentImages {
  static final _byHash = <String, ImageAttachment>{};
  static void remember(ImageAttachment a) => _byHash[a.sha256] = a;
  static ImageAttachment? lookup(String sha256) => _byHash[sha256];
}

class Message {
  Message({
    required this.role,
    required this.text,
    DateTime? at,
    this.responseTime,
    this.images = const [],
    List<ReplyStep>? steps,
  })  : at = at ?? DateTime.now(),
        steps = steps ?? [];

  final Role role;
  String text; // mutable while streaming
  final DateTime at;

  /// User only: attached photos; null = sent, but its bytes aren't on this
  /// device (see [SentImages]).
  final List<ImageAttachment?> images;

  /// Assistant only: thinking and tool calls behind this reply, in order.
  /// Grows while streaming.
  List<ReplyStep> steps;

  /// Assistant only: how long the reply took, from send to the last token.
  /// Null while streaming, or when the server didn't give enough timestamps.
  Duration? responseTime;
}

/// How full the model's context window is for a conversation: tokens the
/// last model call left in it ([used]) out of the window size ([total]).
/// From infra/llm-proxy.py via `GET /_ctx/<id>`.
class ContextUsage {
  const ContextUsage(this.used, this.total);
  final int used;
  final int total;

  double get fraction => total <= 0 ? 0 : (used / total).clamp(0.0, 1.0);

  /// Whole percent, never 0 for a non-empty context (a 0 would read as "empty").
  int get percent => used <= 0 ? 0 : (fraction * 100).round().clamp(1, 100);

  @override
  bool operator ==(Object other) =>
      other is ContextUsage && other.used == used && other.total == total;
  @override
  int get hashCode => Object.hash(used, total);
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

  /// Context window fill after the last turn; null = not known yet.
  ContextUsage? context;

  /// Long-term memory (mem0) on for this conversation: recalls and stores
  /// facts about the user. Every new conversation starts on. USER.md /
  /// MEMORY.md (the agent's built-in memory) do not depend on it.
  bool memory = true;

  String get preview {
    if (messages.isEmpty) return summary.replaceAll('\n', ' ');
    final last = messages.lastWhere(
      (m) => m.role == Role.assistant,
      orElse: () => messages.isEmpty ? Message(role: Role.user, text: '') : messages.last,
    );
    return last.text.replaceAll('\n', ' ');
  }
}
