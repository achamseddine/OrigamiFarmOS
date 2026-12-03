import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/domain/entities/personnel.dart';
import 'package:farmos/features/employees/attendance_card.dart';
import 'package:farmos/features/morning/my_work_card.dart';

import '../support/snapshot_farm.dart';

/// Clock in and out on the worker's own tablet (vision gap W12), the same on
/// the tablet and the web: the time of the tap is sent (so an offline tap
/// keeps it), the shift runs on My Day until clocked out, a shift forgotten
/// open is said and left to the manager, who sets its time out.
void main() {
  Map<String, dynamic> me({String? attendance}) => {
        'date': '2026-12-03',
        'people': [
          {'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'attendance': attendance, 'hours_at_work': null, 'hours_on_work': 0,
            'hours_unallocated': 0, 'hours_overallocated': 0, 'work': []},
        ],
        'suggested': [],
      };
  const noClock = {'date': '2026-12-03', 'today': null, 'open': null, 'forgotten': null};

  Future<SnapshotFarm> open(WidgetTester tester,
      {Map<String, dynamic> clock = noClock, Widget body = const MyWorkCard(), Locale? locale, Map<String, dynamic> extra = const {}}) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /me/work-time'] = me();
    farm.api.snapshot['GET /me/clock'] = clock;
    farm.api.snapshot['GET /work-time/targets'] = {'groups': [], 'crop_cycles': [], 'work_orders': [], 'activities': ['general'], 'tasks': ['other']};
    farm.api.snapshot.addAll(extra);
    await tester.pumpWidget(farm.app(Scaffold(body: SingleChildScrollView(child: body)), locale: locale ?? const Locale('en')));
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

  testWidgets('clock in at the tap, the shift runs, clock out: the day worked', (tester) async {
    final farm = await open(tester);
    expect(find.byKey(const ValueKey('my-work-card')), findsOneWidget); // shown to clock in, though not yet at work
    expect(find.text('Your attendance is not recorded yet today: clock in when you start.'), findsOneWidget);
    final before = DateTime.now().toUtc();
    await tap(tester, 'my-clock-in');
    final sentIn = DateTime.parse(body(farm, '/me/clock-in')['at'] as String);
    expect(sentIn.isUtc, isTrue);
    expect(sentIn.difference(before).inSeconds.abs() < 5, isTrue); // the tablet's time at the tap
    expect(find.text('At work since ${clockTime(sentIn)} · 0 h so far'), findsOneWidget);
    expect(find.byKey(const ValueKey('my-clock-in')), findsNothing);

    await tap(tester, 'my-clock-out');
    final sentOut = DateTime.parse(body(farm, '/me/clock-out')['at'] as String);
    expect(sentOut.isBefore(sentIn), isFalse);
    expect(find.text('Worked ${clockTime(sentIn)}–${clockTime(sentOut)} · 0 h'), findsOneWidget);
    expect(find.byKey(const ValueKey('my-clock-out')), findsNothing);
  });

  testWidgets('offline the clock-in waits to be sent with its time', (tester) async {
    final farm = await open(tester);
    farm.api.offline = true;
    await tap(tester, 'my-clock-in');
    expect(body(farm, '/me/clock-in')['at'], isNotEmpty);
    expect(find.byKey(const ValueKey('my-clock-since')), findsOneWidget);
    expect(find.text('Waiting to send'), findsOneWidget);
    expect(describeWrite('/me/clock-in'), (labelKey: 'outboxClock', moduleCode: FarmModule.employees));
  });

  testWidgets('a shift forgotten open is left to the manager; today can still start', (tester) async {
    await open(tester, clock: {
      ...noClock,
      'forgotten': {'id': 'att-7', 'user_id': 'user-worker-1', 'work_date': '2026-12-01', 'status': 'present', 'check_in': '2026-12-01T04:00:00Z',
        'open': true, 'self_recorded': true},
    });
    expect(find.text('Your shift of 2026-12-01 has no time out: the farm manager sets it.'), findsOneWidget);
    expect(find.byKey(const ValueKey('my-clock-in')), findsOneWidget);
  });

  testWidgets('the manager sees a shift clocked in on the worker\'s tablet and sets its time out', (tester) async {
    final checkIn = DateTime.parse('2026-12-02T04:00:00Z');
    final farm = await open(tester, body: const AttendanceCard(), extra: {
      'GET /attendance/day': {
        'date': '2026-12-02',
        'people': [
          {'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'job_title': 'Worker', 'role': 'worker', 'working_day': true,
            'record': {'id': 'att-7', 'user_id': 'user-worker-1', 'work_date': '2026-12-02', 'status': 'present', 'hours': null,
              'check_in': '2026-12-02T04:00:00Z', 'check_out': null, 'state': 'active', 'self_recorded': true, 'open': true}},
        ],
      },
    });
    expect(find.text('In since ${clockTime(checkIn)}'), findsOneWidget);
    expect(find.text('Own tablet'), findsOneWidget);
    await tap(tester, 'attendance-close-user-worker-1');
    expect(find.text('When did Karim Youssef leave?'), findsOneWidget);
    await tester.tap(find.text('OK'));
    await settle(tester);
    // The proposed time: 8 h after the time in, on that day.
    expect(body(farm, '/attendance/att-7/clock-out')['at'], checkIn.toLocal().add(const Duration(hours: 8)).toUtc().toIso8601String());
    final out = checkIn.add(const Duration(hours: 8));
    expect(find.text('${clockTime(checkIn)}–${clockTime(out)} · 8 h'), findsOneWidget);
    expect(find.byKey(const ValueKey('attendance-close-user-worker-1')), findsNothing);
  });

  testWidgets('in Arabic', (tester) async {
    await open(tester, locale: const Locale('ar'));
    expect(find.text('بلّش الدوام'), findsOneWidget);
    await tap(tester, 'my-clock-in');
    expect(find.text('خلّص الدوام'), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
