import 'package:flutter/foundation.dart';
import '../api/api_client.dart';
import '../data/local/local_store.dart' show newUuid;
import '../domain/entities/responsibility.dart';
import '../domain/entities/employee.dart';
import '../domain/entities/notification.dart';
import '../domain/entities/personnel.dart';

/// Employees & Responsibilities (tech spec §8/§9/§11) plus the Audit
/// History (§23) — both manager-facing, both driven by the same screen.
class EmployeesProvider extends ChangeNotifier {
  EmployeesProvider({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;
  List<Employee> _employees = [];
  List<AuditEvent> _audit = [];
  bool loading = false;
  String? error;

  List<Employee> get employees => List.unmodifiable(_employees);
  List<Employee> get activeEmployees => _employees.where((e) => e.active).toList();
  List<AuditEvent> get auditEvents => List.unmodifiable(_audit);

  Employee? byId(String id) {
    for (final e in _employees) {
      if (e.id == id) return e;
    }
    return null;
  }

  Future<void> load({bool includeInactive = false}) async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      final json = await _api.get('/employees', query: {'include_inactive': includeInactive}) as List<dynamic>;
      _employees = json.map((e) => Employee.fromJson(e as Map<String, dynamic>)).toList();
    } on ApiException catch (e) {
      error = e.message;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<WriteResult> createEmployee({
    required String name,
    required String password,
    String? email,
    String? phone,
    String role = 'worker',
    String? department,
    String? jobTitle,
    String employmentStatus = 'active',
    DateTime? startDate,
    List<String>? workingDays,
    String? workingHours,
    String? notes,
    List<ModulePermission>? permissions,
  }) async {
    final result = await _api.write(() => _api.post('/employees', body: {
          'name': name,
          'password': password,
          'email': email?.trim().toLowerCase(),
          'phone': phone,
          'role': role,
          'department': department,
          'job_title': jobTitle,
          'employment_status': employmentStatus,
          'start_date': startDate?.toIso8601String(),
          'working_days': workingDays,
          'working_hours': workingHours,
          'notes': notes,
          if (permissions != null) 'permissions': [for (final p in permissions) p.toJson()],
        }));
    if (result.success) await load();
    return result;
  }

  Future<WriteResult> updateEmployee(String id, Map<String, dynamic> changes) async {
    final result = await _api.write(() => _api.patch('/employees/$id', body: changes));
    if (result.success) await load();
    return result;
  }

  Future<WriteResult> deactivate(String id) async {
    final result = await _api.write(() => _api.delete('/employees/$id'));
    if (result.success) await load();
    return result;
  }

  // ------------------------------------------------------------ responsibilities
  /// What the signed-in person looks after — their day is built from it.
  List<WorkResponsibility> mine = [];

  Future<void> loadMine() async {
    try {
      final json = await _api.get('/me/responsibilities') as List<dynamic>;
      mine = [for (final r in json) WorkResponsibility.fromJson(r as Map<String, dynamic>)];
      notifyListeners();
    } on ApiException {
      // An older server, or offline with nothing cached: no card.
    }
  }

  Future<List<WorkResponsibility>> responsibilitiesOf(String employeeId) async {
    final json = await _api.get('/employees/$employeeId/responsibilities') as List<dynamic>;
    return [for (final r in json) WorkResponsibility.fromJson(r as Map<String, dynamic>)];
  }

  /// Makes the employee responsible for an animal / group / species /
  /// field with these duties; the server adds the module access they need.
  Future<WriteResult> assignResponsibility(String employeeId, {required String scopeType, required String scopeId, required List<String> duties, String? notes}) async {
    final result = await _api.write(() => _api.post('/employees/$employeeId/responsibilities', body: {
          'scope_type': scopeType,
          'scope_id': scopeId,
          'duties': duties,
          if (notes != null && notes.trim().isNotEmpty) 'notes': notes.trim(),
        }));
    if (result.success) await load();
    return result;
  }

  Future<WriteResult> endResponsibility(String employeeId, String responsibilityId, {String? reason}) =>
      _api.write(() => _api.post('/employees/$employeeId/responsibilities/$responsibilityId/end', body: {
            if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
          }));

  /// Replaces the employee's whole responsibility set — anything not sent
  /// is revoked, which is what the permission matrix means when it saves.
  Future<WriteResult> setPermissions(String id, List<ModulePermission> permissions) async {
    final result = await _api.write(() => _api.put('/employees/$id/permissions', body: {
          'permissions': [for (final p in permissions) p.toJson()],
        }));
    if (result.success) await load();
    return result;
  }

  // ------------------------------------------------------------ attendance (W9)
  /// The day's sheet: everyone active, with their record of the day or none.
  List<AttendanceRow> attendance = [];
  String attendanceDay = '';
  LabourSummary labour = LabourSummary.empty;

  static String isoDay(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  Future<void> loadAttendance(DateTime day) async {
    attendanceDay = isoDay(day);
    try {
      final json = await _api.get('/attendance/day', query: {'day': attendanceDay});
      attendance = json is Map
          ? [for (final p in (json['people'] as List? ?? const [])) AttendanceRow.fromJson((p as Map).cast<String, dynamic>())]
          : [];
    } on ApiException catch (e) {
      error = e.message;
    }
    notifyListeners();
  }

  /// Present (with hours, if known) or away (absent, leave, sick). Offline
  /// it waits in the outbox and the row shows it as waiting.
  Future<WriteResult> recordAttendance(String userId, {required String status, double? hours, String? reason}) async {
    final day = attendanceDay;
    final result = await _api.write(() => _api.post('/attendance', body: {
          'user_id': userId,
          'work_date': day,
          'status': status,
          if (hours != null) 'hours': hours,
          if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
        }));
    if (result.success) {
      final record = AttendanceRecord(
          id: '${(result.data is Map ? (result.data as Map)['id'] : null) ?? ''}', userId: userId, workDate: day, status: status, hours: hours,
          reason: reason, pending: result.queued);
      attendance = [for (final r in attendance) r.userId == userId ? r.withRecord(record) : r];
      notifyListeners();
    }
    return result;
  }

  /// A wrong day is voided with the reason, then recorded again.
  Future<WriteResult> voidAttendance(AttendanceRecord record, String reason) async {
    final result = await _api.write(() => _api.post('/attendance/${record.id}/void', body: {'reason': reason.trim()}));
    if (result.success) {
      attendance = [for (final r in attendance) r.userId == record.userId ? r.withRecord(null) : r];
      notifyListeners();
    }
    return result;
  }

  Future<void> loadLabour({DateTime? start, DateTime? end}) async {
    try {
      labour = LabourSummary.fromJson(await _api.get('/labour/summary', query: {
        if (start != null) 'start': isoDay(start),
        if (end != null) 'end': isoDay(end),
      }));
    } on ApiException {
      labour = LabourSummary.empty;
    }
    notifyListeners();
  }

  Future<List<PayRate>> payRates(String employeeId) async {
    final json = await _api.get('/employees/$employeeId/pay-rates');
    return json is List ? [for (final r in json) PayRate.fromJson((r as Map).cast<String, dynamic>())] : [];
  }

  /// A new rate from a date; the server closes the previous one.
  Future<WriteResult> setPayRate(String employeeId, {required String basis, required double amount, required String currency, required DateTime from}) =>
      _api.write(() => _api.post('/employees/$employeeId/pay-rates', body: {
            'basis': basis,
            'amount': amount,
            'currency': currency,
            'valid_from': isoDay(from),
          }));

  // ------------------------------------------------ labour attribution (W10)
  /// The day's work: per person, hours at work against hours on work.
  List<WorkDayRow> workDay = [];
  WorkTargets workTargets = WorkTargets.empty;
  LabourAttribution attribution = LabourAttribution.empty;

  Future<void> loadWorkTime(DateTime day) async {
    try {
      final json = await _api.get('/work-time/day', query: {'day': isoDay(day)});
      workDay = json is Map
          ? [for (final p in (json['people'] as List? ?? const [])) WorkDayRow.fromJson((p as Map).cast<String, dynamic>())]
          : [];
      if (workTargets.groups.isEmpty && workTargets.activities.isEmpty) {
        workTargets = WorkTargets.fromJson(await _api.get('/work-time/targets'));
      }
    } on ApiException catch (e) {
      error = e.message;
    }
    notifyListeners();
  }

  /// My Day (W11): the signed-in person's own day and the work they look after.
  WorkDayRow? myWork;
  String myWorkDay = '';
  List<WorkTarget> mySuggested = [];

  Future<void> loadMyWork() async {
    try {
      final json = await _api.get('/me/work-time');
      if (json is Map) {
        myWorkDay = '${json['date'] ?? isoDay(DateTime.now())}';
        final people = json['people'] as List? ?? const [];
        myWork = people.isEmpty ? null : WorkDayRow.fromJson((people.first as Map).cast<String, dynamic>());
        mySuggested = [for (final x in (json['suggested'] as List? ?? const [])) if (x is Map) WorkTarget.suggested(x)];
      }
      if (workTargets.groups.isEmpty && workTargets.activities.isEmpty) {
        workTargets = WorkTargets.fromJson(await _api.get('/work-time/targets'));
      }
    } on ApiException catch (e) {
      error = e.message;
    }
    notifyListeners();
  }

  /// Clock in / out (W12): today's record, a shift still open, and one
  /// forgotten open too long to close here (the manager sets its time out).
  /// [clockReady] is false against a server without clocking.
  bool clockReady = false;
  AttendanceRecord? myToday;
  AttendanceRecord? myOpen;
  AttendanceRecord? myForgotten;

  Future<void> loadMyClock() async {
    try {
      final json = await _api.get('/me/clock');
      clockReady = json is Map;
      if (json is Map) {
        AttendanceRecord? rec(Object? x) => x is Map ? AttendanceRecord.fromJson(x.cast<String, dynamic>()) : null;
        myToday = rec(json['today']);
        myOpen = rec(json['open']);
        myForgotten = rec(json['forgotten']);
      }
    } on ApiException {
      clockReady = false;
    }
    notifyListeners();
  }

  /// The time is this tablet's at the tap, so a clock-in sent later from the
  /// outbox keeps it — and a resend is the same record on the server.
  Future<WriteResult> clockIn({DateTime? at}) async {
    final t = (at ?? DateTime.now()).toUtc();
    final result = await _api.write(() => _api.post('/me/clock-in', body: {'at': t.toIso8601String()}));
    if (result.success) {
      final id = '${(result.data is Map ? (result.data as Map)['id'] : null) ?? ''}';
      myOpen = myToday = AttendanceRecord(id: id, userId: myWork?.userId ?? '', workDate: myWorkDay, status: 'present', checkIn: t,
          selfRecorded: true, open: true, pending: result.queued);
      notifyListeners();
      if (!result.queued) await loadMyWork();
    }
    return result;
  }

  Future<WriteResult> clockOut({DateTime? at}) async {
    final open = myOpen;
    if (open == null) return const WriteResult.fail('Not clocked in');
    final t = (at ?? DateTime.now()).toUtc();
    final result = await _api.write(() => _api.post('/me/clock-out', body: {'at': t.toIso8601String()}));
    if (result.success) {
      final closed = open.closedAt(t, pending: result.queued);
      myOpen = null;
      if (myToday == null || myToday!.id == open.id) myToday = closed;
      notifyListeners();
      if (!result.queued) await loadMyWork();
    }
    return result;
  }

  /// A shift left open: the manager sets the time the person left.
  Future<WriteResult> closeShift(AttendanceRecord record, DateTime out) async {
    final t = out.toUtc();
    final result = await _api.write(() => _api.post('/attendance/${record.id}/clock-out', body: {'at': t.toIso8601String()}));
    if (result.success) {
      final closed = record.closedAt(t, pending: result.queued);
      attendance = [for (final r in attendance) r.record?.id == record.id ? r.withRecord(closed) : r];
      notifyListeners();
    }
    return result;
  }

  /// Hours on a piece of work, for the day shown. A client reference goes
  /// with it, so a resend from the outbox is the same entry on the server.
  Future<WriteResult> recordWorkTime(String userId, WorkTarget target, double hours, {String? task, String? day}) async {
    day ??= attendanceDay.isEmpty ? isoDay(DateTime.now()) : attendanceDay;
    final ref = newUuid();
    final result = await _api.write(() => _api.post('/work-time', body: {
          'user_id': userId,
          'work_date': day,
          'hours': hours,
          'target_type': target.type,
          'target_id': target.id,
          if (task != null) 'task': task,
          'client_ref': ref,
        }));
    if (result.success) {
      final id = '${(result.data is Map ? (result.data as Map)['id'] : null) ?? ref}';
      final item = WorkItem(sourceType: 'work_time', sourceId: id, hours: hours, targetType: target.type, targetId: target.id,
          targetLabel: target.label, task: task, pending: result.queued);
      if (day == attendanceDay || attendanceDay.isEmpty) workDay = [for (final r in workDay) r.userId == userId ? r.withWork(item) : r];
      if (myWork?.userId == userId && day == myWorkDay) myWork = myWork!.withWork(item);
      notifyListeners();
    }
    return result;
  }

  /// A correction: the entry voided with its reason (then recorded again).
  Future<WriteResult> voidWorkTime(String userId, WorkItem item, String reason) async {
    final result = await _api.write(() => _api.post('/work-time/${item.sourceId}/void', body: {'reason': reason.trim()}));
    if (result.success) {
      workDay = [for (final r in workDay) r.userId == userId ? r.withoutWork(item.sourceId) : r];
      if (myWork?.userId == userId) myWork = myWork!.withoutWork(item.sourceId);
      notifyListeners();
    }
    return result;
  }

  Future<void> loadAttribution({DateTime? start, DateTime? end}) async {
    try {
      attribution = LabourAttribution.fromJson(await _api.get('/labour/attribution', query: {
        if (start != null) 'start': isoDay(start),
        if (end != null) 'end': isoDay(end),
      }));
    } on ApiException {
      attribution = LabourAttribution.empty;
    }
    notifyListeners();
  }

  Future<void> loadAudit({String? entityType, String? entityId, String? module, String? userId}) async {
    try {
      final json = await _api.get('/audit', query: {
        if (entityType != null) 'entity_type': entityType,
        if (entityId != null) 'entity_id': entityId,
        if (module != null) 'module': module,
        if (userId != null) 'user_id': userId,
      }) as List<dynamic>;
      _audit = json.map((e) => AuditEvent.fromJson(e as Map<String, dynamic>)).toList();
      notifyListeners();
    } on ApiException catch (e) {
      error = e.message;
      notifyListeners();
    }
  }
}
