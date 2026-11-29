import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'package:padosi_app/features/history/payment_history_screen.dart';
import 'package:padosi_app/features/voice/wake_host.dart';
import 'package:padosi_app/app/deep_link.dart';
import 'package:padosi_app/features/account/account_screen.dart';
import 'package:padosi_app/features/auth/login_screen.dart';
import 'package:padosi_app/features/auth/register_screen.dart';
import 'package:padosi_app/features/home/home_screen.dart';
import 'package:padosi_app/features/home/home_shell.dart';
import 'package:padosi_app/features/pay/customer_flow.dart';
import 'package:padosi_app/features/passes/passes_screen.dart';
import 'package:padosi_app/features/splash/splash_screen.dart';

/// All routes in one place. Add a feature = add a route here.
final appRouter = GoRouter(
  initialLocation: '/',
  redirect: (_, state) {
    final m = payLinkMerchant(state.uri);
    if (m == null) return null;
    pendingPayMerchant.value = m;
    return appReady ? '/pay' : '/';
  },
  routes: [
    GoRoute(path: '/', builder: (_, _) => const SplashScreen()),
    GoRoute(
      path: '/login',
      pageBuilder: (_, s) => _fade(s, const LoginScreen()),
    ),
    GoRoute(
      path: '/register',
      pageBuilder: (_, s) => _fade(s, const RegisterScreen()),
    ),
    StatefulShellRoute.indexedStack(
      pageBuilder: (_, s, shell) => _fade(s, WakeWordHost(child: HomeShell(shell: shell))),
      branches: [
        StatefulShellBranch(
          routes: [
            GoRoute(path: '/home', builder: (_, _) => const HomeScreen()),
          ],
        ),
        StatefulShellBranch(
          routes: [
            GoRoute(path: '/pay', builder: (_, _) => const CustomerFlow()),
          ],
        ),
        StatefulShellBranch(
          routes: [
            GoRoute(path: '/passes', builder: (_, _) => const PassesScreen()),
          ],
        ),
      ],
    ),
    GoRoute(path: '/account', builder: (_, _) => const AccountScreen()),
    GoRoute(path: '/history', builder: (_, _) => const PaymentHistoryScreen()),
  ],
);

Page<void> _fade(GoRouterState s, Widget child) => CustomTransitionPage<void>(
  key: s.pageKey,
  child: child,
  transitionDuration: const Duration(milliseconds: 300),
  transitionsBuilder: (_, a, _, c) => FadeTransition(opacity: a, child: c),
);
