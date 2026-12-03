import 'dart:async';
import 'dart:math';
import 'package:flutter/foundation.dart';
import '../api/api_client.dart';

/// Origami Intelligence (ADR-011): the farm server's analysis of its own
/// records. Every number in it was computed by the server's services; a
/// language model, when the farm runs one, only words them and its text is
/// checked against the records first.
///
/// Offline: the workspace and the panels show what was last downloaded,
/// with its age; a question cannot be asked (it needs the server's records
/// now), and records still waiting in the outbox are not in any answer.
class IntelligenceProvider extends ChangeNotifier {
  IntelligenceProvider({required ApiClient apiClient}) : _api = apiClient {
    // Online or not decides whether a question can be asked: follow it.
    _api.monitor.addListener(notifyListeners);
  }

  @override
  void dispose() {
    _api.monitor.removeListener(notifyListeners);
    super.dispose();
  }

  final ApiClient _api;
  Map<String, dynamic>? workspace;
  String? workspaceError;
  bool loading = false;
  Map<String, dynamic>? status;

  bool get online => _api.online && !_api.standalone;

  /// The bundled demo farm: there is no server to ask.
  bool get demo => _api.standalone;

  Future<void> loadWorkspace() async {
    loading = true;
    notifyListeners();
    try {
      workspace = Map<String, dynamic>.from(await _api.get('/intelligence/insights') as Map);
      workspaceError = null;
    } on ApiException catch (e) {
      workspaceError = e.message;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<void> loadStatus() async {
    try {
      status = Map<String, dynamic>.from(await _api.get('/intelligence/status') as Map);
      notifyListeners();
    } on ApiException {
      status = null;
    }
  }

  /// The panel on a module's or an animal's page: `milk`, `feed` or `animal/<id>`.
  Future<Map<String, dynamic>?> context(String what) async {
    try {
      final body = await _api.get('/intelligence/context/$what');
      return body is Map ? Map<String, dynamic>.from(body) : null;
    } on ApiException {
      return null; // an older server, or offline with nothing downloaded: no panel
    }
  }

  Future<List<Map<String, dynamic>>> history() async {
    try {
      return [for (final r in await _api.get('/intelligence/ask') as List) Map<String, dynamic>.from(r as Map)];
    } on ApiException {
      return const [];
    }
  }

  static final _random = Random();

  /// Asks the server; the answer from the records comes back at once. The
  /// same `client_ref` sent again is the same question (a double tap).
  Future<Map<String, dynamic>> ask(String question, {String? language, String? contextType, String? contextId}) async {
    if (!online) throw ApiException(0, 'offline');
    final ref = 'ask-${DateTime.now().microsecondsSinceEpoch}-${_random.nextInt(1 << 30)}';
    final body = await _api.askNow('/intelligence/ask', body: {
      'question': question,
      'language': ?language,
      'context_type': ?contextType,
      'context_id': ?contextId,
      'client_ref': ref,
    });
    return Map<String, dynamic>.from(body as Map);
  }

  /// The same question again, until the model's wording is in (or refused).
  Future<Map<String, dynamic>> poll(String id) async =>
      Map<String, dynamic>.from(await _api.get('/intelligence/ask/$id') as Map);
}

/// How old a server analysis is, for "updated 2 h ago".
Duration ageOf(Map<String, dynamic>? payload, {DateTime? now}) {
  final at = DateTime.tryParse('${payload?['generated_at'] ?? ''}');
  if (at == null) return Duration.zero;
  return (now ?? DateTime.now().toUtc()).difference(at.toUtc());
}
