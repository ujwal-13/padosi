import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/auth/session.dart';
import 'package:padosi_app/shared/widgets/padosi_loader.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';

class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});

  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final _name = TextEditingController();
  final _phone = TextEditingController();
  bool _agree = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    final phone = _phone.text.trim();
    String? err;
    if (name.length < 2) {
      err = 'Enter your name';
    } else if (!RegExp(r'^[6-9]\d{9}$').hasMatch(phone)) {
      err = 'Enter a 10-digit mobile number';
    } else if (!_agree) {
      err = 'Please accept the terms to continue';
    }
    if (err != null) {
      setState(() => _error = err);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    await Future<void>.delayed(const Duration(milliseconds: 1100));
    await ref
        .read(sessionProvider.notifier)
        .register(Session(name: name, phone: phone));
    if (mounted) context.go('/home');
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;

    Widget label(String s) => Padding(
      padding: const EdgeInsets.only(bottom: Gap.s, top: Gap.m),
      child: Text(s, style: t.titleMedium),
    );

    return Scaffold(
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(Gap.l, Gap.l, Gap.l, Gap.l),
          children: [
            Row(
              children: [
                IconButton(
                  onPressed: () => context.go('/login'),
                  icon: const Icon(Icons.arrow_back),
                  tooltip: 'Back to sign in',
                ),
                const Spacer(),
                const PadosiLogo(size: 36),
              ],
            ),
            const SizedBox(height: Gap.m),
            Text('Create your account', style: t.headlineMedium),
            const SizedBox(height: Gap.s),
            Text(
              'Pay at a shop, get a free perk at the shop next door.',
              style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
            ),
            label('Your name'),
            ShadInput(
              controller: _name,
              placeholder: const Text('Priya Shah'),
              textCapitalization: TextCapitalization.words,
              style: t.bodyLarge,
            ),
            label('Mobile number'),
            ShadInput(
              controller: _phone,
              placeholder: const Text('98765 43210'),
              keyboardType: TextInputType.phone,
              inputFormatters: [
                FilteringTextInputFormatter.digitsOnly,
                LengthLimitingTextInputFormatter(10),
              ],
              leading: Padding(
                padding: const EdgeInsets.only(right: 4),
                child: Text(
                  '+91',
                  style: t.bodyLarge?.copyWith(fontWeight: FontWeight.w600),
                ),
              ),
              style: t.bodyLarge,
            ),
            const SizedBox(height: Gap.l),
            ShadCheckbox(
              value: _agree,
              onChanged: (v) => setState(() => _agree = v),
              label: const Text(
                'I agree to the Padosi terms and privacy policy',
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: Gap.m),
              Text(_error!, style: TextStyle(color: cs.error)),
            ],
            const SizedBox(height: Gap.l),
            if (_busy)
              const Center(
                child: PadosiLoader(
                  size: 56,
                  label: 'Setting up your account…',
                ),
              )
            else
              ShadButton(
                size: ShadButtonSize.lg,
                height: 56,
                width: double.infinity,
                onPressed: _submit,
                child: const Text('Create account'),
              ),
            const SizedBox(height: Gap.m),
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Text('Already on Padosi?', style: t.bodyLarge),
                ShadButton.link(
                  onPressed: () => context.go('/login'),
                  child: const Text('Sign in'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
