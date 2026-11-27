import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/core/util/server_url.dart';
import 'package:farmos/core/widgets/photo_slot.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/domain/entities/animal.dart';
import 'package:farmos/features/animals/animal_photos_card.dart';
import 'package:provider/provider.dart';
import 'package:farmos/providers/animals_provider.dart';

import '../support/snapshot_farm.dart';

/// Animal photos (master prompt Package 10; ADR-009) on the tablet and the
/// web: her photos with the main one marked, taking one with the camera or
/// from the gallery, the one taken offline waiting on the device, making
/// another the main photo, removing one with a reason.
void main() {
  const bella = 'cow-744';
  // A 1×1 PNG: what the picker hands back in these tests.
  final png = base64Decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==');
  Map<String, dynamic> photo(String id, {bool primary = false}) => {
        'id': id, 'animal_id': bella, 'status': 'active', 'is_primary': primary, 'width': 1600, 'height': 1067,
        'taken_at': '2026-11-20T08:00:00Z', 'uploaded_by_name': 'Rami',
        'url': '/api/v1/animal-photos/$id/file?size=full', 'thumb_url': '/api/v1/animal-photos/$id/file?size=thumb',
      };

  Future<(SnapshotFarm, Animal)> open(WidgetTester tester, {List<Map<String, dynamic>>? photos, Map<String, Object?>? access, Locale locale = const Locale('en')}) async {
    tester.view.physicalSize = const Size(1200, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    if (access != null) farm.api.snapshot['GET /me/access'] = access;
    farm.api.snapshot['GET /animals/$bella/photos'] = photos ?? [photo('p1', primary: true), photo('p2')];
    await tester.pumpWidget(farm.app(const Scaffold(body: SizedBox()), locale: locale));
    await settle(tester);
    final animal = tester.element(find.byType(SizedBox).first).read<AnimalsProvider>().animals.firstWhere((a) => a.id == bella);
    await tester.pumpWidget(farm.app(Scaffold(body: SingleChildScrollView(child: AnimalPhotosCard(animal: animal))), locale: locale));
    await settle(tester);
    return (farm, animal);
  }

  setUp(() => AnimalPhotosCard.picker = ({required bool camera}) async => Uint8List.fromList(png));

  Map body(SnapshotFarm farm, String path) => farm.api.writes.lastWhere((w) => w.$1 == 'POST' && w.$2 == path).$3! as Map;

  group('her photos', () {
    testWidgets('the main one is marked; a photo taken is sent to the farm server', (tester) async {
      final (farm, _) = await open(tester);
      expect(find.byKey(const ValueKey('ph-p1')), findsOneWidget);
      expect(find.byKey(const ValueKey('ph-p2')), findsOneWidget);
      expect(find.text('Main'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('ph-camera')));
      await settle(tester);
      final sent = body(farm, '/animals/$bella/photos');
      expect(base64Decode(sent['data_base64'] as String), png);
      expect(sent['content_type'], 'image/jpeg');
      expect(DateTime.parse(sent['taken_at'] as String).isUtc, isTrue);
      expect(find.text('Photo saved.'), findsOneWidget);
    });

    testWidgets('taken with no network: it waits on the device, shown as waiting', (tester) async {
      final (farm, _) = await open(tester, photos: []);
      expect(find.text('No photo yet.'), findsOneWidget);
      farm.api.offline = true;
      await tester.tap(find.byKey(const ValueKey('ph-gallery')));
      await settle(tester);
      expect(find.byKey(const ValueKey('ph-waiting-0')), findsOneWidget);
      expect(find.text('Waiting'), findsOneWidget);
      expect(find.textContaining('sent when the connection is back'), findsOneWidget);
    });

    testWidgets('another made the main photo; one removed with a reason', (tester) async {
      final (farm, _) = await open(tester);
      await tester.tap(find.byKey(const ValueKey('ph-p2')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('ph-make-main')));
      await settle(tester);
      expect(farm.api.writes.where((w) => w.$2 == '/animal-photos/p2/primary'), hasLength(1));

      await tester.tap(find.byKey(const ValueKey('ph-p1')));
      await settle(tester);
      expect(find.byKey(const ValueKey('ph-make-main')), findsNothing); // already the main one
      await tester.tap(find.byKey(const ValueKey('ph-remove')));
      await settle(tester);
      await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)), 'blurred');
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(body(farm, '/animal-photos/p1/remove'), {'reason': 'blurred'});
    });

    testWidgets('a camera that is not allowed says so', (tester) async {
      AnimalPhotosCard.picker = ({required bool camera}) async => throw PlatformException(code: 'camera_access_denied');
      await open(tester);
      await tester.tap(find.byKey(const ValueKey('ph-camera')));
      await settle(tester);
      expect(find.textContaining('camera is not allowed'), findsOneWidget);
    });
  });

  group('who may', () {
    testWidgets('someone who only views sees them and takes none', (tester) async {
      await open(tester, access: {
        'user_id': 'user-view', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.animals: {'view': true}},
      });
      expect(find.byKey(const ValueKey('ph-p1')), findsOneWidget);
      expect(find.byKey(const ValueKey('ph-camera')), findsNothing);
      expect(find.byKey(const ValueKey('ph-gallery')), findsNothing);
    });

    testWidgets('in Arabic', (tester) async {
      await open(tester, locale: const Locale('ar'));
      expect(find.text('الصور'), findsOneWidget);
      expect(find.text('صوّر'), findsOneWidget);
    });
  });

  group('the links', () {
    test('a photo address is a path on the server the app uses', () {
      expect(resolveServerPath('https://farm.example/api/v1', '/api/v1/animal-photos/p1/file?size=thumb'),
          'https://farm.example/api/v1/animal-photos/p1/file?size=thumb');
      expect(resolveServerPath('http://10.0.0.5:8000/api/v1', 'assets/demo/bella.jpg'), 'assets/demo/bella.jpg');
    });

    testWidgets('the photo slot shows a server photo from that server, with the sign-in', (tester) async {
      PhotoSlot.serverUrl = (p) => resolveServerPath('http://farm.local:8000/api/v1', p);
      PhotoSlot.serverHeaders = () => {'Authorization': 'Bearer t0ken'};
      addTearDown(() {
        PhotoSlot.serverUrl = null;
        PhotoSlot.serverHeaders = null;
      });
      await tester.pumpWidget(const MaterialApp(home: SizedBox(width: 80, height: 80, child: PhotoSlot(filePath: '/api/v1/animal-photos/p1/file?size=thumb'))));
      final image = (tester.widget<Image>(find.byType(Image)).image as NetworkImage);
      expect(image.url, 'http://farm.local:8000/api/v1/animal-photos/p1/file?size=thumb');
      expect(image.headers, {'Authorization': 'Bearer t0ken'});
      // The demo farm's bundled pictures are not the server's: no sign-in sent with them.
      await tester.pumpWidget(const MaterialApp(home: SizedBox(width: 80, height: 80, child: PhotoSlot(filePath: 'https://example.org/cow.jpg'))));
      expect((tester.widget<Image>(find.byType(Image)).image as NetworkImage).headers, isNull);
    });

    test('its writes are named in the sync panel', () {
      expect(describeWrite('/animals/$bella/photos'), (labelKey: 'outboxAnimalPhoto', moduleCode: FarmModule.animals));
      expect(describeWrite('/animal-photos/p1/remove').labelKey, 'outboxAnimalPhoto');
      expect(describeWrite('/animals/$bella').labelKey, 'outboxAnimal');
    });
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
