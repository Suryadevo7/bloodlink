import 'package:material_ui/material_ui.dart';

import 'screens/admin/admin_home.dart';
import 'screens/donor/donor_home.dart';
import 'screens/donor/onboarding.dart';
import 'screens/login.dart';
import 'screens/staff/staff_home.dart';
import 'services/realtime.dart';
import 'state/session.dart';

class BloodlinkApp extends StatelessWidget {
  const BloodlinkApp({super.key, required this.session, this.enableRealtime = true});
  final Session session;
  final bool enableRealtime;

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFFB3261E);
    return MaterialApp(
      title: 'bloodlink',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: seed), useMaterial3: true),
      darkTheme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: seed, brightness: Brightness.dark), useMaterial3: true),
      home: _Root(session: session, enableRealtime: enableRealtime),
    );
  }
}

class _Root extends StatefulWidget {
  const _Root({required this.session, required this.enableRealtime});
  final Session session;
  final bool enableRealtime;

  @override
  State<_Root> createState() => _RootState();
}

class _RootState extends State<_Root> {
  Realtime? _rt;
  String? _connectedToken;

  @override
  void dispose() {
    _rt?.close();
    super.dispose();
  }

  Realtime? _realtime() {
    if (!widget.enableRealtime) return null;
    final token = widget.session.api.token;
    if (token != _connectedToken) {
      _rt?.close();
      _rt = token == null ? null : (Realtime(widget.session.api)..connect());
      _connectedToken = token;
    }
    return _rt;
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.session,
      builder: (context, _) {
        final s = widget.session;
        if (s.loading) return const Scaffold(body: Center(child: CircularProgressIndicator()));
        if (!s.signedIn) {
          _realtime();
          return LoginScreen(session: s);
        }
        final rt = _realtime();
        switch (s.role) {
          case 'admin':
            return AdminHome(session: s, realtime: rt);
          case 'staff':
            return StaffHome(session: s, realtime: rt);
          default:
            if (!s.hasMatchingConsent) return ConsentScreen(session: s);
            if (s.donorProfile == null) return DonorProfileScreen(session: s);
            return DonorHome(session: s, realtime: rt);
        }
      },
    );
  }
}
