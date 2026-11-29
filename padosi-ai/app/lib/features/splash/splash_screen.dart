import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:padosi_app/app/deep_link.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/auth/session.dart';
import 'package:padosi_app/shared/widgets/padosi_loader.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';
import 'package:padosi_app/state/providers.dart';

/// Splash: logo, then the branded loader while we check the backend and the saved session.
class SplashScreen extends ConsumerStatefulWidget {
  const SplashScreen({super.key});

  @override
  ConsumerState<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends ConsumerState<SplashScreen> {
  String _label = 'Connecting to Padosi…';

  @override
  void initState() {
    super.initState();
    _run();
  }

  Future<void> _run() async {
    final started = DateTime.now();
    final ok = await ref.read(settingsProvider.notifier).probe();
    if (!mounted) return;
    setState(
      () => _label = ok
          ? 'Loading your neighbourhood…'
          : 'Offline. Using sample data…',
    );
    final session = await ref.read(sessionProvider.future);
    const minShow = Duration(milliseconds: 1800);
    final spent = DateTime.now().difference(started);
    if (spent < minShow) await Future<void>.delayed(minShow - spent);
    if (!mounted) return;
    appReady = true;
    context.go(session == null ? '/login' : (pendingPayMerchant.value != null ? '/pay' : '/home'));
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final reduce = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(Gap.l),
          child: SizedBox(
            width: double.infinity,
            child: Column(
              children: [
                const Spacer(flex: 3),
                TweenAnimationBuilder<double>(
                  tween: Tween(begin: reduce ? 1 : 0.7, end: 1),
                  duration: const Duration(milliseconds: 700),
                  curve: Curves.easeOutBack,
                  builder: (_, v, child) => Opacity(
                    opacity: v.clamp(0, 1),
                    child: Transform.scale(scale: v, child: child),
                  ),
                  child: const PadosiLogo(size: 96),
                ),
                const SizedBox(height: Gap.l),
                Text('Padosi', style: t.displaySmall),
                const SizedBox(height: Gap.xs),
                Text(
                  'Your next stop, next door',
                  style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
                ),
                const Spacer(flex: 2),
                PadosiLoader(size: 64, label: _label),
                const SizedBox(height: Gap.xl),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
