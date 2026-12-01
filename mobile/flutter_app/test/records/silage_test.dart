import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/domain/entities/silage.dart';
import 'package:farmos/features/feed/tabs/silage_tab.dart';

import '../support/snapshot_farm.dart';

/// The corn silage chain (master prompt Package 8) on the tablet and the
/// web: the harvest taken in for the silo, ensiling, checks, opening the
/// silo and the trace — every figure the server's, from the feed ledger.
void main() {
  Map<String, dynamic> batch({int daysToReady = 18, String status = 'fermenting', List<String> alerts = const []}) => {
        'id': 'sil-1', 'code': 'SIL-2026-001', 'silo': {'id': 'loc-b1', 'name': 'Bunker 1'}, 'ensiled_at': '2026-11-23T08:00:00Z',
        'ready_at': '2026-12-14T08:00:00Z', 'days_to_ready': status == 'fermenting' ? daysToReady : null, 'fermentation_status': status,
        'measured_dry_matter_pct': 33.0, 'output_product': 'Corn silage', 'output_product_id': 'fp-silage',
        'output_lot': {'id': 'lot-sil', 'lot_code': 'SIL-2026-001', 'status': status == 'fermenting' ? 'quarantined' : 'active', 'quantity_on_hand': 37300,
                       'unit': 'kg', 'unit_cost': 0.0205},
        'mass_balance': {'inputs': 39602, 'ensiled': 38000, 'process_loss': 1602, 'process_loss_pct': 4.05, 'fed': 500, 'adjusted': -200, 'on_hand': 37300,
                         'unit': 'kg'},
        'latest': {'ph': {'value_numeric': 3.9, 'unit': 'pH'}, 'temperature': {'value_numeric': 24, 'unit': '°C'}},
        'alerts': alerts,
      };
  final forage = {'id': 'lot-forage', 'lot_code': 'CORN-2026-001-H1', 'status': 'active', 'quantity_on_hand': 39600, 'unit': 'kg',
                  'feed_product': 'Chopped corn', 'harvest': {'crop_cycle_code': 'CORN-2026-001', 'field': 'Corn field 8 dunum'}};
  final cycle = {'id': 'cyc-corn', 'field_id': 'field-2', 'crop_id': 'crop-corn', 'planted_date': '2026-06-01T08:00:00', 'stage': 'mature',
                 'status': 'active', 'cycle_code': 'CORN-2026-001', 'production_purpose': 'feed', 'created_at': '2026-06-01T08:00:00'};

  Future<SnapshotFarm> open(WidgetTester tester, {Map<String, Object?> extra = const {}, Map<String, Object?>? access, Locale locale = const Locale('en')}) async {
    tester.view.physicalSize = const Size(1200, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    if (access != null) farm.api.snapshot['GET /me/access'] = access;
    farm.api.snapshot.addAll({
      'GET /silage/batches': [batch()],
      'GET /silage/forage-lots': [forage],
      'GET /silage/silos': [{'id': 'loc-b1', 'name': 'Bunker 1'}],
      'GET /crop-plantings': [cycle],
      'GET /crops': [{'id': 'crop-corn', 'name': 'Silage corn', 'active': true}],
      'GET /silage/batches/sil-1/trace': {
        'code': 'SIL-2026-001',
        'fields': [{'crop_cycle_code': 'CORN-2026-001', 'field': 'Corn field 8 dunum', 'crop': 'Silage corn', 'quantity': 39600, 'unit': 'kg'}],
        'fed_to': [{'subject_type': 'group', 'subject_id': 'grp-dairy-herd', 'name': 'Dairy Herd', 'quantity': 500}],
      },
      ...extra,
    });
    await tester.pumpWidget(farm.app(const Scaffold(body: SingleChildScrollView(child: SilageTab())), locale: locale));
    await settle(tester);
    return farm;
  }

  Map body(SnapshotFarm farm, String path) => farm.api.writes.lastWhere((w) => w.$1 == 'POST' && w.$2 == path).$3! as Map;

  group('the silos', () {
    testWidgets('a fermenting silo: its days left, what went in and came out, the latest checks', (tester) async {
      await open(tester);
      expect(find.text('SIL-2026-001 · Bunker 1'), findsOneWidget);
      expect(find.text('Fermenting · 18 days left'), findsOneWidget);
      expect(find.text('In 39,602 · ensiled 38,000 · loss in the silo 1,602 (4.05%) · fed 500 · counts -200 kg'), findsOneWidget);
      expect(find.textContaining('pH 3.90'), findsOneWidget);
      expect(find.text('CORN-2026-001-H1 · Chopped corn · 39,600 kg · from Corn field 8 dunum'), findsOneWidget);
    });

    testWidgets('a bad check shows as an alert', (tester) async {
      await open(tester, extra: {'GET /silage/batches': [batch(alerts: ['ph_high', 'mould'])]});
      expect(find.byKey(const ValueKey('sil-alert-sil-1-ph_high')), findsOneWidget);
      expect(find.text('Mould'), findsOneWidget);
    });

    testWidgets('the harvest for the silo: from its crop cycle, chopped, into the feed stock', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('sil-harvest')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('sil-h-cycle')));
      await settle(tester);
      await tester.tap(find.text('CORN-2026-001 · Silage corn').last);
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('sil-h-gross')), '40000');
      await tester.enterText(find.byKey(const ValueKey('sil-h-loss')), '400');
      await tester.enterText(find.byKey(const ValueKey('sil-h-moisture')), '67');
      await tester.enterText(find.byKey(const ValueKey('sil-h-chop')), '90');
      await tester.tap(find.byKey(const ValueKey('sil-h-save')));
      await settle(tester);
      final sent = body(farm, '/crop-plantings/cyc-corn/feed-harvests');
      expect(sent['gross_quantity'], 40000);
      expect(sent['loss_quantity'], 400);
      expect(sent['moisture_pct'], 67);
      expect(sent['chop_cost'], 90);
      expect(sent['feed_product_name'], 'Chopped corn');
      expect(sent['disposition'], 'ensiling');
    });

    testWidgets('ensiling: the lots chosen, the silo, never more silage than went in', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('sil-ensile')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('sil-e-lot-lot-forage')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('sil-e-silo')));
      await settle(tester);
      await tester.tap(find.text('Bunker 1').last);
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('sil-e-output')), '41000');
      await tester.tap(find.byKey(const ValueKey('sil-e-save')));
      await settle(tester);
      expect(find.text('More silage than went in.'), findsOneWidget);
      expect(farm.api.writes.where((w) => w.$2 == '/silage/batches'), isEmpty);
      await tester.enterText(find.byKey(const ValueKey('sil-e-output')), '38000');
      await tester.enterText(find.byKey(const ValueKey('sil-e-dm')), '33');
      await tester.tap(find.byKey(const ValueKey('sil-e-save')));
      await settle(tester);
      final sent = body(farm, '/silage/batches');
      expect(sent['inputs'], [
        {'feed_lot_id': 'lot-forage', 'quantity': 39600}
      ]);
      expect(sent['storage_location_id'], 'loc-b1');
      expect(sent['output_quantity'], 38000);
      expect(sent['measured_dry_matter_pct'], 33);
      expect(sent['min_fermentation_days'], 21);
      expect(sent['output_product_name'], 'Corn silage');
    });

    testWidgets('a check at the silo: a number, or words', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('sil-check-sil-1')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('sil-c-type')));
      await settle(tester);
      await tester.tap(find.text('pH').last);
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('sil-c-value')), '3.9');
      await tester.tap(find.byKey(const ValueKey('sil-c-save')));
      await settle(tester);
      final sent = body(farm, '/silage/batches/sil-1/observations');
      expect(sent['observation_type'], 'ph');
      expect(sent['value_numeric'], 3.9);
    });

    testWidgets('opening before it is ready: the manager says why', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('sil-open-sil-1')));
      await settle(tester);
      expect(find.text('Still fermenting: 18 days left'), findsOneWidget);
      await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)), 'the old silage ran out');
      await tester.tap(find.text('Save'));
      await settle(tester);
      expect(body(farm, '/silage/batches/sil-1/open')['early_reason'], 'the old silage ran out');
    });

    testWidgets('the trace: back to the field, forward to the herd', (tester) async {
      await open(tester);
      await tester.tap(find.byKey(const ValueKey('sil-trace-sil-1')));
      await settle(tester);
      expect(find.text('Corn field 8 dunum · CORN-2026-001 · Silage corn · 39,600 kg'), findsOneWidget);
      expect(find.text('Dairy Herd · 500 kg'), findsOneWidget);
    });
  });

  group('who may', () {
    testWidgets('a feeder records checks but opens only a ready silo, and never early', (tester) async {
      await open(tester, access: {
        'user_id': 'user-feeder', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.feedNutrition: {'view': true, 'create': true}},
      });
      expect(find.byKey(const ValueKey('sil-check-sil-1')), findsOneWidget);
      expect(find.byKey(const ValueKey('sil-open-sil-1')), findsNothing);
      expect(find.byKey(const ValueKey('sil-ensile')), findsOneWidget);
    });

    testWidgets('a feeder opens a silo that has fermented', (tester) async {
      await open(tester, extra: {'GET /silage/batches': [batch(daysToReady: 0)]}, access: {
        'user_id': 'user-feeder', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.feedNutrition: {'view': true, 'create': true}},
      });
      expect(find.text('Ready to open'), findsOneWidget);
      expect(find.byKey(const ValueKey('sil-open-sil-1')), findsOneWidget);
    });

    testWidgets('someone who only views sees the silos and records nothing', (tester) async {
      await open(tester, access: {
        'user_id': 'user-view', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.feedNutrition: {'view': true}},
      });
      expect(find.text('SIL-2026-001 · Bunker 1'), findsOneWidget);
      expect(find.byKey(const ValueKey('sil-ensile')), findsNothing);
      expect(find.byKey(const ValueKey('sil-harvest')), findsNothing);
      expect(find.byKey(const ValueKey('sil-check-sil-1')), findsNothing);
    });

    testWidgets('in Arabic', (tester) async {
      await open(tester, locale: const Locale('ar'));
      expect(find.text('السيلوات'), findsOneWidget);
      expect(find.text('اكبس سيلاج'), findsOneWidget);
    });
  });

  group('the records', () {
    test('a silo read from the server', () {
      final b = SilageBatch.fromJson(batch(daysToReady: 0));
      expect(b.fermenting && b.ready, isTrue);
      expect(b.outputLot!.held, isTrue);
      expect(b.balance.processLoss, 1602);
      expect(SilageBatch.fromJson(batch(status: 'open')).fermenting, isFalse);
    });

    test('its writes are named in the sync panel', () {
      expect(describeWrite('/silage/batches'), (labelKey: 'outboxSilage', moduleCode: FarmModule.feedNutrition));
      expect(describeWrite('/silage/batches/sil-1/open').labelKey, 'outboxSilage');
      expect(describeWrite('/crop-plantings/cyc-corn/feed-harvests').labelKey, 'outboxFeedHarvest');
    });
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
