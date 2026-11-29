import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/auth/session.dart';
import 'package:padosi_app/features/history/savings_card.dart';
import 'package:padosi_app/features/passes/passes_screen.dart';
import 'package:padosi_app/features/voice/voice_screen.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';
import 'package:padosi_app/state/providers.dart';

/// Customer home: pay a shop, see passes ready to use, and how Padosi works.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  String _greeting() {
    final h = DateTime.now().hour;
    if (h < 12) return 'Good morning';
    if (h < 17) return 'Good afternoon';
    return 'Good evening';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider).value;
    final passes = ref.watch(myPassesProvider).value ?? const [];
    final ready = passes.where((p) => p.isActive).toList();
    final used = passes.where((p) => p.isRedeemed).length;
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;

    return RefreshIndicator(
      onRefresh: () {
        ref.invalidate(savingsProvider);
        return ref.refresh(myPassesProvider.future);
      },
      child: ListView(
        padding: const EdgeInsets.fromLTRB(Gap.m + 4, Gap.m, Gap.m + 4, 140),
        children: [
          Row(
            children: [
              const PadosiWordmark(size: 30),
              const Spacer(),
              Semantics(
                button: true,
                label: 'Ask Padosi by voice',
                child: Material(
                  color: cs.secondaryContainer,
                  shape: const CircleBorder(),
                  child: InkWell(
                    key: const Key('home-voice'),
                    customBorder: const CircleBorder(),
                    onTap: () => openVoice(context),
                    child: SizedBox(
                      width: 44,
                      height: 44,
                      child: Icon(Icons.mic_none_rounded, color: cs.primary),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Semantics(
                button: true,
                label: 'Account',
                child: GestureDetector(
                  onTap: () => context.push('/account'),
                  child: CircleAvatar(
                    radius: 22,
                    backgroundColor: cs.secondaryContainer,
                    child: Text(
                      session?.initials ?? 'P',
                      style: t.titleMedium?.copyWith(color: cs.primary),
                    ),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: Gap.l),
          Text(
            '${_greeting()}, ${session?.firstName ?? 'there'}',
            style: t.headlineSmall,
          ),
          Text(
            'Get a free perk at the shop next door.',
            style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
          ),
          const SizedBox(height: Gap.l),

          // Pay hero.
          Container(
            padding: const EdgeInsets.all(Gap.l),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(28),
              gradient: const LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [Color(0xFF0A6CD6), Color(0xFF002E6E)],
              ),
              boxShadow: [
                BoxShadow(
                  color: kNavy.withValues(alpha: 0.25),
                  blurRadius: 18,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Paying at a shop?',
                  style: t.titleLarge?.copyWith(color: Colors.white),
                ),
                const SizedBox(height: Gap.xs),
                Text(
                  'After you pay, Padosi picks an open shop nearby with a free perk for you.',
                  style: t.bodyMedium?.copyWith(
                    color: Colors.white.withValues(alpha: 0.85),
                  ),
                ),
                const SizedBox(height: Gap.m),
                FilledButton.icon(
                  style: FilledButton.styleFrom(
                    backgroundColor: Colors.white,
                    foregroundColor: kNavy,
                    minimumSize: const Size.fromHeight(52),
                  ),
                  onPressed: () => context.go('/pay'),
                  icon: const Icon(Icons.qr_code_scanner_rounded),
                  label: const Text('Pay a shop'),
                ),
                if (used > 0) ...[
                  const SizedBox(height: Gap.m),
                  Text(
                    '$used ${used == 1 ? 'perk' : 'perks'} used so far',
                    style: t.bodyMedium?.copyWith(
                      color: Colors.white.withValues(alpha: 0.9),
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: Gap.m),

          // Payment history entry.
          Card(
            margin: EdgeInsets.zero,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: BorderSide(color: cs.outlineVariant),
            ),
            clipBehavior: Clip.antiAlias,
            child: ListTile(
              contentPadding: const EdgeInsets.symmetric(horizontal: Gap.m, vertical: 4),
              leading: Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  color: cs.primary.withValues(alpha: 0.10),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Icon(Icons.receipt_long_outlined, color: cs.primary),
              ),
              title: Text('Payment history', style: t.titleMedium),
              subtitle: Text(
                'All your payments and what you spent',
                style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
              ),
              trailing: Icon(Icons.chevron_right, color: cs.onSurfaceVariant),
              onTap: () => context.push('/history'),
            ),
          ),
          const SizedBox(height: Gap.s),
          const SavingsCard(),
          const SizedBox(height: Gap.l),

          if (ready.isNotEmpty) ...[
            Row(
              children: [
                Text('Ready to use', style: t.titleMedium),
                const Spacer(),
                TextButton(
                  onPressed: () => context.go('/passes'),
                  child: const Text('All passes'),
                ),
              ],
            ),
            for (final p in ready.take(3)) PassTile(pass: p),
            const SizedBox(height: Gap.l),
          ],

          Text('How it works', style: t.titleMedium),
          const SizedBox(height: Gap.s),
          const _Step(
            n: 1,
            icon: Icons.qr_code_scanner_rounded,
            title: 'Pay at a shop',
            body: 'Pay with Paytm as usual.',
          ),
          const _Step(
            n: 2,
            icon: Icons.near_me_outlined,
            title: 'Pick your next stop',
            body:
                'Dessert or chai? Padosi suggests open shops a short walk away.',
          ),
          const _Step(
            n: 3,
            icon: Icons.redeem_rounded,
            title: 'Show your pass and pay',
            body: 'Get the free perk. No price cuts, just a little extra.',
          ),
        ],
      ),
    );
  }
}

class _Step extends StatelessWidget {
  const _Step({
    required this.n,
    required this.icon,
    required this.title,
    required this.body,
  });
  final int n;
  final IconData icon;
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: Gap.s),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(
              color: cs.primary.withValues(alpha: 0.10),
              borderRadius: BorderRadius.circular(14),
            ),
            child: Icon(icon, color: cs.primary),
          ),
          const SizedBox(width: Gap.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('$n. $title', style: t.titleSmall),
                Text(
                  body,
                  style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
