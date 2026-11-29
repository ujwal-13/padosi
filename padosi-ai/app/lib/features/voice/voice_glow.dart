// Voice glow: a coloured glow that rises from the bottom of the screen with the voice level and, while the
// agent thinks, gathers into a beam that sweeps side to side.
// Port of the MIT `voice-glow` package (libraries.dev/voice, v0.2.0 incl. the processing sweep), "mobile" preset:
// 7 radial lobes on the bottom edge (inner light + bloom), a bell-curve light band, idle breathing, hue drift.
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
  });

  final LevelGetter level;
  final bool processing;
  final bool active;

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
    child: CustomPaint(painter: _GlowPainter(_engine.frame()), size: Size.infinite),
  );
}

// ---------------------------------------------------------------- engine

class _Lobe {
  const _Lobe(this.x, this.w, this.h, this.band, this.color);
  final double x, w, h;
  final int band; // 0 low, 1 mid, 2 high
  final Color color;
}

// Dark "colorful" palette, lobe 0 on top.
const _lobes = [
  _Lobe(0, 74, 46, 0, Color(0xFFFF4678)),
  _Lobe(-36, 54, 40, 1, Color(0xFF3CBEFF)),
  _Lobe(36, 54, 40, 1, Color(0xFFAF46FF)),
  _Lobe(-72, 48, 32, 2, Color(0xFF3CDC82)),
  _Lobe(72, 48, 32, 2, Color(0xFFFF9628)),
  _Lobe(-108, 42, 26, 1, Color(0xFF5A64FF)),
  _Lobe(108, 42, 26, 1, Color(0xFF28C8BE)),
];

// Mobile preset.
const _reach = 3.0, _spread = 0.45, _flow = 60.0, _bend = 70.0;
const _glowW = 1.15, _glowH = 2.1, _spacing = 1.35, _rangeW = 1.25, _rangeH = 1.2;
const _bandStrength = 1.8, _bandWidth = 2.4;
const _attack = 0.325, _release = 0.86, _idle = 0.18, _threshold = 0.015, _sensitivity = 3.1;
const _scanDuration = 1.05, _scanLevel = 0.35, _scanTravel = 1.0, _ease = 0.6;

double _smooth(double x) {
  final t = x.clamp(0.0, 1.0);
  return t * t * (3 - 2 * t);
}

double _follow(double prev, double target, double dt, double up, double down) {
  final tau = target > prev ? up : down;
  return prev + (target - prev) * (1 - math.exp(-dt / tau));
}

class GlowFrame {
  GlowFrame({
    required this.presence,
    required this.glow,
    required this.h,
    required this.w,
    required this.lift,
    required this.bendA,
    required this.lobeX,
    required this.lobeL,
    required this.cx,
    required this.gather,
    required this.maskW,
    required this.hue,
    required this.split,
    required this.morph,
  });
  final double presence, glow, h, w, lift, bendA, cx, gather, maskW, hue, split, morph;
  final List<double> lobeX, lobeL;
}

class GlowEngine {
  double _level = 0, _presence = 0, _phase = 0, _t = 0, _scanA = 0, _scanT = 0;
  final _bands = [0.0, 0.0, 0.0];
  GlowFrame? _frame;

  void step(double dt, {required double raw, required bool processing, required bool active, bool reduceMotion = false}) {
    _t += dt;
    // level shaping (same curve as the web/SwiftUI engine)
    final r = (raw * _sensitivity).clamp(0.0, 1.0);
    final shaped = r <= _threshold ? 0.0 : (1 - math.exp(-3 * (r - _threshold) / (1 - _threshold))) / (1 - math.exp(-3));
    _level = _follow(_level, shaped, dt, _attack, _release);
    // no FFT on the phone: give each band a slightly different, wobbling share of the level
    for (var i = 0; i < 3; i++) {
      final wob = 0.75 + 0.25 * math.sin(_t * (3.1 + i * 1.7) + i * 2.0);
      _bands[i] = _follow(_bands[i], (shaped * 1.7 * wob).clamp(0.0, 1.0), dt, _attack, _release * 1.15);
    }
    _presence = (_presence + (active ? dt / 0.6 : -dt / 0.5)).clamp(0.0, 1.0);

    // processing sweep (ping-pong beam)
    if (processing && _scanA < 1e-3 && _scanT == 0) _scanT = _scanDuration / 2;
    _scanA = _follow(_scanA, processing ? 1 : 0, dt, _ease * 0.9, _ease * 0.8);
    if (processing) {
      _scanT += dt;
    } else if (_scanA < 1e-3) {
      _scanT = 0;
    }
    final morph = reduceMotion ? 0.0 : _smooth(_scanA);
    final u = _scanT / _scanDuration;
    final n = u.floor();
    final f = u - n;
    const e = 2.1;
    final d = f < .5 ? .5 * math.pow(2 * f, e) : 1 - .5 * math.pow(2 - 2 * f, e);
    final c = n % 2 == 0 ? 2 * d - 1 : 1 - 2 * d;
    final span = 36 * 7 * _spacing;
    final cx = morph * (span / 2) * _scanTravel * c;
    final gather = 1 - morph * 0.6;
    final maskW = 1 - morph * 0.45;
    final passW = 1 + morph * 0.3 * (1 - c * c);

    final breathe = reduceMotion ? 0.5 : 0.5 + 0.5 * math.sin(2 * math.pi * _t / 5.2);
    final voiced = _level + (1 - _level) * _idle * breathe;
    final eff = math.max(voiced, _scanLevel * _smooth((morph - .25) / .75));

    final glow = 0.15 + 0.85 * eff;
    final h = 0.5 + _reach * eff;
    final w = (0.85 + _spread * eff) * passW;
    final lift = _bend * eff;
    if (!reduceMotion) _phase = (_phase + _flow * eff * dt) % span;

    final lobeX = <double>[];
    final lobeL = <double>[];
    for (final l in _lobes) {
      var x = l.x * _spacing + _phase;
      x = ((x + span / 2) % span + span) % span - span / 2; // wrap into [-span/2, span/2)
      lobeX.add(x * gather);
      final edge = math.max(0.0, 1 - math.pow(x / (span / 2 + 4), 2).toDouble());
      lobeL.add((0.6 + 0.7 * _bands[l.band]) * edge);
    }
    _frame = GlowFrame(
      presence: _smooth(_presence),
      glow: glow,
      h: h,
      w: w,
      lift: lift,
      bendA: lift / _bend,
      lobeX: lobeX,
      lobeL: lobeL,
      cx: cx,
      gather: gather,
      maskW: maskW,
      hue: reduceMotion ? 0 : 24 * math.sin(2 * math.pi * _t / 12),
      split: 0.35 + 0.65 * _level,
      morph: morph,
    );
  }

  GlowFrame frame() {
    if (_frame == null) step(1 / 60, raw: 0, processing: false, active: false);
    return _frame!;
  }
}

// ---------------------------------------------------------------- painter

List<double> _hueMatrix(double deg, {double sat = 1.5, double bright = 1.2}) {
  final a = deg * math.pi / 180, c = math.cos(a), s = math.sin(a);
  // hue rotation (W3C feColorMatrix) then saturation, brightness
  final h = [
    .213 + c * .787 - s * .213, .715 - c * .715 - s * .715, .072 - c * .072 + s * .928,
    .213 - c * .213 + s * .143, .715 + c * .285 + s * .140, .072 - c * .072 - s * .283,
    .213 - c * .213 - s * .787, .715 - c * .715 + s * .715, .072 + c * .928 + s * .072,
  ];
  final sm = [
    .213 + .787 * sat, .715 - .715 * sat, .072 - .072 * sat,
    .213 - .213 * sat, .715 + .285 * sat, .072 - .072 * sat,
    .213 - .213 * sat, .715 - .715 * sat, .072 + .928 * sat,
  ];
  final m = List<double>.filled(9, 0);
  for (var r = 0; r < 3; r++) {
    for (var col = 0; col < 3; col++) {
      var v = 0.0;
      for (var k = 0; k < 3; k++) {
        v += sm[r * 3 + k] * h[k * 3 + col];
      }
      m[r * 3 + col] = v * bright;
    }
  }
  return [m[0], m[1], m[2], 0, 0, m[3], m[4], m[5], 0, 0, m[6], m[7], m[8], 0, 0, 0, 0, 0, 1, 0];
}

class _GlowPainter extends CustomPainter {
  _GlowPainter(this.f);
  final GlowFrame f;

  @override
  void paint(Canvas canvas, Size size) {
    if (f.presence <= 0.001) return;
    final s = size.width / 402 * 1.25; // px scale of the 402-wide reference phone
    final bottom = size.height;
    final centerX = size.width / 2 + f.cx * s * f.w;
    final full = Offset.zero & size;

    canvas.saveLayer(full, Paint()..colorFilter = ColorFilter.matrix(_hueMatrix(f.hue)));

    // 1. bloom: lobes x1.15 wide, x1.5 tall, blurred, masked to an ellipse that rises with the voice
    _lobeLayer(canvas, size, s, centerX, bottom,
        sx: 1.15, sy: 1.5, alpha: 0.9, opacity: 0.89, blur: 10 * s * 1.6,
        maskW: 200 * _rangeW * s * f.maskW * 1.6, maskH: (130 * _rangeH) * s + f.lift * s * 1.6, mid: 0.35);
    // 2. inner light, tighter
    _lobeLayer(canvas, size, s, centerX, bottom,
        sx: 0.9, sy: 0.9, alpha: 0.46, opacity: 0.47 * 1.6, blur: 2 * s,
        maskW: 170 * _rangeW * s * f.maskW * 1.6, maskH: 64 * _rangeH * s + f.lift * s, mid: 0.45);
    // 3. light band (bell curve) with colour fringes
    _band(canvas, size, s, centerX, bottom);

    canvas.restore();
  }

  void _lobeLayer(Canvas canvas, Size size, double s, double centerX, double bottom,
      {required double sx, required double sy, required double alpha, required double opacity, required double blur,
       required double maskW, required double maskH, required double mid}) {
    final full = Offset.zero & size;
    final op = (opacity * f.glow * f.presence).clamp(0.0, 1.0);
    canvas.saveLayer(full, Paint()..color = Colors.white.withValues(alpha: op));
    final blurred = blur > 0.5;
    if (blurred) canvas.saveLayer(full, Paint()..imageFilter = ui.ImageFilter.blur(sigmaX: blur, sigmaY: blur));
    // draw from the last lobe to the first so lobe 0 ends on top
    for (var i = _lobes.length - 1; i >= 0; i--) {
      final l = _lobes[i];
      final rx = (l.w * _glowW).roundToDouble() * f.w * s * sx;
      final ry = (l.h * _glowH).roundToDouble() * f.h * f.lobeL[i] * s * sy;
      if (rx < 1 || ry < 1) continue;
      final c = Offset(centerX + f.lobeX[i] * f.w * s, bottom);
      final fade = (70 * 1.1).clamp(40, 95) / 100;
      final paint = Paint();
      canvas.save();
      canvas.translate(c.dx, c.dy);
      canvas.scale(1, ry / rx);
      canvas.translate(-c.dx, -c.dy);
      final circle = Rect.fromCircle(center: c, radius: rx);
      paint.shader = RadialGradient(
        colors: [l.color.withValues(alpha: alpha), l.color.withValues(alpha: 0)],
        stops: [0, fade],
      ).createShader(circle);
      canvas.drawCircle(c, rx, paint);
      canvas.restore();
    }
    if (blurred) canvas.restore();
    // elliptical mask: 1 at the centre, 0.5 at `mid`, 0 at the edge
    final mc = Offset(size.width / 2 + f.cx * s * f.w * 0.9, bottom);
    canvas.save();
    canvas.translate(mc.dx, mc.dy);
    canvas.scale(1, maskH / math.max(maskW, 1));
    canvas.translate(-mc.dx, -mc.dy);
    final mrect = Rect.fromCircle(center: mc, radius: maskW);
    canvas.drawRect(
      Rect.fromLTRB(-size.width, -size.height * 4, size.width * 2, size.height * 4),
      Paint()
        ..blendMode = BlendMode.dstIn
        ..shader = RadialGradient(
          colors: const [Colors.white, Color(0x80FFFFFF), Color(0x00FFFFFF)],
          stops: [0, mid, 1],
        ).createShader(mrect),
    );
    canvas.restore();
    canvas.restore();
  }

  void _band(Canvas canvas, Size size, double s, double centerX, double bottom) {
    final a = (math.min(1.0, 0.6 * _bandStrength * f.bendA) * f.presence).clamp(0.0, 1.0);
    if (a < 0.01) return;
    final half = 150 * _rangeW * s * f.maskW * f.w;
    final amp = (f.lift * 1.1 + 6) * s;
    Path curve(double dy) {
      final p = Path();
      const steps = 64;
      for (var i = 0; i <= steps; i++) {
        final t = -1 + 2 * i / steps;
        final y = math.exp(-math.pow((t.abs() + 0.12 * t) / 0.87, 1.75));
        final x = centerX + t * half;
        final py = bottom + 2 * s - amp * y + dy;
        if (i == 0) {
          p.moveTo(x, py);
        } else {
          p.lineTo(x, py);
        }
      }
      return p;
    }

    final width = 14 * _bandWidth * s / 2.4;
    final dy = (4 + 12 * f.split * 0.4) * s * 0.6;
    final fringes = [
      (const Color(0xFFFF4650), -dy),
      (const Color(0xFF5AFF96), 0.0),
      (const Color(0xFF508CFF), dy),
    ];
    for (final (color, off) in fringes) {
      canvas.drawPath(
        curve(off),
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = width * 0.9
          ..color = color.withValues(alpha: 0.22 * a)
          ..maskFilter = MaskFilter.blur(BlurStyle.normal, 3.5 * s),
      );
    }
    const widths = [1.0, .72, .46, .22];
    const alphas = [.16, .2, .26, .34];
    for (var i = 0; i < 4; i++) {
      canvas.drawPath(
        curve(0),
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeCap = StrokeCap.round
          ..strokeWidth = width * widths[i]
          ..color = Colors.white.withValues(alpha: alphas[i] * a * 1.4)
          ..maskFilter = MaskFilter.blur(BlurStyle.normal, (4 - i) * s),
      );
    }
  }

  @override
  bool shouldRepaint(_GlowPainter old) => true;
}
