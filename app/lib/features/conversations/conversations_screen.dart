import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/physics.dart';

import '../../data/conversation_store.dart';
import '../../data/memory_api.dart';
import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/bolt_mark.dart';
import '../../widgets/primitives.dart';
import '../chat/chat_screen.dart';
import '../memory/memory_screen.dart';

/// Home: large-title conversation history grouped by recency, with floating
/// search (bottom-left) and compose (bottom-right) — Siri-app flow.
class ConversationsScreen extends StatefulWidget {
  const ConversationsScreen({super.key, required this.store, this.memory});
  final ConversationStore store;

  /// Server of the memory screen; null hides its button (tests).
  final MemoryApi? memory;

  @override
  State<ConversationsScreen> createState() => _ConversationsScreenState();
}

class _ConversationsScreenState extends State<ConversationsScreen> {
  final _query = TextEditingController();
  final _searchFocus = FocusNode();
  bool _searching = false;

  /// Id of the row currently swiped open to its delete button (one at a time).
  final _openRow = ValueNotifier<String?>(null);

  @override
  void dispose() {
    _openRow.dispose();
    _query.dispose();
    _searchFocus.dispose();
    super.dispose();
  }

  void _open(Conversation? c) {
    _closeSearch();
    Navigator.of(context)
        .push(_fadeRoute(
          ChatScreen(store: widget.store, conversation: c ?? widget.store.create()),
        ))
        // Back on the list: re-sync with other devices.
        .then((_) => widget.store.load());
  }

  Future<void> _delete(Conversation c) async {
    if (_openRow.value == c.id) _openRow.value = null;
    final ok = await widget.store.delete(c);
    if (!ok && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Không xoá được hội thoại. Thử lại sau.')),
      );
    }
  }

  VoidCallback? get _openMemory {
    final api = widget.memory;
    if (api == null) return null;
    return () {
      _closeSearch();
      Navigator.of(context).push(_fadeRoute(MemoryScreen(api: api)));
    };
  }

  void _openSearch() {
    setState(() => _searching = true);
    _searchFocus.requestFocus();
  }

  void _closeSearch() {
    if (!_searching) return;
    _query.clear();
    _searchFocus.unfocus();
    setState(() => _searching = false);
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final bottomInset = MediaQuery.paddingOf(context).bottom;

    return Scaffold(
      body: ListenableBuilder(
        listenable: Listenable.merge([widget.store, _query]),
        builder: (context, _) {
          final groups = _group(_filter(widget.store.items, _query.text));
          return Stack(
            children: [
              CustomScrollView(
                slivers: [
                  SliverSafeArea(
                    bottom: false,
                    sliver: SliverToBoxAdapter(child: _Header(onMemory: _openMemory)),
                  ),
                  if (widget.store.loading)
                    const SliverFillRemaining(
                      child: Center(child: BoltMark(size: 40, style: BoltStyle.ring, thinking: true)),
                    )
                  else if (groups.isEmpty)
                    SliverFillRemaining(
                      hasScrollBody: false,
                      child: _Empty(searching: _query.text.isNotEmpty),
                    )
                  else
                    for (final g in groups) ...[
                      SliverToBoxAdapter(
                        child: Padding(
                          padding: const EdgeInsets.fromLTRB(20, 28, 20, 2),
                          child: Text(
                            g.label,
                            style: AppType.sectionHeader.copyWith(color: p.textFaint),
                          ),
                        ),
                      ),
                      SliverList.separated(
                        itemCount: g.items.length,
                        separatorBuilder: (_, _) => const Padding(
                          padding: EdgeInsets.symmetric(horizontal: 20),
                          child: Hairline(),
                        ),
                        itemBuilder: (_, i) => SwipeToDelete(
                          key: ValueKey(g.items[i].id),
                          id: g.items[i].id,
                          openRow: _openRow,
                          onDelete: () => _delete(g.items[i]),
                          child: _ConversationTile(
                            conversation: g.items[i],
                            onTap: () => _open(g.items[i]),
                          ),
                        ),
                      ),
                    ],
                  SliverToBoxAdapter(child: SizedBox(height: 120 + bottomInset)),
                ],
              ),
              // Fade content into the canvas behind the floating controls.
              Positioned(
                left: 0,
                right: 0,
                bottom: 0,
                height: 120 + bottomInset,
                child: IgnorePointer(
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [p.canvas.withValues(alpha: 0), p.canvas],
                        stops: const [0, 0.6],
                      ),
                    ),
                  ),
                ),
              ),
              Positioned(
                left: 20,
                right: 20,
                bottom: 16 + bottomInset,
                child: _BottomBar(
                  searching: _searching,
                  controller: _query,
                  focusNode: _searchFocus,
                  onSearch: _openSearch,
                  onCloseSearch: _closeSearch,
                  onCompose: () => _open(null),
                ),
              ),
            ],
          );
        },
      ),
    );
  }

  static List<Conversation> _filter(List<Conversation> items, String q) {
    final query = q.trim().toLowerCase();
    if (query.isEmpty) return items;
    return items
        .where((c) =>
            c.title.toLowerCase().contains(query) ||
            c.preview.toLowerCase().contains(query))
        .toList();
  }

  static List<_Group> _group(List<Conversation> items) {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    String label(DateTime d) {
      final day = DateTime(d.year, d.month, d.day);
      final diff = today.difference(day).inDays;
      if (diff <= 0) return 'Hôm nay';
      if (diff == 1) return 'Hôm qua';
      if (diff < 7) return '7 ngày qua';
      if (diff < 30) return '30 ngày qua';
      return d.year == now.year ? 'Tháng ${d.month}' : 'Tháng ${d.month}, ${d.year}';
    }

    final groups = <_Group>[];
    for (final c in items) {
      final l = label(c.updatedAt);
      if (groups.isEmpty || groups.last.label != l) groups.add(_Group(l, []));
      groups.last.items.add(c);
    }
    return groups;
  }
}

/// Swipe right on a row: a light swipe parks it open on an X button (tap to
/// delete); a hard fling or a drag past ~55% of the width deletes at once.
/// Tapping a parked row, or opening another one, closes it again.
class SwipeToDelete extends StatefulWidget {
  const SwipeToDelete({
    super.key,
    required this.id,
    required this.openRow,
    required this.onDelete,
    required this.child,
  });

  final String id;
  final ValueNotifier<String?> openRow;
  final VoidCallback onDelete;
  final Widget child;

  static const revealWidth = 76.0;
  static const _flingVelocity = 1100.0; // px/s
  static const _deleteFraction = 0.55;

  @override
  State<SwipeToDelete> createState() => _SwipeToDeleteState();
}

class _SwipeToDeleteState extends State<SwipeToDelete> with TickerProviderStateMixin {
  // Offset of the row in px; driven by the drag, then animated to rest.
  late final _slide = AnimationController.unbounded(vsync: this);
  late final _collapse = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 220),
    value: 1,
  );
  double _width = 1;
  bool _deleting = false;

  double get _dx => _slide.value;

  @override
  void initState() {
    super.initState();
    widget.openRow.addListener(_onOpenRow);
  }

  @override
  void dispose() {
    widget.openRow.removeListener(_onOpenRow);
    _slide.dispose();
    _collapse.dispose();
    super.dispose();
  }

  void _onOpenRow() {
    if (widget.openRow.value != widget.id && _dx > 0 && !_deleting) _settle(0);
  }

  void _settle(double to, {double velocity = 0}) {
    _slide.animateWith(SpringSimulation(
      const SpringDescription(mass: 1, stiffness: 520, damping: 42),
      _dx,
      to,
      velocity,
    ));
  }

  void _onUpdate(DragUpdateDetails d) {
    if (_deleting) return;
    if (widget.openRow.value != widget.id) widget.openRow.value = widget.id;
    // Right only; rubber-band past the delete threshold.
    final limit = _width * SwipeToDelete._deleteFraction;
    var next = _dx + d.delta.dx;
    if (next > limit) next = _dx + d.delta.dx * 0.5;
    _slide.value = next.clamp(0.0, _width);
  }

  void _onEnd(DragEndDetails d) {
    if (_deleting) return;
    final v = d.primaryVelocity ?? 0;
    if (v > SwipeToDelete._flingVelocity || _dx > _width * SwipeToDelete._deleteFraction) {
      _remove(velocity: v);
    } else if (v < -300 || _dx < SwipeToDelete.revealWidth / 2) {
      _close(velocity: v);
    } else {
      _settle(SwipeToDelete.revealWidth, velocity: v);
    }
  }

  void _close({double velocity = 0}) {
    if (widget.openRow.value == widget.id) widget.openRow.value = null;
    _settle(0, velocity: velocity);
  }

  Future<void> _remove({double velocity = 0}) async {
    if (_deleting) return;
    setState(() => _deleting = true);
    await _slide.animateTo(_width,
        duration: const Duration(milliseconds: 180), curve: Curves.easeOutCubic);
    await _collapse.animateTo(0, curve: Curves.easeInOutCubic);
    widget.onDelete();
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return SizeTransition(
      sizeFactor: _collapse,
      alignment: Alignment.topCenter,
      child: LayoutBuilder(builder: (context, box) {
        _width = box.maxWidth;
        return GestureDetector(
          behavior: HitTestBehavior.translucent,
          onHorizontalDragUpdate: _onUpdate,
          onHorizontalDragEnd: _onEnd,
          child: AnimatedBuilder(
            animation: _slide,
            builder: (context, child) {
              final dx = _dx.clamp(0.0, _width);
              final open = dx > 0.5;
              // Past the delete threshold the X grows as a "let go to delete" cue.
              final armed = dx > _width * SwipeToDelete._deleteFraction;
              final reveal = (dx / SwipeToDelete.revealWidth).clamp(0.0, 1.0);
              return Stack(
                children: [
                  if (open)
                    Positioned(
                      left: 0,
                      top: 0,
                      bottom: 0,
                      width: math.max(dx, SwipeToDelete.revealWidth),
                      child: Center(
                        child: Opacity(
                          opacity: reveal,
                          child: AnimatedScale(
                            scale: (armed || _deleting ? 1.2 : 1.0) * (0.6 + 0.4 * reveal),
                            duration: const Duration(milliseconds: 140),
                            child: CircleButton(
                              size: 40,
                              filled: true,
                              semanticLabel: 'Xoá hội thoại',
                              onPressed: _deleting ? null : _remove,
                              icon: const Icon(Icons.close_rounded),
                            ),
                          ),
                        ),
                      ),
                    ),
                  Transform.translate(
                    offset: Offset(dx, 0),
                    child: ColoredBox(
                      color: p.canvas,
                      child: open && !_deleting
                          // Parked open: a tap on the row closes it instead of opening.
                          ? GestureDetector(
                              behavior: HitTestBehavior.opaque,
                              onTap: _close,
                              child: AbsorbPointer(child: child),
                            )
                          : child,
                    ),
                  ),
                ],
              );
            },
            child: widget.child,
          ),
        );
      }),
    );
  }
}

class _Group {
  _Group(this.label, this.items);
  final String label;
  final List<Conversation> items;
}

class _Header extends StatelessWidget {
  const _Header({required this.onMemory});
  final VoidCallback? onMemory;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              BoltMark(size: 22, style: BoltStyle.filled, knockout: p.canvas),
              const SizedBox(width: 8),
              Text('ASSISTANT', style: AppType.eyebrow.copyWith(color: p.textPrimary)),
              const Spacer(),
              if (onMemory != null)
                CircleButton(
                  semanticLabel: 'Ký ức',
                  onPressed: onMemory,
                  icon: const Icon(Icons.psychology_outlined),
                ),
            ],
          ),
          const SizedBox(height: 28),
          Text('Hội thoại', style: AppType.largeTitle.copyWith(color: p.textPrimary)),
        ],
      ),
    );
  }
}

class _ConversationTile extends StatelessWidget {
  const _ConversationTile({required this.conversation, required this.onTap});
  final Conversation conversation;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Pressable(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    conversation.title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.rowTitle.copyWith(color: p.textPrimary),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    conversation.preview,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.rowPreview.copyWith(color: p.textMuted),
                  ),
                ],
              ),
            ),
            if (conversation.hasAttachment) ...[
              const SizedBox(width: 16),
              _Thumb(),
            ],
          ],
        ),
      ),
    );
  }
}

/// Placeholder attachment preview — hairline card, mono stamp.
class _Thumb extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      width: 64,
      height: 64,
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(14),
        boxShadow: p.ring,
      ),
      alignment: Alignment.center,
      child: Icon(Icons.image_outlined, size: 20, color: p.textFaint),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty({required this.searching});
  final bool searching;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          BoltMark(size: 56, style: BoltStyle.ring, color: p.hairline),
          const SizedBox(height: 16),
          Text(
            searching ? 'Không tìm thấy hội thoại' : 'Chưa có hội thoại nào',
            style: AppType.small.copyWith(color: p.textMuted),
          ),
        ],
      ),
    );
  }
}

class _BottomBar extends StatelessWidget {
  const _BottomBar({
    required this.searching,
    required this.controller,
    required this.focusNode,
    required this.onSearch,
    required this.onCloseSearch,
    required this.onCompose,
  });

  final bool searching;
  final TextEditingController controller;
  final FocusNode focusNode;
  final VoidCallback onSearch;
  final VoidCallback onCloseSearch;
  final VoidCallback onCompose;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    const h = 52.0;
    return SizedBox(
      height: h,
      child: Row(
        children: [
          Expanded(
            child: Align(
              alignment: Alignment.centerLeft,
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 220),
                switchInCurve: Curves.easeOutCubic,
                transitionBuilder: (child, a) => FadeTransition(
                  opacity: a,
                  child: SizeTransition(
                    sizeFactor: a,
                    axis: Axis.horizontal,
                    alignment: Alignment.centerLeft,
                    child: child,
                  ),
                ),
                child: searching
                    ? Container(
                        key: const ValueKey('field'),
                        height: h,
                        padding: const EdgeInsets.only(left: 16, right: 6),
                        decoration: BoxDecoration(
                          color: p.surface,
                          borderRadius: BorderRadius.circular(AppRadius.pill),
                          boxShadow: p.ring,
                        ),
                        child: Row(
                          children: [
                            Icon(Icons.search_rounded, size: 20, color: p.textMuted),
                            const SizedBox(width: 8),
                            Expanded(
                              child: TextField(
                                controller: controller,
                                focusNode: focusNode,
                                style: AppType.body.copyWith(color: p.textPrimary),
                                decoration: InputDecoration.collapsed(
                                  hintText: 'Tìm hội thoại',
                                  hintStyle: AppType.body.copyWith(color: p.textFaint),
                                ),
                              ),
                            ),
                            CircleButton(
                              size: 40,
                              semanticLabel: 'Đóng tìm kiếm',
                              onPressed: onCloseSearch,
                              icon: const Icon(Icons.close_rounded),
                            ),
                          ],
                        ),
                      )
                    : CircleButton(
                        key: const ValueKey('btn'),
                        size: h,
                        semanticLabel: 'Tìm kiếm',
                        onPressed: onSearch,
                        icon: const Icon(Icons.search_rounded),
                      ),
              ),
            ),
          ),
          const SizedBox(width: 12),
          CircleButton(
            size: h,
            filled: true,
            semanticLabel: 'Hội thoại mới',
            onPressed: onCompose,
            icon: const Icon(Icons.edit_outlined),
          ),
        ],
      ),
    );
  }
}

Route<T> _fadeRoute<T>(Widget page) => PageRouteBuilder<T>(
      transitionDuration: const Duration(milliseconds: 280),
      reverseTransitionDuration: const Duration(milliseconds: 220),
      pageBuilder: (_, _, _) => page,
      transitionsBuilder: (_, a, _, child) {
        final curved = CurvedAnimation(parent: a, curve: Curves.easeOutCubic);
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween(begin: 0.98, end: 1.0).animate(curved),
            child: child,
          ),
        );
      },
    );
