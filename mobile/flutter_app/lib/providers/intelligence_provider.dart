import 'dart:async';
import 'dart:math';
import 'package:flutter/foundation.dart';
import '../api/api_client.dart';
import '../data/local/local_store.dart';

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

  /// What a formula would cost at prices or substitutions the manager types in (v0.8.31). A cost
  /// comparison only, worked out now and never kept offline: nothing on the farm changes, and a
  /// substitution is neither nutrient-checked nor approved for use. The server's refusal (a price
  /// that is not a number, a feed not allowed in this formula…) comes back as an [ApiException].
  Future<Map<String, dynamic>> scenario(String formulaVersionId,
      {Map<String, String> prices = const {}, Map<String, String> substitutes = const {}}) async {
    if (!online) throw ApiException(0, 'offline');
    final body = await _api.readNow('/intelligence/dairy/scenario', query: {
      'formula_version_id': formulaVersionId,
      if (prices.isNotEmpty) 'price': [for (final e in prices.entries) '${e.key}:${e.value}'],
      if (substitutes.isNotEmpty) 'substitute': [for (final e in substitutes.entries) '${e.key}:${e.value}'],
    });
    return Map<String, dynamic>.from(body as Map);
  }

  /// The farm's and groups' milking schedules: which milkings make a complete cow-day, from which date.
  Future<Map<String, dynamic>> milkingSchedules() async =>
      Map<String, dynamic>.from(await _api.get('/production/milking-schedules') as Map);

  /// From [from], the farm (or [groupId]) is milked at [sessions]. A setting, not a milk record: the
  /// server checks the manager's right, closes the schedule before and audits the change.
  Future<Map<String, dynamic>> setMilkingSchedule(List<String> sessions, DateTime from, {String? groupId, String? note}) async {
    if (!online) throw ApiException(0, 'offline');
    final body = await _api.postNow('/production/milking-schedules', body: {
      'sessions': sessions,
      'effective_from': _day(from),
      'group_id': ?groupId,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
    });
    return Map<String, dynamic>.from(body as Map);
  }

  Future<Map<String, dynamic>> endMilkingSchedule(String id, DateTime lastDay) async {
    if (!online) throw ApiException(0, 'offline');
    final body = await _api.postNow('/production/milking-schedules/$id/end', body: {'last_day': _day(lastDay)});
    return Map<String, dynamic>.from(body as Map);
  }

  static String _day(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  // ---------------------------------------------------------------- suggestions (v0.8.31)
  // Drafts the server makes by fixed rules from the records. A person reviews, modifies, rejects or
  // accepts; accepting records the decision and hands back the usual screen to open. Nothing on the
  // farm changes here: the change, if any, is made in that screen, checked and audited as always.

  List<Map<String, dynamic>> suggestions = const [];
  bool canDecide = false;
  bool isVet = false;
  String? suggestionsError;

  /// v0.8.32: suggestions with a decision still in this device's outbox (after a restart too), so the same
  /// suggestion is not decided twice offline; and those whose queued decision the server refused (409), in its words.
  Set<String> waitingDecision = {};
  Map<String, String> refusedDecision = {};
  static final _decisionPath = RegExp(r'^/intelligence/suggestions/([^/]+)/decision$');

  /// The suggestions with a decision waiting in [items], and those whose decision the server refused.
  @visibleForTesting
  static (Set<String>, Map<String, String>) decisionsIn(Iterable<OutboxItem> items) {
    final waiting = <String>{};
    final refused = <String, String>{};
    for (final item in items) {
      final m = _decisionPath.firstMatch(item.path);
      if (item.method != 'POST' || m == null) continue;
      if (item.status == OutboxStatus.failed) {
        refused[m.group(1)!] = item.lastError ?? '';
      } else {
        waiting.add(m.group(1)!);
      }
    }
    return (waiting, refused);
  }

  Future<void> _decisionsFromOutbox() async {
    final store = _api.store;
    if (store == null || !store.available) return;
    try {
      final (waiting, refused) = decisionsIn(await store.outbox());
      waitingDecision = waiting;
      refusedDecision = refused;
    } catch (_) {
      // The outbox could not be read: the sync panel still lists what waits.
    }
  }

  /// The open suggestions (kept for offline: shown with what was last downloaded).
  Future<void> loadSuggestions() async {
    try {
      final raw = await _api.get('/intelligence/suggestions', query: {'status': 'open'});
      // An older server (or nothing cached yet) answers with something else: no suggestions, no panel.
      final body = raw is Map ? Map<String, dynamic>.from(raw) : const <String, dynamic>{};
      suggestions = [for (final s in (body['suggestions'] as List? ?? const [])) Map<String, dynamic>.from(s as Map)];
      canDecide = body['can_decide'] == true;
      isVet = body['is_vet'] == true;
      suggestionsError = null;
    } on ApiException catch (e) {
      suggestionsError = e.message;
    }
    await _decisionsFromOutbox();
    notifyListeners();
  }

  /// accept | reject | modify, with the version the person saw. Offline it waits in the outbox with its
  /// `client_ref`: sent twice it is one decision, and if the suggestion changed meanwhile the server
  /// refuses it (409) and the person decides again.
  Future<Map<String, dynamic>> decide(Map<String, dynamic> s, String action, {String? note, Map<String, dynamic>? changes}) async {
    // One decision per suggestion waits on this device: a second tap (or a second person on the same tablet
    // after a restart) does not queue another that the server would only refuse.
    if (waitingDecision.contains('${s['id']}')) return {'queued': true, 'already_waiting': true};
    final ref = 'sg-${DateTime.now().microsecondsSinceEpoch}-${_random.nextInt(1 << 30)}';
    final body = await _api.post('/intelligence/suggestions/${s['id']}/decision', body: {
      'action': action,
      'expected_version': s['version'],
      'client_ref': ref,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      'changes': ?changes,
    });
    final out = Map<String, dynamic>.from(body as Map);
    refusedDecision.remove('${s['id']}');
    if (out['queued'] == true) {
      waitingDecision = {...waitingDecision, '${s['id']}'};
      notifyListeners();
    } else {
      final updated = out['suggestion'] is Map ? Map<String, dynamic>.from(out['suggestion'] as Map) : null;
      suggestions = [
        for (final x in suggestions)
          if (x['id'] != s['id']) x else if (updated != null && updated['status'] == 'open') updated,
      ];
      notifyListeners();
    }
    return out;
  }

  /// Reads the records again for new suggestions (the manager's; the server also does it on its schedule).
  Future<Map<String, dynamic>> refreshSuggestions() async {
    if (!online) throw ApiException(0, 'offline');
    final body = Map<String, dynamic>.from(await _api.postNow('/intelligence/suggestions/refresh') as Map);
    await loadSuggestions();
    return body;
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
