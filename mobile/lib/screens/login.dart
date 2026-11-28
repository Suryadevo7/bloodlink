import 'package:material_ui/material_ui.dart';

import '../config.dart';
import '../state/session.dart';
import '../widgets/common.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.session});
  final Session session;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _phone = TextEditingController();
  final _code = TextEditingController();
  bool _codeSent = false;
  bool _busy = false;
  String? _devCode;

  Future<void> _send() async {
    final digits = _phone.text.replaceAll(RegExp(r'\D'), '');
    if (!RegExp(r'^[6-9]\d{9}$').hasMatch(digits.length > 10 ? digits.substring(digits.length - 10) : digits)) {
      showInfo(context, 'Enter your 10-digit mobile number');
      return;
    }
    setState(() => _busy = true);
    try {
      final r = await widget.session.api.requestOtp(_phone.text);
      setState(() {
        _codeSent = true;
        _devCode = r['dev_code'] as String?;
      });
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _verify() async {
    if (!RegExp(r'^\d{6}$').hasMatch(_code.text.trim())) {
      showInfo(context, 'Enter the 6-digit code from the SMS');
      return;
    }
    setState(() => _busy = true);
    try {
      final r = await widget.session.api.verifyOtp(_phone.text, _code.text.trim());
      await widget.session.signIn(r['access_token'] as String);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Icon(Icons.bloodtype, size: 64, color: Theme.of(context).colorScheme.primary),
                const SizedBox(height: 8),
                Text('bloodlink', textAlign: TextAlign.center, style: t.headlineMedium),
                const SizedBox(height: 4),
                Text('Blood when it is needed, donors before it runs out.',
                    textAlign: TextAlign.center, style: t.bodyMedium),
                const SizedBox(height: 32),
                if (!AppConfig.serverConfigured)
                  Card(
                    key: const Key('no_server'),
                    color: Theme.of(context).colorScheme.errorContainer,
                    child: const Padding(
                      padding: EdgeInsets.all(12),
                      child: Text('This build is not connected to a bloodlink server yet, so login codes cannot be '
                          'sent. Set the API_BASE_URL variable in GitHub and rebuild the app.'),
                    ),
                  ),
                const SizedBox(height: 12),
                TextField(
                  key: const Key('phone'),
                  controller: _phone,
                  enabled: !_codeSent,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                      labelText: 'Mobile number', prefixText: '+91 ', border: OutlineInputBorder()),
                ),
                if (_codeSent) ...[
                  const SizedBox(height: 16),
                  TextField(
                    key: const Key('code'),
                    controller: _code,
                    keyboardType: TextInputType.number,
                    maxLength: 6,
                    decoration: const InputDecoration(labelText: '6-digit code', border: OutlineInputBorder()),
                  ),
                  if (_devCode != null)
                    Text('Development server: your code is $_devCode', style: t.bodySmall),
                ],
                const SizedBox(height: 16),
                FilledButton(
                  key: const Key('continue'),
                  onPressed: _busy ? null : (_codeSent ? _verify : _send),
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Text(_busy ? 'Please wait…' : (_codeSent ? 'Verify and continue' : 'Send code')),
                  ),
                ),
                if (_codeSent)
                  TextButton(
                    onPressed: _busy
                        ? null
                        : () => setState(() {
                              _codeSent = false;
                              _code.clear();
                            }),
                    child: const Text('Change number'),
                  ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}
