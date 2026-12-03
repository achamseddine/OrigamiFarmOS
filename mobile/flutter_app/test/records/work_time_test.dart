import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/features/employees/employees_screen.dart';

import '../support/snapshot_farm.dart';

/// Labour cost attribution (vision gap W10) on the Employees page, the same on
/// the tablet and the web: a worker at work 8 h with 3 h on the dairy herd,
/// 2 h on a greenhouse crop and 1 h on a work order shows 2 h on no work; the
/// rest put on work in three taps with a client reference (so a resend is the
/// same entry); offline it waits to be sent; a wrong entry is corrected with
/// its reason; and the month's labour cost traces to the person, rate and record.
void main() {
  Map<String, dynamic> item(String source, String id, double h, String type, String target, String label, {String? task}) =>
      {'source_type': source, 'source_id': id, 'hours': h, 'target_type': type, 'target_id': target, 'target_label': label, 'task': task};

  final day = {
    'day': '2026-12-02',
    'people': [
      {
        'user_id': 'user-worker-1',
        'name': 'Karim Youssef',
        'attendance': 'present',
        'hours_at_work': 8,
        'hours_on_work': 6,
        'hours_unallocated': 2,
        'hours_overallocated': 0,
        'work': [
          item('work_time', 'wt-1', 3, 'group', 'grp-dairy', 'Dairy herd', task: 'milking'),
          item('crop_operation', 'op-1', 2, 'crop_cycle', 'cc-1', 'Tomatoes · Greenhouse 1'),
          item('maintenance_labour', 'ml-1', 1, 'work_order', 'wo-1', 'WO-0007'),
        ],
      },
      {
        'user_id': 'user-acct-1',
        'name': 'Nadine Khoury',
        'attendance': 'present',
        'hours_at_work': 4,
        'hours_on_work': 5,
        'hours_unallocated': 0,
        'hours_overallocated': 1,
        'work': [item('work_time', 'wt-2', 5, 'activity', 'general', 'general')],
      },
      {'user_id': 'user-vet-1', 'name': 'Dr. Layla Haddad', 'attendance': null, 'hours_at_work': null, 'hours_on_work': 0,
        'hours_unallocated': 0, 'hours_overallocated': 0, 'work': []},
    ],
  };
  final targets = {
    'groups': [
      {'id': 'grp-dairy', 'label': 'Dairy herd', 'species': 'cattle'}
    ],
    'crop_cycles': [
      {'id': 'cc-1', 'label': 'Tomatoes · Greenhouse 1'}
    ],
    'work_orders': [
      {'id': 'wo-1', 'label': 'WO-0007'}
    ],
    'activities': ['dairy', 'crops', 'maintenance', 'general'],
    'tasks': ['milking', 'feeding', 'cleaning', 'repair', 'other'],
  };
  final attribution = {
    'start': '2026-11-03',
    'end': '2026-12-02',
    'with_money': true,
    'targets': [
      {'target_type': 'group', 'target_id': 'grp-dairy', 'label': 'Dairy herd', 'cost_centre': 'dairy', 'hours': 3, 'people': 1,
        'unpriced_hours': 0, 'cost': 15.0, 'complete': true},
      {'target_type': 'crop_cycle', 'target_id': 'cc-1', 'label': 'Tomatoes · Greenhouse 1', 'cost_centre': 'crops', 'hours': 4,
        'people': 2, 'unpriced_hours': 2, 'cost': 10.0, 'complete': false},
    ],
    'lines': [
      {'name': 'Karim Youssef', 'day': '2026-12-02', 'hours': 3, 'target_type': 'group', 'target_id': 'grp-dairy',
        'source_type': 'work_time', 'cost': 15.0, 'basis': 'daily', 'rate': {'basis': 'daily', 'amount': 40.0, 'currency': 'USD'}},
      {'name': 'Karim Youssef', 'day': '2026-12-02', 'hours': 2, 'target_type': 'crop_cycle', 'target_id': 'cc-1',
        'source_type': 'crop_operation', 'cost': 10.0, 'basis': 'daily', 'rate': {'basis': 'daily', 'amount': 40.0, 'currency': 'USD'}},
      {'name': 'Nadine Khoury', 'day': '2026-12-01', 'hours': 2, 'target_type': 'crop_cycle', 'target_id': 'cc-1',
        'source_type': 'work_time', 'cost': null, 'basis': null, 'rate': null, 'unpriced_reason': 'no_rate'},
    ],
    'flags': [
      {'kind': 'overallocated', 'user_id': 'user-acct-1', 'day': '2026-12-02', 'message': 'Nadine Khoury: 5 h on work but 4 h at work on 2026-12-02',
        'action': 'Correct the work time or the attendance for that day.'},
    ],
    'totals': {'hours_at_work': 12, 'hours_on_work': 11, 'hours_unallocated': 2, 'unpriced_hours': 2, 'allocated_cost': 25.0,
      'unallocated_cost': 10.0},
    'cost_centres': {'dairy': 15.0, 'crops': 10.0},
  };

  Future<SnapshotFarm> open(WidgetTester tester) async {
    tester.view.physicalSize = const Size(1280, 4000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /work-time/day'] = day;
    farm.api.snapshot['GET /work-time/targets'] = targets;
    farm.api.snapshot['GET /labour/attribution'] = attribution;
    await tester.pumpWidget(farm.app(const Scaffold(body: EmployeesScreen())));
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

  Finder inRow(String userId, Finder f) => find.descendant(of: find.byKey(ValueKey('work-time-$userId')), matching: f);

  testWidgets('8 h at work, 6 h on work: the 2 h on no work put on the dairy herd in three taps', (tester) async {
    final farm = await open(tester);
    expect(find.text('Work time'), findsOneWidget);
    expect(inRow('user-worker-1', find.text('8 h at work · 6 h on work · 2 h on no work')), findsOneWidget);
    expect(inRow('user-worker-1', find.text('3 h · Dairy herd · Milking')), findsOneWidget);
    expect(inRow('user-worker-1', find.text('2 h · Tomatoes · Greenhouse 1 · crop operation')), findsOneWidget);
    expect(inRow('user-worker-1', find.text('1 h · WO-0007 · work order labour')), findsOneWidget);
    // Work recorded on a crop operation or work order is corrected there, not here.
    expect(find.byKey(const ValueKey('work-time-void-op-1')), findsNothing);
    expect(find.byKey(const ValueKey('work-time-void-wt-1')), findsOneWidget);
    // Nobody present and no work: not listed. Too many hours: flagged.
    expect(find.byKey(const ValueKey('work-time-user-vet-1')), findsNothing);
    expect(find.byKey(const ValueKey('work-time-over-user-acct-1')), findsOneWidget);

    await tap(tester, 'work-time-add-user-worker-1');
    // Nothing chosen yet: the save waits for the work (the hours default to the 2 unallocated).
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('wt-save'))).onPressed, isNull);
    await tap(tester, 'wt-target-group-grp-dairy');
    await tap(tester, 'wt-task-feeding');
    await tap(tester, 'wt-save');
    final sent = body(farm, '/work-time');
    expect(sent['user_id'], 'user-worker-1');
    expect(sent['target_type'], 'group');
    expect(sent['target_id'], 'grp-dairy');
    expect(sent['hours'], 2.0);
    expect(sent['task'], 'feeding');
    expect(sent['work_date'], matches(RegExp(r'^\d{4}-\d{2}-\d{2}$')));
    expect(sent['client_ref'], matches(RegExp(r'^[0-9a-f-]{36}$')));
    expect(inRow('user-worker-1', find.text('2 h · Dairy herd · Feeding')), findsOneWidget);
    expect(inRow('user-worker-1', find.text('8 h at work · 8 h on work')), findsOneWidget);
  });

  testWidgets('offline the time waits to be sent, each entry with its own client reference', (tester) async {
    final farm = await open(tester);
    farm.api.offline = true;
    await tap(tester, 'work-time-add-user-worker-1');
    await tap(tester, 'wt-target-activity-maintenance');
    await tap(tester, 'wt-hours-1');
    await tap(tester, 'wt-save');
    expect(inRow('user-worker-1', find.text('1 h · Maintenance · Waiting to send')), findsOneWidget);
    final first = body(farm, '/work-time')['client_ref'];
    await tap(tester, 'work-time-add-user-worker-1');
    await tap(tester, 'wt-target-work_order-wo-1');
    await tap(tester, 'wt-hours-1');
    await tap(tester, 'wt-save');
    final second = body(farm, '/work-time')['client_ref'];
    expect(first, isNot(second));
    expect(describeWrite('/work-time'), (labelKey: 'outboxWorkTime', moduleCode: FarmModule.employees));
  });

  testWidgets('a wrong entry is corrected only with its reason', (tester) async {
    final farm = await open(tester);
    await tap(tester, 'work-time-void-wt-1');
    await tap(tester, 'wt-void-save'); // no reason: nothing sent
    expect(farm.api.writes.where((w) => w.$2 == '/work-time/wt-1/void'), isEmpty);
    expect(inRow('user-worker-1', find.text('3 h · Dairy herd · Milking')), findsOneWidget);
    await tap(tester, 'work-time-void-wt-1');
    await tester.enterText(find.byKey(const ValueKey('wt-void-reason')), 'Was on the calves, not milking');
    await tap(tester, 'wt-void-save');
    expect(body(farm, '/work-time/wt-1/void')['reason'], 'Was on the calves, not milking');
    expect(inRow('user-worker-1', find.text('3 h · Dairy herd · Milking')), findsNothing);
  });

  testWidgets('labour cost by work, partial where unpriced, every cost traced to person, rate and record', (tester) async {
    await open(tester);
    final card = find.byKey(const ValueKey('labour-cost-card'));
    expect(find.descendant(of: card, matching: find.text('15.00 USD')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.text('Crops · 4 h · 2 h unpriced')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.text('Partial')), findsOneWidget);
    expect(find.text('12 h at work · 11 h on work · 2 h on no work'), findsOneWidget);
    expect(find.text('On work: 25.00 USD · not on any work: 10.00 USD'), findsOneWidget);
    expect(find.text('Dairy 15.00 USD · Crops 10.00 USD'), findsOneWidget);
    expect(find.text('Nadine Khoury: 5 h on work but 4 h at work on 2026-12-02'), findsOneWidget);

    await tap(tester, 'lc-target-crop_cycle-cc-1');
    expect(find.text('2026-12-02 · Karim Youssef · 2 h · 40.00 USD per day · = 10.00 USD (day rate over the day\'s hours) · crop operation'),
        findsOneWidget);
    expect(find.text('2026-12-01 · Nadine Khoury · 2 h · no pay rate · work time'), findsOneWidget);
  });

  testWidgets('Arabic: the work time and labour cost cards read in Arabic', (tester) async {
    tester.view.physicalSize = const Size(1280, 4000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /work-time/day'] = day;
    farm.api.snapshot['GET /work-time/targets'] = targets;
    farm.api.snapshot['GET /labour/attribution'] = attribution;
    await tester.pumpWidget(farm.app(const Scaffold(body: EmployeesScreen()), locale: const Locale('ar')));
    await settle(tester);
    expect(find.text('وقت العمل'), findsOneWidget);
    expect(find.text('كلفة الشغل حسب العمل، آخر 30 يوم'), findsOneWidget);
    expect(find.text('جزئي'), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
