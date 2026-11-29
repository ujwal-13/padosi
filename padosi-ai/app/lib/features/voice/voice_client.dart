// Voice call plumbing. The phone never holds a Dograh/Sarvam key:
//   1. POST {agent}/voice/session (X-Customer-Id from the app login) -> voice token + Dograh session token
//   2. WebRTC audio to Dograh (VAD, STT, TTS) over its public signaling WebSocket
//   3. SSE {agent}/voice/session/{id}/events -> redacted transcript, "thinking", reply text
// Without Dograh (no keys yet, or the call can't connect) the screen runs in demo mode: typed/sample questions go
// to POST /voice/ask (same brain, same tools), and the glow is driven by simulated levels.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart';
import 'package:http/http.dart' as http;

enum VoicePhase { connecting, idle, listening, thinking, speaking, ended, error }

class VoiceEvent {
  VoiceEvent(this.type, this.data);
  final String type;
  final Map<String, dynamic> data;
}

/// Agent URL: the backend's host with the voice port (default 8022 in development, 8002 once switched),
/// or --dart-define=PADOSI_VOICE_URL=http://host:port.
String voiceAgentUrl(String backendBaseUrl) {
  const override = String.fromEnvironment('PADOSI_VOICE_URL');
  if (override.isNotEmpty) return override;
  const port = String.fromEnvironment('PADOSI_VOICE_PORT', defaultValue: '8022');
  final u = Uri.parse(backendBaseUrl);
  final isLocal = u.host == 'localhost' || RegExp(r'^[\d.]+$').hasMatch(u.host);
  if (!isLocal) {
    // hosted backend (Cloudflare tunnel, works without USB): the voice agent has its own hostname there
    const hosted = String.fromEnvironment('PADOSI_VOICE_HOSTED', defaultValue: 'https://voice-hackathon.nodestack.dpdns.org');
    return hosted;
  }
  return u.replace(port: int.parse(port), path: '').toString().replaceAll(RegExp(r'/+$'), '');
}

class VoiceClient {
  VoiceClient({required this.agentUrl, required this.customerId});

  final String agentUrl;
  final String customerId;

  String? sessionId;
  String? token;
  Map<String, dynamic>? dograh;
  bool get demo => dograh == null || dograh!['error'] != null;

  final _events = StreamController<VoiceEvent>.broadcast();
  Stream<VoiceEvent> get events => _events.stream;

  http.Client? _sse;
  RTCPeerConnection? _pc;
  MediaStream? _local;
  WebSocket? _ws;
  Timer? _statsTimer;
  bool _muted = false;
  String? _pcId;

  /// 0..1, read every frame by the glow.
  double micLevel = 0;
  double agentLevel = 0;

  /// [wakeUtterance]: opened by the wake word; completes with the WAV of what was said after "Paytm" (recorded on
  /// the phone only after the wake word fired). The agent transcribes it and the call's first line answers it.
  Future<void> start({bool forceDemo = false, Future<Uint8List?>? wakeUtterance}) async {
    final r = await http
        .post(
          Uri.parse('$agentUrl/voice/session'),
          headers: {'X-Customer-Id': customerId, 'content-type': 'application/json'},
          body: jsonEncode({'demo': forceDemo, 'wake': wakeUtterance != null}),
        )
        .timeout(const Duration(seconds: 12));
    if (r.statusCode != 200) throw Exception('voice session ${r.statusCode}');
    final j = jsonDecode(utf8.decode(r.bodyBytes)) as Map<String, dynamic>;
    sessionId = j['session_id'] as String;
    token = j['token'] as String;
    dograh = j['dograh'] as Map<String, dynamic>?;
    unawaited(_listen());
    if (wakeUtterance != null) {
      // the mic is still with the wake-word recorder until the sentence ends; WebRTC takes it after that
      final wav = await wakeUtterance.timeout(const Duration(seconds: 10), onTimeout: () => null);
      unawaited(http
          .post(Uri.parse('$agentUrl/voice/session/$sessionId/utterance?token=$token'),
              headers: {'content-type': 'audio/wav'}, body: wav ?? Uint8List(0))
          .timeout(const Duration(seconds: 15))
          .then((_) {}, onError: (_) {}));
    }
    if (!demo) {
      try {
        await _connectDograh();
      } catch (e) {
        debugPrint('voice: dograh connect failed: $e');
        dograh = {'error': '$e'};
        _events.add(VoiceEvent('demo_fallback', {'reason': '$e'}));
      }
    }
  }

  bool _closing = false;

  /// Event stream; reconnects by itself if the connection drops mid-call.
  Future<void> _listen() async {
    while (!_closing) {
      await _listenOnce();
      if (!_closing) await Future<void>.delayed(const Duration(seconds: 1));
    }
  }

  Future<void> _listenOnce() async {
    final c = http.Client();
    _sse = c;
    try {
      final req = http.Request('GET', Uri.parse('$agentUrl/voice/session/$sessionId/events?token=$token'));
      final resp = await c.send(req);
      var event = 'message';
      await for (final line in resp.stream.transform(utf8.decoder).transform(const LineSplitter())) {
        if (line.startsWith('event:')) {
          event = line.substring(6).trim();
        } else if (line.startsWith('data:')) {
          final raw = line.substring(5).trim();
          Map<String, dynamic> data = {};
          try {
            data = (jsonDecode(raw) as Map).cast<String, dynamic>();
          } catch (_) {}
          _events.add(VoiceEvent(event, data));
        }
      }
    } catch (e) {
      debugPrint('voice: events closed: $e');
    }
  }

  // ------------------------------------------------------------ Dograh WebRTC
  Future<void> _connectDograh() async {
    final d = dograh!;
    final ice = (d['ice_servers'] as List? ?? []).cast<Map>().map((m) => m.cast<String, dynamic>()).toList();
    _pc = await createPeerConnection({
      'iceServers': ice,
      'iceTransportPolicy': (d['force_relay'] == true) ? 'relay' : 'all',
      'sdpSemantics': 'unified-plan',
    });
    _local = await navigator.mediaDevices.getUserMedia({
      'audio': {'echoCancellation': true, 'noiseSuppression': true, 'autoGainControl': true},
      'video': false,
    });
    for (final t in _local!.getAudioTracks()) {
      await _pc!.addTrack(t, _local!);
    }
    _pc!.onTrack = (e) {
      // remote audio plays through the phone speaker automatically
      if (e.track.kind == 'audio') Helper.setSpeakerphoneOn(true);
    };
    _pcId = 'pc_${DateTime.now().microsecondsSinceEpoch}';
    final pending = <RTCIceCandidate>[];
    var answered = false;
    _pc!.onIceCandidate = (c) {
      if (c.candidate == null) return;
      if (!answered) {
        pending.add(c);
      } else {
        _sendCandidate(c);
      }
    };
    _pc!.onConnectionState = (s) {
      if (s == RTCPeerConnectionState.RTCPeerConnectionStateConnected) {
        _events.add(VoiceEvent('connected', {}));
      } else if (s == RTCPeerConnectionState.RTCPeerConnectionStateFailed) {
        _events.add(VoiceEvent('error', {'message': 'audio connection failed'}));
      }
    };

    _ws = await WebSocket.connect(d['signaling_url'] as String, headers: {'Origin': d['origin'] ?? 'http://localhost'})
        .timeout(const Duration(seconds: 10));
    final answerDone = Completer<void>();
    _ws!.listen((msg) async {
      final m = (jsonDecode(msg as String) as Map).cast<String, dynamic>();
      final p = (m['payload'] as Map?)?.cast<String, dynamic>() ?? {};
      switch (m['type']) {
        case 'answer':
          await _pc!.setRemoteDescription(RTCSessionDescription(p['sdp'] as String, p['type'] as String));
          answered = true;
          for (final c in pending) {
            _sendCandidate(c);
          }
          pending.clear();
          if (!answerDone.isCompleted) answerDone.complete();
        case 'call-ended':
          _events.add(VoiceEvent('end', {}));
        case 'error':
          _events.add(VoiceEvent('error', {'message': p['message'] ?? 'dograh error'}));
          if (!answerDone.isCompleted) answerDone.completeError(Exception(p['message']));
        default:
          // pipecat/RTVI style messages (transcripts, bot speaking) are forwarded as-is
          _events.add(VoiceEvent('dograh:${m['type']}', p));
      }
    }, onDone: () => _events.add(VoiceEvent('end', {})));

    final offer = await _pc!.createOffer({'offerToReceiveAudio': true});
    await _pc!.setLocalDescription(offer);
    _ws!.add(jsonEncode({
      'type': 'offer',
      'payload': {'pc_id': _pcId, 'sdp': offer.sdp, 'type': offer.type},
    }));
    await answerDone.future.timeout(const Duration(seconds: 20));
    _statsTimer = Timer.periodic(const Duration(milliseconds: 60), (_) => _pollLevels());
  }

  void _sendCandidate(RTCIceCandidate c) {
    _ws?.add(jsonEncode({
      'type': 'ice-candidate',
      'payload': {
        'pc_id': _pcId,
        'candidate': {'candidate': c.candidate, 'sdpMid': c.sdpMid, 'sdpMLineIndex': c.sdpMLineIndex},
      },
    }));
  }

  Future<void> _pollLevels() async {
    final pc = _pc;
    if (pc == null) return;
    try {
      final stats = await pc.getStats();
      for (final r in stats) {
        final v = r.values;
        final lvl = v['audioLevel'];
        if (lvl is! num) continue;
        if (r.type == 'media-source' || (r.type == 'track' && v['remoteSource'] == false)) {
          micLevel = _muted ? 0 : lvl.toDouble();
        } else if (r.type == 'inbound-rtp' || (r.type == 'track' && v['remoteSource'] == true)) {
          agentLevel = lvl.toDouble();
        }
      }
    } catch (_) {}
  }

  void setMuted(bool m) {
    _muted = m;
    for (final t in _local?.getAudioTracks() ?? const <MediaStreamTrack>[]) {
      t.enabled = !m;
    }
  }

  // ------------------------------------------------------------ demo mode
  Future<Map<String, dynamic>> ask(String text) async {
    final r = await http
        .post(
          Uri.parse('$agentUrl/voice/ask'),
          headers: {'content-type': 'application/json'},
          body: jsonEncode({'token': token, 'text': text}),
        )
        .timeout(const Duration(seconds: 40));
    if (r.statusCode != 200) throw Exception('ask ${r.statusCode}');
    return (jsonDecode(utf8.decode(r.bodyBytes)) as Map).cast<String, dynamic>();
  }

  /// Simulated mic level for demo mode: a speech-like envelope.
  static double fakeSpeech(double t) {
    final syll = (math.sin(t * 13.0) * 0.5 + 0.5) * (math.sin(t * 3.7 + 1) * 0.5 + 0.5);
    return (0.08 + 0.22 * syll).clamp(0.0, 1.0);
  }

  // ------------------------------------------------------------ hang up: forget everything
  Future<void> close() async {
    _closing = true;
    _statsTimer?.cancel();
    try {
      await _ws?.close();
    } catch (_) {}
    try {
      for (final t in _local?.getTracks() ?? const <MediaStreamTrack>[]) {
        await t.stop();
      }
      await _local?.dispose();
      await _pc?.close();
    } catch (_) {}
    _sse?.close();
    if (sessionId != null && token != null) {
      try {
        await http
            .delete(Uri.parse('$agentUrl/voice/session/$sessionId?token=$token'))
            .timeout(const Duration(seconds: 4));
      } catch (_) {}
    }
    await _events.close();
  }
}
