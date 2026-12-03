/// Personnel (vision gap W9): a day's attendance, pay rates and the labour
/// summary, as the server sends them (backend personnel_service).
library;

double? _num(Object? v) => v is num ? v.toDouble() : null;

class AttendanceRecord {
  const AttendanceRecord({required this.id, required this.userId, required this.workDate, required this.status, this.hours, this.reason,
      this.state = 'active', this.pending = false});

  final String id;
  final String userId;
  final String workDate;
  /// present | absent | leave | sick
  final String status;
  final double? hours;
  final String? reason;
  final String state;
  /// Recorded on this tablet and waiting in the outbox.
  final bool pending;

  bool get present => status == 'present';

  factory AttendanceRecord.fromJson(Map<String, dynamic> j) => AttendanceRecord(
        id: '${j['id'] ?? ''}',
        userId: '${j['user_id'] ?? ''}',
        workDate: '${j['work_date'] ?? ''}',
        status: '${j['status'] ?? 'present'}',
        hours: _num(j['hours']),
        reason: j['reason'] as String?,
        state: '${j['state'] ?? 'active'}',
        pending: j['queued'] == true,
      );
}

class AttendanceRow {
  const AttendanceRow({required this.userId, required this.name, this.jobTitle, this.workingDay, this.record});

  final String userId;
  final String name;
  final String? jobTitle;
  /// From the person's working days; null when those are not set.
  final bool? workingDay;
  final AttendanceRecord? record;

  factory AttendanceRow.fromJson(Map<String, dynamic> j) => AttendanceRow(
        userId: '${j['user_id']}',
        name: '${j['name'] ?? ''}',
        jobTitle: j['job_title'] as String?,
        workingDay: j['working_day'] as bool?,
        record: j['record'] is Map ? AttendanceRecord.fromJson((j['record'] as Map).cast<String, dynamic>()) : null,
      );

  AttendanceRow withRecord(AttendanceRecord? r) => AttendanceRow(userId: userId, name: name, jobTitle: jobTitle, workingDay: workingDay, record: r);
}

class PayRate {
  const PayRate({required this.id, required this.basis, required this.amount, required this.currency, required this.validFrom, this.validTo});

  final String id;
  /// hourly | daily | monthly
  final String basis;
  final double amount;
  final String currency;
  final String validFrom;
  final String? validTo;

  factory PayRate.fromJson(Map<String, dynamic> j) => PayRate(
        id: '${j['id']}',
        basis: '${j['basis']}',
        amount: _num(j['amount']) ?? 0,
        currency: '${j['currency'] ?? 'USD'}',
        validFrom: '${j['valid_from']}',
        validTo: j['valid_to'] as String?,
      );
}

class LabourRow {
  const LabourRow({required this.userId, required this.name, required this.daysPresent, required this.daysAway, required this.daysWithoutHours,
      required this.hoursAttended, required this.hoursBooked, this.hoursUnbooked, this.cost, this.unpricedDays = 0});

  final String userId;
  final String name;
  final int daysPresent;
  /// Absent, on leave and sick together.
  final int daysAway;
  final int daysWithoutHours;
  final double hoursAttended;
  final double hoursBooked;
  /// Null when a day present has no hours (not guessed).
  final double? hoursUnbooked;
  /// Per currency; null when the reader may not see money.
  final Map<String, double>? cost;
  final int unpricedDays;

  factory LabourRow.fromJson(Map<String, dynamic> j) {
    int i(String k) => (j[k] as num?)?.toInt() ?? 0;
    return LabourRow(
      userId: '${j['user_id']}',
      name: '${j['name'] ?? ''}',
      daysPresent: i('days_present'),
      daysAway: i('days_absent') + i('days_leave') + i('days_sick'),
      daysWithoutHours: i('days_without_hours'),
      hoursAttended: _num(j['hours_attended']) ?? 0,
      hoursBooked: _num(j['hours_booked']) ?? 0,
      hoursUnbooked: _num(j['hours_unbooked']),
      cost: j['cost'] is Map ? {for (final e in (j['cost'] as Map).entries) '${e.key}': _num(e.value) ?? 0} : null,
      unpricedDays: i('unpriced_days'),
    );
  }
}

class LabourSummary {
  const LabourSummary({required this.people, required this.withMoney, this.totalCost = const {}});

  final List<LabourRow> people;
  final bool withMoney;
  final Map<String, double> totalCost;

  static const empty = LabourSummary(people: [], withMoney: false);

  factory LabourSummary.fromJson(Object? json) {
    if (json is! Map) return empty;
    return LabourSummary(
      people: [for (final p in (json['people'] as List? ?? const [])) LabourRow.fromJson((p as Map).cast<String, dynamic>())],
      withMoney: json['with_money'] == true,
      totalCost: json['total_cost'] is Map ? {for (final e in (json['total_cost'] as Map).entries) '${e.key}': _num(e.value) ?? 0} : const {},
    );
  }
}

Map<String, double> _money(Object? v) => v is Map ? {for (final e in v.entries) '${e.key}': _num(e.value) ?? 0} : const {};

/// One person on a month's payroll preview (W10): what the run would post,
/// or what stops it ([problem]).
class PayrollPerson {
  const PayrollPerson({required this.userId, required this.name, required this.daysPresent, required this.daysAway,
      required this.hoursAttended, required this.pay, this.problem, this.problemCode, this.unpricedDays = 0});

  final String userId;
  final String name;
  final int daysPresent;
  final int daysAway;
  final double hoursAttended;
  final Map<String, double> pay;
  final String? problem;
  /// unpriced | no_attendance (shown in the reader's language).
  final String? problemCode;
  final int unpricedDays;

  factory PayrollPerson.fromJson(Map<String, dynamic> j) => PayrollPerson(
        userId: '${j['user_id']}',
        name: '${j['name'] ?? ''}',
        daysPresent: (j['days_present'] as num?)?.toInt() ?? 0,
        daysAway: (j['days_away'] as num?)?.toInt() ?? 0,
        hoursAttended: _num(j['hours_attended']) ?? 0,
        pay: _money(j['pay']),
        problem: j['problem'] as String?,
        problemCode: j['problem_code'] as String?,
        unpricedDays: (j['unpriced_days'] as num?)?.toInt() ?? 0,
      );
}

class PayrollPreview {
  const PayrollPreview({required this.month, required this.label, required this.over, required this.people, required this.total,
      required this.warnings, this.postedRunId, this.byHandCount = 0, this.byHandAmount = 0});

  final String month;
  final String label;
  /// The month has ended (only then can it be posted).
  final bool over;
  final List<PayrollPerson> people;
  final Map<String, double> total;
  final List<String> warnings;
  final String? postedRunId;
  /// Labour expenses already recorded by hand for the month (USD).
  final int byHandCount;
  final double byHandAmount;

  static PayrollPreview? fromJson(Object? json) {
    if (json is! Map) return null;
    return PayrollPreview(
      month: '${json['month'] ?? ''}',
      label: '${json['label'] ?? json['month'] ?? ''}',
      over: json['over'] == true,
      people: [for (final p in (json['people'] as List? ?? const [])) PayrollPerson.fromJson((p as Map).cast<String, dynamic>())],
      total: _money(json['total']),
      warnings: [for (final w in (json['warnings'] as List? ?? const [])) '$w'],
      postedRunId: json['posted_run_id'] as String?,
      byHandCount: ((json['labour_by_hand'] as Map?)?['count'] as num?)?.toInt() ?? 0,
      byHandAmount: _num((json['labour_by_hand'] as Map?)?['amount']) ?? 0,
    );
  }
}

class PayrollLine {
  const PayrollLine({required this.id, required this.userId, required this.name, required this.amount, required this.currency,
      required this.daysPresent, required this.daysAway, this.expenseId, this.paid = false});

  final String id;
  final String userId;
  final String name;
  final double amount;
  final String currency;
  final int daysPresent;
  final int daysAway;
  /// The labour expense the wages were posted as (paid from it).
  final String? expenseId;
  final bool paid;

  factory PayrollLine.fromJson(Map<String, dynamic> j) => PayrollLine(
        id: '${j['id']}',
        userId: '${j['user_id']}',
        name: '${j['name'] ?? ''}',
        amount: _num(j['amount']) ?? 0,
        currency: '${j['currency'] ?? 'USD'}',
        daysPresent: (j['days_present'] as num?)?.toInt() ?? 0,
        daysAway: (j['days_away'] as num?)?.toInt() ?? 0,
        expenseId: j['expense_id'] as String?,
        paid: j['paid'] == true,
      );

  PayrollLine asPaid() =>
      PayrollLine(id: id, userId: userId, name: name, amount: amount, currency: currency, daysPresent: daysPresent, daysAway: daysAway,
          expenseId: expenseId, paid: true);
}

/// A month's wages as posted (W10): kept as computed then.
class PayrollRun {
  const PayrollRun({required this.id, required this.month, required this.state, required this.lines, required this.total,
      this.excluded = const [], this.voidReason});

  final String id;
  final String month;
  /// posted | voided
  final String state;
  final List<PayrollLine> lines;
  final Map<String, double> total;
  /// People left out on purpose: name and reason.
  final List<({String name, String reason})> excluded;
  final String? voidReason;

  bool get posted => state == 'posted';
  bool get anyPaid => lines.any((l) => l.paid);

  static PayrollRun? fromJson(Object? json) {
    if (json is! Map || json['id'] == null) return null;
    return PayrollRun(
      id: '${json['id']}',
      month: '${json['month'] ?? ''}',
      state: '${json['state'] ?? 'posted'}',
      lines: [for (final l in (json['lines'] as List? ?? const [])) PayrollLine.fromJson((l as Map).cast<String, dynamic>())],
      total: _money(json['total']),
      excluded: [
        for (final x in (json['excluded'] as List? ?? const []))
          if (x is Map) (name: '${x['name'] ?? x['user_id'] ?? ''}', reason: '${x['reason'] ?? ''}')
      ],
      voidReason: json['void_reason'] as String?,
    );
  }

  PayrollRun withLines(List<PayrollLine> l) =>
      PayrollRun(id: id, month: month, state: state, lines: l, total: total, excluded: excluded, voidReason: voidReason);
}
