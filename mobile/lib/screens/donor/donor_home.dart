import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../api/api.dart';
import '../../config.dart';
import '../../services/realtime.dart';
import '../../state/session.dart';
import '../../widgets/common.dart';
import 'onboarding.dart';

class DonorHome extends StatefulWidget {
  const DonorHome({super.key, required this.session, this.realtime});
  final Session session;
  final Realtime? realtime;

  @override
  State<DonorHome> createState() => _DonorHomeState();
}

class _DonorHomeState extends State<DonorHome> {
  int _tab = 0;
  int _reload = 0;
  StreamSubscription<Json>? _sub;

  @override
  void initState() {
    super.initState();
    _sub = widget.realtime?.events.listen((e) {
      if ((e['event'] as String? ?? '').startsWith('request.')) setState(() => _reload++);
    });
  }

  @override
  void dispose() {
    _sub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      _StatusTab(session: widget.session),
      _InboxTab(session: widget.session, reloadToken: _reload),
      _AccountTab(session: widget.session),
    ];
    return Scaffold(
      appBar: AppBar(title: const Text('bloodlink')),
      body: pages[_tab],
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.favorite_outline), label: 'Status'),
          NavigationDestination(icon: Icon(Icons.notifications_outlined), label: 'Requests'),
          NavigationDestination(icon: Icon(Icons.person_outline), label: 'Account'),
        ],
      ),
    );
  }
}

class _StatusTab extends StatelessWidget {
  const _StatusTab({required this.session});
  final Session session;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: session,
      builder: (context, _) {
        final p = session.donorProfile!;
        final el = (p['eligibility'] as Map).cast<String, dynamic>();
        final eligible = el['eligible'] == true;
        final next = el['next_eligible_date'] as String?;
        final t = Theme.of(context).textTheme;
        return ListView(padding: const EdgeInsets.all(16), children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: Row(children: [
                CircleAvatar(
                  radius: 32,
                  backgroundColor: Theme.of(context).colorScheme.primary,
                  child: Text(p['blood_group'] as String,
                      style: t.titleLarge!.copyWith(color: Theme.of(context).colorScheme.onPrimary)),
                ),
                const SizedBox(width: 16),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Hi ${session.me?['name'] ?? ''}', style: t.titleLarge),
                    Text(p['group_verified'] == true ? 'Blood group verified by a blood bank'
                        : 'Blood group not yet verified by a blood bank', style: t.bodySmall),
                  ]),
                ),
              ]),
            ),
          ),
          Card(
            child: ListTile(
              leading: Icon(eligible ? Icons.check_circle : Icons.hourglass_top,
                  color: eligible ? const Color(0xFF0AAC23) : Theme.of(context).colorScheme.outline),
              title: Text(eligible ? 'You can donate now' : 'Not eligible to donate yet'),
              subtitle: Text(eligible
                  ? 'Blood banks near you may send you requests.'
                  : '${el['reason'] ?? ''}${next != null ? '\nEligible again on ${DateFormat('d MMM yyyy').format(DateTime.parse(next))}' : ''}'),
            ),
          ),
          Card(
            child: SwitchListTile(
              key: const Key('available'),
              value: p['available'] == true,
              title: const Text('Available for requests'),
              subtitle: const Text('Turn off when you are travelling, unwell or busy.'),
              onChanged: (v) async {
                try {
                  await session.api.setAvailability(v);
                  await session.refresh();
                } catch (e) {
                  if (context.mounted) showError(context, e);
                }
              },
            ),
          ),
          if (p['push_enabled'] != true)
            const Card(
              child: ListTile(
                leading: Icon(Icons.notifications_off_outlined),
                title: Text('Notifications are off'),
                subtitle: Text('You will still see requests in the Requests tab. Check it when you can.'),
              ),
            ),
        ]);
      },
    );
  }
}

class _InboxTab extends StatelessWidget {
  const _InboxTab({required this.session, this.reloadToken});
  final Session session;
  final Object? reloadToken;

  @override
  Widget build(BuildContext context) {
    return AsyncView<List<dynamic>>(
      reloadToken: reloadToken,
      load: session.api.myRequests,
      builder: (context, items, reload) {
        if (items.isEmpty) {
          return ListView(children: const [
            SizedBox(height: 80),
            EmptyState(icon: Icons.inbox_outlined, text: 'No requests yet. We will let you know when a blood bank near you needs your help.'),
          ]);
        }
        return ListView.builder(
          padding: const EdgeInsets.all(8),
          itemCount: items.length,
          itemBuilder: (context, i) => _RequestCard(session: session, item: (items[i] as Map).cast(), onChanged: reload),
        );
      },
    );
  }
}

class _RequestCard extends StatelessWidget {
  const _RequestCard({required this.session, required this.item, required this.onChanged});
  final Session session;
  final Json item;
  final Future<void> Function() onChanged;

  Future<void> _respond(BuildContext context, bool accept) async {
    try {
      await session.api.respond(item['contact_id'] as int, accept);
      await onChanged();
      if (context.mounted) showInfo(context, accept ? 'Thank you! The blood bank has your number now.' : 'Response sent.');
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bank = (item['bank'] as Map).cast<String, dynamic>();
    final status = item['status'] as String;
    final open = status == 'notified' && item['request_status'] == 'open';
    final urgency = item['urgency'] as String;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Text('${item['blood_group']} needed', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(width: 8),
            LevelChip(urgency == 'critical' ? 'shortage' : (urgency == 'high' ? 'high' : 'watch')),
            const Spacer(),
            Text('${item['distance_km']} km'),
          ]),
          const SizedBox(height: 4),
          Text(bank['name'] as String),
          if (item['note'] != null) Text(item['note'] as String, style: Theme.of(context).textTheme.bodySmall),
          Text('Sent ${DateFormat('d MMM, h:mm a').format(DateTime.parse(item['notified_at'] as String).toLocal())}',
              style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 8),
          if (open)
            Row(children: [
              FilledButton(key: Key('accept_${item['contact_id']}'), onPressed: () => _respond(context, true),
                  child: const Text("I can donate")),
              const SizedBox(width: 8),
              OutlinedButton(onPressed: () => _respond(context, false), child: const Text('Not this time')),
            ])
          else
            Row(children: [
              Chip(label: Text(_statusLabel(status, item['request_status'] as String))),
              const Spacer(),
              if (status == 'accepted' && bank['phone'] != null)
                IconButton(icon: const Icon(Icons.call), tooltip: 'Call blood bank',
                    onPressed: () => launchUrl(Uri.parse('tel:${bank['phone']}'))),
              if (status == 'accepted')
                IconButton(icon: const Icon(Icons.directions), tooltip: 'Directions',
                    onPressed: () => launchUrl(Uri.parse(
                        'https://www.google.com/maps/dir/?api=1&destination=${bank['lat']},${bank['lon']}'))),
            ]),
        ]),
      ),
    );
  }

  static String _statusLabel(String s, String req) => switch (s) {
        'accepted' => 'You accepted',
        'declined' => 'You declined',
        'donated' => 'Donated, thank you!',
        'no_show' => 'Marked as not attended',
        _ => req == 'fulfilled' ? 'No longer needed' : 'Closed',
      };
}

class _AccountTab extends StatelessWidget {
  const _AccountTab({required this.session});
  final Session session;

  Future<void> _export(BuildContext context) async {
    try {
      final data = await session.api.exportMyData();
      final text = const JsonEncoder.withIndent('  ').convert(data);
      if (!context.mounted) return;
      await showDialog<void>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('Your data'),
          content: SingleChildScrollView(child: SelectableText(text, style: const TextStyle(fontFamily: 'monospace', fontSize: 11))),
          actions: [
            TextButton(onPressed: () => Clipboard.setData(ClipboardData(text: text)), child: const Text('Copy')),
            TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close')),
          ],
        ),
      );
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  Future<void> _delete(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Delete your account?'),
        content: const Text('Your profile, consent and contact details are erased. '
            'Blood banks will no longer be able to contact you. This cannot be undone.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Delete')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await session.api.deleteMyAccount();
      await session.signOut();
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  Future<void> _withdraw(BuildContext context) async {
    try {
      final v = (await session.api.consentPurposes())['policy_version'] as String;
      await session.api.setConsent('donor_matching', false, v);
      await session.refresh();
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(children: [
      ListTile(
        leading: const Icon(Icons.edit_outlined),
        title: const Text('Edit profile'),
        onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) => DonorProfileScreen(session: session, editing: true))),
      ),
      ListTile(leading: const Icon(Icons.download_outlined), title: const Text('Download my data'), onTap: () => _export(context)),
      ListTile(
        leading: const Icon(Icons.privacy_tip_outlined),
        title: const Text('Privacy policy'),
        onTap: () => launchUrl(Uri.parse(AppConfig.privacyPolicyUrl)),
      ),
      ListTile(
        leading: const Icon(Icons.pause_circle_outline),
        title: const Text('Withdraw consent for matching'),
        subtitle: const Text('Stops all requests. You can give consent again later.'),
        onTap: () => _withdraw(context),
      ),
      ListTile(leading: const Icon(Icons.logout), title: const Text('Sign out'), onTap: session.signOut),
      const Divider(),
      ListTile(
        key: const Key('delete_account'),
        leading: Icon(Icons.delete_forever, color: Theme.of(context).colorScheme.error),
        title: Text('Delete my account', style: TextStyle(color: Theme.of(context).colorScheme.error)),
        onTap: () => _delete(context),
      ),
    ]);
  }
}
