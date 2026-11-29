// ignore_for_file: avoid_print, depend_on_referenced_packages
// Dev tool, not part of the app. `qr` comes with qr_flutter.
// Prints an SVG QR for each arg: dart run tool/shop_qr_svg.dart padosi://pay?m=M90001 ...
// Output: one line per input, "<text>\t<svg>".
import 'package:qr/qr.dart';

void main(List<String> args) {
  for (final text in args) {
    final qr = QrCode.fromData(data: text, errorCorrectLevel: QrErrorCorrectLevel.M);
    final img = QrImage(qr);
    final n = img.moduleCount;
    const q = 4; // quiet zone
    final b = StringBuffer();
    for (var y = 0; y < n; y++) {
      for (var x = 0; x < n; x++) {
        if (img.isDark(y, x)) b.write('M${x + q} ${y + q}h1v1h-1z');
      }
    }
    final size = n + 2 * q;
    print('$text\t<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 $size $size" width="180" height="180" shape-rendering="crispEdges"><rect width="$size" height="$size" fill="#fff"/><path d="$b" fill="#000"/></svg>');
  }
}
