import 'dart:async';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Events from the on-device "Paytm" wake word listener (Android only).
sealed class WakeEvent {
  const WakeEvent();
}

/// Mic is open and the keyword spotter is listening.
class WakeReady extends WakeEvent {
  const WakeReady();
}

/// "Paytm" / "Hey Paytm" was heard. The question is now being captured.
class WakeDetected extends WakeEvent {
  const WakeDetected();
}

/// Mic level 0..1, ~every 50 ms while the question is being captured.
class WakeLevel extends WakeEvent {
  const WakeLevel(this.value);
  final double value;
}

/// Capture finished and the mic is released. [wav] is a 16 kHz mono PCM16
/// WAV from the wake word onward, or empty if nothing followed the keyword.
/// The listener is stopped after this; call [WakeWord.start] again to re-arm.
class WakeUtterance extends WakeEvent {
  const WakeUtterance(this.wav);
  final Uint8List wav;
  bool get isEmpty => wav.isEmpty;
}

/// Listener stopped without capturing anything (stop() or app paused).
class WakeStopped extends WakeEvent {
  const WakeStopped();
}

class WakeError extends WakeEvent {
  const WakeError(this.message);
  final String message;
}

/// On-device wake word ("Paytm" / "Hey Paytm") backed by Vosk in
/// android/app/src/main/kotlin/.../WakeWordPlugin.kt. Foreground only; no
/// audio leaves the phone.
class WakeWord {
  WakeWord._();
  static final WakeWord instance = WakeWord._();

  static const _methods = MethodChannel('padosi/wakeword');
  static const _events = EventChannel('padosi/wakeword/events');
  static const _prefKey = 'wake_word_enabled';

  /// User setting, default true. Call [loadSetting] once at startup.
  final ValueNotifier<bool> enabled = ValueNotifier<bool>(true);

  bool get supported => !kIsWeb && Platform.isAndroid;

  late final Stream<WakeEvent> events = _events
      .receiveBroadcastStream()
      .map(_parse)
      .where((e) => e != null)
      .cast<WakeEvent>()
      .asBroadcastStream();

  Future<bool> loadSetting() async {
    final p = await SharedPreferences.getInstance();
    enabled.value = p.getBool(_prefKey) ?? true;
    return enabled.value;
  }

  Future<void> setEnabled(bool v) async {
    enabled.value = v;
    final p = await SharedPreferences.getInstance();
    await p.setBool(_prefKey, v);
    if (!v) await stop();
  }

  /// Starts listening (asks for mic permission if needed). Returns false if
  /// unsupported or permission was denied. Does not check [enabled].
  Future<bool> start() async {
    if (!supported) return false;
    try {
      return await _methods.invokeMethod<bool>('start') ?? false;
    } on PlatformException {
      return false;
    }
  }

  /// Stops listening and releases the mic before returning.
  Future<void> stop() async {
    if (!supported) return;
    try {
      await _methods.invokeMethod<void>('stop');
    } on PlatformException {
      // ignore
    }
  }

  Future<bool> isRunning() async {
    if (!supported) return false;
    try {
      return await _methods.invokeMethod<bool>('isRunning') ?? false;
    } on PlatformException {
      return false;
    }
  }

  Future<bool> requestPermission() async {
    if (!supported) return false;
    try {
      return await _methods.invokeMethod<bool>('requestPermission') ?? false;
    } on PlatformException {
      return false;
    }
  }

  static WakeEvent? _parse(dynamic raw) {
    if (raw is! Map) return null;
    switch (raw['type']) {
      case 'ready':
        return const WakeReady();
      case 'wake':
        return const WakeDetected();
      case 'level':
        return WakeLevel((raw['v'] as num?)?.toDouble() ?? 0);
      case 'utterance':
        final w = raw['wav'];
        return WakeUtterance(w is Uint8List ? w : Uint8List(0));
      case 'stopped':
        return const WakeStopped();
      case 'error':
        return WakeError('${raw['message']}');
    }
    return null;
  }
}
