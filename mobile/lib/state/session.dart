import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../api/api.dart';

/// Where the session token is kept. Android: encrypted with the Keystore.
abstract class TokenStore {
  Future<String?> read();
  Future<void> write(String? token);
}

class SecureTokenStore implements TokenStore {
  static const _key = 'bloodlink_token';
  final _s = const FlutterSecureStorage();
  @override
  Future<String?> read() => _s.read(key: _key);
  @override
  Future<void> write(String? token) =>
      token == null ? _s.delete(key: _key) : _s.write(key: _key, value: token);
}

class MemoryTokenStore implements TokenStore {
  String? value;
  @override
  Future<String?> read() async => value;
  @override
  Future<void> write(String? token) async => value = token;
}

/// The signed-in user and their account state.
class Session extends ChangeNotifier {
  Session(this.api, this.store);
  final BloodlinkApi api;
  final TokenStore store;

  Json? me;
  bool loading = true;

  bool get signedIn => api.token != null && me != null;
  String get role => (me?['role'] ?? 'donor') as String;
  String? get bankId => (me?['bank'] as Map?)?['id'] as String?;
  Json? get donorProfile => (me?['donor_profile'] as Map?)?.cast<String, dynamic>();
  bool get hasMatchingConsent => ((me?['consents'] as Map?)?['donor_matching'] ?? false) == true;

  Future<void> restore() async {
    api.token = await store.read();
    if (api.token != null) {
      try {
        me = await api.me();
      } on ApiException {
        api.token = null;
        await store.write(null);
      }
    }
    loading = false;
    notifyListeners();
  }

  Future<void> signIn(String token) async {
    api.token = token;
    await store.write(token);
    me = await api.me();
    notifyListeners();
  }

  Future<void> refresh() async {
    me = await api.me();
    notifyListeners();
  }

  Future<void> signOut() async {
    api.token = null;
    me = null;
    await store.write(null);
    notifyListeners();
  }
}
