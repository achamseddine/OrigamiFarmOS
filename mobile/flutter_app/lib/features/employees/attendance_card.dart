import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/util/number_input.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../domain/entities/employee.dart';
import '../../domain/entities/personnel.dart';
import '../../providers/access_provider.dart';
import '../../providers/employees_provider.dart';

/// Who came to work today and who is away (vision gap W9). One tap per
/// person: present (with the hours, if known), absent, on leave or sick.
/// The server keeps one record per person and day; a wrong one is voided
/// with its reason and recorded again. An absence that leaves a duty with
/// nobody shows on Today's Priorities.
class AttendanceCard extends StatefulWidget {
  const AttendanceCard({super.key});

  @override
  State<AttendanceCard> createState() => _AttendanceCardState();
}

class _AttendanceCardState extends State<AttendanceCard> {
  DateTime _day = DateTime.now();

  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (!mounted) return;
      final provider = context.read<EmployeesProvider>();
      provider.loadAttendance(_day);
      provider.loadLabour();
    });
  }

  Future<void> _pickDay() async {
    final now = DateTime.now();
    final picked = await showDatePicker(context: context, initialDate: _day, firstDate: now.subtract(const Duration(days: 60)), lastDate: now);
    if (picked == null || !mounted) return;
    setState(() => _day = picked);
    final provider = context.read<EmployeesProvider>();
    await provider.loadAttendance(picked);
    provider.loadWorkTime(picked);
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<EmployeesProvider>();
    final access = context.watch<AccessProvider>();
    final canRecord = access.canCreate(FarmModule.employees);
    final canVoid = access.canEdit(FarmModule.employees);
    final rows = provider.attendance;
    final away = rows.where((r) => r.record != null && !r.record!.present).length;
    final missing = rows.where((r) => r.record == null && r.workingDay != false).length;
    return SectionCard(
      key: const ValueKey('attendance-card'),
      title: context.t('attTitle'),
      subtitle: context.t('attSubtitle'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
          OutlinedButton.icon(
            key: const ValueKey('attendance-day'),
            onPressed: _pickDay,
            icon: const Icon(Icons.event, size: 16),
            label: Text(provider.attendanceDay),
          ),
          if (away > 0) StatusPill(label: context.t('attAwayCount').replaceAll('{n}', '$away'), level: FarmStatusLevel.watch, dense: true),
          if (missing > 0) StatusPill(label: context.t('attMissingCount').replaceAll('{n}', '$missing'), level: FarmStatusLevel.neutral, dense: true),
        ]),
        const SizedBox(height: 8),
        if (rows.isEmpty)
          Text(context.t('attNobody'), style: FarmTypography.textTheme.bodySmall)
        else
          for (final row in rows) _AttendanceRowTile(row: row, canRecord: canRecord, canVoid: canVoid),
      ]),
    );
  }
}

class _AttendanceRowTile extends StatelessWidget {
  const _AttendanceRowTile({required this.row, required this.canRecord, required this.canVoid});
  final AttendanceRow row;
  final bool canRecord;
  final bool canVoid;

  @override
  Widget build(BuildContext context) {
    final record = row.record;
    final name = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(row.name, style: FarmTypography.textTheme.titleSmall, overflow: TextOverflow.ellipsis),
      if (row.workingDay == false) Text(context.t('attDayOff'), style: FarmTypography.textTheme.bodySmall),
    ]);
    final Widget trailing;
    if (record != null) {
      trailing = Wrap(spacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        StatusPill(
          key: ValueKey('attendance-status-${row.userId}'),
          label: _label(context, record),
          level: record.present ? FarmStatusLevel.good : FarmStatusLevel.watch,
          dense: true,
        ),
        if (record.selfRecorded) StatusPill(label: context.t('attSelf'), level: FarmStatusLevel.neutral, dense: true),
        if (record.pending) StatusPill(label: context.t('attWaiting'), level: FarmStatusLevel.neutral, dense: true),
        if (canVoid && record.open && !record.pending && record.id.isNotEmpty)
          TextButton(
            key: ValueKey('attendance-close-${row.userId}'),
            onPressed: () => _close(context, record),
            child: Text(context.t('attSetOut')),
          ),
        if (canVoid && !record.pending && record.id.isNotEmpty)
          TextButton(
            key: ValueKey('attendance-void-${row.userId}'),
            onPressed: () => _void(context, record),
            child: Text(context.t('attCorrect')),
          ),
      ]);
    } else if (canRecord) {
      trailing = Wrap(spacing: 4, runSpacing: 4, children: [
        FilledButton.tonal(
          key: ValueKey('attendance-present-${row.userId}'),
          onPressed: () => _present(context),
          child: Text(context.t('attPresent')),
        ),
        for (final s in const ['absent', 'leave', 'sick'])
          OutlinedButton(
            key: ValueKey('attendance-$s-${row.userId}'),
            onPressed: () => _record(context, s),
            child: Text(context.t('att_$s')),
          ),
      ]);
    } else {
      trailing = Text(context.t('attNotRecorded'), style: FarmTypography.textTheme.bodySmall);
    }
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: LayoutBuilder(builder: (context, c) {
        if (c.maxWidth < 560) {
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [name, const SizedBox(height: 4), trailing]);
        }
        return Row(children: [Expanded(child: name), const SizedBox(width: 8), Flexible(flex: 2, child: Align(alignment: AlignmentDirectional.centerEnd, child: trailing))]);
      }),
    );
  }

  String _label(BuildContext context, AttendanceRecord r) {
    if (!r.present) return context.t('att_${r.status}');
    if (r.open && r.checkIn != null) return context.t('attInSince').replaceAll('{t}', clockTime(r.checkIn!));
    if (r.checkIn != null && r.checkOut != null && r.hours != null) {
      return '${clockTime(r.checkIn!)}–${clockTime(r.checkOut!)} · ${r.hours!.toStringAsFixed(r.hours! % 1 == 0 ? 0 : 1)} h';
    }
    return r.hours == null ? context.t('attPresent') : '${context.t('attPresent')} · ${r.hours!.toStringAsFixed(r.hours! % 1 == 0 ? 0 : 1)} h';
  }

  Future<void> _present(BuildContext context) async {
    final hours = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(row.name),
        content: TextField(
          key: const ValueKey('attendance-hours'),
          controller: hours,
          autofocus: true,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: d.t('attHours'), helperText: d.t('attHoursHelp'), suffixText: 'h'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
          FilledButton(key: const ValueKey('attendance-hours-save'), onPressed: () => Navigator.of(d).pop(true), child: Text(d.t('save'))),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    final h = parseLocalizedDouble(hours.text);
    if (h != null && (h <= 0 || h > 24)) {
      _say(context, context.t('attHoursRange'));
      return;
    }
    await _record(context, 'present', hours: h);
  }

  Future<void> _record(BuildContext context, String status, {double? hours}) async {
    final result = await context.read<EmployeesProvider>().recordAttendance(row.userId, status: status, hours: hours);
    if (!context.mounted) return;
    if (!result.success) _say(context, result.error ?? 'Could not save');
  }

  /// A shift left open: the time the person left, on the day they came in
  /// (a time before the time in is the next morning, a night shift).
  Future<void> _close(BuildContext context, AttendanceRecord record) async {
    final inAt = record.checkIn!.toLocal();
    final picked = await showTimePicker(
      context: context,
      helpText: context.t('attSetOutTitle').replaceAll('{name}', row.name),
      initialTime: TimeOfDay.fromDateTime(inAt.add(const Duration(hours: 8))),
    );
    if (picked == null || !context.mounted) return;
    var out = DateTime(inAt.year, inAt.month, inAt.day, picked.hour, picked.minute);
    if (!out.isAfter(inAt)) out = out.add(const Duration(days: 1));
    final result = await context.read<EmployeesProvider>().closeShift(record, out);
    if (context.mounted && !result.success) _say(context, result.error ?? 'Could not save');
  }

  Future<void> _void(BuildContext context, AttendanceRecord record) async {
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(d.t('attCorrectTitle').replaceAll('{name}', row.name)),
        content: TextField(
          key: const ValueKey('attendance-void-reason'),
          controller: reason,
          decoration: InputDecoration(labelText: d.t('attCorrectReason')),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
          FilledButton(key: const ValueKey('attendance-void-save'), onPressed: () => Navigator.of(d).pop(true), child: Text(d.t('attCorrect'))),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    if (reason.text.trim().isEmpty) {
      _say(context, context.t('attReasonNeeded'));
      return;
    }
    final result = await context.read<EmployeesProvider>().voidAttendance(record, reason.text);
    if (context.mounted && !result.success) _say(context, result.error ?? 'Could not save');
  }

  void _say(BuildContext context, String message) => ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(message)));
}

/// The last 30 days per person: days and hours worked against the hours
/// booked on work (crops, equipment, visits), and — for whoever may see
/// money — the cost at the rate in force each day.
class LabourCard extends StatelessWidget {
  const LabourCard({super.key});

  @override
  Widget build(BuildContext context) {
    final summary = context.watch<EmployeesProvider>().labour;
    return SectionCard(
      key: const ValueKey('labour-card'),
      title: context.t('labTitleLabour'),
      subtitle: context.t('labSubtitleLabour'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (summary.people.isEmpty)
          Text(context.t('labNoneLabour'), style: FarmTypography.textTheme.bodySmall)
        else
          for (final p in summary.people)
            Padding(
              key: ValueKey('labour-${p.userId}'),
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(p.name, style: FarmTypography.textTheme.titleSmall),
                Text(
                  [
                    context.t('labDaysLabour').replaceAll('{p}', '${p.daysPresent}').replaceAll('{a}', '${p.daysAway}'),
                    context.t('labHoursLabour').replaceAll('{h}', _h(p.hoursAttended)).replaceAll('{b}', _h(p.hoursBooked)),
                    if (p.hoursUnbooked != null) context.t('labUnbookedLabour').replaceAll('{u}', _h(p.hoursUnbooked!)),
                    if (p.daysWithoutHours > 0) context.t('labNoHoursLabour').replaceAll('{n}', '${p.daysWithoutHours}'),
                  ].join(' · '),
                  style: FarmTypography.textTheme.bodySmall,
                ),
                if (p.cost != null)
                  Text(
                    [
                      if (p.cost!.isEmpty) context.t('labUnpricedLabour') else p.cost!.entries.map((e) => '${_money(e.value)} ${e.key}').join(' + '),
                      if (p.unpricedDays > 0) context.t('labUnpricedDaysLabour').replaceAll('{n}', '${p.unpricedDays}'),
                    ].join(' · '),
                    style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.ink, fontWeight: FontWeight.w600),
                  ),
              ]),
            ),
        if (summary.withMoney && summary.totalCost.isNotEmpty) ...[
          const Divider(height: 18, color: FarmColors.border),
          Text('${context.t('labTotalLabour')}: ${summary.totalCost.entries.map((e) => '${_money(e.value)} ${e.key}').join(' + ')}',
              style: FarmTypography.textTheme.titleSmall),
        ],
      ]),
    );
  }

  static String _h(double v) => v.toStringAsFixed(v % 1 == 0 ? 0 : 1);
  static String _money(double v) => v.toStringAsFixed(v >= 1000 ? 0 : 2);
}

/// What a person is paid, from a date (the approval right on Employees).
/// A new rate closes the previous one; past rates stay as they were.
Future<void> showPayRatesDialog(BuildContext context, Employee employee) async {
  final provider = context.read<EmployeesProvider>();
  List<PayRate> rates = [];
  try {
    rates = await provider.payRates(employee.id);
  } catch (_) {}
  if (!context.mounted) return;
  final amount = TextEditingController();
  String basis = 'daily', currency = 'USD';
  DateTime from = DateTime.now();
  final ok = await showDialog<bool>(
    context: context,
    builder: (d) => StatefulBuilder(
      builder: (d, setLocal) => AlertDialog(
        title: Text(d.t('payRateTitle').replaceAll('{name}', employee.name)),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (rates.isEmpty)
              Text(d.t('payRateNone'), style: FarmTypography.textTheme.bodySmall)
            else
              for (final r in rates)
                Text('${r.amount} ${r.currency} ${d.t('pay_${r.basis}')} · ${r.validFrom} → ${r.validTo ?? d.t('payNow')}',
                    style: FarmTypography.textTheme.bodySmall),
            const Divider(height: 20),
            Text(d.t('payNew'), style: FarmTypography.textTheme.titleSmall),
            Wrap(spacing: 6, children: [
              for (final b in const ['hourly', 'daily', 'monthly'])
                ChoiceChip(key: ValueKey('pay-basis-$b'), label: Text(d.t('pay_$b')), selected: basis == b, onSelected: (_) => setLocal(() => basis = b)),
            ]),
            Row(children: [
              Expanded(
                child: TextField(
                  key: const ValueKey('pay-amount'),
                  controller: amount,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(labelText: d.t('payAmount')),
                ),
              ),
              const SizedBox(width: 8),
              DropdownButton<String>(
                value: currency,
                items: const [DropdownMenuItem(value: 'USD', child: Text('USD')), DropdownMenuItem(value: 'LBP', child: Text('LBP'))],
                onChanged: (v) => setLocal(() => currency = v ?? 'USD'),
              ),
            ]),
            TextButton.icon(
              onPressed: () async {
                final p = await showDatePicker(context: d, initialDate: from, firstDate: DateTime(2020), lastDate: DateTime.now().add(const Duration(days: 366)));
                if (p != null) setLocal(() => from = p);
              },
              icon: const Icon(Icons.event, size: 16),
              label: Text('${d.t('payFrom')} ${EmployeesProvider.isoDay(from)}'),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(d).pop(false), child: Text(d.t('cancel'))),
          FilledButton(key: const ValueKey('pay-save'), onPressed: () => Navigator.of(d).pop(true), child: Text(d.t('save'))),
        ],
      ),
    ),
  );
  if (ok != true || !context.mounted) return;
  final value = parseLocalizedDouble(amount.text);
  if (value == null || value < 0) {
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(context.t('payAmountNeeded'))));
    return;
  }
  final result = await provider.setPayRate(employee.id, basis: basis, amount: value, currency: currency, from: from);
  if (!context.mounted) return;
  ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
    content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
  ));
  if (result.success) provider.loadLabour();
}
