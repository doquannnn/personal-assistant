import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'models.dart';

/// Device-local persistence (localStorage on web): the API key and the
/// thinking level. Conversations live on the server (see HermesAssistantClient).
class LocalStore extends ChangeNotifier {
  LocalStore._(this._prefs);

  static Future<LocalStore> open() async =>
      LocalStore._(await SharedPreferences.getInstance());

  final SharedPreferences _prefs;
  static const _kKey = 'api_key';
  // Pre-sync builds kept a per-device copy of conversations here.
  static const _kLegacyConversations = 'conversations_v1';

  String? get apiKey {
    final k = _prefs.getString(_kKey);
    return (k == null || k.isEmpty) ? null : k;
  }

  Future<void> setApiKey(String? key) async {
    if (key == null || key.trim().isEmpty) {
      await _prefs.remove(_kKey);
    } else {
      await _prefs.setString(_kKey, key.trim());
    }
    notifyListeners();
  }

  static const _kThinking = 'thinking_level';

  ThinkingLevel get thinking => ThinkingLevel.parse(_prefs.getString(_kThinking));

  Future<void> setThinking(ThinkingLevel level) => _prefs.setString(_kThinking, level.name);

  /// Drops the old per-device conversation copy; history now comes from
  /// the server (which already holds those chats).
  Future<void> dropLegacyConversations() => _prefs.remove(_kLegacyConversations);
}
