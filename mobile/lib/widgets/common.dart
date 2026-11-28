import 'package:material_ui/material_ui.dart';

import '../api/api.dart';

/// Risk levels use the reserved status colours, always paired with an icon and a word.
class LevelStyle {
  const LevelStyle(this.label, this.color, this.onColor, this.icon);
  final String label;
  final Color color;
  final Color onColor;
  final IconData icon;

  static const _styles = {
    'ok': LevelStyle('OK', Color(0xFF0AAC23), Colors.white, Icons.check_circle),
    'watch': LevelStyle('Watch', Color(0xFFFBB315), Color(0xFF0B0B0B), Icons.visibility),
    'high': LevelStyle('High risk', Color(0xFFF18A59), Color(0xFF0B0B0B), Icons.warning_amber_rounded),
    'shortage': LevelStyle('Shortage', Color(0xFFDC3C3D), Colors.white, Icons.error),
  };

  static LevelStyle of(String? level) => _styles[level] ?? _styles['ok']!;
}

class LevelChip extends StatelessWidget {
  const LevelChip(this.level, {super.key});
  final String? level;

  @override
  Widget build(BuildContext context) {
    final s = LevelStyle.of(level);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(color: s.color, borderRadius: BorderRadius.circular(12)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(s.icon, size: 14, color: s.onColor),
        const SizedBox(width: 4),
        Text(s.label, style: TextStyle(color: s.onColor, fontWeight: FontWeight.w600, fontSize: 12)),
      ]),
    );
  }
}

String errorText(Object e) => e is ApiException ? e.message : 'Something went wrong. Please try again.';

void showError(BuildContext context, Object e) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
}

void showInfo(BuildContext context, String msg) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.text});
  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Icon(icon, size: 48, color: Theme.of(context).colorScheme.outline),
            const SizedBox(height: 12),
            Text(text, textAlign: TextAlign.center, style: Theme.of(context).textTheme.bodyLarge),
          ]),
        ),
      );
}

/// Loads data once, shows a spinner / error with retry, and supports pull-to-refresh.
class AsyncView<T> extends StatefulWidget {
  const AsyncView({super.key, required this.load, required this.builder, this.reloadToken});
  final Future<T> Function() load;
  final Widget Function(BuildContext, T, Future<void> Function()) builder;
  final Object? reloadToken;

  @override
  State<AsyncView<T>> createState() => _AsyncViewState<T>();
}

class _AsyncViewState<T> extends State<AsyncView<T>> {
  T? data;
  Object? error;
  bool busy = true;

  @override
  void initState() {
    super.initState();
    reload();
  }

  @override
  void didUpdateWidget(covariant AsyncView<T> old) {
    super.didUpdateWidget(old);
    if (old.reloadToken != widget.reloadToken) reload();
  }

  Future<void> reload() async {
    setState(() => busy = data == null);
    try {
      final d = await widget.load();
      if (mounted) {
        setState(() {
          data = d;
          error = null;
          busy = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          error = e;
          busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (busy && data == null) return const Center(child: CircularProgressIndicator());
    if (error != null && data == null) {
      return Center(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(padding: const EdgeInsets.all(16), child: Text(errorText(error!), textAlign: TextAlign.center)),
          FilledButton(onPressed: reload, child: const Text('Try again')),
        ]),
      );
    }
    return RefreshIndicator(onRefresh: reload, child: widget.builder(context, data as T, reload));
  }
}
