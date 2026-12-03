import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../approvals/approvals_card.dart';
import '../../api/api_client.dart';
import '../../auth/session_controller.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/alert_card.dart';
import '../../core/widgets/app_icon.dart';
import '../../core/widgets/charts/line_trend_chart.dart';
import '../../core/widgets/kpi_card.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../data/local/connection_monitor.dart';
import '../../app/app_navigator.dart';
import '../../domain/entities/access.dart';
import '../../domain/entities/inventory.dart';
import '../../domain/entities/task.dart';
import '../../providers/feed_provider.dart';
import '../../providers/access_provider.dart';
import '../animals/animal_quick_entry_screen.dart';
import '../../providers/notifications_provider.dart';
import '../../providers/production_provider.dart';
import '../../providers/tasks_provider.dart';
import '../navigation/entity_router.dart';
import '../priorities/priorities_screen.dart';
import '../priorities/priority_card.dart';
import '../../core/widgets/hero_band.dart';
import 'my_duties_card.dart';
import 'my_work_card.dart';
import 'today_routine_card.dart';

/// Screen 2 — Morning Briefing Dashboard. The default route after login
/// (tech spec §2 "Morning first: default route after login is Morning
/// Briefing").
///
/// There is no dedicated provider for this screen (by design — one screen,
/// one endpoint): it fetches `GET /morning-briefing` directly, the same
/// "fetch in initState, store in local State, render with a loading
/// fallback" pattern used by `SettingsScreen._loadFarm`. The KPI strip and
/// priorities come straight from that response; the animal/feed alert cards
/// and the milk/egg trend cards reuse the already-loaded `FeedProvider` /
/// `ProductionProvider` instead of a second fetch. The old fabricated
/// weekly-weather widget had no real backend source and is gone entirely;
/// the fixed "Today's Timeline" schedule is now built from the briefing's
/// own (real, farm-specific) `tasks` list sorted by due time.
/// The farm's line, at the far end of the morning band — the one place
/// in the app the brand speaks in its own voice, from the pack's hero
/// mock-up. It is two lines because the first is the name of the thing
/// and the second is what it does.
class _Motto extends StatelessWidget {
  const _Motto();

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Text(context.t('heroMotto1'), style: FarmTypography.display(size: 24).copyWith(color: FarmColors.cedar)),
        const SizedBox(height: 2),
        Text(
          context.t('heroMotto2'),
          style: FarmTypography.textTheme.bodyMedium?.copyWith(color: FarmColors.cedar2, fontWeight: FontWeight.w600),
        ),
      ],
    );
  }
}

class MorningBriefingScreen extends StatefulWidget {
  const MorningBriefingScreen({super.key});

  @override
  State<MorningBriefingScreen> createState() => _MorningBriefingScreenState();
}

class _MorningBriefingScreenState extends State<MorningBriefingScreen> {
  Map<String, dynamic>? _briefing;
  String? _error;

  /// Why the briefing could not be loaded, in the server's (or the
  /// client's) own words — shown under the headline so a blank morning
  /// screen is never a mystery, and sent back with a bug report as is.
  String? _errorDetail;
  bool _loading = false;
  ConnectionMonitor? _monitor;

  @override
  void initState() {
    super.initState();
    _monitor = context.read<SessionController>().apiClient.monitor..addListener(_onConnectionChanged);
    _load();
  }

  @override
  void dispose() {
    _monitor?.removeListener(_onConnectionChanged);
    super.dispose();
  }

  /// The briefing failed while the tablet thought it was offline (one
  /// timed-out request at sign-in is enough): the moment the farm server
  /// answers again, ask once more by itself.
  void _onConnectionChanged() {
    if (_briefing == null && !_loading && (_monitor?.online ?? false)) _load();
  }

  Future<void> _load() async {
    final session = context.read<SessionController>();
    _loading = true;
    try {
      final farmId = session.user!.farmId;
      final json = await session.apiClient.get('/morning-briefing', query: {'farm_id': farmId}) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        _briefing = json;
        _error = null;
        _errorDetail = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = context.t('briefingLoadFailed');
        _errorDetail = e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = context.t('briefingLoadFailed');
        _errorDetail = '$e';
      });
    } finally {
      _loading = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final briefing = _briefing;
    if (briefing == null) {
      final error = _error;
      if (error == null) {
        return Center(child: Text(context.t('loading'), style: FarmTypography.textTheme.bodyMedium));
      }
      final detail = _errorDetail;
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(FarmSpacing.lg),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(error, style: FarmTypography.textTheme.bodyMedium, textAlign: TextAlign.center),
              if (detail != null && detail.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: FarmSpacing.sm),
                  child: SelectableText(
                    detail,
                    textAlign: TextAlign.center,
                    style: FarmTypography.textTheme.bodySmall
                        ?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
                  ),
                ),
              const SizedBox(height: FarmSpacing.md),
              FilledButton.icon(
                onPressed: _loading ? null : _load,
                icon: const Icon(Icons.refresh),
                label: Text(context.t('retry')),
              ),
            ],
          ),
        ),
      );
    }

    final kpis = Map<String, dynamic>.from(briefing['kpis'] as Map? ?? {});
    final priorities = List<Map<String, dynamic>>.from(briefing['priorities'] as List? ?? []);
    final tasksTimeline = List<Map<String, dynamic>>.from(briefing['tasks'] as List? ?? []);
    final session = context.read<SessionController>();
    var managerName = (briefing['manager_name'] as String?)?.trim() ?? '';
    if (managerName.isEmpty) managerName = session.user?.name ?? '';

    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          HeroBand(
            eyebrow: context.t('myDayEyebrow'),
            title: managerName.isEmpty
                ? context.t('goodMorning')
                : '${context.t('goodMorning')}، $managerName',
            subtitle: context.t('morningSubline'),
            icon: FarmIcon.sun,
            trailing: const _Motto(),
            actions: [
              if ([FarmModule.milkProduction, FarmModule.feedNutrition, FarmModule.animalHealth, FarmModule.animals]
                  .any(context.watch<AccessProvider>().canCreate))
                // The worker's first move at the barn door: point the
                // tablet at a label.
                HeroAction(
                  icon: FarmIcon.qr,
                  label: context.t('qrScanAnimal'),
                  primary: true,
                  onPressed: () => Navigator.of(context).push(
                    MaterialPageRoute(builder: (_) => const AnimalQuickEntryScreen(startWithCamera: true)),
                  ),
                ),
            ],
          ),
          const SizedBox(height: FarmSpacing.lg),
          // What waits for the manager's approval — or, for an employee,
          // what became of what they asked for.
          const ApprovalsCard(),
          _KpiStrip(kpis: kpis),
          const SizedBox(height: FarmSpacing.lg),
          // The animals and duties this person is responsible for.
          const MyDutiesCard(),
          // My own hours today, put on the work they were spent on (W11).
          const MyWorkCard(),
          // The day's husbandry routine, ticked off from today's records.
          const TodayRoutineCard(),
          const SizedBox(height: FarmSpacing.md),
          LayoutBuilder(builder: (context, constraints) {
            final wide = constraints.maxWidth > kTabletBreakpoint;
            final columns = <Widget>[
              const _PrioritiesCard(),
              Column(children: [_AnimalAlertsCard(priorities: priorities), const SizedBox(height: FarmSpacing.md), const _FeedWarningsCard()]),
              const Column(children: [_MilkTodayCard(), SizedBox(height: FarmSpacing.md), _EggProductionCard()]),
              const _TasksCard(),
            ];
            if (!wide) {
              return Column(
                children: [for (final c in columns) ...[c, const SizedBox(height: FarmSpacing.md)]],
              );
            }
            return IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(flex: 5, child: columns[0]),
                  const SizedBox(width: FarmSpacing.md),
                  Expanded(flex: 4, child: columns[1]),
                  const SizedBox(width: FarmSpacing.md),
                  Expanded(flex: 4, child: columns[2]),
                  const SizedBox(width: FarmSpacing.md),
                  Expanded(flex: 4, child: columns[3]),
                ],
              ),
            );
          }),
          const SizedBox(height: FarmSpacing.md),
          _TimelineCard(tasks: tasksTimeline),
        ],
      ),
    );
  }
}

class _KpiStrip extends StatelessWidget {
  const _KpiStrip({required this.kpis});
  final Map<String, dynamic> kpis;

  @override
  Widget build(BuildContext context) {
    final animals = (kpis['animals'] as num?)?.toInt() ?? 0;
    final milkToday = (kpis['milk_today_l'] as num?)?.toDouble() ?? 0;
    final eggsToday = (kpis['eggs_today'] as num?)?.toInt() ?? 0;
    final activeFields = (kpis['active_fields'] as num?)?.toInt() ?? 0;
    final openAlerts = (kpis['open_alerts'] as num?)?.toInt() ?? 0;
    final tasksDue = (kpis['tasks_due'] as num?)?.toInt() ?? 0;
    return LayoutBuilder(builder: (context, constraints) {
      final perRow = constraints.maxWidth > 1100 ? 6 : (constraints.maxWidth > 720 ? 3 : 2);
      final cardWidth = (constraints.maxWidth - FarmSpacing.md * (perRow - 1)) / perRow;
      // Each roundel is the colour of its subject, not of its mood, so
      // the strip is findable by colour before it is read — the milk
      // tile is the same blue as the milk tab and the milk sheet.
      final navigator = context.read<AppNavigator>();
      final cards = [
        KpiCard(
          icon: FarmIcon.cow,
          label: context.t('kpiAnimals'),
          value: '$animals',
          accent: FarmColors.cedar,
          onTap: () => navigator.goToModule(FarmModule.animals),
        ),
        KpiCard(
          icon: FarmIcon.milkBottle,
          label: context.t('kpiMilkToday'),
          value: milkToday.toStringAsFixed(0),
          unit: context.t('liters'),
          accent: FarmColors.milkBlue,
          onTap: () => navigator.goToModule(FarmModule.milkProduction),
        ),
        KpiCard(
          icon: FarmIcon.egg,
          label: context.t('kpiEggsToday'),
          value: '$eggsToday',
          accent: FarmColors.gold,
          onTap: () => navigator.goToModule(FarmModule.eggProduction),
        ),
        KpiCard(
          icon: FarmIcon.leaf,
          label: context.t('kpiActiveCrops'),
          value: '$activeFields',
          accent: FarmColors.olive,
          onTap: () => navigator.goToModule(FarmModule.agriculture),
        ),
        KpiCard(
          icon: FarmIcon.warning,
          label: context.t('kpiOpenAlerts'),
          value: '$openAlerts',
          accent: FarmColors.danger,
          tint: openAlerts > 0 ? FarmColors.danger : null,
          caption: openAlerts > 0 ? context.t('needsAttention') : null,
        ),
        KpiCard(
          icon: FarmIcon.task,
          label: context.t('kpiTasksDue'),
          value: '$tasksDue',
          caption: context.t('today'),
          accent: FarmColors.cedar2,
          onTap: () => navigator.goToModule(FarmModule.tasks),
        ),
      ];
      return Wrap(
        spacing: FarmSpacing.md,
        runSpacing: FarmSpacing.md,
        children: [for (final c in cards) SizedBox(width: cardWidth, child: c)],
      );
    });
  }
}

FarmIcon _iconForCategory(String category) => switch (category) {
      'health' => FarmIcon.heart,
      'feed' => FarmIcon.feedBag,
      'egg' => FarmIcon.egg,
      'withdrawal' => FarmIcon.warning,
      'harvest' => FarmIcon.leaf,
      'finance' => FarmIcon.money,
      _ => FarmIcon.warning,
    };

FarmStatusLevel _levelForPriority(String priority) => switch (priority) {
      'high' => FarmStatusLevel.alert,
      'medium' => FarmStatusLevel.watch,
      _ => FarmStatusLevel.good,
    };

/// Today's Priorities (tech spec §4/§5).
///
/// Reads the live priority feed rather than the briefing's own snapshot,
/// so every card carries the `entityType`/`entityId` that makes it
/// tappable, and "Expand" opens the full filtered list.
class _PrioritiesCard extends StatelessWidget {
  const _PrioritiesCard();

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<NotificationsProvider>();
    final all = provider.priorities;
    final top = all.take(4).toList();

    return SectionCard(
      title: context.t('todaysPriorities'),
      subtitle: all.length > top.length ? '${all.length} ${context.t('itemsTotal')}' : null,
      trailing: context.t('expand'),
      onTrailingTap: () => Navigator.of(context).push(
        MaterialPageRoute(builder: (_) => const PrioritiesScreen()),
      ),
      child: top.isEmpty
          ? Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Row(children: [
                const AppIcon(FarmIcon.check, size: 18, color: FarmColors.success),
                const SizedBox(width: 8),
                Text(context.t('nothingNeedsAttention'), style: FarmTypography.textTheme.bodySmall),
              ]),
            )
          : Column(
              children: [
                for (final item in top) ...[
                  PriorityCard(priority: item, dense: true),
                  const SizedBox(height: 8),
                ],
                if (all.length > top.length)
                  Align(
                    alignment: AlignmentDirectional.centerStart,
                    child: TextButton.icon(
                      onPressed: () => Navigator.of(context).push(
                        MaterialPageRoute(builder: (_) => const PrioritiesScreen()),
                      ),
                      icon: const Icon(Icons.open_in_full, size: 15),
                      label: Text('${context.t('viewAll')} (${all.length})'),
                    ),
                  ),
              ],
            ),
    );
  }
}

class _AnimalAlertsCard extends StatelessWidget {
  const _AnimalAlertsCard({required this.priorities});
  final List<Map<String, dynamic>> priorities;

  @override
  Widget build(BuildContext context) {
    final animalAlerts = priorities.where((p) => p['category'] == 'health').take(2).toList();
    return SectionCard(
      title: context.t('animalAlerts'),
      trailing: context.t('viewAll'),
      onTrailingTap: () => context.read<AppNavigator>().goToModule(FarmModule.animalHealth),
      child: animalAlerts.isEmpty
          ? Text(context.t('noAnimalAlerts'), style: FarmTypography.textTheme.bodySmall)
          : Column(
              children: [
                for (var i = 0; i < animalAlerts.length; i++) ...[
                  AlertCard(
                    icon: FarmIcon.cow,
                    title: animalAlerts[i]['entity_label'] as String? ?? (animalAlerts[i]['title'] as String? ?? '—'),
                    level: _levelForPriority(animalAlerts[i]['priority'] as String? ?? ''),
                    evidence: [animalAlerts[i]['title'] as String? ?? ''],
                    // The briefing's own priority rows are recommendations;
                    // opening one shows the animal or record behind it.
                    onTap: () => EntityRouter.openEntityOrExplain(
                      context,
                      'recommendation',
                      animalAlerts[i]['id'] as String?,
                    ),
                  ),
                  if (i != animalAlerts.length - 1) const SizedBox(height: 8),
                ],
              ],
            ),
    );
  }
}

class _FeedWarningsCard extends StatelessWidget {
  const _FeedWarningsCard();

  @override
  Widget build(BuildContext context) {
    final items = context.watch<FeedProvider>().items.where((i) => i.status != StockStatus.good).toList();
    return SectionCard(
      title: context.t('feedWarnings'),
      trailing: context.t('manageFeed'),
      onTrailingTap: () => context.read<AppNavigator>().goToModule(FarmModule.feedNutrition),
      child: items.isEmpty
          ? Text(context.t('noFeedWarnings'), style: FarmTypography.textTheme.bodySmall)
          : AlertCard(
              icon: FarmIcon.feedBag,
              title: '${context.t('lowFeed')}: ${items.first.name}',
              level: items.first.status == StockStatus.critical ? FarmStatusLevel.alert : FarmStatusLevel.watch,
              evidence: ['${items.first.currentQty.toStringAsFixed(1)} ${items.first.unit} remaining', context.t('reorderRecommended')],
              onTap: () => EntityRouter.openEntityOrExplain(context, 'inventory_item', items.first.id),
            ),
    );
  }
}

class _MilkTodayCard extends StatelessWidget {
  const _MilkTodayCard();

  @override
  Widget build(BuildContext context) {
    final production = context.watch<ProductionProvider>();
    final trend = production.milkByDay();
    final today = production.milkTodayL;
    final yesterday = trend.length > 1 ? trend[trend.length - 2] : 0.0;
    final delta = today - yesterday;
    return SectionCard(
      title: context.t('milkToday'),
      trailing: context.t('viewMilkHistory'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          RichText(
            text: TextSpan(
              children: [
                TextSpan(text: '${today.toStringAsFixed(0)} ', style: FarmTypography.textTheme.headlineMedium),
                TextSpan(text: context.t('liters'), style: FarmTypography.textTheme.bodyMedium),
              ],
            ),
          ),
          Text(
            '${delta >= 0 ? '+' : ''}${delta.toStringAsFixed(0)} L ${context.t('vsYesterday')}',
            style: TextStyle(color: delta >= 0 ? FarmColors.success : FarmColors.danger, fontSize: 12, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          LineTrendChart(values: trend, height: 70, showDots: false),
        ],
      ),
    );
  }
}

class _EggProductionCard extends StatelessWidget {
  const _EggProductionCard();

  @override
  Widget build(BuildContext context) {
    final production = context.watch<ProductionProvider>();
    final trend = production.eggsByDay();
    final today = production.eggsToday;
    final yesterday = trend.length > 1 ? trend[trend.length - 2] : 0.0;
    final delta = today - yesterday;
    return SectionCard(
      title: context.t('eggProduction'),
      trailing: context.t('viewEggHistory'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('$today', style: FarmTypography.textTheme.headlineMedium),
          Text(
            '${delta >= 0 ? '+' : ''}${delta.toStringAsFixed(0)} ${context.t('vsYesterday')}',
            style: TextStyle(color: delta >= 0 ? FarmColors.success : FarmColors.danger, fontSize: 12, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          LineTrendChart(values: trend, height: 70, showDots: false, color: FarmColors.gold),
        ],
      ),
    );
  }
}

class _TasksCard extends StatelessWidget {
  const _TasksCard();

  @override
  Widget build(BuildContext context) {
    final tasks = context.watch<TasksProvider>().tasks;
    return SectionCard(
      title: context.t('todaysTasks'),
      trailing: context.t('viewAll'),
      child: tasks.isEmpty
          ? Text(context.t('noTasksYet'), style: FarmTypography.textTheme.bodySmall)
          : Column(
              children: [
                for (final task in tasks) ...[
                  _TaskRow(task: task),
                  const SizedBox(height: 4),
                ],
              ],
            ),
    );
  }
}

class _TaskRow extends StatelessWidget {
  const _TaskRow({required this.task});
  final FarmTask task;

  @override
  Widget build(BuildContext context) {
    final done = task.status == TaskStatus.done;
    return InkWell(
      onTap: () => context.read<TasksProvider>().toggle(task.id),
      borderRadius: BorderRadius.circular(FarmRadii.xs),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              done ? Icons.check_circle : Icons.radio_button_unchecked,
              size: 20,
              color: done ? FarmColors.success : FarmColors.muted,
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    task.title,
                    style: FarmTypography.textTheme.titleSmall?.copyWith(
                      decoration: done ? TextDecoration.lineThrough : null,
                      color: done ? FarmColors.muted : FarmColors.ink,
                    ),
                  ),
                  Text(task.category, style: FarmTypography.textTheme.bodySmall),
                ],
              ),
            ),
            Text(
              TimeOfDay.fromDateTime(task.dueAt).format(context),
              style: const TextStyle(fontSize: 12, color: FarmColors.muted, fontWeight: FontWeight.w600),
            ),
          ],
        ),
      ),
    );
  }
}

/// Real substitute for the old fixed "6 AM Milking / 9 AM Health Checks…"
/// fabricated schedule: the briefing's own `tasks` (every not-done task for
/// the farm today), sorted by due time.
class _TimelineCard extends StatelessWidget {
  const _TimelineCard({required this.tasks});
  final List<Map<String, dynamic>> tasks;

  @override
  Widget build(BuildContext context) {
    final sorted = [...tasks]..sort((a, b) {
        final ad = a['due_at'] as String?;
        final bd = b['due_at'] as String?;
        if (ad == null && bd == null) return 0;
        if (ad == null) return 1;
        if (bd == null) return -1;
        return ad.compareTo(bd);
      });
    final shown = sorted.take(8).toList();
    return SectionCard(
      title: context.t('todaysTimeline'),
      child: shown.isEmpty
          ? Text(context.t('noTasksToday'), style: FarmTypography.textTheme.bodySmall)
          : SizedBox(
              height: 84,
              child: Row(
                children: [
                  for (var i = 0; i < shown.length; i++) ...[
                    Expanded(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Container(
                            width: 34,
                            height: 34,
                            decoration: const BoxDecoration(color: FarmColors.mist, shape: BoxShape.circle),
                            child: Center(child: Icon(Icons.circle, size: 8, color: FarmColors.cedar)),
                          ),
                          const SizedBox(height: 6),
                          Text(_timeLabel(context, shown[i]['due_at'] as String?), style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700)),
                          Text(
                            shown[i]['title'] as String? ?? '',
                            textAlign: TextAlign.center,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 10, color: FarmColors.muted),
                          ),
                        ],
                      ),
                    ),
                    if (i != shown.length - 1) const SizedBox(width: 2, child: Divider(color: FarmColors.border, height: 1)),
                  ],
                ],
              ),
            ),
    );
  }

  String _timeLabel(BuildContext context, String? dueAt) {
    if (dueAt == null) return '—';
    final dt = DateTime.tryParse(dueAt);
    if (dt == null) return '—';
    return TimeOfDay.fromDateTime(dt).format(context);
  }
}
