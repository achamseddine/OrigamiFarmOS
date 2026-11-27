import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../domain/entities/silage.dart';

/// The corn silage chain (master prompt Package 8): harvests taken in as the
/// farm's own feed, ensilings, checks at the silo, opening it, and the
/// trace from field to animal. Read from the server; every write is checked
/// there (who may, how much is in stock, whether it has fermented).
class SilageProvider extends ChangeNotifier {
  SilageProvider({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;

  List<SilageBatch> batches = [];
  List<ForageLot> forageLots = [];
  List<({String id, String name})> silos = [];
  bool loaded = false;

  List<SilageBatch> get fermenting => [for (final b in batches) if (b.fermenting) b];
  List<SilageBatch> get open => [for (final b in batches) if (!b.fermenting) b];

  Future<void> load() async {
    try {
      final json = await _api.get('/silage/batches');
      batches = [for (final b in json as List<dynamic>) SilageBatch.fromJson((b as Map).cast<String, dynamic>())];
    } catch (_) {
      // Keep what was there; the card says so when it is empty.
    }
    try {
      final json = await _api.get('/silage/forage-lots');
      forageLots = [for (final l in json as List<dynamic>) ForageLot.fromJson((l as Map).cast<String, dynamic>())];
    } catch (_) {}
    try {
      final json = await _api.get('/silage/silos');
      silos = [for (final s in json as List<dynamic>) (id: '${(s as Map)['id']}', name: '${s['name']}')];
    } catch (_) {}
    loaded = true;
    notifyListeners();
  }

  Future<SilageTrace?> trace(String batchId) async {
    try {
      return SilageTrace.fromJson((await _api.get('/silage/batches/$batchId/trace') as Map).cast<String, dynamic>());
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

  /// A harvest taken in as the farm's own feed (chopped forage for the silo).
  Future<WriteResult> harvestForFeed(String cropCycleId,
          {required double grossKg, double lossKg = 0, String? lossReason, double? moisturePct, required String forageName, double? chopCost}) =>
      _write(() => _api.post('/crop-plantings/$cropCycleId/feed-harvests', body: {
            'gross_quantity': grossKg,
            'unit': 'kg',
            'harvested_at': DateTime.now().toUtc().toIso8601String(),
            'loss_quantity': lossKg,
            if (lossReason != null && lossReason.trim().isNotEmpty) 'loss_reason': lossReason.trim(),
            'moisture_pct': ?moisturePct,
            'feed_product_name': forageName,
            'disposition': 'ensiling',
            'chop_cost': ?chopCost,
          }));

  /// An ensiling: lots into a silo, the silage held while it ferments.
  Future<WriteResult> ensile({
    required List<({String lotId, double quantity})> inputs,
    String? siloId,
    String? newSiloName,
    required String silageName,
    double? outputKg,
    int minFermentationDays = 21,
    double? dryMatterPct,
    double? densityKgM3,
  }) =>
      _write(() => _api.post('/silage/batches', body: {
            'inputs': [for (final i in inputs) {'feed_lot_id': i.lotId, 'quantity': i.quantity}],
            if (siloId != null) 'storage_location_id': siloId,
            if (siloId == null && newSiloName != null) 'new_silo_name': newSiloName.trim(),
            'output_product_name': silageName,
            'output_quantity': ?outputKg,
            'ensiled_at': DateTime.now().toUtc().toIso8601String(),
            'min_fermentation_days': minFermentationDays,
            'measured_dry_matter_pct': ?dryMatterPct,
            'density_kg_m3': ?densityKgM3,
          }));

  /// A check at the silo: a number (temperature, pH, dry matter, density) or words (smell, mould, what it looks like).
  Future<WriteResult> observe(String batchId, {required String type, double? value, String? text}) =>
      _write(() => _api.post('/silage/batches/$batchId/observations', body: {
            'observation_type': type,
            'value_numeric': ?value,
            if (text != null && text.trim().isNotEmpty) 'value_text': text.trim(),
            'observed_at': DateTime.now().toUtc().toIso8601String(),
          }));

  /// The silo opened: the silage released for feeding (before it is ready, the manager says why).
  Future<WriteResult> openSilo(String batchId, {String? earlyReason}) => _write(() => _api.post('/silage/batches/$batchId/open', body: {
        if (earlyReason != null && earlyReason.trim().isNotEmpty) 'early_reason': earlyReason.trim(),
      }));
}
