import 'dart:math' as math;

import 'package:flutter/material.dart';

/// Soft glowing gradient orbs that breathe and drift while the AI (or the
/// network) is working. Pure CustomPainter + one AnimationController.
///
/// Respects the platform's reduced-motion setting
/// (`MediaQuery.disableAnimations`): the orbs are drawn still.
class ThinkingOrb extends StatefulWidget {
  const ThinkingOrb({
    super.key,
    this.size = 120,
    this.colors,
    this.animate = true,
  });

  final double size;

  /// Three colours for the three orbs. Defaults to shades of the accent.
  final List<Color>? colors;

  /// Set false to freeze (for example when the wait is over but the orb is still fading out).
  final bool animate;

  @override
  State<ThinkingOrb> createState() => _ThinkingOrbState();
}

class _ThinkingOrbState extends State<ThinkingOrb>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(seconds: 6),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(ThinkingOrb oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    final reduce = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (widget.animate && !reduce) {
      if (!_c.isAnimating) _c.repeat();
    } else {
      _c.stop();
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final colors =
        widget.colors ??
        [cs.primary, const Color(0xFF1F6FE5), const Color(0xFF8FE3FF)];
    final dark = Theme.of(context).brightness == Brightness.dark;
    return Semantics(
      label: 'Working',
      child: ExcludeSemantics(
        child: RepaintBoundary(
          child: SizedBox.square(
            dimension: widget.size,
            child: CustomPaint(painter: _OrbPainter(_c, colors, dark)),
          ),
        ),
      ),
    );
  }
}

class _OrbPainter extends CustomPainter {
  _OrbPainter(this.t, this.colors, this.dark) : super(repaint: t);

  final Animation<double> t;
  final List<Color> colors;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = size.shortestSide / 2;
    final phase = t.value * 2 * math.pi;

    // Halo behind everything.
    final breathe = 0.5 + 0.5 * math.sin(phase * 2);
    canvas.drawCircle(
      c,
      r * (0.92 + 0.06 * breathe),
      Paint()
        ..shader = RadialGradient(
          colors: [
            colors[0].withValues(alpha: dark ? 0.30 : 0.22),
            colors[0].withValues(alpha: 0),
          ],
        ).createShader(Rect.fromCircle(center: c, radius: r))
        ..maskFilter = MaskFilter.blur(BlurStyle.normal, r * 0.12),
    );

    // Three drifting orbs, each on its own slow loop.
    for (var i = 0; i < 3; i++) {
      final a = phase + i * 2 * math.pi / 3;
      final wobble = math.sin(phase * (i + 1) + i);
      final orbit = r * (0.16 + 0.05 * wobble);
      final center =
          c +
          Offset(
            math.cos(a) * orbit,
            math.sin(a * (i.isEven ? 1 : -1)) * orbit,
          );
      final rad = r * (0.42 + 0.05 * math.sin(phase * 2 + i * 1.7));
      final col = colors[i % colors.length];
      canvas.drawCircle(
        center,
        rad,
        Paint()
          ..blendMode = dark ? BlendMode.plus : BlendMode.srcOver
          ..shader = RadialGradient(
            center: const Alignment(-0.3, -0.35),
            colors: [
              Color.lerp(col, Colors.white, 0.55)!.withValues(alpha: 0.95),
              col.withValues(alpha: 0.75),
              col.withValues(alpha: 0.0),
            ],
            stops: const [0.0, 0.55, 1.0],
          ).createShader(Rect.fromCircle(center: center, radius: rad))
          ..maskFilter = MaskFilter.blur(BlurStyle.normal, r * 0.05),
      );
    }

    // A small bright core for the "glow".
    canvas.drawCircle(
      c,
      r * (0.16 + 0.03 * breathe),
      Paint()
        ..color = Colors.white.withValues(alpha: dark ? 0.55 : 0.75)
        ..maskFilter = MaskFilter.blur(BlurStyle.normal, r * 0.12),
    );
  }

  @override
  bool shouldRepaint(_OrbPainter old) =>
      old.colors != colors || old.dark != dark;
}

/// The orb plus the live stage text from the backend ("Finding nearby shops…").
/// Use it for every AI or network wait.
class ThinkingPanel extends StatelessWidget {
  const ThinkingPanel({
    super.key,
    required this.stage,
    this.title,
    this.size = 120,
    this.step,
    this.totalSteps,
    this.compact = false,
  });

  final String stage;
  final String? title;
  final double size;
  final int? step;
  final int? totalSteps;

  /// Row layout for use inside cards.
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final stageText = AnimatedSwitcher(
      duration: const Duration(milliseconds: 280),
      transitionBuilder: (child, a) => FadeTransition(
        opacity: a,
        child: SlideTransition(
          position: Tween(
            begin: const Offset(0, 0.25),
            end: Offset.zero,
          ).animate(a),
          child: child,
        ),
      ),
      child: Text(
        stage,
        key: ValueKey(stage),
        textAlign: compact ? TextAlign.start : TextAlign.center,
        style:
            (compact ? theme.textTheme.bodyLarge : theme.textTheme.titleMedium)
                ?.copyWith(color: theme.colorScheme.onSurfaceVariant),
      ),
    );

    final dots = (totalSteps != null && totalSteps! > 1)
        ? Padding(
            padding: const EdgeInsets.only(top: 12),
            child: _StepDots(step: step ?? 0, total: totalSteps!),
          )
        : const SizedBox.shrink();

    final live = Semantics(liveRegion: true, child: stageText);

    if (compact) {
      return Row(
        children: [
          ThinkingOrb(size: size),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                if (title != null)
                  Text(title!, style: theme.textTheme.titleMedium),
                live,
                dots,
              ],
            ),
          ),
        ],
      );
    }
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        ThinkingOrb(size: size),
        const SizedBox(height: 24),
        if (title != null) ...[
          Text(
            title!,
            style: theme.textTheme.headlineSmall,
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 8),
        ],
        live,
        dots,
      ],
    );
  }
}

class _StepDots extends StatelessWidget {
  const _StepDots({required this.step, required this.total});
  final int step;
  final int total;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (var i = 0; i < total; i++)
          AnimatedContainer(
            duration: const Duration(milliseconds: 250),
            margin: const EdgeInsets.symmetric(horizontal: 3),
            width: i == step ? 18 : 6,
            height: 6,
            decoration: BoxDecoration(
              color: i <= step ? cs.primary : cs.outlineVariant,
              borderRadius: BorderRadius.circular(3),
            ),
          ),
      ],
    );
  }
}
