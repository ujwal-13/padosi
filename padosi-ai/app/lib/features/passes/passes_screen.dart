import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/models.dart';
import 'package:padosi_app/shared/widgets/padosi_loader.dart';
import 'package:padosi_app/state/providers.dart';

/// My passes: ones ready to use first, then the history (used and expired).
class PassesScreen extends ConsumerWidget {
  const PassesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final passes = ref.watch(myPassesProvider);

    return RefreshIndicator(
      onRefresh: () => ref.refresh(myPassesProvider.future),
      child: ListView(
        padding: const EdgeInsets.fromLTRB(Gap.l, Gap.l, Gap.l, 140),
        children: [
          Text('My passes', style: t.headlineMedium),
          const SizedBox(height: Gap.xs),
          Text(
            'Show a pass at the counter, then pay as usual. The perk is applied when you pay.',
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
          const SizedBox(height: Gap.l),
          ...passes.when(
            loading: () => [
              const Padding(
                padding: EdgeInsets.only(top: Gap.xl),
                child: Center(
                  child: PadosiLoader(size: 64, label: 'Loading your passes…'),
                ),
              ),
            ],
            error: (e, _) => [
              _Empty(
                icon: Icons.cloud_off_outlined,
                title: "Couldn't load your passes",
                body: e is ApiError ? e.message : 'Please try again.',
                action: FilledButton(
                  onPressed: () => ref.invalidate(myPassesProvider),
                  child: const Text('Try again'),
                ),
              ),
            ],
            data: (list) {
              final ready = list.where((p) => p.isActive).toList();
              final history = list.where((p) => !p.isActive).toList();
              if (list.isEmpty) {
                return [
                  _Empty(
                    icon: Icons.confirmation_number_outlined,
                    title: 'No passes yet',
                    body:
                        'Pay at a shop, pick your next stop, and your pass shows up here.',
                    action: FilledButton(
                      onPressed: () => context.go('/pay'),
                      child: const Text('Pay a shop'),
                    ),
                  ),
                ];
              }
              return [
                if (ready.isNotEmpty) ...[
                  _Header('Ready to use', ready.length),
                  for (final p in ready) PassTile(pass: p),
                  const SizedBox(height: Gap.l),
                ],
                if (history.isNotEmpty) ...[
                  _Header('History', history.length),
                  for (final p in history) PassTile(pass: p),
                ],
              ];
            },
          ),
        ],
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header(this.title, this.count);
  final String title;
  final int count;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: Gap.s),
      child: Text(
        '$title · $count',
        style: t.titleMedium?.copyWith(color: cs.onSurfaceVariant),
      ),
    );
  }
}

/// One pass. Active passes open in the Pay tab (QR + pay there to redeem).
class PassTile extends ConsumerWidget {
  const PassTile({super.key, required this.pass});
  final PadosiPass pass;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final active = pass.isActive;
    final (label, color, icon) = active
        ? ('Ready', cs.primary, Icons.qr_code_2_rounded)
        : pass.isRedeemed
        ? ('Used', cs.ok, Icons.check_circle_outline)
        : ('Expired', cs.onSurfaceVariant, Icons.timer_off_outlined);
    final when = active
        ? 'Use by ${timeLabel(pass.expiresAt)}'
        : pass.isRedeemed
        ? 'Used ${timeLabel(pass.redeemedAt ?? pass.issuedAt)}${pass.redeemedAmount == null ? '' : ' · paid ${rs(pass.redeemedAmount!)}'}'
        : 'Expired ${timeLabel(pass.expiresAt)}';

    return Card(
      margin: const EdgeInsets.only(bottom: Gap.s),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(
          color: active ? cs.primary : cs.outlineVariant,
          width: active ? 1.5 : 1,
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: active
            ? () {
                ref.read(openPassProvider.notifier).open(pass);
                context.go('/pay');
              }
            : null,
        child: Padding(
          padding: const EdgeInsets.all(Gap.m),
          child: Row(
            children: [
              Container(
                width: 48,
                height: 48,
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Icon(icon, color: color),
              ),
              const SizedBox(width: Gap.m),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(pass.toName, style: t.titleMedium),
                    const SizedBox(height: 2),
                    Text(
                      pass.perkText,
                      style: t.bodyMedium?.copyWith(
                        color: cs.primary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '$when · ${pass.passCode}',
                      style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: Gap.s),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(label, style: t.labelLarge?.copyWith(color: color)),
                  if (active) Icon(Icons.chevron_right, color: cs.primary),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty({
    required this.icon,
    required this.title,
    required this.body,
    required this.action,
  });
  final IconData icon;
  final String title;
  final String body;
  final Widget action;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(top: Gap.xl),
      child: Column(
        children: [
          Icon(icon, size: 48, color: cs.onSurfaceVariant),
          const SizedBox(height: Gap.m),
          Text(title, style: t.titleLarge, textAlign: TextAlign.center),
          const SizedBox(height: Gap.xs),
          Text(
            body,
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: Gap.l),
          action,
        ],
      ),
    );
  }
}
