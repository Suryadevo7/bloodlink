/// Build-time configuration, passed with --dart-define.
class AppConfig {
  /// Backend base URL. 10.0.2.2 reaches the host machine from the Android emulator.
  static const apiBaseUrl =
      String.fromEnvironment('API_BASE_URL', defaultValue: 'http://10.0.2.2:8080');

  /// False for builds made before a real server address was set (the placeholder example.com).
  static bool get serverConfigured => !Uri.parse(apiBaseUrl).host.endsWith('example.com');

  /// Version of the privacy policy the user consents to (must match the server).
  static const privacyPolicyUrl = String.fromEnvironment('PRIVACY_POLICY_URL',
      defaultValue: 'https://example.com/bloodlink/privacy');

  /// Firebase (push notifications) is optional; enabled only when these are provided.
  static const firebaseApiKey = String.fromEnvironment('FIREBASE_API_KEY');
  static const firebaseAppId = String.fromEnvironment('FIREBASE_APP_ID');
  static const firebaseSenderId = String.fromEnvironment('FIREBASE_SENDER_ID');
  static const firebaseProjectId = String.fromEnvironment('FIREBASE_PROJECT_ID');
  static bool get pushConfigured =>
      firebaseApiKey.isNotEmpty && firebaseAppId.isNotEmpty && firebaseProjectId.isNotEmpty;
}

const bloodGroups = ['O+', 'O-', 'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-'];
