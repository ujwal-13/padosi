import 'package:flutter/material.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

/// Paytm palette: one accent (Paytm sky blue), navy for headings, white surfaces.
const kAccent = Color(0xFF00B9F1);
const kNavy = Color(0xFF002E6E);

/// Spacing scale. Generous on purpose: this is used one-handed between orders.
class Gap {
  static const xs = 4.0;
  static const s = 8.0;
  static const m = 16.0;
  static const l = 24.0;
  static const xl = 32.0;
  static const xxl = 48.0;
}

ThemeData buildTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final scheme =
      ColorScheme.fromSeed(seedColor: kAccent, brightness: brightness).copyWith(
        primary: dark ? const Color(0xFF33C7F4) : kAccent,
        onPrimary: dark ? const Color(0xFF00213F) : Colors.white,
        secondaryContainer: dark
            ? const Color(0xFF0E2A44)
            : const Color(0xFFE6F8FE),
        onSecondaryContainer: dark ? const Color(0xFFBFEFFF) : kNavy,
        surface: dark ? const Color(0xFF0B1320) : Colors.white,
        surfaceContainerLowest: dark ? const Color(0xFF101A2A) : Colors.white,
        surfaceContainerLow: dark
            ? const Color(0xFF14203A)
            : const Color(0xFFF5F7FA),
        surfaceContainer: dark
            ? const Color(0xFF1A2740)
            : const Color(0xFFEEF2F6),
        onSurface: dark ? const Color(0xFFEAF0F7) : const Color(0xFF1D252D),
        onSurfaceVariant: dark
            ? const Color(0xFF9AA8BA)
            : const Color(0xFF5F6B7A),
        outlineVariant: dark
            ? const Color(0xFF223252)
            : const Color(0xFFE6EAF0),
      );

  final base = ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    brightness: brightness,
    scaffoldBackgroundColor: scheme.surface,
    visualDensity: VisualDensity.standard,
    materialTapTargetSize: MaterialTapTargetSize.padded,
  );

  final t = base.textTheme;
  final heading = dark ? const Color(0xFFEAF0F7) : kNavy;
  final text = t.copyWith(
    displaySmall: t.displaySmall?.copyWith(
      color: heading,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.5,
    ),
    headlineMedium: t.headlineMedium?.copyWith(
      color: heading,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.3,
    ),
    headlineSmall: t.headlineSmall?.copyWith(
      color: heading,
      fontWeight: FontWeight.w700,
    ),
    titleLarge: t.titleLarge?.copyWith(
      color: heading,
      fontWeight: FontWeight.w700,
    ),
    titleMedium: t.titleMedium?.copyWith(
      fontWeight: FontWeight.w600,
      fontSize: 17,
    ),
    bodyLarge: t.bodyLarge?.copyWith(fontSize: 17, height: 1.4),
    bodyMedium: t.bodyMedium?.copyWith(fontSize: 15, height: 1.4),
    labelLarge: t.labelLarge?.copyWith(
      fontSize: 16,
      fontWeight: FontWeight.w600,
    ),
  );

  return base.copyWith(
    textTheme: text,
    appBarTheme: AppBarTheme(
      backgroundColor: scheme.surface,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: text.titleLarge?.copyWith(color: scheme.onSurface),
    ),
    cardTheme: CardThemeData(
      elevation: 0,
      margin: EdgeInsets.zero,
      color: scheme.surfaceContainerLowest,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(color: scheme.outlineVariant),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(64, 56),
        elevation: 0,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: text.labelLarge,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(64, 56),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        side: BorderSide(color: scheme.primary.withValues(alpha: 0.5)),
        foregroundColor: scheme.primary,
        textStyle: text.labelLarge,
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        minimumSize: const Size(48, 48),
        textStyle: text.labelLarge,
      ),
    ),
    chipTheme: base.chipTheme.copyWith(
      labelStyle: text.labelLarge,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: ButtonStyle(
        minimumSize: const WidgetStatePropertyAll(Size(48, 48)),
        textStyle: WidgetStatePropertyAll(text.labelLarge),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      height: 72,
      backgroundColor: scheme.surfaceContainerLowest,
      indicatorColor: scheme.secondaryContainer,
      labelTextStyle: WidgetStatePropertyAll(
        text.labelMedium?.copyWith(fontWeight: FontWeight.w600),
      ),
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: scheme.surface,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
      ),
    ),
    dividerTheme: DividerThemeData(color: scheme.outlineVariant, space: 1),
    switchTheme: base.switchTheme,
  );
}

/// Small helpers for semantic, low-saturation status tints derived from the scheme.
extension StatusColors on ColorScheme {
  Color get ok => brightness == Brightness.dark
      ? const Color(0xFF6FD3A0)
      : const Color(0xFF137A4B);
  Color get warn => brightness == Brightness.dark
      ? const Color(0xFFF2C46B)
      : const Color(0xFF8A5A00);
  Color get muted => onSurfaceVariant;
}

/// shadcn_ui theme in the same Paytm palette, so Shad widgets and Material widgets match.
ShadThemeData buildShadTheme(Brightness b) {
  final dark = b == Brightness.dark;
  final cs = dark
      ? const ShadBlueColorScheme.dark(
          background: Color(0xFF0B1320),
          foreground: Color(0xFFEAF0F7),
          card: Color(0xFF101A2A),
          cardForeground: Color(0xFFEAF0F7),
          popover: Color(0xFF101A2A),
          popoverForeground: Color(0xFFEAF0F7),
          primary: Color(0xFF33C7F4),
          primaryForeground: Color(0xFF00213F),
          secondary: Color(0xFF14203A),
          secondaryForeground: Color(0xFFEAF0F7),
          muted: Color(0xFF14203A),
          mutedForeground: Color(0xFF9AA8BA),
          accent: Color(0xFF1A2740),
          accentForeground: Color(0xFFEAF0F7),
          border: Color(0xFF223252),
          input: Color(0xFF223252),
          ring: Color(0xFF33C7F4),
        )
      : const ShadBlueColorScheme.light(
          primary: kAccent,
          primaryForeground: Colors.white,
          foreground: Color(0xFF1D252D),
          cardForeground: Color(0xFF1D252D),
          secondary: Color(0xFFE6F8FE),
          secondaryForeground: kNavy,
          muted: Color(0xFFF5F7FA),
          mutedForeground: Color(0xFF5F6B7A),
          accent: Color(0xFFEEF2F6),
          accentForeground: kNavy,
          border: Color(0xFFE6EAF0),
          input: Color(0xFFDDE3EA),
          ring: kAccent,
        );
  return ShadThemeData(
    brightness: b,
    colorScheme: cs,
    radius: const BorderRadius.all(Radius.circular(12)),
  );
}
