import 'package:flutter/material.dart';

import 'package:padosi_app/core/theme.dart';

/// The Padosi mark: a rounded tile with a path from "this shop" (dot) to
/// "the next stop" (pin). Drawn in code so it stays sharp at any size.
class PadosiLogo extends StatelessWidget {
  const PadosiLogo({
    super.key,
    this.size = 40,
    this.glyphOnly = false,
    this.glyphColor = Colors.white,
  });

  final double size;

  /// Only the white path, no tile (for use on top of the orb or a coloured surface).
  final bool glyphOnly;
  final Color glyphColor;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Padosi',
      image: true,
      child: SizedBox.square(
        dimension: size,
        child: CustomPaint(
          painter: _LogoPainter(glyphOnly: glyphOnly, glyph: glyphColor),
        ),
      ),
    );
  }
}

class _LogoPainter extends CustomPainter {
  _LogoPainter({required this.glyphOnly, required this.glyph});
  final bool glyphOnly;
  final Color glyph;

  @override
  void paint(Canvas canvas, Size size) {
    final s = size.shortestSide;
    final r = Rect.fromLTWH(0, 0, s, s);
    if (!glyphOnly) {
      final tile = RRect.fromRectAndRadius(r, Radius.circular(s * 0.28));
      canvas.drawRRect(
        tile,
        Paint()
          ..shader = const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xFF22C8F6), kAccent, Color(0xFF0A6CD6)],
            stops: [0, 0.45, 1],
          ).createShader(r),
      );
      // soft highlight
      canvas.drawCircle(
        Offset(s * 0.28, s * 0.22),
        s * 0.45,
        Paint()..color = Colors.white.withValues(alpha: 0.10),
      );
    }

    // Origin dot (the shop you just paid at).
    final origin = Offset(s * 0.27, s * 0.73);
    canvas.drawCircle(origin, s * 0.075, Paint()..color = glyph);

    // Curved path to the next stop, drawn as dots.
    final p0 = origin + Offset(s * 0.09, -s * 0.05);
    final c = Offset(s * 0.36, s * 0.30);
    final p1 = Offset(s * 0.60, s * 0.40);
    final path = Path()
      ..moveTo(p0.dx, p0.dy)
      ..quadraticBezierTo(c.dx, c.dy, p1.dx, p1.dy);
    for (final m in path.computeMetrics()) {
      for (final f in const [0.06, 0.36, 0.66, 0.96]) {
        final tan = m.getTangentForOffset(m.length * f);
        if (tan != null) {
          canvas.drawCircle(tan.position, s * 0.053, Paint()..color = glyph);
        }
      }
    }

    // Pin (the next stop).
    final pc = Offset(s * 0.70, s * 0.33);
    final pr = s * 0.15;
    final pin = Path()
      ..moveTo(pc.dx, pc.dy + pr * 1.9)
      ..cubicTo(
        pc.dx - pr * 0.2,
        pc.dy + pr * 1.4,
        pc.dx - pr * 1.25,
        pc.dy + pr * 0.85,
        pc.dx - pr,
        pc.dy,
      )
      ..arcToPoint(Offset(pc.dx + pr, pc.dy), radius: Radius.circular(pr))
      ..cubicTo(
        pc.dx + pr * 1.25,
        pc.dy + pr * 0.85,
        pc.dx + pr * 0.2,
        pc.dy + pr * 1.4,
        pc.dx,
        pc.dy + pr * 1.9,
      )
      ..close();
    canvas.drawPath(pin, Paint()..color = glyph);
    canvas.drawCircle(
      pc,
      pr * 0.42,
      Paint()
        ..color = glyphOnly
            ? Colors.black.withValues(alpha: 0.18)
            : const Color(0xFF0A8FD0),
    );
  }

  @override
  bool shouldRepaint(_LogoPainter old) =>
      old.glyphOnly != glyphOnly || old.glyph != glyph;
}

/// Logo + "Padosi" wordmark.
class PadosiWordmark extends StatelessWidget {
  const PadosiWordmark({super.key, this.size = 32});
  final double size;

  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        PadosiLogo(size: size),
        SizedBox(width: size * 0.3),
        Text(
          'Padosi',
          style: TextStyle(
            fontSize: size * 0.68,
            fontWeight: FontWeight.w800,
            letterSpacing: -0.4,
            color: dark ? Colors.white : kNavy,
          ),
        ),
      ],
    );
  }
}
