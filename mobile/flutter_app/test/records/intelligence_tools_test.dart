import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/api/api_client.dart';
import 'package:farmos/features/intelligence/dairy_scenario_screen.dart';
import 'package:farmos/features/intelligence/insight_card.dart';
import 'package:farmos/features/production/milking_schedule_screen.dart';

import '../support/snapshot_farm.dart';

/// v0.8.31, the same on the tablet and the web: the manager's feed-cost
/// what-if (a cost comparison only, never a change), the milking schedule
/// that decides which cow-days are complete, and the verified / provisional
/// / unavailable label on each figure of the evidence.
void main() {
  const version = '2298d8a1-8789-48f2-a105-1eaf8f553e7d'; // Dairy Mix 24L, active, in the snapshot
  final result = {
    'formula': 'Dairy Mix 24L', 'version': 2, 'status': 'active', 'species': 'cattle',
    'comparison': 'cost_only', 'nutrients_checked': false, 'veterinary_approval': false, 'approved_for_use': false,
    'cost_per_kg_now': 0.3, 'cost_per_kg_scenario': 0.33, 'change_pct': 10.0, 'kg_per_litre': 0.645, 'cost_per_litre_change': 0.0194,
    'per_litre': [
      {'species': 'cattle', 'animals': 5, 'kg': 994.0, 'litres': 1540.0, 'kg_per_litre': 0.645, 'cost_per_litre_change': 0.0194},
    ],
    'quality': 'provisional',
    'quality_reasons': ['No milking schedule is set: complete days are judged from the usual milkings.'],
    'notes': ['A cost comparison only: nothing is changed.'],
    'writes': 'none',
  };

  Future<SnapshotFarm> open(WidgetTester tester, Widget page, {Locale locale = const Locale('en'), Map<String, dynamic> extra = const {}}) async {
    tester.view.physicalSize = const Size(1280, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot.addAll(extra);
    await tester.pumpWidget(farm.app(page, locale: locale));
    await settle(tester);
    return farm;
  }

  Future<void> pick(WidgetTester tester, String key, String item) async {
    await tester.tap(find.byKey(ValueKey(key)));
    await settle(tester);
    await tester.tap(find.text(item).last);
    await settle(tester);
  }

  testWidgets('the what-if: the typed price and replacement are sent, the answer says it is a cost comparison only', (tester) async {
    final farm = await open(tester, const DairyScenarioScreen(), extra: {'GET /intelligence/dairy/scenario': result});
    expect(find.byKey(const ValueKey('scn-cost-only')), findsOneWidget);
    expect(find.text('Cost comparison only'), findsOneWidget);
    await pick(tester, 'scn-formula', 'Dairy Mix 24L');
    expect(find.byKey(const ValueKey('scn-line-fp-corn-silage')), findsOneWidget);
    await pick(tester, 'scn-replace-fp-dairy-concentrate', 'Wheat straw');
    expect(find.text('For the cost only: not checked for nutrients, not approved for use.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('scn-price-fp-wheat-straw')), '0.33');
    await tester.tap(find.byKey(const ValueKey('scn-run')));
    await settle(tester);
    final read = farm.api.reads.lastWhere((r) => r.$1 == '/intelligence/dairy/scenario');
    expect(read.$2!['formula_version_id'], version);
    expect(read.$2!['price'], ['fp-wheat-straw:0.33']);
    expect(read.$2!['substitute'], ['fp-dairy-concentrate:fp-wheat-straw']);
    expect(find.byKey(const ValueKey('scn-result')), findsOneWidget);
    expect(find.text('Now: 0.300 USD per kg of mix'), findsOneWidget);
    expect(find.text('What-if: 0.330 USD per kg of mix'), findsOneWidget);
    expect(find.text('Change: +10.0 %'), findsOneWidget);
    expect(find.text('cattle: 0.645 kg of this mix per litre; +0.0194 USD per litre'), findsOneWidget);
    expect(find.text('provisional'), findsOneWidget);
    // Read-only: nothing was written, queued or proposed.
    expect(farm.api.writes, isEmpty);
  });

  testWidgets('a price that is not a number is caught before asking; the server\'s refusal is shown in its words', (tester) async {
    final farm = await open(tester, const DairyScenarioScreen());
    await pick(tester, 'scn-formula', 'Dairy Mix 24L');
    await tester.enterText(find.byKey(const ValueKey('scn-price-fp-corn-silage')), 'abc');
    await tester.tap(find.byKey(const ValueKey('scn-run')));
    await settle(tester);
    expect(find.text('Write each price as a number from 0 to 1000 USD/kg.'), findsOneWidget);
    expect(farm.api.reads.where((r) => r.$1 == '/intelligence/dairy/scenario'), isEmpty);

    farm.api.refusedReads['/intelligence/dairy/scenario'] =
        ApiException(422, 'Layer Feed is not allowed for cattle: it is for poultry only.');
    await tester.enterText(find.byKey(const ValueKey('scn-price-fp-corn-silage')), '');
    await tester.tap(find.byKey(const ValueKey('scn-run')));
    await settle(tester);
    expect(find.text('Layer Feed is not allowed for cattle: it is for poultry only.'), findsOneWidget);
    expect(find.byKey(const ValueKey('scn-result')), findsNothing);
    expect(farm.api.writes, isEmpty);
  });

  testWidgets('offline: the what-if is not asked, and says why', (tester) async {
    final farm = await open(tester, const DairyScenarioScreen());
    farm.api.monitor.reportFailure();
    await settle(tester);
    await pick(tester, 'scn-formula', 'Dairy Mix 24L');
    final run = tester.widget<FilledButton>(find.byKey(const ValueKey('scn-run')));
    expect(run.onPressed, isNull);
    expect(find.textContaining('No connection to the farm server'), findsOneWidget);
    farm.api.monitor.reportSuccess(); // back on the farm network: the what-if can be asked again
    await settle(tester);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('scn-run'))).onPressed, isNotNull);
  });

  testWidgets('the milking schedule: what is in force, and a new one sent from a date for a group', (tester) async {
    final farm = await open(tester, const MilkingScheduleScreen(), extra: {
      'GET /production/milking-schedules': {
        'sessions': ['morning', 'midday', 'evening'],
        'schedules': [
          {'id': 's1', 'group_id': null, 'group_name': null, 'sessions': ['morning', 'evening'], 'effective_from': '2026-11-01',
            'effective_to': null, 'note': null},
          {'id': 's2', 'group_id': 'grp-dairy-herd', 'group_name': 'Dairy Herd', 'sessions': ['morning', 'midday', 'evening'],
            'effective_from': '2026-11-15', 'effective_to': null, 'note': 'Fresh cows'},
        ],
      },
    });
    expect(find.text('The whole farm: Morning, Evening'), findsOneWidget);
    expect(find.text('Dairy Herd: Morning, Midday, Evening'), findsOneWidget);
    expect(find.byKey(const ValueKey('ms-end-s1')), findsNothing); // the farm's own is changed, never ended
    expect(find.byKey(const ValueKey('ms-end-s2')), findsOneWidget);
    await pick(tester, 'ms-group', 'Open cows');
    await tester.tap(find.byKey(const ValueKey('ms-session-midday')));
    await tester.tap(find.byKey(const ValueKey('ms-save')));
    await settle(tester);
    final w = farm.api.writes.lastWhere((w) => w.$2 == '/production/milking-schedules');
    final body = w.$3! as Map;
    expect(body['sessions'], ['morning', 'midday', 'evening']);
    expect(body['group_id'], 'grp-cows-open');
    expect('${body['effective_from']}', matches(RegExp(r'^\d{4}-\d{2}-\d{2}$')));
    expect(find.text('Schedule saved.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('ms-end-s2')));
    await settle(tester);
    expect(farm.api.writes.any((w) => w.$2 == '/production/milking-schedules/s2/end'), isTrue);
  });

  testWidgets('the milking schedule in Arabic', (tester) async {
    await open(tester, const MilkingScheduleScreen(), locale: const Locale('ar'), extra: {
      'GET /production/milking-schedules': {'sessions': ['morning', 'midday', 'evening'], 'schedules': []},
    });
    expect(find.text('مواعيد الحلب'), findsWidgets);
    expect(find.text('ما في مواعيد محدّدة: الروتين بينقرا من السجلات.'), findsOneWidget);
  });

  testWidgets('each figure of the evidence says whether it is verified, provisional or unavailable, and why', (tester) async {
    final insight = {
      'key': 'dairy.economics.herd', 'domain': 'dairy', 'title': 'Feed cost per litre', 'summary': 'Summary.', 'severity': 'info',
      'facts': [
        {'id': 'F1', 'statement': 'Feed cost: 240.84 USD, 0.331 USD per litre (feed fed while in milk).', 'quality': 'provisional',
          'quality_reasons': ['Milking schedule inferred from the records.'], 'records': []},
        {'id': 'F2', 'statement': 'Milk value less feed cost per litre: unavailable (no milk price: no milk sold yet).', 'quality': 'unavailable',
          'quality_reasons': ['No milk price: no milk sold yet.'], 'records': []},
        {'id': 'F3', 'statement': '728.6 L recorded.', 'records': []},
      ],
      'assumptions': [], 'uncertainty': {'level': 'moderate', 'reasons': []}, 'actions': [], 'method': 'records',
    };
    await open(tester, Scaffold(body: SingleChildScrollView(child: InsightCard(insight: insight, full: true))));
    await tester.tap(find.byKey(const ValueKey('ai-expand-dairy.economics.herd')));
    await settle(tester);
    expect(find.text('[F1] (provisional) Feed cost: 240.84 USD, 0.331 USD per litre (feed fed while in milk).'), findsOneWidget);
    expect(find.textContaining('[F2] (unavailable) Milk value less feed cost per litre: unavailable'), findsOneWidget);
    expect(find.text('[F3] 728.6 L recorded.'), findsOneWidget); // no label where the server gave none
    expect(find.text('   F1: Milking schedule inferred from the records.'), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
