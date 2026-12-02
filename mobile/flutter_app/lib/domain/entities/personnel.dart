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
