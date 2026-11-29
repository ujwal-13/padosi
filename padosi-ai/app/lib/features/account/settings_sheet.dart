import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/state/providers.dart';
import 'package:padosi_app/shared/widgets/thinking_orb.dart';

Future<void> showSettingsSheet(BuildContext context) =>
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _SettingsSheet(),
    );

class _SettingsSheet extends ConsumerStatefulWidget {
  const _SettingsSheet();

  @override
  ConsumerState<_SettingsSheet> createState() => _SettingsSheetState();
}

class _SettingsSheetState extends ConsumerState<_SettingsSheet> {
  late final _url = TextEditingController(
    text: ref.read(settingsProvider).baseUrl,
  );
  bool _checking = false;
  bool? _ok;

  @override
  void dispose() {
    _url.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    final n = ref.read(settingsProvider.notifier)..setBaseUrl(_url.text);
    setState(() {
      _checking = true;
      _ok = null;
    });
    final ok = await n.probe();
    if (!mounted) return;
    setState(() {
      _checking = false;
      _ok = ok;
    });
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(settingsProvider);
    final n = ref.read(settingsProvider.notifier);
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Padding(
      padding: EdgeInsets.fromLTRB(
        Gap.l,
        0,
        Gap.l,
        Gap.l + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Settings', style: t.headlineSmall),
            const SizedBox(height: Gap.l),
            Text('Data', style: t.titleMedium),
            const SizedBox(height: Gap.s),
            SegmentedButton<DataMode>(
              segments: [
                for (final m in DataMode.values)
                  ButtonSegment(value: m, label: Text(m.label)),
              ],
              selected: {s.mode},
              onSelectionChanged: (v) {
                n.setMode(v.first);
                if (v.first != DataMode.mock) _check();
              },
            ),
            const SizedBox(height: Gap.s),
            Text(
              s.mode.help,
              style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
            ),
            const SizedBox(height: Gap.m),
            TextField(
              controller: _url,
              keyboardType: TextInputType.url,
              decoration: const InputDecoration(
                labelText: 'Backend address',
                border: OutlineInputBorder(),
              ),
              onSubmitted: (_) => _check(),
            ),
            const SizedBox(height: Gap.s),
            Row(
              children: [
                if (_checking)
                  const ThinkingOrb(size: 32)
                else
                  Icon(
                    (_ok ?? s.liveReachable)
                        ? Icons.check_circle
                        : Icons.cloud_off,
                    color: (_ok ?? s.liveReachable)
                        ? cs.ok
                        : cs.onSurfaceVariant,
                  ),
                const SizedBox(width: Gap.s),
                Expanded(
                  child: Text(
                    _checking
                        ? 'Checking the backend…'
                        : s.useLive
                        ? 'Using the live backend'
                        : ((_ok ?? s.liveReachable)
                              ? 'Backend reachable'
                              : 'Using sample data'),
                    style: t.bodyLarge,
                  ),
                ),
                TextButton(
                  onPressed: _checking ? null : _check,
                  child: const Text('Check'),
                ),
              ],
            ),
            const SizedBox(height: Gap.s),
            Text(
              'Default http://localhost:3000 (on Android run: adb reverse tcp:3000 tcp:3000)',
              style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
            ),
            const Divider(height: Gap.xl),
            Text('Appearance', style: t.titleMedium),
            const SizedBox(height: Gap.s),
            SegmentedButton<ThemeMode>(
              segments: const [
                ButtonSegment(value: ThemeMode.system, label: Text('Auto')),
                ButtonSegment(value: ThemeMode.light, label: Text('Light')),
                ButtonSegment(value: ThemeMode.dark, label: Text('Dark')),
              ],
              selected: {s.themeMode},
              onSelectionChanged: (v) => n.setThemeMode(v.first),
            ),
          ],
        ),
      ),
    );
  }
}
