import 'dart:async';

import 'package:flutter/material.dart' show ThemeMode;
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:padosi_app/data/api.dart';
import 'package:padosi_app/data/mock_api.dart';
import 'package:padosi_app/data/models.dart';

enum DataMode {
  auto('Auto', 'Live backend when reachable, sample data otherwise'),
  live('Live', 'Always use the backend'),
  mock('Sample data', 'Works offline, no backend needed');

  const DataMode(this.label, this.help);
  final String label;
  final String help;
}

const _forceMock = bool.fromEnvironment('PADOSI_MOCK');

class AppSettings {
  const AppSettings({
    this.mode = _forceMock ? DataMode.mock : DataMode.auto,
    String? baseUrl,
    this.liveReachable = false,
    this.probed = false,
    this.themeMode = ThemeMode.light,
  }) : baseUrl = baseUrl ?? '';

  final DataMode mode;
  final String baseUrl;
  final bool liveReachable;
  final bool probed;
  final ThemeMode themeMode;

  bool get useLive =>
      mode == DataMode.live || (mode == DataMode.auto && liveReachable);

  AppSettings copyWith({
    DataMode? mode,
    String? baseUrl,
    bool? liveReachable,
    bool? probed,
    ThemeMode? themeMode,
  }) => AppSettings(
    mode: mode ?? this.mode,
    baseUrl: baseUrl ?? this.baseUrl,
    liveReachable: liveReachable ?? this.liveReachable,
    probed: probed ?? this.probed,
    themeMode: themeMode ?? this.themeMode,
  );
}

class SettingsNotifier extends Notifier<AppSettings> {
  Timer? _reprobe;

  @override
  AppSettings build() {
    ref.onDispose(() => _reprobe?.cancel());
    return AppSettings(baseUrl: defaultBaseUrl());
  }

  /// Checks /health on the configured base URL. Used by the first-load screen.
  /// If the backend is not reachable (e.g. busy right after /demo/reset), keep
  /// re-checking every 10 s in Auto mode so the app switches to live data by itself.
  Future<bool> probe() async {
    if (state.mode == DataMode.mock) {
      state = state.copyWith(probed: true);
      return false;
    }
    // USB (`adb reverse`) first, then the laptop's Wi-Fi address if built in,
    // so the demo keeps working when the cable drops.
    final candidates = <String>{
      state.baseUrl,
      ..._fallbackApis,
    }.where((u) => u.isNotEmpty);
    String? working;
    for (final url in candidates) {
      if (await LiveApi(baseUrl: url, customerId: _demoCustomer).health()) {
        working = url;
        break;
      }
    }
    final ok = working != null;
    state = state.copyWith(
      liveReachable: ok,
      probed: true,
      baseUrl: working ?? state.baseUrl,
    );
    if (ok) {
      _reprobe?.cancel();
      _reprobe = null;
    } else {
      _reprobe ??= Timer.periodic(const Duration(seconds: 10), (_) {
        if (state.mode == DataMode.auto && !state.liveReachable) probe();
      });
    }
    return ok;
  }

  void setMode(DataMode m) => state = state.copyWith(mode: m);
  void setBaseUrl(String u) =>
      state = state.copyWith(baseUrl: u.trim().replaceAll(RegExp(r'/+$'), ''));
  void setThemeMode(ThemeMode m) => state = state.copyWith(themeMode: m);
}

const _demoCustomer = 'C900001';

/// Extra backend addresses to try, e.g. the laptop's Wi-Fi IP:
/// `--dart-define=PADOSI_API_FALLBACK=http://10.2.30.102:3000` (comma-separated).
final _fallbackApis = const String.fromEnvironment('PADOSI_API_FALLBACK')
    .split(',')
    .map((s) => s.trim())
    .where((s) => s.isNotEmpty)
    .toList();

final settingsProvider = NotifierProvider<SettingsNotifier, AppSettings>(
  SettingsNotifier.new,
);

// Mock instances live for the whole app run, so demo state survives rebuilds.
final _mock = MockApi();
MockApi get demoMock => _mock;

final apiProvider = Provider<PadosiApi>((ref) {
  final s = ref.watch(settingsProvider);
  if (s.useLive) {
    return LiveApi(baseUrl: s.baseUrl, customerId: _demoCustomer);
  }
  return _mock;
});

// ---------------------------------------------------------------- customer

/// The customer's passes (newest first): active ones to use, used/expired as history.
final myPassesProvider = FutureProvider<List<PadosiPass>>(
  (ref) => ref.watch(apiProvider).myPasses(),
);

/// A pass the customer tapped in My passes; the Pay tab opens it (QR + redeem).
class OpenPassNotifier extends Notifier<PadosiPass?> {
  @override
  PadosiPass? build() => null;
  void open(PadosiPass p) => state = p;
  void clear() => state = null;
}

final openPassProvider = NotifierProvider<OpenPassNotifier, PadosiPass?>(
  OpenPassNotifier.new,
);

/// True while a payment is in progress (amount → pass → redeem). The home
/// shell hides the bottom bar then, like the Paytm pay screens.
class PayFlowActiveNotifier extends Notifier<bool> {
  @override
  bool build() => false;
  void set(bool v) {
    if (state != v) state = v;
  }
}

final payFlowActiveProvider = NotifierProvider<PayFlowActiveNotifier, bool>(
  PayFlowActiveNotifier.new,
);
