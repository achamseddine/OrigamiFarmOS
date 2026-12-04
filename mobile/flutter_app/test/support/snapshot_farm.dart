import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:provider/provider.dart';
import 'package:farmos/api/api_client.dart';
import 'package:farmos/data/local/local_store.dart' show kPendingFlag;
import 'package:farmos/app/app_navigator.dart';
import 'package:farmos/auth/session_controller.dart';
import 'package:farmos/core/theme/theme.dart';
import 'package:farmos/core/widgets/duplicate_confirmation.dart';
import 'package:farmos/features/feed/additional_feeding_question.dart';
import 'package:farmos/domain/entities/user_profile.dart';
import 'package:farmos/providers/access_provider.dart';
import 'package:farmos/providers/agriculture_provider.dart';
import 'package:farmos/providers/approvals_provider.dart';
import 'package:farmos/providers/purchase_orders_provider.dart';
import 'package:farmos/providers/silage_provider.dart';
import 'package:farmos/providers/maintenance_provider.dart';
import 'package:farmos/providers/animal_photos_provider.dart';
import 'package:farmos/app/update/app_update_provider.dart';
import 'package:farmos/providers/finance_provider.dart';
import 'package:farmos/providers/milk_sales_provider.dart';
import 'package:farmos/providers/reports_provider.dart';
import 'package:farmos/providers/animals_provider.dart';
import 'package:farmos/providers/emergency_provider.dart';
import 'package:farmos/providers/employees_provider.dart';
import 'package:farmos/providers/feed_provider.dart';
import 'package:farmos/providers/feeding_provider.dart';
import 'package:farmos/providers/nutrition_provider.dart';
import 'package:farmos/providers/health_records_provider.dart';
import 'package:farmos/providers/herd_records_provider.dart';
import 'package:farmos/providers/livestock_provider.dart';
import 'package:farmos/providers/mouneh_provider.dart';
import 'package:farmos/providers/notifications_provider.dart';
import 'package:farmos/providers/pharmacy_provider.dart';
import 'package:farmos/providers/production_provider.dart';
import 'package:farmos/providers/recommendations_provider.dart';
import 'package:farmos/providers/intelligence_provider.dart';
import 'package:farmos/providers/sales_provider.dart';
import 'package:farmos/providers/tasks_provider.dart';
import 'package:farmos/providers/visits_provider.dart';
import 'package:farmos/sync/sync_controller.dart';

/// The bundled demo farm (`assets/demo/snapshot.json`, the API's own
/// output from `backend/app/export_demo_snapshot.py`) served as the API,
/// so a widget test can draw a real screen over real server shapes.
Map<String, dynamic> loadSnapshot() => jsonDecode(File('assets/demo/snapshot.json').readAsStringSync()) as Map<String, dynamic>;

/// Answers every GET from the snapshot; records every write and answers
/// it with the body it was sent, the way a queued offline write is
/// answered.
class SnapshotApi extends ApiClient {
  SnapshotApi(this.snapshot) : super(baseUrl: 'http://snapshot.invalid');
  final Map<String, dynamic> snapshot;
  final List<(String, String, Object?)> writes = [];

  /// Every read with its query, as sent (a what-if's prices and replacements).
  final List<(String, Map<String, dynamic>?)> reads = [];

  /// Reads the "server" refuses: path → the refusal.
  final Map<String, ApiException> refusedReads = {};

  /// Writes the "server" refuses: path → the refusal (a 409 when a suggestion changed since it was read).
  final Map<String, ApiException> refusedWrites = {};

  @override
  Future<dynamic> get(String path, {Map<String, dynamic>? query}) async {
    reads.add((path, query));
    if (refusedReads.containsKey(path)) throw refusedReads[path]!;
    final q = query == null || query.isEmpty ? '' : '?${Uri(queryParameters: {for (final e in query.entries) e.key: '${e.value}'}).query}';
    for (final key in ['GET $path$q', 'GET $path']) {
      if (snapshot.containsKey(key)) return _copy(snapshot[key]);
    }
    for (final key in snapshot.keys) {
      if (key.startsWith('GET $path?')) return _copy(snapshot[key]);
    }
    return const <dynamic>[];
  }

  dynamic _copy(Object? body) => jsonDecode(jsonEncode(body));

  /// Paths the "server" answers once with "Possible duplicate: …" until the
  /// write is resent with `confirm_duplicate: true` — the server's
  /// same-fact check (backend app/core/duplicates.py).
  final Map<String, String> possibleDuplicates = {};

  /// Writes answered as the tablet's outbox answers them with no network:
  /// queued, with a local id (the photo taken in the barn, Package 10).
  bool offline = false;

  /// Paths answered like the server's feeding-round question
  /// (`feeding_overlap`): recorded once resent with
  /// `confirm_additional_feeding` and a reason (backend screen_feeding).
  final Map<String, String> feedingOverlaps = {};

  /// Every write goes through the real [ApiClient] write path (and its
  /// duplicate question); only the network call is the snapshot's.
  @override
  Future<dynamic> send(String method, String path, {Object? body, Map<String, dynamic>? query, String? idempotencyKey}) async {
    if (method == 'GET') return get(path, query: query);
    final refused = refusedWrites[path];
    if (refused != null && !offline) {
      writes.add(('REFUSED $method', path, body));
      throw refused;
    }
    final overlap = feedingOverlaps[path], duplicate = possibleDuplicates[path];
    final refusal = overlap != null
        ? ApiException(409, '$kPossibleDuplicate $overlap',
            code: 'feeding_overlap', confirmField: 'confirm_additional_feeding', reasonField: 'additional_feeding_reason')
        : duplicate != null
            ? ApiException(409, '$kPossibleDuplicate $duplicate')
            : null;
    // Accepted on the client's own rule for what confirms a refusal.
    if (refusal != null && !(body is Map && refusal.isConfirmedBy(body))) {
      writes.add(('REFUSED $method', path, body));
      throw refusal;
    }
    writes.add((method, path, body));
    if (snapshot.containsKey('$method $path')) return _copy(snapshot['$method $path']);
    if (offline) return <String, dynamic>{'queued': true, kPendingFlag: true, 'id': 'local-${writes.length}'};
    return <String, dynamic>{'id': 'local-${writes.length}', if (body is Map) ...body.cast<String, dynamic>()};
  }
}

/// The demo farm's manager, signed in.
class SnapshotFarm {
  SnapshotFarm._(this.api, this.session) {
    // The app's "Already recorded?" question, asked over this test's app.
    installDuplicateConfirmation(navigatorKey);
    // The "Fed already this round?" question (v0.8.7), asked over this test's app.
    installAdditionalFeedingQuestion(navigatorKey);
  }
  final SnapshotApi api;
  final SessionController session;

  /// The app-update check, answering from nowhere until a test sets [AppUpdateProvider.latest].
  final AppUpdateProvider updates = AppUpdateProvider(currentBuild: '0.7.84', web: false);
  final navigatorKey = GlobalKey<NavigatorState>();

  static Future<SnapshotFarm> open() async {
    // Signed in with the server: a token, so the outbox is sent (ADR-007).
    final api = SnapshotApi(loadSnapshot())..token = 'snapshot-session';
    final me = (api.snapshot['GET /auth/me'] as Map).cast<String, dynamic>();
    final session = _SnapshotSession(api)
      ..user = UserProfile.fromJson(me)
      ..status = SessionStatus.loggedIn;
    return SnapshotFarm._(api, session);
  }

  /// [home] inside the same provider tree the app builds, every provider
  /// loaded from the snapshot.
  Widget app(Widget home, {Locale locale = const Locale('en')}) {
    final user = session.user!;
    return MultiProvider(
      providers: [
        ChangeNotifierProvider<SessionController>.value(value: session),
        ChangeNotifierProvider(lazy: false, create: (_) => AppNavigator()),
        ChangeNotifierProvider(lazy: false, create: (_) => SyncController(api: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => AccessProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => NotificationsProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => EmployeesProvider(apiClient: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => AgricultureProvider(apiClient: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => TasksProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => AnimalsProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => LivestockProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => HerdRecordsProvider(apiClient: api)..loadOverview()),
        ChangeNotifierProvider(lazy: false, create: (_) => HealthRecordsProvider(apiClient: api, farmId: user.farmId)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => FeedProvider(apiClient: api, farmId: user.farmId)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => FeedingProvider(apiClient: api)..load()),
        ChangeNotifierProvider(create: (_) => NutritionProvider(apiClient: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => ApprovalsProvider(apiClient: api, currentUserId: user.id)..load()),
        ChangeNotifierProvider(create: (_) => PurchaseOrdersProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => SilageProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => MaintenanceProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => AnimalPhotosProvider(apiClient: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => MilkSalesProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => FinanceProvider(apiClient: api)),
        // Never asks the network in a test; a test that needs an update injects one.
        ChangeNotifierProvider<AppUpdateProvider>.value(value: updates),
        ChangeNotifierProvider(lazy: false, create: (_) => ReportsProvider(apiClient: api)),
        ChangeNotifierProvider(lazy: false, create: (_) => PharmacyProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => EmergencyProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => ProductionProvider(apiClient: api, farmId: user.farmId)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => RecommendationsProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => SalesProvider(apiClient: api, farmId: user.farmId)),
        ChangeNotifierProvider(lazy: false, create: (_) => MounehProvider(apiClient: api)..load()),
        ChangeNotifierProvider(lazy: false, create: (_) => VisitsProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => IntelligenceProvider(apiClient: api)),
      ],
      child: MaterialApp(
        navigatorKey: navigatorKey,
        debugShowCheckedModeBanner: false,
        theme: FarmTheme.light,
        locale: locale,
        supportedLocales: const [Locale('en'), Locale('ar')],
        localizationsDelegates: const [
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        home: home,
      ),
    );
  }
}

/// A signed-in session whose API is the snapshot — screens that fetch
/// through `session.apiClient` (the Morning briefing) read it too.
class _SnapshotSession extends SessionController {
  _SnapshotSession(this._api);
  final SnapshotApi _api;

  @override
  ApiClient get apiClient => _api;
}
