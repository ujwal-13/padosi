// Models mirror padosi-ai/API.md v1.0. Every fromJson is lenient: missing or
// null fields fall back to sensible defaults so a small backend change never
// crashes the demo.

double _d(Object? v, [double or = 0]) =>
    v is num ? v.toDouble() : (v is String ? double.tryParse(v) ?? or : or);
int _i(Object? v, [int or = 0]) =>
    v is num ? v.round() : (v is String ? int.tryParse(v) ?? or : or);
String _s(Object? v, [String or = '']) => v == null ? or : v.toString();
String? _sn(Object? v) => v?.toString();
bool _b(Object? v, [bool or = false]) => v is bool ? v : or;
List<Map<String, dynamic>> _l(Object? v) => v is List
    ? v.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList()
    : const [];
Map<String, dynamic> _m(Object? v) =>
    v is Map ? v.cast<String, dynamic>() : const {};

/// Backend times are IST local strings "YYYY-MM-DD HH:MM:SS".
DateTime parseTs(Object? v) {
  if (v is String && v.isNotEmpty) {
    final t = DateTime.tryParse(v.replaceFirst(' ', 'T'));
    if (t != null) return t;
  }
  return DateTime.now();
}

class ApiError implements Exception {
  ApiError(this.code, this.message, {this.status = 0, this.body = const {}});
  final String code;
  final String message;
  final int status;
  final Map<String, dynamic> body;

  bool get isNetwork => status == 0;

  @override
  String toString() => 'ApiError($status $code: $message)';
}

// ---------------------------------------------------------------- AI waits

/// One progress stage of a slow call ("Finding nearby shops", "14 shops within 500 m").
class Stage {
  const Stage(this.label, {this.detail, this.key = ''});
  final String key;
  final String label;
  final String? detail;

  factory Stage.fromJson(Map<String, dynamic> j) => Stage(
    _s(j['label'], 'Thinking'),
    detail: _sn(j['detail']),
    key: _s(j['stage']),
  );
}

/// Event from a slow call: either a stage update or the final value.
sealed class AiEvent<T> {
  const AiEvent();
}

class AiStage<T> extends AiEvent<T> {
  const AiStage(this.stage, {this.index = 0});
  final Stage stage;
  final int index;
}

class AiDone<T> extends AiEvent<T> {
  const AiDone(this.value);
  final T value;
}

// ---------------------------------------------------------------- customer

class Shop {
  const Shop({
    required this.id,
    required this.name,
    this.category = '',
    this.locality,
    this.openNow = true,
    this.avgTicket = 300,
    this.perkText,
  });
  final String id;
  final String name;
  final String category;
  final String? locality;
  final bool openNow;
  final int avgTicket;
  final String? perkText;

  factory Shop.fromJson(Map<String, dynamic> j) => Shop(
    id: _s(j['merchant_id']),
    name: _s(j['name'], 'Shop'),
    category: _s(j['category']),
    locality: _sn(j['locality']),
    openNow: _b(j['open_now'], true),
    avgTicket: _i(j['avg_ticket_inr'], 300),
    perkText:
        _sn(j['perk_text']) ??
        _sn(_m(j['perk'])['text']) ??
        _sn(_m(j['perk'])['perk_text']),
  );
}

class CategoryChip {
  const CategoryChip(this.category, this.label);
  final String category;
  final String label;
  bool get isSkip => category == 'skip';

  factory CategoryChip.fromJson(Map<String, dynamic> j) =>
      CategoryChip(_s(j['category']), _s(j['label'], _s(j['category'])));
}

class RedeemedPass {
  const RedeemedPass({
    required this.passId,
    required this.passCode,
    required this.perkText,
    required this.amount,
    this.fromMerchantId,
    this.toMerchantId,
  });
  final String passId;
  final String passCode;
  final String perkText;
  final num amount;
  final String? fromMerchantId;
  final String? toMerchantId;

  factory RedeemedPass.fromJson(Map<String, dynamic> j) => RedeemedPass(
    passId: _s(j['pass_id']),
    passCode: _s(j['pass_code']),
    perkText: _s(j['perk_text']),
    amount: _d(j['redeemed_amount_inr']),
    fromMerchantId: _sn(j['from_merchant_id']),
    toMerchantId: _sn(j['to_merchant_id']),
  );
}

class PaymentResult {
  const PaymentResult({
    required this.txnId,
    required this.merchantId,
    required this.merchantName,
    required this.amount,
    required this.ts,
    this.success = true,
    this.redeemed,
    this.sessionId,
  });
  final String txnId;
  final String merchantId;
  final String merchantName;
  final num amount;
  final DateTime ts;
  final bool success;
  final RedeemedPass? redeemed;
  final String? sessionId;

  factory PaymentResult.fromJson(Map<String, dynamic> j) {
    final t = _m(j['txn']);
    final rp = j['redeemed_pass'];
    final ns = j['next_stop'];
    return PaymentResult(
      txnId: _s(t['txn_id']),
      merchantId: _s(t['merchant_id']),
      merchantName: _s(t['merchant_name'], 'the shop'),
      amount: _d(t['amount_inr']),
      ts: parseTs(t['ts']),
      success: _s(t['status'], 'SUCCESS') == 'SUCCESS',
      redeemed: rp is Map
          ? RedeemedPass.fromJson(rp.cast<String, dynamic>())
          : null,
      sessionId: ns is Map ? _sn(ns['session_id']) : null,
    );
  }
}

class Suggestion {
  const Suggestion({
    required this.merchantId,
    required this.name,
    required this.category,
    required this.walkMin,
    required this.distanceM,
    required this.reason,
    this.perkText,
    this.busynessNow,
    this.confidence = 0,
    this.passReady = true,
  });
  final String merchantId;
  final String name;
  final String category;
  final double walkMin;
  final double distanceM;
  final String reason;
  final String? perkText;
  final double? busynessNow;
  final double confidence;
  final bool passReady;

  factory Suggestion.fromJson(Map<String, dynamic> j) {
    final perk = j['perk'];
    return Suggestion(
      merchantId: _s(j['merchant_id']),
      name: _s(j['name'], 'Partner shop'),
      category: _s(j['category']),
      walkMin: _d(j['walk_min'], 1),
      distanceM: _d(j['distance_m']),
      reason: _s(j['reason']),
      perkText: perk is Map ? _sn(perk['text']) : _sn(j['perk_text']),
      busynessNow: j['busyness_now'] == null ? null : _d(j['busyness_now']),
      confidence: _d(j['confidence']),
      passReady: _b(j['pass_ready'], true),
    );
  }
}

class SuggestResult {
  const SuggestResult({
    required this.sessionId,
    required this.headline,
    required this.suggestions,
    this.chips = const [],
    this.referralsPaused = false,
    this.rulesApplied = const [],
    this.source = 'agent',
    this.latencyMs = 0,
  });
  final String sessionId;
  final String headline;
  final List<Suggestion> suggestions;
  final List<CategoryChip> chips;
  final bool referralsPaused;
  final List<String> rulesApplied;
  final String source;
  final int latencyMs;

  factory SuggestResult.fromJson(String sessionId, Map<String, dynamic> j) =>
      SuggestResult(
        sessionId: sessionId,
        headline: _s(j['headline']),
        suggestions: _l(j['suggestions']).map(Suggestion.fromJson).toList(),
        chips: _l(j['chips']).map(CategoryChip.fromJson).toList(),
        referralsPaused: _b(j['referrals_paused']),
        rulesApplied: (j['rules_applied'] is List)
            ? (j['rules_applied'] as List).map((e) => '$e').toList()
            : const [],
        source: _s(j['source'], 'agent'),
        latencyMs: _i(j['latency_ms']),
      );
}

class PadosiPass {
  const PadosiPass({
    required this.passId,
    required this.passCode,
    required this.qrPayload,
    required this.fromName,
    required this.toId,
    required this.toName,
    required this.perkText,
    required this.issuedAt,
    required this.expiresAt,
    this.toWalkMin,
    this.status = 'active',
    this.redeemedAt,
    this.redeemedAmount,
  });
  final String passId;
  final String passCode;
  final String qrPayload;
  final String fromName;
  final String toId;
  final String toName;
  final double? toWalkMin;
  final String perkText;
  final DateTime issuedAt;
  final DateTime expiresAt;
  final String status;
  final DateTime? redeemedAt;
  final num? redeemedAmount;

  bool get isRedeemed => status == 'redeemed';
  bool get isActive => status == 'active' && expiresAt.isAfter(DateTime.now());

  factory PadosiPass.fromJson(Map<String, dynamic> j) {
    final to = _m(j['to_merchant']);
    final from = _m(j['from_merchant']);
    final perk = _m(j['perk']);
    final code = _s(j['pass_code']);
    return PadosiPass(
      passId: _s(j['pass_id']),
      passCode: code,
      qrPayload: _s(j['qr_payload'], 'padosi://pass/$code'),
      fromName: _s(from['name'], 'your last shop'),
      toId: _s(to['merchant_id']),
      toName: _s(to['name'], 'Partner shop'),
      toWalkMin: to['walk_min'] == null ? null : _d(to['walk_min']),
      perkText: _s(perk['text'], _s(j['perk_text'])),
      issuedAt: parseTs(j['issued_at']),
      expiresAt: parseTs(j['expires_at']),
      status: _s(j['status'], 'active'),
      redeemedAt: j['redeemed_at'] == null ? null : parseTs(j['redeemed_at']),
      redeemedAmount: j['redeemed_amount_inr'] is num
          ? j['redeemed_amount_inr'] as num
          : null,
    );
  }
}
