import 'package:flutter/material.dart';

import 'data/assistant_client.dart';
import 'data/conversation_store.dart';
import 'data/hermes_client.dart';
import 'data/local_store.dart';
import 'features/connect/connect_screen.dart';
import 'features/conversations/conversations_screen.dart';
import 'theme/app_theme.dart';

/// `--dart-define=MOCK=true` uses the fake client (UI work, no server).
const _useMock = bool.fromEnvironment('MOCK');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final local = await LocalStore.open();
  final AssistantClient client =
      _useMock ? MockAssistantClient() : HermesAssistantClient(local);
  final store = ConversationStore(client)..load();
  runApp(AssistantApp(store: store, local: _useMock ? null : local));
}

class AssistantApp extends StatefulWidget {
  /// With [local] set, the app requires an API key (real server); without it
  /// (mock / tests) it goes straight to the conversation list.
  const AssistantApp({super.key, required this.store, this.local});
  final ConversationStore store;
  final LocalStore? local;

  @override
  State<AssistantApp> createState() => _AssistantAppState();
}

class _AssistantAppState extends State<AssistantApp> {
  final _nav = GlobalKey<NavigatorState>();

  @override
  void initState() {
    super.initState();
    widget.store.addListener(_onStore);
  }

  @override
  void dispose() {
    widget.store.removeListener(_onStore);
    super.dispose();
  }

  // A 401 can arrive while a chat route is pushed; drop back to the root so
  // the connect screen (rendered as home) is visible.
  void _onStore() {
    if (widget.store.authError) _nav.currentState?.popUntil((r) => r.isFirst);
  }

  @override
  Widget build(BuildContext context) {
    final local = widget.local;
    final store = widget.store;
    return MaterialApp(
      navigatorKey: _nav,
      title: 'Assistant',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ThemeMode.system,
      home: ListenableBuilder(
        listenable: Listenable.merge([store, ?local]),
        builder: (context, _) {
          final needsKey = local != null && (local.apiKey == null || store.authError);
          if (!needsKey) return ConversationsScreen(store: store);
          return ConnectScreen(
            rejected: store.authError,
            onSubmit: (key) async {
              await local.setApiKey(key);
              store.clearAuthError();
            },
          );
        },
      ),
    );
  }
}
