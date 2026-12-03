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
      if (mounted) context.read<EmployeesProvider>().loadMyWork();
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

  @override
  Widget build(BuildContext context) {
    final p = context.watch<EmployeesProvider>();
    final me = p.myWork;
    // Nothing to show to someone not at work, with no work and nothing to look after.
    if (me == null || (me.attendance != 'present' && me.work.isEmpty && p.mySuggested.isEmpty)) return const SizedBox.shrink();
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
          Text(summary, key: const ValueKey('my-work-summary'), style: FarmTypography.textTheme.titleSmall),
          if (me.attendance != 'present')
            Text(context.t('myWorkNoAttendance'), style: FarmTypography.textTheme.bodySmall),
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
