import 'package:flutter/foundation.dart';

import 'package:padosi_app/features/pay/qr_payload.dart';

/// A shop to pay that arrived from outside the app: a Padosi QR scanned with the
/// phone camera (`padosi://pay?m=M90004`) or an `https://padosi.app/pay?m=…` link.
/// The Pay tab picks it up; on a cold start the splash finishes first.
final pendingPayMerchant = ValueNotifier<String?>(null);

/// Set once the splash has checked the backend and the saved login.
bool appReady = false;

/// Returns the merchant id if [uri] is a Padosi pay link.
String? payLinkMerchant(Uri uri) {
  final qr = ShopQr.parse(uri.toString());
  if (qr?.merchantId != null) return qr!.merchantId;
  // Some platforms hand the router only the path + query (`/pay?m=…`, `/?m=…`).
  final m = uri.queryParameters['m'];
  if (m != null && RegExp(r'^M\d{5}$').hasMatch(m) && (uri.path.isEmpty || uri.path == '/' || uri.path == '/pay')) return m;
  return null;
}
