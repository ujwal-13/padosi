import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'package:padosi_app/data/models.dart';

/// Everything the customer app needs from the backend (padosi-ai/API.md).
/// Two implementations: [LiveApi] (HTTP) and MockApi (in-memory sample data).
abstract class PadosiApi {
  bool get isMock;
  String get customerId;

  Future<bool> health();

  // ---- customer
  /// Find shops to pay by name or category, city-wide (`GET /merchants?q=`).
  Future<List<Shop>> searchShops(String query);

  /// One shop by its Padosi id, e.g. from a scanned QR (`GET /merchants/:id`).
  Future<Shop> shop(String merchantId);
  Future<PaymentResult> pay({
    required String merchantId,
    required num amount,
    String? passCode,
  });

  /// Slow (10–25 s live). Emits [AiStage]s, then one [AiDone].
  /// Pass [sessionId] to follow the session the payment already started,
  /// or [category] to ask again with a chip (new session).
  Stream<AiEvent<SuggestResult>> nextStop({
    required String txnId,
    String? sessionId,
    String? category,
    List<String> exclude = const [],
  });
  Future<void> skip(String sessionId);
  Future<PadosiPass> issuePass({
    required String sessionId,
    required String merchantId,
  });

  /// The customer's passes, newest first (`GET /me/passes`).
  Future<List<PadosiPass>> myPasses();

  Future<void> resetDemo();
}

/// Default base URL: localhost:3000 everywhere (on Android, via `adb reverse tcp:3000 tcp:3000`).
/// Override with `--dart-define=PADOSI_API=http://192.168.1.5:3000`.
String defaultBaseUrl() {
  const fromEnv = String.fromEnvironment('PADOSI_API');
  if (fromEnv.isNotEmpty) return fromEnv;
  // Android (phone or emulator) reaches the dev machine via `adb reverse tcp:3000 tcp:3000`.
  return 'http://localhost:3000';
}

class LiveApi implements PadosiApi {
  LiveApi({
    required this.baseUrl,
    required this.customerId,
    http.Client? client,
  }) : _http = client ?? http.Client();

  final String baseUrl;
  @override
  final String customerId;
  final http.Client _http;

  @override
  bool get isMock => false;

  Uri _u(String path, [Map<String, String>? q]) =>
      Uri.parse('$baseUrl$path').replace(queryParameters: q);

  Map<String, String> get _h => {
    'Content-Type': 'application/json',
    'X-Customer-Id': customerId,
  };

  Future<Map<String, dynamic>> _send(
    String method,
    String path, {
    Map<String, String>? q,
    Object? body,
    Duration timeout = const Duration(seconds: 20),
  }) async {
    final req = http.Request(method, _u(path, q))..headers.addAll(_h);
    if (body != null) req.body = jsonEncode(body);
    late http.Response res;
    try {
      res = await http.Response.fromStream(
        await _http.send(req).timeout(timeout),
      );
    } on TimeoutException {
      throw ApiError('timeout', 'The server took too long to answer.');
    } catch (e) {
      throw ApiError(
        'network',
        "Can't reach Padosi right now. Check your connection.",
      );
    }
    Map<String, dynamic> j = const {};
    if (res.body.isNotEmpty) {
      try {
        final d = jsonDecode(utf8.decode(res.bodyBytes));
        if (d is Map) j = d.cast<String, dynamic>();
      } catch (_) {}
    }
    if (res.statusCode >= 400) {
      throw ApiError(
        '${j['error'] ?? 'http_${res.statusCode}'}',
        '${j['message'] ?? j['clarification'] ?? 'Something went wrong (${res.statusCode}).'}',
        status: res.statusCode,
        body: j,
      );
    }
    return j;
  }

  Future<Map<String, dynamic>> _get(String p, [Map<String, String>? q]) =>
      _send('GET', p, q: q);
  Future<Map<String, dynamic>> _post(String p, [Object? body]) =>
      _send('POST', p, body: body ?? const {});

  @override
  Future<bool> health() async {
    try {
      final j = await _send(
        'GET',
        '/health',
        timeout: const Duration(seconds: 8),
      );
      return j['status'] == 'ok' || j['status'] == 'degraded';
    } catch (_) {
      return false;
    }
  }

  // ------------------------------------------------------------ customer

  @override
  Future<List<Shop>> searchShops(String query) async {
    final j = await _get('/merchants', {'q': query, 'limit': '20'});
    return ((j['merchants'] as List?) ?? const [])
        .whereType<Map>()
        .map((e) => Shop.fromJson(e.cast<String, dynamic>()))
        .toList();
  }

  @override
  Future<Shop> shop(String merchantId) async {
    try {
      return Shop.fromJson(await _get('/merchants/$merchantId'));
    } on ApiError catch (e) {
      if (e.status == 404) throw ApiError('shop_not_found', "We couldn't find that shop on Padosi.", status: 404);
      rethrow;
    }
  }

  @override
  Future<PaymentResult> pay({
    required String merchantId,
    required num amount,
    String? passCode,
  }) async {
    final j = await _post('/payments', {
      'merchant_id': merchantId,
      'amount_inr': amount,
      'pass_code': ?passCode,
      'status': 'SUCCESS',
      'next_stop': passCode == null,
    });
    return PaymentResult.fromJson(j);
  }

  @override
  Stream<AiEvent<SuggestResult>> nextStop({
    required String txnId,
    String? sessionId,
    String? category,
    List<String> exclude = const [],
  }) async* {
    var sid = sessionId;
    if (sid == null || category != null || exclude.isNotEmpty) {
      final j = await _post('/next-stop', {
        'txn_id': txnId,
        'chosen_category': ?category,
        'exclude_merchant_ids': exclude,
      });
      sid = '${j['session_id']}';
    }
    // Polling works on every platform (the web client can't stream SSE through package:http).
    var seen = 0;
    final deadline = DateTime.now().add(const Duration(seconds: 60));
    while (DateTime.now().isBefore(deadline)) {
      final j = await _get('/next-stop/$sid');
      final stages =
          (j['stages'] as List?)?.whereType<Map>().toList() ?? const [];
      for (; seen < stages.length; seen++) {
        yield AiStage(
          Stage.fromJson(stages[seen].cast<String, dynamic>()),
          index: seen,
        );
      }
      final status = '${j['status']}';
      if (status == 'done' && j['result'] is Map) {
        yield AiDone(
          SuggestResult.fromJson(
            sid,
            (j['result'] as Map).cast<String, dynamic>(),
          ),
        );
        return;
      }
      if (status == 'error') {
        throw ApiError(
          '${j['error'] ?? 'agent_failed'}',
          '${j['message'] ?? 'Could not find a next stop.'}',
        );
      }
      await Future<void>.delayed(const Duration(milliseconds: 600));
    }
    throw ApiError('timeout', 'Finding a next stop took too long.');
  }

  @override
  Future<void> skip(String sessionId) async {
    await _post('/next-stop/$sessionId/skip');
  }

  @override
  Future<PadosiPass> issuePass({
    required String sessionId,
    required String merchantId,
  }) async {
    try {
      return PadosiPass.fromJson(
        await _post('/passes', {
          'session_id': sessionId,
          'merchant_id': merchantId,
        }),
      );
    } on ApiError catch (e) {
      // One pass per session: the server returns the existing one.
      if (e.code == 'pass_already_issued' && e.body['pass'] is Map) {
        return PadosiPass.fromJson(
          (e.body['pass'] as Map).cast<String, dynamic>(),
        );
      }
      rethrow;
    }
  }

  @override
  Future<List<PadosiPass>> myPasses() async {
    final j = await _get('/me/passes');
    final list =
        ((j['passes'] as List?) ?? const [])
            .whereType<Map>()
            .map((e) => PadosiPass.fromJson(e.cast<String, dynamic>()))
            .toList()
          ..sort((x, y) => y.issuedAt.compareTo(x.issuedAt));
    return list;
  }

  @override
  Future<void> resetDemo() async {
    await _post('/demo/reset');
  }
}
