import 'package:flutter/foundation.dart';
import '../api/api_client.dart';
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

  // ------------------------------------------------------------ payroll (W10)
  /// The first day of the month on the payroll card (last month by default).
  DateTime payrollMonth = DateTime(DateTime.now().year, DateTime.now().month - 1);
  PayrollPreview? payrollPreview;
  /// The run posted for [payrollMonth], if any.
  PayrollRun? payrollRun;

  static String isoMonth(DateTime m) => '${m.year.toString().padLeft(4, '0')}-${m.month.toString().padLeft(2, '0')}';

  Future<void> loadPayroll([DateTime? month]) async {
    if (month != null) payrollMonth = DateTime(month.year, month.month);
    final key = isoMonth(payrollMonth);
    try {
      payrollPreview = PayrollPreview.fromJson(await _api.get('/payroll/preview', query: {'month': key}));
      final runId = payrollPreview?.postedRunId;
      payrollRun = runId == null ? null : PayrollRun.fromJson(await _api.get('/payroll/runs/$runId'));
    } on ApiException {
      payrollPreview = null;
      payrollRun = null;
    }
    notifyListeners();
  }

  /// Posts the month once; people with a problem are left out with a reason.
  Future<WriteResult> postPayroll(Map<String, String> leftOut) async {
    final result = await _api.write(() => _api.post('/payroll/runs', body: {
          'month': isoMonth(payrollMonth),
          'exclude': [for (final e in leftOut.entries) {'user_id': e.key, 'reason': e.value}],
        }));
    if (result.success && !result.queued) {
      payrollRun = PayrollRun.fromJson(result.data);
      notifyListeners();
    }
    return result;
  }

  Future<WriteResult> voidPayroll(String reason) async {
    final run = payrollRun;
    if (run == null) return WriteResult.fail('No payroll run');
    final result = await _api.write(() => _api.post('/payroll/runs/${run.id}/void', body: {'reason': reason.trim()}));
    if (result.success) await loadPayroll();
    return result;
  }

  /// A person's wages paid: their labour expense marked paid.
  Future<WriteResult> payWages(PayrollLine line) async {
    final run = payrollRun;
    if (run == null || line.expenseId == null) return WriteResult.fail('No expense');
    final result = await _api.write(() => _api.post('/finance/expenses/${line.expenseId}/paid', body: const {}));
    if (result.success) {
      payrollRun = run.withLines([for (final l in run.lines) l.id == line.id ? l.asPaid() : l]);
      notifyListeners();
    }
    return result;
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
