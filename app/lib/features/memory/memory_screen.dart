import 'dart:async';

import 'package:flutter/material.dart';

import '../../data/hermes_client.dart' show AuthRequired;
import '../../data/memory_api.dart';
import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/bolt_mark.dart';
import '../../widgets/primitives.dart';

/// Long-term memory: browse and delete, review what the cleanup job suggests,
/// restore from the trash. Nothing changes without a tap here.
class MemoryScreen extends StatefulWidget {
  const MemoryScreen({super.key, required this.api});
  final MemoryApi api;

  @override
  State<MemoryScreen> createState() => _MemoryScreenState();
}

enum _Tab {
  list('Ký ức'),
  proposals('Đề xuất'),
  trash('Thùng rác');

  const _Tab(this.label);
  final String label;
}

class _MemoryScreenState extends State<MemoryScreen> {
  _Tab _tab = _Tab.list;
  int _pending = 0;

  @override
  void initState() {
    super.initState();
    _refreshPending();
  }

  Future<void> _refreshPending() async {
    try {
      final n = (await widget.api.proposals()).length;
      if (mounted) setState(() => _pending = n);
    } catch (_) {
      // Only the badge: the tab itself reports errors.
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
              child: CircleButton(
                semanticLabel: 'Quay lại',
                onPressed: () => Navigator.of(context).maybePop(),
                icon: const Icon(Icons.arrow_back_rounded),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 20, 20, 16),
              child: Text('Ký ức', style: AppType.largeTitle.copyWith(color: p.textPrimary)),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20),
              child: Row(
                children: [
                  for (final t in _Tab.values) ...[
                    if (t != _Tab.values.first) const SizedBox(width: 6),
                    Expanded(
                      child: _TabChip(
                        label: t == _Tab.proposals && _pending > 0 ? '${t.label} ($_pending)' : t.label,
                        selected: t == _tab,
                        onTap: () => setState(() => _tab = t),
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(height: 12),
            Expanded(
              child: switch (_tab) {
                _Tab.list => _ListTab(key: const ValueKey('list'), api: widget.api),
                _Tab.proposals =>
                  _ProposalsTab(key: const ValueKey('proposals'), api: widget.api, onChanged: _refreshPending),
                _Tab.trash => _TrashTab(key: const ValueKey('trash'), api: widget.api),
              },
            ),
          ],
        ),
      ),
    );
  }
}

class _TabChip extends StatelessWidget {
  const _TabChip({required this.label, required this.selected, required this.onTap});
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      button: true,
      selected: selected,
      child: Pressable(
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: 44),
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: 8),
          decoration: BoxDecoration(
            color: selected ? p.inverted : p.surface,
            borderRadius: BorderRadius.circular(AppRadius.pill),
            boxShadow: selected ? null : p.ring,
          ),
          child: FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(label,
                maxLines: 1, style: AppType.label.copyWith(color: selected ? p.onInverted : p.textPrimary)),
          ),
        ),
      ),
    );
  }
}

String _day(DateTime? d) => d == null
    ? ''
    : '${d.day.toString().padLeft(2, '0')}/${d.month.toString().padLeft(2, '0')}/${d.year}';

String _errorText(Object e) => switch (e) {
      AuthRequired() => 'API key không hợp lệ.',
      MemoryChanged() => 'Ký ức đã thay đổi nên chưa áp dụng gì. Danh sách đã được tải lại.',
      MemoryBackupFailed() => 'Chưa sao lưu được bộ nhớ nên chưa thay đổi gì. Thử lại sau.',
      _ => 'Không kết nối được tới máy chủ. Thử lại sau.',
    };

void _toast(BuildContext context, String text) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(text)));
}

/// Loads a list and shows its loading, error and empty states.
mixin _Loader<T, W extends StatefulWidget> on State<W> {
  List<T>? items;
  Object? error;
  int _request = 0;

  Future<List<T>> fetch();

  Future<void> reload() async {
    final id = ++_request;
    try {
      final got = await fetch();
      if (!mounted || id != _request) return;
      setState(() {
        items = got;
        error = null;
      });
    } catch (e) {
      if (!mounted || id != _request) return;
      setState(() => error = e);
    }
  }

  /// Runs a change, reports failure, and always shows the server's state after.
  Future<bool> act(Future<void> Function() change, {String? done}) async {
    try {
      await change();
      if (mounted && done != null) _toast(context, done);
      await reload();
      return true;
    } catch (e) {
      if (mounted) _toast(context, _errorText(e));
      await reload();
      return false;
    }
  }

  Widget body(String empty, Widget Function(List<T>) list) {
    final p = context.palette;
    final got = items;
    if (got == null && error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(_errorText(error!), textAlign: TextAlign.center, style: AppType.small.copyWith(color: p.textMuted)),
              const SizedBox(height: 12),
              _Button(label: 'Thử lại', onTap: reload),
            ],
          ),
        ),
      );
    }
    if (got == null) {
      return const Center(child: BoltMark(size: 40, style: BoltStyle.ring, thinking: true));
    }
    if (got.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Text(empty, textAlign: TextAlign.center, style: AppType.small.copyWith(color: p.textMuted)),
        ),
      );
    }
    return list(got);
  }
}

class _Button extends StatelessWidget {
  const _Button({required this.label, required this.onTap, this.filled = false});
  final String label;
  final VoidCallback? onTap;
  final bool filled;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      button: true,
      child: Pressable(
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: 44, minWidth: 88),
          alignment: Alignment.center,
          padding: const EdgeInsets.symmetric(horizontal: 16),
          decoration: BoxDecoration(
            color: filled ? p.inverted : p.surface,
            borderRadius: BorderRadius.circular(AppRadius.pill),
            boxShadow: filled ? null : p.ring,
          ),
          child: Text(label, style: AppType.label.copyWith(color: filled ? p.onInverted : p.textPrimary)),
        ),
      ),
    );
  }
}

// — Danh sách ————————————————————————————————————————————————————————————

class _ListTab extends StatefulWidget {
  const _ListTab({super.key, required this.api});
  final MemoryApi api;

  @override
  State<_ListTab> createState() => _ListTabState();
}

class _ListTabState extends State<_ListTab> with _Loader<MemoryItem, _ListTab> {
  final _query = TextEditingController();
  Timer? _debounce;

  @override
  Future<List<MemoryItem>> fetch() => widget.api.list(query: _query.text);

  @override
  void initState() {
    super.initState();
    reload();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _query.dispose();
    super.dispose();
  }

  void _onQuery(String _) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 300), reload);
  }

  Future<void> _delete(MemoryItem m) async {
    final p = context.palette;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: p.surface,
        title: Text('Xoá ký ức này?', style: AppType.rowTitle.copyWith(color: p.textPrimary)),
        content: Text('${m.text}\n\nKý ức sẽ vào thùng rác, khôi phục được trong 30 ngày.',
            style: AppType.body.copyWith(color: p.textBody)),
        actions: [
          _Button(label: 'Huỷ', onTap: () => Navigator.of(ctx).pop(false)),
          _Button(label: 'Xoá', filled: true, onTap: () => Navigator.of(ctx).pop(true)),
        ],
      ),
    );
    if (ok == true) await act(() => widget.api.delete(m), done: 'Đã chuyển vào thùng rác.');
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
          child: Container(
            height: 48,
            padding: const EdgeInsets.symmetric(horizontal: 16),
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
                    controller: _query,
                    onChanged: _onQuery,
                    style: AppType.body.copyWith(color: p.textPrimary),
                    decoration: InputDecoration.collapsed(
                      hintText: 'Tìm ký ức',
                      hintStyle: AppType.body.copyWith(color: p.textFaint),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
        Expanded(
          child: body(
            _query.text.trim().isEmpty ? 'Chưa có ký ức nào.' : 'Không tìm thấy ký ức.',
            (list) => ListView.separated(
              padding: EdgeInsets.fromLTRB(20, 4, 8, 24 + MediaQuery.paddingOf(context).bottom),
              itemCount: list.length,
              separatorBuilder: (_, _) => const Hairline(),
              itemBuilder: (_, i) => _MemoryRow(memory: list[i], onDelete: () => _delete(list[i])),
            ),
          ),
        ),
      ],
    );
  }
}

class _MemoryRow extends StatelessWidget {
  const _MemoryRow({required this.memory, required this.onDelete});
  final MemoryItem memory;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(memory.text, style: AppType.body.copyWith(color: p.textPrimary)),
                const SizedBox(height: 4),
                Text(_day(memory.createdAt), style: AppType.caption.copyWith(color: p.textMuted)),
              ],
            ),
          ),
          const SizedBox(width: 8),
          CircleButton(
            semanticLabel: 'Xoá ký ức',
            onPressed: onDelete,
            icon: const Icon(Icons.delete_outline_rounded),
          ),
        ],
      ),
    );
  }
}

// — Đề xuất ————————————————————————————————————————————————————————————

class _ProposalsTab extends StatefulWidget {
  const _ProposalsTab({super.key, required this.api, required this.onChanged});
  final MemoryApi api;
  final VoidCallback onChanged;

  @override
  State<_ProposalsTab> createState() => _ProposalsTabState();
}

class _ProposalsTabState extends State<_ProposalsTab> with _Loader<Proposal, _ProposalsTab> {
  @override
  Future<List<Proposal>> fetch() => widget.api.proposals();

  @override
  void initState() {
    super.initState();
    reload();
  }

  Future<void> _decide(Future<void> Function() change, String done) async {
    await act(change, done: done);
    widget.onChanged();
  }

  @override
  Widget build(BuildContext context) => body(
        'Chưa có đề xuất nào.',
        (list) => ListView.separated(
          padding: EdgeInsets.fromLTRB(20, 4, 20, 24 + MediaQuery.paddingOf(context).bottom),
          itemCount: list.length,
          separatorBuilder: (_, _) => const SizedBox(height: 12),
          itemBuilder: (_, i) {
            final proposal = list[i];
            return _ProposalCard(
              key: ValueKey(proposal.id),
              proposal: proposal,
              onApprove: (keep) => _decide(() => widget.api.approve(proposal, keepId: keep),
                  'Đã áp dụng. Bản bị bỏ nằm trong thùng rác 30 ngày.'),
              onDismiss: () => _decide(() => widget.api.dismiss(proposal), 'Đã bỏ qua đề xuất.'),
            );
          },
        ),
      );
}

class _ProposalCard extends StatefulWidget {
  const _ProposalCard({super.key, required this.proposal, required this.onApprove, required this.onDismiss});
  final Proposal proposal;
  final ValueChanged<String?> onApprove;
  final VoidCallback onDismiss;

  @override
  State<_ProposalCard> createState() => _ProposalCardState();
}

class _ProposalCardState extends State<_ProposalCard> {
  String? _choice;

  Proposal get _p => widget.proposal;
  bool get _isConflict => _p.type == ProposalType.conflict;

  /// The state after approving, in words: what the user is agreeing to.
  String get _after {
    switch (_p.type) {
      case ProposalType.duplicate:
        if (_p.mergedText != null) return _p.mergedText!;
        return _p.members.firstWhere((m) => m.id == _p.keepId, orElse: () => _p.members.first).text;
      case ProposalType.conflict:
        final keep = _p.members.where((m) => m.id == _choice).firstOrNull;
        return keep?.text ?? 'Chọn bản đúng ở trên.';
      case ProposalType.notUserFact || ProposalType.relearned:
        return 'Ký ức này chuyển vào thùng rác.';
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(14),
        boxShadow: p.ring,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Eyebrow(_p.type.label),
          const SizedBox(height: 6),
          Text(_p.reason, style: AppType.body.copyWith(color: p.textPrimary)),
          const SizedBox(height: 14),
          Eyebrow(_isConflict ? 'Chọn bản đúng' : 'Trước'),
          const SizedBox(height: 4),
          for (final m in _p.members)
            _isConflict
                ? _Choice(memory: m, selected: _choice == m.id, onTap: () => setState(() => _choice = m.id))
                : Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: _Version(memory: m),
                  ),
          const SizedBox(height: 10),
          const Eyebrow('Sau'),
          const SizedBox(height: 4),
          Text(_after, style: AppType.body.copyWith(color: p.textBody)),
          const SizedBox(height: 14),
          Row(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              _Button(label: 'Bỏ qua', onTap: widget.onDismiss),
              const SizedBox(width: 8),
              _Button(
                label: 'Duyệt',
                filled: true,
                onTap: _isConflict && _choice == null ? null : () => widget.onApprove(_choice),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Version extends StatelessWidget {
  const _Version({required this.memory});
  final MemoryItem memory;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(memory.text, style: AppType.body.copyWith(color: p.textPrimary)),
        Text('Lưu ngày ${_day(memory.createdAt)}', style: AppType.caption.copyWith(color: p.textMuted)),
      ],
    );
  }
}

class _Choice extends StatelessWidget {
  const _Choice({required this.memory, required this.selected, required this.onTap});
  final MemoryItem memory;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      inMutuallyExclusiveGroup: true,
      checked: selected,
      button: true,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: 44),
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(top: 2, right: 10),
                child: Icon(selected ? Icons.radio_button_checked_rounded : Icons.radio_button_unchecked_rounded,
                    size: 20, color: selected ? p.textPrimary : p.textFaint),
              ),
              Expanded(child: _Version(memory: memory)),
            ],
          ),
        ),
      ),
    );
  }
}

// — Thùng rác ————————————————————————————————————————————————————————————

class _TrashTab extends StatefulWidget {
  const _TrashTab({super.key, required this.api});
  final MemoryApi api;

  @override
  State<_TrashTab> createState() => _TrashTabState();
}

class _TrashTabState extends State<_TrashTab> with _Loader<TrashItem, _TrashTab> {
  @override
  Future<List<TrashItem>> fetch() => widget.api.trash();

  @override
  void initState() {
    super.initState();
    reload();
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return body(
      'Thùng rác trống.',
      (list) => ListView.separated(
        padding: EdgeInsets.fromLTRB(20, 4, 20, 24 + MediaQuery.paddingOf(context).bottom),
        itemCount: list.length,
        separatorBuilder: (_, _) => const Hairline(),
        itemBuilder: (_, i) {
          final t = list[i];
          final notes = [
            'Còn ${t.daysLeft} ngày',
            if (t.merged) 'Khôi phục sẽ hoàn tác cả lần gộp',
            if (t.byAssistant) 'Trợ lý đã xoá hoặc sửa',
          ];
          return Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(t.text, style: AppType.body.copyWith(color: p.textPrimary)),
                      const SizedBox(height: 4),
                      Text(notes.join(' · '), style: AppType.caption.copyWith(color: p.textMuted)),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
                _Button(
                  label: 'Khôi phục',
                  onTap: () => act(() => widget.api.restore(t), done: 'Đã khôi phục ký ức.'),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}
