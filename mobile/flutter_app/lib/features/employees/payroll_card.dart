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

/// A month's wages, posted once (vision gap W10). The preview shows what each
/// person earned (attendance at the rate in force) and what stops the run — a
/// day with no rate, no attendance on a daily or hourly rate — fixed first or
/// the person left out with a reason. Posted, each person's wages are one
/// labour expense owed to them, paid here or in Sales & Finance; the run is
/// voided with its reason while none of it is paid.
class PayrollCard extends StatefulWidget {
  const PayrollCard({super.key});

  @override
  State<PayrollCard> createState() => _PayrollCardState();
}

class _PayrollCardState extends State<PayrollCard> {
  final Map<String, String> _leftOut = {};

  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (mounted) context.read<EmployeesProvider>().loadPayroll();
    });
  }

  void _month(int delta) {
    final p = context.read<EmployeesProvider>();
    _leftOut.clear();
    p.loadPayroll(DateTime(p.payrollMonth.year, p.payrollMonth.month + delta));
  }

  static String _money(Map<String, double> m) =>
      m.isEmpty ? '—' : m.entries.map((e) => '${e.value.toStringAsFixed(e.value >= 1000 ? 0 : 2)} ${e.key}').join(' + ');

  void _say(WriteResult result) {
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
    ));
  }

  Future<String?> _reason(String title, String fieldKey, String saveKey) async {
    final text = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(title),
        content: TextField(key: ValueKey(fieldKey), controller: text, maxLength: 300, autofocus: true),
        actions: [
          TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
          FilledButton(key: ValueKey(saveKey), onPressed: () => Navigator.of(d).pop(true), child: Text(d.t('save'))),
        ],
      ),
    );
    final reason = text.text.trim();
    return ok == true && reason.isNotEmpty ? reason : null;
  }

  @override
  Widget build(BuildContext context) {
    final p = context.watch<EmployeesProvider>();
    final preview = p.payrollPreview;
    final run = p.payrollRun;
    final now = DateTime.now();
    final canGoForward = DateTime(p.payrollMonth.year, p.payrollMonth.month + 1).isBefore(DateTime(now.year, now.month + 1));
    return SectionCard(
      key: const ValueKey('payroll-card'),
      title: context.t('payrollTitle'),
      subtitle: context.t('payrollSubtitle'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          IconButton(key: const ValueKey('payroll-prev'), icon: const Icon(Icons.chevron_left), onPressed: () => _month(-1)),
          Expanded(child: Text(preview?.label ?? EmployeesProvider.isoMonth(p.payrollMonth), style: FarmTypography.textTheme.titleSmall)),
          IconButton(key: const ValueKey('payroll-next'), icon: const Icon(Icons.chevron_right), onPressed: canGoForward ? () => _month(1) : null),
        ]),
        if (run != null) ..._posted(context, p, run) else if (preview != null) ..._preview(context, p, preview),
      ]),
    );
  }

  static String _problem(BuildContext context, PayrollPerson person) => switch (person.problemCode) {
        'unpriced' => context.t('payrollUnpriced').replaceAll('{n}', '${person.unpricedDays}'),
        'no_attendance' => context.t('payrollNoAttendance'),
        _ => person.problem ?? '',
      };

  List<Widget> _posted(BuildContext context, EmployeesProvider p, PayrollRun run) => [
        StatusPill(
          key: const ValueKey('payroll-state'),
          label: context.t(run.posted ? 'payrollPosted' : 'payrollVoided'),
          level: run.posted ? FarmStatusLevel.good : FarmStatusLevel.neutral,
          dense: true,
        ),
        for (final line in run.lines)
          Padding(
            key: ValueKey('payroll-line-${line.userId}'),
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(line.name, style: FarmTypography.textTheme.titleSmall),
                  Text('${_money({line.currency: line.amount})} · '
                      '${context.t('payrollDays').replaceAll('{p}', '${line.daysPresent}').replaceAll('{a}', '${line.daysAway}')}',
                      style: FarmTypography.textTheme.bodySmall),
                ]),
              ),
              if (line.paid)
                StatusPill(label: context.t('payrollPaid'), level: FarmStatusLevel.good, dense: true)
              else if (run.posted)
                OutlinedButton(
                  key: ValueKey('payroll-pay-${line.userId}'),
                  onPressed: () async => _say(await p.payWages(line)),
                  child: Text(context.t('payrollPay')),
                ),
            ]),
          ),
        for (final x in run.excluded)
          Text(context.t('payrollLeftOut').replaceAll('{name}', x.name).replaceAll('{reason}', x.reason), style: FarmTypography.textTheme.bodySmall),
        if (!run.posted && run.voidReason != null)
          Text(context.t('payrollVoidedBecause').replaceAll('{reason}', run.voidReason!), style: FarmTypography.textTheme.bodySmall),
        const Divider(height: 18, color: FarmColors.border),
        Row(children: [
          Expanded(child: Text('${context.t('payrollTotal')}: ${_money(run.total)}', style: FarmTypography.textTheme.titleSmall)),
          if (run.posted && !run.anyPaid)
            TextButton(
              key: const ValueKey('payroll-void'),
              onPressed: () async {
                final reason = await _reason(context.t('payrollVoidReason'), 'payroll-void-reason', 'payroll-void-save');
                if (reason != null) _say(await p.voidPayroll(reason));
              },
              child: Text(context.t('payrollVoid')),
            ),
        ]),
      ];

  List<Widget> _preview(BuildContext context, EmployeesProvider p, PayrollPreview preview) {
    final open = preview.people.where((x) => x.problem != null && !_leftOut.containsKey(x.userId)).toList();
    return [
      if (preview.people.isEmpty) Text(context.t('payrollNone'), style: FarmTypography.textTheme.bodySmall),
      for (final person in preview.people)
        Padding(
          key: ValueKey('payroll-person-${person.userId}'),
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(person.name, style: FarmTypography.textTheme.titleSmall),
                Text('${_money(person.pay)} · '
                    '${context.t('payrollDays').replaceAll('{p}', '${person.daysPresent}').replaceAll('{a}', '${person.daysAway}')}',
                    style: FarmTypography.textTheme.bodySmall),
                if (_leftOut.containsKey(person.userId))
                  Text(context.t('payrollLeftOut').replaceAll('{name}', person.name).replaceAll('{reason}', _leftOut[person.userId]!),
                      style: FarmTypography.textTheme.bodySmall)
                else if (person.problem != null)
                  Text(_problem(context, person), style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.dangerInk)),
              ]),
            ),
            if (person.problem != null || _leftOut.containsKey(person.userId))
              TextButton(
                key: ValueKey('payroll-leave-${person.userId}'),
                onPressed: () async {
                  if (_leftOut.containsKey(person.userId)) {
                    setState(() => _leftOut.remove(person.userId));
                    return;
                  }
                  final reason = await _reason(context.t('payrollLeaveReason').replaceAll('{name}', person.name), 'payroll-leave-reason',
                      'payroll-leave-save');
                  if (reason != null) setState(() => _leftOut[person.userId] = reason);
                },
                child: Text(context.t(_leftOut.containsKey(person.userId) ? 'payrollKeepIn' : 'payrollLeaveOut')),
              ),
          ]),
        ),
      if (preview.byHandCount > 0)
        Padding(
          key: const ValueKey('payroll-by-hand'),
          padding: const EdgeInsets.only(top: 6),
          child: Text(
              context
                  .t('payrollByHand')
                  .replaceAll('{n}', '${preview.byHandCount}')
                  .replaceAll('{amount}', _money({'USD': preview.byHandAmount})),
              style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.warningInk)),
        ),
      const Divider(height: 18, color: FarmColors.border),
      Text('${context.t('payrollTotal')}: ${_money(preview.total)}', style: FarmTypography.textTheme.titleSmall),
      const SizedBox(height: 8),
      if (!preview.over)
        Text(context.t('payrollNotOver'), style: FarmTypography.textTheme.bodySmall)
      else if (open.isNotEmpty)
        Text(context.t('payrollFixFirst'), style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.dangerInk)),
      Align(
        alignment: AlignmentDirectional.centerEnd,
        child: FilledButton(
          key: const ValueKey('payroll-post'),
          onPressed: preview.over && open.isEmpty && preview.people.any((x) => x.pay.isNotEmpty && !_leftOut.containsKey(x.userId))
              ? () async => _say(await p.postPayroll(Map.of(_leftOut)))
              : null,
          child: Text(context.t('payrollPost')),
        ),
      ),
    ];
  }
}
