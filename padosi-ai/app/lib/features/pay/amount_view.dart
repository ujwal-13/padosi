import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/models.dart';
import 'package:padosi_app/shared/widgets/common.dart';

/// Type the amount, like the Paytm pay screen: shop on top, big ₹ amount, keypad.
class AmountView extends StatefulWidget {
  const AmountView({
    super.key,
    required this.shop,
    required this.onPay,
    this.note,
  });
  final Shop shop;
  final ValueChanged<int> onPay;
  final String? note;

  @override
  State<AmountView> createState() => _AmountViewState();
}

class _AmountViewState extends State<AmountView> {
  static const _max = 100000;
  String _digits = '';

  int get _amount => int.tryParse(_digits) ?? 0;

  void _key(String k) {
    HapticFeedback.selectionClick();
    setState(() {
      if (k == '⌫') {
        if (_digits.isNotEmpty) {
          _digits = _digits.substring(0, _digits.length - 1);
        }
        return;
      }
      final next = _digits == '0' ? k : _digits + k;
      if ((int.tryParse(next) ?? 0) <= _max) _digits = next;
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final s = widget.shop;
    return Padding(
      padding: const EdgeInsets.fromLTRB(Gap.l, Gap.m, Gap.l, Gap.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              CategoryAvatar(category: s.category, size: 52),
              const SizedBox(width: Gap.m),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Paying',
                      style: t.labelLarge?.copyWith(color: cs.onSurfaceVariant),
                    ),
                    Text(s.name, style: t.titleLarge),
                    if (s.locality != null)
                      Text(
                        s.locality!,
                        style: t.bodyMedium?.copyWith(
                          color: cs.onSurfaceVariant,
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
          const Spacer(),
          Semantics(
            label: 'Amount',
            value: rs(_amount),
            child: Text(
              _digits.isEmpty ? '₹0' : rs(_amount),
              textAlign: TextAlign.center,
              style: t.displayMedium?.copyWith(
                color: _digits.isEmpty ? cs.onSurfaceVariant : null,
              ),
            ),
          ),
          if (widget.note != null) ...[
            const SizedBox(height: Gap.s),
            Text(
              widget.note!,
              textAlign: TextAlign.center,
              style: t.bodyMedium?.copyWith(color: cs.primary),
            ),
          ],
          const Spacer(),
          for (final row in const [
            ['1', '2', '3'],
            ['4', '5', '6'],
            ['7', '8', '9'],
            ['00', '0', '⌫'],
          ])
            Row(
              children: [
                for (final k in row)
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.all(4),
                      child: SizedBox(
                        height: 56,
                        child: TextButton(
                          onPressed: () {
                            if (k == '00') {
                              _key('0');
                              _key('0');
                            } else {
                              _key(k);
                            }
                          },
                          child: k == '⌫'
                              ? Icon(
                                  Icons.backspace_outlined,
                                  color: cs.onSurface,
                                )
                              : Text(
                                  k,
                                  style: t.headlineSmall?.copyWith(
                                    color: cs.onSurface,
                                  ),
                                ),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          const SizedBox(height: Gap.m),
          FilledButton(
            onPressed: _amount > 0 ? () => widget.onPay(_amount) : null,
            child: Text(_amount > 0 ? 'Pay ${rs(_amount)}' : 'Enter an amount'),
          ),
        ],
      ),
    );
  }
}
