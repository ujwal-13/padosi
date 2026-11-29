import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The signed-in customer. Demo auth only: the backend identifies the customer
/// by a header id (API.md), so this is a local profile, not a password login.
class Session {
  const Session({required this.name, required this.phone});

  final String name;
  final String phone;

  String get initials {
    final p = name
        .trim()
        .split(RegExp(r'\s+'))
        .where((e) => e.isNotEmpty)
        .toList();
    if (p.isEmpty) return 'P';
    return (p.first[0] + (p.length > 1 ? p.last[0] : '')).toUpperCase();
  }

  String get firstName => name.trim().split(' ').first;

  Map<String, dynamic> toJson() => {'name': name, 'phone': phone};

  factory Session.fromJson(Map<String, dynamic> j) => Session(
    name: '${j['name'] ?? 'Padosi user'}',
    phone: '${j['phone'] ?? ''}',
  );
}

class SessionNotifier extends AsyncNotifier<Session?> {
  static const _key = 'padosi.session';
  static const _profilesKey = 'padosi.profiles';

  @override
  Future<Session?> build() async {
    try {
      final p = await SharedPreferences.getInstance();
      final raw = p.getString(_key);
      if (raw == null) return null;
      return Session.fromJson((jsonDecode(raw) as Map).cast<String, dynamic>());
    } catch (_) {
      return null; // storage unavailable: start signed out
    }
  }

  Future<Map<String, dynamic>> _profiles(SharedPreferences p) async {
    try {
      return (jsonDecode(p.getString(_profilesKey) ?? '{}') as Map)
          .cast<String, dynamic>();
    } catch (_) {
      return {};
    }
  }

  /// Is there a registered profile for this number on this device?
  Future<bool> isKnown(String phone) async {
    final p = await SharedPreferences.getInstance();
    return (await _profiles(p)).containsKey(phone);
  }

  /// Sign in after the OTP step. Unknown numbers get the demo customer profile.
  Future<void> signIn(String phone) async {
    final p = await SharedPreferences.getInstance();
    final profiles = await _profiles(p);
    final s = profiles[phone] is Map
        ? Session.fromJson((profiles[phone] as Map).cast<String, dynamic>())
        : Session(name: 'Priya Mehta', phone: phone);
    await _save(p, s);
  }

  Future<void> register(Session s) async {
    final p = await SharedPreferences.getInstance();
    final profiles = await _profiles(p)
      ..[s.phone] = s.toJson();
    await p.setString(_profilesKey, jsonEncode(profiles));
    await _save(p, s);
  }

  Future<void> _save(SharedPreferences p, Session s) async {
    await p.setString(_key, jsonEncode(s.toJson()));
    state = AsyncData(s);
  }

  Future<void> signOut() async {
    try {
      final p = await SharedPreferences.getInstance();
      await p.remove(_key);
    } catch (_) {}
    state = const AsyncData(null);
  }
}

final sessionProvider = AsyncNotifierProvider<SessionNotifier, Session?>(
  SessionNotifier.new,
);
