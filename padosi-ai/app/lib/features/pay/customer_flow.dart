import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/models.dart';
import 'package:padosi_app/state/providers.dart';
import 'package:padosi_app/shared/widgets/common.dart';
import 'package:padosi_app/shared/widgets/thinking_orb.dart';
import 'package:go_router/go_router.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';
import 'package:padosi_app/app/deep_link.dart';
import 'package:padosi_app/features/pay/amount_view.dart';
import 'package:padosi_app/features/pay/qr_payload.dart';
import 'package:padosi_app/features/pay/scan_screen.dart';
import 'package:padosi_app/features/pay/start_view.dart';

enum _Phase {
  start,
  amount,
  paying,
  paid,
  thinking,
  suggestions,
  issuing,
  pass,
  redeeming,
  redeemed,
  expired,
  skipped,
  error,
}

/// The customer side: simulated payment → Next stop? → AI suggestions → pass → redeem.
class CustomerFlow extends ConsumerStatefulWidget {
  const CustomerFlow({super.key});

  @override
  ConsumerState<CustomerFlow> createState() => _CustomerFlowState();
}

class _CustomerFlowState extends ConsumerState<CustomerFlow> {
  _Phase _phase = _Phase.start;

  Shop? _payAt;
  bool _amountForPass = false; // the amount screen is paying the pass's shop

  PaymentResult? _payment;
  String? _category;
  Stage _stage = const Stage('Finding nearby shops');
  int _stageIndex = 0;
  StreamSubscription<AiEvent<SuggestResult>>? _sub;
  SuggestResult? _result;
  final _exclude = <String>[];
  String? _notice; // e.g. "Casserts has paused visitors…"

  Suggestion? _picked;
  PadosiPass? _pass;
  PaymentResult? _redeem;
  String _errorText = '';
  VoidCallback? _retry;

  static const _defaultChips = [
    CategoryChip('dessert', 'Dessert'),
    CategoryChip('chai', 'Chai'),
    CategoryChip('skip', 'Skip'),
  ];

  @override
  void initState() {
    super.initState();
    // Opened from My passes before this tab was built.
    Future.microtask(() {
      final p = ref.read(openPassProvider);
      if (p != null && mounted) _openPass(p);
      _takePendingShop();
    });
    pendingPayMerchant.addListener(_takePendingShop);
  }

  /// A shop QR scanned with the phone camera (deep link): go straight to the amount.
  Future<void> _takePendingShop() async {
    final id = pendingPayMerchant.value;
    if (id == null || !mounted) return;
    pendingPayMerchant.value = null;
    final shop = await _resolve(ShopQr(merchantId: id));
    if (shop != null && mounted) {
      _sub?.cancel();
      setState(() {
        _payment = null;
        _result = null;
        _pass = null;
        _picked = null;
        _redeem = null;
      });
      _choose(shop);
    }
  }

  /// Show a saved pass (from My passes): QR, countdown, then pay there to redeem.
  void _openPass(PadosiPass p) {
    ref.read(openPassProvider.notifier).clear();
    _sub?.cancel();
    setState(() {
      _payment = null;
      _result = null;
      _picked = null;
      _redeem = null;
      _notice = null;
      _pass = p;
      _phase = p.isActive ? _Phase.pass : _Phase.expired;
    });
  }

  @override
  void dispose() {
    pendingPayMerchant.removeListener(_takePendingShop);
    _sub?.cancel();
    super.dispose();
  }

  /// Turn a scanned QR into a Padosi shop: by id, or by the UPI name.
  Future<Shop?> _resolve(ShopQr qr) async {
    final api = ref.read(apiProvider);
    try {
      if (qr.merchantId != null) return await api.shop(qr.merchantId!);
      final name = qr.name!.trim();
      final hits = await api.searchShops(name);
      final exact = hits
          .where((s) => s.name.toLowerCase() == name.toLowerCase())
          .toList();
      if (exact.length == 1 || hits.length == 1) {
        return exact.isNotEmpty ? exact.first : hits.first;
      }
      _toast(
        hits.isEmpty
            ? "$name isn't on Padosi yet. You can still pay it in Paytm."
            : 'Found ${hits.length} shops called $name. Search for it by name instead.',
      );
    } on ApiError catch (e) {
      if (e.code == 'network' || e.code == 'timeout') {
        ref.read(settingsProvider.notifier).probe().ignore();
        _toast("Can't reach Padosi right now. Check the connection, then scan again.");
      } else {
        _toast(e.message);
      }
    }
    return null;
  }

  void _toast(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg)));
  }

  Future<void> _scanToPay() async {
    final qr = await ScanScreen.open(context);
    if (qr == null || !mounted) return;
    final shop = await _resolve(qr);
    if (shop != null) _choose(shop);
  }

  void _choose(Shop shop) => setState(() {
    _payAt = shop;
    _amountForPass = false;
    _phase = _Phase.amount;
  });

  /// Redeem: scan the partner's QR so we know you're at the right counter.
  Future<void> _scanForPass() async {
    final pass = _pass;
    if (pass == null) return;
    final qr = await ScanScreen.open(
      context,
      title: 'Scan ${pass.toName} QR',
      hint:
          'Scan the QR at the ${pass.toName} counter to pay and use your pass.',
    );
    if (qr == null || !mounted) return;
    final shop = await _resolve(qr);
    if (shop == null) return;
    if (shop.id != pass.toId) {
      _toast('That QR is for ${shop.name}. Your pass is for ${pass.toName}.');
      return;
    }
    _payForPass(shop);
  }

  void _payForPass([Shop? shop]) {
    final pass = _pass;
    if (pass == null) return;
    if (!pass.expiresAt.isAfter(DateTime.now())) {
      _go(_Phase.expired);
      return;
    }
    setState(() {
      _payAt = shop ?? Shop(id: pass.toId, name: pass.toName);
      _amountForPass = true;
      _phase = _Phase.amount;
    });
    // Fill in the shop's category and area for the header (best effort).
    if (shop == null) {
      ref.read(apiProvider).shop(pass.toId).then((full) {
        if (mounted && _phase == _Phase.amount && _payAt?.id == full.id) {
          setState(() => _payAt = full);
        }
      }).ignore();
    }
  }

  void _submitAmount(int amount) =>
      _amountForPass ? _redeemNow(amount) : _pay(amount);

  void _go(_Phase p) => setState(() => _phase = p);

  void _fail(Object e, VoidCallback retry) {
    if (!mounted) return;
    // Lost the backend (e.g. USB unplugged): look for it again, so "Try again"
    // uses whichever address answers now.
    if (e is ApiError && (e.code == 'network' || e.code == 'timeout')) {
      ref.read(settingsProvider.notifier).probe().ignore();
    }
    setState(() {
      _errorText = e is ApiError
          ? e.message
          : 'Something went wrong. Please try again.';
      _retry = retry;
      _phase = _Phase.error;
    });
  }

  // ------------------------------------------------------------ actions

  Future<void> _pay(int amount) async {
    final shop = _payAt;
    if (shop == null) return;
    _go(_Phase.paying);
    try {
      final r = await ref
          .read(apiProvider)
          .pay(merchantId: shop.id, amount: amount);
      if (!mounted) return;
      setState(() {
        _payment = r;
        _exclude.clear();
        _notice = null;
        _phase = _Phase.paid;
      });
    } catch (e) {
      _fail(e, () => _pay(amount));
    }
  }

  void _chip(CategoryChip c) {
    if (c.isSkip) {
      final sid = _payment?.sessionId;
      if (sid != null) ref.read(apiProvider).skip(sid).ignore();
      _go(_Phase.skipped);
      return;
    }
    _category = c.category;
    _exclude.clear();
    _notice = null;
    _ask();
  }

  void _ask() {
    final p = _payment;
    if (p == null) return;
    _sub?.cancel();
    setState(() {
      _phase = _Phase.thinking;
      _stage = const Stage(
        'Finding nearby shops',
        detail: 'Looking within a 5-minute walk',
      );
      _stageIndex = 0;
    });
    _sub = ref
        .read(apiProvider)
        .nextStop(
          txnId: p.txnId,
          sessionId: p.sessionId,
          category: _category,
          exclude: List.of(_exclude),
        )
        .listen((e) {
          if (!mounted) return;
          switch (e) {
            case AiStage(:final stage, :final index):
              setState(() {
                _stage = stage;
                _stageIndex = index;
              });
            case AiDone(:final value):
              setState(() {
                _result = value;
                _phase = _Phase.suggestions;
              });
          }
        }, onError: (Object e) => _fail(e, _ask));
  }

  Future<void> _pick(Suggestion s) async {
    final r = _result;
    if (r == null) return;
    setState(() {
      _picked = s;
      _phase = _Phase.issuing;
      _notice = null;
    });
    try {
      // Keep the orbs up long enough to read the stages, even when the server is instant.
      final results = await Future.wait([
        ref
            .read(apiProvider)
            .issuePass(sessionId: r.sessionId, merchantId: s.merchantId),
        Future<void>.delayed(const Duration(milliseconds: 2100)),
      ]);
      final pass = results.first as PadosiPass;
      if (!mounted) return;
      ref.invalidate(myPassesProvider);
      setState(() {
        _pass = pass;
        _phase = _Phase.pass;
      });
    } on ApiError catch (e) {
      if (!mounted) return;
      if (const {
        'partner_paused',
        'partner_closed',
        'daily_limit_reached',
        'not_pass_ready',
      }.contains(e.code)) {
        // Fallback: drop that shop and show the rest.
        final why = switch (e.code) {
          'partner_paused' => '${s.name} has paused Padosi visitors for now.',
          'partner_closed' => '${s.name} just closed.',
          'not_pass_ready' =>
            "${s.name} isn't a Padosi partner yet, so there's no pass there.",
          _ => '${s.name} has had all its Padosi visitors for today.',
        };
        _exclude.add(s.merchantId);
        setState(() {
          _notice = '$why Pick another shop below.';
          _result = SuggestResult(
            sessionId: r.sessionId,
            headline: r.headline,
            suggestions: r.suggestions
                .where((x) => x.merchantId != s.merchantId)
                .toList(),
            chips: r.chips,
            source: r.source,
          );
          _phase = _Phase.suggestions;
        });
      } else {
        _fail(e, () => _pick(s));
      }
    } catch (e) {
      _fail(e, () => _pick(s));
    }
  }

  Future<void> _redeemNow(int amount) async {
    final pass = _pass;
    if (pass == null) return;
    if (!pass.expiresAt.isAfter(DateTime.now())) {
      _go(_Phase.expired);
      return;
    }
    _go(_Phase.redeeming);
    try {
      final r = await ref
          .read(apiProvider)
          .pay(merchantId: pass.toId, amount: amount, passCode: pass.passCode);
      if (!mounted) return;
      if (r.redeemed == null) {
        setState(() {
          _redeem = r;
          _phase = _Phase.expired;
        });
        return;
      }
      setState(() {
        _redeem = r;
        _phase = _Phase.redeemed;
      });
      ref.invalidate(myPassesProvider);
    } catch (e) {
      _fail(e, () => _redeemNow(amount));
    }
  }

  void _restart() {
    _sub?.cancel();
    setState(() {
      _phase = _Phase.start;
      _payment = null;
      _result = null;
      _pass = null;
      _picked = null;
      _redeem = null;
      _notice = null;
      _exclude.clear();
    });
  }

  void _expireNow() {
    final p = _pass;
    if (p == null) return;
    final api = ref.read(apiProvider);
    if (api.isMock) demoMock.expirePass(p.passCode);
    setState(() {
      _pass = PadosiPass(
        passId: p.passId,
        passCode: p.passCode,
        qrPayload: p.qrPayload,
        fromName: p.fromName,
        toId: p.toId,
        toName: p.toName,
        perkText: p.perkText,
        issuedAt: p.issuedAt,
        toWalkMin: p.toWalkMin,
        expiresAt: DateTime.now().subtract(const Duration(seconds: 1)),
        status: 'expired',
      );
      _phase = _Phase.expired;
    });
  }

  // ------------------------------------------------------------ UI

  @override
  Widget build(BuildContext context) {
    ref.listen<PadosiPass?>(openPassProvider, (_, p) {
      if (p != null) _openPass(p);
    });
    // Hide the bottom bar during a payment; Android back steps back, not out.
    final active = _phase != _Phase.start;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) ref.read(payFlowActiveProvider.notifier).set(active);
    });
    return PopScope(
      canPop: !active,
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        if (_phase == _Phase.amount && _amountForPass) {
          _go(_Phase.pass);
        } else {
          _restart();
        }
      },
      child: Column(
      children: [
        _TopBar(
          phase: _phase,
          onBack: _phase == _Phase.start
              ? null
              : (_phase == _Phase.amount && _amountForPass
                    ? () => _go(_Phase.pass)
                    : _restart),
          menu: _demoMenu(context),
        ),
        Expanded(
          child: AnimatedSwitcher(
            duration: const Duration(milliseconds: 320),
            switchInCurve: Curves.easeOutCubic,
            transitionBuilder: (c, a) => FadeTransition(
              opacity: a,
              child: SlideTransition(
                position: Tween(
                  begin: const Offset(0, 0.03),
                  end: Offset.zero,
                ).animate(a),
                child: c,
              ),
            ),
            child: KeyedSubtree(key: ValueKey(_phase), child: _body(context)),
          ),
        ),
      ],
    ),
    );
  }

  Widget _demoMenu(BuildContext context) {
    final api = ref.watch(apiProvider);
    return PopupMenuButton<String>(
      tooltip: 'Demo controls',
      icon: const Icon(Icons.tune),
      onSelected: (v) {
        switch (v) {
          case 'none':
            setState(() => demoMock.knobs.noneOpen = !demoMock.knobs.noneOpen);
          case 'pause':
            setState(
              () => demoMock.knobs.pauseOnIssue = !demoMock.knobs.pauseOnIssue,
            );
          case 'expire':
            _expireNow();
          case 'settings':
            context.push('/account');
        }
      },
      itemBuilder: (_) => [
        if (api.isMock) ...[
          CheckedPopupMenuItem(
            value: 'none',
            checked: demoMock.knobs.noneOpen,
            child: const Text('No partner open'),
          ),
          CheckedPopupMenuItem(
            value: 'pause',
            checked: demoMock.knobs.pauseOnIssue,
            child: const Text('Partner pauses on pick'),
          ),
        ],
        PopupMenuItem(
          value: 'expire',
          enabled: _phase == _Phase.pass,
          child: const Text('Expire this pass now'),
        ),
        const PopupMenuItem(
          value: 'settings',
          child: Text('Account and settings'),
        ),
      ],
    );
  }

  Widget _body(BuildContext context) {
    switch (_phase) {
      case _Phase.start:
        return PayStartView(onScan: _scanToPay, onPick: _choose);
      case _Phase.amount:
        final shop = _payAt!;
        return AmountView(
          shop: shop,
          note: _amountForPass
              ? 'Your ${_pass?.perkText.toLowerCase() ?? 'perk'} is applied when you pay.'
              : null,
          onPay: _submitAmount,
        );
      case _Phase.paying:
        return const _Centered(
          child: ThinkingPanel(stage: 'Confirming your payment…', size: 110),
        );
      case _Phase.paid:
        return _PaidView(
          payment: _payment!,
          chips: _defaultChips,
          onChip: _chip,
        );
      case _Phase.thinking:
        return _Centered(
          footer: _stage.detail == null
              ? null
              : Text(
                  _stage.detail!,
                  style: TextStyle(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                ),
          child: ThinkingPanel(
            title: _category == null
                ? 'Finding your next stop'
                : 'Finding a ${_category!} stop',
            stage: '${_stage.label}…',
            step: _stageIndex,
            totalSteps: 4,
            size: 150,
          ),
        );
      case _Phase.suggestions:
        return _SuggestionsView(
          result: _result!,
          notice: _notice,
          payerName: _payment?.merchantName ?? 'your shop',
          onPick: _pick,
          onSkip: () => _chip(const CategoryChip('skip', 'Skip')),
          onTryOther: () => _chip(
            _category == 'chai'
                ? const CategoryChip('dessert', 'Dessert')
                : const CategoryChip('chai', 'Chai'),
          ),
          otherLabel: _category == 'chai' ? 'Dessert' : 'Chai',
        );
      case _Phase.issuing:
        return _IssuingView(name: _picked?.name ?? 'the shop');
      case _Phase.pass:
        return _PassView(
          pass: _pass!,
          onScan: _scanForPass,
          onPayDirect: () => _payForPass(),
          onExpired: () => _go(_Phase.expired),
        );
      case _Phase.redeeming:
        return _Centered(
          child: ThinkingPanel(
            stage: 'Confirming your visit at ${_pass?.toName ?? 'the shop'}…',
            size: 110,
          ),
        );
      case _Phase.redeemed:
        return _RedeemedView(
          pass: _pass!,
          payment: _redeem!,
          fromName: _payment?.merchantName ?? _pass!.fromName,
          onDone: _restart,
        );
      case _Phase.expired:
        return _ExpiredView(
          pass: _pass,
          paidAnyway: _redeem,
          onFindNew: () {
            _pass = null;
            _redeem = null;
            if (_payment == null) {
              _restart();
            } else {
              _ask();
            }
          },
          onDone: _restart,
        );
      case _Phase.skipped:
        return _SkippedView(
          name: _payment?.merchantName ?? 'the shop',
          onDone: _restart,
        );
      case _Phase.error:
        return _Centered(
          child: EmptyState(
            icon: Icons.wifi_off_rounded,
            title: "That didn't go through",
            body: _errorText,
            primary: FilledButton(
              onPressed: _retry,
              child: const Text('Try again'),
            ),
            secondary: TextButton(
              onPressed: _restart,
              child: const Text('Start over'),
            ),
          ),
        );
    }
  }
}

// ---------------------------------------------------------------- pieces

class _TopBar extends StatelessWidget {
  const _TopBar({
    required this.phase,
    required this.onBack,
    required this.menu,
  });
  final _Phase phase;
  final VoidCallback? onBack;
  final Widget menu;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(Gap.s, Gap.s, Gap.s, 0),
      child: Row(
        children: [
          if (onBack != null)
            IconButton(
              onPressed: onBack,
              icon: const Icon(Icons.close),
              tooltip: 'Start over',
            )
          else
            const SizedBox(width: 48),
          Expanded(child: const Center(child: PadosiWordmark(size: 26))),
          menu,
        ],
      ),
    );
  }
}

class _Centered extends StatelessWidget {
  const _Centered({required this.child, this.footer});
  final Widget child;
  final Widget? footer;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(Gap.l),
      child: Column(
        children: [
          const Spacer(flex: 2),
          Center(child: child),
          if (footer != null) ...[const SizedBox(height: Gap.s), footer!],
          const Spacer(flex: 3),
        ],
      ),
    );
  }
}

class _PaidView extends StatelessWidget {
  const _PaidView({
    required this.payment,
    required this.chips,
    required this.onChip,
  });
  final PaymentResult payment;
  final List<CategoryChip> chips;
  final ValueChanged<CategoryChip> onChip;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.all(Gap.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Spacer(),
          const Center(child: SuccessTick(size: 88)),
          const SizedBox(height: Gap.l),
          Text(
            'Paid ${rs(payment.amount)}',
            textAlign: TextAlign.center,
            style: t.displaySmall,
          ),
          const SizedBox(height: Gap.xs),
          Text(
            'to ${payment.merchantName} · ${timeLabel(payment.ts)}',
            textAlign: TextAlign.center,
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
          const Spacer(),
          Text('Next stop?', style: t.headlineSmall),
          const SizedBox(height: Gap.xs),
          Text(
            'A partner shop nearby, with a free perk. No price cuts, just a little extra.',
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
          const SizedBox(height: Gap.m),
          Row(
            children: [
              for (final c in chips) ...[
                Expanded(
                  child: c.isSkip
                      ? OutlinedButton(
                          onPressed: () => onChip(c),
                          style: OutlinedButton.styleFrom(
                            minimumSize: const Size(64, 72),
                          ),
                          child: Text(c.label),
                        )
                      : FilledButton.tonal(
                          onPressed: () => onChip(c),
                          style: FilledButton.styleFrom(
                            minimumSize: const Size(64, 72),
                            padding: const EdgeInsets.symmetric(
                              horizontal: 4,
                              vertical: 10,
                            ),
                          ),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(categoryIcon(c.category), size: 24),
                              const SizedBox(height: 4),
                              FittedBox(child: Text(c.label)),
                            ],
                          ),
                        ),
                ),
                if (c != chips.last) const SizedBox(width: Gap.s),
              ],
            ],
          ),
          const SizedBox(height: Gap.m),
        ],
      ),
    );
  }
}

class _SuggestionsView extends StatelessWidget {
  const _SuggestionsView({
    required this.result,
    required this.notice,
    required this.payerName,
    required this.onPick,
    required this.onSkip,
    required this.onTryOther,
    required this.otherLabel,
  });
  final SuggestResult result;
  final String? notice;
  final String payerName;
  final ValueChanged<Suggestion> onPick;
  final VoidCallback onSkip;
  final VoidCallback onTryOther;
  final String otherLabel;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final list = result.suggestions.take(3).toList();

    if (list.isEmpty) {
      final paused = result.referralsPaused;
      return _Centered(
        child: EmptyState(
          icon: paused ? Icons.pause_circle_outline : Icons.nightlight_outlined,
          title: paused
              ? '$payerName isn\'t sending customers right now'
              : 'No partner open nearby',
          body:
              notice ??
              (paused
                  ? 'Their own rule pauses Next stop at this hour. Your payment went through as normal.'
                  : (result.headline.isNotEmpty
                        ? result.headline
                        : 'Every partner shop within a 5-minute walk is closed or full right now.')),
          primary: paused
              ? FilledButton(onPressed: onSkip, child: const Text('Done'))
              : FilledButton.tonal(
                  onPressed: onTryOther,
                  child: Text('Try $otherLabel instead'),
                ),
          secondary: paused
              ? null
              : TextButton(
                  onPressed: onSkip,
                  child: const Text('Skip for now'),
                ),
        ),
      );
    }

    return ListView(
      padding: const EdgeInsets.fromLTRB(Gap.l, Gap.m, Gap.l, Gap.l),
      children: [
        Text('Next stop', style: t.labelLarge?.copyWith(color: cs.primary)),
        const SizedBox(height: Gap.s),
        Text(
          result.headline.isNotEmpty
              ? result.headline
              : 'Three good stops nearby',
          style: t.headlineSmall,
        ),
        const SizedBox(height: Gap.m),
        if (notice != null) ...[
          NoticeBar(icon: Icons.pause_circle_outline, text: notice!),
          const SizedBox(height: Gap.m),
        ],
        for (final (i, s) in list.indexed) ...[
          _SuggestionCard(s: s, best: i == 0, onTap: () => onPick(s)),
          const SizedBox(height: Gap.m),
        ],
        TextButton(onPressed: onSkip, child: const Text('No thanks, skip')),
        if (result.source == 'local_fallback')
          Padding(
            padding: const EdgeInsets.only(top: Gap.s),
            child: Text(
              'Picked without the AI this time (it was slow).',
              textAlign: TextAlign.center,
              style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
            ),
          ),
      ],
    );
  }
}

class _SuggestionCard extends StatelessWidget {
  const _SuggestionCard({
    required this.s,
    required this.best,
    required this.onTap,
  });
  final Suggestion s;
  final bool best;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: BorderSide(
          color: best ? cs.primary : cs.outlineVariant,
          width: best ? 1.5 : 1,
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: s.passReady ? onTap : null,
        child: Padding(
          padding: const EdgeInsets.all(Gap.m + 2),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  CategoryAvatar(category: s.category),
                  const SizedBox(width: Gap.m),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(s.name, style: t.titleLarge),
                        const SizedBox(height: 2),
                        Text(
                          '${walkLabel(s.walkMin)} · ${distanceLabel(s.distanceM)}',
                          style: t.bodyMedium?.copyWith(
                            color: cs.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (best) const Pill(text: 'Best fit'),
                ],
              ),
              if (s.perkText != null) ...[
                const SizedBox(height: Gap.m),
                Row(
                  children: [
                    Icon(Icons.redeem_rounded, size: 20, color: cs.primary),
                    const SizedBox(width: Gap.s),
                    Expanded(
                      child: Text(
                        s.perkText!,
                        style: t.titleMedium?.copyWith(color: cs.primary),
                      ),
                    ),
                  ],
                ),
              ],
              if (s.reason.isNotEmpty) ...[
                const SizedBox(height: Gap.s),
                Text(
                  s.reason,
                  style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                ),
              ],
              const SizedBox(height: Gap.m),
              if (s.passReady)
                Row(
                  children: [
                    Text(
                      'Get my pass',
                      style: t.labelLarge?.copyWith(color: cs.primary),
                    ),
                    const SizedBox(width: 4),
                    Icon(
                      Icons.arrow_forward_rounded,
                      size: 18,
                      color: cs.primary,
                    ),
                  ],
                )
              else
                Text(
                  'Not on Padosi yet · no pass, just a tip',
                  style: t.labelLarge?.copyWith(color: cs.onSurfaceVariant),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Pass issuing is quick on the server, but we still show the orbs with
/// what's happening so the moment feels deliberate.
class _IssuingView extends StatefulWidget {
  const _IssuingView({required this.name});
  final String name;

  @override
  State<_IssuingView> createState() => _IssuingViewState();
}

class _IssuingViewState extends State<_IssuingView> {
  int _i = 0;
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _t = Timer.periodic(const Duration(milliseconds: 700), (_) {
      if (_i < 2) setState(() => _i++);
    });
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final stages = [
      'Checking ${widget.name} is open…',
      'Holding your perk…',
      'Making your one-time pass…',
    ];
    return _Centered(
      child: ThinkingPanel(
        stage: stages[_i],
        step: _i,
        totalSteps: 3,
        size: 130,
      ),
    );
  }
}

class _PassView extends StatefulWidget {
  const _PassView({
    required this.pass,
    required this.onScan,
    required this.onPayDirect,
    required this.onExpired,
  });
  final PadosiPass pass;
  final VoidCallback onScan;
  final VoidCallback onPayDirect;
  final VoidCallback onExpired;

  @override
  State<_PassView> createState() => _PassViewState();
}

class _PassViewState extends State<_PassView> {
  Timer? _tick;
  Duration _left = Duration.zero;

  @override
  void initState() {
    super.initState();
    _update();
    _tick = Timer.periodic(const Duration(seconds: 1), (_) => _update());
  }

  void _update() {
    final left = widget.pass.expiresAt.difference(DateTime.now());
    if (left <= Duration.zero) {
      _tick?.cancel();
      WidgetsBinding.instance.addPostFrameCallback((_) => widget.onExpired());
    }
    if (mounted) setState(() => _left = left);
  }

  @override
  void dispose() {
    _tick?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final p = widget.pass;
    final total = p.expiresAt
        .difference(p.issuedAt)
        .inSeconds
        .clamp(1, 1 << 30);
    final frac = (_left.inSeconds / total).clamp(0.0, 1.0);
    final hours = _left.inHours;
    final leftText = hours >= 1
        ? '${hours}h ${_left.inMinutes % 60}m left'
        : '${countdown(_left)} left';
    return ListView(
      padding: const EdgeInsets.fromLTRB(Gap.l, Gap.m, Gap.l, Gap.l),
      children: [
        Text('Your pass', style: t.labelLarge?.copyWith(color: cs.primary)),
        const SizedBox(height: Gap.s),
        Text(p.toName, style: t.headlineMedium),
        if (p.toWalkMin != null)
          Text(
            walkLabel(p.toWalkMin!),
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
        const SizedBox(height: Gap.l),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.l),
            child: Column(
              children: [
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(16),
                  ),
                  child: QrImageView(
                    data: p.qrPayload,
                    size: 200,
                    backgroundColor: Colors.white,
                    eyeStyle: const QrEyeStyle(
                      eyeShape: QrEyeShape.square,
                      color: Color(0xFF14161A),
                    ),
                    dataModuleStyle: const QrDataModuleStyle(
                      dataModuleShape: QrDataModuleShape.square,
                      color: Color(0xFF14161A),
                    ),
                    semanticsLabel: 'Pass QR code',
                  ),
                ),
                const SizedBox(height: Gap.m),
                SelectableText(
                  p.passCode,
                  style: t.headlineSmall?.copyWith(
                    letterSpacing: 2,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
                const SizedBox(height: Gap.m),
                Row(
                  children: [
                    Icon(Icons.redeem_rounded, color: cs.primary),
                    const SizedBox(width: Gap.s),
                    Expanded(child: Text(p.perkText, style: t.titleMedium)),
                  ],
                ),
                const SizedBox(height: Gap.m),
                ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: LinearProgressIndicator(
                    value: frac,
                    minHeight: 6,
                    backgroundColor: cs.surfaceContainer,
                  ),
                ),
                const SizedBox(height: Gap.s),
                Row(
                  children: [
                    Icon(
                      Icons.timer_outlined,
                      size: 18,
                      color: cs.onSurfaceVariant,
                    ),
                    const SizedBox(width: 6),
                    Text(
                      leftText,
                      style: t.bodyLarge?.copyWith(
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                    const Spacer(),
                    Text(
                      'until ${timeLabel(p.expiresAt)}',
                      style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: Gap.m),
        Text(
          'Show this at the counter, then pay with Paytm as usual. The perk is applied when you pay.',
          style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
        ),
        const SizedBox(height: Gap.l),
        FilledButton.icon(
          onPressed: widget.onScan,
          icon: const Icon(Icons.qr_code_scanner),
          label: Text('Scan ${p.toName} QR to pay'),
        ),
        const SizedBox(height: Gap.xs),
        TextButton(
          onPressed: widget.onPayDirect,
          child: Text("Can't scan? Pay ${p.toName} here"),
        ),
      ],
    );
  }
}

class _RedeemedView extends StatelessWidget {
  const _RedeemedView({
    required this.pass,
    required this.payment,
    required this.fromName,
    required this.onDone,
  });
  final PadosiPass pass;
  final PaymentResult payment;
  final String fromName;
  final VoidCallback onDone;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.all(Gap.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Spacer(),
          const Center(child: SuccessTick(size: 96)),
          const SizedBox(height: Gap.l),
          Text(
            'Visit confirmed',
            textAlign: TextAlign.center,
            style: t.displaySmall,
          ),
          const SizedBox(height: Gap.s),
          Text(
            'You paid ${rs(payment.amount)} at ${pass.toName}.',
            textAlign: TextAlign.center,
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
          const SizedBox(height: Gap.l),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(Gap.m + 2),
              child: Column(
                children: [
                  InfoRow(
                    icon: Icons.redeem_rounded,
                    label: 'Your perk',
                    value: pass.perkText,
                  ),
                  const Divider(height: Gap.l),
                  InfoRow(
                    icon: Icons.confirmation_number_outlined,
                    label: 'Pass',
                    value: '${pass.passCode} · used',
                  ),
                  const Divider(height: Gap.l),
                  InfoRow(
                    icon: Icons.near_me_outlined,
                    label: 'Suggested after',
                    value: 'Your visit to $fromName',
                  ),
                ],
              ),
            ),
          ),
          const Spacer(),
          FilledButton(onPressed: onDone, child: const Text('Done')),
        ],
      ),
    );
  }
}

class _ExpiredView extends StatelessWidget {
  const _ExpiredView({
    required this.pass,
    required this.paidAnyway,
    required this.onFindNew,
    required this.onDone,
  });
  final PadosiPass? pass;
  final PaymentResult? paidAnyway;
  final VoidCallback onFindNew;
  final VoidCallback onDone;

  @override
  Widget build(BuildContext context) {
    final paid = paidAnyway;
    return _Centered(
      child: EmptyState(
        icon: Icons.timer_off_outlined,
        title: 'This pass has expired',
        body: paid != null
            ? 'Your payment of ${rs(paid.amount)} went through, but the pass was no longer valid, so the perk wasn\'t added.'
            : 'Passes last a short while. ${pass != null ? 'The ${pass!.perkText.toLowerCase()} at ${pass!.toName} is no longer held.' : ''}',
        primary: FilledButton(
          onPressed: onFindNew,
          child: const Text('Find a new next stop'),
        ),
        secondary: TextButton(onPressed: onDone, child: const Text('Done')),
      ),
    );
  }
}

class _SkippedView extends StatelessWidget {
  const _SkippedView({required this.name, required this.onDone});
  final String name;
  final VoidCallback onDone;

  @override
  Widget build(BuildContext context) {
    return _Centered(
      child: EmptyState(
        icon: Icons.check_circle_outline,
        title: 'All done',
        body: "No next stop this time. Your payment to $name is complete.",
        primary: FilledButton(onPressed: onDone, child: const Text('Done')),
      ),
    );
  }
}
