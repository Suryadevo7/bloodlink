// Run with: flutter test --dart-define=API_BASE_URL=https://api.example.com test/no_server_test.dart
import 'package:bloodlink/config.dart';
import 'package:bloodlink/state/session.dart';
import 'package:bloodlink/app.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'fake_api.dart';

void main() {
  testWidgets('login screen warns when the build has no real server', (tester) async {
    final session = Session(FakeApi(), MemoryTokenStore());
    await session.restore();
    await tester.pumpWidget(BloodlinkApp(session: session, enableRealtime: false));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('no_server')), AppConfig.serverConfigured ? findsNothing : findsOneWidget);
  });
}
