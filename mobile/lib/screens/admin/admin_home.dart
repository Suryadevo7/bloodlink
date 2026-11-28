import 'package:material_ui/material_ui.dart';

import '../../services/realtime.dart';
import '../../state/session.dart';
import '../../widgets/common.dart';
import '../staff/staff_home.dart';

class AdminHome extends StatefulWidget {
  const AdminHome({super.key, required this.session, this.realtime});
  final Session session;
  final Realtime? realtime;

  @override
  State<AdminHome> createState() => _AdminHomeState();
}

class _AdminHomeState extends State<AdminHome> {
  int _reload = 0;

  Future<void> _form(String title, List<(String, String)> fields, Future<Object?> Function(Map<String, String>) submit) async {
    final ctrls = {for (final f in fields) f.$1: TextEditingController()};
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            for (final f in fields)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: TextField(controller: ctrls[f.$1], decoration: InputDecoration(labelText: f.$2)),
              ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await submit({for (final e in ctrls.entries) e.key: e.value.text.trim()});
      setState(() => _reload++);
      if (mounted) showInfo(context, 'Saved');
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = widget.session.api;
    return Scaffold(
      appBar: AppBar(title: const Text('bloodlink admin'), actions: [
        IconButton(icon: const Icon(Icons.logout), onPressed: widget.session.signOut),
      ]),
      floatingActionButton: FloatingActionButton.extended(
        icon: const Icon(Icons.add_business),
        label: const Text('Add bank'),
        onPressed: () => _form('New blood bank', const [
          ('code', 'Code (e.g. HYD-001)'), ('name', 'Name'), ('city', 'City'), ('lat', 'Latitude'),
          ('lon', 'Longitude'), ('license_no', 'Licence number'), ('phone', 'Public phone'),
        ], (v) => api.createBank({
              'code': v['code'], 'name': v['name'], 'city': v['city'],
              'lat': double.tryParse(v['lat']!) ?? 0, 'lon': double.tryParse(v['lon']!) ?? 0,
              if (v['license_no']!.isNotEmpty) 'license_no': v['license_no'],
              if (v['phone']!.isNotEmpty) 'phone': v['phone'],
            })),
      ),
      body: AsyncView<List<dynamic>>(
        reloadToken: _reload,
        load: api.banks,
        builder: (context, banks, _) => ListView(padding: const EdgeInsets.only(bottom: 88), children: [
          for (final b in banks.cast<Map>())
            ListTile(
              leading: Icon(b['is_demo'] == true ? Icons.science_outlined : Icons.local_hospital_outlined),
              title: Text(b['name'] as String),
              subtitle: Text('${b['code']} · ${b['city']}'),
              trailing: IconButton(
                icon: const Icon(Icons.person_add_alt),
                tooltip: 'Add staff',
                onPressed: () => _form('Add staff to ${b['code']}', const [('phone', 'Work mobile'), ('name', 'Name')],
                    (v) => api.createStaff({'phone': v['phone'], 'name': v['name'], 'bank_id': b['id']})),
              ),
              onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(
                  builder: (_) => StaffHome(session: widget.session, realtime: widget.realtime,
                      bankId: b['id'] as String, title: b['name'] as String))),
            ),
        ]),
      ),
    );
  }
}

