import 'dart:async';
import 'dart:math';

import 'package:padosi_app/data/api.dart';
import 'package:padosi_app/data/models.dart';

/// Switches for the fallback states, so each one can be shown on demand.
class DemoKnobs {
  bool noneOpen = false;
  bool pauseOnIssue = false;
}

/// In-memory backend for offline demos: Mulund West shops around Casserts.
class MockApi implements PadosiApi {
  final knobs = DemoKnobs();

  @override
  bool get isMock => true;
  @override
  String get customerId => 'C900001';

  final _rng = Random(20261129);
  final _passes = <String, PadosiPass>{};
  final _sessions = <String, SuggestResult>{};
  final _sessionPayer = <String, String>{};
  final _txns = <String, PaymentResult>{};
  int _seq = 0;

  String _code() {
    const hex = '0123456789ABCDEF';
    return 'PDS-${List.generate(6, (_) => hex[_rng.nextInt(16)]).join()}';
  }

  Future<void> _wait(int ms) =>
      Future<void>.delayed(Duration(milliseconds: ms));

  @override
  Future<bool> health() async => true;

  // ------------------------------------------------------------ customer

  static const _shops = [
    Shop(
      id: 'M90002',
      name: 'Lunch Box',
      category: 'restaurant',
      locality: 'Mulund West',
      avgTicket: 420,
      perkText: 'Free chaas with any thali',
    ),
    Shop(
      id: 'M90003',
      name: 'Tandoor Junction',
      category: 'restaurant',
      locality: 'Mulund West',
      avgTicket: 640,
    ),
    Shop(
      id: 'M90004',
      name: 'Ganesh Chai Corner',
      category: 'chai',
      locality: 'Mulund West',
      avgTicket: 60,
    ),
    Shop(
      id: 'M90001',
      name: 'Casserts',
      category: 'dessert',
      locality: 'Mulund West',
      avgTicket: 280,
    ),
  ];

  @override
  Future<List<Shop>> searchShops(String query) async {
    await _wait(250);
    final q = query.trim().toLowerCase();
    return _shops.where((s) => s.name.toLowerCase().contains(q) || s.category.contains(q)).toList();
  }

  @override
  Future<Shop> shop(String merchantId) async {
    await _wait(250);
    final s = _shops.where((s) => s.id == merchantId).firstOrNull;
    if (s == null) throw ApiError('shop_not_found', "We couldn't find that shop on Padosi.", status: 404);
    return s;
  }

  @override
  Future<PaymentResult> pay({
    required String merchantId,
    required num amount,
    String? passCode,
  }) async {
    await _wait(700);
    final shop = _shops.firstWhere(
      (s) => s.id == merchantId,
      orElse: () => Shop(
        id: merchantId,
        name:
            _passes.values
                .where((p) => p.toId == merchantId)
                .firstOrNull
                ?.toName ??
            'Partner shop',
      ),
    );
    final txnId = 'TM${(++_seq).toString().padLeft(6, '0')}';
    RedeemedPass? redeemed;
    if (passCode != null) {
      final pass = _passes[passCode];
      if (pass != null &&
          pass.status == 'active' &&
          pass.expiresAt.isAfter(DateTime.now()) &&
          pass.toId == merchantId) {
        _passes[passCode] = PadosiPass(
          passId: pass.passId,
          passCode: pass.passCode,
          qrPayload: pass.qrPayload,
          fromName: pass.fromName,
          toId: pass.toId,
          toName: pass.toName,
          perkText: pass.perkText,
          issuedAt: pass.issuedAt,
          expiresAt: pass.expiresAt,
          toWalkMin: pass.toWalkMin,
          status: 'redeemed',
          redeemedAt: DateTime.now(),
          redeemedAmount: amount,
        );
        redeemed = RedeemedPass(
          passId: pass.passId,
          passCode: pass.passCode,
          perkText: pass.perkText,
          amount: amount,
          toMerchantId: merchantId,
        );
      }
    }
    final ns = passCode == null ? 'nsm_${++_seq}' : null;
    final r = PaymentResult(
      txnId: txnId,
      merchantId: merchantId,
      merchantName: shop.name,
      amount: amount,
      ts: DateTime.now(),
      redeemed: redeemed,
      sessionId: ns,
    );
    _txns[txnId] = r;
    return r;
  }

  static const _byCategory = <String, List<Suggestion>>{
    'dessert': [
      Suggestion(
        merchantId: 'M90001',
        name: 'Casserts',
        category: 'dessert',
        walkMin: 2,
        distanceM: 120,
        perkText: 'Free extra topping on any sundae',
        reason:
            "Quiet right now, so no queue. Lunch Box diners often end here.",
        busynessNow: .18,
        confidence: .9,
      ),
      Suggestion(
        merchantId: 'M90005',
        name: 'Fresh Oven Bakery',
        category: 'bakery',
        walkMin: 3,
        distanceM: 210,
        perkText: 'Free message & candles on any cake',
        reason: 'Fresh pastries out of the oven at this hour.',
        busynessNow: .32,
        confidence: .78,
      ),
      Suggestion(
        merchantId: 'M90007',
        name: 'Kulfi Kingdom',
        category: 'dessert',
        walkMin: 4,
        distanceM: 290,
        perkText: 'Priority pickup',
        reason: 'Matka kulfi, and the counter is free now.',
        busynessNow: .24,
        confidence: .7,
      ),
    ],
    'chai': [
      Suggestion(
        merchantId: 'M90004',
        name: 'Ganesh Chai Corner',
        category: 'chai',
        walkMin: 1,
        distanceM: 80,
        perkText: 'Skip-the-queue counter',
        reason: 'Right next door. Cutting chai in under 2 minutes.',
        busynessNow: .41,
        confidence: .88,
      ),
      Suggestion(
        merchantId: 'M90008',
        name: 'Chai Point Mulund',
        category: 'chai',
        walkMin: 3,
        distanceM: 230,
        perkText: 'Free bun maska with 2 chais',
        reason: 'Seats free right now if you want to sit.',
        busynessNow: .2,
        confidence: .74,
      ),
      Suggestion(
        merchantId: 'M90009',
        name: 'Irani Café Mulund',
        category: 'cafe',
        walkMin: 4,
        distanceM: 300,
        perkText: 'Free Shrewsbury biscuit with chai',
        reason: 'Quiet corner café, good after a big meal.',
        busynessNow: .15,
        confidence: .68,
      ),
    ],
  };

  @override
  Stream<AiEvent<SuggestResult>> nextStop({
    required String txnId,
    String? sessionId,
    String? category,
    List<String> exclude = const [],
  }) async* {
    final sid = 'nsm_${++_seq}';
    final payer = _txns[txnId]?.merchantId ?? 'M90002';
    final pool = [..._byCategory[category ?? 'dessert']!]
        .where((s) => s.merchantId != payer && !exclude.contains(s.merchantId))
        .toList();
    final stages = [
      Stage('Finding nearby shops', detail: '14 shops within 500 m'),
      Stage(
        "Checking who's open",
        detail: knobs.noneOpen
            ? 'None open right now'
            : '${pool.length + 6} open right now',
      ),
      const Stage(
        'Picking your perk',
        detail: 'Only perks that keep prices the same',
      ),
      const Stage('Writing why each one fits'),
    ];
    for (var i = 0; i < stages.length; i++) {
      if (knobs.noneOpen && i == 2) break;
      yield AiStage(stages[i], index: i);
      await _wait(1300);
    }
    final res = knobs.noneOpen
        ? SuggestResult(
            sessionId: sid,
            headline: 'No partner shop nearby is open right now.',
            suggestions: const [],
            source: 'mock',
          )
        : SuggestResult(
            sessionId: sid,
            headline:
                'Next stop? ${pool.first.name} is ${pool.first.walkMin.round()} min away',
            suggestions: pool,
            source: 'mock',
            latencyMs: 5200,
          );
    _sessions[sid] = res;
    _sessionPayer[sid] = payer;
    yield AiDone(res);
  }

  @override
  Future<void> skip(String sessionId) async => _wait(200);

  @override
  Future<PadosiPass> issuePass({
    required String sessionId,
    required String merchantId,
  }) async {
    await _wait(900);
    final s = _sessions[sessionId]?.suggestions
        .where((s) => s.merchantId == merchantId)
        .firstOrNull;
    if (s == null) {
      throw ApiError(
        'not_suggested',
        "That shop wasn't one of your suggestions.",
        status: 400,
      );
    }
    final payer = _sessionPayer[sessionId] ?? 'M90002';
    if (knobs.pauseOnIssue) {
      throw ApiError(
        'partner_paused',
        '${s.name} has paused Padosi visitors for now.',
        status: 409,
      );
    }
    final now = DateTime.now();
    final code = _code();
    final pass = PadosiPass(
      passId: 'PM$_seq',
      passCode: code,
      qrPayload: 'padosi://pass/PM$_seq?code=$code&to=$merchantId',
      fromName: _shops
          .firstWhere((x) => x.id == payer, orElse: () => _shops.first)
          .name,
      toId: merchantId,
      toName: s.name,
      toWalkMin: s.walkMin,
      perkText: s.perkText ?? 'Priority pickup',
      issuedAt: now,
      expiresAt: now.add(const Duration(minutes: 45)),
    );
    _passes[code] = pass;
    return pass;
  }

  /// Demo: make a pass expire now.
  void expirePass(String code) {
    final p = _passes[code];
    if (p == null) return;
    _passes[code] = PadosiPass(
      passId: p.passId,
      passCode: p.passCode,
      qrPayload: p.qrPayload,
      fromName: p.fromName,
      toId: p.toId,
      toName: p.toName,
      perkText: p.perkText,
      issuedAt: p.issuedAt,
      expiresAt: DateTime.now().subtract(const Duration(seconds: 1)),
      toWalkMin: p.toWalkMin,
      status: 'expired',
    );
  }

  @override
  Future<List<PadosiPass>> myPasses() async {
    await _wait(250);
    final now = DateTime.now();
    return _passes.values
        .map(
          (p) => p.status == 'active' && !p.expiresAt.isAfter(now)
              ? PadosiPass(
                  passId: p.passId,
                  passCode: p.passCode,
                  qrPayload: p.qrPayload,
                  fromName: p.fromName,
                  toId: p.toId,
                  toName: p.toName,
                  perkText: p.perkText,
                  issuedAt: p.issuedAt,
                  expiresAt: p.expiresAt,
                  toWalkMin: p.toWalkMin,
                  status: 'expired',
                )
              : p,
        )
        .toList()
      ..sort((a, b) => b.issuedAt.compareTo(a.issuedAt));
  }

  @override
  Future<void> resetDemo() async {
    _passes.clear();
    _sessions.clear();
    _sessionPayer.clear();
    _txns.clear();
  }
}
