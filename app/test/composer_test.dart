import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_assistant/data/models.dart';
import 'package:personal_assistant/features/chat/composer.dart';
import 'package:personal_assistant/theme/app_theme.dart';

void main() {
  testWidgets('Shift+Enter adds a newline; Enter sends', (tester) async {
    final controller = TextEditingController();
    final focus = FocusNode();
    var sent = 0;
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light(),
      home: Scaffold(
        body: Composer(
          controller: controller,
          focusNode: focus,
          streaming: false,
          onSend: () => sent++,
          onStop: () {},
          onPickImage: (_) {},
          attachments: const [],
          onRemoveAttachment: (_) {},
          onVoice: () {},
          thinking: ThinkingLevel.fallback,
          onThinking: (_) {},
        ),
      ),
    ));

    await tester.tap(find.byType(TextField));
    await tester.enterText(find.byType(TextField), 'dòng 1');
    await tester.pump();

    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    await tester.pump();
    expect(controller.text, 'dòng 1\n');
    expect(sent, 0);

    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    expect(sent, 1);

    // Web: the engine submits on Shift+Enter too; that must not send.
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    expect(sent, 1);
    await tester.testTextInput.receiveAction(TextInputAction.send);
    expect(sent, 2);
  });
}
