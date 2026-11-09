import 'package:flutter/material.dart';

import '../../data/conversation_store.dart';
import '../../data/models.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/bolt_mark.dart';
import '../../widgets/primitives.dart';
import '../chat/chat_screen.dart';

/// Home: large-title conversation history grouped by recency, with floating
/// search (bottom-left) and compose (bottom-right) — Siri-app flow.
class ConversationsScreen extends StatefulWidget {
  const ConversationsScreen({super.key, required this.store});
  final ConversationStore store;

  @override
  State<ConversationsScreen> createState() => _ConversationsScreenState();
}

class _ConversationsScreenState extends State<ConversationsScreen> {
  final _query = TextEditingController();
  final _searchFocus = FocusNode();
  bool _searching = false;

  @override
  void dispose() {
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
                    sliver: SliverToBoxAdapter(child: _Header(onMenu: () {})),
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
                          padding: const EdgeInsets.fromLTRB(24, 28, 24, 4),
                          child: Eyebrow(g.label),
                        ),
                      ),
                      SliverList.separated(
                        itemCount: g.items.length,
                        separatorBuilder: (_, _) => const Padding(
                          padding: EdgeInsets.symmetric(horizontal: 24),
                          child: Hairline(),
                        ),
                        itemBuilder: (_, i) => _ConversationTile(
                          conversation: g.items[i],
                          onTap: () => _open(g.items[i]),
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

class _Group {
  _Group(this.label, this.items);
  final String label;
  final List<Conversation> items;
}

class _Header extends StatelessWidget {
  const _Header({required this.onMenu});
  final VoidCallback onMenu;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 8, 20, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              BoltMark(size: 22, style: BoltStyle.filled, knockout: p.canvas),
              const SizedBox(width: 8),
              Text('ASSISTANT', style: AppType.eyebrow.copyWith(color: p.textPrimary)),
              const Spacer(),
              CircleButton(
                semanticLabel: 'Tuỳ chọn',
                onPressed: onMenu,
                icon: const Icon(Icons.sort_rounded),
              ),
            ],
          ),
          const SizedBox(height: 24),
          Text('Hội thoại', style: AppType.title.copyWith(color: p.textPrimary)),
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
        padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 14),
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
                    style: AppType.bodyStrong.copyWith(color: p.textPrimary),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    conversation.preview,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: AppType.small.copyWith(color: p.textMuted),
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
      width: 56,
      height: 56,
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(AppRadius.md),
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
