import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'package:padosi_app/core/theme.dart';
import 'package:padosi_app/features/pay/qr_payload.dart';

/// Full-screen camera that reads a shop's QR. Pops with a [ShopQr], or null.
class ScanScreen extends StatefulWidget {
  const ScanScreen({super.key, this.title = 'Scan the shop QR', this.hint});
  final String title;
  final String? hint;

  static Future<ShopQr?> open(
    BuildContext context, {
    String title = 'Scan the shop QR',
    String? hint,
  }) => Navigator.of(context, rootNavigator: true).push<ShopQr>(
    MaterialPageRoute(
      fullscreenDialog: true,
      builder: (_) => ScanScreen(title: title, hint: hint),
    ),
  );

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  final _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.noDuplicates,
    formats: const [BarcodeFormat.qrCode],
  );
  String? _notice;
  bool _done = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _onDetect(BarcodeCapture capture) {
    if (_done) return;
    for (final b in capture.barcodes) {
      final raw = b.rawValue;
      if (raw == null) continue;
      final qr = ShopQr.parse(raw);
      if (qr != null && qr.isUsable) {
        _done = true;
        Navigator.of(context).pop(qr);
        return;
      }
      setState(
        () => _notice =
            "That QR isn't a shop payment QR. Try the QR at the counter.",
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        backgroundColor: Colors.black,
        foregroundColor: Colors.white,
        title: Text(
          widget.title,
          style: t.titleLarge?.copyWith(color: Colors.white),
        ),
        actions: [
          IconButton(
            tooltip: 'Torch',
            onPressed: () => _controller.toggleTorch(),
            icon: const Icon(Icons.flashlight_on_outlined),
          ),
        ],
      ),
      body: Stack(
        fit: StackFit.expand,
        children: [
          MobileScanner(
            controller: _controller,
            onDetect: _onDetect,
            errorBuilder: (context, error) => _CameraError(error: error),
          ),
          // Viewfinder, only while the camera is running.
          ValueListenableBuilder<MobileScannerState>(
            valueListenable: _controller,
            builder: (_, st, _) => st.error != null || !st.isRunning
                ? const SizedBox.shrink()
                : Center(
                    child: Container(
                      width: 260,
                      height: 260,
                      decoration: BoxDecoration(
                        border: Border.all(color: Colors.white, width: 3),
                        borderRadius: BorderRadius.circular(24),
                      ),
                    ),
                  ),
          ),
          Positioned(
            left: Gap.l,
            right: Gap.l,
            bottom: Gap.xl,
            child: Column(
              children: [
                if (_notice != null)
                  Container(
                    margin: const EdgeInsets.only(bottom: Gap.s),
                    padding: const EdgeInsets.all(Gap.s + 2),
                    decoration: BoxDecoration(
                      color: Colors.black87,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      _notice!,
                      textAlign: TextAlign.center,
                      style: t.bodyMedium?.copyWith(color: Colors.white),
                    ),
                  ),
                Text(
                  widget.hint ??
                      'Point at the Paytm / Padosi QR at the counter.',
                  textAlign: TextAlign.center,
                  style: t.bodyLarge?.copyWith(color: Colors.white),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CameraError extends StatelessWidget {
  const _CameraError({required this.error});
  final MobileScannerException error;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final denied = error.errorCode == MobileScannerErrorCode.permissionDenied;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(Gap.l),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(
              Icons.no_photography_outlined,
              color: Colors.white,
              size: 48,
            ),
            const SizedBox(height: Gap.m),
            Text(
              denied ? 'Camera access is off' : "Can't open the camera",
              style: t.titleLarge?.copyWith(color: Colors.white),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: Gap.s),
            Text(
              denied
                  ? 'Allow camera access for Padosi in Settings, or go back and search for the shop by name.'
                  : 'Go back and search for the shop by name instead.',
              style: t.bodyLarge?.copyWith(color: Colors.white70),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: Gap.l),
            OutlinedButton(
              style: OutlinedButton.styleFrom(foregroundColor: Colors.white),
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('Search by name instead'),
            ),
          ],
        ),
      ),
    );
  }
}
