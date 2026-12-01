/// Equipment preventive maintenance (master prompt Package 9): what the
/// server says about the farm's machines, their meters, their plans and the
/// work on them — read, never computed on the tablet.
double? _dn(Object? v) => (v as num?)?.toDouble();
double _d(Object? v) => (v as num?)?.toDouble() ?? 0;
DateTime? _t(Object? v) => v == null ? null : DateTime.tryParse('$v');

class FarmAsset {
  const FarmAsset({required this.id, required this.name, required this.assetType, required this.status, this.manufacturer, this.model});

  final String id;
  final String name;
  final String assetType;

  /// active | out_of_service | retired
  final String status;
  final String? manufacturer;
  final String? model;

  bool get outOfService => status == 'out_of_service';

  factory FarmAsset.fromJson(Map<String, dynamic> j) => FarmAsset(
        id: '${j['id']}',
        name: '${j['name'] ?? ''}',
        assetType: '${j['asset_type'] ?? 'other'}',
        status: '${j['status'] ?? 'active'}',
        manufacturer: j['manufacturer'] as String?,
        model: j['model'] as String?,
      );
}

class AssetMeter {
  const AssetMeter({required this.id, required this.meterType, required this.unit, this.latest, this.latestAt, this.rollover});

  final String id;
  final String meterType;
  final String unit;
  final double? latest;
  final DateTime? latestAt;
  final double? rollover;

  factory AssetMeter.fromJson(Map<String, dynamic> j) => AssetMeter(
        id: '${j['id']}',
        meterType: '${j['meter_type'] ?? 'other'}',
        unit: '${j['unit'] ?? ''}',
        latest: _dn(j['latest']),
        latestAt: _t(j['latest_at']),
        rollover: _dn(j['rollover_value']),
      );
}

/// A maintenance plan and where it stands: overdue | due | soon | ok.
class PlanStatus {
  const PlanStatus({
    required this.planId,
    required this.assetId,
    required this.asset,
    required this.title,
    required this.status,
    this.nextDueDate,
    this.daysLeft,
    this.daysOver,
    this.nextDueMeter,
    this.meterReading,
    this.meterLeft,
    this.meterOver,
    this.meterUnit,
    this.openWorkOrderId,
  });

  final String planId;
  final String assetId;
  final String asset;
  final String title;
  final String status;
  final DateTime? nextDueDate;
  final int? daysLeft;
  final int? daysOver;
  final double? nextDueMeter;
  final double? meterReading;
  final double? meterLeft;
  final double? meterOver;
  final String? meterUnit;
  final String? openWorkOrderId;

  bool get needsWork => status == 'overdue' || status == 'due';

  factory PlanStatus.fromJson(Map<String, dynamic> j) => PlanStatus(
        planId: '${j['plan_id'] ?? j['id']}',
        assetId: '${j['asset_id']}',
        asset: '${j['asset'] ?? ''}',
        title: '${j['title'] ?? ''}',
        status: '${j['status'] ?? 'ok'}',
        nextDueDate: _t(j['next_due_date']),
        daysLeft: (j['days_left'] as num?)?.toInt(),
        daysOver: (j['days_over'] as num?)?.toInt(),
        nextDueMeter: _dn(j['next_due_meter']),
        meterReading: _dn(j['meter_reading']),
        meterLeft: _dn(j['meter_left']),
        meterOver: _dn(j['meter_over']),
        meterUnit: j['meter_unit'] as String?,
        openWorkOrderId: j['open_work_order_id'] as String?,
      );
}

class WorkOrderCosts {
  const WorkOrderCosts({required this.parts, required this.labour, required this.total, this.unpriced = const []});

  final double parts;
  final double labour;
  final double total;
  final List<String> unpriced;

  factory WorkOrderCosts.fromJson(Map<String, dynamic>? j) => WorkOrderCosts(
        parts: _d(j?['parts']),
        labour: _d(j?['labour']),
        total: _d(j?['total']),
        unpriced: [for (final u in (j?['unpriced'] as List? ?? const [])) '$u'],
      );
}

class WorkOrder {
  const WorkOrder({
    required this.id,
    required this.number,
    required this.assetId,
    required this.asset,
    required this.workType,
    required this.priority,
    required this.status,
    this.planId,
    this.problem,
    this.parts = const [],
    this.labour = const [],
    required this.costs,
    this.tookOutOfService = false,
    this.downtimeMinutes,
    this.assignedTo,
    this.assignedToName,
  });

  final String id;
  final String number;
  final String assetId;
  final String asset;
  final String workType;
  final String priority;

  /// open | in_progress | completed | cancelled
  final String status;
  final String? planId;
  final String? problem;
  /// The parts it used; a part recorded by mistake is `returned` (back in stock, still listed).
  final List<({String id, String name, double quantity, String unit, double? cost, bool returned})> parts;
  final List<({String name, double? hours, double? cost, bool expensed})> labour;
  final WorkOrderCosts costs;
  final bool tookOutOfService;
  final int? downtimeMinutes;
  final String? assignedTo;
  final String? assignedToName;

  bool get isOpen => status == 'open' || status == 'in_progress';

  factory WorkOrder.fromJson(Map<String, dynamic> j) => WorkOrder(
        id: '${j['id']}',
        number: '${j['work_order_no'] ?? ''}',
        assetId: '${j['asset_id']}',
        asset: '${j['asset'] ?? ''}',
        workType: '${j['work_type'] ?? 'corrective'}',
        priority: '${j['priority'] ?? 'medium'}',
        status: '${j['status'] ?? 'open'}',
        planId: j['maintenance_plan_id'] as String?,
        problem: j['problem_description'] as String?,
        parts: [
          for (final p in (j['parts'] as List? ?? const []))
            (
              id: '${(p as Map)['id'] ?? ''}',
              name: '${p['name'] ?? ''}',
              quantity: _d(p['quantity']),
              unit: '${p['unit'] ?? ''}',
              cost: _dn(p['cost']),
              returned: p['status'] == 'returned',
            ),
        ],
        labour: [
          for (final l in (j['labour'] as List? ?? const []))
            (name: '${(l as Map)['name'] ?? ''}', hours: _dn(l['hours']), cost: _dn(l['cost_amount']), expensed: l['expense_id'] != null),
        ],
        costs: WorkOrderCosts.fromJson((j['costs'] as Map?)?.cast<String, dynamic>()),
        tookOutOfService: j['took_out_of_service'] == true,
        downtimeMinutes: (j['downtime_minutes'] as num?)?.toInt(),
        assignedTo: j['assigned_to'] as String?,
        assignedToName: j['assigned_to_name'] as String?,
      );
}

/// An asset's maintenance on file (GET /assets/{id}/maintenance).
class AssetMaintenance {
  const AssetMaintenance({required this.meters, required this.plans, required this.workOrders, required this.workOrdersDone, required this.cost,
      required this.downtimeMinutes});

  final List<AssetMeter> meters;
  final List<PlanStatus> plans;
  final List<WorkOrder> workOrders;
  final int workOrdersDone;
  final double cost;
  final int downtimeMinutes;

  factory AssetMaintenance.fromJson(Map<String, dynamic> j) {
    final totals = (j['totals'] as Map?)?.cast<String, dynamic>() ?? const {};
    return AssetMaintenance(
      meters: [for (final m in (j['meters'] as List? ?? const [])) AssetMeter.fromJson((m as Map).cast<String, dynamic>())],
      plans: [for (final p in (j['plans'] as List? ?? const [])) PlanStatus.fromJson((p as Map).cast<String, dynamic>())],
      workOrders: [for (final w in (j['work_orders'] as List? ?? const [])) WorkOrder.fromJson((w as Map).cast<String, dynamic>())],
      workOrdersDone: (totals['work_orders'] as num?)?.toInt() ?? 0,
      cost: _d(totals['cost']),
      downtimeMinutes: (totals['downtime_minutes'] as num?)?.toInt() ?? 0,
    );
  }
}
