import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/account/settings_sheet.dart';
import 'package:padosi_app/features/auth/session.dart';
import 'package:padosi_app/features/voice/wake_word.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';
import 'package:padosi_app/state/providers.dart';

class AccountScreen extends ConsumerStatefulWidget {
  const AccountScreen({super.key});

  @override
  ConsumerState<AccountScreen> createState() => _AccountScreenState();
}

class _AccountScreenState extends ConsumerState<AccountScreen> {
  bool _notifyExpiry = true;
  bool _notifyPerks = true;

  @override
  void initState() {
    super.initState();
    WakeWord.instance.loadSetting();
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider).value;
    final settings = ref.watch(settingsProvider);
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;

    Widget section(String title, List<Widget> children, {String? sub}) =>
        Padding(
          padding: const EdgeInsets.only(bottom: Gap.m),
          child: ShadCard(
            padding: const EdgeInsets.fromLTRB(Gap.m, Gap.m, Gap.m, Gap.s),
            title: Text(title, style: t.titleMedium),
            description: sub == null ? null : Text(sub),
            child: Padding(
              padding: const EdgeInsets.only(top: Gap.s),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: children,
              ),
            ),
          ),
        );

    Widget toggle(String label, String sub, bool v, ValueChanged<bool> on) =>
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      label,
                      style: t.bodyLarge?.copyWith(fontWeight: FontWeight.w600),
                    ),
                    Text(
                      sub,
                      style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                    ),
                  ],
                ),
              ),
              ShadSwitch(value: v, onChanged: on),
            ],
          ),
        );

    Widget row(
      IconData icon,
      String label, {
      String? value,
      VoidCallback? onTap,
      Color? color,
    }) => InkWell(
      borderRadius: BorderRadius.circular(10),
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Row(
          children: [
            Icon(icon, size: 22, color: color ?? cs.onSurfaceVariant),
            const SizedBox(width: Gap.m),
            Expanded(
              child: Text(
                label,
                style: t.bodyLarge?.copyWith(
                  color: color,
                  fontWeight: FontWeight.w500,
                ),
              ),
            ),
            if (value != null)
              Text(
                value,
                style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
              ),
            if (onTap != null)
              Icon(Icons.chevron_right, color: cs.onSurfaceVariant),
          ],
        ),
      ),
    );

    return Scaffold(
      appBar: AppBar(title: const Text('Account')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(Gap.m, Gap.s, Gap.m, Gap.xxl),
        children: [
          // Profile.
          Row(
            children: [
              CircleAvatar(
                radius: 32,
                backgroundColor: cs.secondaryContainer,
                child: Text(
                  session?.initials ?? 'P',
                  style: t.titleLarge?.copyWith(color: cs.primary),
                ),
              ),
              const SizedBox(width: Gap.m),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(session?.name ?? 'Guest', style: t.titleLarge),
                    Text(
                      session == null ? '' : '+91 ${session.phone}',
                      style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                    ),
                    const SizedBox(height: 6),
                    const ShadBadge(child: Text('Customer')),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: Gap.l),

          section('Appearance', [
            SegmentedButton<ThemeMode>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(
                  value: ThemeMode.light,
                  icon: Icon(Icons.light_mode_outlined),
                  label: Text('Light'),
                ),
                ButtonSegment(
                  value: ThemeMode.dark,
                  icon: Icon(Icons.dark_mode_outlined),
                  label: Text('Dark'),
                ),
                ButtonSegment(
                  value: ThemeMode.system,
                  icon: Icon(Icons.brightness_auto_outlined),
                  label: Text('Auto'),
                ),
              ],
              selected: {settings.themeMode},
              onSelectionChanged: (v) =>
                  ref.read(settingsProvider.notifier).setThemeMode(v.first),
            ),
            const SizedBox(height: Gap.s),
          ]),
          section('Voice', [
            ValueListenableBuilder<bool>(
              valueListenable: WakeWord.instance.enabled,
              builder: (context, on, _) => toggle(
                'Wake word "Paytm"',
                'Say Paytm to ask Padosi hands-free. Listens only while the '
                    'app is open; nothing leaves the phone until you say it.',
                on,
                WakeWord.instance.setEnabled,
              ),
            ),
          ]),
          section('Notifications', [
            toggle(
              'Pass reminders',
              'A nudge 15 minutes before a pass expires',
              _notifyExpiry,
              (v) => setState(() => _notifyExpiry = v),
            ),
            toggle(
              'Perks nearby',
              'When a shop near you adds a new perk',
              _notifyPerks,
              (v) => setState(() => _notifyPerks = v),
            ),
          ]),
          section('Data', [
            row(
              Icons.receipt_long_outlined,
              'My passes',
              onTap: () => context.go('/passes'),
            ),
            row(
              Icons.cloud_outlined,
              'Connection and data',
              value: settings.useLive ? 'Live' : 'Sample',
              onTap: () => showSettingsSheet(context),
            ),
          ]),
          section('About', [
            Row(
              children: [
                const PadosiLogo(size: 32),
                const SizedBox(width: Gap.s),
                Expanded(
                  child: Text(
                    'Padosi · hackathon demo build',
                    style: t.bodyMedium,
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.s),
            Text(
              'Map data © OpenStreetMap contributors (ODbL). Payments, customers and passes in this demo are simulated.',
              style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
            ),
            const SizedBox(height: Gap.s),
          ]),
          ShadButton.destructive(
            width: double.infinity,
            height: 52,
            leading: const Icon(Icons.logout, size: 18),
            onPressed: () async {
              await ref.read(sessionProvider.notifier).signOut();
              if (context.mounted) context.go('/login');
            },
            child: const Text('Log out'),
          ),
        ],
      ),
    );
  }
}
