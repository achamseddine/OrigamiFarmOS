import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/domain/entities/notification.dart';
import 'package:farmos/features/priorities/priority_card.dart';

import '../support/snapshot_farm.dart';

/// Today's Priorities joins the findings about one animal into one card
/// (W13): her milk drop, the feed change and the health observation are
/// looked into together, with what the drop costs a day. Acting on the card
/// acts on each finding behind it; the server refuses a dismissal while one
/// of them is critical.
void main() {
  const impact = {'litres_per_day': 4.5, 'value_per_day': 2.48, 'currency': 'USD', 'price_basis': 'last milk sale, 2026-12-01'};
  const situation = {
    'id': 'animal_findings:cow-744', 'lead': 'milk_drop:cow-744', 'size': 2,
    'title': 'Milk drop — Bella (+1 related)',
    'summary': 'Her milk drop may be connected to: Health observation — Bella: off feed.',
    'related': [
      {'id': 'milk_drop:cow-744', 'title': 'Milk drop — Bella', 'priority': 'high', 'source_type': 'milk_drop', 'module_code': 'milk_production'},
      {'id': 'health_observation:obs-1', 'title': 'Health observation — Bella: off feed', 'priority': 'medium',
        'source_type': 'health_observation', 'module_code': 'animal_health'},
    ],
    'impact': impact,
  };

  Map<String, dynamic> item(String source, String sourceId, String title, String priority, {Map<String, dynamic>? sit, String entity = 'cow-744'}) => {
        'id': '$source:$sourceId', 'kind': 'alert', 'module_code': source == 'milk_drop' ? 'milk_production' : 'animal_health',
        'notification_type': source, 'title': title, 'description': null, 'priority': priority, 'status': 'pending',
        'entity_type': 'animal', 'entity_id': entity, 'source_type': source, 'source_id': sourceId,
        'metadata': {'situation': ?sit},
      };

  final feed = [
    item('milk_drop', 'cow-744', 'Milk drop — Bella', 'high', sit: situation),
    item('feed_low', 'fp-1', 'Feed running short', 'high', entity: 'fp-1'),
    item('health_observation', 'obs-1', 'Health observation — Bella: off feed', 'medium', sit: situation),
  ];

  test('the findings about one animal are one card where the first stood; the rest are untouched', () {
    final out = connectSituations([for (final j in feed) FarmPriority.fromJson(j)]);
    expect(out.map((p) => p.id), ['animal_findings:cow-744', 'feed_low:fp-1']);
    final card = out.first;
    expect(card.isSituation, isTrue);
    expect(card.title, 'Milk drop — Bella (+1 related)');
    expect(card.priority, 'high');
    expect(card.entityId, 'cow-744'); // opens her profile
    expect(card.related.map((r) => r['id']), ['milk_drop:cow-744', 'health_observation:obs-1']);
    expect(card.impact?['value_per_day'], 2.48);
  });

  Future<SnapshotFarm> show(WidgetTester tester, FarmPriority p, {Locale locale = const Locale('en')}) async {
    tester.view.physicalSize = const Size(1200, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    await tester.pumpWidget(farm.app(Scaffold(body: SingleChildScrollView(child: PriorityCard(priority: p))), locale: locale));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    return farm;
  }

  testWidgets('the card says what it costs a day and what to look at together', (tester) async {
    final card = connectSituations([for (final j in feed) FarmPriority.fromJson(j)]).first;
    final farm = await show(tester, card);
    expect(find.text('Connected findings'), findsOneWidget);
    expect(find.text('About 4.5 L a day less, about 2.48 USD a day at the last milk price'), findsOneWidget);
    expect(find.text('Look at these together:'), findsOneWidget);
    expect(find.text('Health observation — Bella: off feed'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.more_vert));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    await tester.tap(find.text('Done — handled').last);
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    final post = farm.api.writes.lastWhere((w) => w.$1 == 'POST');
    expect(post.$2, '/priorities/${Uri.encodeComponent('animal_findings:cow-744')}/actions');
    expect((post.$3! as Map)['action'], 'done');
  });

  testWidgets('without a recorded milk price only the litres are said; in Arabic', (tester) async {
    final noPrice = {...situation, 'impact': {'litres_per_day': 3.0, 'value_per_day': null, 'currency': null}};
    final card = connectSituations([FarmPriority.fromJson(item('milk_drop', 'cow-744', 'Milk drop — Bella', 'high', sit: noPrice))]).first;
    await show(tester, card, locale: const Locale('ar'));
    expect(find.text('تقريباً 3.0 ليتر أقل باليوم'), findsOneWidget);
    expect(find.text('ملاحظات مترابطة'), findsOneWidget);
  });

  testWidgets('a purchase proposal shows each supplier\'s record; the manager may pick another', (tester) async {
    final reorder = FarmPriority.fromJson({
      'id': 'feed_reorder:fp-layer-feed', 'kind': 'alert', 'module_code': 'feed_nutrition', 'notification_type': 'feed_reorder',
      'title': 'Layer feed runs short in 4 days', 'priority': 'high', 'status': 'pending', 'entity_type': 'feed_product',
      'entity_id': 'fp-layer-feed', 'source_type': 'feed_reorder', 'source_id': 'fp-layer-feed', 'metadata': {},
    });
    Map<String, dynamic> option(String id, String name, double total, Map<String, dynamic> quality) => {
          'supplier_id': id, 'supplier_name': name, 'quantity': 900, 'unit': 'kg', 'total_usd': total, 'lead_time_days': 1,
          'arrives_before_stockout': true, 'quality': quality,
        };
    final far = option('sup-far', 'Far & Cheap Co.', 360.0, {'level': 'concerns', 'lots_received': 2, 'problem_lots': [{}, {}]});
    final near = option('sup-near', 'Near Feeds', 450.0, {'level': 'no_problems_recorded', 'lots_received': 3, 'problem_lots': []});
    final farm = await show(tester, reorder);
    farm.api.snapshot['GET /procurement/proposals'] = [
      {'feed_product_id': 'fp-layer-feed', 'status': 'ready', 'options': [far, near], 'recommended': near,
        'why': 'Far & Cheap Co. is cheaper (USD 360.00), but of its 2 lot(s) in the last year: 1 over a lab limit.'},
    ];
    await tester.tap(find.byIcon(Icons.more_vert));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    await tester.tap(find.text('Order from the best supplier…').last);
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    expect(find.textContaining('Far & Cheap Co. is cheaper'), findsOneWidget);
    expect(find.text('Near Feeds · recommended'), findsOneWidget);
    expect(find.text('Problems on this farm: 2 of 2 lot(s) in the last year'), findsOneWidget);
    expect(find.text('No problem recorded in 3 lot(s) in the last year'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('quote-sup-far')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('proposal-draft')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    final post = farm.api.writes.lastWhere((w) => w.$1 == 'POST');
    expect(post.$2, '/procurement/proposals/fp-layer-feed/order');
    expect(post.$3, {'supplier_id': 'sup-far'}); // the manager's choice, not the recommendation
  });
}
