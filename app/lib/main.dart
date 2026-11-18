import 'package:flutter/material.dart';

import 'data/assistant_client.dart';
import 'data/conversation_store.dart';
import 'data/crash_reporter.dart';
import 'data/hermes_client.dart';
import 'data/local_store.dart';
import 'data/memory_api.dart';
import 'features/connect/connect_screen.dart';
import 'features/conversations/conversations_screen.dart';
import 'theme/app_theme.dart';

/// `--dart-define=MOCK=true` uses the fake client (UI work, no server).
const _useMock = bool.fromEnvironment('MOCK');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final local = await LocalStore.open();
  if (!_useMock) {
    // Same origin: Caddy sends /_report to infra/pa-watch.py.
    CrashReporter(
      endpoint: Uri.base.resolve('/_report'),
      apiKey: () => local.apiKey,
    ).install();
  }
  final AssistantClient client = _useMock
      ? MockAssistantClient()
      : HermesAssistantClient(local, base: Uri.base.resolve('/api/'));
  final store = ConversationStore(client,
      thinking: local.thinking, onThinkingChanged: local.setThinking);
  if (_useMock) {
    store.load();
  } else {
    local.dropLegacyConversations();
    // Without a key the connect screen shows first; it loads after submit.
    if (local.apiKey != null) store.load();
  }
  final MemoryApi memory = _useMock ? MockMemoryApi() : HttpMemoryApi(local);
  runApp(AssistantApp(store: store, local: _useMock ? null : local, memory: memory));
}

class AssistantApp extends StatefulWidget {
  /// With [local] set, the app requires an API key (real server); without it
  /// (mock / tests) it goes straight to the conversation list.
  const AssistantApp({super.key, required this.store, this.local, this.memory});
  final ConversationStore store;
  final LocalStore? local;
  final MemoryApi? memory;

  @override
  State<AssistantApp> createState() => _AssistantAppState();
}

class _AssistantAppState extends State<AssistantApp> with WidgetsBindingObserver {
  final _nav = GlobalKey<NavigatorState>();

  @override
  void initState() {
    super.initState();
    widget.store.addListener(_onStore);
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.store.removeListener(_onStore);
    super.dispose();
  }

  // Back in the foreground (PWA reopened, browser tab refocused): pick up
  // whatever was said on other devices meanwhile.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final local = widget.local;
    if (state == AppLifecycleState.resumed && (local == null || local.apiKey != null)) {
      widget.store.load();
    }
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
          if (!needsKey) return ConversationsScreen(store: store, memory: widget.memory);
          return ConnectScreen(
            rejected: store.authError,
            onSubmit: (key) async {
              await local.setApiKey(key);
              store.clearAuthError();
              await store.load();
            },
          );
        },
      ),
    );
  }
}
