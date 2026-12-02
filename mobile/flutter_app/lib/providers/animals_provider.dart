import 'package:flutter/foundation.dart';
import '../api/api_client.dart';
import '../core/util/record_dates.dart';
import '../domain/entities/animal.dart';
import '../domain/entities/production_records.dart';

/// Animal digital twins (Constitution: "Every object has one digital
/// twin"). Always-online: [load] fetches the farm's animals from the
/// backend, and every quick action posts straight to the corresponding
/// endpoint, then updates this in-memory projection from the response so
/// every screen reflects the change immediately.
class AnimalsProvider extends ChangeNotifier {
  AnimalsProvider({required ApiClient apiClient, required String farmId, required String currentUserId})
      : _api = apiClient,
        _farmId = farmId,
        _currentUserId = currentUserId;

  final ApiClient _api;

  /// Her lab samples, newest first (results and whether each is over the limit).
  Future<List<Map<String, dynamic>>> labSamples(String animalId) async {
    try {
      final rows = await _api.get('/lab/samples', query: {'subject_type': 'animal', 'subject_id': animalId, 'limit': '10'}) as List;
      return [for (final r in rows) Map<String, dynamic>.from(r as Map)];
    } catch (_) {
      return const [];
    }
  }

  /// A milk test of hers from the lab; offline it waits in the outbox.
  Future<WriteResult> recordMilkTest(String animalId, {required DateTime sampledAt, String? lab, String? reference, required List<Map<String, dynamic>> results}) =>
      _api.write(() => _api.post('/lab/samples', body: {
            'sample_type': 'milk_animal',
            'subject_id': animalId,
            'sampled_at': sampledAt.toUtc().toIso8601String(),
            if (lab != null && lab.trim().isNotEmpty) 'lab_name': lab.trim(),
            if (reference != null && reference.trim().isNotEmpty) 'reference': reference.trim(),
            'results': results,
          }));

  /// The documents of a record (an animal, a health case, an expense…).
  Future<List<Map<String, dynamic>>> documents(String entityType, String entityId) async {
    try {
      final rows = await _api.get('/documents', query: {'entity_type': entityType, 'entity_id': entityId}) as List;
      return [for (final r in rows) Map<String, dynamic>.from(r as Map)];
    } catch (_) {
      return const [];
    }
  }

  /// A document added to a record (a photographed page, base64); offline it
  /// waits in the outbox.
  Future<WriteResult> addDocument({required String entityType, required String entityId, required String docType, required String title,
          required String dataBase64}) =>
      _api.write(() => _api.post('/documents', body: {
            'entity_type': entityType, 'entity_id': entityId, 'doc_type': docType, 'title': title, 'data_base64': dataBase64,
          }));

  /// Why her milk fell: her last days against the weeks before and the
  /// explanations the records support. Read-only; null when it cannot be read.
  Future<Map<String, dynamic>?> milkInvestigation(String animalId) async {
    try {
      return Map<String, dynamic>.from(await _api.get('/animals/$animalId/milk-investigation') as Map);
    } catch (_) {
      return null;
    }
  }
  final String _farmId;
  final String _currentUserId;
  List<Animal> _animals = [];
  List<TreatmentRecord> _treatments = [];
  bool loading = false;

  List<Animal> get animals => List.unmodifiable(_animals);
  List<TreatmentRecord> get treatments => List.unmodifiable(_treatments);

  Animal byId(String id) => _animals.firstWhere((a) => a.id == id, orElse: () => _animals.first);

  /// The animal with this id, or null while the herd is still loading —
  /// or when it is not on this farm's list at all.
  Animal? find(String id) {
    for (final a in [..._animals, ..._exited]) {
      if (a.id == id) return a;
    }
    return null;
  }

  List<TreatmentRecord> treatmentsFor(String entityId) => _treatments.where((t) => t.entityId == entityId).toList();

  Future<void> load() async {
    loading = true;
    notifyListeners();
    try {
      final results = await Future.wait([
        _api.get('/animals', query: {'farm_id': _farmId}),
        _api.get('/health/treatments', query: {'farm_id': _farmId}),
      ]);
      final animalsJson = results[0] as List<dynamic>;
      final treatmentsJson = results[1] as List<dynamic>;
      _animals = animalsJson.map((e) => Animal.fromJson(e as Map<String, dynamic>)).toList();
      _treatments = treatmentsJson.map((e) => TreatmentRecord.fromJson(e as Map<String, dynamic>)).toList();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  /// Full digital-twin fetch for one animal (backend `AnimalDigitalTwinOut`
  /// — see api/v1/animals.py::get_animal): the usual [AnimalOut] fields
  /// plus raw-dict `recent_observations`/`recent_events`/
  /// `open_recommendations` lists, scoped server-side to this animal.
  Future<Map<String, dynamic>> fetchDigitalTwin(String animalId) async => await _api.get('/animals/$animalId') as Map<String, dynamic>;

  Future<WriteResult> recordObservation({
    required String animalId,
    required String observationType,
    required String quality,
    String? severity,
    String? notes,
    String? observerId,
  }) {
    return _api.write(() => _api.post('/observations', body: {
          'farm_id': _farmId,
          'entity_type': 'animal',
          'entity_id': animalId,
          'observation_type': observationType,
          'quality': quality,
          'severity': severity,
          'notes': notes,
          'observer_id': observerId ?? _currentUserId,
        }));
  }

  Future<WriteResult> recordMilk({
    required String animalId,
    required String session,
    required double liters,
    required String destination,
    // Already answered "a second milking" on the form: the server's
    // same-session check is not asked again.
    bool confirmDuplicate = false,
    // When it was milked: now unless the form says another day (milk noted
    // on paper and entered later). Always sent, so a record queued offline
    // carries its own date rather than the moment it reaches the server.
    DateTime? recordedAt,
  }) async {
    final at = recordedAt ?? DateTime.now();
    final result = await _api.write(() => _api.post('/production/milk', body: {
          'animal_id': animalId,
          'session': session,
          'liters': liters,
          'destination': destination,
          'recorded_at': at.toUtc().toIso8601String(),
          if (confirmDuplicate) 'confirm_duplicate': true,
        }));
    // Only today's milk is "milk today"; an earlier day's shows in the
    // history and charts once they reload.
    if (result.success && isToday(at)) {
      _replace(animalId, (a) => a.copyWith(milkTodayL: (a.milkTodayL ?? 0) + liters));
    }
    return result;
  }

  /// Registers a new animal (tech spec §13). Financial fields are dropped
  /// server-side unless the caller also holds Finance.
  Future<WriteResult> createAnimal(Map<String, dynamic> body) async {
    final result = await _api.write(() => _api.post('/animals', body: body));
    if (result.success) await load();
    return result;
  }

  /// Each cow's number in the milking line (v0.8.2): [numbers] maps an
  /// animal to her number, or to null to take it away. The server keeps
  /// the numbers unique on the farm; animals not named keep theirs.
  Future<WriteResult> setMilkingQueue(Map<String, int?> numbers) async {
    final result = await _api.write(() => _api.put('/animals/milking-queue', body: {
          'numbers': [for (final e in numbers.entries) {'animal_id': e.key, 'number': e.value}],
        }));
    if (result.success) await load();
    return result;
  }

  /// Full edit of an animal record (tech spec §12).
  Future<WriteResult> updateAnimal(String animalId, Map<String, dynamic> body) async {
    final result = await _api.write(() => _api.put('/animals/$animalId', body: body));
    if (result.success) await load();
    return result;
  }

  Future<WriteResult> recordTreatment({
    required String animalId,
    required String medication,
    required String dose,
    required String route,
    String? diagnosis,
    DateTime? withdrawalUntil,
    String? notes,
    String? responsibleUserId,
  }) async {
    final result = await _api.write(() => _api.post('/health/treatments', body: {
          'entity_type': 'animal',
          'entity_id': animalId,
          'medication': medication,
          'dose': dose,
          'route': route,
          'responsible_user_id': responsibleUserId ?? _currentUserId,
          'diagnosis': diagnosis,
          'withdrawal_until': withdrawalUntil?.toIso8601String(),
          'notes': notes,
        }));
    if (result.success) {
      _replace(
        animalId,
        (a) => a.copyWith(
          status: AnimalHealthStatus.underTreatment,
          underWithdrawalUntil: withdrawalUntil,
          withdrawalReason: withdrawalUntil != null ? 'Medication' : null,
        ),
      );
    }
    return result;
  }

  List<Animal> _exited = [];

  /// Animals that were sold, died or otherwise left the farm — kept on
  /// record, fetched only when someone asks for them (registry filter).
  List<Animal> get exited => List.unmodifiable(_exited);

  Future<void> loadExited() async {
    final rows = await _api.get('/animals', query: {'farm_id': _farmId, 'include_exited': true}) as List<dynamic>;
    _exited = [
      for (final r in rows)
        if ((r as Map<String, dynamic>)['lifecycle_status'] != null && r['lifecycle_status'] != 'active') Animal.fromJson(r),
    ];
    notifyListeners();
  }

  /// The animal's dated weights, newest first (`GET /animals/{id}/weights`).
  Future<List<WeightRecord>> fetchWeights(String animalId) async {
    final rows = await _api.get('/animals/$animalId/weights') as List<dynamic>;
    final weights = [for (final r in rows) WeightRecord.fromJson(r as Map<String, dynamic>)];
    weights.sort((a, b) => b.measuredAt.compareTo(a.measuredAt));
    return weights;
  }

  /// A weighing. The server makes the newest weight the animal's
  /// `weight_kg`; the herd row shows it at once.
  Future<WriteResult> recordWeight({required String animalId, required double weightKg, required String method, DateTime? measuredAt, String? notes}) async {
    final result = await _api.write(() => _api.post('/animals/$animalId/weights', body: {
          'weight_kg': weightKg,
          'method': method,
          'measured_at': ?measuredAt?.toUtc().toIso8601String(),
          'notes': ?notes,
        }));
    if (result.success) _replace(animalId, (a) => a.copyWith(weightKg: weightKg));
    return result;
  }

  Future<WriteResult> moveAnimal({required String animalId, required String newLocation}) async {
    final result = await _api.write(() => _api.patch('/animals/$animalId', body: {'location_label': newLocation}));
    if (result.success) {
      _replace(animalId, (a) => a.copyWith(location: newLocation));
    }
    return result;
  }

  void _replace(String animalId, Animal Function(Animal) transform) {
    final index = _animals.indexWhere((a) => a.id == animalId);
    if (index == -1) return;
    _animals[index] = transform(_animals[index]);
    notifyListeners();
  }
}
