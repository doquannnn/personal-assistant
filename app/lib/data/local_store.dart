import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'models.dart';

/// Device-local persistence (localStorage on web): API key + conversations.
class LocalStore extends ChangeNotifier {
  LocalStore._(this._prefs);

  static Future<LocalStore> open() async =>
      LocalStore._(await SharedPreferences.getInstance());

  final SharedPreferences _prefs;
  static const _kKey = 'api_key';
  static const _kConversations = 'conversations_v1';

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

  List<Conversation> loadConversations() {
    final raw = _prefs.getString(_kConversations);
    if (raw == null) return [];
    try {
      return (jsonDecode(raw) as List)
          .map((e) => _convFromJson(e as Map<String, dynamic>))
          .toList();
    } catch (_) {
      return [];
    }
  }

  Future<void> saveConversations(List<Conversation> items) =>
      _prefs.setString(_kConversations, jsonEncode(items.map(_convToJson).toList()));

  static Map<String, dynamic> _convToJson(Conversation c) => {
        'id': c.id,
        'title': c.title,
        'updatedAt': c.updatedAt.toIso8601String(),
        'messages': [
          for (final m in c.messages)
            {'role': m.role.name, 'text': m.text, 'at': m.at.toIso8601String()},
        ],
      };

  static Conversation _convFromJson(Map<String, dynamic> j) => Conversation(
        id: j['id'] as String,
        title: j['title'] as String,
        updatedAt: DateTime.parse(j['updatedAt'] as String),
        messages: [
          for (final m in (j['messages'] as List).cast<Map<String, dynamic>>())
            Message(
              role: Role.values.byName(m['role'] as String),
              text: m['text'] as String,
              at: DateTime.parse(m['at'] as String),
            ),
        ],
      );
}
