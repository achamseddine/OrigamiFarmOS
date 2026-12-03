import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:provider/provider.dart';
import '../auth/session_controller.dart';
import '../core/util/farm_clock.dart';
import '../core/i18n/locale_controller.dart';
import '../core/theme/theme.dart';
import '../core/widgets/app_shell.dart';
import '../core/widgets/duplicate_confirmation.dart';
import '../data/local/local_store.dart';
import '../domain/entities/user_profile.dart';
import '../features/auth/login_screen.dart';
import '../providers/access_provider.dart';
import '../providers/agriculture_provider.dart';
import '../providers/approvals_provider.dart';
import '../providers/purchase_orders_provider.dart';
import '../providers/silage_provider.dart';
import '../providers/maintenance_provider.dart';
import '../core/util/server_url.dart';
import '../core/widgets/photo_slot.dart';
import '../providers/animal_photos_provider.dart';
import '../providers/finance_provider.dart';
import 'update/app_update_provider.dart';
import '../providers/milk_sales_provider.dart';
import '../providers/reports_provider.dart';
import '../providers/animals_provider.dart';
import '../providers/employees_provider.dart';
import '../providers/feed_provider.dart';
import '../providers/intelligence_provider.dart';
import '../providers/feeding_provider.dart';
import '../providers/nutrition_provider.dart';
import '../providers/emergency_provider.dart';
import '../providers/pharmacy_provider.dart';
import '../providers/livestock_provider.dart';
import '../providers/health_records_provider.dart';
import '../providers/herd_records_provider.dart';
import '../providers/mouneh_provider.dart';
import '../providers/notifications_provider.dart';
import '../providers/production_provider.dart';
import '../providers/recommendations_provider.dart';
import '../providers/sales_provider.dart';
import '../providers/tasks_provider.dart';
import '../providers/visits_provider.dart';
import '../sync/sync_controller.dart';
import 'app_navigator.dart';
import 'nav_config.dart';

class FarmOSApp extends StatelessWidget {
  const FarmOSApp({super.key, this.store, this.sessionController});

  /// The tablet's offline store. Null in widget tests, where there is no
  /// SQLite platform channel — the app then runs online-only.
  final LocalStore? store;

  /// Inject a controlled session for full login-to-home widget tests.
  final SessionController? sessionController;

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => LocaleController()),
        // Explicit sign-in on every launch. Do not call restore(): an old
        // token/cache/server can never block the credential screen.
        if (sessionController != null)
          ChangeNotifierProvider<SessionController>.value(value: sessionController!)
        else
          ChangeNotifierProvider(create: (_) => SessionController(store: store)),
      ],
      child: Consumer2<LocaleController, SessionController>(
        builder: (context, locale, session, _) {
          final app = MaterialApp(
            navigatorKey: rootNavigatorKey,
            title: 'Origami FarmOS',
            debugShowCheckedModeBanner: false,
            theme: FarmTheme.light,
            locale: locale.locale,
            supportedLocales: const [Locale('en'), Locale('ar')],
            localizationsDelegates: const [
              GlobalMaterialLocalizations.delegate,
              GlobalWidgetsLocalizations.delegate,
              GlobalCupertinoLocalizations.delegate,
            ],
            // The Navigator keeps its original "/" route alive even when
            // MaterialApp.home changes after login. A permanent session gate
            // lives *inside* that route and rebuilds its contents on auth
            // changes, so a successful login cannot leave LoginScreen visible.
            home: const _SessionGate(),
          );
          if (session.status != SessionStatus.loggedIn) return app;
          // The farm providers wrap the MaterialApp, not its `home`.
          // MaterialApp owns the Navigator, and a pushed route or dialog
          // is a *sibling* of `home` — so anything provided below it is
          // invisible to the Digital Twin screen, the notification panel
          // and every form opened with showDialog. Above it, they see
          // everything.
          return _FarmScope(key: ValueKey(session.user!.id), session: session, child: app);
        },
      ),
    );
  }
}

/// A stable home route: MaterialApp may retain its original Navigator
/// route after the session changes, so switching the home widget directly
/// between LoginScreen and _DataLoader does not actually navigate.
/// This gate watches the session *inside* the retained route.
class _SessionGate extends StatelessWidget {
  const _SessionGate();

  @override
  Widget build(BuildContext context) {
    final session = context.watch<SessionController>();
    if (session.status != SessionStatus.loggedIn || session.user == null) {
      return const LoginScreen();
    }
    return _DataLoader(user: session.user!);
  }
}

/// Everything behind the login — one provider tree per signed-in account.
/// Keyed on the user's id so handing the tablet to a colleague rebuilds
/// the tree rather than leaving the previous account's data behind it.
class _FarmScope extends StatelessWidget {
  const _FarmScope({super.key, required this.session, required this.child});
  final SessionController session;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final api = session.apiClient;
    // Uploaded photos (ADR-009) are addresses on the farm server the app uses,
    // served only with the sign-in.
    PhotoSlot.serverUrl = (path) => resolveServerPath(api.baseUrl, path);
    PhotoSlot.serverHeaders = () => {if (api.token != null) 'Authorization': 'Bearer ${api.token}'};
    final user = session.user!;
    return MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => AppNavigator()),
        ChangeNotifierProvider(create: (_) => SyncController(api: api)),
        ChangeNotifierProvider(create: (_) => AccessProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => NotificationsProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => EmployeesProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => AgricultureProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => TasksProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)),
        ChangeNotifierProvider(create: (_) => AnimalsProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)),
        ChangeNotifierProvider(create: (_) => LivestockProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => HerdRecordsProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => HealthRecordsProvider(apiClient: api, farmId: user.farmId)),
        ChangeNotifierProvider(create: (_) => FeedProvider(apiClient: api, farmId: user.farmId)),
        ChangeNotifierProvider(create: (_) => FeedingProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => NutritionProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => ApprovalsProvider(apiClient: api, currentUserId: user.id)),
        // Buying feed: suppliers' prices, orders, deliveries against them (Package 2).
        ChangeNotifierProvider(create: (_) => PurchaseOrdersProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => SilageProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => MaintenanceProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => AnimalPhotosProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => MilkSalesProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => FinanceProvider(apiClient: api)),
        // Is there a newer version of the app (checked after sign-in, then every few hours).
        ChangeNotifierProvider(create: (_) => AppUpdateProvider()..start()),
        ChangeNotifierProvider(create: (_) => ReportsProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => PharmacyProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => EmergencyProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => ProductionProvider(apiClient: api, farmId: user.farmId)),
        ChangeNotifierProvider(create: (_) => RecommendationsProvider(apiClient: api, farmId: user.farmId, currentUserId: user.id)),
        ChangeNotifierProvider(create: (_) => SalesProvider(apiClient: api, farmId: user.farmId)),
        ChangeNotifierProvider(create: (_) => MounehProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => VisitsProvider(apiClient: api)),
        ChangeNotifierProvider(create: (_) => IntelligenceProvider(apiClient: api)),
      ],
      child: child,
    );
  }
}

/// Loads the farm data once up front so screens can read it synchronously.
///
/// Permissions come first and alone: the navigation itself depends on
/// them, and a module the user does not hold should not be fetched at all.
/// The rest load together, and a module the user cannot see is skipped
/// rather than fetched and discarded.
class _DataLoader extends StatefulWidget {
  const _DataLoader({required this.user});
  final UserProfile user;

  @override
  State<_DataLoader> createState() => _DataLoaderState();
}

class _DataLoaderState extends State<_DataLoader> with WidgetsBindingObserver {
  // A successful password must never lead to an endless blank/loading
  // page. Fail visibly if the backend data does not load in finite time.
  late Future<void> _boot;

  // AccessProvider.load notifies its listeners synchronously before its
  // first await. Starting _startup from a lazy field read inside build()
  // caused "markNeedsBuild called during build" on successful login.
  // Queue it after the synchronous frame instead.
  Future<void> _startAfterBuild() =>
      Future<void>.delayed(Duration.zero, _startup).timeout(
        const Duration(seconds: 40),
        onTimeout: () => throw TimeoutException(
          'Loading farm permissions exceeded 40 seconds. '
          'The backend may not match this APK or the network may be unreachable.'),
      );

  void _retryStartup() {
    setState(() {
      _boot = _startAfterBuild();
    });
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _boot = _startAfterBuild();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  /// Picking the tablet back up is the most likely moment for it to be
  /// back in range — check there and then rather than waiting out the
  /// backoff timer.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed || !mounted) return;
    final sync = context.read<SyncController>();
    if (!sync.enabled) return;
    if (sync.online) {
      sync.syncNow();
    } else {
      context.read<SessionController>().apiClient.monitor.checkNow();
    }
  }

  Future<void> _startup() async {
    final sync = context.read<SyncController>();
    // Once the queue drains, throw away the local predictions and take the
    // server's version: real IDs, server-computed totals, fresh signals.
    sync.onSynced = (modules) => _refreshAll(only: modules);
    // Only permissions are required to construct the navigation. Previously
    // _refreshAll awaited every module (including slow third-party/server
    // reads) before AppShell could render, making a valid login look stuck.
    // Demo permissions are served entirely from the on-device snapshot.
    try {
      await context.read<AccessProvider>().load();
    } catch (e) {
      throw StateError('Farm permissions could not be loaded from '
          '${context.read<SessionController>().baseUrl}/me/access or /modules/catalog: $e');
    }
    if (!mounted) return;
    // Do not make the home page wait for notifications, feed, livestock,
    // health, or synchronization. Each provider notifies its own consumers
    // when its data arrives, and a failure in one module stays isolated.
    unawaited(Future<void>(() async {
      if (!mounted) return;
      await _refreshAll(skipAccess: true);
    }).catchError((Object error, StackTrace trace) {
      debugPrint('Origami: non-blocking farm data load failed: $error');
    }));
    unawaited(sync.start().catchError((Object error, StackTrace trace) {
      debugPrint('Origami: background sync startup error: $error');
    }));
  }

  /// Everything at sign-in; after a sync, only the modules whose writes
  /// landed ([only]: the outbox's module codes) — reloading the whole farm
  /// after every synced milk record was a large part of the app feeling slow.
  Future<void> _refreshAll({Set<String>? only, bool skipAccess = false}) async {
    final access = context.read<AccessProvider>();
    if (only == null && !skipAccess) {
      try {
        await access.load();
      } catch (e) {
        // Access permissions determine the whole navigation menu. Silently
        // swallowing an HTTP 404/401 here displays an apparently empty app
        // after credentials were accepted, hiding the real deployment bug.
        throw StateError('Farm permissions could not be loaded from '
            '${context.read<SessionController>().baseUrl}/me/access or /modules/catalog: $e');
      }
    }
    if (!mounted) return;
    // An unknown module code (an older outbox row) refreshes everything.
    final partial = only != null && !only.contains('');
    bool touched(List<String> modules) => !partial || modules.any(only.contains);

    // A failed module load must not take the whole app down with it — a
    // farm with no Visits data should still get its animals.
    Future<void> ifAllowed(String module, Future<void> Function() load) async {
      if (!access.isModuleAvailable(module) || !touched([module])) return;
      try {
        await load();
      } catch (_) {
        // Screens render their own empty/error state.
      }
    }

    await Future.wait([
      ifAllowed(FarmModuleShortcuts.tasks, () => context.read<TasksProvider>().load(includeRoster: access.isFullAccess)),
      if (access.isModuleAvailable(FarmModuleShortcuts.animals) && touched(const ['animals', 'animal_health', 'milk_production']))
        quietly(() => context.read<AnimalsProvider>().load()),
      ifAllowed(FarmModuleShortcuts.feed, () => context.read<FeedProvider>().load()),
      // The generic feed architecture: products, lots, formulas, programs,
      // today's plan. Same module as the stock screen it sits behind.
      // At sign-in only what recording a feeding needs; the rest of the feed
      // workspace (cover, costs, performance) loads when it is opened.
      ifAllowed(FarmModuleShortcuts.feed, () => context.read<FeedingProvider>().load(essentialsOnly: true)),
      // What waits for the manager, and what this person asked for: mixes,
      // corrections and requests to buy.
      if ((access.isModuleAvailable(FarmModuleShortcuts.feed) || access.isModuleAvailable('milk_production') || access.isModuleAvailable('inventory')) &&
          touched(const ['feed_nutrition', 'milk_production', 'inventory']))
        quietly(() => context.read<ApprovalsProvider>().load()),
      // The milk tank and the milk sold from it: the Milk page, Sales & Finance.
      if ((access.isModuleAvailable('milk_production') || access.isModuleAvailable(FarmModuleShortcuts.finance) || access.isModuleAvailable('sales')) &&
          touched(const ['milk_production', 'sales', 'finance']))
        quietly(() => context.read<MilkSalesProvider>().load()),
      // Sales, expenses and bills, who owes what, profit and loss, the rate.
      if ((access.isModuleAvailable(FarmModuleShortcuts.finance) || access.isModuleAvailable('sales') || access.isModuleAvailable('expenses')) &&
          touched(const ['sales', 'finance', 'expenses', 'milk_production']) &&
          context.read<FinanceProvider>().loaded)
        quietly(() => context.read<FinanceProvider>().load(
              sales: access.canSeeSales,
              expenses: access.canSeeExpenses,
              profitLoss: access.canSeeProfitLoss,
            )),
      // The farm pharmacy sits between stock and animal health: whoever
      // can see either gets the essential-medicine dashboard.
      if ((access.isModuleAvailable('inventory') || access.isModuleAvailable('animal_health')) && touched(const ['inventory', 'animal_health']))
        quietly(() => context.read<PharmacyProvider>().load()),
      // Emergency triage and approved protocols: animal health.
      if (access.isModuleAvailable('animal_health') && touched(const ['animal_health'])) quietly(() => context.read<EmergencyProvider>().load()),
      // Health cases and the farm's observations: the Health screen.
      if (access.isModuleAvailable('animal_health') && touched(const ['animal_health', 'animals'])) quietly(() => context.read<HealthRecordsProvider>().load()),
      // Milk, eggs and produce all read ProductionProvider; whoever holds
      // any of them gets it (its load tolerates a module the user lacks).
      if ((access.isModuleAvailable(FarmModuleShortcuts.produce) || access.isModuleAvailable('milk_production') || access.isModuleAvailable('egg_production')) &&
          touched(const ['produce_harvest', 'milk_production', 'egg_production']))
        quietly(() => context.read<ProductionProvider>().load()),
      // The herd's reproduction day: due dates, checks, the incubator.
      if (access.isModuleAvailable(FarmModuleShortcuts.animals) && touched(const ['animals', 'milk_production']))
        quietly(() => context.read<HerdRecordsProvider>().loadOverview()),
      ifAllowed(FarmModuleShortcuts.agriculture, () => context.read<AgricultureProvider>().load()),
      ifAllowed(FarmModuleShortcuts.ai, () => context.read<RecommendationsProvider>().load()),
      ifAllowed(FarmModuleShortcuts.finance, () => context.read<SalesProvider>().load()),
      ifAllowed(FarmModuleShortcuts.mouneh, () => context.read<MounehProvider>().load()),
      ifAllowed(FarmModuleShortcuts.visits, () => context.read<VisitsProvider>().load()),
      // The bell is for everyone: the backend already scopes its contents
      // to the modules this user holds.
      context.read<NotificationsProvider>().load(),
      // The farm's clock (I-16): the morning or afternoon milking is the
      // farm's hour, whatever zone this tablet or browser is set to.
      if (only == null) quietly(() => FarmClock.load(context.read<SessionController>().apiClient)),
      // The species catalog is reference data for anyone who sees an
      // animal anywhere — a herd card, a milk record, a flock — so it is
      // not gated on a module. Small, cached, and what the Add Animal
      // form resolves against with no signal.
      if (touched(const ['animals'])) quietly(() => context.read<LivestockProvider>().load()),
    ]);
  }

  /// A load whose failure the screens already handle with an empty state.
  Future<void> quietly(Future<void> Function() load) async {
    try {
      await load();
    } catch (_) {
      // Nothing cached yet and no network: the form says so itself.
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<void>(
      future: _boot,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return Scaffold(
            body: SafeArea(
              child: Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const CircularProgressIndicator(),
                    const SizedBox(height: 16),
                    const Text('Signed in. Loading farm permissions…'),
                    const SizedBox(height: 12),
                    TextButton(
                      onPressed: context.read<SessionController>().returnToLoginPreservingData,
                      child: const Text('Back to login (keep offline records)'),
                    ),
                  ],
                ),
              ),
            ),
          );
        }
        if (snapshot.hasError) {
          final server = context.read<SessionController>().baseUrl;
          return Scaffold(
            body: SafeArea(
              child: Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.error_outline, size: 40),
                      const SizedBox(height: 12),
                      const Text('Sign-in succeeded, but the farm could not open.',
                          style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
                      const SizedBox(height: 16),
                      SelectableText('Server: $server'),
                      const SizedBox(height: 8),
                      SelectableText('FARM STARTUP ERROR: ${snapshot.error}'),
                      const SizedBox(height: 16),
                      Wrap(
                        spacing: 12,
                        children: [
                          OutlinedButton(
                            onPressed: _retryStartup,
                            child: const Text('Retry loading'),
                          ),
                          TextButton(
                            onPressed: context.read<SessionController>().returnToLoginPreservingData,
                            child: const Text('Back to login (keep offline records)'),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
          );
        }
        final access = context.watch<AccessProvider>();
        final plan = buildNavForAccess(access);
        // Registered every build so the tab map follows a permission change
        // (a manager granting themselves a module mid-session, say).
        context.read<AppNavigator>().registerTabs(plan.moduleIndex);
        return AppShell(entries: plan.entries, screens: plan.screens);
      },
    );
  }
}

/// The module codes `_DataLoader` gates each fetch on, named for the
/// provider they belong to so the wiring above reads as a list of
/// "load this if they can see it".
class FarmModuleShortcuts {
  static const tasks = 'tasks';
  static const animals = 'animals';
  static const feed = 'feed_nutrition';
  static const produce = 'produce_harvest';
  static const agriculture = 'agriculture';
  static const ai = 'ai_intelligence';
  static const finance = 'finance';
  static const mouneh = 'mouneh_production';
  static const visits = 'farm_visits';
}
