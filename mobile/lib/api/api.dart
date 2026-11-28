import 'dart:convert';

import 'package:http/http.dart' as http;

import '../config.dart';

typedef Json = Map<String, dynamic>;

class ApiException implements Exception {
  ApiException(this.status, this.message);
  final int status;
  final String message;
  @override
  String toString() => message;
}

/// Everything the app needs from the backend. Screens depend on this interface,
/// so widget tests can use a fake implementation.
abstract class BloodlinkApi {
  String? token;

  // auth & account
  Future<Json> requestOtp(String phone);
  Future<Json> verifyOtp(String phone, String code);
  Future<Json> me();
  Future<Json> consentPurposes();
  Future<Json> setConsent(String purpose, bool granted, String policyVersion);
  Future<Json> saveDonorProfile(Json profile);
  Future<Json> setAvailability(bool available);
  Future<void> setPushToken(String token);
  Future<Json> exportMyData();
  Future<void> deleteMyAccount();

  // donor requests
  Future<List<dynamic>> myRequests();
  Future<Json> respond(int contactId, bool accept);

  // staff
  Future<Json> bankStock(String bankId);
  Future<Json> recordStock(String bankId, String kind, Json body);
  Future<Json> cityRisk();
  Future<List<dynamic>> listRequests(String bankId);
  Future<Json> createRequest(String bankId, Json body);
  Future<Json> getRequest(String bankId, String requestId);
  Future<Json> notifyMore(String bankId, String requestId, int count);
  Future<Json> closeRequest(String bankId, String requestId, String status);
  Future<Json> recordOutcome(String bankId, String requestId, int contactId, String outcome);

  // admin
  Future<List<dynamic>> banks();
  Future<Json> createBank(Json body);
  Future<Json> createStaff(Json body);

  Uri websocketUri();
}

class HttpApi extends BloodlinkApi {
  HttpApi({String? baseUrl, http.Client? client})
      : base = Uri.parse(baseUrl ?? AppConfig.apiBaseUrl),
        _http = client ?? http.Client();

  final Uri base;
  final http.Client _http;

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  Uri _u(String path, [Map<String, String>? q]) =>
      base.replace(path: '${base.path.replaceAll(RegExp(r'/$'), '')}$path', queryParameters: q);

  Future<dynamic> _send(String method, String path, {Object? body, Map<String, String>? query}) async {
    final req = http.Request(method, _u(path, query))..headers.addAll(_headers);
    if (body != null) req.body = jsonEncode(body);
    final http.Response res;
    try {
      res = await http.Response.fromStream(await _http.send(req).timeout(const Duration(seconds: 20)));
    } catch (_) {
      throw ApiException(0, AppConfig.serverConfigured
          ? 'Cannot reach the bloodlink server (${base.host}). Check your internet connection, '
              'or the server may be down.'
          : 'This build is not connected to a bloodlink server yet.');
    }
    final text = utf8.decode(res.bodyBytes);
    final data = text.isEmpty ? null : jsonDecode(text);
    if (res.statusCode >= 400) {
      var msg = 'Something went wrong (${res.statusCode})';
      if (data is Map && data['detail'] != null) {
        final d = data['detail'];
        msg = d is String ? d : (d is List && d.isNotEmpty ? (d.first['msg'] ?? msg).toString() : msg);
      }
      throw ApiException(res.statusCode, msg);
    }
    return data;
  }

  Future<Json> _j(String m, String p, {Object? body, Map<String, String>? query}) async =>
      (await _send(m, p, body: body, query: query) as Map).cast<String, dynamic>();

  @override
  Future<Json> requestOtp(String phone) => _j('POST', '/auth/otp/request', body: {'phone': phone});
  @override
  Future<Json> verifyOtp(String phone, String code) =>
      _j('POST', '/auth/otp/verify', body: {'phone': phone, 'code': code});
  @override
  Future<Json> me() => _j('GET', '/me');
  @override
  Future<Json> consentPurposes() => _j('GET', '/me/consents/purposes');
  @override
  Future<Json> setConsent(String purpose, bool granted, String policyVersion) => _j('POST', '/me/consents',
      body: {'purpose': purpose, 'granted': granted, 'policy_version': policyVersion});
  @override
  Future<Json> saveDonorProfile(Json profile) => _j('PUT', '/me/donor-profile', body: profile);
  @override
  Future<Json> setAvailability(bool available) => _j('PUT', '/me/availability', body: {'available': available});
  @override
  Future<void> setPushToken(String t) => _send('PUT', '/me/push-token', body: {'token': t});
  @override
  Future<Json> exportMyData() => _j('GET', '/me/export');
  @override
  Future<void> deleteMyAccount() => _send('DELETE', '/me');
  @override
  Future<List<dynamic>> myRequests() async => await _send('GET', '/me/requests') as List;
  @override
  Future<Json> respond(int contactId, bool accept) =>
      _j('POST', '/me/requests/$contactId/respond', body: {'accept': accept});
  @override
  Future<Json> bankStock(String bankId) => _j('GET', '/banks/$bankId/stock');
  @override
  Future<Json> recordStock(String bankId, String kind, Json body) => _j('POST', '/banks/$bankId/stock/$kind', body: body);
  @override
  Future<Json> cityRisk() => _j('GET', '/risk');
  @override
  Future<List<dynamic>> listRequests(String bankId) async => await _send('GET', '/banks/$bankId/requests') as List;
  @override
  Future<Json> createRequest(String bankId, Json body) => _j('POST', '/banks/$bankId/requests', body: body);
  @override
  Future<Json> getRequest(String bankId, String requestId) => _j('GET', '/banks/$bankId/requests/$requestId');
  @override
  Future<Json> notifyMore(String bankId, String requestId, int count) =>
      _j('POST', '/banks/$bankId/requests/$requestId/notify-more', body: {'count': count});
  @override
  Future<Json> closeRequest(String bankId, String requestId, String status) =>
      _j('POST', '/banks/$bankId/requests/$requestId/close', body: {'status': status});
  @override
  Future<Json> recordOutcome(String bankId, String requestId, int contactId, String outcome) =>
      _j('POST', '/banks/$bankId/requests/$requestId/contacts/$contactId/outcome', body: {'outcome': outcome});
  @override
  Future<List<dynamic>> banks() async => await _send('GET', '/banks') as List;
  @override
  Future<Json> createBank(Json body) => _j('POST', '/admin/banks', body: body);
  @override
  Future<Json> createStaff(Json body) => _j('POST', '/admin/staff', body: body);

  @override
  Uri websocketUri() {
    final ws = base.replace(scheme: base.scheme == 'https' ? 'wss' : 'ws',
        path: '${base.path.replaceAll(RegExp(r'/$'), '')}/ws', queryParameters: {'token': token ?? ''});
    return ws;
  }
}
