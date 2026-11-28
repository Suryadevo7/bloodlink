import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import '../api/api.dart';
import '../config.dart';

/// Push notifications via Firebase Cloud Messaging. Optional: without Firebase settings
/// (--dart-define FIREBASE_*), donors still see requests in the in-app inbox.
class PushService {
  static bool _ready = false;

  static Future<bool> init() async {
    if (_ready) return true;
    if (!AppConfig.pushConfigured) return false;
    try {
      await Firebase.initializeApp(
        options: const FirebaseOptions(
          apiKey: AppConfig.firebaseApiKey,
          appId: AppConfig.firebaseAppId,
          messagingSenderId: AppConfig.firebaseSenderId,
          projectId: AppConfig.firebaseProjectId,
        ),
      );
      _ready = true;
    } catch (e) {
      debugPrint('Firebase init failed: $e');
    }
    return _ready;
  }

  /// Ask permission and register this device's token with the server.
  static Future<bool> register(BloodlinkApi api) async {
    if (!await init()) return false;
    final settings = await FirebaseMessaging.instance.requestPermission();
    if (settings.authorizationStatus == AuthorizationStatus.denied) return false;
    // The server sends with firebase-admin using device tokens. FCM's newer register()/onRegistered
    // (Firebase Installation IDs) should replace this once the server is migrated to direct-send.
    // ignore: deprecated_member_use
    final token = await FirebaseMessaging.instance.getToken();
    if (token == null) return false;
    await api.setPushToken(token);
    // ignore: deprecated_member_use
    FirebaseMessaging.instance.onTokenRefresh.listen((t) => api.setPushToken(t));
    return true;
  }
}
