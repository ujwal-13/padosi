import 'package:flutter/material.dart';

import 'package:padosi_app/shared/widgets/padosi_logo.dart';
import 'package:padosi_app/shared/widgets/thinking_orb.dart';

/// The branded loader: thinking orbs with the Padosi path mark in the middle.
/// Use it for full-screen waits; use [ThinkingPanel] when there is stage text.
class PadosiLoader extends StatelessWidget {
  const PadosiLoader({super.key, this.size = 96, this.label});

  final double size;
  final String? label;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        SizedBox.square(
          dimension: size,
          child: Stack(
            alignment: Alignment.center,
            children: [
              ThinkingOrb(size: size),
              PadosiLogo(size: size * 0.36, glyphOnly: true),
            ],
          ),
        ),
        if (label != null) ...[
          const SizedBox(height: 16),
          Semantics(
            liveRegion: true,
            child: Text(
              label!,
              style: Theme.of(
                context,
              ).textTheme.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
            ),
          ),
        ],
      ],
    );
  }
}
