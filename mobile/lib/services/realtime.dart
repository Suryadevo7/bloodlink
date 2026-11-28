import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import '../api/api.dart';

/// Live updates from the server (risk changes, request responses). Reconnects with backoff.
class Realtime {
  Realtime(this.api);
  final BloodlinkApi api;
  final _events = StreamController<Json>.broadcast();
  WebSocketChannel? _ch;
  Timer? _retry;
  int _attempt = 0;
  bool _closed = false;

  Stream<Json> get events => _events.stream;

  void connect() {
    _closed = false;
    if (api.token == null) return;
    try {
      _ch = WebSocketChannel.connect(api.websocketUri());
      _ch!.stream.listen((msg) {
        _attempt = 0;
        final m = jsonDecode(msg as String);
        if (m is Map<String, dynamic>) _events.add(m);
      }, onDone: _scheduleReconnect, onError: (_) => _scheduleReconnect(), cancelOnError: true);
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void _scheduleReconnect() {
    if (_closed) return;
    _retry?.cancel();
    final secs = [1, 2, 5, 10, 30][_attempt.clamp(0, 4)];
    _attempt++;
    _retry = Timer(Duration(seconds: secs), connect);
  }

  void close() {
    _closed = true;
    _retry?.cancel();
    _ch?.sink.close();
  }
}
