import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/data/models.dart';
import 'package:padosi_app/shared/widgets/common.dart';
import 'package:padosi_app/state/providers.dart';

/// Pay: scan the shop's QR (the normal way), or find the shop by name.
class PayStartView extends ConsumerStatefulWidget {
  const PayStartView({super.key, required this.onScan, required this.onPick});
  final VoidCallback onScan;
  final ValueChanged<Shop> onPick;

  @override
  ConsumerState<PayStartView> createState() => _PayStartViewState();
}

class _PayStartViewState extends ConsumerState<PayStartView> {
  final _q = TextEditingController();
  Timer? _debounce;
  List<Shop> _hits = const [];
  bool _loading = false;
  String? _error;
  int _seq = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _q.dispose();
    super.dispose();
  }

  void _onChanged(String v) {
    _debounce?.cancel();
    final q = v.trim();
    if (q.length < 2) {
      setState(() {
        _hits = const [];
        _loading = false;
        _error = null;
      });
      return;
    }
    setState(() => _loading = true);
    _debounce = Timer(const Duration(milliseconds: 350), () => _search(q));
  }

  Future<void> _search(String q) async {
    final mySeq = ++_seq;
    try {
      final hits = await ref.read(apiProvider).searchShops(q);
      if (!mounted || mySeq != _seq) return;
      setState(() {
        _hits = hits;
        _loading = false;
        _error = null;
      });
    } catch (e) {
      if (!mounted || mySeq != _seq) return;
      setState(() {
        _loading = false;
        _error = e is ApiError ? e.message : "Couldn't search right now.";
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final q = _q.text.trim();
    return ListView(
      padding: const EdgeInsets.fromLTRB(Gap.l, Gap.m, Gap.l, 140),
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      children: [
        Text('Pay a shop', style: t.headlineMedium),
        const SizedBox(height: Gap.xs),
        Text(
          'Scan the QR at the counter, like any Paytm payment.',
          style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
        ),
        const SizedBox(height: Gap.l),
        SizedBox(
          height: 64,
          child: FilledButton.icon(
            onPressed: widget.onScan,
            icon: const Icon(Icons.qr_code_scanner_rounded, size: 28),
            label: const Text('Scan QR to pay'),
          ),
        ),
        const SizedBox(height: Gap.l),
        Row(
          children: [
            const Expanded(child: Divider()),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: Gap.s),
              child: Text(
                'or find the shop',
                style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
              ),
            ),
            const Expanded(child: Divider()),
          ],
        ),
        const SizedBox(height: Gap.m),
        TextField(
          controller: _q,
          onChanged: _onChanged,
          textInputAction: TextInputAction.search,
          decoration: InputDecoration(
            hintText: 'Shop name, e.g. Spice Route',
            prefixIcon: const Icon(Icons.search),
            suffixIcon: q.isEmpty
                ? null
                : IconButton(
                    tooltip: 'Clear',
                    icon: const Icon(Icons.close),
                    onPressed: () {
                      _q.clear();
                      _onChanged('');
                    },
                  ),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
          ),
        ),
        const SizedBox(height: Gap.m),
        if (_loading)
          const Padding(
            padding: EdgeInsets.all(Gap.m),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (_error != null)
          Text(_error!, style: TextStyle(color: cs.error))
        else if (q.length >= 2 && _hits.isEmpty)
          Text(
            'No shop called "$q" on Padosi yet.',
            style: t.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
          )
        else
          for (final s in _hits)
            Card(
              margin: const EdgeInsets.only(bottom: Gap.s),
              child: ListTile(
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: Gap.m,
                  vertical: 4,
                ),
                leading: CategoryAvatar(category: s.category, size: 44),
                title: Text(s.name, style: t.titleMedium),
                subtitle: Text(
                  [
                    if (s.category.isNotEmpty) titleCase(s.category),
                    if (s.locality != null) s.locality!,
                  ].join(' · '),
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () {
                  FocusScope.of(context).unfocus();
                  widget.onPick(s);
                },
              ),
            ),
      ],
    );
  }
}
