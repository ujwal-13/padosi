/// What a scanned shop QR tells us.
///
/// Padosi shop QRs carry the merchant id: `padosi://pay?m=M90004`
/// (also `https://padosi.app/pay?m=M90004`, or just `M90004`).
/// A plain UPI QR (`upi://pay?pa=shop@paytm&pn=Shop%20Name`) has no Padosi id,
/// so we fall back to looking the shop up by its name (`pn`).
class ShopQr {
  const ShopQr({this.merchantId, this.name, this.upiId});

  final String? merchantId;
  final String? name;
  final String? upiId;

  bool get isUsable => merchantId != null || (name != null && name!.isNotEmpty);

  static final _id = RegExp(r'^M\d{5}$');

  static ShopQr? parse(String raw) {
    final text = raw.trim();
    if (_id.hasMatch(text)) return ShopQr(merchantId: text);
    final uri = Uri.tryParse(text);
    if (uri == null) return null;
    final q = uri.queryParameters;

    final isPadosi =
        uri.scheme == 'padosi' ||
        (uri.host.endsWith('padosi.app') && uri.path.startsWith('/pay'));
    if (isPadosi) {
      final m =
          q['m'] ??
          q['merchant_id'] ??
          (uri.pathSegments.isNotEmpty ? uri.pathSegments.last : null);
      return m != null && _id.hasMatch(m)
          ? ShopQr(merchantId: m, name: q['n'])
          : null;
    }

    if (uri.scheme == 'upi') {
      // Some shops put their Padosi id in the transaction note/ref.
      final tagged = [q['tn'], q['tr']]
          .whereType<String>()
          .map((s) => RegExp(r'M\d{5}').firstMatch(s)?.group(0))
          .whereType<String>();
      final name = q['pn'];
      return ShopQr(merchantId: tagged.firstOrNull, name: name, upiId: q['pa']);
    }
    return null;
  }

  /// The QR text a Padosi shop displays at its counter.
  static String forMerchant(String merchantId) => 'padosi://pay?m=$merchantId';
}
