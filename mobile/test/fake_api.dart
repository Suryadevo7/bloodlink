import 'package:bloodlink/api/api.dart';

/// In-memory stand-in for the backend, recording calls made by the UI.
class FakeApi extends BloodlinkApi {
  final calls = <String>[];
  Json meJson = {
    'id': 'u1', 'phone': '+919876543210', 'name': null, 'role': 'donor', 'bank': null,
    'consents': {'donor_matching': false, 'push_notifications': false}, 'donor_profile': null,
  };
  List<dynamic> inbox = [];
  List<dynamic> requests = [];
  Json? lastStockBody;
  Json? lastRequestBody;

  static Json donorProfile({bool eligible = true}) => {
        'blood_group': 'O-', 'group_verified': true, 'sex': 'female', 'date_of_birth': '1994-02-01',
        'lat': 17.39, 'lon': 78.49, 'last_donation_date': eligible ? null : '2026-05-01', 'available': true,
        'push_enabled': false,
        'eligibility': eligible
            ? {'eligible': true, 'reason': null, 'next_eligible_date': null}
            : {'eligible': false, 'reason': '120 days must pass between whole-blood donations', 'next_eligible_date': '2026-08-29'},
      };

  static Json stockGroup(String g, String level, int stock) => {
        'bank_id': 'b1', 'bank_code': 'HYD-001', 'bank_name': 'City Blood Centre', 'lat': 17.4, 'lon': 78.5,
        'blood_group': g, 'stock': stock, 'expiring_3d': 0, 'safe_level': 5, 'target_level': 15,
        'days_of_stock': 3.4, 'level': level, 'risk': 0.12, 'method': 'model', 'forecast_as_of': '2026-11-27',
      };

  @override
  Future<Json> requestOtp(String phone) async {
    calls.add('requestOtp:$phone');
    return {'sent': true, 'expires_in': 300};
  }

  @override
  Future<Json> verifyOtp(String phone, String code) async {
    calls.add('verifyOtp:$code');
    if (code != '123456') throw ApiException(400, 'incorrect code');
    return {'access_token': 'tok', 'role': meJson['role'], 'is_new_user': true};
  }

  @override
  Future<Json> me() async => meJson;
  @override
  Future<Json> consentPurposes() async => {
        'policy_version': '2026-11',
        'purposes': {'donor_matching': 'Use my data to match me.', 'push_notifications': 'Send me notifications.'},
      };
  @override
  Future<Json> setConsent(String purpose, bool granted, String policyVersion) async {
    calls.add('consent:$purpose:$granted');
    (meJson['consents'] as Map)[purpose] = granted;
    return meJson['consents'] as Json;
  }

  @override
  Future<Json> saveDonorProfile(Json profile) async {
    calls.add('saveProfile:${profile['blood_group']}');
    meJson['donor_profile'] = donorProfile();
    return meJson['donor_profile'] as Json;
  }

  @override
  Future<Json> setAvailability(bool available) async {
    calls.add('availability:$available');
    (meJson['donor_profile'] as Map)['available'] = available;
    return {'available': available};
  }

  @override
  Future<void> setPushToken(String token) async {}
  @override
  Future<Json> exportMyData() async => {'account': meJson};
  @override
  Future<void> deleteMyAccount() async => calls.add('delete');
  @override
  Future<List<dynamic>> myRequests() async => inbox;
  @override
  Future<Json> respond(int contactId, bool accept) async {
    calls.add('respond:$contactId:$accept');
    (inbox.first as Map)['status'] = accept ? 'accepted' : 'declined';
    ((inbox.first as Map)['bank'] as Map)['phone'] = accept ? '04012345678' : null;
    return {'contact_id': contactId, 'status': accept ? 'accepted' : 'declined'};
  }

  @override
  Future<Json> bankStock(String bankId) async => {
        'bank': {'id': bankId, 'code': 'HYD-001', 'name': 'City Blood Centre', 'forecast_method': 'model'},
        'today': '2026-11-28',
        'summary': {'ok': 6, 'watch': 1, 'high': 0, 'shortage': 1},
        'groups': [
          for (final g in ['O+', 'O-', 'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-'])
            stockGroup(g, g == 'O-' ? 'shortage' : (g == 'AB-' ? 'watch' : 'ok'), g == 'O-' ? 1 : 20),
        ],
      };
  @override
  Future<Json> recordStock(String bankId, String kind, Json body) async {
    calls.add('stock:$kind');
    lastStockBody = body;
    return {'event_id': 1, 'served': body['units'], 'unmet': 0, 'risk': []};
  }

  @override
  Future<Json> cityRisk() async => {'today': '2026-11-28', 'summary': {'ok': 1, 'watch': 0, 'high': 0, 'shortage': 1},
        'items': [stockGroup('O-', 'shortage', 1), stockGroup('A+', 'ok', 20)]};
  @override
  Future<List<dynamic>> listRequests(String bankId) async => requests;
  @override
  Future<Json> createRequest(String bankId, Json body) async {
    lastRequestBody = body;
    calls.add('createRequest:${body['blood_group']}');
    return {'id': 'r1', 'contacts': List.generate(10, (i) => {'contact_id': i})};
  }

  @override
  Future<Json> getRequest(String bankId, String requestId) async => {};
  @override
  Future<Json> notifyMore(String bankId, String requestId, int count) async => {};
  @override
  Future<Json> closeRequest(String bankId, String requestId, String status) async => {};
  @override
  Future<Json> recordOutcome(String bankId, String requestId, int contactId, String outcome) async => {};
  @override
  Future<List<dynamic>> banks() async => [];
  @override
  Future<Json> createBank(Json body) async => body;
  @override
  Future<Json> createStaff(Json body) async => body;
  @override
  Uri websocketUri() => Uri.parse('ws://localhost/ws');
}
