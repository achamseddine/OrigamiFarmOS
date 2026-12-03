import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/features/employees/work_time_card.dart';
import 'package:farmos/features/morning/my_work_card.dart';

import '../support/snapshot_farm.dart';

/// My work today on My Day (vision gap W11), the same on the tablet and the
/// web: the worker's own hours at work against on work, the work they look
/// after as one-tap chips (the duty as the task), their own time sent for the
/// farm's day with a client reference, offline waiting to be sent, and their
/// own entry corrected with its reason. Dairy labour per litre on the cost card.
void main() {
  Map<String, dynamic> me({List<Map<String, dynamic>> work = const [], String? attendance = 'present'}) => {
        'date': '2026-12-03',
        'people': [
          {'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'attendance': attendance, 'hours_at_work': attendance == null ? null : 8,
            'hours_on_work': work.fold<double>(0, (a, w) => a + (w['hours'] as num)), 'hours_unallocated': 8 - work.fold<double>(0, (a, w) => a + (w['hours'] as num)),
            'hours_overallocated': 0, 'work': work},
        ],
        'suggested': [
          {'target_type': 'group', 'target_id': 'grp-dairy', 'label': 'Dairy herd', 'tasks': ['milking', 'feeding']},
          {'target_type': 'crop_cycle', 'target_id': 'cc-1', 'label': 'Tomatoes · Greenhouse 1', 'tasks': ['crop_care']},
        ],
      };
  final targets = {
    'groups': [
      {'id': 'grp-dairy', 'label': 'Dairy herd'}
    ],
    'crop_cycles': [
      {'id': 'cc-1', 'label': 'Tomatoes · Greenhouse 1'}
    ],
    'work_orders': [
      {'id': 'wo-1', 'label': 'WO-0007'}
    ],
    'activities': ['dairy', 'maintenance', 'general'],
    'tasks': ['milking', 'feeding', 'cleaning', 'crop_care', 'other'],
  };

  Future<SnapshotFarm> open(WidgetTester tester, Map<String, dynamic> mine, {Widget? body}) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /me/work-time'] = mine;
    farm.api.snapshot['GET /work-time/targets'] = targets;
    await tester.pumpWidget(farm.app(Scaffold(body: SingleChildScrollView(child: body ?? const MyWorkCard()))));
    await settle(tester);
    return farm;
  }

  Map body(SnapshotFarm farm, String path) => farm.api.writes.lastWhere((w) => w.$1 == 'POST' && w.$2 == path).$3! as Map;

  Future<void> tap(WidgetTester tester, String key) async {
    final f = find.byKey(ValueKey(key));
    await tester.ensureVisible(f);
    await tester.tap(f);
    await settle(tester);
  }

  testWidgets('one tap on the herd I look after: the hours left and my duty go with it', (tester) async {
    final farm = await open(tester, me());
    expect(find.text('My work today'), findsOneWidget);
    expect(find.text('8 h at work · 0 h on work · 8 h on no work'), findsOneWidget);
    await tap(tester, 'my-work-group-grp-dairy');
    // Opened with the herd chosen, milking as the task and the 8 h left: save at once.
    await tap(tester, 'wt-hours-3');
    await tap(tester, 'wt-save');
    final sent = body(farm, '/work-time');
    expect(sent['user_id'], 'user-worker-1');
    expect(sent['work_date'], '2026-12-03'); // the farm's day from the server
    expect((sent['target_type'], sent['target_id'], sent['hours'], sent['task']), ('group', 'grp-dairy', 3.0, 'milking'));
    expect(sent['client_ref'], isNotEmpty);
    expect(find.text('3 h · Dairy herd · Milking'), findsOneWidget);
    expect(find.text('8 h at work · 3 h on work · 5 h on no work'), findsOneWidget);

    // Other work: my own work first, then the rest of the farm's.
    await tap(tester, 'my-work-other');
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('wt-save'))).onPressed, isNull);
    await tap(tester, 'wt-target-work_order-wo-1');
    await tap(tester, 'wt-save');
    final second = body(farm, '/work-time');
    expect((second['target_type'], second['hours'], second['task']), ('work_order', 5.0, null));
    expect(second['client_ref'], isNot(sent['client_ref']));
  });

  testWidgets('offline my time waits to be sent; my own entry is corrected with its reason', (tester) async {
    final farm = await open(tester, me(work: [
      {'source_type': 'work_time', 'source_id': 'wt-9', 'hours': 2, 'target_type': 'crop_cycle', 'target_id': 'cc-1',
        'target_label': 'Tomatoes · Greenhouse 1', 'task': 'crop_care'}
    ]));
    await tap(tester, 'work-time-void-wt-9');
    await tester.enterText(find.byKey(const ValueKey('wt-void-reason')), 'It was the dairy, not the greenhouse');
    await tap(tester, 'wt-void-save');
    expect(body(farm, '/work-time/wt-9/void')['reason'], 'It was the dairy, not the greenhouse');
    expect(find.text('2 h · Tomatoes · Greenhouse 1 · Crop care'), findsNothing);

    farm.api.offline = true;
    await tap(tester, 'my-work-group-grp-dairy');
    await tap(tester, 'wt-hours-2');
    await tap(tester, 'wt-save');
    expect(find.text('2 h · Dairy herd · Milking · Waiting to send'), findsOneWidget);
  });

  testWidgets('not at work and nothing to look after: no card', (tester) async {
    await open(tester, {...me(attendance: null), 'suggested': <Map>[]});
    expect(find.byKey(const ValueKey('my-work-card')), findsNothing);
  });

  testWidgets('dairy labour per litre against the period before, partial while unpriced', (tester) async {
    final farm = await SnapshotFarm.open();
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    farm.api.snapshot['GET /labour/attribution'] = {
      'with_money': true,
      'targets': [
        {'target_type': 'group', 'target_id': 'grp-dairy', 'label': 'Dairy herd', 'cost_centre': 'dairy', 'hours': 4, 'cost': 20.0,
          'unpriced_hours': 1, 'complete': false}
      ],
      'lines': [],
      'flags': [],
      'totals': {'hours_at_work': 8, 'hours_on_work': 5, 'hours_unallocated': 3, 'allocated_cost': 20.0, 'unallocated_cost': 15.0},
      'cost_centres': {'dairy': 20.0},
      'dairy_per_litre': {'cost': 20.0, 'litres': 200, 'per_litre': 0.1, 'baseline_per_litre': 0.08, 'unpriced_hours': 1, 'complete': false},
    };
    await tester.pumpWidget(farm.app(const Scaffold(body: SingleChildScrollView(child: LabourCostCard()))));
    await settle(tester);
    expect(find.text('Dairy labour: 0.100 USD per litre (200 L milked) · before: 0.080 · Partial'), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
