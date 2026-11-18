import 'dart:convert';

import 'package:http/http.dart' as http;

import 'hermes_client.dart' show AuthRequired;
import 'local_store.dart';

/// One long-term memory (mem0) as the server has it now.
class MemoryItem {
  const MemoryItem({
    required this.id,
    required this.text,
    required this.hash,
    this.createdAt,
    this.updatedAt,
  });

  final String id;
  final String text;

  /// Version the user is looking at: the server refuses to change another one.
  final String hash;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  factory MemoryItem.fromJson(Map<String, dynamic> j) => MemoryItem(
        id: j['id'] as String,
        text: j['text'] as String? ?? '',
        hash: j['hash'] as String? ?? '',
        createdAt: DateTime.tryParse(j['created_at'] as String? ?? '')?.toLocal(),
        updatedAt: DateTime.tryParse(j['updated_at'] as String? ?? '')?.toLocal(),
      );
}

class TrashItem {
  const TrashItem({
    required this.id,
    required this.text,
    required this.daysLeft,
    this.merged = false,
    this.byAssistant = false,
  });

  final String id;
  final String text;
  final int daysLeft;

  /// Part of an approved merge: restoring brings back every original.
  final bool merged;
  final bool byAssistant;

  factory TrashItem.fromJson(Map<String, dynamic> j) => TrashItem(
        id: j['id'] as String,
        text: j['text'] as String? ?? '',
        daysLeft: (j['days_left'] as num?)?.toInt() ?? 0,
        merged: j['merged'] == true,
        byAssistant: j['source'] == 'assistant',
      );
}

enum ProposalType {
  duplicate('Trùng lặp'),
  conflict('Mâu thuẫn'),
  notUserFact('Không phải về bạn'),
  relearned('Học lại');

  const ProposalType(this.label);
  final String label;

  static ProposalType? parse(String? s) => switch (s) {
        'duplicate' => duplicate,
        'conflict' => conflict,
        'not_user_fact' => notUserFact,
        'relearned' => relearned,
        _ => null,
      };
}

class Proposal {
  const Proposal({
    required this.id,
    required this.type,
    required this.members,
    required this.reason,
    required this.fingerprint,
    this.keepId,
    this.mergedText,
  });

  final String id;
  final ProposalType type;
  final List<MemoryItem> members;
  final String reason;

  /// What the user saw; the server applies the proposal only if it still matches.
  final String fingerprint;
  final String? keepId;
  final String? mergedText;

  static Proposal? fromJson(Map<String, dynamic> j) {
    final type = ProposalType.parse(j['type'] as String?);
    if (type == null) return null; // from a newer server: don't guess what approving does
    return Proposal(
      id: j['id'] as String,
      type: type,
      members: [
        for (final m in (j['members'] as List).cast<Map<String, dynamic>>()) MemoryItem.fromJson(m),
      ],
      reason: j['reason'] as String? ?? '',
      fingerprint: j['fingerprint'] as String,
      keepId: j['keep_id'] as String?,
      mergedText: j['merged_text'] as String?,
    );
  }
}

/// The memory changed after it was shown, so nothing was applied.
class MemoryChanged implements Exception {
  @override
  String toString() => 'Ký ức đã thay đổi';
}

/// The server could not verify a backup first, so nothing was changed.
class MemoryBackupFailed implements Exception {
  @override
  String toString() => 'Chưa sao lưu được bộ nhớ';
}

/// The memory screen's server: infra/memkeep, same origin at `/_memories`.
abstract class MemoryApi {
  Future<List<MemoryItem>> list({String query = ''});
  Future<void> delete(MemoryItem memory);
  Future<List<Proposal>> proposals();
  Future<void> approve(Proposal proposal, {String? keepId});
  Future<void> dismiss(Proposal proposal);
  Future<List<TrashItem>> trash();
  Future<void> restore(TrashItem item);
}

class HttpMemoryApi implements MemoryApi {
  HttpMemoryApi(this._local, {Uri? base, http.Client? httpClient})
      : _base = base ?? Uri.base.resolve('/_memories'),
        _http = httpClient ?? http.Client();

  final LocalStore _local;
  final Uri _base;
  final http.Client _http;

  Map<String, String> get _headers {
    final key = _local.apiKey;
    if (key == null) throw AuthRequired();
    return {
      'Authorization': 'Bearer $key',
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'ngrok-skip-browser-warning': '1',
    };
  }

  Uri _url(String path, [Map<String, String>? query]) => _base.replace(
      path: '${_base.path}$path', queryParameters: query == null || query.isEmpty ? null : query);

  Map<String, dynamic> _decode(http.Response res) {
    switch (res.statusCode) {
      case 401:
        throw AuthRequired();
      case 404 || 409:
        throw MemoryChanged();
      case 503:
        throw MemoryBackupFailed();
    }
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw http.ClientException('HTTP ${res.statusCode}', res.request?.url);
    }
    return jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
  }

  List<Map<String, dynamic>> _items(http.Response res) =>
      (_decode(res)['items'] as List).cast<Map<String, dynamic>>();

  @override
  Future<List<MemoryItem>> list({String query = ''}) async {
    final q = query.trim();
    final res = await _http.get(_url('', q.isEmpty ? null : {'q': q}), headers: _headers);
    return _items(res).map(MemoryItem.fromJson).toList();
  }

  @override
  Future<void> delete(MemoryItem memory) async {
    _decode(await _http.delete(_url('/items/${Uri.encodeComponent(memory.id)}', {'hash': memory.hash}),
        headers: _headers));
  }

  @override
  Future<List<Proposal>> proposals() async =>
      _items(await _http.get(_url('/proposals'), headers: _headers)).map(Proposal.fromJson).nonNulls.toList();

  @override
  Future<void> approve(Proposal proposal, {String? keepId}) async {
    _decode(await _http.post(_url('/proposals/${proposal.id}/approve'),
        headers: _headers,
        body: jsonEncode({'fingerprint': proposal.fingerprint, 'keep_id': ?keepId})));
  }

  @override
  Future<void> dismiss(Proposal proposal) async {
    _decode(await _http.post(_url('/proposals/${proposal.id}/dismiss'),
        headers: _headers, body: jsonEncode({'fingerprint': proposal.fingerprint})));
  }

  @override
  Future<List<TrashItem>> trash() async =>
      _items(await _http.get(_url('/trash'), headers: _headers)).map(TrashItem.fromJson).toList();

  @override
  Future<void> restore(TrashItem item) async {
    _decode(await _http.post(_url('/trash/${item.id}/restore'), headers: _headers, body: '{}'));
  }
}

/// In-memory server for UI work (`--dart-define=MOCK=true`) and tests.
class MockMemoryApi implements MemoryApi {
  MockMemoryApi() {
    final at = DateTime(2026, 11, 15, 9);
    MemoryItem m(String id, String text, int day) =>
        MemoryItem(id: id, text: text, hash: 'h$id', createdAt: at.add(Duration(days: day)));
    final home1 = m('1', 'Người dùng sống ở Thủ Đức', 0);
    final home2 = m('2', 'Người dùng đã chuyển đến Dĩ An', 2);
    final dog1 = m('3', 'Người dùng nuôi một con chó tên Bông', 0);
    final dog2 = m('4', 'Người dùng có chó tên Bông', 1);
    final spec = m('5', 'Oppo Find X10 có pin 6000 mAh', 0);
    final cafe = m('6', 'Người dùng thích cà phê đen, không đường', 1);
    items.addAll([home2, dog2, cafe, home1, dog1, spec]);
    pending.addAll([
      Proposal(
          id: 'p1',
          type: ProposalType.conflict,
          members: [home1, home2],
          reason: 'Hai nơi ở khác nhau, không đủ căn cứ để biết nơi nào đúng.',
          fingerprint: 'f1'),
      Proposal(
          id: 'p2',
          type: ProposalType.duplicate,
          members: [dog1, dog2],
          keepId: '3',
          reason: 'Cùng nói về con chó tên Bông.',
          fingerprint: 'f2'),
      Proposal(
          id: 'p3',
          type: ProposalType.notUserFact,
          members: [spec],
          reason: 'Đây là thông số sản phẩm, không phải sự thật về bạn.',
          fingerprint: 'f3'),
    ]);
    bin.add(const TrashItem(id: 't1', text: 'Người dùng từng thích trà sữa', daysLeft: 12));
  }

  final items = <MemoryItem>[];
  final pending = <Proposal>[];
  final bin = <TrashItem>[];

  /// Next write fails like a memory changed on the server.
  bool stale = false;

  void _guard() {
    if (stale) {
      stale = false;
      throw MemoryChanged();
    }
  }

  void _drop(Iterable<String> ids) {
    for (final id in ids) {
      final i = items.indexWhere((m) => m.id == id);
      if (i < 0) continue;
      bin.insert(0, TrashItem(id: 't$id', text: items[i].text, daysLeft: 30));
      items.removeAt(i);
    }
  }

  @override
  Future<List<MemoryItem>> list({String query = ''}) async {
    final q = query.trim().toLowerCase();
    return items.where((m) => q.isEmpty || m.text.toLowerCase().contains(q)).toList();
  }

  @override
  Future<void> delete(MemoryItem memory) async {
    _guard();
    _drop([memory.id]);
  }

  @override
  Future<List<Proposal>> proposals() async => List.of(pending);

  @override
  Future<void> approve(Proposal proposal, {String? keepId}) async {
    pending.removeWhere((p) => p.id == proposal.id);
    _guard();
    final keep = keepId ?? proposal.keepId;
    _drop(proposal.members.map((m) => m.id).where((id) => id != keep));
  }

  @override
  Future<void> dismiss(Proposal proposal) async => pending.removeWhere((p) => p.id == proposal.id);

  @override
  Future<List<TrashItem>> trash() async => List.of(bin);

  @override
  Future<void> restore(TrashItem item) async {
    bin.removeWhere((t) => t.id == item.id);
    items.insert(0, MemoryItem(id: item.id, text: item.text, hash: 'h${item.id}', createdAt: DateTime.now()));
  }
}
