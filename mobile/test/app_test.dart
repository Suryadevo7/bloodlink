import 'package:bloodlink/app.dart';
import 'package:bloodlink/state/session.dart';
import 'package:bloodlink/widgets/common.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'fake_api.dart';

Future<Session> pumpApp(WidgetTester tester, FakeApi api, {String? token}) async {
  final store = MemoryTokenStore()..value = token;
  final session = Session(api, store);
  await session.restore();
  await tester.pumpWidget(BloodlinkApp(session: session, enableRealtime: false));
  await tester.pumpAndSettle();
  return session;
}

void main() {
  testWidgets('login with phone and code leads a new donor to the consent screen', (tester) async {
    final api = FakeApi();
    await pumpApp(tester, api);
    expect(find.text('Send code'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('phone')), '98765 43210');
    await tester.tap(find.byKey(const Key('continue')));
    await tester.pumpAndSettle();
    expect(api.calls, contains('requestOtp:98765 43210'));

    await tester.enterText(find.byKey(const Key('code')), '000000');
    await tester.tap(find.byKey(const Key('continue')));
    await tester.pumpAndSettle();
    expect(find.text('incorrect code'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('code')), '123456');
    await tester.tap(find.byKey(const Key('continue')));
    await tester.pumpAndSettle();
    expect(find.text('Your consent'), findsOneWidget);
  });

  testWidgets('invalid phone number is caught before calling the server', (tester) async {
    final api = FakeApi();
    await pumpApp(tester, api);
    await tester.enterText(find.byKey(const Key('phone')), '12345');
    await tester.tap(find.byKey(const Key('continue')));
    await tester.pump();
    expect(find.text('Enter your 10-digit mobile number'), findsOneWidget);
    expect(api.calls, isEmpty);
  });

  testWidgets('matching consent is required before continuing', (tester) async {
    final api = FakeApi();
    await pumpApp(tester, api, token: 'tok');
    final button = find.byKey(const Key('consent_continue'));
    expect(tester.widget<FilledButton>(button).onPressed, isNull);
    await tester.tap(find.byKey(const Key('consent_matching')));
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(api.calls, containsAll(['consent:donor_matching:true', 'consent:push_notifications:true']));
    expect(find.text('Become a donor'), findsOneWidget);
  });

  testWidgets('donor home shows eligibility and the request inbox; accepting reveals bank phone', (tester) async {
    final api = FakeApi()
      ..meJson['name'] = 'Asha'
      ..meJson['consents'] = {'donor_matching': true, 'push_notifications': false}
      ..meJson['donor_profile'] = FakeApi.donorProfile(eligible: false)
      ..inbox = [
        {
          'contact_id': 7, 'status': 'notified', 'request_status': 'open', 'blood_group': 'O-', 'urgency': 'critical',
          'units_needed': 2, 'note': null, 'distance_km': 2.4, 'notified_at': '2026-11-28T10:00:00+00:00',
          'expires_at': '2026-11-30T10:00:00+00:00',
          'bank': {'name': 'City Blood Centre', 'city': 'Hyderabad', 'lat': 17.4, 'lon': 78.5, 'phone': null},
        }
      ];
    await pumpApp(tester, api, token: 'tok');
    expect(find.text('Hi Asha'), findsOneWidget);
    expect(find.text('Not eligible to donate yet'), findsOneWidget);
    expect(find.textContaining('Eligible again on 29 Aug 2026'), findsOneWidget);

    await tester.tap(find.text('Requests'));
    await tester.pumpAndSettle();
    expect(find.text('O- needed'), findsOneWidget);
    expect(find.text('Shortage'), findsOneWidget); // critical urgency shown with icon + word
    await tester.tap(find.byKey(const Key('accept_7')));
    await tester.pumpAndSettle();
    expect(api.calls, contains('respond:7:true'));
    expect(find.text('You accepted'), findsOneWidget);
    expect(find.byTooltip('Call blood bank'), findsOneWidget);
  });

  testWidgets('availability switch calls the server', (tester) async {
    final api = FakeApi()
      ..meJson['consents'] = {'donor_matching': true, 'push_notifications': false}
      ..meJson['donor_profile'] = FakeApi.donorProfile();
    await pumpApp(tester, api, token: 'tok');
    await tester.tap(find.byKey(const Key('available')));
    await tester.pumpAndSettle();
    expect(api.calls, contains('availability:false'));
  });

  testWidgets('deleting the account asks for confirmation then signs out', (tester) async {
    final api = FakeApi()
      ..meJson['consents'] = {'donor_matching': true, 'push_notifications': false}
      ..meJson['donor_profile'] = FakeApi.donorProfile();
    await pumpApp(tester, api, token: 'tok');
    await tester.tap(find.text('Account'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('delete_account')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(api.calls, isNot(contains('delete')));
    await tester.tap(find.byKey(const Key('delete_account')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete'));
    await tester.pumpAndSettle();
    expect(api.calls, contains('delete'));
    expect(find.text('Send code'), findsOneWidget);
  });

  testWidgets('staff see stock by group and record a donation', (tester) async {
    tester.view.physicalSize = const Size(1200, 2000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final api = FakeApi()
      ..meJson['role'] = 'staff'
      ..meJson['bank'] = {'id': 'b1', 'name': 'City Blood Centre'};
    await pumpApp(tester, api, token: 'tok');
    for (final g in ['O+', 'O-', 'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-']) {
      expect(find.byKey(Key('group_$g')), findsOneWidget);
    }
    expect(find.text('Shortage'), findsOneWidget);
    expect(find.text('Watch'), findsOneWidget);
    await tester.tap(find.byKey(const Key('group_A+')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('units_plus')));
    await tester.tap(find.byKey(const Key('units_plus')));
    await tester.pump();
    expect(find.text('3 units'), findsOneWidget);
    await tester.tap(find.byKey(const Key('save_stock')));
    await tester.pumpAndSettle();
    expect(api.calls, contains('stock:donations'));
    expect(api.lastStockBody, {'blood_group': 'A+', 'units': 3});
  });

  testWidgets('staff create a donor request', (tester) async {
    tester.view.physicalSize = const Size(1200, 2000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final api = FakeApi()
      ..meJson['role'] = 'staff'
      ..meJson['bank'] = {'id': 'b1', 'name': 'City Blood Centre'};
    await pumpApp(tester, api, token: 'tok');
    await tester.tap(find.text('Requests'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('new_request')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ChoiceChip, 'B-'));
    await tester.tap(find.byKey(const Key('send_request')));
    await tester.pumpAndSettle();
    expect(api.lastRequestBody!['blood_group'], 'B-');
    expect(api.lastRequestBody!['urgency'], isNull); // automatic from current risk
    expect(find.text('10 donors notified.'), findsOneWidget);
  });

  testWidgets('risk levels always show a word, not just a colour', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Row(children: [
      LevelChip('ok'), LevelChip('watch'), LevelChip('high'), LevelChip('shortage'),
    ])));
    for (final w in ['OK', 'Watch', 'High risk', 'Shortage']) {
      expect(find.text(w), findsOneWidget);
    }
  });
}
