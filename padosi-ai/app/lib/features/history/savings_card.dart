// "You saved ₹X with Padosi" on Home: estimated value of the free perks the customer redeemed with passes
// (GET /me/savings). Tap for the list of perks. Same numbers the voice agent's get_my_savings tool reads.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;

import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/api.dart';
import 'package:padosi_app/state/providers.dart';

class SavingItem {
  SavingItem(this.shop, this.perk, this.saved, this.spent, this.when, this.suggestedAfter);
  final String shop, perk;
  final num saved, spent;
  final DateTime? when;
  final String? suggestedAfter;
}

class Savings {
  Savings(this.total, this.passesUsed, this.items);
  final num total;
  final int passesUsed;
  final List<SavingItem> items;
}

final savingsProvider = FutureProvider.autoDispose<Savings>((ref) async {
  final api = ref.watch(apiProvider);
  if (api is! LiveApi) {
    return Savings(25, 2, [
      SavingItem('Mulund Chai Junction', 'Free bun maska with 2 chais', 10, 30, DateTime.now(), 'Casserts'),
      SavingItem('Casserts', 'Free topping', 15, 280, DateTime.now(), 'Spice Route Kitchen'),
    ]);
  }
  final r = await http
      .get(Uri.parse('${api.baseUrl}/me/savings').replace(queryParameters: {'period': 'all'}),
          headers: {'X-Customer-Id': api.customerId, 'accept': 'application/json'})
      .timeout(const Duration(seconds: 12));
  if (r.statusCode != 200) throw Exception('HTTP ${r.statusCode}');
  final j = (jsonDecode(utf8.decode(r.bodyBytes)) as Map).cast<String, dynamic>();
  final items = ((j['items'] as List?) ?? const []).whereType<Map>().map((m) {
    final e = m.cast<String, dynamic>();
    return SavingItem(
      '${e['merchant_name'] ?? 'Shop'}',
      '${e['perk'] ?? 'Free perk'}',
      (e['saved_inr'] as num?) ?? 0,
      (e['spent_inr'] as num?) ?? 0,
      DateTime.tryParse('${e['redeemed_at']}'.replaceFirst(' ', 'T')),
      e['suggested_after'] as String?,
    );
  }).toList();
  return Savings((j['total_saved_inr'] as num?) ?? 0, (j['passes_used'] as num?)?.toInt() ?? items.length, items);
});

class SavingsCard extends ConsumerWidget {
  const SavingsCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final s = ref.watch(savingsProvider);
    final (title, sub) = s.when(
      loading: () => ('Your Padosi savings', 'Loading…'),
      error: (_, _) => ('Your Padosi savings', "Couldn't load right now"),
      data: (d) => d.passesUsed == 0
          ? ('No savings yet', 'Use a Padosi pass at a partner shop to get a free perk')
          : ('You saved ${rs(d.total)} with Padosi',
             '${d.passesUsed} free ${plural(d.passesUsed, 'perk', 'perks')} from passes'),
    );
    return Card(
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(color: cs.ok.withValues(alpha: 0.35)),
      ),
      color: cs.ok.withValues(alpha: 0.06),
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: Gap.m, vertical: 4),
        leading: Container(
          width: 44,
          height: 44,
          decoration: BoxDecoration(color: cs.ok.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(14)),
          child: Icon(Icons.savings_outlined, color: cs.ok),
        ),
        title: Text(title, style: t.titleMedium),
        subtitle: Text(sub, style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant)),
        trailing: Icon(Icons.chevron_right, color: cs.onSurfaceVariant),
        onTap: s.hasValue && (s.value?.passesUsed ?? 0) > 0 ? () => _showSavings(context, s.value!) : null,
      ),
    );
  }
}

void _showSavings(BuildContext context, Savings d) => showModalBottomSheet<void>(
  context: context,
  showDragHandle: true,
  isScrollControlled: true,
  useSafeArea: true,
  shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
  builder: (ctx) {
    final t = Theme.of(ctx).textTheme;
    final cs = Theme.of(ctx).colorScheme;
    return ListView(
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.xl),
      children: [
        Text('You saved', textAlign: TextAlign.center, style: t.titleMedium?.copyWith(color: cs.onSurfaceVariant)),
        Text(rs(d.total), textAlign: TextAlign.center,
            style: t.displaySmall?.copyWith(color: cs.ok, fontWeight: FontWeight.w700)),
        Text('${d.passesUsed} free ${plural(d.passesUsed, 'perk', 'perks')} with Padosi passes',
            textAlign: TextAlign.center, style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant)),
        const SizedBox(height: Gap.l),
        for (final i in d.items)
          Card(
            margin: const EdgeInsets.only(bottom: Gap.s),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18), side: BorderSide(color: cs.outlineVariant)),
            child: Padding(
              padding: const EdgeInsets.all(Gap.m),
              child: Row(
                children: [
                  Icon(Icons.card_giftcard_outlined, color: cs.ok),
                  const SizedBox(width: Gap.m),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(i.perk, style: t.titleSmall),
                        const SizedBox(height: 2),
                        Text(
                          [
                            i.shop,
                            if (i.when != null) timeLabel(i.when!),
                            if (i.spent > 0) 'you paid ${rs(i.spent)}',
                          ].join(' · '),
                          style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                        ),
                        if (i.suggestedAfter != null)
                          Text('Suggested after ${i.suggestedAfter}',
                              style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant)),
                      ],
                    ),
                  ),
                  Text('+${rs(i.saved)}', style: t.titleMedium?.copyWith(color: cs.ok)),
                ],
              ),
            ),
          ),
        const SizedBox(height: Gap.s),
        Text('Perk values are estimates. Simulated Paytm payments (demo data).',
            textAlign: TextAlign.center, style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant)),
      ],
    );
  },
);
