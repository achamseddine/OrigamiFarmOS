/// The corn silage chain (master prompt Package 8): what the server says
/// about a silo — read, never computed on the tablet. Every quantity comes
/// from the feed ledger.
double _d(Object? v) => (v as num?)?.toDouble() ?? 0;
double? _dn(Object? v) => (v as num?)?.toDouble();
DateTime? _t(Object? v) => v == null ? null : DateTime.tryParse('$v');

class SilageLot {
  const SilageLot({required this.id, required this.lotCode, required this.status, required this.onHand, required this.unit, this.unitCost, this.feedProduct});

  final String id;
  final String lotCode;
  final String status;
  final double onHand;
  final String unit;
  final double? unitCost;
  final String? feedProduct;

  bool get held => status == 'quarantined';

  factory SilageLot.fromJson(Map<String, dynamic> j) => SilageLot(
        id: '${j['id']}',
        lotCode: '${j['lot_code'] ?? ''}',
        status: '${j['status'] ?? 'active'}',
        onHand: _d(j['quantity_on_hand']),
        unit: '${j['unit'] ?? 'kg'}',
        unitCost: _dn(j['unit_cost']),
        feedProduct: j['feed_product'] as String?,
      );
}

/// A farm-produced lot that can go into a silo, with the harvest it came from.
class ForageLot {
  const ForageLot({required this.lot, this.cycleCode, this.field, this.harvestedAt});

  final SilageLot lot;
  final String? cycleCode;
  final String? field;
  final DateTime? harvestedAt;

  factory ForageLot.fromJson(Map<String, dynamic> j) {
    final h = (j['harvest'] as Map?)?.cast<String, dynamic>();
    return ForageLot(
      lot: SilageLot.fromJson(j),
      cycleCode: h?['crop_cycle_code'] as String?,
      field: h?['field'] as String?,
      harvestedAt: _t(h?['harvested_at']),
    );
  }
}

class SilageMassBalance {
  const SilageMassBalance({required this.inputs, required this.ensiled, required this.processLoss, this.processLossPct, required this.fed,
      required this.adjusted, required this.onHand, required this.unit});

  final double inputs;
  final double ensiled;
  final double processLoss;
  final double? processLossPct;
  final double fed;
  final double adjusted;
  final double onHand;
  final String unit;

  factory SilageMassBalance.fromJson(Map<String, dynamic> j) => SilageMassBalance(
        inputs: _d(j['inputs']),
        ensiled: _d(j['ensiled']),
        processLoss: _d(j['process_loss']),
        processLossPct: _dn(j['process_loss_pct']),
        fed: _d(j['fed']),
        adjusted: _d(j['adjusted']),
        onHand: _d(j['on_hand']),
        unit: '${j['unit'] ?? 'kg'}',
      );
}

class SilageBatch {
  const SilageBatch({
    required this.id,
    required this.code,
    required this.siloName,
    required this.ensiledAt,
    this.readyAt,
    this.daysToReady,
    this.openedAt,
    this.openedEarlyReason,
    required this.fermentationStatus,
    this.measuredDryMatterPct,
    this.densityKgM3,
    this.outputProduct,
    this.outputLot,
    required this.balance,
    this.latest = const {},
    this.alerts = const [],
    this.pending = false,
  });

  final String id;
  final String code;
  final String siloName;
  final DateTime ensiledAt;
  final DateTime? readyAt;
  final int? daysToReady;
  final DateTime? openedAt;
  final String? openedEarlyReason;

  /// fermenting | open | finished
  final String fermentationStatus;
  final double? measuredDryMatterPct;
  final double? densityKgM3;
  final String? outputProduct;
  final SilageLot? outputLot;
  final SilageMassBalance balance;

  /// The latest check of each kind: type → (number or words, unit).
  final Map<String, ({double? value, String? text, String? unit})> latest;

  /// What the latest checks say needs a look: ph_high, hot, mould, smell.
  final List<String> alerts;

  /// Saved on this tablet, waiting for the server.
  final bool pending;

  bool get fermenting => fermentationStatus == 'fermenting';
  bool get ready => fermenting && (daysToReady ?? 0) <= 0;

  factory SilageBatch.fromJson(Map<String, dynamic> j) {
    final latest = <String, ({double? value, String? text, String? unit})>{};
    ((j['latest'] as Map?) ?? const {}).forEach((k, v) {
      final o = (v as Map).cast<String, dynamic>();
      latest['$k'] = (value: _dn(o['value_numeric']), text: o['value_text'] as String?, unit: o['unit'] as String?);
    });
    return SilageBatch(
      id: '${j['id']}',
      code: '${j['code'] ?? ''}',
      siloName: '${((j['silo'] as Map?) ?? const {})['name'] ?? ''}',
      ensiledAt: _t(j['ensiled_at']) ?? DateTime.now(),
      readyAt: _t(j['ready_at']),
      daysToReady: (j['days_to_ready'] as num?)?.toInt(),
      openedAt: _t(j['opened_at']),
      openedEarlyReason: j['opened_early_reason'] as String?,
      fermentationStatus: '${j['fermentation_status'] ?? 'fermenting'}',
      measuredDryMatterPct: _dn(j['measured_dry_matter_pct']),
      densityKgM3: _dn(j['density_kg_m3']),
      outputProduct: j['output_product'] as String?,
      outputLot: j['output_lot'] is Map ? SilageLot.fromJson((j['output_lot'] as Map).cast<String, dynamic>()) : null,
      balance: SilageMassBalance.fromJson(((j['mass_balance'] as Map?) ?? const {}).cast<String, dynamic>()),
      latest: latest,
      alerts: [for (final a in (j['alerts'] as List? ?? const [])) '$a'],
      pending: j['pending'] == true,
    );
  }
}

/// Back to the fields, forward to the animals fed (§7).
class SilageTrace {
  const SilageTrace({required this.fields, required this.fedTo});

  final List<({String? cycleCode, String? field, String? crop, double quantity, String unit})> fields;
  final List<({String subjectType, String subjectId, String? name, double quantity})> fedTo;

  factory SilageTrace.fromJson(Map<String, dynamic> j) => SilageTrace(
        fields: [
          for (final f in (j['fields'] as List? ?? const []))
            (
              cycleCode: (f as Map)['crop_cycle_code'] as String?,
              field: f['field'] as String?,
              crop: f['crop'] as String?,
              quantity: _d(f['quantity']),
              unit: '${f['unit'] ?? 'kg'}',
            ),
        ],
        fedTo: [
          for (final e in (j['fed_to'] as List? ?? const []))
            (subjectType: '${(e as Map)['subject_type']}', subjectId: '${e['subject_id']}', name: e['name'] as String?, quantity: _d(e['quantity'])),
        ],
      );
}
