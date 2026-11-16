import 'dart:async';
import 'dart:math';

import 'models.dart';

/// Contract the UI talks to. [HermesAssistantClient] (hermes_client.dart)
/// calls the real agent; [MockAssistantClient] fakes conversations and token
/// streaming for UI work (`--dart-define=MOCK=true`).
abstract class AssistantClient {
  const AssistantClient();

  /// Conversation list; entries may come back with [Conversation.loaded]
  /// false, to be filled in by [loadMessages] when opened.
  Future<List<Conversation>> listConversations();

  /// Full transcript of a stored conversation.
  Future<List<Message>> loadMessages(Conversation conversation) async =>
      conversation.messages;

  /// Streams the assistant's reply to [text] (plus [images], if any): answer
  /// text plus what the agent does on the way (thinking, tool calls). The
  /// server stores both turns, so every device sees the same history.
  Stream<ReplyEvent> send(Conversation conversation, String text,
      {List<ImageAttachment> images = const [],
      ThinkingLevel thinking = ThinkingLevel.fallback});

  /// Deletes [conversation] everywhere. No-op for one never sent.
  Future<void> deleteConversation(Conversation conversation) async {}

  /// How full the model's context is for [conversation]; null when unknown
  /// (never sent, or the server hasn't seen a turn since it restarted).
  /// [justAnswered]: this device's reply in [conversation] has just ended, so
  /// the server may tie its last model call to this conversation.
  Future<ContextUsage?> contextUsage(Conversation conversation,
          {bool justAnswered = false}) async =>
      null;

  /// Whether long-term memory (mem0) is on for a stored [conversation];
  /// null when unknown.
  Future<bool?> memoryEnabled(Conversation conversation) async => null;

  /// Turns long-term memory on/off for a stored [conversation]. A new one
  /// takes [Conversation.memory] along with its first message ([send]).
  Future<void> setMemory(Conversation conversation, bool on) async {}
}

/// Turning memory off failed for a new conversation, so its first message
/// was not sent (it would have been remembered).
class MemorySwitchFailed implements Exception {
  @override
  String toString() => 'Không tắt được bộ nhớ';
}

class MockAssistantClient extends AssistantClient {
  final _rng = Random(7);

  /// Thinking level of the last [send], for tests.
  ThinkingLevel? lastThinking;

  /// Photos of the last [send], for tests.
  List<ImageAttachment> lastImages = const [];

  /// Memory switch per conversation id, as the server would keep it.
  final memory = <String, bool>{};

  /// Memory state of the conversation in the last [send], for tests.
  bool? lastMemory;

  @override
  Future<bool?> memoryEnabled(Conversation conversation) async => memory[conversation.id] ?? true;

  @override
  Future<void> setMemory(Conversation conversation, bool on) async => memory[conversation.id] = on;

  @override
  Future<List<Conversation>> listConversations() async {
    final now = DateTime.now();
    Conversation c(String id, String title, Duration ago, String q, String a,
            {bool attach = false}) =>
        Conversation(
          id: id,
          title: title,
          updatedAt: now.subtract(ago),
          hasAttachment: attach,
          messages: [
            Message(role: Role.user, text: q, at: now.subtract(ago)),
            Message(
              role: Role.assistant,
              text: a,
              at: now.subtract(ago),
              responseTime: Duration(milliseconds: 800 + _rng.nextInt(4000)),
            ),
          ],
        );

    return [
      c('1', 'Tóm tắt buổi sáng', const Duration(hours: 2), 'Hôm nay mình có gì?',
          'Chào buổi sáng, Quân. Hôm nay lịch của bạn trống. Bạn còn 14 việc chưa hoàn thành trong Reminders, 3 việc đến hạn hôm nay.'),
      c('2', 'Đổi tiền tệ', const Duration(days: 3), '¥500 là bao nhiêu tiền Việt?',
          'Theo tỷ giá hiện tại, ¥500 xấp xỉ 84.589 ₫. Tỷ giá có thể chênh lệch tuỳ ngân hàng.',
          attach: true),
      c('3', 'Nhắc việc PhotoCraft', const Duration(days: 9), 'Nhắc mình review bản PhotoCraft',
          'Đã thêm vào danh sách Reminders, hạn 18:00 thứ Sáu.', attach: true),
      c('4', 'Cấu hình Tailscale', const Duration(days: 21), 'Làm sao cho app chỉ truy cập qua Tailscale?',
          'Bind API server vào địa chỉ tailnet (100.x.y.z) thay vì 0.0.0.0, rồi bật ACL chỉ cho thiết bị của bạn gọi cổng 8642.'),
      c('5', 'Câu đố trên màn hình', const Duration(days: 40), 'Cái gì của con chim nhưng lại trên cơ thể con người?',
          'Câu trả lời là “chân chim” — những nếp nhăn nhỏ ở đuôi mắt.'),
      c('6', 'Công thức phở bò', const Duration(days: 52), 'Nước dùng phở cần những gì?',
          'Xương ống bò, gừng và hành nướng, quế, hồi, thảo quả, đinh hương, hạt mùi. Ninh lửa nhỏ 6–8 tiếng, hớt bọt thường xuyên.'),
    ];
  }

  @override
  Stream<ReplyEvent> send(Conversation conversation, String text,
      {List<ImageAttachment> images = const [],
      ThinkingLevel thinking = ThinkingLevel.fallback}) async* {
    lastThinking = thinking;
    lastImages = images;
    if (!conversation.remote) memory[conversation.id] = conversation.memory;
    lastMemory = memory[conversation.id];
    final t = text.toLowerCase();
    final search = images.isEmpty && (t.contains('thời tiết') || t.contains('tìm'));
    if (thinking != ThinkingLevel.off) {
      await Future<void>.delayed(const Duration(milliseconds: 400));
      yield ReplyThinking(search
          ? 'Người dùng hỏi thông tin thay đổi theo ngày, mình không có sẵn. '
              'Cần tìm trên web rồi tóm tắt ngắn gọn, kèm lời khuyên thực tế.'
          : 'Câu hỏi đơn giản, trả lời thẳng bằng tiếng Việt, ngắn gọn.');
      await Future<void>.delayed(const Duration(milliseconds: 500));
    } else {
      await Future<void>.delayed(const Duration(milliseconds: 900));
    }
    if (search) {
      // Same tools and result text as the real agent (mcp_servers/research).
      const searchTool = 'mcp_research_search_web', readTool = 'mcp_research_read_page';
      final args = {'question': text.trim()};
      yield ReplyToolStarted(searchTool, args: args);
      await Future<void>.delayed(const Duration(milliseconds: 1200));
      yield const ReplyToolEnded(searchTool);
      const page = {'url': 'https://nchmf.gov.vn/kttv/vi-VN/1/ha-noi-w28.html'};
      yield const ReplyToolStarted(readTool, args: page);
      await Future<void>.delayed(const Duration(milliseconds: 900));
      yield const ReplyToolEnded(readTool);
      yield ReplyTranscript([
        if (thinking != ThinkingLevel.off)
          ReplyStep.thinking('Người dùng hỏi thông tin thay đổi theo ngày, mình không có sẵn. '
              'Cần tìm trên web rồi tóm tắt ngắn gọn, kèm lời khuyên thực tế.'),
        ReplyStep.tool(searchTool, args: args)
          ..applyResult('Web lookup for: ${text.trim()}\n(1 rounds, 3 pages read; stopped: done)\n\n'
              'Hà Nội: 24°C, nhiều mây [1]\n\nSources:\n'
              '[1] Dự báo thời tiết Hà Nội - https://nchmf.gov.vn/kttv/vi-VN/1/ha-noi-w28.html\n'
              '[2] Thời tiết Hà Nội hôm nay - https://www.accuweather.com/vi/vn/hanoi/353412/weather-forecast/353412\n'
              '[3] Thời tiết - VnExpress - https://vnexpress.net/thoi-su/thoi-tiet\n\n'
              'Keep the [n] marks and end the answer with the list of sources you used.'),
        ReplyStep.tool(readTool, args: page)..applyResult('Dự báo thời tiết\n${page['url']}\n\n...'),
      ]);
    }
    final reply = images.isNotEmpty
        ? 'Mình đã nhận ${images.length} ảnh. Đây là mô tả mẫu từ client giả lập.'
        : _replyFor(text);
    for (final word in reply.split(' ')) {
      await Future<void>.delayed(Duration(milliseconds: 30 + _rng.nextInt(60)));
      yield ReplyText('$word ');
    }
  }

  @override
  Future<ContextUsage?> contextUsage(Conversation conversation,
      {bool justAnswered = false}) async {
    if (conversation.messages.isEmpty) return null;
    // Fake: ~3K of system prompt + tools, plus the transcript.
    final chars = conversation.messages.fold<int>(0, (n, m) => n + m.text.length);
    return ContextUsage(3200 + chars ~/ 3 + conversation.messages.length * 900, 65536);
  }

  String _replyFor(String text) {
    final t = text.toLowerCase();
    if (t.contains('thời tiết') || t.contains('weather')) {
      return 'Hà Nội hôm nay 24°C, nhiều mây, chiều tối có thể mưa rào nhẹ. Bạn nên mang theo ô.';
    }
    if (t.contains('lịch') || t.contains('hôm nay')) {
      return 'Hôm nay bạn không có sự kiện nào trên lịch. Có 3 việc đến hạn: gửi báo cáo tuần, gọi cho mẹ và gia hạn tên miền.';
    }
    if (t.contains('bảng') || t.contains('so sánh') || t.contains('markdown')) {
      return _markdownSample;
    }
    return 'Đây là phản hồi mẫu từ client giả lập. Khi kết nối tới Hermes Agent, câu trả lời sẽ được stream trực tiếp qua SSE từ máy chủ của bạn.';
  }

  /// Exercises every Markdown element the chat renders, wide table included.
  static const _markdownSample = '''
## So sánh điện thoại

Dưới đây là **ba mẫu** đáng cân nhắc, kèm *ghi chú ngắn* và nguồn [GSMArena](https://www.gsmarena.com).

| Mẫu | Màn hình | Pin | Giá tham khảo | Ghi chú |
|---|---|---|---|---|
| Pixel 10 | 6,3" OLED 120Hz | 4.970 mAh | 19.990.000 ₫ | Camera tốt, cập nhật 7 năm |
| Galaxy S26 | 6,2" AMOLED 120Hz | 4.300 mAh | 21.490.000 ₫ | Nhỏ gọn, màn hình sáng |
| iPhone 17 | 6,3" OLED 120Hz | 3.692 mAh | 24.990.000 ₫ | Hiệu năng cao, giữ giá |

### Nên chọn máy nào

1. Ưu tiên **camera**: Pixel 10.
2. Ưu tiên giữ giá: iPhone 17.

- Kiểm tra bảo hành chính hãng.
- Dùng lệnh `adb devices` để thử kết nối.

```bash
adb shell dumpsys battery | grep level
```
''';
}
