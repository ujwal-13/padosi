// Voice glow (after libraries.dev/voice): a soft multicolour glow along the bottom edge of the screen.
//  - listening: rises and brightens with the voice level, the colour lobes drift and bounce per "band"
//  - thinking:  the lobes gather into one bright beam that sweeps side to side
//  - speaking:  calmer glow that pulses with the agent's voice
//  - idle:      gentle breathing so the screen never looks dead
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';

/// Level source: called every frame, returns 0..1 (mic level while listening, TTS level while speaking).
typedef LevelGetter = double Function();

class VoiceGlow extends StatefulWidget {
  const VoiceGlow({
    super.key,
    required this.level,
    this.processing = false,
    this.active = true,
    this.calm = false,
  });

  final LevelGetter level;
  final bool processing;
  final bool active;

  /// true while the agent speaks: lower, steadier glow.
  final bool calm;

  @override
  State<VoiceGlow> createState() => _VoiceGlowState();
}

class _VoiceGlowState extends State<VoiceGlow> with SingleTickerProviderStateMixin {
  late final Ticker _ticker;
  final _engine = GlowEngine();
  Duration _last = Duration.zero;

  @override
  void initState() {
    super.initState();
    _ticker = createTicker(_tick)..start();
  }

  void _tick(Duration t) {
    final dt = _last == Duration.zero ? 1 / 60 : (t - _last).inMicroseconds / 1e6;
    _last = t;
    _engine.step(
      dt.clamp(0.0, 0.1),
      raw: widget.level(),
      processing: widget.processing,
      active: widget.active,
      calm: widget.calm,
      reduceMotion: MediaQuery.maybeDisableAnimationsOf(context) ?? false,
    );
    setState(() {});
  }

  @override
  void dispose() {
    _ticker.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => IgnorePointer(
    child: RepaintBoundary(child: CustomPaint(painter: _GlowPainter(_engine.frame()), size: Size.infinite)),
  );
}

// ---------------------------------------------------------------- engine

// Left to right, like the reference: green, cyan, blue, violet, magenta, pink, orange.
const _colors = [
  Color(0xFF2EE59D),
  Color(0xFF22C8F0),
  Color(0xFF3D6BFF),
  Color(0xFF8B5CFF),
  Color(0xFFD946EF),
  Color(0xFFFF4D8D),
  Color(0xFFFF9A3C),
];

double _follow(double prev, double target, double dt, double up, double down) {
  final tau = target > prev ? up : down;
  return prev + (target - prev) * (1 - math.exp(-dt / tau));
}

double _smooth(double x) {
  final t = x.clamp(0.0, 1.0);
  return t * t * (3 - 2 * t);
}

class GlowFrame {
  GlowFrame(this.presence, this.energy, this.morph, this.beamX, this.xs, this.hs, this.t);
  final double presence; // 0..1 fade in/out
  final double energy; // 0..1 overall height/brightness
  final double morph; // 0..1 how far gathered into the thinking beam
  final double beamX; // -1..1 beam position
  final List<double> xs; // lobe centres, 0..1 of width
  final List<double> hs; // lobe heights, multiplier
  final double t;
}

class GlowEngine {
  double _t = 0, _level = 0, _presence = 0, _morph = 0, _scan = 0;
  final _bands = List<double>.filled(_colors.length, 0);
  GlowFrame? _frame;

  void step(double dt, {required double raw, required bool processing, required bool active, bool calm = false, bool reduceMotion = false}) {
    _t += dt;
    // perceptual shaping: quiet speech still lifts the glow
    final r = (raw * 3.2).clamp(0.0, 1.0);
    final shaped = r < 0.02 ? 0.0 : math.pow(r, 0.6).toDouble();
    _level = _follow(_level, calm ? shaped * 0.6 : shaped, dt, 0.08, 0.35);
    _presence = _follow(_presence, active ? 1 : 0, dt, 0.35, 0.3);
    _morph = _follow(_morph, processing ? 1 : 0, dt, 0.35, 0.45);
    if (processing || _morph > 0.01) _scan += dt;
    if (!processing && _morph < 0.01) _scan = 0;

    final n = _colors.length;
    for (var i = 0; i < n; i++) {
      // each lobe gets its own wobbling share of the level (no FFT on the phone)
      final wob = 0.55 + 0.45 * math.sin(_t * (2.3 + i * 0.9) + i * 1.7);
      _bands[i] = _follow(_bands[i], _level * wob, dt, 0.06, 0.3);
    }

    final breathe = reduceMotion ? 0.5 : 0.5 + 0.5 * math.sin(2 * math.pi * _t / 4.2);
    final idle = 0.22 + 0.10 * breathe;
    final energy = math.max(idle + 0.78 * _level, _morph * 0.55);

    // thinking beam: eased ping-pong, ~1.1 s per pass
    final u = _scan / 1.1;
    final f = u - u.floor();
    final e = f < .5 ? 2 * f * f : 1 - math.pow(-2 * f + 2, 2) / 2;
    final beamX = (u.floor() % 2 == 0 ? 2 * e - 1 : 1 - 2 * e) * 0.62;

    final xs = <double>[];
    final hs = <double>[];
    for (var i = 0; i < n; i++) {
      final base = (i + 0.5) / n;
      final drift = reduceMotion ? 0.0 : 0.035 * math.sin(_t * 0.7 + i * 1.3);
      final spread = 0.5 + (base - 0.5) * 1.12 + drift;
      final beam = 0.5 + beamX * 0.5 + (base - 0.5) * 0.28; // gathered positions around the beam
      xs.add(spread + (beam - spread) * _smooth(_morph));
      hs.add(0.75 + 0.9 * _bands[i] + 0.25 * math.sin(_t * 1.1 + i));
    }
    _frame = GlowFrame(_smooth(_presence), energy, _smooth(_morph), beamX, xs, hs, _t);
  }

  GlowFrame frame() {
    if (_frame == null) step(1 / 60, raw: 0, processing: false, active: false);
    return _frame!;
  }
}

// ---------------------------------------------------------------- painter

class _GlowPainter extends CustomPainter {
  _GlowPainter(this.f);
  final GlowFrame f;

  @override
  void paint(Canvas canvas, Size size) {
    if (f.presence <= 0.002) return;
    final w = size.width, bottom = size.height;
    final full = Offset.zero & size;
    final baseH = size.height * (0.10 + 0.24 * f.energy); // how high the glow reaches
    final lobeW = w / _colors.length * (1.9 - 0.7 * f.morph);

    // 1. wide blurred bloom
    canvas.saveLayer(full, Paint()..imageFilter = ui.ImageFilter.blur(sigmaX: 38, sigmaY: 38, tileMode: TileMode.decal));
    _lobes(canvas, w, bottom, baseH * 1.25, lobeW * 1.2, 0.85 * f.presence);
    canvas.restore();

    // 2. tighter, brighter core near the edge
    canvas.saveLayer(full, Paint()..imageFilter = ui.ImageFilter.blur(sigmaX: 14, sigmaY: 14, tileMode: TileMode.decal));
    _lobes(canvas, w, bottom, baseH * 0.6, lobeW * 0.8, (0.55 + 0.35 * f.energy) * f.presence);
    canvas.restore();

    // 3. thin white light on the very edge (the "lip" of the glow), brighter with the voice / beam
    final lipA = ((0.25 + 0.6 * f.energy) * f.presence).clamp(0.0, 1.0);
    final cx = w * (0.5 + f.beamX * 0.5 * f.morph);
    final lipW = w * (0.95 - 0.55 * f.morph);
    final lip = Rect.fromCenter(center: Offset(cx, bottom), width: lipW, height: 10 + 26 * f.energy);
    canvas.drawOval(
      lip,
      Paint()
        ..shader = RadialGradient(colors: [Colors.white.withValues(alpha: lipA), Colors.white.withValues(alpha: 0)])
            .createShader(lip)
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 6),
    );
  }

  void _lobes(Canvas canvas, double w, double bottom, double h, double lw, double alpha) {
    for (var i = 0; i < _colors.length; i++) {
      final c = Offset(f.xs[i] * w, bottom);
      final rx = lw / 2, ry = h * f.hs[i];
      final rect = Rect.fromCenter(center: c, width: rx * 2, height: ry * 2);
      canvas.drawOval(
        rect,
        Paint()
          ..blendMode = BlendMode.plus
          ..shader = RadialGradient(
            colors: [_colors[i].withValues(alpha: alpha.clamp(0.0, 1.0)), _colors[i].withValues(alpha: 0)],
            stops: const [0.0, 1.0],
          ).createShader(rect),
      );
    }
  }

  @override
  bool shouldRepaint(_GlowPainter old) => true;
}
