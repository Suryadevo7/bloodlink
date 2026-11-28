import 'dart:async';

import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../api/api.dart';
import '../../config.dart';
import '../../services/realtime.dart';
import '../../state/session.dart';
import '../../widgets/common.dart';

class StaffHome extends StatefulWidget {
  const StaffHome({super.key, required this.session, this.realtime, this.bankId, this.title});
  final Session session;
  final Realtime? realtime;
  final String? bankId; // admins pass the bank they are viewing
  final String? title;

  @override
  State<StaffHome> createState() => _StaffHomeState();
}

class _StaffHomeState extends State<StaffHome> {
  int _tab = 0;
  int _reload = 0;
  StreamSubscription<Json>? _sub;

  String get bankId => widget.bankId ?? widget.session.bankId!;

  @override
  void initState() {
    super.initState();
    _sub = widget.realtime?.events.listen((e) {
      final ev = e['event'] as String? ?? '';
      if (ev == 'risk.updated' || ev == 'request.updated') setState(() => _reload++);
    });
  }

  @override
  void dispose() {
    _sub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final api = widget.session.api;
    final pages = [
      StockTab(api: api, bankId: bankId, reloadToken: _reload),
      RequestsTab(api: api, bankId: bankId, reloadToken: _reload),
      CityTab(api: api, reloadToken: _reload),
    ];
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title ?? (widget.session.me?['bank']?['name'] as String? ?? 'Blood bank')),
        actions: [
          if (widget.bankId == null)
            IconButton(icon: const Icon(Icons.logout), tooltip: 'Sign out', onPressed: widget.session.signOut),
        ],
      ),
      body: pages[_tab],
      floatingActionButton: _tab == 1
          ? FloatingActionButton.extended(
              key: const Key('new_request'),
              icon: const Icon(Icons.campaign),
              label: const Text('Ask donors'),
              onPressed: () async {
                final created = await showModalBottomSheet<bool>(
                    context: context, isScrollControlled: true,
                    builder: (_) => NewRequestSheet(api: api, bankId: bankId));
                if (created == true) setState(() => _reload++);
              })
          : null,
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) => setState(() => _tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.inventory_2_outlined), label: 'Stock'),
          NavigationDestination(icon: Icon(Icons.campaign_outlined), label: 'Requests'),
          NavigationDestination(icon: Icon(Icons.location_city_outlined), label: 'City'),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- stock
class StockTab extends StatelessWidget {
  const StockTab({super.key, required this.api, required this.bankId, this.reloadToken});
  final BloodlinkApi api;
  final String bankId;
  final Object? reloadToken;

  @override
  Widget build(BuildContext context) {
    return AsyncView<Json>(
      reloadToken: reloadToken,
      load: () => api.bankStock(bankId),
      builder: (context, data, reload) {
        final groups = (data['groups'] as List).cast<Map>();
        final method = (data['bank'] as Map)['forecast_method'] as String;
        return ListView(padding: const EdgeInsets.all(8), children: [
          Padding(
            padding: const EdgeInsets.all(8),
            child: Text(method == 'model'
                ? '72-hour risk from the forecasting model, updated live with your stock entries.'
                : '72-hour risk from days of stock left (the forecasting model needs more history from your bank).',
                style: Theme.of(context).textTheme.bodySmall),
          ),
          GridView.count(
            crossAxisCount: MediaQuery.of(context).size.width > 700 ? 4 : 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            childAspectRatio: 1.25,
            children: [
              for (final g in groups)
                _GroupCard(item: g.cast(), onTap: () async {
                  final changed = await showModalBottomSheet<bool>(
                      context: context, isScrollControlled: true,
                      builder: (_) => StockEntrySheet(api: api, bankId: bankId, group: g['blood_group'] as String));
                  if (changed == true) await reload();
                }),
            ],
          ),
        ]);
      },
    );
  }
}

class _GroupCard extends StatelessWidget {
  const _GroupCard({required this.item, required this.onTap});
  final Json item;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final risk = item['risk'] as num?;
    final dos = item['days_of_stock'] as num?;
    return Card(
      key: Key('group_${item['blood_group']}'),
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Text(item['blood_group'] as String, style: t.titleLarge),
              const Spacer(),
              LevelChip(item['level'] as String),
            ]),
            const Spacer(),
            Text('${item['stock']} unit${item['stock'] == 1 ? '' : 's'}', style: t.headlineSmall),
            Text('safe ${item['safe_level']} · target ${item['target_level']}', style: t.bodySmall),
            if ((item['expiring_3d'] as int) > 0) Text('${item['expiring_3d']} expire in 3 days', style: t.bodySmall),
            Text(risk != null ? 'risk ${(risk * 100).toStringAsFixed(0)}% (72h)' : (dos != null ? '${dos.toStringAsFixed(1)} days of stock' : ''),
                style: t.bodySmall),
          ]),
        ),
      ),
    );
  }
}

class StockEntrySheet extends StatefulWidget {
  const StockEntrySheet({super.key, required this.api, required this.bankId, required this.group});
  final BloodlinkApi api;
  final String bankId;
  final String group;

  @override
  State<StockEntrySheet> createState() => _StockEntrySheetState();
}

class _StockEntrySheetState extends State<StockEntrySheet> {
  String _kind = 'donations';
  int _units = 1;
  String _reason = 'damaged';
  final _donorPhone = TextEditingController();
  bool _busy = false;

  Future<void> _save() async {
    setState(() => _busy = true);
    try {
      final body = <String, dynamic>{'blood_group': widget.group, 'units': _units};
      if (_kind == 'donations' && _donorPhone.text.trim().isNotEmpty) body['donor_phone'] = _donorPhone.text.trim();
      if (_kind == 'discards') body['reason'] = _reason;
      final r = await widget.api.recordStock(widget.bankId, _kind, body);
      if (!mounted) return;
      if (_kind == 'usage' && (r['unmet'] as int? ?? 0) > 0) {
        showInfo(context, 'Only ${r['served']} issued: ${r['unmet']} units could not be supplied.');
      }
      Navigator.pop(context, true);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('${widget.group} stock', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'donations', label: Text('Received'), icon: Icon(Icons.add)),
            ButtonSegment(value: 'usage', label: Text('Issued'), icon: Icon(Icons.remove)),
            ButtonSegment(value: 'discards', label: Text('Discarded'), icon: Icon(Icons.delete_outline)),
          ],
          selected: {_kind},
          onSelectionChanged: (s) => setState(() => _kind = s.first),
        ),
        const SizedBox(height: 16),
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          IconButton.filledTonal(onPressed: _units > 1 ? () => setState(() => _units--) : null, icon: const Icon(Icons.remove)),
          Padding(padding: const EdgeInsets.symmetric(horizontal: 24),
              child: Text('$_units unit${_units == 1 ? '' : 's'}', key: const Key('units'),
                  style: Theme.of(context).textTheme.headlineSmall)),
          IconButton.filledTonal(key: const Key('units_plus'), onPressed: () => setState(() => _units++), icon: const Icon(Icons.add)),
        ]),
        if (_kind == 'donations') ...[
          const SizedBox(height: 12),
          TextField(controller: _donorPhone, keyboardType: TextInputType.phone,
              decoration: const InputDecoration(labelText: "Registered donor's mobile (optional)",
                  helperText: 'Updates their eligibility and verifies their blood group', border: OutlineInputBorder())),
        ],
        if (_kind == 'discards') ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _reason,
            decoration: const InputDecoration(labelText: 'Reason', border: OutlineInputBorder()),
            items: const [
              DropdownMenuItem(value: 'tti_reactive', child: Text('Reactive in infection screening')),
              DropdownMenuItem(value: 'damaged', child: Text('Damaged bag')),
              DropdownMenuItem(value: 'quality', child: Text('Failed quality check')),
              DropdownMenuItem(value: 'other', child: Text('Other')),
            ],
            onChanged: (v) => setState(() => _reason = v!),
          ),
        ],
        const SizedBox(height: 16),
        FilledButton(key: const Key('save_stock'), onPressed: _busy ? null : _save,
            child: Padding(padding: const EdgeInsets.all(12), child: Text(_busy ? 'Saving…' : 'Save'))),
      ]),
    );
  }
}

// ---------------------------------------------------------------- requests
class RequestsTab extends StatelessWidget {
  const RequestsTab({super.key, required this.api, required this.bankId, this.reloadToken});
  final BloodlinkApi api;
  final String bankId;
  final Object? reloadToken;

  @override
  Widget build(BuildContext context) {
    return AsyncView<List<dynamic>>(
      reloadToken: reloadToken,
      load: () => api.listRequests(bankId),
      builder: (context, items, reload) {
        if (items.isEmpty) {
          return ListView(children: const [
            SizedBox(height: 80),
            EmptyState(icon: Icons.campaign_outlined, text: 'No donor requests yet. Tap "Ask donors" when a group runs low.'),
          ]);
        }
        return ListView.builder(
          padding: const EdgeInsets.only(bottom: 88),
          itemCount: items.length,
          itemBuilder: (context, i) {
            final r = (items[i] as Map).cast<String, dynamic>();
            final c = (r['counts'] as Map).cast<String, dynamic>();
            return ListTile(
              leading: CircleAvatar(child: Text(r['blood_group'] as String)),
              title: Text('${r['units_needed']} units · ${r['urgency']} · ${r['status']}'),
              subtitle: Text('${c['accepted']} accepted · ${c['donated']} donated · ${c['notified']} waiting · '
                  '${c['declined']} declined\n${DateFormat('d MMM, h:mm a').format(DateTime.parse(r['created_at'] as String).toLocal())}'),
              isThreeLine: true,
              onTap: () async {
                await Navigator.of(context).push(MaterialPageRoute<void>(
                    builder: (_) => RequestDetail(api: api, bankId: bankId, requestId: r['id'] as String)));
                await reload();
              },
            );
          },
        );
      },
    );
  }
}

class NewRequestSheet extends StatefulWidget {
  const NewRequestSheet({super.key, required this.api, required this.bankId});
  final BloodlinkApi api;
  final String bankId;

  @override
  State<NewRequestSheet> createState() => _NewRequestSheetState();
}

class _NewRequestSheetState extends State<NewRequestSheet> {
  String _group = 'O+';
  int _units = 2;
  String? _urgency; // null = decide from current risk
  final _note = TextEditingController();
  bool _busy = false;

  Future<void> _send() async {
    setState(() => _busy = true);
    try {
      final r = await widget.api.createRequest(widget.bankId, {
        'blood_group': _group, 'units_needed': _units, 'urgency': _urgency, 'notify_count': 10,
        if (_note.text.trim().isNotEmpty) 'note': _note.text.trim(),
      });
      if (!mounted) return;
      final n = (r['contacts'] as List).length;
      showInfo(context, n == 0 ? 'No eligible donors found nearby right now.' : '$n donors notified.');
      Navigator.pop(context, true);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('Ask donors to come in', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 12),
        Wrap(spacing: 8, children: [
          for (final g in bloodGroups)
            ChoiceChip(label: Text(g), selected: _group == g, onSelected: (_) => setState(() => _group = g)),
        ]),
        const SizedBox(height: 12),
        Row(children: [
          const Text('Units needed'),
          const Spacer(),
          IconButton(onPressed: _units > 1 ? () => setState(() => _units--) : null, icon: const Icon(Icons.remove)),
          Text('$_units'),
          IconButton(onPressed: () => setState(() => _units++), icon: const Icon(Icons.add)),
        ]),
        DropdownButtonFormField<String?>(
          initialValue: _urgency,
          decoration: const InputDecoration(labelText: 'Urgency', border: OutlineInputBorder()),
          items: const [
            DropdownMenuItem(value: null, child: Text('Automatic (from current risk)')),
            DropdownMenuItem(value: 'critical', child: Text('Critical: needed today')),
            DropdownMenuItem(value: 'high', child: Text('High: within 1–2 days')),
            DropdownMenuItem(value: 'standard', child: Text('Standard: restocking')),
          ],
          onChanged: (v) => setState(() => _urgency = v),
        ),
        const SizedBox(height: 12),
        TextField(controller: _note, maxLength: 280,
            decoration: const InputDecoration(labelText: 'Note for donors (optional)', border: OutlineInputBorder())),
        FilledButton(key: const Key('send_request'), onPressed: _busy ? null : _send,
            child: Padding(padding: const EdgeInsets.all(12), child: Text(_busy ? 'Finding donors…' : 'Notify the best 10 donors'))),
      ]),
    );
  }
}

class RequestDetail extends StatefulWidget {
  const RequestDetail({super.key, required this.api, required this.bankId, required this.requestId});
  final BloodlinkApi api;
  final String bankId;
  final String requestId;

  @override
  State<RequestDetail> createState() => _RequestDetailState();
}

class _RequestDetailState extends State<RequestDetail> {
  int _reload = 0;

  Future<void> _act(Future<Object?> Function() f, [String? done]) async {
    try {
      await f();
      setState(() => _reload++);
      if (done != null && mounted) showInfo(context, done);
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = widget.api;
    return Scaffold(
      appBar: AppBar(title: const Text('Donor request')),
      body: AsyncView<Json>(
        reloadToken: _reload,
        load: () => api.getRequest(widget.bankId, widget.requestId),
        builder: (context, r, _) {
          final open = r['status'] == 'open';
          final contacts = (r['contacts'] as List).cast<Map>();
          return ListView(padding: const EdgeInsets.all(8), children: [
            ListTile(
              leading: CircleAvatar(child: Text(r['blood_group'] as String)),
              title: Text('${r['units_needed']} units · ${r['urgency']}'),
              subtitle: Text('Status: ${r['status']} · expires ${DateFormat('d MMM, h:mm a').format(DateTime.parse(r['expires_at'] as String).toLocal())}'),
            ),
            if (open)
              Wrap(spacing: 8, children: [
                OutlinedButton.icon(icon: const Icon(Icons.group_add), label: const Text('Notify 10 more'),
                    onPressed: () => _act(() => api.notifyMore(widget.bankId, widget.requestId, 10), 'More donors notified')),
                OutlinedButton.icon(icon: const Icon(Icons.check), label: const Text('Mark fulfilled'),
                    onPressed: () => _act(() => api.closeRequest(widget.bankId, widget.requestId, 'fulfilled'))),
                TextButton(child: const Text('Cancel request'),
                    onPressed: () => _act(() => api.closeRequest(widget.bankId, widget.requestId, 'cancelled'))),
              ]),
            const Divider(),
            if (contacts.isEmpty) const EmptyState(icon: Icons.person_search, text: 'No eligible donors found nearby.'),
            for (final c in contacts)
              ListTile(
                leading: CircleAvatar(child: Text('${c['rank']}')),
                title: Text('${c['donor']} · ${c['blood_group']} · ${c['distance_km']} km'),
                subtitle: Text('${c['status']} · likely to respond ${((c['p_response'] as num) * 100).toStringAsFixed(0)}%'
                    '${c['phone'] != null ? '\n${c['phone']}' : ''}'),
                isThreeLine: c['phone'] != null,
                trailing: c['status'] == 'accepted'
                    ? Row(mainAxisSize: MainAxisSize.min, children: [
                        IconButton(icon: const Icon(Icons.call), tooltip: 'Call',
                            onPressed: () => launchUrl(Uri.parse('tel:${c['phone']}'))),
                        PopupMenuButton<String>(
                          onSelected: (o) => _act(() => api.recordOutcome(widget.bankId, widget.requestId, c['contact_id'] as int, o),
                              o == 'donated' ? 'Donation recorded: stock +1' : 'Marked as not attended'),
                          itemBuilder: (_) => const [
                            PopupMenuItem(value: 'donated', child: Text('Donated')),
                            PopupMenuItem(value: 'no_show', child: Text('Did not come')),
                          ],
                        ),
                      ])
                    : null,
              ),
          ]);
        },
      ),
    );
  }
}

// ---------------------------------------------------------------- city
class CityTab extends StatelessWidget {
  const CityTab({super.key, required this.api, this.reloadToken});
  final BloodlinkApi api;
  final Object? reloadToken;

  static const _order = {'shortage': 0, 'high': 1, 'watch': 2, 'ok': 3};

  @override
  Widget build(BuildContext context) {
    return AsyncView<Json>(
      reloadToken: reloadToken,
      load: api.cityRisk,
      builder: (context, data, _) {
        final items = (data['items'] as List).cast<Map>().toList()
          ..sort((a, b) => _order[a['level']]!.compareTo(_order[b['level']]!));
        final s = (data['summary'] as Map).cast<String, dynamic>();
        return ListView(children: [
          Padding(
            padding: const EdgeInsets.all(12),
            child: Wrap(spacing: 8, runSpacing: 8, children: [
              for (final l in ['shortage', 'high', 'watch', 'ok'])
                Row(mainAxisSize: MainAxisSize.min, children: [LevelChip(l), Text(' ${s[l]}')]),
            ]),
          ),
          for (final it in items.where((x) => x['level'] != 'ok'))
            ListTile(
              dense: true,
              leading: LevelChip(it['level'] as String),
              title: Text('${it['bank_name']} · ${it['blood_group']}'),
              subtitle: Text('${it['stock']} units (safe ${it['safe_level']})'),
            ),
        ]);
      },
    );
  }
}
