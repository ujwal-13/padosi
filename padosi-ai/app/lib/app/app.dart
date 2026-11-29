import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'package:padosi_app/app/router.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/state/providers.dart';

/// shadcn_ui + Material together: ShadApp provides the Shad theme, and the
/// MaterialApp inside it uses our Material theme with the same palette.
class PadosiApp extends ConsumerWidget {
  const PadosiApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mode = ref.watch(settingsProvider.select((s) => s.themeMode));
    return ShadApp.custom(
      themeMode: mode,
      theme: buildShadTheme(Brightness.light),
      darkTheme: buildShadTheme(Brightness.dark),
      appBuilder: (context) => MaterialApp.router(
        title: 'Padosi',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(Brightness.light),
        darkTheme: buildTheme(Brightness.dark),
        themeMode: mode,
        routerConfig: appRouter,
        localizationsDelegates: const [
          GlobalShadLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
        ],
        supportedLocales: const [
          Locale('en', 'IN'),
          Locale('en'),
          Locale('hi'),
        ],
        builder: (context, child) => ShadAppBuilder(child: child!),
      ),
    );
  }
}
