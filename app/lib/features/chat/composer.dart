import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';
import 'thinking_picker.dart';

///       (Suy nghĩ · Tự động ▾)
/// [+]  ( Hỏi bất cứ điều gì )  [mic | send | stop]
class Composer extends StatelessWidget {
  const Composer({
    super.key,
    required this.controller,
    required this.focusNode,
    required this.streaming,
    required this.onSend,
    required this.onStop,
    required this.onAttach,
    required this.onVoice,
    required this.thinking,
    required this.onThinking,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final bool streaming;
  final VoidCallback onSend;
  final VoidCallback onStop;
  final VoidCallback onAttach;
  final VoidCallback onVoice;
  final ThinkingLevel thinking;
  final ValueChanged<ThinkingLevel> onThinking;

  static const _h = 52.0;

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(left: _h + 10, bottom: 8),
          child: ThinkingButton(level: thinking, onChanged: onThinking),
        ),
        _row(context),
      ],
    );
  }

  Widget _row(BuildContext context) {
    final p = context.palette;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        CircleButton(
          size: _h,
          semanticLabel: 'Đính kèm',
          onPressed: onAttach,
          icon: const Icon(Icons.add_rounded),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Container(
            constraints: const BoxConstraints(minHeight: _h),
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
            decoration: BoxDecoration(
              color: p.surface,
              borderRadius: BorderRadius.circular(_h / 2),
              boxShadow: p.ring,
            ),
            alignment: Alignment.centerLeft,
            child: CallbackShortcuts(
              bindings: {
                const SingleActivator(LogicalKeyboardKey.enter): () {
                  if (!streaming) onSend();
                },
              },
              child: TextField(
                controller: controller,
                focusNode: focusNode,
                minLines: 1,
                maxLines: 5,
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => streaming ? null : onSend(),
                style: AppType.message.copyWith(color: p.textPrimary, height: 1.4),
                decoration: InputDecoration.collapsed(
                  hintText: 'Hỏi bất cứ điều gì',
                  hintStyle: AppType.message.copyWith(color: p.textFaint, height: 1.4),
                ),
              ),
            ),
          ),
        ),
        const SizedBox(width: 10),
        ValueListenableBuilder(
          valueListenable: controller,
          builder: (context, value, _) {
            final hasText = value.text.trim().isNotEmpty;
            final (key, icon, label, action, filled) = streaming
                ? ('stop', Icons.stop_rounded, 'Dừng', onStop, true)
                : hasText
                    ? ('send', Icons.arrow_upward_rounded, 'Gửi', onSend, true)
                    : ('mic', Icons.mic_none_rounded, 'Nói', onVoice, false);
            return AnimatedSwitcher(
              duration: const Duration(milliseconds: 160),
              transitionBuilder: (c, a) => ScaleTransition(scale: a, child: c),
              child: CircleButton(
                key: ValueKey(key),
                size: _h,
                filled: filled,
                semanticLabel: label,
                onPressed: action,
                icon: Icon(icon),
              ),
            );
          },
        ),
      ],
    );
  }
}
