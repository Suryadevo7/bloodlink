import 'package:material_ui/material_ui.dart';

import 'api/api.dart';
import 'app.dart';
import 'state/session.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final session = Session(HttpApi(), SecureTokenStore())..restore();
  runApp(BloodlinkApp(session: session));
}
