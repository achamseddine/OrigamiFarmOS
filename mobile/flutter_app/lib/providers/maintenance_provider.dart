import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../domain/entities/equipment.dart';
import '../domain/entities/user_profile.dart';

/// Equipment preventive maintenance (master prompt Package 9): the farm's
/// machines, what is due on them, and the work orders. The server decides
/// who may (the manager sets the plans; whoever may change the farm's
/// assets records readings and work), how much stock there is, and when the
/// next service is due.
class MaintenanceProvider extends ChangeNotifier {
  MaintenanceProvider({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;

  List<FarmAsset> assets = [];
  List<PlanStatus> due = [];
  List<WorkOrder> openWorkOrders = [];
  List<({String id, String name, String unit, double inStock})> parts = [];
  bool loaded = false;

  List<PlanStatus> get needingWork => [for (final p in due) if (p.status != 'ok') p];

  Future<void> load() async {
    Future<void> read(String path, void Function(List<dynamic>) apply, {Map<String, dynamic>? query}) async {
      try {
        apply(await _api.get(path, query: query) as List<dynamic>);
      } catch (_) {
        // Keep what was there; the screen says so when it is empty.
      }
    }

    await Future.wait([
      read('/assets', (j) => assets = [for (final a in j) FarmAsset.fromJson((a as Map).cast<String, dynamic>())]),
      read('/maintenance/due', (j) => due = [for (final p in j) PlanStatus.fromJson((p as Map).cast<String, dynamic>())]),
      read('/maintenance/work-orders', (j) => openWorkOrders = [for (final w in j) WorkOrder.fromJson((w as Map).cast<String, dynamic>())],
          query: {'open_only': true}),
      read('/maintenance/parts', (j) => parts = [
            for (final p in j)
              (id: '${(p as Map)['id']}', name: '${p['name']}', unit: '${p['unit'] ?? ''}', inStock: (p['current_qty'] as num?)?.toDouble() ?? 0),
          ]),
    ]);
    loaded = true;
    notifyListeners();
  }

  Future<AssetMaintenance?> history(String assetId) async {
    try {
      return AssetMaintenance.fromJson((await _api.get('/assets/$assetId/maintenance') as Map).cast<String, dynamic>());
    } catch (_) {
      return null;
    }
  }

  Future<WriteResult> _write(Future<dynamic> Function() call) async {
    final result = await _api.write(call);
    if (result.success && !result.queued) await load();
    if (result.success && result.queued) notifyListeners();
    return result;
  }

  Future<WriteResult> addAsset({required String name, required String assetType, String? manufacturer}) => _write(() => _api.post('/assets', body: {
        'name': name.trim(),
        'asset_type': assetType,
        if (manufacturer != null && manufacturer.trim().isNotEmpty) 'manufacturer': manufacturer.trim(),
      }));

  Future<WriteResult> addMeter(String assetId, {required String meterType, required String unit, double? rollover}) =>
      _write(() => _api.post('/assets/$assetId/meters', body: {'meter_type': meterType, 'unit': unit, 'rollover_value': ?rollover}));

  /// A meter read; queued offline it keeps the time it was read.
  Future<WriteResult> recordReading(String meterId, {required double value, bool rolledOver = false}) => _write(() => _api.post('/meters/$meterId/readings', body: {
        'reading_value': value,
        'measured_at': DateTime.now().toUtc().toIso8601String(),
        if (rolledOver) 'rolled_over': true,
      }));

  Future<WriteResult> addPlan({
    required String assetId,
    required String title,
    required String planType,
    int? intervalDays,
    String? meterId,
    double? intervalMeter,
    String? instructions,
  }) =>
      _write(() => _api.post('/maintenance/plans', body: {
            'asset_id': assetId,
            'title': title.trim(),
            'plan_type': planType,
            'interval_days': ?intervalDays,
            'meter_id': ?meterId,
            'interval_meter_quantity': ?intervalMeter,
            if (instructions != null && instructions.trim().isNotEmpty) 'instructions': instructions.trim(),
          }));

  Future<WriteResult> openWorkOrder({
    required String assetId,
    required String workType,
    String? planId,
    String priority = 'medium',
    String? problem,
    bool takeOutOfService = false,
  }) =>
      _write(() => _api.post('/maintenance/work-orders', body: {
            'asset_id': assetId,
            'work_type': workType,
            'maintenance_plan_id': ?planId,
            'priority': priority,
            if (problem != null && problem.trim().isNotEmpty) 'problem_description': problem.trim(),
            'take_out_of_service': takeOutOfService,
          }));

  Future<WriteResult> start(String workOrderId) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/start', body: {'started_at': DateTime.now().toUtc().toIso8601String()}));

  Future<WriteResult> addPart(String workOrderId, {required String itemId, required double quantity}) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/parts', body: {'inventory_item_id': itemId, 'quantity': quantity}));

  /// A part recorded by mistake goes back to stock by its own movement (the row stays, marked returned).
  Future<WriteResult> returnPart(String workOrderId, String partId, {required String reason}) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/parts/$partId/return', body: {'reason': reason}));

  /// An outside mechanic's charge is the farm's expense, posted once: owed
  /// ([paidNow] false) or paid on the spot.
  Future<WriteResult> addLabour(String workOrderId, {String? userId, String? provider, double? hours, double? cost, bool paidNow = false}) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/labour', body: {
            'user_id': ?userId,
            if (provider != null && provider.trim().isNotEmpty) 'external_provider': provider.trim(),
            'hours': ?hours,
            'cost_amount': ?cost,
            'payment': paidNow ? 'paid' : 'pending',
          }));

  /// The manager gives the work to someone: it becomes their task.
  Future<WriteResult> assign(String workOrderId, String userId) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/assign', body: {'user_id': userId}));

  /// The farm's people, for the manager's *Assign* (read when the dialog opens).
  Future<List<UserProfile>> people() async {
    try {
      final users = await _api.get('/users') as List<dynamic>;
      return [for (final u in users) UserProfile.fromJson((u as Map).cast<String, dynamic>())].where((u) => u.active).toList();
    } catch (_) {
      return const [];
    }
  }

  Future<WriteResult> complete(String workOrderId, {String? resolution, int? downtimeMinutes, double? meterReading}) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/complete', body: {
            if (resolution != null && resolution.trim().isNotEmpty) 'resolution_notes': resolution.trim(),
            'downtime_minutes': ?downtimeMinutes,
            'meter_reading': ?meterReading,
            'completed_at': DateTime.now().toUtc().toIso8601String(),
          }));

  Future<WriteResult> cancel(String workOrderId, {required String reason}) =>
      _write(() => _api.post('/maintenance/work-orders/$workOrderId/cancel', body: {'reason': reason}));
}
