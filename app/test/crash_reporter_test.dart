import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/crash_reporter.dart';

void main() {
  late List<http.Request> posts;
  late String? key;
  var fail = false;

  CrashReporter reporter({int max = 20}) => CrashReporter(
        endpoint: Uri.parse('http://h/_report'),
        apiKey: () => key,
        env: 'preview',
        maxPerRun: max,
        httpClient: MockClient((req) async {
          if (fail) throw http.ClientException('offline');
          posts.add(req);
          return http.Response('', 204);
        }),
      );

  setUp(() {
    posts = [];
    key = 'k';
    fail = false;
  });

  test('sends kind, error, stack, env with the bearer key', () async {
    await reporter().report('flutter', StateError('boom'), StackTrace.current, context: 'building X');
    expect(posts, hasLength(1));
    expect(posts.single.headers['Authorization'], 'Bearer k');
    final body = jsonDecode(posts.single.body) as Map;
    expect(body['kind'], 'flutter');
    expect(body['error'], contains('boom'));
    expect(body['stack'], contains('crash_reporter_test.dart'));
    expect(body['env'], 'preview');
    expect(body['context'], 'building X');
  });

  test('the same error is sent once; the cap holds', () async {
    final r = reporter(max: 2);
    final st = StackTrace.current;
    for (var i = 0; i < 5; i++) {
      await r.report('platform', StateError('same'), st);
    }
    await r.report('platform', StateError('other'), st);
    await r.report('platform', StateError('third'), st);
    expect(posts.map((p) => jsonDecode(p.body)['error']),
        ['Bad state: same', 'Bad state: other']);
  });

  test('no key yet: nothing sent', () async {
    key = null;
    await reporter().report('flutter', StateError('x'), null);
    expect(posts, isEmpty);
  });

  test('offline: reporting never throws', () async {
    fail = true;
    await expectLater(reporter().report('flutter', StateError('x'), null), completes);
  });

  test('install chains onto the existing hooks and reports both kinds', () async {
    final oldFlutter = FlutterError.onError;
    final oldPlatform = PlatformDispatcher.instance.onError;
    var previousCalled = 0;
    FlutterError.onError = (_) => previousCalled++;
    try {
      reporter().install();
      FlutterError.onError!(FlutterErrorDetails(exception: StateError('in build')));
      final handled = PlatformDispatcher.instance.onError!(StateError('async'), StackTrace.empty);
      await pumpEventQueue();
      expect(previousCalled, 1);
      expect(handled, isTrue);
      expect(posts.map((p) => jsonDecode(p.body)['kind']), ['flutter', 'platform']);
    } finally {
      FlutterError.onError = oldFlutter;
      PlatformDispatcher.instance.onError = oldPlatform;
    }
  });
}
