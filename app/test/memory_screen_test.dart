// Memory screen: delete asks first, conflicts need a choice, a stale proposal
// changes nothing, the trash restores; the HTTP client sends what the user saw.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/local_store.dart';
import 'package:personal_assistant/data/memory_api.dart';
import 'package:personal_assistant/features/memory/memory_screen.dart';
import 'package:personal_assistant/theme/app_theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<MockMemoryApi> _open(WidgetTester tester) async {
  tester.view.physicalSize = const Size(375, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final api = MockMemoryApi();
  await tester.pumpWidget(MaterialApp(theme: AppTheme.light(), home: MemoryScreen(api: api)));
  await tester.pumpAndSettle();
  return api;
}

void main() {
  testWidgets('deleting asks first and moves the memory to the trash', (tester) async {
    final api = await _open(tester);
    final count = api.items.length;

    await tester.tap(find.byIcon(Icons.delete_outline_rounded).first);
    await tester.pumpAndSettle();
    expect(find.text('Xoá ký ức này?'), findsOneWidget);

    await tester.tap(find.text('Huỷ'));
    await tester.pumpAndSettle();
    expect(api.items.length, count);

    await tester.tap(find.byIcon(Icons.delete_outline_rounded).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Xoá'));
    await tester.pumpAndSettle();
    expect(api.items.length, count - 1);
    expect(api.bin.first.daysLeft, 30);
  });

  testWidgets('search filters the list', (tester) async {
    await _open(tester);
    await tester.enterText(find.byType(TextField), 'cà phê');
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pumpAndSettle();
    expect(find.textContaining('cà phê đen'), findsOneWidget);
    expect(find.textContaining('Thủ Đức'), findsNothing);
  });

  testWidgets('a conflict cannot be approved until one version is chosen', (tester) async {
    final api = await _open(tester);
    await tester.tap(find.textContaining('Đề xuất'));
    await tester.pumpAndSettle();
    expect(find.text('Chọn bản đúng ở trên.'), findsOneWidget);

    await tester.tap(find.text('Duyệt').first);
    await tester.pumpAndSettle();
    expect(api.pending.length, 3, reason: 'nothing applied without a choice');

    await tester.tap(find.text('Người dùng đã chuyển đến Dĩ An').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Duyệt').first);
    await tester.pumpAndSettle();
    expect(api.items.any((m) => m.id == '2'), isTrue);
    expect(api.items.any((m) => m.id == '1'), isFalse);
  });

  testWidgets('dismiss keeps the memories', (tester) async {
    final api = await _open(tester);
    final count = api.items.length;
    await tester.tap(find.textContaining('Đề xuất'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bỏ qua').first);
    await tester.pumpAndSettle();
    expect(api.pending.length, 2);
    expect(api.items.length, count);
  });

  testWidgets('a stale proposal changes nothing and says so', (tester) async {
    final api = await _open(tester);
    final count = api.items.length;
    await tester.tap(find.textContaining('Đề xuất'));
    await tester.pumpAndSettle();
    api.stale = true;
    await tester.tap(find.text('Duyệt').last);
    await tester.pumpAndSettle();
    expect(find.textContaining('Ký ức đã thay đổi'), findsOneWidget);
    expect(api.items.length, count);
  });

  testWidgets('the trash shows days left and restores', (tester) async {
    final api = await _open(tester);
    await tester.tap(find.text('Thùng rác'));
    await tester.pumpAndSettle();
    expect(find.text('Còn 12 ngày'), findsOneWidget);
    await tester.tap(find.text('Khôi phục'));
    await tester.pumpAndSettle();
    expect(api.bin, isEmpty);
    expect(api.items.first.text, 'Người dùng từng thích trà sữa');
    expect(find.text('Thùng rác trống.'), findsOneWidget);
  });

  group('HttpMemoryApi', () {
    late List<http.Request> sent;

    Future<HttpMemoryApi> api(int status, Object body) async {
      SharedPreferences.setMockInitialValues({'api_key': 'k'});
      sent = [];
      return HttpMemoryApi(await LocalStore.open(),
          base: Uri.parse('http://h/_memories'),
          httpClient: MockClient((req) async {
            sent.add(req);
            return http.Response.bytes(utf8.encode(jsonEncode(body)), status);
          }));
    }

    const memory = MemoryItem(id: 'a', text: 't', hash: 'h1');
    const proposal = Proposal(
        id: 'p', type: ProposalType.conflict, members: [memory], reason: 'r', fingerprint: 'fp');

    test('delete names the version on screen', () async {
      await (await api(200, {'op': 'x'})).delete(memory);
      expect(sent.single.method, 'DELETE');
      expect(sent.single.url.toString(), 'http://h/_memories/items/a?hash=h1');
      expect(sent.single.headers['Authorization'], 'Bearer k');
    });

    test('approve sends the fingerprint and the chosen version', () async {
      await (await api(200, {'op': 'x'})).approve(proposal, keepId: 'a');
      expect(jsonDecode(sent.single.body), {'fingerprint': 'fp', 'keep_id': 'a'});
    });

    test('409 is reported as a changed memory', () async {
      expect((await api(409, {'error': 'stale'})).approve(proposal), throwsA(isA<MemoryChanged>()));
    });

    test('503 is reported as a failed backup', () async {
      expect((await api(503, {'error': 'snapshot_failed'})).delete(memory), throwsA(isA<MemoryBackupFailed>()));
    });

    test('a proposal type this app does not know is not offered', () async {
      final got = await (await api(200, {
        'items': [
          {'id': 'x', 'type': 'future_kind', 'members': [], 'reason': 'r', 'fingerprint': 'f'}
        ]
      })).proposals();
      expect(got, isEmpty);
    });
  });
}
