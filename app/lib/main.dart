import 'package:flutter/material.dart';

import 'data/assistant_client.dart';
import 'data/conversation_store.dart';
import 'features/conversations/conversations_screen.dart';
import 'theme/app_theme.dart';

void main() {
  final store = ConversationStore(MockAssistantClient())..load();
  runApp(AssistantApp(store: store));
}

class AssistantApp extends StatelessWidget {
  const AssistantApp({super.key, required this.store});
  final ConversationStore store;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Assistant',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ThemeMode.system,
      home: ConversationsScreen(store: store),
    );
  }
}
