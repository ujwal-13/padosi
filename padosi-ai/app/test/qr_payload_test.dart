import 'package:flutter_test/flutter_test.dart';
import 'package:padosi_app/app/deep_link.dart';
import 'package:padosi_app/features/pay/qr_payload.dart';

void main() {
  test('Padosi shop QR carries the merchant id', () {
    expect(ShopQr.parse('padosi://pay?m=M90004')?.merchantId, 'M90004');
    expect(ShopQr.parse('https://padosi.app/pay?m=M90001')?.merchantId, 'M90001');
    expect(ShopQr.parse('M90002')?.merchantId, 'M90002');
    expect(ShopQr.forMerchant('M90004'), 'padosi://pay?m=M90004');
  });

  test('UPI QR falls back to the shop name, or a tagged id', () {
    final q = ShopQr.parse('upi://pay?pa=spiceroute@paytm&pn=Spice%20Route%20Kitchen&cu=INR')!;
    expect(q.merchantId, isNull);
    expect(q.name, 'Spice Route Kitchen');
    expect(ShopQr.parse('upi://pay?pa=x@paytm&pn=X&tn=Padosi%20M90004')?.merchantId, 'M90004');
  });

  test('other QRs are rejected', () {
    expect(ShopQr.parse('https://example.com'), isNull);
    expect(ShopQr.parse('padosi://pay?m=hello'), isNull);
  });

  test('deep links the router may see', () {
    expect(payLinkMerchant(Uri.parse('padosi://pay?m=M90004')), 'M90004');
    expect(payLinkMerchant(Uri.parse('/pay?m=M90004')), 'M90004');
    expect(payLinkMerchant(Uri.parse('/?m=M90004')), 'M90004');
    expect(payLinkMerchant(Uri.parse('/home')), isNull);
  });
}
