import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:padosi_app/shared/widgets/floating_nav_bar.dart';
import 'package:padosi_app/state/providers.dart';

/// The three main tabs. Each keeps its own state (StatefulShellRoute).
class HomeShell extends ConsumerWidget {
  const HomeShell({super.key, required this.shell});
  final StatefulNavigationShell shell;

  static const items = [
    NavItem(
      icon: Icons.home_outlined,
      activeIcon: Icons.home_rounded,
      label: 'Home',
    ),
    NavItem(
      icon: Icons.qr_code_scanner_rounded,
      activeIcon: Icons.qr_code_scanner_rounded,
      label: 'Pay',
    ),
    NavItem(
      icon: Icons.confirmation_number_outlined,
      activeIcon: Icons.confirmation_number_rounded,
      label: 'Passes',
    ),
  ];

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final live = ref.watch(settingsProvider.select((s) => s.useLive));
    final payActive = ref.watch(payFlowActiveProvider);
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            if (!live)
              Material(
                color: cs.surfaceContainerLow,
                child: InkWell(
                  onTap: () => context.push('/account'),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 16,
                      vertical: 6,
                    ),
                    child: Row(
                      children: [
                        Icon(
                          Icons.cloud_off_outlined,
                          size: 16,
                          color: cs.onSurfaceVariant,
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'Sample data. Backend not connected.',
                            style: TextStyle(
                              color: cs.onSurfaceVariant,
                              fontSize: 13,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            Expanded(child: shell),
          ],
        ),
      ),
      // Hidden during a payment on the Pay tab (amount, pass, redeem), like Paytm.
      bottomNavigationBar: shell.currentIndex == 1 && payActive
          ? null
          : FloatingNavBar(
              items: items,
              currentIndex: shell.currentIndex,
              onTap: (i) =>
                  shell.goBranch(i, initialLocation: i == shell.currentIndex),
            ),
    );
  }
}
