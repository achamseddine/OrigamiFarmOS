/// Personnel (vision gap W9): a day's attendance, pay rates and the labour
/// summary, as the server sends them (backend personnel_service).
library;

double? _num(Object? v) => v is num ? v.toDouble() : null;

class AttendanceRecord {
  const AttendanceRecord({required this.id, required this.userId, required this.workDate, required this.status, this.hours, this.reason,
      this.state = 'active', this.pending = false, this.checkIn, this.checkOut, this.selfRecorded = false, this.open = false});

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
  /// Clock in / out (W12), in UTC.
  final DateTime? checkIn;
  final DateTime? checkOut;
  /// Clocked in by the person themselves on their tablet.
  final bool selfRecorded;
  /// Clocked in, not yet out.
  final bool open;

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
        checkIn: DateTime.tryParse('${j['check_in'] ?? ''}'),
        checkOut: DateTime.tryParse('${j['check_out'] ?? ''}'),
        selfRecorded: j['self_recorded'] == true,
        open: j['open'] == true,
      );

  /// Clocked out at [at] (this tablet's answer until the server's).
  AttendanceRecord closedAt(DateTime at, {bool pending = false}) => AttendanceRecord(
      id: id, userId: userId, workDate: workDate, status: status, reason: reason, state: state, pending: pending || this.pending,
      checkIn: checkIn, checkOut: at, selfRecorded: selfRecorded,
      hours: checkIn == null ? hours : (at.difference(checkIn!).inMinutes / 60 * 100).round() / 100);
}

/// HH:MM on this device's clock.
String clockTime(DateTime t) {
  final l = t.toLocal();
  return '${l.hour.toString().padLeft(2, '0')}:${l.minute.toString().padLeft(2, '0')}';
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

// ------------------------------------------------ labour attribution (W10)

/// One piece of work a person's hours are on that day: a work time entry or
/// a record that holds hours (crop operation, work order labour, roster).
class WorkItem {
  const WorkItem({required this.sourceType, required this.sourceId, required this.hours, required this.targetType,
      required this.targetId, required this.targetLabel, this.task, this.pending = false});

  final String sourceType;
  final String sourceId;
  final double hours;
  final String targetType;
  final String targetId;
  final String targetLabel;
  final String? task;
  /// Recorded on this tablet, waiting in the outbox.
  final bool pending;

  /// Only work time entries are corrected here; the other records where they were made.
  bool get isEntry => sourceType == 'work_time';

  factory WorkItem.fromJson(Map<String, dynamic> j) => WorkItem(
        sourceType: '${j['source_type'] ?? 'work_time'}',
        sourceId: '${j['source_id'] ?? ''}',
        hours: _num(j['hours']) ?? 0,
        targetType: '${j['target_type'] ?? ''}',
        targetId: '${j['target_id'] ?? ''}',
        targetLabel: '${j['target_label'] ?? j['target_id'] ?? ''}',
        task: j['task'] as String?,
      );
}

/// A person's day: hours at work against hours on work.
class WorkDayRow {
  const WorkDayRow({required this.userId, required this.name, this.attendance, this.hoursAtWork, this.hoursOnWork = 0,
      this.hoursUnallocated = 0, this.hoursOverallocated = 0, this.work = const []});

  final String userId;
  final String name;
  final String? attendance;
  final double? hoursAtWork;
  final double hoursOnWork;
  final double hoursUnallocated;
  final double hoursOverallocated;
  final List<WorkItem> work;

  factory WorkDayRow.fromJson(Map<String, dynamic> j) => WorkDayRow(
        userId: '${j['user_id']}',
        name: '${j['name'] ?? ''}',
        attendance: j['attendance'] as String?,
        hoursAtWork: _num(j['hours_at_work']),
        hoursOnWork: _num(j['hours_on_work']) ?? 0,
        hoursUnallocated: _num(j['hours_unallocated']) ?? 0,
        hoursOverallocated: _num(j['hours_overallocated']) ?? 0,
        work: [for (final w in (j['work'] as List? ?? const [])) WorkItem.fromJson((w as Map).cast<String, dynamic>())],
      );

  /// With a piece of work added on this tablet (the totals follow).
  WorkDayRow withWork(WorkItem item) {
    final on = hoursOnWork + item.hours;
    final at = hoursAtWork;
    return WorkDayRow(
      userId: userId, name: name, attendance: attendance, hoursAtWork: at, hoursOnWork: on,
      hoursUnallocated: at == null || at <= on ? 0 : at - on,
      hoursOverallocated: at != null && on > at ? on - at : 0,
      work: [...work, item],
    );
  }

  WorkDayRow withoutWork(String sourceId) {
    final gone = work.where((w) => w.sourceId == sourceId).fold<double>(0, (s, w) => s + w.hours);
    final on = hoursOnWork - gone;
    final at = hoursAtWork;
    return WorkDayRow(
      userId: userId, name: name, attendance: attendance, hoursAtWork: at, hoursOnWork: on,
      hoursUnallocated: at == null || at <= on ? 0 : at - on,
      hoursOverallocated: at != null && on > at ? on - at : 0,
      work: [for (final w in work) if (w.sourceId != sourceId) w],
    );
  }
}

/// What time can be put against.
class WorkTarget {
  const WorkTarget({required this.type, required this.id, required this.label, this.tasks = const []});
  final String type;
  final String id;
  final String label;

  /// For a suggestion: the person's duties there that are tasks.
  final List<String> tasks;

  bool same(WorkTarget o) => o.type == type && o.id == id;

  factory WorkTarget.suggested(Map j) => WorkTarget(
        type: '${j['target_type']}',
        id: '${j['target_id']}',
        label: '${j['label'] ?? j['target_id']}',
        tasks: [for (final t in (j['tasks'] as List? ?? const [])) '$t'],
      );
}

/// Dairy labour per litre milked (W11), against the period before.
class DairyPerLitre {
  const DairyPerLitre({required this.cost, required this.litres, this.perLitre, this.baselinePerLitre, this.unpricedHours = 0,
      this.complete = true});
  final double cost;
  final double litres;
  final double? perLitre;
  final double? baselinePerLitre;
  final double unpricedHours;
  final bool complete;

  static DairyPerLitre? fromJson(Object? j) => j is Map
      ? DairyPerLitre(
          cost: _num(j['cost']) ?? 0,
          litres: _num(j['litres']) ?? 0,
          perLitre: _num(j['per_litre']),
          baselinePerLitre: _num(j['baseline_per_litre']),
          unpricedHours: _num(j['unpriced_hours']) ?? 0,
          complete: j['complete'] != false,
        )
      : null;
}

class WorkTargets {
  const WorkTargets({this.groups = const [], this.cropCycles = const [], this.workOrders = const [], this.activities = const [], this.tasks = const []});

  final List<WorkTarget> groups;
  final List<WorkTarget> cropCycles;
  final List<WorkTarget> workOrders;
  final List<WorkTarget> activities;
  final List<String> tasks;

  static const empty = WorkTargets();

  factory WorkTargets.fromJson(Object? json) {
    if (json is! Map) return empty;
    List<WorkTarget> list(String key, String type) => [
          for (final x in (json[key] as List? ?? const []))
            if (x is Map) WorkTarget(type: type, id: '${x['id']}', label: '${x['label'] ?? x['id']}')
        ];
    return WorkTargets(
      groups: list('groups', 'group'),
      cropCycles: list('crop_cycles', 'crop_cycle'),
      workOrders: list('work_orders', 'work_order'),
      activities: [for (final a in (json['activities'] as List? ?? const [])) WorkTarget(type: 'activity', id: '$a', label: '$a')],
      tasks: [for (final t in (json['tasks'] as List? ?? const [])) '$t'],
    );
  }
}

/// One allocation in the attribution report: whose hours, on what, at which
/// rate, from which record (the trace behind every labour cost).
class AttributionLine {
  const AttributionLine({required this.name, required this.day, required this.hours, required this.targetType, required this.targetId,
      required this.sourceType, this.cost, this.basis, this.rateBasis, this.rateAmount, this.rateCurrency, this.unpricedReason});

  final String name;
  final String day;
  final double hours;
  final String targetType;
  final String targetId;
  final String sourceType;
  final double? cost;
  final String? basis;
  final String? rateBasis;
  final double? rateAmount;
  final String? rateCurrency;
  final String? unpricedReason;

  factory AttributionLine.fromJson(Map<String, dynamic> j) {
    final rate = j['rate'] is Map ? (j['rate'] as Map) : null;
    return AttributionLine(
      name: '${j['name'] ?? ''}',
      day: '${j['day'] ?? ''}',
      hours: _num(j['hours']) ?? 0,
      targetType: '${j['target_type'] ?? ''}',
      targetId: '${j['target_id'] ?? ''}',
      sourceType: '${j['source_type'] ?? ''}',
      cost: _num(j['cost']),
      basis: j['basis'] as String?,
      rateBasis: rate?['basis'] as String?,
      rateAmount: _num(rate?['amount']),
      rateCurrency: rate?['currency'] as String?,
      unpricedReason: j['unpriced_reason'] as String?,
    );
  }
}

class AttributionTarget {
  const AttributionTarget({required this.type, required this.id, required this.label, required this.costCentre, required this.hours,
      this.cost, this.unpricedHours = 0, this.complete = true});

  final String type;
  final String id;
  final String label;
  final String costCentre;
  final double hours;
  /// Null when the reader may not see money.
  final double? cost;
  final double unpricedHours;
  final bool complete;

  factory AttributionTarget.fromJson(Map<String, dynamic> j) => AttributionTarget(
        type: '${j['target_type']}',
        id: '${j['target_id']}',
        label: '${j['label'] ?? j['target_id']}',
        costCentre: '${j['cost_centre'] ?? 'general'}',
        hours: _num(j['hours']) ?? 0,
        cost: _num(j['cost']),
        unpricedHours: _num(j['unpriced_hours']) ?? 0,
        complete: j['complete'] != false,
      );
}

class AttributionFlag {
  const AttributionFlag({required this.kind, required this.message, required this.action});
  final String kind;
  final String message;
  final String action;
}

class LabourAttribution {
  const LabourAttribution({this.targets = const [], this.lines = const [], this.flags = const [], this.withMoney = false,
      this.hoursAtWork = 0, this.hoursOnWork = 0, this.hoursUnallocated = 0, this.unpricedHours = 0, this.allocatedCost, this.unallocatedCost,
      this.costCentres = const {}, this.dairyPerLitre});

  final DairyPerLitre? dairyPerLitre;
  final List<AttributionTarget> targets;
  final List<AttributionLine> lines;
  final List<AttributionFlag> flags;
  final bool withMoney;
  final double hoursAtWork;
  final double hoursOnWork;
  final double hoursUnallocated;
  final double unpricedHours;
  final double? allocatedCost;
  final double? unallocatedCost;
  final Map<String, double> costCentres;

  static const empty = LabourAttribution();

  List<AttributionLine> linesOf(AttributionTarget t) => [for (final l in lines) if (l.targetType == t.type && l.targetId == t.id) l];

  factory LabourAttribution.fromJson(Object? json) {
    if (json is! Map) return empty;
    final totals = json['totals'] is Map ? json['totals'] as Map : const {};
    return LabourAttribution(
      targets: [for (final t in (json['targets'] as List? ?? const [])) AttributionTarget.fromJson((t as Map).cast<String, dynamic>())],
      lines: [for (final l in (json['lines'] as List? ?? const [])) AttributionLine.fromJson((l as Map).cast<String, dynamic>())],
      flags: [
        for (final f in (json['flags'] as List? ?? const []))
          if (f is Map) AttributionFlag(kind: '${f['kind']}', message: '${f['message'] ?? ''}', action: '${f['action'] ?? ''}')
      ],
      withMoney: json['with_money'] == true,
      hoursAtWork: _num(totals['hours_at_work']) ?? 0,
      hoursOnWork: _num(totals['hours_on_work']) ?? 0,
      hoursUnallocated: _num(totals['hours_unallocated']) ?? 0,
      unpricedHours: _num(totals['unpriced_hours']) ?? 0,
      allocatedCost: _num(totals['allocated_cost']),
      unallocatedCost: _num(totals['unallocated_cost']),
      costCentres: json['cost_centres'] is Map
          ? {for (final e in (json['cost_centres'] as Map).entries) '${e.key}': _num(e.value) ?? 0}
          : const {},
      dairyPerLitre: DairyPerLitre.fromJson(json['dairy_per_litre']),
    );
  }
}
