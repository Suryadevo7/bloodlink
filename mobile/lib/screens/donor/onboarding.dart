import 'package:geolocator/geolocator.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../config.dart';
import '../../services/push.dart';
import '../../state/session.dart';
import '../../widgets/common.dart';

/// Consent first (DPDP Act 2023), then the donor profile. Also used to edit the profile later.
class ConsentScreen extends StatefulWidget {
  const ConsentScreen({super.key, required this.session});
  final Session session;

  @override
  State<ConsentScreen> createState() => _ConsentScreenState();
}

class _ConsentScreenState extends State<ConsentScreen> {
  bool _matching = false;
  bool _push = true;
  bool _busy = false;

  Future<void> _submit(String version) async {
    setState(() => _busy = true);
    try {
      await widget.session.api.setConsent('donor_matching', true, version);
      await widget.session.api.setConsent('push_notifications', _push, version);
      await widget.session.refresh();
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Your consent'), actions: [
        TextButton(onPressed: widget.session.signOut, child: const Text('Sign out')),
      ]),
      body: AsyncView(
        load: widget.session.api.consentPurposes,
        builder: (context, data, _) {
          final purposes = (data['purposes'] as Map).cast<String, dynamic>();
          final version = data['policy_version'] as String;
          return ListView(padding: const EdgeInsets.all(16), children: [
            Text('bloodlink connects you with blood banks near you when your blood group is needed. '
                'Before we store anything, please choose what you agree to.',
                style: Theme.of(context).textTheme.bodyLarge),
            const SizedBox(height: 16),
            CheckboxListTile(
              key: const Key('consent_matching'),
              value: _matching,
              onChanged: (v) => setState(() => _matching = v ?? false),
              title: const Text('Donor matching (required)'),
              subtitle: Text(purposes['donor_matching'] as String),
            ),
            CheckboxListTile(
              value: _push,
              onChanged: (v) => setState(() => _push = v ?? false),
              title: const Text('Notifications (optional)'),
              subtitle: Text(purposes['push_notifications'] as String),
            ),
            const SizedBox(height: 8),
            Text('Your phone number is shared with a blood bank only after you accept its request. '
                'You can withdraw consent, download your data or delete your account at any time.',
                style: Theme.of(context).textTheme.bodySmall),
            TextButton(
              onPressed: () => launchUrl(Uri.parse(AppConfig.privacyPolicyUrl)),
              child: Text('Read the privacy policy (version $version)'),
            ),
            const SizedBox(height: 8),
            FilledButton(
              key: const Key('consent_continue'),
              onPressed: _busy || !_matching ? null : () => _submit(version),
              child: const Padding(padding: EdgeInsets.all(12), child: Text('Agree and continue')),
            ),
          ]);
        },
      ),
    );
  }
}

/// Approximate locations for people who prefer not to share GPS.
const cities = {
  'Hyderabad': [17.39, 78.49], 'Bengaluru': [12.97, 77.59], 'Chennai': [13.08, 80.27], 'Mumbai': [19.08, 72.88],
  'Delhi': [28.61, 77.21], 'Kolkata': [22.57, 88.36], 'Pune': [18.52, 73.86], 'Ahmedabad': [23.02, 72.57],
  'Jaipur': [26.91, 75.79], 'Lucknow': [26.85, 80.95], 'Visakhapatnam': [17.69, 83.22], 'Kochi': [9.93, 76.27],
};

class DonorProfileScreen extends StatefulWidget {
  const DonorProfileScreen({super.key, required this.session, this.editing = false});
  final Session session;
  final bool editing;

  @override
  State<DonorProfileScreen> createState() => _DonorProfileScreenState();
}

class _DonorProfileScreenState extends State<DonorProfileScreen> {
  final _name = TextEditingController();
  String? _group;
  String? _sex;
  DateTime? _dob;
  DateTime? _lastDonation;
  double? _lat;
  double? _lon;
  String _locationLabel = 'Not set';
  bool _busy = false;
  final _fmt = DateFormat('d MMM yyyy');

  @override
  void initState() {
    super.initState();
    final p = widget.session.donorProfile;
    _name.text = (widget.session.me?['name'] ?? '') as String;
    if (p != null) {
      _group = p['blood_group'] as String;
      _sex = p['sex'] as String;
      _dob = DateTime.parse(p['date_of_birth'] as String);
      _lastDonation = p['last_donation_date'] == null ? null : DateTime.parse(p['last_donation_date'] as String);
      _lat = (p['lat'] as num).toDouble();
      _lon = (p['lon'] as num).toDouble();
      _locationLabel = 'Saved area';
    }
  }

  Future<void> _useGps() async {
    try {
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        if (mounted) showInfo(context, 'Location permission denied. Choose your city instead.');
        return;
      }
      final pos = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.low));
      setState(() {
        _lat = pos.latitude;
        _lon = pos.longitude;
        _locationLabel = 'Current area (approximate)';
      });
    } catch (e) {
      if (mounted) showInfo(context, 'Could not get your location. Choose your city instead.');
    }
  }

  Future<DateTime?> _pickDate(DateTime initial, DateTime first, DateTime last) =>
      showDatePicker(context: context, initialDate: initial, firstDate: first, lastDate: last);

  Future<void> _save() async {
    if (_name.text.trim().isEmpty || _group == null || _sex == null || _dob == null || _lat == null) {
      showInfo(context, 'Please fill in name, blood group, sex, date of birth and area');
      return;
    }
    setState(() => _busy = true);
    try {
      String d(DateTime x) => DateFormat('yyyy-MM-dd').format(x);
      await widget.session.api.saveDonorProfile({
        'name': _name.text.trim(), 'blood_group': _group, 'sex': _sex, 'date_of_birth': d(_dob!),
        'lat': _lat, 'lon': _lon, 'last_donation_date': _lastDonation == null ? null : d(_lastDonation!),
        'available': (widget.session.donorProfile?['available'] ?? true) as bool,
      });
      final consents = (widget.session.me?['consents'] as Map?) ?? {};
      if (consents['push_notifications'] == true) {
        await PushService.register(widget.session.api);
      }
      await widget.session.refresh();
      if (widget.editing && mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    return Scaffold(
      appBar: AppBar(title: Text(widget.editing ? 'Edit profile' : 'Become a donor')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        TextField(key: const Key('name'), controller: _name,
            decoration: const InputDecoration(labelText: 'Full name', border: OutlineInputBorder())),
        const SizedBox(height: 16),
        Text('Blood group', style: Theme.of(context).textTheme.titleSmall),
        Wrap(spacing: 8, children: [
          for (final g in bloodGroups)
            ChoiceChip(label: Text(g), selected: _group == g, onSelected: (_) => setState(() => _group = g)),
        ]),
        const SizedBox(height: 16),
        Text('Sex (decides the gap between donations: 90 days for men, 120 for women)',
            style: Theme.of(context).textTheme.titleSmall),
        Wrap(spacing: 8, children: [
          for (final s in const [['male', 'Male'], ['female', 'Female'], ['other', 'Other']])
            ChoiceChip(label: Text(s[1]), selected: _sex == s[0], onSelected: (_) => setState(() => _sex = s[0])),
        ]),
        const SizedBox(height: 8),
        ListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Date of birth'),
          subtitle: Text(_dob == null ? 'Not set' : _fmt.format(_dob!)),
          trailing: const Icon(Icons.calendar_today),
          onTap: () async {
            final v = await _pickDate(_dob ?? DateTime(now.year - 25), DateTime(now.year - 80), now);
            if (v != null) setState(() => _dob = v);
          },
        ),
        ListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Last whole-blood donation'),
          subtitle: Text(_lastDonation == null ? 'Never / not sure' : _fmt.format(_lastDonation!)),
          trailing: const Icon(Icons.calendar_today),
          onTap: () async {
            final v = await _pickDate(_lastDonation ?? now, DateTime(now.year - 10), now);
            if (v != null) setState(() => _lastDonation = v);
          },
        ),
        const Divider(),
        Text('Your area', style: Theme.of(context).textTheme.titleSmall),
        Text('Stored only to about 1 km, never your exact address. $_locationLabel',
            style: Theme.of(context).textTheme.bodySmall),
        const SizedBox(height: 8),
        Row(children: [
          OutlinedButton.icon(onPressed: _useGps, icon: const Icon(Icons.my_location), label: const Text('Use my location')),
          const SizedBox(width: 8),
          Expanded(
            child: DropdownButtonFormField<String>(
              key: const Key('city'),
              decoration: const InputDecoration(labelText: 'or city', border: OutlineInputBorder()),
              items: [for (final c in cities.keys) DropdownMenuItem(value: c, child: Text(c))],
              onChanged: (c) => setState(() {
                _lat = cities[c]![0];
                _lon = cities[c]![1];
                _locationLabel = c!;
              }),
            ),
          ),
        ]),
        const SizedBox(height: 24),
        FilledButton(
          key: const Key('save_profile'),
          onPressed: _busy ? null : _save,
          child: Padding(padding: const EdgeInsets.all(12), child: Text(_busy ? 'Saving…' : 'Save')),
        ),
        if (!widget.editing)
          TextButton(onPressed: widget.session.signOut, child: const Text('Sign out')),
      ]),
    );
  }
}
