import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/personnel.dart';
import '../../providers/employees_provider.dart';

String _h(double v) => v.toStringAsFixed(v % 1 == 0 ? 0 : 1);
String _usd(double v) => '${v.toStringAsFixed(v >= 1000 ? 0 : 2)} USD';

/// Where each person's hours went on the day shown (vision gap W10): hours at
/// work against hours on work — the dairy herd, a crop cycle, a work order,
/// an activity — and the hours on no work. Adding time is three taps: the
/// work, the hours, save. Work recorded elsewhere (crop operations, work
/// order labour, visit rosters) shows here as it is and is corrected there.
class WorkTimeCard extends StatefulWidget {
  const WorkTimeCard({super.key});

  @override
  State<WorkTimeCard> createState() => _WorkTimeCardState();
}

class _WorkTimeCardState extends State<WorkTimeCard> {
  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (!mounted) return;
      final p = context.read<EmployeesProvider>();
      p.loadWorkTime(p.attendanceDay.isEmpty ? DateTime.now() : DateTime.parse(p.attendanceDay));
    });
  }

  void _say(WriteResult result) {
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final p = context.watch<EmployeesProvider>();
    final rows = p.workDay.where((r) => r.attendance == 'present' || r.work.isNotEmpty).toList();
    return SectionCard(
      key: const ValueKey('work-time-card'),
      title: context.t('wtTitle'),
      subtitle: context.t('wtSubtitle'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (rows.isEmpty) Text(context.t('wtNone'), style: FarmTypography.textTheme.bodySmall),
        for (final r in rows) _person(context, p, r),
      ]),
    );
  }

  Widget _person(BuildContext context, EmployeesProvider p, WorkDayRow r) {
    final summary = [
      if (r.hoursAtWork != null) context.t('wtAtWork').replaceAll('{h}', _h(r.hoursAtWork!)),
      context.t('wtOnWork').replaceAll('{h}', _h(r.hoursOnWork)),
      if (r.hoursUnallocated > 0) context.t('wtUnallocated').replaceAll('{h}', _h(r.hoursUnallocated)),
    ].join(' · ');
    return Padding(
      key: ValueKey('work-time-${r.userId}'),
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(r.name, style: FarmTypography.textTheme.titleSmall)),
          if (r.hoursOverallocated > 0)
            StatusPill(
                key: ValueKey('work-time-over-${r.userId}'),
                label: context.t('wtOver').replaceAll('{h}', _h(r.hoursOverallocated)),
                level: FarmStatusLevel.alert,
                dense: true),
          if (r.attendance != 'present' && r.work.isNotEmpty)
            StatusPill(label: context.t('wtNoAttendance'), level: FarmStatusLevel.watch, dense: true),
          TextButton.icon(
            key: ValueKey('work-time-add-${r.userId}'),
            onPressed: () => _add(context, p, r),
            icon: const Icon(Icons.add, size: 16),
            label: Text(context.t('wtAdd')),
          ),
        ]),
        Text(summary, style: FarmTypography.textTheme.bodySmall),
        for (final w in r.work)
          Row(children: [
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                '${_h(w.hours)} h · ${w.targetType == 'activity' ? context.t('wtActivity_${w.targetId}') : w.targetLabel}${w.task != null && w.isEntry ? ' · ${context.t('wtTask_${w.task}')}' : ''}'
                '${w.isEntry ? '' : ' · ${context.t('wtSource_${w.sourceType}')}'}${w.pending ? ' · ${context.t('attWaiting')}' : ''}',
                style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.ink),
              ),
            ),
            if (w.isEntry && !w.pending)
              IconButton(
                key: ValueKey('work-time-void-${w.sourceId}'),
                tooltip: context.t('wtCorrect'),
                icon: const Icon(Icons.undo, size: 18),
                onPressed: () => _void(context, p, r, w),
              ),
          ]),
      ]),
    );
  }

  Future<void> _add(BuildContext context, EmployeesProvider p, WorkDayRow r) async {
    final t = p.workTargets;
    final options = [...t.groups, ...t.cropCycles, ...t.workOrders, ...t.activities];
    WorkTarget? target;
    double? hours = r.hoursUnallocated > 0 ? r.hoursUnallocated : null;
    String? task;
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => StatefulBuilder(
        builder: (d, setLocal) => AlertDialog(
          title: Text(d.t('wtAddTitle').replaceAll('{name}', r.name)),
          content: SizedBox(
            width: 520,
            child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(d.t('wtWhat'), style: FarmTypography.textTheme.titleSmall),
                Wrap(spacing: 6, runSpacing: 6, children: [
                  for (final o in options)
                    ChoiceChip(
                      key: ValueKey('wt-target-${o.type}-${o.id}'),
                      label: Text(o.type == 'activity' ? d.t('wtActivity_${o.id}') : o.label),
                      avatar: Icon(_icon(o.type), size: 16),
                      selected: target == o,
                      onSelected: (_) => setLocal(() => target = o),
                    ),
                ]),
                const SizedBox(height: 10),
                Text(d.t('wtHours'), style: FarmTypography.textTheme.titleSmall),
                Wrap(spacing: 6, children: [
                  for (final h in const [0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0])
                    ChoiceChip(key: ValueKey('wt-hours-${_h(h)}'), label: Text('${_h(h)} h'), selected: hours == h, onSelected: (_) => setLocal(() => hours = h)),
                  if (hours != null && !const [0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0].contains(hours))
                    ChoiceChip(label: Text('${_h(hours!)} h'), selected: true, onSelected: (_) {}),
                ]),
                const SizedBox(height: 10),
                Text(d.t('wtTaskOptional'), style: FarmTypography.textTheme.titleSmall),
                Wrap(spacing: 6, runSpacing: 6, children: [
                  for (final k in t.tasks)
                    ChoiceChip(
                      key: ValueKey('wt-task-$k'),
                      label: Text(d.t('wtTask_$k')),
                      selected: task == k,
                      onSelected: (on) => setLocal(() => task = on ? k : null),
                    ),
                ]),
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
            FilledButton(
              key: const ValueKey('wt-save'),
              onPressed: target != null && hours != null ? () => Navigator.of(d).pop(true) : null,
              child: Text(d.t('save')),
            ),
          ],
        ),
      ),
    );
    if (ok != true || target == null || hours == null) return;
    _say(await p.recordWorkTime(r.userId, target!, hours!, task: task));
  }

  Future<void> _void(BuildContext context, EmployeesProvider p, WorkDayRow r, WorkItem w) async {
    final text = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(d.t('wtCorrectTitle')),
        content: TextField(key: const ValueKey('wt-void-reason'), controller: text, maxLength: 300, autofocus: true,
            decoration: InputDecoration(labelText: d.t('wtReason'))),
        actions: [
          TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
          FilledButton(key: const ValueKey('wt-void-save'), onPressed: () => Navigator.of(d).pop(true), child: Text(d.t('save'))),
        ],
      ),
    );
    if (ok != true || text.text.trim().isEmpty) return;
    _say(await p.voidWorkTime(r.userId, w, text.text));
  }

  static IconData _icon(String type) => switch (type) {
        'group' => Icons.pets,
        'crop_cycle' => Icons.grass,
        'work_order' => Icons.build,
        _ => Icons.work_outline,
      };
}

/// The month's labour by the work it was spent on (W10): hours and cost per
/// group, crop cycle, work order and activity, what is unallocated or
/// unpriced, what looks wrong — and, on a tap, every line behind a cost: who,
/// which day, which rate, which record.
class LabourCostCard extends StatefulWidget {
  const LabourCostCard({super.key});

  @override
  State<LabourCostCard> createState() => _LabourCostCardState();
}

class _LabourCostCardState extends State<LabourCostCard> {
  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (mounted) context.read<EmployeesProvider>().loadAttribution();
    });
  }

  @override
  Widget build(BuildContext context) {
    final a = context.watch<EmployeesProvider>().attribution;
    return SectionCard(
      key: const ValueKey('labour-cost-card'),
      title: context.t('wcTitle'),
      subtitle: context.t('wcSubtitle'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (a.targets.isEmpty) Text(context.t('wcNone'), style: FarmTypography.textTheme.bodySmall),
        for (final t in a.targets)
          InkWell(
            key: ValueKey('lc-target-${t.type}-${t.id}'),
            onTap: () => _lines(context, a, t),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 5),
              child: Row(children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(t.type == 'activity' ? context.t('wtActivity_${t.id}') : t.label, style: FarmTypography.textTheme.titleSmall),
                    Text(
                      [
                        context.t('wcCentre_${t.costCentre}'),
                        '${_h(t.hours)} h',
                        if (t.unpricedHours > 0) context.t('wcUnpricedHours').replaceAll('{h}', _h(t.unpricedHours)),
                      ].join(' · '),
                      style: FarmTypography.textTheme.bodySmall,
                    ),
                  ]),
                ),
                if (t.cost != null) Text(_usd(t.cost!), style: FarmTypography.textTheme.titleSmall),
                if (t.cost != null && !t.complete) ...[
                  const SizedBox(width: 6),
                  StatusPill(label: context.t('wcPartial'), level: FarmStatusLevel.watch, dense: true),
                ],
                const Icon(Icons.chevron_right, size: 18),
              ]),
            ),
          ),
        const Divider(height: 18, color: FarmColors.border),
        Text(
          context
              .t('wcTotals')
              .replaceAll('{at}', _h(a.hoursAtWork))
              .replaceAll('{on}', _h(a.hoursOnWork))
              .replaceAll('{un}', _h(a.hoursUnallocated)),
          key: const ValueKey('lc-totals'),
          style: FarmTypography.textTheme.bodySmall,
        ),
        if (a.withMoney && a.allocatedCost != null)
          Text(
            context.t('wcMoney').replaceAll('{alloc}', _usd(a.allocatedCost!)).replaceAll('{unalloc}', _usd(a.unallocatedCost ?? 0)),
            key: const ValueKey('lc-money'),
            style: FarmTypography.textTheme.titleSmall,
          ),
        if (a.costCentres.isNotEmpty)
          Text(a.costCentres.entries.map((e) => '${context.t('wcCentre_${e.key}')} ${_usd(e.value)}').join(' · '),
              style: FarmTypography.textTheme.bodySmall),
        for (final (i, f) in a.flags.indexed)
          Padding(
            key: ValueKey('lc-flag-$i'),
            padding: const EdgeInsets.only(top: 8),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(f.message, style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.dangerInk, fontWeight: FontWeight.w600)),
              Text(f.action, style: FarmTypography.textTheme.bodySmall),
            ]),
          ),
      ]),
    );
  }

  Future<void> _lines(BuildContext context, LabourAttribution a, AttributionTarget t) => showDialog<void>(
        context: context,
        builder: (d) => AlertDialog(
          title: Text(t.type == 'activity' ? d.t('wtActivity_${t.id}') : t.label),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                for (final l in a.linesOf(t))
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Text(
                      [
                        '${l.day} · ${l.name} · ${_h(l.hours)} h',
                        if (l.rateBasis != null) '${l.rateAmount?.toStringAsFixed(2)} ${l.rateCurrency} ${d.t('pay_${l.rateBasis}')}',
                        if (l.cost != null) '= ${_usd(l.cost!)} (${d.t('wcBasis_${l.basis}')})',
                        if (l.unpricedReason != null) d.t('wcWhy_${l.unpricedReason}'),
                        d.t('wtSource_${l.sourceType}'),
                      ].join(' · '),
                      style: FarmTypography.textTheme.bodySmall,
                    ),
                  ),
              ]),
            ),
          ),
          actions: [TextButton(onPressed: () => Navigator.of(d).pop(), child: Text(d.t('close')))],
        ),
      );
}
