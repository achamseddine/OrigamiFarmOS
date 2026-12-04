import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/features/animals/animal_digital_twin_screen.dart';
import 'package:farmos/features/animals/animal_status_screen.dart';

import '../support/snapshot_farm.dart';

/// The Digital Twin and the registry drawn over the bundled demo farm —
/// the server's own responses — as the farm's manager sees them.
void main() {
  Future<SnapshotFarm> open(WidgetTester tester, Widget home) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    await tester.pumpWidget(farm.app(home));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 200));
    }
    return farm;
  }

  Future<void> settle(WidgetTester tester) async {
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 200));
    }
  }

  testWidgets("Bella: header, figures, and the tabs a pregnant dairy cow has", (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'cow-744'));
    expect(find.text('Bella'), findsOneWidget);
    expect(find.text('CATTLE · #744 · DAIRY'), findsOneWidget, reason: 'species · tag · purpose, from the catalog');
    expect(find.text('Pregnant · day 120'), findsWidgets);
    expect(find.text('Milk · last 7 days'), findsOneWidget);
    expect(find.textContaining('Day 1', findRichText: true), findsOneWidget, reason: 'the pregnancy figure');
    for (final tab in ['Overview', 'Milk', 'Feed', 'Weight', 'Reproduction', 'Health & medicines', 'Timeline']) {
      expect(find.text(tab), findsWidgets, reason: tab);
    }
    expect(find.text('Identity & lifecycle'), findsOneWidget);
    expect(find.textContaining('Decision support only'), findsOneWidget, reason: 'the AI card says what it is not');
  });

  testWidgets("why Bella's milk fell: explanations with their evidence, what is unknown, what to check", (tester) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /animals/cow-744/milk-investigation'] = {
      'animal_id': 'cow-744', 'status': 'drop', 'change_pct': -33.3, 'recent_avg_l': 16.0, 'baseline_avg_l': 24.0,
      'note': 'Possible explanations read from the farm\'s records, ranked by how well the records support them. Not a diagnosis.',
      'explanations': [
        {'kind': 'health', 'title': 'A health event around the drop', 'evidence': ['lameness on 2026-11-29'], 'confidence': 0.6,
         'meaning': 'Illness, pain or treatment commonly lowers milk; the drop follows it.'},
      ],
      'unknowns': ['No feeding records for her or her group in these weeks: feed cannot be judged.'],
      'actions': [{'kind': 'check_health', 'text': 'Check her today: temperature, udder (strip test), feet, appetite.'}],
    };
    await tester.pumpWidget(farm.app(const AnimalDigitalTwinScreen(animalId: 'cow-744')));
    await settle(tester);
    expect(find.text('Her milk: last 3 days'), findsOneWidget);
    expect(find.text('16.0 L/day · 24.0 L before · -33.3 %'), findsOneWidget);
    expect(find.text('A health event around the drop'), findsOneWidget);
    expect(find.text('Partly supported'), findsOneWidget); // in words, not a made-up percentage (ADR-011)
    expect(find.text('60 %'), findsNothing);
    expect(find.text('• lameness on 2026-11-29'), findsOneWidget);
    expect(find.text('Cannot be judged from the records'), findsOneWidget);
    expect(find.textContaining('Not a diagnosis'), findsOneWidget);
  });

  testWidgets("Bella's evenings not recorded: said as missing records, never as a drop or as steady", (tester) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /animals/cow-744/milk-investigation'] = {
      'animal_id': 'cow-744', 'status': 'incomplete_records', 'change_pct': -50.0, 'recent_avg_l': 10.0, 'baseline_avg_l': 20.0,
      'note': 'Not a diagnosis.',
      'explanations': [
        {'kind': 'recording', 'title': 'Milkings not recorded', 'evidence': ['3 recent day(s) with fewer milkings than her usual 2'],
         'confidence': 0.85, 'meaning': 'Probably not a real drop: the missing milkings explain it.'},
      ],
      'unknowns': [],
      'actions': [{'kind': 'record', 'text': 'Complete the missing milk records for the days named.'}],
    };
    await tester.pumpWidget(farm.app(const AnimalDigitalTwinScreen(animalId: 'cow-744')));
    await settle(tester);
    expect(find.byKey(const ValueKey('mi-incomplete-cow-744')), findsOneWidget);
    expect(find.text('Steady: no drop to explain.'), findsNothing);
    expect(find.text('→ Complete the missing milk records for the days named.'), findsOneWidget);
  });

  testWidgets("Bella's milk tests: each result, and what to do when one is over its limit", (tester) async {
    tester.view.physicalSize = const Size(1280, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /lab/samples'] = [
      {'id': 's1', 'sample_type': 'milk_animal', 'sampled_at': '2026-12-01T08:00:00+00:00', 'lab_name': 'LARI Fanar', 'status': 'recorded',
       'results': [
         {'analyte_code': 'SCC', 'name': 'Somatic cell count', 'value': 450000, 'unit': 'cells/mL',
          'flag': {'priority': 'high', 'action': 'Possible mastitis: strip test (CMT) each quarter and check her udder; record what you find.'}},
         {'analyte_code': 'FAT', 'name': 'Fat', 'value': 3.6, 'unit': '%', 'flag': null},
       ]},
    ];
    await tester.pumpWidget(farm.app(const AnimalDigitalTwinScreen(animalId: 'cow-744')));
    await settle(tester);
    expect(find.text('Milk tests (lab)'), findsOneWidget);
    expect(find.text('2026-12-01 · LARI Fanar'), findsOneWidget);
    expect(find.text('Somatic cell count: 450000 cells/mL'), findsOneWidget);
    expect(find.text('Fat: 3.6 %'), findsOneWidget);
    expect(find.textContaining('strip test (CMT)'), findsOneWidget);
    expect(find.text('Add a lab result'), findsOneWidget);
  });

  testWidgets("Bella's documents: each listed with its kind and day, and a page can be photographed", (tester) async {
    tester.view.physicalSize = const Size(1280, 2800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /documents'] = [
      {'id': 'd1', 'entity_type': 'animal', 'entity_id': 'cow-744', 'doc_type': 'vet_report', 'title': 'Dr Haddad, lameness visit',
       'content_type': 'application/pdf', 'created_at': '2026-12-01T09:00:00+00:00', 'file_url': '/documents/d1/file', 'status': 'active'},
      {'id': 'd2', 'entity_type': 'animal', 'entity_id': 'cow-744', 'doc_type': 'certificate', 'title': 'Brucellosis test certificate',
       'content_type': 'image/jpeg', 'created_at': '2026-11-20T09:00:00+00:00', 'file_url': '/documents/d2/file', 'status': 'active'},
    ];
    await tester.pumpWidget(farm.app(const AnimalDigitalTwinScreen(animalId: 'cow-744')));
    await settle(tester);
    expect(find.text('Documents'), findsWidgets);
    expect(find.text('Dr Haddad, lameness visit'), findsOneWidget);
    expect(find.text('Vet report · 2026-12-01 · PDF: open it on the web app'), findsOneWidget);
    expect(find.text('Certificate · 2026-11-20'), findsOneWidget);
    expect(find.byKey(const ValueKey('doc-camera')), findsOneWidget);
  });

  testWidgets('a hen has no Milk and no Reproduction tab', (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'hen-247'));
    expect(find.text('Overview'), findsOneWidget);
    expect(find.text('Milk'), findsNothing);
    expect(find.text('Reproduction'), findsNothing);
    expect(find.text('Health Score'), findsWidgets, reason: 'an animal that is not milked shows its health score first');
  });

  testWidgets("Thunder's Weight tab lists his dated weighing", (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'horse-h07'));
    expect(find.text('Milk'), findsNothing, reason: 'a stallion is not milked');
    await tester.tap(find.text('Weight').first);
    await settle(tester);
    expect(find.text('Body weight'), findsOneWidget);
    expect(find.text('480 kg'), findsOneWidget);
    expect(find.text('Needs two weighings'), findsOneWidget);
  });

  testWidgets('the Milk tab adds up recorded milkings and says only that', (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'cow-744'));
    await tester.tap(find.text('Milk').first);
    await settle(tester);
    expect(find.text('Milk record'), findsOneWidget);
    expect(find.text('Recent milkings'), findsOneWidget);
    expect(find.textContaining('A missed recording reads as less milk'), findsOneWidget);
  });

  testWidgets('Record opens every action this animal and person have, grouped', (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'cow-744'));
    await tester.tap(find.text('Record').first);
    await settle(tester);
    expect(find.text('Record for Bella'), findsOneWidget);
    expect(find.text('Record weight'), findsWidgets);
    expect(find.text('Pregnancy check'), findsWidgets);
    expect(find.text('Breeding'), findsWidgets, reason: 'the group heading');
    expect(find.text('Record exit'), findsOneWidget);
  });

  testWidgets('an id that is not on the farm says so instead of showing another animal', (tester) async {
    await open(tester, const AnimalDigitalTwinScreen(animalId: 'no-such-animal'));
    expect(find.text("This animal is not on the farm’s list."), findsOneWidget);
  });

  testWidgets('the registry finds an animal by tag and filters by status', (tester) async {
    await open(tester, const Scaffold(body: AnimalStatusScreen()));
    expect(find.text('Animal registry'), findsOneWidget);
    expect(find.text('Bella'), findsOneWidget);
    expect(find.text('Thunder'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('registry-search')), '744');
    await settle(tester);
    expect(find.text('Bella'), findsOneWidget);
    expect(find.text('Thunder'), findsNothing);

    await tester.enterText(find.byKey(const ValueKey('registry-search')), '');
    await tester.tap(find.text('Pregnant').last);
    await settle(tester);
    expect(find.text('Bella'), findsOneWidget);
    expect(find.text('Luna'), findsNothing);
  });
}
