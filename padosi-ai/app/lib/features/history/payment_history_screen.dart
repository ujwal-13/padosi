// Payment history: the customer's (simulated) Paytm payments, newest first, with a spend summary per period.
// Backend: GET /me/payments?limit=50&period=… and GET /me/spend?period=… (API.md v1.3). Same numbers the voice agent uses.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;

import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/api.dart';
import 'package:padosi_app/shared/widgets/padosi_loader.dart';
import 'package:padosi_app/state/providers.dart';

class Payment {
  Payment({
    required this.txnId,
    required this.ts,
    required this.amount,
    required this.status,
    required this.merchantName,
    required this.category,
    required this.locality,
    required this.method,
    required this.viaPass,
    this.merchantId = '',
    this.source = '',
    this.passId,
  });

  factory Payment.fromJson(Map<String, dynamic> j) => Payment(
    txnId: '${j['txn_id'] ?? ''}',
    ts:
        DateTime.tryParse('${j['ts']}'.replaceFirst(' ', 'T')) ??
        DateTime.now(),
    amount: (j['amount_inr'] as num?) ?? 0,
    status: '${j['status'] ?? 'SUCCESS'}',
    merchantName: '${j['merchant_name'] ?? 'Shop'}',
    category: '${j['category'] ?? ''}',
    locality: '${j['locality'] ?? ''}',
    method: '${j['payment_method'] ?? 'UPI'}',
    viaPass: j['pass_id'] != null,
    merchantId: '${j['merchant_id'] ?? ''}',
    source: '${j['source'] ?? ''}',
    passId: j['pass_id'] as String?,
  );

  final String txnId,
      status,
      merchantName,
      category,
      locality,
      method,
      merchantId,
      source;
  final String? passId;
  final DateTime ts;
  final num amount;
  final bool viaPass;
  bool get ok => status == 'SUCCESS';
}

class HistoryData {
  HistoryData(this.payments, this.total, this.count);
  final List<Payment> payments;
  final num total;
  final int count;
}

const periods = [
  ('all', 'All'),
  ('today', 'Today'),
  ('week', 'This week'),
  ('month', 'This month'),
];

class _PeriodNotifier extends Notifier<String> {
  @override
  String build() => 'all';
  void set(String p) => state = p;
}

final historyPeriodProvider = NotifierProvider<_PeriodNotifier, String>(
  _PeriodNotifier.new,
);

final paymentHistoryProvider = FutureProvider.autoDispose<HistoryData>((
  ref,
) async {
  final period = ref.watch(historyPeriodProvider);
  final api = ref.watch(apiProvider);
  if (api is! LiveApi) return _sample(period);
  final h = {'X-Customer-Id': api.customerId, 'accept': 'application/json'};
  Future<Map<String, dynamic>> get(String path, Map<String, String> q) async {
    final r = await http
        .get(
          Uri.parse('${api.baseUrl}$path').replace(queryParameters: q),
          headers: h,
        )
        .timeout(const Duration(seconds: 15));
    if (r.statusCode != 200) throw Exception('HTTP ${r.statusCode}');
    return (jsonDecode(utf8.decode(r.bodyBytes)) as Map)
        .cast<String, dynamic>();
  }

  final res = await Future.wait([
    get('/me/payments', {'limit': '50', 'period': period}),
    get('/me/spend', {'period': period}),
  ]);
  final list = ((res[0]['payments'] as List?) ?? const [])
      .whereType<Map>()
      .map((e) => Payment.fromJson(e.cast<String, dynamic>()))
      .toList();
  return HistoryData(
    list,
    (res[1]['total_inr'] as num?) ?? 0,
    (res[1]['count'] as num?)?.toInt() ?? list.length,
  );
});

HistoryData _sample(String period) {
  final now = DateTime.now();
  final list = [
    Payment(
      txnId: 'T1',
      ts: now.subtract(const Duration(hours: 1)),
      amount: 280,
      status: 'SUCCESS',
      merchantName: 'Casserts',
      category: 'dessert',
      locality: 'Mulund West',
      method: 'UPI',
      viaPass: true,
    ),
    Payment(
      txnId: 'T2',
      ts: now.subtract(const Duration(hours: 3)),
      amount: 650,
      status: 'SUCCESS',
      merchantName: 'Spice Route Kitchen',
      category: 'restaurant',
      locality: 'Mulund West',
      method: 'UPI',
      viaPass: false,
    ),
    Payment(
      txnId: 'T3',
      ts: now.subtract(const Duration(days: 1, hours: 2)),
      amount: 60,
      status: 'SUCCESS',
      merchantName: 'Chai Point',
      category: 'chai',
      locality: 'Mulund West',
      method: 'Wallet',
      viaPass: false,
    ),
  ];
  final ok = list.where((p) => p.ok);
  return HistoryData(list, ok.fold<num>(0, (a, p) => a + p.amount), ok.length);
}

class PaymentHistoryScreen extends ConsumerWidget {
  const PaymentHistoryScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final period = ref.watch(historyPeriodProvider);
    final data = ref.watch(paymentHistoryProvider);
    final label = periods.firstWhere((p) => p.$1 == period).$2;

    return Scaffold(
      appBar: AppBar(title: const Text('Payment history')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(paymentHistoryProvider.future),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(Gap.l, Gap.s, Gap.l, Gap.xl),
          children: [
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final (id, name) in periods)
                    Padding(
                      padding: const EdgeInsets.only(right: Gap.s),
                      child: ChoiceChip(
                        label: Text(name),
                        selected: period == id,
                        onSelected: (_) =>
                            ref.read(historyPeriodProvider.notifier).set(id),
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(height: Gap.m),
            ...data.when(
              loading: () => [
                const Padding(
                  padding: EdgeInsets.only(top: Gap.xl),
                  child: Center(
                    child: PadosiLoader(
                      size: 64,
                      label: 'Loading your payments…',
                    ),
                  ),
                ),
              ],
              error: (e, _) => [
                Padding(
                  padding: const EdgeInsets.only(top: Gap.xl),
                  child: Column(
                    children: [
                      Icon(
                        Icons.cloud_off_outlined,
                        size: 48,
                        color: cs.onSurfaceVariant,
                      ),
                      const SizedBox(height: Gap.m),
                      Text("Couldn't load your payments", style: t.titleLarge),
                      const SizedBox(height: Gap.m),
                      FilledButton(
                        onPressed: () => ref.invalidate(paymentHistoryProvider),
                        child: const Text('Try again'),
                      ),
                    ],
                  ),
                ),
              ],
              data: (d) => [
                _Summary(label: label, total: d.total, count: d.count),
                const SizedBox(height: Gap.l),
                if (d.payments.isEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: Gap.l),
                    child: Text(
                      'No payments ${period == 'all' ? 'yet' : label.toLowerCase()}.',
                      textAlign: TextAlign.center,
                      style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
                    ),
                  ),
                ..._grouped(context, d.payments),
                if (d.payments.length >= 50)
                  Padding(
                    padding: const EdgeInsets.only(top: Gap.s),
                    child: Text(
                      'Showing the latest 50 payments.',
                      textAlign: TextAlign.center,
                      style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                    ),
                  ),
                const SizedBox(height: Gap.m),
                Text(
                  'Simulated Paytm payments (demo data).',
                  textAlign: TextAlign.center,
                  style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _grouped(BuildContext context, List<Payment> list) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final out = <Widget>[];
    String? day;
    for (final p in list) {
      final d = _day(p.ts);
      if (d != day) {
        day = d;
        out.add(
          Padding(
            padding: const EdgeInsets.only(top: Gap.s, bottom: Gap.s),
            child: Text(
              d,
              style: t.titleSmall?.copyWith(color: cs.onSurfaceVariant),
            ),
          ),
        );
      }
      out.add(_PaymentTile(p));
    }
    return out;
  }

  static String _day(DateTime d) {
    final now = DateTime.now();
    final a = DateTime(d.year, d.month, d.day),
        b = DateTime(now.year, now.month, now.day);
    final diff = b.difference(a).inDays;
    if (diff == 0) return 'Today';
    if (diff == 1) return 'Yesterday';
    const m = [
      'Jan',
      'Feb',
      'Mar',
      'Apr',
      'May',
      'Jun',
      'Jul',
      'Aug',
      'Sep',
      'Oct',
      'Nov',
      'Dec',
    ];
    const w = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    return '${w[d.weekday - 1]}, ${d.day} ${m[d.month - 1]}';
  }
}

class _Summary extends StatelessWidget {
  const _Summary({
    required this.label,
    required this.total,
    required this.count,
  });
  final String label;
  final num total;
  final int count;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(Gap.l),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(22),
        gradient: LinearGradient(
          colors: [cs.primary, Color.lerp(cs.primary, Colors.black, 0.35)!],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label == 'All' ? 'Total spent' : 'Spent ${label.toLowerCase()}',
            style: t.titleMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.85),
            ),
          ),
          const SizedBox(height: Gap.xs),
          Text(
            rs(total),
            style: t.displaySmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: Gap.xs),
          Text(
            '$count ${plural(count, 'payment', 'payments')}',
            style: t.bodyMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.85),
            ),
          ),
        ],
      ),
    );
  }
}

class _PaymentTile extends StatelessWidget {
  const _PaymentTile(this.p);
  final Payment p;

  static const _icons = {
    'dessert': Icons.icecream_outlined,
    'restaurant': Icons.restaurant_outlined,
    'chai': Icons.local_cafe_outlined,
    'cafe': Icons.local_cafe_outlined,
    'grocery': Icons.shopping_basket_outlined,
    'pharmacy': Icons.local_pharmacy_outlined,
    'bakery': Icons.bakery_dining_outlined,
    'salon': Icons.content_cut_outlined,
    'stationery': Icons.edit_outlined,
  };

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final hh = p.ts.hour % 12 == 0 ? 12 : p.ts.hour % 12;
    final time =
        '$hh:${p.ts.minute.toString().padLeft(2, '0')} ${p.ts.hour < 12 ? 'AM' : 'PM'}';
    final sub = [
      if (p.category.isNotEmpty)
        p.category[0].toUpperCase() + p.category.substring(1),
      time,
      p.method,
    ].join(' · ');
    return Card(
      margin: const EdgeInsets.only(bottom: Gap.s),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(color: cs.outlineVariant),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => showPaymentDetails(context, p),
        child: Padding(
          padding: const EdgeInsets.all(Gap.m),
          child: Row(
            children: [
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  color: cs.primary.withValues(alpha: 0.10),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Icon(
                  _icons[p.category] ?? Icons.storefront_outlined,
                  color: cs.primary,
                ),
              ),
              const SizedBox(width: Gap.m),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      p.merchantName,
                      style: t.titleMedium,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    const SizedBox(height: 2),
                    Text(
                      sub,
                      style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                    ),
                    if (p.viaPass) ...[
                      const SizedBox(height: 4),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: cs.ok.withValues(alpha: 0.12),
                          borderRadius: BorderRadius.circular(20),
                        ),
                        child: Text(
                          'Padosi pass used',
                          style: t.labelSmall?.copyWith(color: cs.ok),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(width: Gap.s),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(
                    rs(p.amount),
                    style: t.titleMedium?.copyWith(
                      decoration: p.ok ? null : TextDecoration.lineThrough,
                      color: p.ok ? null : cs.onSurfaceVariant,
                    ),
                  ),
                  if (!p.ok)
                    Text(
                      'Failed',
                      style: t.labelSmall?.copyWith(color: cs.error),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------- details sheet

String _fullDate(DateTime d) {
  const m = [
    'January',
    'February',
    'March',
    'April',
    'May',
    'June',
    'July',
    'August',
    'September',
    'October',
    'November',
    'December',
  ];
  const w = [
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
  ];
  final hh = d.hour % 12 == 0 ? 12 : d.hour % 12;
  return '${w[d.weekday - 1]}, ${d.day} ${m[d.month - 1]} ${d.year} · $hh:${d.minute.toString().padLeft(2, '0')} ${d.hour < 12 ? 'AM' : 'PM'}';
}

/// Extra facts for one payment: totals at this shop, and the Padosi pass behind it (if any).
class _Extra {
  _Extra({
    this.shopTotal,
    this.shopCount,
    this.passCode,
    this.perk,
    this.fromShop,
  });
  final num? shopTotal;
  final int? shopCount;
  final String? passCode, perk, fromShop;
}

final _extraProvider = FutureProvider.autoDispose.family<_Extra, Payment>((
  ref,
  p,
) async {
  final api = ref.watch(apiProvider);
  if (api is! LiveApi) {
    return _Extra(
      shopTotal: p.amount,
      shopCount: 1,
      passCode: p.viaPass ? 'PDS-DEMO01' : null,
      perk: p.viaPass ? 'Free topping' : null,
      fromShop: p.viaPass ? 'Spice Route Kitchen' : null,
    );
  }
  final h = {'X-Customer-Id': api.customerId, 'accept': 'application/json'};
  Future<Map<String, dynamic>?> get(
    String path, [
    Map<String, String>? q,
  ]) async {
    try {
      final r = await http
          .get(
            Uri.parse('${api.baseUrl}$path').replace(queryParameters: q),
            headers: h,
          )
          .timeout(const Duration(seconds: 12));
      if (r.statusCode != 200) return null;
      return (jsonDecode(utf8.decode(r.bodyBytes)) as Map)
          .cast<String, dynamic>();
    } catch (_) {
      return null;
    }
  }

  final res = await Future.wait([
    get('/me/spend', {'period': 'all', 'merchant': p.merchantName}),
    if (p.passId != null) get('/passes/${p.passId}'),
  ]);
  final sp = res[0];
  final pass = res.length > 1 ? res[1] : null;
  return _Extra(
    shopTotal: sp?['total_inr'] as num?,
    shopCount: (sp?['count'] as num?)?.toInt(),
    passCode: pass?['pass_code'] as String?,
    perk: (pass?['perk'] as Map?)?['text'] as String?,
    fromShop: (pass?['from_merchant'] as Map?)?['name'] as String?,
  );
});

Future<void> showPaymentDetails(BuildContext context, Payment p) =>
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
      ),
      builder: (_) => _PaymentDetails(p),
    );

class _PaymentDetails extends ConsumerWidget {
  const _PaymentDetails(this.p);
  final Payment p;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final extra = ref.watch(_extraProvider(p));
    final statusColor = p.ok ? cs.ok : cs.error;
    final cat = p.category.isEmpty
        ? ''
        : p.category[0].toUpperCase() + p.category.substring(1);

    Widget row(String k, String v, {bool copy = false}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 120,
            child: Text(
              k,
              style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
            ),
          ),
          Expanded(
            child: Text(
              v,
              style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
          if (copy)
            InkWell(
              onTap: () {
                Clipboard.setData(ClipboardData(text: v));
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('Transaction ID copied')),
                );
              },
              child: Padding(
                padding: const EdgeInsets.only(left: 8),
                child: Icon(Icons.copy_rounded, size: 18, color: cs.primary),
              ),
            ),
        ],
      ),
    );

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.xl),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Center(
            child: Container(
              width: 64,
              height: 64,
              decoration: BoxDecoration(
                color: cs.primary.withValues(alpha: 0.10),
                borderRadius: BorderRadius.circular(20),
              ),
              child: Icon(
                _PaymentTile._icons[p.category] ?? Icons.storefront_outlined,
                color: cs.primary,
                size: 32,
              ),
            ),
          ),
          const SizedBox(height: Gap.s),
          Text(
            p.ok ? 'Paid to ${p.merchantName}' : 'Payment to ${p.merchantName}',
            textAlign: TextAlign.center,
            style: t.titleMedium,
          ),
          const SizedBox(height: Gap.xs),
          Text(
            rs(p.amount),
            textAlign: TextAlign.center,
            style: t.displaySmall?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: Gap.s),
          Center(
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
              decoration: BoxDecoration(
                color: statusColor.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(20),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    p.ok
                        ? Icons.check_circle_rounded
                        : Icons.error_outline_rounded,
                    size: 16,
                    color: statusColor,
                  ),
                  const SizedBox(width: 6),
                  Text(
                    p.ok ? 'Successful' : 'Failed',
                    style: t.labelLarge?.copyWith(color: statusColor),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: Gap.l),
          Card(
            margin: EdgeInsets.zero,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: BorderSide(color: cs.outlineVariant),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: Gap.m,
                vertical: 4,
              ),
              child: Column(
                children: [
                  row('Date & time', _fullDate(p.ts)),
                  row(
                    'Paid with',
                    p.method == 'UPI' ? 'Paytm UPI' : 'Paytm ${p.method}',
                  ),
                  if (cat.isNotEmpty) row('Category', cat),
                  if (p.locality.isNotEmpty) row('Area', p.locality),
                  row('Transaction ID', p.txnId, copy: true),
                ],
              ),
            ),
          ),
          const SizedBox(height: Gap.m),
          ...extra.when(
            loading: () => [
              const Padding(
                padding: EdgeInsets.all(Gap.m),
                child: Center(child: CircularProgressIndicator()),
              ),
            ],
            error: (_, _) => const <Widget>[],
            data: (x) => [
              if (p.viaPass) ...[
                Container(
                  padding: const EdgeInsets.all(Gap.m),
                  decoration: BoxDecoration(
                    color: cs.ok.withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(18),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(Icons.confirmation_number_outlined, color: cs.ok),
                      const SizedBox(width: Gap.m),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'Padosi pass used${x.passCode == null ? '' : ' · ${x.passCode}'}',
                              style: t.titleSmall,
                            ),
                            if (x.perk != null) ...[
                              const SizedBox(height: 2),
                              Text(
                                'Perk: ${x.perk}',
                                style: t.bodyMedium?.copyWith(
                                  color: cs.ok,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                            if (x.fromShop != null) ...[
                              const SizedBox(height: 2),
                              Text(
                                'Suggested after you paid at ${x.fromShop}',
                                style: t.bodySmall?.copyWith(
                                  color: cs.onSurfaceVariant,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: Gap.m),
              ],
              if ((x.shopCount ?? 0) > 0)
                Container(
                  padding: const EdgeInsets.all(Gap.m),
                  decoration: BoxDecoration(
                    color: cs.primary.withValues(alpha: 0.07),
                    borderRadius: BorderRadius.circular(18),
                  ),
                  child: Row(
                    children: [
                      Icon(Icons.insights_outlined, color: cs.primary),
                      const SizedBox(width: Gap.m),
                      Expanded(
                        child: Text(
                          'You have paid ${p.merchantName} ${x.shopCount} ${plural(x.shopCount!, 'time', 'times')}, '
                          '${rs(x.shopTotal ?? 0)} in total.',
                          style: t.bodyMedium,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
          const SizedBox(height: Gap.m),
          Text(
            'Simulated Paytm payment (demo data).',
            textAlign: TextAlign.center,
            style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
          ),
        ],
      ),
    );
  }
}
