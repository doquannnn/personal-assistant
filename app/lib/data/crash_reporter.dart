import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

/// Sends uncaught Dart errors to `/_report` (Caddy → infra/pa-watch.py, which
/// stores them and alerts on Telegram). Without this an error on the iPhone
/// is invisible: it only reaches a console nobody has open.
///
/// Each distinct error is sent once per app run, at most [maxPerRun] in all;
/// reporting never throws and never blocks the UI.
class CrashReporter {
  CrashReporter({
    required this.endpoint,
    required this.apiKey,
    required this.env,
    http.Client? httpClient,
    this.maxPerRun = 20,
  }) : _http = httpClient ?? http.Client();

  final Uri endpoint;

  /// Read on each report: the key can be entered after start.
  final String? Function() apiKey;

  /// `main`, `preview` or `dev`.
  final String env;
  final int maxPerRun;
  final http.Client _http;
  final _seen = <String>{};

  /// Reports finished sending (for tests).
  int sent = 0;

  /// Chains onto Flutter's error hooks; the previous handlers still run.
  void install() {
    final previous = FlutterError.onError;
    FlutterError.onError = (details) {
      previous?.call(details);
      report('flutter', details.exception, details.stack,
          context: details.context?.toDescription());
    };
    final previousPlatform = PlatformDispatcher.instance.onError;
    PlatformDispatcher.instance.onError = (error, stack) {
      report('platform', error, stack);
      // Handled: keep the app running instead of the engine's default.
      return previousPlatform?.call(error, stack) ?? true;
    };
  }

  /// Sends one report; returns once sent (or dropped).
  Future<void> report(String kind, Object error, StackTrace? stack, {String? context}) async {
    final key = apiKey();
    if (key == null) return;
    final text = _cut(error.toString(), 2000);
    final frames = _cut(stack?.toString() ?? '', 6000);
    final firstFrames = frames.split('\n').take(3).join('\n');
    final sig = '$kind|${text.split('\n').first}|$firstFrames';
    if (_seen.length >= maxPerRun || !_seen.add(sig)) return;
    try {
      await _http
          .post(endpoint,
              headers: {
                'Authorization': 'Bearer $key',
                'Content-Type': 'application/json',
                'ngrok-skip-browser-warning': '1',
              },
              body: jsonEncode({
                'kind': kind,
                'error': text,
                'stack': frames,
                'context': ?context,
                'env': env,
                'platform': kIsWeb ? 'web-${defaultTargetPlatform.name}' : defaultTargetPlatform.name,
              }))
          .timeout(const Duration(seconds: 10));
      sent++;
    } catch (_) {
      // Offline or the watcher is down: nothing better to do from here.
    }
  }

  static String _cut(String s, int n) => s.length <= n ? s : s.substring(0, n);
}
