import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../core/util/server_url.dart';
import '../domain/entities/animal_photo.dart';

/// Animal photos (master prompt Package 10; ADR-009): read from the farm
/// server, taken on the tablet or in the browser. A photo is sent as base64
/// JSON through the same outbox as every other record, so one taken with no
/// network waits on the device (shown here as waiting) and is sent on the
/// next sync, once, with its own idempotency key.
class AnimalPhotosProvider extends ChangeNotifier {
  AnimalPhotosProvider({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;
  final Map<String, List<AnimalPhoto>> _byAnimal = {};

  /// Taken here and waiting for the server (this session).
  final Map<String, List<Uint8List>> _waiting = {};

  List<AnimalPhoto> photosOf(String animalId) => List.unmodifiable(_byAnimal[animalId] ?? const []);
  List<Uint8List> waitingFor(String animalId) => List.unmodifiable(_waiting[animalId] ?? const []);

  /// A photo's address the server answered, as a full address on that server.
  String resolve(String path) => resolveServerPath(_api.baseUrl, path);

  /// The sign-in, sent with every photo: the server serves a photo only to a
  /// signed-in person of its farm (ADR-009).
  Map<String, String> get imageHeaders => {if (_api.token != null) 'Authorization': 'Bearer ${_api.token}'};

  Future<void> load(String animalId) async {
    try {
      final json = await _api.get('/animals/$animalId/photos') as List<dynamic>;
      _byAnimal[animalId] = [for (final p in json) AnimalPhoto.fromJson((p as Map).cast<String, dynamic>())];
    } catch (_) {
      // Offline: keep what was there; the card says the photos are on the server.
    }
    await _waitingFromOutbox(animalId);
    notifyListeners();
  }

  /// Photos still in the outbox for [animalId] — after a restart or a new
  /// sign-in too, since the outbox is on the device, not in memory.
  Future<void> _waitingFromOutbox(String animalId) async {
    final store = _api.store;
    if (store == null || !store.available) return;
    try {
      final pending = await store.outbox(pendingOnly: true);
      final photos = <Uint8List>[];
      for (final item in pending) {
        final body = item.body;
        if (item.method == 'POST' && item.path == '/animals/$animalId/photos' && body is Map && body['data_base64'] is String) {
          photos.add(base64Decode(body['data_base64'] as String));
        }
      }
      _waiting[animalId] = photos;
    } catch (_) {
      // The outbox could not be read: the sync panel still lists them.
    }
  }

  Future<WriteResult> upload(String animalId, Uint8List bytes, {String contentType = 'image/jpeg', String? caption, bool? makePrimary}) async {
    final result = await _api.write(() => _api.post('/animals/$animalId/photos', body: {
          'data_base64': base64Encode(bytes),
          'content_type': contentType,
          'taken_at': DateTime.now().toUtc().toIso8601String(),
          if (caption != null && caption.trim().isNotEmpty) 'caption': caption.trim(),
          'make_primary': ?makePrimary,
        }));
    if (result.success && result.queued) {
      (_waiting[animalId] ??= []).add(bytes);
      notifyListeners();
    } else if (result.success) {
      await load(animalId);
    }
    return result;
  }

  Future<WriteResult> makePrimary(AnimalPhoto photo) async {
    final result = await _api.write(() => _api.post('/animal-photos/${photo.id}/primary', body: const {}));
    if (result.success && !result.queued) await load(photo.animalId);
    return result;
  }

  Future<WriteResult> remove(AnimalPhoto photo, {required String reason}) async {
    final result = await _api.write(() => _api.post('/animal-photos/${photo.id}/remove', body: {'reason': reason}));
    if (result.success && !result.queued) await load(photo.animalId);
    return result;
  }
}
