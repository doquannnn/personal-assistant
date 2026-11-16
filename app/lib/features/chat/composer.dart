import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';
import 'attach_menu.dart';
import 'thinking_picker.dart';

///       (Suy nghĩ · Tự động ▾) (bộ nhớ)
/// [+]  ( [ảnh] [ảnh]          )  [mic | send | stop]
///      ( Hỏi bất cứ điều gì   )
///
/// + opens the Siri-style attach menu (Camera / Ảnh); picked photos sit as
/// thumbnails inside the field until sent.
class Composer extends StatelessWidget {
  const Composer({
    super.key,
    required this.controller,
    required this.focusNode,
    required this.streaming,
    required this.onSend,
    required this.onStop,
    required this.onPickImage,
    required this.attachments,
    required this.onRemoveAttachment,
    required this.onVoice,
    required this.thinking,
    required this.onThinking,
    this.memory = true,
    this.onMemory,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final bool streaming;
  final VoidCallback onSend;
  final VoidCallback onStop;
  final ValueChanged<ImageSource> onPickImage;
  final List<ImageAttachment> attachments;
  final ValueChanged<int> onRemoveAttachment;
  final VoidCallback onVoice;
  final ThinkingLevel thinking;
  final ValueChanged<ThinkingLevel> onThinking;
  /// Long-term memory (mem0) for this conversation; no button without [onMemory].
  final bool memory;
  final VoidCallback? onMemory;

  static const _h = 52.0;

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(left: _h + 10, bottom: 8),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(child: ThinkingButton(level: thinking, onChanged: onThinking)),
              if (onMemory case final toggle?) ...[
                const SizedBox(width: 8),
                MemoryButton(on: memory, onPressed: toggle),
              ],
            ],
          ),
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
        Builder(
          builder: (context) => CircleButton(
            size: _h,
            semanticLabel: 'Đính kèm',
            onPressed: () => _openMenu(context),
            icon: const Icon(Icons.add_rounded),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Container(
            constraints: const BoxConstraints(minHeight: _h),
            padding: EdgeInsets.fromLTRB(
              attachments.isEmpty ? 20 : 8,
              attachments.isEmpty ? 14 : 8,
              20,
              14,
            ),
            decoration: BoxDecoration(
              color: p.surface,
              borderRadius: BorderRadius.circular(_h / 2),
              boxShadow: p.ring,
            ),
            alignment: Alignment.centerLeft,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (attachments.isNotEmpty) ...[
                  _Thumbnails(images: attachments, onRemove: onRemoveAttachment),
                  const SizedBox(height: 10),
                ],
                Padding(
                  padding: EdgeInsets.only(left: attachments.isEmpty ? 0 : 12),
                  child: _field(context),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(width: 10),
        ValueListenableBuilder(
          valueListenable: controller,
          builder: (context, value, _) {
            final canSend = value.text.trim().isNotEmpty || attachments.isNotEmpty;
            final (key, icon, label, action, filled) = streaming
                ? ('stop', Icons.stop_rounded, 'Dừng', onStop, true)
                : canSend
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

  Future<void> _openMenu(BuildContext buttonContext) async {
    // iOS Safari always answers a photo file input with its own sheet
    // (Photo Library / Take Photo / Choose File): a web page can't open the
    // library directly. Go straight to that sheet instead of stacking our
    // menu in front of it. Must stay synchronous: Safari only opens the
    // picker inside the tap's user gesture.
    if (kIsWeb && defaultTargetPlatform == TargetPlatform.iOS) {
      onPickImage(ImageSource.gallery);
      return;
    }
    final box = buttonContext.findRenderObject()! as RenderBox;
    final anchor = box.localToGlobal(Offset.zero) & box.size;
    final source = await showAttachMenu(buttonContext, anchor: anchor);
    if (source != null) onPickImage(source);
  }

  void _insertNewline() {
    final value = controller.value;
    final sel = value.selection;
    final start = sel.isValid ? sel.start : value.text.length;
    final end = sel.isValid ? sel.end : value.text.length;
    controller.value = value.copyWith(
      text: value.text.replaceRange(start, end, '\n'),
      selection: TextSelection.collapsed(offset: start + 1),
      composing: TextRange.empty,
    );
  }

  Widget _field(BuildContext context) {
    final p = context.palette;
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.enter): () {
          if (!streaming) onSend();
        },
        // Enter sends, so the field's own newline never fires: insert it here.
        const SingleActivator(LogicalKeyboardKey.enter, shift: true):
            _insertNewline,
      },
      child: TextField(
        controller: controller,
        focusNode: focusNode,
        minLines: 1,
        maxLines: 5,
        textInputAction: TextInputAction.send,
        // On web the engine submits on every Enter, Shift+Enter included
        // (text_editing.dart maybeSendAction): that one is a newline instead.
        // ...and keep focus there, unlike the default submit which unfocuses.
        onEditingComplete: () {
          controller.clearComposing();
          if (!HardwareKeyboard.instance.isShiftPressed) focusNode.unfocus();
        },
        onSubmitted: (_) {
          if (streaming || HardwareKeyboard.instance.isShiftPressed) return;
          onSend();
        },
        style: AppType.message.copyWith(color: p.textPrimary, height: 1.4),
        decoration: InputDecoration.collapsed(
          hintText: 'Hỏi bất cứ điều gì',
          hintStyle: AppType.message.copyWith(color: p.textFaint, height: 1.4),
        ),
      ),
    );
  }
}

/// Picked photos inside the input pill, each with a remove badge.
class _Thumbnails extends StatelessWidget {
  const _Thumbnails({required this.images, required this.onRemove});
  final List<ImageAttachment> images;
  final ValueChanged<int> onRemove;

  static const _size = 68.0;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return SizedBox(
      height: _size,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: images.length,
        separatorBuilder: (_, _) => const SizedBox(width: 8),
        itemBuilder: (context, i) => Stack(
          children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(18),
              child: Image.memory(
                images[i].bytes,
                width: _size,
                height: _size,
                fit: BoxFit.cover,
                gaplessPlayback: true,
                cacheWidth: (_size * MediaQuery.devicePixelRatioOf(context)).round(),
              ),
            ),
            Positioned(
              top: 4,
              right: 4,
              child: Semantics(
                button: true,
                label: 'Bỏ ảnh',
                child: Pressable(
                  onTap: () => onRemove(i),
                  child: Container(
                    width: 22,
                    height: 22,
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.6),
                      shape: BoxShape.circle,
                      border: Border.all(color: p.surface.withValues(alpha: 0.8)),
                    ),
                    child: const Icon(Icons.close_rounded, size: 14, color: Colors.white),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Icon-only switch for long-term memory (mem0): a memory chip, struck
/// through and muted when off.
class MemoryButton extends StatelessWidget {
  const MemoryButton({super.key, required this.on, required this.onPressed});
  final bool on;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final fg = on ? p.textPrimary : p.textFaint;
    return Semantics(
      button: true,
      toggled: on,
      label: on ? 'Bộ nhớ: bật' : 'Bộ nhớ: tắt',
      excludeSemantics: true,
      child: Tooltip(
        message: on ? 'Bộ nhớ: bật' : 'Bộ nhớ: tắt',
        child: Pressable(
          onTap: onPressed,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 160),
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: p.surface,
              shape: BoxShape.circle,
              boxShadow: p.ring,
            ),
            child: Stack(
              alignment: Alignment.center,
              children: [
                Icon(Icons.memory_rounded, size: 16, color: fg),
                if (!on)
                  CustomPaint(size: const Size(18, 18), painter: _Slash(fg, p.surface)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Diagonal strike with a gap in the background colour, like the "off"
/// variants of system icons.
class _Slash extends CustomPainter {
  _Slash(this.color, this.gap);
  final Color color, gap;

  @override
  void paint(Canvas canvas, Size size) {
    final a = Offset(size.width * 0.12, size.height * 0.12);
    final b = Offset(size.width * 0.88, size.height * 0.88);
    canvas
      ..drawLine(a, b, Paint()
        ..color = gap
        ..strokeWidth = 4
        ..strokeCap = StrokeCap.round)
      ..drawLine(a, b, Paint()
        ..color = color
        ..strokeWidth = 1.6
        ..strokeCap = StrokeCap.round);
  }

  @override
  bool shouldRepaint(_Slash old) => old.color != color || old.gap != gap;
}
