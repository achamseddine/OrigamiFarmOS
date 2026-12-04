import 'dart:async';
import 'dart:convert';
import 'dart:io' show SocketException;
import 'package:flutter/foundation.dart' show protected;
import 'package:http/http.dart' as http;

import '../data/local/cache_effects.dart';
import '../data/local/connection_monitor.dart';
import '../data/local/local_store.dart';
import '../data/local/outbox_labels.dart';

/// The header a queued write is replayed with: when it was recorded on the
/// tablet while offline (audit I-11, ADR-008).
const kOfflineRecordedAtHeader = 'X-Offline-Recorded-At';

/// Thrown by [ApiClient] for any non-2xx response. `message` is the
/// backend's own `detail` string where available (FastAPI's standard
/// error shape), so it's already suitable to show a user directly.
///
/// `statusCode == 0` means the server was never reached at all — the
/// tablet is out of coverage, or the server URL is wrong. That case is
/// handled quite differently from a rejection, so it has its own test:
/// [isOffline].
class ApiException implements Exception {
  ApiException(this.statusCode, this.message, {this.code, this.confirmField, this.reasonField});
  final int statusCode;
  final String message;

  /// The rule that refused it, when the server names one (`code`, e.g.
  /// `more_than_given`, `feeding_overlap`): a form says it in the person's
  /// language without reading the English sentence.
  final String? code;

  /// For a "Possible duplicate:" refusal, the body field that confirms it
  /// (`confirm`, default `confirm_duplicate`) and the one that must carry
  /// why, when the server asks for a reason (`reason`).
  final String? confirmField;
  final String? reasonField;

  /// Whether [body] already carries what confirms this refusal — sending it
  /// again would only be refused again.
  bool isConfirmedBy(Map body) =>
      body[confirmField ?? 'confirm_duplicate'] == true && (reasonField == null || '${body[reasonField] ?? ''}'.trim().isNotEmpty);

  /// What to add to the request body to confirm it, with [reason] when one
  /// is asked for.
  Map<String, dynamic> confirmation([String? reason]) => {
        confirmField ?? 'confirm_duplicate': true,
        if (reasonField != null && reason != null) reasonField!: reason,
      };

  /// What a queued write keeps of the refusal, to ask again from the sync
  /// panel ([LocalStore.markOutboxFailed]).
  Map<String, dynamic> toRefusal() => {'code': code, 'confirm': confirmField, 'reason': reasonField};

  /// A refusal kept with a queued write, as the server sent it.
  static ApiException fromRefusal(String message, Map<String, dynamic> refusal) => ApiException(409, message,
      code: refusal['code'] as String?, confirmField: refusal['confirm'] as String?, reasonField: refusal['reason'] as String?);

  /// The request never got an answer. Reads fall back to the cache and
  /// writes go to the outbox; the session is *not* signed out.
  bool get isOffline => statusCode == 0;

  /// The server found a record that already says this (the same milking,
  /// the same delivery note, …) and asks whether this is a second one —
  /// backend app/core/duplicates.py. Resent with `confirm_duplicate: true`
  /// it is recorded.
  bool get isPossibleDuplicate => statusCode == 409 && message.startsWith(kPossibleDuplicate);

  /// The server's sentence without its "Possible duplicate:" lead-in.
  String get duplicateDetail => message.replaceFirst(kPossibleDuplicate, '').trim();

  @override
  String toString() => message;
}

/// Result of an anonymous, read-only backend identity check. No login
/// credentials, tokens or farm records are sent when this is requested.
class BackendCheck {
  const BackendCheck(this.message, {required this.verified, this.statusCode});
  final String message;
  final bool verified;
  final int? statusCode;
}

/// The server's field-by-field validation refusal (a list of
/// `{loc: [body, liters], msg: "Value error, …"}`) as sentences a farmer
/// can act on — "Liters: 185 L is more than one animal gives in one
/// milking — check the amount" — instead of the raw structure.
String readableValidation(List<dynamic> errors) {
  final lines = <String>[];
  for (final e in errors) {
    if (e is! Map) continue;
    var msg = '${e['msg'] ?? ''}'.trim();
    if (msg.isEmpty) continue;
    msg = msg.replaceFirst(RegExp(r'^Value error,\s*'), '');
    final loc = e['loc'];
    final field = loc is List && loc.isNotEmpty ? '${loc.last}' : '';
    // A field the person can recognise: "unit_cost" → "Unit cost".
    final label = field.isEmpty || field == 'body' || int.tryParse(field) != null
        ? ''
        : '${field[0].toUpperCase()}${field.substring(1).replaceAll('_', ' ')}';
    msg = '${msg[0].toUpperCase()}${msg.substring(1)}';
    final line = label.isEmpty ? msg : '$label: $msg';
    if (!lines.contains(line)) lines.add(line);
  }
  return lines.isEmpty ? 'The server could not accept this entry. Check the values and try again.' : lines.join('\n');
}

/// How the server starts a refusal that a person may override by saying
/// "this is a second one" (backend app/core/duplicates.py PREFIX).
const kPossibleDuplicate = 'Possible duplicate:';

/// Same success/error shape every write screen in this app already
/// expects (`result.success`, `result.error`), plus [queued] for a write
/// that is safely on the tablet but has not reached the server yet.
class WriteResult {
  const WriteResult.ok([this.data]) : error = null, queued = false, statusCode = null, code = null;
  const WriteResult.queued([this.data]) : error = null, queued = true, statusCode = null, code = null;
  const WriteResult.fail(this.error, {this.statusCode, this.code}) : queued = false, data = null;

  final String? error;

  /// The HTTP status of a refusal, when there was one.
  final int? statusCode;

  /// The rule that refused it, when the server names one ([ApiException.code]).
  final String? code;

  /// Refused as already on record, and the person chose not to record it
  /// again (see [ApiClient.confirmPossibleDuplicate]).
  bool get isPossibleDuplicate => statusCode == 409 && (error ?? '').startsWith(kPossibleDuplicate);

  /// What the server answered (the created record), or the outbox's local
  /// placeholder when [queued] — whose `id` the server does not know yet.
  final Object? data;

  /// The id the server gave a created record; null while it is queued.
  String? get serverId => !queued && data is Map ? (data as Map)['id'] as String? : null;

  /// True when the write went to the outbox instead of the server. It is
  /// saved — on this tablet — and will be sent on the next sync.
  final bool queued;

  bool get success => error == null;
}

/// JSON/HTTP client for the FastAPI backend, with the offline behaviour
/// the farm actually needs: **online the first time, then usable in the
/// field**.
///
/// * **Reads** go to the network when the server is reachable and every
///   response is cached. When it isn't, the cached answer is served, so a
///   worker standing in a field still sees their animals, tasks and
///   fields exactly as they were when the tablet last had signal.
/// * **Writes** go straight to the server when it is reachable. When it
///   isn't, the request itself is queued in the outbox and the cached
///   lists are updated locally so the entry appears immediately. The
///   queue is replayed, in order, the moment the server answers again.
///
/// Storing the *request* rather than a translated "event" is what makes
/// this general: any endpoint the app calls works offline without a
/// matching branch on the server.
class ApiClient {
  /// Asked when the server answers a write with "Possible duplicate: …"
  /// (the same fact already on record; a head fed twice in one round).
  /// Returns what to add to the body to confirm it
  /// ([ApiException.confirmation], with the reason when one is asked for),
  /// or null to leave it unrecorded — the form then shows the server's
  /// sentence. Installed once by the app shell
  /// (core/widgets/duplicate_confirmation.dart) — every form, and the sync
  /// panel's "Record anyway", gets it.
  static Future<Map<String, dynamic>?> Function(ApiException refusal)? confirmPossibleDuplicate;

  ApiClient({required String baseUrl, this.token, LocalStore? store, http.Client? httpClient})
      : baseUrl = _trimTrailingSlash(baseUrl),
        _store = store,
        _http = httpClient ?? http.Client() {
    monitor = ConnectionMonitor(probe: ping);
  }

  String baseUrl;
  String? token;
  final http.Client _http;
  // Never leave the login screen behind a network request that can hang
  // indefinitely when the farm server is asleep, offline or misconfigured.
  // A timed-out write keeps its idempotency key for safe retry/sync.
  static const Duration networkTimeout = Duration(seconds: 12);
  final LocalStore? _store;

  late final ConnectionMonitor monitor;

  /// Standalone mode: there is no server at all, and the tablet's own
  /// database *is* the farm. Reads come from it, writes edit it in place,
  /// and nothing is queued — a queue implies something to send to.
  ///
  /// This is the same storage and the same code path as offline mode; the
  /// difference is only that there is no server to reconcile with, so the
  /// sync machinery stands down instead of counting up work that will
  /// never be sent.
  bool standalone = false;

  /// True when this tablet has working local storage. False in the
  /// `flutter test` VM and on a desktop debug run, where the client
  /// simply behaves as an online-only client.
  bool get offlineCapable => _store?.available ?? false;

  bool get online => monitor.online;

  LocalStore? get store => _store;

  static String _trimTrailingSlash(String url) => url.endsWith('/') ? url.substring(0, url.length - 1) : url;

  void updateBaseUrl(String url) => baseUrl = _trimTrailingSlash(url);

  Uri _uri(String path, Map<String, dynamic>? query) {
    final full = Uri.parse('$baseUrl$path');
    if (query == null || query.isEmpty) return full;
    // A list is sent as the same name repeated (`price=a:1&price=b:2`).
    final params = <String, dynamic>{...full.queryParameters};
    for (final entry in query.entries) {
      if (entry.value == null) continue;
      params[entry.key] = entry.value is Iterable ? [for (final v in entry.value as Iterable) v.toString()] : entry.value.toString();
    }
    return full.replace(queryParameters: params);
  }

  Map<String, String> _headers({String? idempotencyKey}) {
    final recordedOffline = Zone.current[_recordedOfflineAt];
    return {
      'Content-Type': 'application/json',
      if (token != null) 'Authorization': 'Bearer $token',
      if (idempotencyKey != null) 'Idempotency-Key': idempotencyKey,
      // A write recorded while the tablet was offline (ADR-008): the server
      // judges it as it would a live one, knowing the person did not see its
      // answer at the time.
      if (recordedOffline is DateTime) kOfflineRecordedAtHeader: recordedOffline.toUtc().toIso8601String(),
    };
  }

  static const _recordedOfflineAt = #farmosRecordedOfflineAt;

  /// Check health and published API contract without sending a password,
  /// bearer token or farm data. Azure staging hosts a Next.js home page,
  /// with the actual Origami Server API under /api/v1 and /openapi.json;
  /// a Next.js home page must NOT be misdiagnosed as the wrong API.
  Future<BackendCheck> checkBackend({String? serverUrl}) async {
    final selected = (serverUrl ?? baseUrl).trim();
    final Uri api;
    try {
      api = Uri.parse(selected);
      if (!api.hasAuthority || (api.scheme != 'https' && api.scheme != 'http')) {
        return const BackendCheck('Invalid server URL. Enter an HTTP(S) address ending in /api/v1.', verified: false);
      }
    } catch (_) {
      return const BackendCheck('Invalid server URL. Please check for spaces or typing errors.', verified: false);
    }
    final root = api.replace(path: '/', query: null, fragment: null);
    final health = root.replace(path: '/health');
    final openapi = root.replace(path: '/openapi.json');
    try {
      final healthResponse = await _http.get(health, headers: {'Accept': 'application/json'}).timeout(networkTimeout);
      if (healthResponse.statusCode != 200) {
        return BackendCheck('Health endpoint at $health returned HTTP ${healthResponse.statusCode}.', verified: false, statusCode: healthResponse.statusCode);
      }
      Object? healthJson;
      try {
        healthJson = jsonDecode(utf8.decode(healthResponse.bodyBytes));
      } catch (_) {
        return const BackendCheck('Health endpoint returned HTTP 200 but not JSON.', verified: false, statusCode: 200);
      }
      if (healthJson is! Map || healthJson['status'] != 'ok') {
        return const BackendCheck('Health endpoint responded but did not report status ok.', verified: false, statusCode: 200);
      }

      final specResponse = await _http.get(openapi, headers: {'Accept': 'application/json'}).timeout(networkTimeout);
      if (specResponse.statusCode != 200) {
        return BackendCheck('Health passed, but OpenAPI at $openapi returned HTTP ${specResponse.statusCode}. API contract could not be verified.', verified: false, statusCode: specResponse.statusCode);
      }
      Object? spec;
      try {
        spec = jsonDecode(utf8.decode(specResponse.bodyBytes));
      } catch (_) {
        return const BackendCheck('Health passed, but OpenAPI did not return valid JSON.', verified: false, statusCode: 200);
      }
      if (spec is! Map || spec['paths'] is! Map) {
        return const BackendCheck('Health passed, but the OpenAPI structure is not valid.', verified: false, statusCode: 200);
      }
      final title = spec['info'] is Map ? (spec['info'] as Map)['title']?.toString() ?? 'Unknown API' : 'Unknown API';
      final paths = spec['paths'] as Map;
      const requiredPaths = [
        '/api/v1/auth/login',
        '/api/v1/auth/me',
        '/api/v1/me/access',
        '/api/v1/modules/catalog',
      ];
      final missing = requiredPaths.where((path) => !paths.containsKey(path)).toList();
      final login = paths['/api/v1/auth/login'];
      final loginIsPost = login is Map && login.containsKey('post');
      if (missing.isNotEmpty || !loginIsPost) {
        return BackendCheck(
          'Health passed, but API "$title" is missing required farm routes: ${missing.isEmpty ? 'POST /api/v1/auth/login' : missing.join(', ')}. This app cannot sign in reliably.',
          verified: false,
          statusCode: 200,
        );
      }
      if (title != 'Origami FarmOS API' && title != 'Origami Server API') {
        return BackendCheck('Health passed and some farm routes exist, but OpenAPI identifies another service: "$title".', verified: false, statusCode: 200);
      }
      return BackendCheck(
        'API ENDPOINTS VERIFIED: $title at $selected. /health: HTTP 200; /openapi.json: HTTP 200; login, user and access routes present. '
        'This does NOT prove the entered account is active in this staging database or that farm data is compatible.',
        verified: true, statusCode: 200,
      );
    } on TimeoutException {
      return BackendCheck('Connection timed out after ${networkTimeout.inSeconds}s while checking the API at $root.', verified: false);
    } on SocketException catch (e) {
      return BackendCheck('Network/DNS error contacting $root: ${e.message}.', verified: false);
    } catch (e) {
      return BackendCheck('Could not verify API at $root (${e.runtimeType}): $e', verified: false);
    }
  }

  /// Cheap reachability check against the API's unauthenticated health
  /// endpoint. Uses the origin, not the `/api/v1` prefix, because the
  /// prefixed `/health` route is the *animal* health module.
  Future<bool> ping() async {
    try {
      final origin = Uri.parse(baseUrl).replace(path: '/health', query: null);
      final response = await _http.get(origin).timeout(const Duration(seconds: 4));
      return response.statusCode < 500;
    } catch (_) {
      return false;
    }
  }

  // ------------------------------------------------------------------
  // Reads
  // ------------------------------------------------------------------

  Future<dynamic> get(String path, {Map<String, dynamic>? query}) async {
    final store = _store;
    if (store == null || !store.available) return send('GET', path, query: query);

    final key = LocalStore.cacheKey(path, query);

    if (standalone) return _readLocal(store, path, query, key);

    // Offline with a cached answer: serve it, no network. Offline with
    // nothing cached: one live attempt rather than a certain failure. The
    // monitor flips offline on a single timeout, and a read that then
    // refused to even try left a screen empty while the server was already
    // answering again; a success here turns the tablet back online.
    if (monitor.offline) {
      final cached = await store.readCache(key);
      if (cached != null) return cached.body;
    }

    try {
      final body = await send('GET', path, query: query);
      await store.writeCache(key, body);
      return body;
    } on ApiException catch (e) {
      if (!e.isOffline) rethrow;
      final cached = await store.readCache(key);
      if (cached != null) return cached.body;
      throw ApiException(0, _noCacheMessage);
    }
  }

  static const _noCacheMessage =
      "This hasn't been downloaded to the tablet yet, and the farm server can't be reached. "
      'Connect to the farm network once and it will be available offline afterwards.';

  /// A read in standalone mode, where the local store is the only source
  /// of truth and must always answer.
  ///
  /// Falls back from the exact request to the same path without its
  /// query, because a filtered view — `/priorities?module=animals` — is a
  /// narrowing of a list the snapshot already holds, and returning the
  /// unfiltered list is far better than an error. The screens filter
  /// client-side anyway. An unknown path answers empty rather than
  /// throwing: a section with no data should look empty, not broken.
  Future<dynamic> _readLocal(LocalStore store, String path, Map<String, dynamic>? query, String key) async {
    final exact = await store.readCache(key);
    if (exact != null) return exact.body;

    if (query != null && query.isNotEmpty) {
      final base = await store.readCache(LocalStore.cacheKey(path, null));
      if (base != null) return base.body;
    }

    // Any sibling response for this path — how a list written by a
    // different query variant is still found.
    for (final candidate in await store.cacheKeysForPath(path)) {
      final cached = await store.readCache(candidate);
      if (cached != null) return cached.body;
    }

    // A detail request for a record created on this tablet: the snapshot
    // has no `/animals/{new-id}` response, but the animal itself is in
    // the `/animals` list. Without this, adding an animal and then
    // opening it would fail — the one path a demo user is most likely to
    // walk. Screens null-guard the extra nested lists a real detail
    // response carries.
    final detail = await _detailFromCollection(store, path);
    if (detail != null) return detail;

    return const <dynamic>[];
  }

  Future<Map<String, dynamic>?> _detailFromCollection(LocalStore store, String path) async {
    final segments = path.split('/').where((s) => s.isNotEmpty).toList();
    if (segments.length < 2) return null;
    final id = segments.removeLast();
    final collection = '/${segments.join('/')}';

    for (final key in await store.cacheKeysForPath(collection)) {
      final body = (await store.readCache(key))?.body;
      if (body is! List) continue;
      for (final entry in body) {
        if (entry is Map<String, dynamic> && entry['id'] == id) return entry;
      }
    }
    return null;
  }

  // ------------------------------------------------------------------
  // Writes
  // ------------------------------------------------------------------

  Future<dynamic> post(String path, {Object? body, Map<String, dynamic>? query}) =>
      _write('POST', path, body: body, query: query);
  Future<dynamic> patch(String path, {Object? body}) => _write('PATCH', path, body: body);
  Future<dynamic> put(String path, {Object? body}) => _write('PUT', path, body: body);
  Future<dynamic> delete(String path) => _write('DELETE', path);

  /// Signing in is the one write that is never queued: without a token
  /// from the server there is no session to work offline *with*. This is
  /// the "internet required the first time" rule.
  Future<dynamic> authenticate(String path, {Object? body}) => send('POST', path, body: body);

  /// A question whose answer only means something now (Ask Origami): never
  /// queued in the outbox to be sent later, never answered from the cache.
  /// Offline it fails at once and the screen says so.
  Future<dynamic> askNow(String path, {Object? body}) => send('POST', path, body: body);

  /// A read that is worked out now and never kept for offline (a what-if: an old one would mislead).
  Future<dynamic> readNow(String path, {Map<String, dynamic>? query}) => send('GET', path, query: query);

  /// A change that must meet the server's current state now (a dated setting a later one may conflict
  /// with): sent at once, never queued; a retry carries the same key.
  Future<dynamic> postNow(String path, {Object? body, String? idempotencyKey}) =>
      send('POST', path, body: body, idempotencyKey: idempotencyKey ?? newIdempotencyKey());

  Future<dynamic> _write(String method, String path, {Object? body, Map<String, dynamic>? query}) async {
    final store = _store;
    if (store == null || !store.available) {
      return _sendAsking(method, path, body: body, query: query, idempotencyKey: newIdempotencyKey());
    }

    if (standalone) return _writeLocal(store, method, path, body);

    // One key per logical write, used for both the direct attempt and the
    // queued replay — see [LocalStore.enqueue].
    final idempotencyKey = newIdempotencyKey();

    if (monitor.online) {
      try {
        return await _sendAsking(method, path, body: body, query: query, idempotencyKey: idempotencyKey);
      } on ApiException catch (e) {
        if (!e.isOffline) rethrow;
        // Fall through: the tablet lost the server mid-write.
      }
    }

    return _queue(store, method, path, body: body, query: query, idempotencyKey: idempotencyKey);
  }

  Future<dynamic> _queue(
    LocalStore store,
    String method,
    String path, {
    Object? body,
    Map<String, dynamic>? query,
    required String idempotencyKey,
  }) async {
    final descriptor = describeWrite(path);
    final localId = newUuid();
    await store.enqueue(
      method: method,
      path: path,
      query: query,
      body: body,
      label: descriptor.labelKey,
      moduleCode: descriptor.moduleCode,
      idempotencyKey: idempotencyKey,
      localId: method == 'POST' ? localId : null,
    );
    // Show the farmer their own entry straight away, flagged unsynced —
    // otherwise they record it a second time thinking it was lost.
    await applyCacheEffects(store, effectsFor(method, path, body, localId: localId));
    return {'queued': true, kPendingFlag: true, 'id': localId};
  }

  /// A write in standalone mode: the local data *is* the farm, so the
  /// change is applied to it and that is the whole story — no outbox, no
  /// pending marker, nothing waiting to be sent.
  Future<dynamic> _writeLocal(LocalStore store, String method, String path, Object? body) async {
    final localId = newUuid();
    final effects = effectsFor(method, path, body, localId: localId, queued: false);
    await applyCacheEffects(store, effects);
    // Give back something shaped like the record the server would have
    // returned, so a caller that reads the response still works.
    final created = body is Map<String, dynamic> ? {'id': localId, ...body} : {'id': localId};
    return created;
  }

  /// Sends a write; on "Possible duplicate:" asks the person
  /// ([confirmPossibleDuplicate]) and, if they confirm, sends the same
  /// request again with what the server named to confirm it. At most twice
  /// (a second question may follow the first: the same record twice, then
  /// a head fed twice in its round), and never again for what the body
  /// already confirms. The refusal was not stored by the server's
  /// idempotency guard (4xx never is), so the same key still names this
  /// one logical write.
  Future<dynamic> _sendAsking(String method, String path,
      {Object? body, Map<String, dynamic>? query, required String idempotencyKey}) async {
    var current = body;
    for (var asked = 0;; asked++) {
      try {
        return await send(method, path, body: current, query: query, idempotencyKey: idempotencyKey);
      } on ApiException catch (e) {
        final ask = confirmPossibleDuplicate;
        if (!e.isPossibleDuplicate || ask == null || current is! Map || asked >= 2 || e.isConfirmedBy(current)) rethrow;
        final confirmation = await ask(e);
        if (confirmation == null) rethrow;
        current = <String, dynamic>{...current.cast<String, dynamic>(), ...confirmation};
      }
    }
  }

  /// Replays one queued write. Used by the sync controller; the
  /// idempotency key is the stored one, so a replay of something the
  /// server already committed comes back as that original response
  /// instead of writing it twice.
  ///
  /// It says when it was recorded on the tablet ([kOfflineRecordedAtHeader]):
  /// milk a withdrawal covers, for one, is then kept but held instead of
  /// refused, since nobody saw the refusal at the parlour (ADR-008).
  Future<dynamic> replay(OutboxItem item) => runZoned(
        () => send(
          item.method,
          item.path,
          body: item.body,
          query: item.query,
          idempotencyKey: item.idempotencyKey,
        ),
        zoneValues: {_recordedOfflineAt: item.createdAt},
      );

  // ------------------------------------------------------------------

  /// The one network call. Protected so a test double can stand in for
  /// the server while every write still goes through [_write].
  @protected
  Future<dynamic> send(
    String method,
    String path, {
    Object? body,
    Map<String, dynamic>? query,
    String? idempotencyKey,
  }) async {
    final uri = _uri(path, query);
    final encodedBody = body == null ? null : jsonEncode(body);
    final headers = _headers(idempotencyKey: idempotencyKey);
    late http.Response response;
    try {
      switch (method) {
        case 'GET':
          response = await _http.get(uri, headers: headers).timeout(networkTimeout);
        case 'POST':
          response = await _http.post(uri, headers: headers, body: encodedBody).timeout(networkTimeout);
        case 'PATCH':
          response = await _http.patch(uri, headers: headers, body: encodedBody).timeout(networkTimeout);
        case 'PUT':
          response = await _http.put(uri, headers: headers, body: encodedBody).timeout(networkTimeout);
        case 'DELETE':
          response = await _http.delete(uri, headers: headers).timeout(networkTimeout);
        default:
          throw ArgumentError('Unsupported method: $method');
      }
    } catch (e) {
      if (e is ApiException) rethrow;
      monitor.reportFailure();
      if (e is TimeoutException) {
        throw ApiException(0, 'Request timed out after ${networkTimeout.inSeconds} seconds at $uri.');
      }
      if (e is SocketException) {
        throw ApiException(0, 'Network/DNS failure at $uri: ${e.message}.');
      }
      throw ApiException(0, 'Cannot connect to $uri (${e.runtimeType}): $e');
    }

    // The server answered, whatever it said — so the tablet is online.
    monitor.reportSuccess();

    if (response.statusCode >= 200 && response.statusCode < 300) {
      if (response.body.isEmpty) return null;
      return jsonDecode(utf8.decode(response.bodyBytes));
    }

    var message = 'Request failed (HTTP ${response.statusCode}).';
    Map? decoded;
    try {
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is Map) decoded = body;
      if (decoded != null && decoded['detail'] != null) {
        final detail = decoded['detail'];
        message = detail is String ? detail : (detail is List ? readableValidation(detail) : detail.toString());
      }
    } catch (_) {
      // Non-JSON error body (e.g. a proxy's HTML error page) — keep the generic message.
    }
    // A route the server does not have at all ("Method Not Allowed", a bare
    // "Not Found"): the server is older than this tablet build, or the
    // server address points at something that is not the farm API. Say
    // that, instead of the framework's two words.
    if (response.statusCode == 405 || (response.statusCode == 404 && message == 'Not Found')) {
      message = 'The farm server at $baseUrl does not have this function (HTTP ${response.statusCode}). '
          'It is probably running an older version than this app — update the server, then try again.';
    }
    throw ApiException(response.statusCode, message,
        code: decoded?['code'] as String?, confirmField: decoded?['confirm'] as String?, reasonField: decoded?['reason'] as String?);
  }

  /// Runs an API call meant to report success/failure back to a form
  /// (rather than return data) and folds any [ApiException] into a
  /// [WriteResult] instead of letting it escape as an exception.
  ///
  /// A write that was queued offline reports success with [WriteResult.queued]
  /// set: it is saved on the tablet, and the sync pill in the top bar is
  /// what tells the farmer it has not reached the office yet.
  Future<WriteResult> write(Future<dynamic> Function() action) async {
    try {
      final result = await action();
      final queued = result is Map && result[kPendingFlag] == true;
      return queued ? WriteResult.queued(result) : WriteResult.ok(result);
    } on ApiException catch (e) {
      return WriteResult.fail(e.message, statusCode: e.statusCode, code: e.code);
    }
  }
}
