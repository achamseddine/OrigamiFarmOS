import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../reports/reports_screen.dart' show ReportPreset, openReport;
import '../animals/animal_digital_twin_screen.dart';
import '../../core/widgets/directional_icon.dart';
import 'milk_handover_ui.dart';
import 'milk_sessions.dart';
import 'milk_sales_ui.dart';
import '../../domain/entities/access.dart';
import '../../providers/access_provider.dart';
import '../animals/animal_queue_screen.dart';
import '../approvals/approvals_card.dart';
import '../record/record_sheet.dart' show recordMilkFlow;
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/app_icon.dart';
import '../../core/widgets/charts/bar_trend_chart.dart';
import '../../core/widgets/hero_band.dart';
import '../../core/widgets/kpi_card.dart';
import '../../core/widgets/photo_slot.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/production_records.dart';
import '../../providers/animals_provider.dart';
import '../../providers/livestock_provider.dart';
import '../../providers/production_provider.dart';
import 'held_milk_card.dart';
import 'milk_awaiting_check_card.dart';
import '../intelligence/intelligence_panel.dart';

bool _isToday(DateTime d) {
  final now = DateTime.now();
  return d.year == now.year && d.month == now.month && d.day == now.day;
}

/// Sums [records] into one bucket per day for the last [days] days
/// (oldest first), keeping only records whose session matches [session].
/// Mirrors `ProductionProvider._sumByDay` but scoped to a single session
/// label, since the API doesn't split its own day-bucketed totals by
/// session.
List<double> _milkBySessionByDay(List<MilkRecord> records, String session, {int days = 7}) {
  final today = DateTime.now();
  final start = DateTime(today.year, today.month, today.day).subtract(Duration(days: days - 1));
  final buckets = List<double>.filled(days, 0);
  for (final r in records) {
    if (r.session != session) continue;
    final dayIndex = DateTime(r.recordedAt.year, r.recordedAt.month, r.recordedAt.day).difference(start).inDays;
    if (dayIndex >= 0 && dayIndex < days) buckets[dayIndex] += r.liters;
  }
  return buckets;
}

List<String> _last7DayLabels(BuildContext context) => [
  for (var i = 6; i >= 0; i--)
    i == 0
        ? context.t('today')
        : (i == 1 ? context.t('yesterday') : context.t('daysAgoShort').replaceFirst('{n}', '$i')),
];

class _Producer {
  const _Producer({required this.name, required this.breed, required this.liters});
  final String name;
  final String breed;
  final double liters;
}

List<_Producer> _topMilkProducers(List<MilkRecord> todaysRecords, AnimalsProvider animalsProvider, {int take = 5}) {
  if (animalsProvider.animals.isEmpty || todaysRecords.isEmpty) return [];
  final totals = <String, double>{};
  for (final r in todaysRecords) {
    totals[r.animalId] = (totals[r.animalId] ?? 0) + r.liters;
  }
  final entries = totals.entries.toList()..sort((a, b) => b.value.compareTo(a.value));
  final result = <_Producer>[];
  for (final e in entries.take(take)) {
    final animal = animalsProvider.byId(e.key);
    result.add(_Producer(name: animal.name, breed: animal.breed, liters: e.value));
  }
  return result;
}

class MilkProductionScreen extends StatelessWidget {
  const MilkProductionScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final production = context.watch<ProductionProvider>();
    final animalsProvider = context.watch<AnimalsProvider>();
    final access = context.watch<AccessProvider>();
    final canRecord = access.canCreate(FarmModule.milkProduction);
    final animals = animalsProvider.animals;
    final milkRecords = production.milkRecords;

    final morningByDay = _milkBySessionByDay(milkRecords, 'morning', days: 7);
    final eveningByDay = _milkBySessionByDay(milkRecords, 'evening', days: 7);
    final morningTotal = morningByDay.last;
    final eveningTotal = eveningByDay.last;
    final total = production.milkTodayL;
    final morningPct = total > 0 ? morningTotal / total * 100 : 0.0;
    final eveningPct = total > 0 ? eveningTotal / total * 100 : 0.0;

    // Whoever is lactating is milked — cows, goats, dairy ewes, or a
    // species this screen has never heard of. Counted per species for the
    // caption, named from the catalog.
    final lactating = animals.where((a) => a.lactating).toList();
    final lactatingBySpecies = <String, int>{};
    for (final a in lactating) {
      lactatingBySpecies.update(a.species, (n) => n + 1, ifAbsent: () => 1);
    }
    final avgPerAnimal = lactating.isNotEmpty ? total / lactating.length : 0.0;
    final livestock = context.watch<LivestockProvider>();
    final lang = Localizations.localeOf(context).languageCode;
    final lactatingSummary = lactatingBySpecies.isEmpty
        ? context.t('noneLactating')
        : lactatingBySpecies.entries.map((e) => '${e.value} ${livestock.speciesName(e.key, lang)}').join(' • ');

    final underWithdrawal = animals.where((a) => a.isUnderWithdrawal).toList();

    final todaysMilk = milkRecords.where((r) => _isToday(r.recordedAt)).toList();
    final producers = _topMilkProducers(todaysMilk, animalsProvider);

    // Milk recorded offline is nobody's stored or sold milk until the
    // server has checked it (I-11, ADR-008): shown apart, not in these.
    double destTotal(String dest) => todaysMilk.where((r) => r.destination == dest && !r.awaitingCheck).fold(0.0, (s, r) => s + r.liters);
    final waitingL = todaysMilk.where((r) => r.awaitingCheck).fold(0.0, (s, r) => s + r.liters);
    final storedL = destTotal('stored');
    final soldL = destTotal('sold');
    final processedL = destTotal('processed');
    final consumedL = destTotal('consumed');
    final destSum = storedL + soldL + processedL + consumedL;
    double destPct(double v) => destSum > 0 ? v / destSum * 100 : 0.0;

    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          HeroBand(
            eyebrow: context.t('ebProduction'),
            title: context.t('milkProductionTitle'),
            subtitle: context.t('milkProductionSubtitle'),
            icon: FarmIcon.milkBottle,
            // Milk is recorded from here too: one animal (with the day it
            // was milked — milk noted on paper is entered later), or the
            // whole milking as a queue.
            actions: [
              if (canRecord)
                HeroAction(primary: true, icon: FarmIcon.plus, label: context.t('recordMilk'), onPressed: () => recordMilkFlow(context)),
              if (canRecord)
                HeroAction(
                  icon: FarmIcon.cow,
                  label: context.t('queueMilking'),
                  onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AnimalQueueScreen())),
                ),
              // Milk stored in the tank is sold from here (v0.7.9).
              if (access.canSellMilk) HeroAction(icon: FarmIcon.money, label: context.t('msSellMilk'), onPressed: () => showSellMilkDialog(context)),
              if (access.canReadReport('milk'))
                HeroAction(icon: FarmIcon.report, label: context.t('rpMilkReport'), onPressed: () => openReport(context, 'milk')),
            ],
          ),
          const SizedBox(height: FarmSpacing.md),
          // Milk corrections waiting for the manager, or the answers to one's own.
          const ApprovalsCard(modules: {FarmModule.milkProduction}),
          // Milk recorded offline, until the server has checked it, and what
          // it refused (v0.8.11, I-11).
          const MilkAwaitingCheckCard(),
          // Milk kept but not saleable until reviewed (v0.8.5).
          const HeldMilkCard(),
          // After each milking: the calves, then the collector (v0.8.1).
          const MilkHandoverCard(),
          // Origami Intelligence (ADR-011): the herd's trend, forecast and drops.
          const IntelligencePanel(what: 'milk', contextType: 'milk'),
          // Milk against feed (Track B1): cost per litre, prices, mixes — only
          // for someone who may see both milk and feed.
          if (context.watch<AccessProvider>().canView(FarmModule.feedNutrition))
            const IntelligencePanel(what: 'dairy', contextType: 'dairy'),
          const SizedBox(height: FarmSpacing.md),
          // What is in the tank and the milk sold from it.
          const MilkTankCard(),
          const SizedBox(height: FarmSpacing.md),
          LayoutBuilder(builder: (context, c) {
            final perRow = c.maxWidth > 1100 ? 5 : (c.maxWidth > 700 ? 3 : 2);
            final w = (c.maxWidth - FarmSpacing.md * (perRow - 1)) / perRow;
            final cards = [
              KpiCard(icon: FarmIcon.milkBottle, label: context.t('milkToday'), value: total.toStringAsFixed(0), unit: context.t('liters')),
              KpiCard(icon: FarmIcon.sun, label: milkingRoundLabel(context, 'morning'), value: morningTotal.toStringAsFixed(0), unit: context.t('liters'), caption: '${morningPct.toStringAsFixed(0)}% of total'),
              KpiCard(icon: FarmIcon.leaf, label: milkingRoundLabel(context, 'evening'), value: eveningTotal.toStringAsFixed(0), unit: context.t('liters'), caption: '${eveningPct.toStringAsFixed(0)}% of total'),
              KpiCard(icon: FarmIcon.milkBottle, label: context.t('averagePerAnimal'), value: avgPerAnimal.toStringAsFixed(1), unit: context.t('liters'), caption: '${lactating.length} ${context.t('animalsMilked')}'),
              KpiCard(icon: FarmIcon.warning, label: context.t('underWithdrawal'), value: '${underWithdrawal.length}', caption: context.t('milkNotForSale'), tint: underWithdrawal.isEmpty ? null : FarmColors.warning),
            ];
            return Wrap(spacing: FarmSpacing.md, runSpacing: FarmSpacing.md, children: [for (final c2 in cards) SizedBox(width: w, child: c2)]);
          }),
          const SizedBox(height: FarmSpacing.md),
          LayoutBuilder(builder: (context, c) {
            final wide = c.maxWidth > kTabletBreakpoint;
            final chart = SectionCard(
              title: context.t('milkProductionLast7Days'),
              child: BarTrendChart(
                bars: [
                  for (var i = 0; i < 7; i++)
                    BarGroup(
                      label: _last7DayLabels(context)[i],
                      segments: [morningByDay[i], eveningByDay[i]],
                    ),
                ],
                overlayLine: [for (var i = 0; i < 7; i++) morningByDay[i] + eveningByDay[i]],
                height: 230,
              ),
            );
            // Every cow's milk, morning and afternoon: the milk report of today.
            final canReport = access.canReadReport('milk');
            final producersCard = SectionCard(
              title: context.t('topMilkProducersToday'),
              trailing: canReport ? context.t('viewAll') : null,
              onTrailingTap: canReport ? () => openReport(context, 'milk', preset: ReportPreset.today) : null,
              child: Column(
                children: [
                  if (producers.isEmpty)
                    Text(context.t('noMilkToday'), style: FarmTypography.textTheme.bodySmall)
                  else
                    for (var i = 0; i < producers.length; i++) ...[
                      _ProducerRow(rank: i + 1, producer: producers[i]),
                      const Divider(height: 16, color: FarmColors.border),
                    ],
                  if (canReport)
                    Align(
                      alignment: AlignmentDirectional.centerStart,
                      child: TextButton(
                        key: const ValueKey('milk-each-cow'),
                        onPressed: () => openReport(context, 'milk', preset: ReportPreset.today),
                        child: Text(context.t('milkEachCow')),
                      ),
                    ),
                ],
              ),
            );
            final withdrawal = SectionCard(
              child: underWithdrawal.isEmpty
                  ? Text(context.t('noneUnderWithdrawal'), style: FarmTypography.textTheme.bodySmall)
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(children: [
                          const Icon(Icons.warning_amber_rounded, color: FarmColors.danger, size: 20),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(context.t('underWithdrawalWarning'), style: FarmTypography.textTheme.titleSmall?.copyWith(color: FarmColors.danger)),
                          ),
                        ]),
                        const SizedBox(height: 6),
                        Text(context.t('cannotBeSoldToday'), style: FarmTypography.textTheme.bodySmall),
                        const SizedBox(height: 10),
                        for (final a in underWithdrawal)
                          InkWell(
                            onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => AnimalDigitalTwinScreen(animalId: a.id))),
                            borderRadius: BorderRadius.circular(FarmRadii.sm),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(vertical: 4),
                              child: Row(children: [
                            SizedBox(width: 40, height: 40, child: PhotoSlot(icon: FarmIcon.goat, filePath: a.photoPath)),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(a.name, style: FarmTypography.textTheme.titleSmall),
                                  Text('${context.t('reason')}: ${a.withdrawalReason ?? '—'}', style: FarmTypography.textTheme.bodySmall),
                                ],
                              ),
                            ),
                            const ForwardChevron(size: 16, color: FarmColors.muted),
                          ]),
                            ),
                          ),
                      ],
                    ),
            );
            if (!wide) {
              return Column(children: [chart, const SizedBox(height: FarmSpacing.md), producersCard, const SizedBox(height: FarmSpacing.md), withdrawal]);
            }
            return IntrinsicHeight(
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(flex: 5, child: chart),
                const SizedBox(width: FarmSpacing.md),
                Expanded(flex: 3, child: producersCard),
                const SizedBox(width: FarmSpacing.md),
                Expanded(flex: 3, child: withdrawal),
              ]),
            );
          }),
          const SizedBox(height: FarmSpacing.md),
          LayoutBuilder(builder: (context, c) {
            final wide = c.maxWidth > kTabletBreakpoint;
            final sessions = SectionCard(
              title: context.t('sessionOverview'),
              child: Row(children: [
                Expanded(child: _SessionTile(icon: FarmIcon.sun, label: milkingRoundLabel(context, 'morning'), value: morningTotal, sub: lactatingSummary)),
                const SizedBox(width: 10),
                Expanded(child: _SessionTile(icon: FarmIcon.sun, label: milkingRoundLabel(context, 'evening'), value: eveningTotal, sub: lactatingSummary)),
              ]),
            );
            final destination = SectionCard(
              title: context.t('milkDestinationToday'),
              trailing: access.canReadReport('milk') ? context.t('viewDestinationDetails') : null,
              onTrailingTap: access.canReadReport('milk') ? () => openReport(context, 'milk') : null,
              child: destSum == 0 && waitingL == 0
                  ? Text(context.t('noMilkToday'), style: FarmTypography.textTheme.bodySmall)
                  : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Expanded(child: _DestinationTile(icon: FarmIcon.milkBottle, label: context.t('stored'), value: '${storedL.toStringAsFixed(0)} L', pct: '${destPct(storedL).toStringAsFixed(0)}%')),
                      Expanded(child: _DestinationTile(icon: FarmIcon.tractor, label: context.t('sold'), value: '${soldL.toStringAsFixed(0)} L', pct: '${destPct(soldL).toStringAsFixed(0)}%')),
                      Expanded(child: _DestinationTile(icon: FarmIcon.inventory, label: context.t('processed'), value: '${processedL.toStringAsFixed(0)} L', pct: '${destPct(processedL).toStringAsFixed(0)}%')),
                      Expanded(child: _DestinationTile(icon: FarmIcon.leaf, label: context.t('consumed'), value: '${consumedL.toStringAsFixed(0)} L', pct: '${destPct(consumedL).toStringAsFixed(0)}%')),
                    ]),
                    if (waitingL > 0)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Text(context.t('macStoredNote').replaceAll('{liters}', waitingL.toStringAsFixed(waitingL == waitingL.roundToDouble() ? 0 : 1)),
                            key: const ValueKey('milk-waiting-note'), style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.warning)),
                      ),
                  ]),
            );
            if (!wide) {
              return Column(children: [sessions, const SizedBox(height: FarmSpacing.md), destination]);
            }
            return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: sessions),
              const SizedBox(width: FarmSpacing.md),
              Expanded(child: destination),
            ]);
          }),
        ],
      ),
    );
  }
}

class _ProducerRow extends StatelessWidget {
  const _ProducerRow({required this.rank, required this.producer});
  final int rank;
  final _Producer producer;

  @override
  Widget build(BuildContext context) {
    return Row(children: [
      SizedBox(width: 22, child: Text('$rank', style: FarmTypography.textTheme.titleSmall)),
      const SizedBox(width: 6),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(producer.name, style: FarmTypography.textTheme.titleSmall),
            Text(producer.breed, style: FarmTypography.textTheme.bodySmall),
          ],
        ),
      ),
      Text('${producer.liters.toStringAsFixed(1)} ${context.t('liters')}', style: FarmTypography.textTheme.titleSmall),
    ]);
  }
}

class _SessionTile extends StatelessWidget {
  const _SessionTile({required this.icon, required this.label, required this.value, required this.sub});
  final FarmIcon icon;
  final String label;
  final double value;
  final String sub;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: FarmColors.stone, borderRadius: BorderRadius.circular(FarmRadii.sm)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            AppIcon(icon, size: 16),
            const SizedBox(width: 6),
            Flexible(child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: FarmTypography.textTheme.bodySmall)),
          ]),
          const SizedBox(height: 6),
          Text('${value.toStringAsFixed(0)} ${context.t('liters')}', style: FarmTypography.textTheme.headlineMedium),
          Text(sub, style: const TextStyle(fontSize: 11, color: FarmColors.muted)),
          const SizedBox(height: 8),
          StatusPill(
            label: value > 0 ? context.t('completed') : context.t('noEntriesYet'),
            level: value > 0 ? FarmStatusLevel.good : FarmStatusLevel.neutral,
            dense: true,
          ),
        ],
      ),
    );
  }
}

class _DestinationTile extends StatelessWidget {
  const _DestinationTile({required this.icon, required this.label, required this.value, required this.pct});
  final FarmIcon icon;
  final String label;
  final String value;
  final String pct;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        AppIcon(icon, size: 18, color: FarmColors.cedar),
        const SizedBox(height: 6),
        Text(value, style: FarmTypography.textTheme.titleLarge),
        Text(label, style: FarmTypography.textTheme.bodySmall),
        Text(pct, style: const TextStyle(fontSize: 11, color: FarmColors.muted)),
      ],
    );
  }
}
