import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../domain/entities/personnel.dart';
import '../../providers/employees_provider.dart';
import '../employees/work_time_card.dart';

String _h(double v) => v.toStringAsFixed(v % 1 == 0 ? 0 : 1);

/// My Day (vision gap W11): the signed-in person's own hours today — at work
/// against on work — and the work they look after as one-tap chips, so the
/// time is put where it was spent by the person who spent it. Their own
/// entries are corrected here with a reason; offline they wait to be sent.
/// They clock in and out here too (W12): the day's attendance from their own
/// tablet, at the time of the tap.
class MyWorkCard extends StatefulWidget {
  const MyWorkCard({super.key});

  @override
  State<MyWorkCard> createState() => _MyWorkCardState();
}

class _MyWorkCardState extends State<MyWorkCard> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final p = context.read<EmployeesProvider>();
      p.loadMyWork();
      p.loadMyClock();
    });
  }

  void _say(WriteResult result) {
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
    ));
  }

  Future<void> _put(EmployeesProvider p, WorkDayRow me, {WorkTarget? preselect}) async {
    final picked = await pickWork(context,
        title: context.t('myWorkAddTitle'),
        targets: p.workTargets,
        defaultHours: me.hoursUnallocated,
        first: p.mySuggested,
        preselect: preselect);
    if (picked == null) return;
    _say(await p.recordWorkTime(me.userId, picked.target, picked.hours, task: picked.task, day: p.myWorkDay));
  }

  /// Clock in, the shift running (clock out), or the day's times once done.
  Widget _clock(BuildContext context, EmployeesProvider p) {
    final open = p.myOpen, today = p.myToday, forgotten = p.myForgotten;
    final waiting = (open ?? today)?.pending == true;
    final parts = <Widget>[];
    if (open != null) {
      final so = DateTime.now().toUtc().difference(open.checkIn!).inMinutes / 60;
      parts.addAll([
        Text(context.t('myClockSince').replaceAll('{t}', clockTime(open.checkIn!)).replaceAll('{h}', _h(so < 0 ? 0 : so)),
            key: const ValueKey('my-clock-since'), style: FarmTypography.textTheme.titleSmall),
        FilledButton.icon(
          key: const ValueKey('my-clock-out'),
          onPressed: () async => _say(await p.clockOut()),
          icon: const Icon(Icons.logout, size: 18),
          label: Text(context.t('myClockOut')),
        ),
      ]);
    } else if (today == null) {
      parts.add(FilledButton.icon(
        key: const ValueKey('my-clock-in'),
        onPressed: () async => _say(await p.clockIn()),
        icon: const Icon(Icons.login, size: 18),
        label: Text(context.t('myClockIn')),
      ));
    } else if (today.checkIn != null && today.checkOut != null) {
      parts.add(Text(
          context.t('myClockDone')
              .replaceAll('{a}', clockTime(today.checkIn!))
              .replaceAll('{b}', clockTime(today.checkOut!))
              .replaceAll('{h}', _h(today.hours ?? 0)),
          key: const ValueKey('my-clock-done'),
          style: FarmTypography.textTheme.titleSmall));
    }
    if (waiting) parts.add(Text(context.t('attWaiting'), style: FarmTypography.textTheme.bodySmall));
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (forgotten != null)
          Text(context.t('myClockForgotten').replaceAll('{d}', forgotten.workDate),
              key: const ValueKey('my-clock-forgotten'), style: FarmTypography.textTheme.bodySmall),
        if (parts.isNotEmpty) Wrap(spacing: 12, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: parts),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = context.watch<EmployeesProvider>();
    final me = p.myWork;
    // Nothing to show to someone not at work, with no work, nothing to look
    // after and no clock (an older server).
    if (me == null || (me.attendance != 'present' && me.work.isEmpty && p.mySuggested.isEmpty && !p.clockReady)) {
      return const SizedBox.shrink();
    }
    final summary = [
      if (me.hoursAtWork != null) context.t('wtAtWork').replaceAll('{h}', _h(me.hoursAtWork!)),
      context.t('wtOnWork').replaceAll('{h}', _h(me.hoursOnWork)),
      if (me.hoursUnallocated > 0) context.t('wtUnallocated').replaceAll('{h}', _h(me.hoursUnallocated)),
      if (me.hoursOverallocated > 0) context.t('wtOver').replaceAll('{h}', _h(me.hoursOverallocated)),
    ].join(' · ');
    return Padding(
      padding: const EdgeInsets.only(bottom: FarmSpacing.md),
      child: SectionCard(
        key: const ValueKey('my-work-card'),
        title: context.t('myWorkTitle'),
        subtitle: context.t('myWorkSubtitle'),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (p.clockReady) _clock(context, p),
          Text(summary, key: const ValueKey('my-work-summary'), style: FarmTypography.textTheme.titleSmall),
          if (me.attendance != 'present' && p.myOpen == null)
            Text(context.t(p.clockReady ? 'myWorkClockOrManager' : 'myWorkNoAttendance'), style: FarmTypography.textTheme.bodySmall),
          const SizedBox(height: 6),
          Wrap(spacing: 6, runSpacing: 6, children: [
            for (final s in p.mySuggested)
              ActionChip(
                key: ValueKey('my-work-${s.type}-${s.id}'),
                avatar: Icon(workIcon(s.type), size: 16),
                label: Text(workLabel(context, s)),
                onPressed: () => _put(p, me, preselect: s),
              ),
            ActionChip(
              key: const ValueKey('my-work-other'),
              avatar: const Icon(Icons.add, size: 16),
              label: Text(context.t(p.mySuggested.isEmpty ? 'myWorkAdd' : 'myWorkOther')),
              onPressed: () => _put(p, me),
            ),
          ]),
          const SizedBox(height: 6),
          for (final w in me.work)
            workLine(context, w, onCorrect: () async {
              final reason = await askCorrection(context);
              if (reason != null) _say(await p.voidWorkTime(me.userId, w, reason));
            }),
        ]),
      ),
    );
  }
}
