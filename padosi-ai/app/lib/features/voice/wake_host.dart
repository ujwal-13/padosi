// Listens for "Paytm" / "Hey Paytm" while the app is open (on-device Vosk, see voice/WAKEWORD.md) and opens the
// voice agent hands-free. The question said right after the wake word is recorded on the phone and handed to the
// voice screen; the agent answers it as the call's first line. Nothing leaves the phone before the wake word fires.
import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import 'package:padosi_app/features/voice/voice_screen.dart';
import 'package:padosi_app/features/voice/wake_word.dart';

class WakeWordHost extends StatefulWidget {
  const WakeWordHost({super.key, required this.child});
  final Widget child;

  @override
  State<WakeWordHost> createState() => _WakeWordHostState();
}

class _WakeWordHostState extends State<WakeWordHost> with WidgetsBindingObserver {
  final _ww = WakeWord.instance;
  StreamSubscription<WakeEvent>? _sub;
  Completer<Uint8List?>? _utterance;
  bool _inCall = false;
  bool _resumed = true;

  @override
  void initState() {
    super.initState();
    if (!_ww.supported) return;
    WidgetsBinding.instance.addObserver(this);
    _ww.enabled.addListener(_sync);
    _sub = _ww.events.listen(_onEvent, onError: (_) {});
    _ww.loadSetting().then((_) => _sync());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _resumed = state == AppLifecycleState.resumed;
    _sync();
  }

  /// Listen only when: enabled, app in the foreground, and no voice call open (the call needs the mic).
  Future<void> _sync() async {
    if (!mounted) return;
    if (_ww.enabled.value && _resumed && !_inCall) {
      await _ww.start();
    } else {
      await _ww.stop();
    }
  }

  void _onEvent(WakeEvent e) {
    switch (e) {
      case WakeDetected():
        if (_inCall) return;
        _inCall = true;
        _utterance = Completer<Uint8List?>();
        final nav = Navigator.of(context, rootNavigator: true);
        openVoice(nav.context, wakeUtterance: _utterance!.future).whenComplete(() {
          _inCall = false;
          if (!(_utterance?.isCompleted ?? true)) _utterance!.complete(null);
          // give WebRTC a moment to release the mic, then listen again
          Future<void>.delayed(const Duration(milliseconds: 1200), _sync);
        });
      case WakeUtterance(:final wav):
        if (!(_utterance?.isCompleted ?? true)) _utterance!.complete(wav.isEmpty ? null : wav);
      case WakeStopped():
        if (!_inCall) Future<void>.delayed(const Duration(milliseconds: 1200), _sync);
      default:
        break;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _ww.enabled.removeListener(_sync);
    _sub?.cancel();
    _ww.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
