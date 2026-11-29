import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/auth/session.dart';
import 'package:padosi_app/shared/widgets/padosi_loader.dart';
import 'package:padosi_app/shared/widgets/padosi_logo.dart';

/// Mobile number → OTP. Demo only: no SMS is sent and any 6 digits work.
class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _phone = TextEditingController();
  String _otp = '';
  bool _otpStep = false;
  bool _busy = false;
  String? _error;
  int _resendIn = 0;
  Timer? _timer;

  @override
  void dispose() {
    _phone.dispose();
    _timer?.cancel();
    super.dispose();
  }

  bool get _phoneOk => RegExp(r'^[6-9]\d{9}$').hasMatch(_phone.text.trim());

  Future<void> _sendOtp() async {
    if (!_phoneOk) {
      setState(() => _error = 'Enter a 10-digit mobile number');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    await Future<void>.delayed(const Duration(milliseconds: 900));
    if (!mounted) return;
    setState(() {
      _busy = false;
      _otpStep = true;
      _resendIn = 30;
    });
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (_resendIn <= 1) t.cancel();
      if (mounted) setState(() => _resendIn--);
    });
  }

  Future<void> _verify() async {
    if (_otp.length != 6) {
      setState(() => _error = 'Enter the 6-digit code');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    await Future<void>.delayed(const Duration(milliseconds: 900));
    await ref.read(sessionProvider.notifier).signIn(_phone.text.trim());
    if (mounted) context.go('/home');
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(Gap.l, Gap.xl, Gap.l, Gap.l),
          children: [
            const Align(
              alignment: Alignment.centerLeft,
              child: PadosiWordmark(size: 36),
            ),
            const SizedBox(height: Gap.xxl),
            Text(
              _otpStep ? 'Enter the code' : 'Welcome back',
              style: t.headlineMedium,
            ),
            const SizedBox(height: Gap.s),
            Text(
              _otpStep
                  ? 'We sent a 6-digit code to +91 ${_phone.text.trim()}.'
                  : 'Sign in with your mobile number.',
              style: t.bodyLarge?.copyWith(color: cs.onSurfaceVariant),
            ),
            const SizedBox(height: Gap.xl),
            if (!_otpStep) ...[
              Text('Mobile number', style: t.titleMedium),
              const SizedBox(height: Gap.s),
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
                onChanged: (_) => setState(() => _error = null),
                onSubmitted: (_) => _sendOtp(),
              ),
            ] else ...[
              ShadInputOTP(
                maxLength: 6,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                onChanged: (v) => setState(() {
                  _otp = v;
                  _error = null;
                }),
                children: const [
                  ShadInputOTPGroup(
                    children: [
                      ShadInputOTPSlot(width: 46, height: 56),
                      ShadInputOTPSlot(width: 46, height: 56),
                      ShadInputOTPSlot(width: 46, height: 56),
                    ],
                  ),
                  Icon(Icons.remove, size: 16),
                  ShadInputOTPGroup(
                    children: [
                      ShadInputOTPSlot(width: 46, height: 56),
                      ShadInputOTPSlot(width: 46, height: 56),
                      ShadInputOTPSlot(width: 46, height: 56),
                    ],
                  ),
                ],
              ),
              const SizedBox(height: Gap.s),
              Row(
                children: [
                  Text(
                    'Demo: any 6 digits work.',
                    style: t.bodySmall?.copyWith(color: cs.onSurfaceVariant),
                  ),
                  const Spacer(),
                  ShadButton.link(
                    onPressed: _resendIn > 0 ? null : _sendOtp,
                    child: Text(
                      _resendIn > 0 ? 'Resend in ${_resendIn}s' : 'Resend code',
                    ),
                  ),
                ],
              ),
            ],
            if (_error != null) ...[
              const SizedBox(height: Gap.s),
              Text(_error!, style: TextStyle(color: cs.error)),
            ],
            const SizedBox(height: Gap.l),
            if (_busy)
              const Center(child: PadosiLoader(size: 56))
            else
              ShadButton(
                size: ShadButtonSize.lg,
                height: 56,
                width: double.infinity,
                onPressed: _otpStep ? _verify : _sendOtp,
                child: Text(_otpStep ? 'Verify and sign in' : 'Get code'),
              ),
            if (_otpStep)
              ShadButton.ghost(
                width: double.infinity,
                onPressed: () => setState(() {
                  _otpStep = false;
                  _otp = '';
                }),
                child: const Text('Change number'),
              ),
            const SizedBox(height: Gap.xl),
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Text('New to Padosi?', style: t.bodyLarge),
                ShadButton.link(
                  onPressed: () => context.go('/register'),
                  child: const Text('Create an account'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
