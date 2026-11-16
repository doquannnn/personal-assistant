import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:image_picker/image_picker.dart';

import '../../data/conversation_store.dart';
import '../../data/image_format.dart';
import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/bolt_mark.dart';
import '../../widgets/primitives.dart';
import 'composer.dart';
import 'context_gauge.dart';
import 'markdown_message.dart';
import 'reply_activity.dart';

/// Ask / conversation screen. Empty state is the Siri-style idle mark in the
/// middle of an otherwise blank canvas; once a message is sent it becomes a
/// transcript with the composer pinned above the keyboard.
class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.store, required this.conversation});

  final ConversationStore store;
  final Conversation conversation;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _scroll = ScrollController();
  final _input = TextEditingController();
  final _focus = FocusNode();

  /// Photos picked for the next message.
  final _attachments = <ImageAttachment>[];
  final _picker = ImagePicker();

  /// Hermes takes up to 10 images per message; keep turns light for the
  /// local model.
  static const _maxImages = 4;

  /// Longest side sent. The server caps each image at 280 vision tokens
  /// (~800 px of detail, infra/llama-server.sh), so more pixels only cost
  /// upload time over mobile data.
  static const _maxSide = 1024.0;

  Conversation get c => widget.conversation;

  @override
  void initState() {
    super.initState();
    widget.store.addListener(_onStore);
    // Stored conversation: fetch the latest transcript (other devices may
    // have added turns).
    widget.store.open(c, force: true);
    // New conversation → open straight into typing, like Siri's type-to-ask.
    if (!c.remote && c.messages.isEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _focus.requestFocus());
    }
  }

  @override
  void dispose() {
    widget.store.removeListener(_onStore);
    _scroll.dispose();
    _input.dispose();
    _focus.dispose();
    super.dispose();
  }

  void _onStore() {
    if (!mounted) return;
    // A re-sync (app resumed, list refreshed) found newer turns from another
    // device: refetch while this chat is open.
    if (c.remote && !c.loaded) widget.store.open(c);
    setState(() {});
    // Transcript is reversed, so offset 0 is the newest line.
    if (_scroll.hasClients && _scroll.offset < 80) {
      _scroll.jumpTo(0);
    }
  }

  Future<void> _pick(ImageSource source) async {
    final room = _maxImages - _attachments.length;
    if (room <= 0) {
      _toast('Tối đa $_maxImages ảnh mỗi tin nhắn');
      return;
    }
    try {
      final files = source == ImageSource.camera
          ? [?await _picker.pickImage(
              source: ImageSource.camera,
              maxWidth: _maxSide,
              maxHeight: _maxSide,
              imageQuality: 85,
            )]
          : await _picker.pickMultiImage(
              maxWidth: _maxSide,
              maxHeight: _maxSide,
              imageQuality: 85,
              limit: room > 1 ? room : null,
            );
      if (files.isEmpty) return;
      final picked = [
        for (final f in files.take(room)) ImageAttachment(await toModelImage(await f.readAsBytes())),
      ];
      if (!mounted) return;
      setState(() => _attachments.addAll(picked));
      if (files.length > room) _toast('Chỉ lấy $room ảnh đầu (tối đa $_maxImages)');
      _focus.requestFocus();
    } catch (_) {
      _toast(source == ImageSource.camera ? 'Không mở được camera' : 'Không mở được thư viện ảnh');
    }
  }

  void _toast(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text), behavior: SnackBarBehavior.floating));
  }

  Future<void> _toggleMemory() async {
    final on = !c.memory;
    final ok = await widget.store.setMemory(c, on);
    if (!ok) {
      _toast('Không đổi được bộ nhớ. Thử lại sau.');
    } else {
      _toast(on
          ? 'Đã bật bộ nhớ cho hội thoại này'
          : 'Đã tắt bộ nhớ: hội thoại này không được ghi nhớ hay dùng ký ức');
    }
  }

  void _send([String? preset]) {
    final text = (preset ?? _input.text).trim();
    if (text.isEmpty && _attachments.isEmpty) return;
    // One reply at a time (the store follows a single stream). The send
    // button shows here even while another chat is answering: say why
    // nothing happens instead of dropping the message silently.
    if (widget.store.streamingId != null) {
      _toast('Trợ lý đang trả lời ở hội thoại khác. Gửi lại khi xong nhé.');
      return;
    }
    final images = List<ImageAttachment>.of(_attachments);
    _input.clear();
    setState(_attachments.clear);
    widget.store.send(c, text, images: images);
    if (_scroll.hasClients) {
      _scroll.animateTo(0, duration: const Duration(milliseconds: 240), curve: Curves.easeOut);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final streaming = widget.store.isStreaming(c);
    final empty = c.messages.isEmpty;

    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            _TopBar(
              title: empty ? null : c.title,
              usage: empty ? null : c.context,
              onBack: () => Navigator.of(context).maybePop(),
            ),
            Expanded(
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 260),
                child: empty && !c.loaded
                    // Fetching a stored transcript: blank, not the suggestions.
                    ? const SizedBox.expand(key: ValueKey('loading'))
                    : empty
                    ? _Idle(key: const ValueKey('idle'), onSuggestion: _send)
                    : GestureDetector(
                        key: const ValueKey('list'),
                        onTap: _focus.unfocus,
                        child: _Transcript(
                          controller: _scroll,
                          messages: c.messages,
                          streaming: streaming,
                          awaitingFirstToken: streaming && widget.store.awaitingFirstToken,
                          startedAt: streaming ? widget.store.replyStartedAt : null,
                        ),
                      ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
              child: Composer(
                controller: _input,
                focusNode: _focus,
                streaming: streaming,
                onSend: _send,
                onStop: widget.store.stop,
                onPickImage: _pick,
                attachments: _attachments,
                onRemoveAttachment: (i) => setState(() => _attachments.removeAt(i)),
                onVoice: () {},
                thinking: widget.store.thinking,
                onThinking: widget.store.setThinking,
                memory: c.memory,
                onMemory: _toggleMemory,
              ),
            ),
          ],
        ),
      ),
      backgroundColor: p.canvas,
    );
  }
}

class _TopBar extends StatelessWidget {
  const _TopBar({required this.title, required this.usage, required this.onBack});
  final String? title;
  /// Context-window fill, shown on the right once known.
  final ContextUsage? usage;
  final VoidCallback onBack;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
      child: Row(
        children: [
          CircleButton(
            semanticLabel: 'Quay lại',
            onPressed: onBack,
            icon: const Icon(Icons.arrow_back_ios_new_rounded),
          ),
          Expanded(
            child: AnimatedOpacity(
              opacity: title == null ? 0 : 1,
              duration: const Duration(milliseconds: 200),
              child: Text(
                title ?? '',
                textAlign: TextAlign.center,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: AppType.rowTitle.copyWith(color: p.textPrimary, fontSize: 18),
              ),
            ),
          ),
          // Same width as the back button, so the title stays centred.
          SizedBox(
            width: 44,
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 200),
              child: switch (usage) {
                null => const SizedBox.shrink(),
                final u => ContextGauge(key: const ValueKey('ctx'), usage: u),
              },
            ),
          ),
        ],
      ),
    );
  }
}

class _Idle extends StatelessWidget {
  const _Idle({super.key, required this.onSuggestion});
  final ValueChanged<String> onSuggestion;

  static const _suggestions = [
    'Hôm nay mình có lịch gì?',
    'Thời tiết Hà Nội thế nào?',
    'Tóm tắt ghi chú tuần này',
  ];

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return LayoutBuilder(
      builder: (context, box) {
        // Mark shrinks when the keyboard eats the space.
        final markSize = (box.maxHeight * 0.42).clamp(72.0, 176.0);
        return Column(
          children: [
            const Spacer(),
            BoltMark(
              size: markSize,
              style: BoltStyle.ring,
              color: Color.lerp(p.hairline, p.textFaint, 0.35),
            ),
            const Spacer(),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: Row(
                children: [
                  for (final s in _suggestions) ...[
                    _SuggestionChip(label: s, onTap: () => onSuggestion(s)),
                    const SizedBox(width: 8),
                  ],
                ],
              ),
            ),
          ],
        );
      },
    );
  }
}

class _SuggestionChip extends StatelessWidget {
  const _SuggestionChip({required this.label, required this.onTap});
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Pressable(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(AppRadius.pill),
          boxShadow: p.ring,
        ),
        child: Text(label, style: AppType.label.copyWith(color: p.textBody)),
      ),
    );
  }
}

class _Transcript extends StatelessWidget {
  const _Transcript({
    required this.controller,
    required this.messages,
    required this.streaming,
    required this.awaitingFirstToken,
    required this.startedAt,
  });

  final ScrollController controller;
  final List<Message> messages;
  final bool streaming;
  final bool awaitingFirstToken;
  final DateTime? startedAt;

  @override
  Widget build(BuildContext context) {
    return ListView.builder(
      controller: controller,
      reverse: true,
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
      itemCount: messages.length,
      itemBuilder: (context, i) {
        final idx = messages.length - 1 - i;
        final m = messages[idx];
        final isLast = idx == messages.length - 1;
        final prevSameRole = idx > 0 && messages[idx - 1].role == m.role;
        return Padding(
          padding: EdgeInsets.only(top: prevSameRole ? 8 : 24),
          child: m.role == Role.user
              ? _UserMessage(m)
              : _AssistantMessage(
                  m,
                  thinking: isLast && awaitingFirstToken,
                  live: isLast && streaming,
                  startedAt: isLast && streaming ? startedAt : null,
                ),
        );
      },
    );
  }
}

class _UserMessage extends StatelessWidget {
  const _UserMessage(this.m);
  final Message m;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final maxWidth = MediaQuery.sizeOf(context).width * 0.78;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        if (m.images.isNotEmpty)
          _SentPhotos(images: m.images, maxWidth: maxWidth),
        if (m.images.isNotEmpty && m.text.trim().isNotEmpty) const SizedBox(height: 6),
        if (m.text.trim().isNotEmpty)
          ConstrainedBox(
            constraints: BoxConstraints(maxWidth: maxWidth),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              decoration: BoxDecoration(
                color: p.inverted,
                borderRadius: BorderRadius.circular(20),
              ),
              child: SelectableText(
                m.text,
                style: AppType.message.copyWith(color: p.onInverted),
              ),
            ),
          ),
      ],
    );
  }
}

/// Photos above a user bubble: one large, or a row of squares. Tap to view.
/// A null entry is a photo sent from elsewhere (bytes not on this device).
class _SentPhotos extends StatelessWidget {
  const _SentPhotos({required this.images, required this.maxWidth});
  final List<ImageAttachment?> images;
  final double maxWidth;

  @override
  Widget build(BuildContext context) {
    final single = images.length == 1;
    final side = single ? math.min(maxWidth, 260.0) : 112.0;
    return Wrap(
      alignment: WrapAlignment.end,
      spacing: 6,
      runSpacing: 6,
      children: [
        for (final img in images)
          img == null
              ? _MissingPhoto(size: single ? 120 : side)
              : Pressable(
                  onTap: () => _PhotoViewer.open(context, img),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(18),
                    child: ConstrainedBox(
                      constraints: single
                          ? BoxConstraints(maxWidth: side, maxHeight: 320)
                          : BoxConstraints.tight(Size.square(side)),
                      child: Image.memory(
                        img.bytes,
                        fit: single ? BoxFit.contain : BoxFit.cover,
                        gaplessPlayback: true,
                        semanticLabel: 'Ảnh đã gửi',
                      ),
                    ),
                  ),
                ),
      ],
    );
  }
}

class _MissingPhoto extends StatelessWidget {
  const _MissingPhoto({required this.size});
  final double size;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      label: 'Ảnh (không có trên thiết bị này)',
      child: Container(
        width: size,
        height: size * 0.75,
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(18),
          boxShadow: p.ring,
        ),
        alignment: Alignment.center,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.image_outlined, color: p.textFaint, size: 26),
            const SizedBox(height: 4),
            Text('Ảnh', style: AppType.label.copyWith(color: p.textFaint)),
          ],
        ),
      ),
    );
  }
}

/// Full-screen photo with pinch-zoom; a tap or the X closes it.
class _PhotoViewer extends StatelessWidget {
  const _PhotoViewer(this.image);
  final ImageAttachment image;

  static void open(BuildContext context, ImageAttachment image) {
    Navigator.of(context).push(PageRouteBuilder<void>(
      opaque: false,
      barrierColor: Colors.black,
      transitionDuration: const Duration(milliseconds: 200),
      pageBuilder: (_, _, _) => _PhotoViewer(image),
      transitionsBuilder: (_, a, _, child) => FadeTransition(opacity: a, child: child),
    ));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      // Scaffold hands its body loose constraints: a bare Stack shrank to the
      // close button (76×76) and squeezed the Positioned.fill photo into it.
      body: Stack(
        fit: StackFit.expand,
        children: [
          GestureDetector(
            onTap: () => Navigator.of(context).pop(),
            child: InteractiveViewer(
              minScale: 1,
              maxScale: 5,
              child: Image.memory(
                image.bytes,
                fit: BoxFit.contain,
                gaplessPlayback: true,
                semanticLabel: 'Ảnh',
              ),
            ),
          ),
          Align(
            alignment: Alignment.topLeft,
            child: SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: CircleButton(
                  semanticLabel: 'Đóng',
                  onPressed: () => Navigator.of(context).pop(),
                  icon: const Icon(Icons.close_rounded),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _AssistantMessage extends StatelessWidget {
  const _AssistantMessage(
    this.m, {
    required this.thinking,
    required this.live,
    this.startedAt,
  });
  final Message m;
  final bool thinking;
  final bool live;
  final DateTime? startedAt;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final time = '${m.at.hour.toString().padLeft(2, '0')}:${m.at.minute.toString().padLeft(2, '0')}';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            BoltMark(size: 18, style: BoltStyle.ring, thinking: live, color: p.textPrimary),
            const SizedBox(width: 8),
            Text(
              thinking ? ReplyActivity.liveLabel(m.steps) : 'Trợ lý · $time',
              style: AppType.label.copyWith(color: p.textFaint),
            ),
          ],
        ),
        if (live && startedAt != null || m.responseTime != null) ...[
          const SizedBox(height: 8),
          ResponseTimeBar(
            startedAt: live ? startedAt : null,
            elapsed: live ? null : m.responseTime,
          ),
        ],
        if (m.steps.isNotEmpty) ...[
          const SizedBox(height: 6),
          ReplyActivity(steps: m.steps, live: live),
        ],
        if (!thinking) ...[
          const SizedBox(height: 8),
          AssistantMarkdown(m.text.trimRight(), live: live),
        ],
      ],
    );
  }
}

/// How long the assistant took to answer: a hairline track whose fill grows
/// with the elapsed time (square-root scale, full at one minute) plus a mono
/// readout. Ticks live while the reply streams ([startedAt]); otherwise shows
/// the final [elapsed].
class ResponseTimeBar extends StatefulWidget {
  const ResponseTimeBar({super.key, this.startedAt, this.elapsed})
      : assert(startedAt != null || elapsed != null);

  final DateTime? startedAt;
  final Duration? elapsed;

  static const _full = Duration(minutes: 1);

  /// 0.8s → "0,8s", 12.3s → "12s", 75s → "1p 15s".
  static String format(Duration d) {
    final ms = d.inMilliseconds;
    if (ms < 10000) return '${(ms / 1000).toStringAsFixed(1).replaceAll('.', ',')}s';
    if (ms < 60000) return '${(ms / 1000).round()}s';
    final s = d.inSeconds;
    return '${s ~/ 60}p ${(s % 60).toString().padLeft(2, '0')}s';
  }

  @override
  State<ResponseTimeBar> createState() => _ResponseTimeBarState();
}

class _ResponseTimeBarState extends State<ResponseTimeBar>
    with SingleTickerProviderStateMixin {
  late final Ticker _ticker = createTicker((_) => setState(() {}));

  bool get _live => widget.startedAt != null;

  @override
  void initState() {
    super.initState();
    if (_live) _ticker.start();
  }

  @override
  void didUpdateWidget(ResponseTimeBar old) {
    super.didUpdateWidget(old);
    if (_live && !_ticker.isActive) _ticker.start();
    if (!_live && _ticker.isActive) _ticker.stop();
  }

  @override
  void dispose() {
    _ticker.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final d = _live ? DateTime.now().difference(widget.startedAt!) : widget.elapsed!;
    final t = math.sqrt(
      (d.inMilliseconds / ResponseTimeBar._full.inMilliseconds).clamp(0.0, 1.0),
    );
    final label = ResponseTimeBar.format(d);
    return Semantics(
      label: _live ? 'Đang phản hồi, $label' : 'Phản hồi trong $label',
      child: ExcludeSemantics(
        child: Row(
          children: [
            Expanded(
              child: LayoutBuilder(
                builder: (context, box) => Container(
                  height: 2,
                  decoration: BoxDecoration(
                    color: p.hairline,
                    borderRadius: BorderRadius.circular(1),
                  ),
                  alignment: Alignment.centerLeft,
                  child: AnimatedContainer(
                    // Snaps while ticking; eases in when a stored value arrives.
                    duration: Duration(milliseconds: _live ? 0 : 400),
                    curve: Curves.easeOutCubic,
                    width: math.max(2, box.maxWidth * t),
                    decoration: BoxDecoration(
                      color: _live ? p.accent : p.textFaint,
                      borderRadius: BorderRadius.circular(1),
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 10),
            Text(
              label,
              style: AppType.label.copyWith(
                fontSize: 13,
                color: _live ? p.accent : p.textMuted,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
