// Customer voice agent: ask about your (simulated) Paytm payments in any Indian language.
// Layout follows libraries.dev/voice (mobile): dark screen, centred live transcript, glow rising from the bottom,
// a language pill, mic and close buttons.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:padosi_app/features/voice/voice_client.dart';
import 'package:padosi_app/features/voice/voice_glow.dart';
import 'package:padosi_app/state/providers.dart';

const _bg = Color(0xFF111214);
const _pillBg = Color(0x14FFFFFF);

Future<void> openVoice(BuildContext context, {Future<Uint8List?>? wakeUtterance}) =>
    Navigator.of(context, rootNavigator: true).push(
  PageRouteBuilder<void>(
    opaque: true,
    transitionDuration: const Duration(milliseconds: 320),
    pageBuilder: (_, _, _) => VoiceScreen(wakeUtterance: wakeUtterance),
    transitionsBuilder: (_, a, _, c) => FadeTransition(opacity: a, child: c),
  ),
);

class VoiceScreen extends ConsumerStatefulWidget {
  const VoiceScreen({super.key, this.forceDemo = false, this.wakeUtterance});
  final bool forceDemo;
  final Future<Uint8List?>? wakeUtterance;

  @override
  ConsumerState<VoiceScreen> createState() => _VoiceScreenState();
}

class _VoiceScreenState extends ConsumerState<VoiceScreen> {
  VoiceClient? _client;
  StreamSubscription<VoiceEvent>? _sub;
  VoicePhase _phase = VoicePhase.connecting;
  String _text = '';
  bool _isReply = false;
  Map<String, dynamic> _pii = {};
  bool _muted = false;
  bool _demoTray = false;
  String? _status;
  final _clock = Stopwatch()..start();
  double _fakeUntil = 0; // demo: simulated mic/TTS level until this clock time (s)
  Timer? _speakTimer;
  Timer? _idleTimer;
  static const _idleClose = Duration(seconds: 9);

  /// Hands-free: if nobody speaks for 9 s after the agent is done, hang up (the call's data is purged).
  void _armIdle() {
    _idleTimer?.cancel();
    if (_client?.demo ?? true) return;
    _idleTimer = Timer(_idleClose, () {
      if (mounted && (_phase == VoicePhase.listening || _phase == VoicePhase.idle)) _close();
    });
  }
  final _input = TextEditingController();

  @override
  void initState() {
    super.initState();
    SystemChrome.setSystemUIOverlayStyle(SystemUiOverlayStyle.light);
    WidgetsBinding.instance.addPostFrameCallback((_) => _start());
  }

  Future<void> _start() async {
    final s = ref.read(settingsProvider);
    final api = ref.read(apiProvider);
    final c = VoiceClient(agentUrl: voiceAgentUrl(s.baseUrl), customerId: api.customerId);
    _client = c;
    _sub = c.events.listen(_onEvent);
    try {
      // the agent can be briefly unreachable (restart, USB hiccup): retry before showing an error
      for (var attempt = 1; ; attempt++) {
        try {
          await c.start(forceDemo: widget.forceDemo, wakeUtterance: widget.wakeUtterance);
          break;
        } catch (e) {
          if (attempt >= 4 || !mounted) rethrow;
          if (mounted) setState(() => _status = 'Reconnecting…');
          await Future<void>.delayed(Duration(milliseconds: 800 * attempt));
        }
      }
      if (!mounted) return;
      setState(() {
        _phase = VoicePhase.idle;
        _status = c.demo ? 'Demo mode: type or pick a question' : null;
        _demoTray = c.demo;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _phase = VoicePhase.error;
        _status = "Can't reach the Padosi voice agent";
      });
    }
  }

  void _onEvent(VoiceEvent e) {
    if (!mounted) return;
    switch (e.type) {
      case 'connected':
        setState(() {
          _phase = VoicePhase.listening;
          _status = null;
        });
        _armIdle();
      case 'thinking':
        _idleTimer?.cancel();
        setState(() => _phase = VoicePhase.thinking);
      case 'user':
        setState(() {
          _text = '${e.data['text'] ?? ''}';
          _isReply = false;
          _pii = (e.data['pii'] as Map?)?.cast<String, dynamic>() ?? {};
          _phase = VoicePhase.thinking;
        });
      case 'reply':
        _showReply('${e.data['text'] ?? ''}');
      case 'demo_fallback':
        setState(() {
          _status = 'Audio unavailable, demo mode';
          _demoTray = true;
        });
      case 'error':
        setState(() => _status = '${e.data['message'] ?? 'Something went wrong'}');
      case 'end':
        if (_client?.demo == false) setState(() => _phase = VoicePhase.ended);
    }
  }

  void _showReply(String text) {
    final secs = (text.split(' ').length * 0.32).clamp(1.5, 9.0);
    setState(() {
      _text = text;
      _isReply = true;
      _phase = VoicePhase.speaking;
      if (_client?.demo ?? true) _fakeUntil = _clock.elapsedMilliseconds / 1000 + secs;
    });
    _speakTimer?.cancel();
    _speakTimer = Timer(Duration(milliseconds: (secs * 1000).round() + 400), () {
      if (mounted && _phase == VoicePhase.speaking) {
        setState(() => _phase = (_client?.demo ?? true) ? VoicePhase.idle : VoicePhase.listening);
        _armIdle();
      }
    });
  }

  /// Demo mode: show the question word by word with a simulated voice, then ask the same brain over HTTP.
  Future<void> _demoAsk(String q) async {
    final c = _client;
    if (c == null || q.trim().isEmpty) return;
    FocusScope.of(context).unfocus();
    _input.clear();
    final secs = (q.split(' ').length * 0.3).clamp(1.2, 4.0);
    setState(() {
      _demoTray = false;
      _pii = {};
      _isReply = false;
      _text = q;
      _phase = VoicePhase.listening;
      _fakeUntil = _clock.elapsedMilliseconds / 1000 + secs;
    });
    await Future<void>.delayed(Duration(milliseconds: (secs * 1000).round()));
    if (!mounted) return;
    setState(() => _phase = VoicePhase.thinking);
    try {
      final r = await c.ask(q);
      if (!mounted) return;
      // the agent's event stream sends the redacted question + reply too; set them here in case SSE lags
      setState(() {
        _pii = (r['pii'] as Map?)?.cast<String, dynamic>() ?? {};
      });
      _showReply('${r['text']}');
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _phase = VoicePhase.idle;
        _status = "Couldn't get an answer, try again";
      });
    }
  }

  double _level() {
    final c = _client;
    final t = _clock.elapsedMilliseconds / 1000;
    final demo = c?.demo ?? true;
    switch (_phase) {
      case VoicePhase.listening:
        if (demo) return t < _fakeUntil ? VoiceClient.fakeSpeech(t) : 0;
        if (c!.micLevel > 0.06 && (_idleTimer?.isActive ?? false)) _armIdle(); // still talking: keep the call open
        return c.micLevel;
      case VoicePhase.speaking:
        if (demo) return t < _fakeUntil ? VoiceClient.fakeSpeech(t * 0.8 + 3) * 0.8 : 0;
        return c!.agentLevel;
      default:
        return 0;
    }
  }

  Future<void> _close() async {
    _speakTimer?.cancel();
    _idleTimer?.cancel();
    await _sub?.cancel();
    unawaited(_client?.close());
    if (mounted) Navigator.of(context).pop();
  }

  @override
  void dispose() {
    _speakTimer?.cancel();
    _idleTimer?.cancel();
    _sub?.cancel();
    _client?.close();
    _input.dispose();
    super.dispose();
  }

  String get _prompt => switch (_phase) {
    VoicePhase.connecting => 'Connecting…',
    VoicePhase.error => _status ?? 'Something went wrong',
    VoicePhase.ended => 'Call ended',
    _ => 'Ask about your spending\nअपने खर्च के बारे में पूछिए',
  };

  @override
  Widget build(BuildContext context) {
    final showPrompt = _text.isEmpty || _phase == VoicePhase.connecting || _phase == VoicePhase.error;
    final piiNote = _piiNote();
    return Scaffold(
      backgroundColor: _bg,
      resizeToAvoidBottomInset: false,
      body: Stack(
        children: [
          Positioned.fill(
            child: VoiceGlow(
              level: _level,
              processing: _phase == VoicePhase.thinking,
              calm: _phase == VoicePhase.speaking,
              active: _phase != VoicePhase.connecting && _phase != VoicePhase.ended && _phase != VoicePhase.error,
            ),
          ),
          SafeArea(
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 14, 20, 0),
                  child: Row(
                    children: [
                      const Icon(Icons.lock_outline, size: 14, color: Color(0x99FFFFFF)),
                      const SizedBox(width: 6),
                      const Expanded(
                        child: Text(
                          'Simulated Paytm payments · nothing is stored',
                          style: TextStyle(color: Color(0x99FFFFFF), fontSize: 12.5),
                        ),
                      ),
                      if (_client?.demo ?? false)
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                          decoration: BoxDecoration(color: _pillBg, borderRadius: BorderRadius.circular(20)),
                          child: const Text('Demo', style: TextStyle(color: Color(0xCCFFFFFF), fontSize: 11.5)),
                        ),
                    ],
                  ),
                ),
                const Spacer(),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 36),
                  child: AnimatedSwitcher(
                    duration: const Duration(milliseconds: 320),
                    child: showPrompt
                        ? Text(
                            _prompt,
                            key: ValueKey('p$_prompt'),
                            textAlign: TextAlign.center,
                            style: const TextStyle(color: Color(0x99B2B2B2), fontSize: 21, height: 1.35),
                          )
                        : _Words(
                            key: ValueKey(_text),
                            text: _text,
                            color: _isReply ? const Color(0xFFFFFFFF) : const Color(0xE6E6E6E6),
                          ),
                  ),
                ),
                const SizedBox(height: 14),
                AnimatedOpacity(
                  opacity: piiNote == null ? 0 : 1,
                  duration: const Duration(milliseconds: 300),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                    decoration: BoxDecoration(color: _pillBg, borderRadius: BorderRadius.circular(20)),
                    child: Text(piiNote ?? ' ', style: const TextStyle(color: Color(0xCCFFFFFF), fontSize: 12.5)),
                  ),
                ),
                SizedBox(height: _demoTray ? 24 : 150),
                if (_demoTray) _tray(),
                Padding(
                  padding: const EdgeInsets.fromLTRB(32, 0, 32, 40),
                  child: Row(
                    children: [
                      _pill(),
                      const Spacer(),
                      _circle(
                        icon: _client?.demo ?? true
                            ? (_demoTray ? Icons.keyboard_arrow_down : Icons.mic_none)
                            : (_muted ? Icons.mic_off_outlined : Icons.mic_none),
                        label: 'Microphone',
                        onTap: () {
                          if (_client?.demo ?? true) {
                            setState(() => _demoTray = !_demoTray);
                          } else {
                            setState(() => _muted = !_muted);
                            _client?.setMuted(_muted);
                          }
                        },
                      ),
                      const SizedBox(width: 18),
                      _circle(icon: Icons.close, label: 'Close', onTap: _close),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  String? _piiNote() {
    if (_pii.isEmpty || _isReply) return null;
    final names = {
      'PHONE': 'phone number', 'UPI_ID': 'UPI ID', 'AADHAAR': 'Aadhaar', 'PAN': 'PAN', 'CARD': 'card number',
      'ACCOUNT': 'account number', 'NAME': 'name', 'EMAIL': 'email', 'ADDRESS': 'address', 'NUMBER': 'number', 'IFSC': 'IFSC',
    };
    final parts = _pii.keys.map((k) => names[k] ?? k.toLowerCase()).toList();
    return '🔒 Hidden before the AI saw it: ${parts.join(', ')}';
  }

  Widget _pill() => Container(
    height: 44,
    padding: const EdgeInsets.fromLTRB(20, 0, 14, 0),
    decoration: BoxDecoration(color: _pillBg, borderRadius: BorderRadius.circular(70)),
    child: const Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text('Padosi (auto)', style: TextStyle(color: Color(0xFFCACCD2), fontSize: 14, fontWeight: FontWeight.w500)),
        SizedBox(width: 4),
        RotatedBox(quarterTurns: 1, child: Icon(Icons.chevron_right, size: 16, color: Color(0x66FFFFFF))),
      ],
    ),
  );

  Widget _circle({required IconData icon, required String label, required VoidCallback onTap}) => Semantics(
    button: true,
    label: label,
    child: Material(
      color: _pillBg,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: SizedBox(width: 44, height: 44, child: Icon(icon, size: 20, color: const Color(0xFFEFEFEF))),
      ),
    ),
  );

  static const _samples = [
    'How much did I spend this week?',
    'मैंने इस हफ्ते कितना खर्च किया?',
    'Show my last three payments',
    'aaj maine kitna kharch kiya?',
    'இந்த வாரம் எவ்வளவு செலவு செய்தேன்?',
    'Where should I go next for dessert?',
  ];

  Widget _tray() => Padding(
    padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
    child: Column(
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          alignment: WrapAlignment.center,
          children: [
            for (final q in _samples)
              ActionChip(
                label: Text(q, style: const TextStyle(color: Color(0xFFE6E6E6), fontSize: 13)),
                backgroundColor: const Color(0x1AFFFFFF),
                side: BorderSide.none,
                shape: const StadiumBorder(),
                onPressed: _phase == VoicePhase.thinking ? null : () => _demoAsk(q),
              ),
          ],
        ),
        const SizedBox(height: 10),
        TextField(
          controller: _input,
          style: const TextStyle(color: Colors.white),
          textInputAction: TextInputAction.send,
          onSubmitted: _demoAsk,
          decoration: InputDecoration(
            hintText: 'Type a question in any language',
            hintStyle: const TextStyle(color: Color(0x80FFFFFF)),
            filled: true,
            fillColor: const Color(0x14FFFFFF),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(24), borderSide: BorderSide.none),
            contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
            suffixIcon: IconButton(
              icon: const Icon(Icons.arrow_upward, color: Colors.white),
              onPressed: () => _demoAsk(_input.text),
            ),
          ),
        ),
      ],
    ),
  );
}

/// Words fade in one after another (0.55 s each, 90 ms stagger), like the reference transcript.
class _Words extends StatefulWidget {
  const _Words({super.key, required this.text, required this.color});
  final String text;
  final Color color;

  @override
  State<_Words> createState() => _WordsState();
}

class _WordsState extends State<_Words> with SingleTickerProviderStateMixin {
  late final List<String> _words = widget.text.split(RegExp(r'\s+')).where((w) => w.isNotEmpty).toList();
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: Duration(milliseconds: 550 + 90 * _words.length),
  )..forward();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final total = _c.duration!.inMilliseconds.toDouble();
    return AnimatedBuilder(
      animation: _c,
      builder: (_, _) => Text.rich(
        TextSpan(
          children: [
            for (var i = 0; i < _words.length; i++)
              TextSpan(
                text: '${_words[i]} ',
                style: TextStyle(
                  color: widget.color.withValues(
                    alpha: widget.color.a *
                        Curves.easeOutCubic.transform(
                          ((_c.value * total - 90 * i) / 550).clamp(0.0, 1.0),
                        ),
                  ),
                ),
              ),
          ],
        ),
        textAlign: TextAlign.center,
        style: const TextStyle(fontSize: 21, height: 1.35, fontWeight: FontWeight.w400),
      ),
    );
  }
}
