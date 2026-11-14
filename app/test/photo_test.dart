import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:personal_assistant/data/assistant_client.dart';
import 'package:personal_assistant/data/conversation_store.dart';
import 'package:personal_assistant/data/hermes_client.dart';
import 'package:personal_assistant/data/image_format.dart';
import 'package:personal_assistant/data/local_store.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:personal_assistant/features/chat/chat_screen.dart';
import 'package:personal_assistant/theme/app_theme.dart';
import 'package:personal_assistant/widgets/primitives.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 1×1 PNG.
final _png = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');

String _hint(String sha) =>
    '[Image attached at: /opt/data/cache/documents/native-inputs/$sha/api_${sha.substring(0, 32)}.png]\n[screenshot]';

void main() {
  test('mime comes from the bytes', () {
    expect(ImageAttachment(_png).mime, 'image/png');
    expect(ImageAttachment(Uint8List.fromList([0xFF, 0xD8, 0xFF, 0xE0])).mime, 'image/jpeg');
  });

  testWidgets('WebP is redrawn as PNG; JPEG / PNG pass through', (tester) async {
    // 1×1 lossless WebP: llama.cpp can't load it, the model would fail.
    final webp = base64Decode('UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==');
    expect(ImageAttachment.sniffKnownMime(webp), isNull);
    final out = (await tester.runAsync(() => toModelImage(webp)))!;
    expect(ImageAttachment(out).mime, 'image/png');
    expect(await tester.runAsync(() => toModelImage(_png)), same(_png));
  });

  test('conversation list previews drop photo paths, even cut short', () async {
    final client = MockClient((req) async => http.Response(
        jsonEncode({
          'data': [
            {'id': 'a', 'title': 'mô tả', 'message_count': 2,
              'preview': 'mô tả  [Image attached at: /home/u/.hermes/profiles/dev/cache/doc'},
            {'id': 'c', 'title': 'Ảnh (2)', 'message_count': 2,
              'preview': 'What do you see in this image?  [Image attached at: /home/u/.her'},
            {'id': 'b', 'title': '', 'message_count': 2,
              'preview': '[Image attached at: /x/${'ab' * 32}/api_1.png]\n[screenshot]'},
          ],
        }),
        200, headers: {'content-type': 'application/json; charset=utf-8'}));
    SharedPreferences.setMockInitialValues({'api_key': 'k'});
    final hermes = HermesAssistantClient(await LocalStore.open(),
        base: Uri.parse('http://h/api/'), httpClient: client);
    final list = await hermes.listConversations();
    expect(list.map((c) => c.summary), ['mô tả', 'Ảnh', 'Ảnh']);
    expect(list.last.title, 'Ảnh');
  });

  test('transcript image hints are split off and matched to sent photos', () {
    final sent = ImageAttachment(_png);
    SentImages.remember(sent);
    final other = 'ab' * 32;

    final (text, images) = HermesAssistantClient.splitImageHints(
        'Đây là gì?\n\n${_hint(sent.sha256)}\n${_hint(other)}');
    expect(text, 'Đây là gì?');
    expect(images, [same(sent), isNull]);

    // Photo without a question: Hermes' own default prompt is hidden.
    final (t2, i2) = HermesAssistantClient.splitImageHints(
        'What do you see in this image?\n\n${_hint(sent.sha256)}');
    expect(t2, '');
    expect(i2, hasLength(1));

    // Plain text is untouched.
    expect(HermesAssistantClient.splitImageHints('chào').$1, 'chào');
  });

  test('photos go to Hermes as image_url content parts', () async {
    Object? sentMessage;
    final client = MockClient.streaming((req, body) async {
      final raw = await body.bytesToString();
      if (req.url.path.endsWith('/chat/stream')) {
        sentMessage = (jsonDecode(raw) as Map)['message'];
        const sse = 'event: assistant.delta\ndata: {"delta":"Một chấm."}\n\n'
            'event: done\ndata: {}\n\n';
        return http.StreamedResponse(Stream.value(utf8.encode(sse)), 200);
      }
      return http.StreamedResponse(Stream.value(utf8.encode('{}')), 200);
    });
    SharedPreferences.setMockInitialValues({'api_key': 'k'});
    final hermes = HermesAssistantClient(await LocalStore.open(),
        base: Uri.parse('http://h/api/'), httpClient: client);
    final c = Conversation(id: 'x', title: 't', updatedAt: DateTime.now());
    final img = ImageAttachment(_png);

    final reply = await hermes.send(c, 'Ảnh gì?', images: [img]).text.join();
    expect(reply, 'Một chấm.');
    expect(sentMessage, [
      {'type': 'text', 'text': 'Ảnh gì?'},
      {
        'type': 'image_url',
        'image_url': {'url': 'data:image/png;base64,${base64Encode(_png)}'},
      },
    ]);
    expect(SentImages.lookup(img.sha256), same(img));
  });

  testWidgets('+ opens the Camera / Ảnh menu; a photo-only message shows the photo',
      (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final client = MockAssistantClient();
    final store = ConversationStore(client);
    final chat = store.create();
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light(),
      home: ChatScreen(store: store, conversation: chat),
    ));
    await tester.pumpAndSettle();

    await tester.tap(find.bySemanticsLabel('Đính kèm'));
    await tester.pumpAndSettle();
    expect(find.text('Camera'), findsOneWidget);
    expect(find.text('Ảnh'), findsOneWidget);
    await tester.tapAt(const Offset(200, 300)); // outside closes it
    await tester.pumpAndSettle();
    expect(find.text('Camera'), findsNothing);

    // Send straight through the store (the picker needs a platform).
    store.send(chat, '', images: [ImageAttachment(_png)]);
    expect(chat.title, 'Ảnh');
    await tester.pumpAndSettle(const Duration(milliseconds: 100), EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 30));
    expect(client.lastImages, hasLength(1));
    expect(chat.messages.last.text, contains('1 ảnh'));
    expect(find.bySemanticsLabel('Ảnh đã gửi'), findsOneWidget);

    // Tapping it fills the screen with the photo (it used to come out tiny).
    // (A 1×1 test photo is too small to hit with a pointer.)
    tester.widget<Pressable>(find.ancestor(
        of: find.byWidgetPredicate((w) => w is Image && w.semanticLabel == 'Ảnh đã gửi'),
        matching: find.byType(Pressable))).onTap!();
    await tester.pumpAndSettle();
    final shown = find.byWidgetPredicate((w) => w is Image && w.semanticLabel == 'Ảnh');
    expect(tester.getRect(shown), const Rect.fromLTWH(0, 0, 390, 844));
  });

  testWidgets('sending while another chat is answering says why instead of doing nothing',
      (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final store = ConversationStore(MockAssistantClient());
    final busy = store.create();
    store.send(busy, 'câu hỏi dài'); // streaming in another conversation
    final chat = store.create();
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light(),
      home: ChatScreen(store: store, conversation: chat),
    ));
    await tester.pump();

    await tester.enterText(find.byType(TextField), 'chào');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pump();
    expect(find.textContaining('đang trả lời ở hội thoại khác'), findsOneWidget);
    expect(chat.messages, isEmpty);
    expect(find.text('chào'), findsOneWidget); // the draft is kept
    // Let the other chat's mock reply finish (and the SnackBar time out).
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(store.streamingId, isNull);
  });
}
