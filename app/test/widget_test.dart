import 'package:flutter_test/flutter_test.dart';
import 'package:personal_assistant/data/assistant_client.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/main.dart';

void main() {
  testWidgets('home lists conversations and opens a new chat', (tester) async {
    final store = ConversationStore(MockAssistantClient());
    await tester.pumpWidget(AssistantApp(store: store));
    await store.load();
    await tester.pumpAndSettle();

    expect(find.text('Hội thoại'), findsOneWidget);
    expect(find.text('Đổi tiền tệ'), findsOneWidget);

    await tester.tap(find.bySemanticsLabel('Hội thoại mới'));
    await tester.pumpAndSettle();
    expect(find.text('Hỏi bất cứ điều gì'), findsOneWidget);
  });
}
