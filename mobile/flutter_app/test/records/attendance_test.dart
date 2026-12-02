import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/features/employees/employees_screen.dart';

import '../support/snapshot_farm.dart';

/// Personnel (vision gap W9) on the Employees page, the same on the tablet
/// and the web: today's attendance in one tap per person, a wrong day
/// corrected with its reason, the month's labour against the work booked,
/// and pay rates from a date.
void main() {
  Map<String, dynamic> row(String id, String name, {Map<String, dynamic>? record, bool? workingDay = true}) =>
      {'user_id': id, 'name': name, 'job_title': 'Worker', 'role': 'worker', 'working_day': workingDay, 'record': record};

  final day = {
    'date': '2026-12-02',
    'people': [
      row('user-worker-1', 'Karim Youssef'),
      row('user-vet-1', 'Dr. Layla Haddad',
          record: {'id': 'att-1', 'user_id': 'user-vet-1', 'work_date': '2026-12-02', 'status': 'present', 'hours': 8, 'state': 'active'}),
    ],
  };
  final labour = {
    'start': '2026-11-03',
    'end': '2026-12-02',
    'with_money': true,
    'total_cost': {'USD': 100.0},
    'people': [
      {'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'days_present': 3, 'days_absent': 1, 'days_leave': 0, 'days_sick': 0,
        'days_without_hours': 1, 'hours_attended': 14, 'hours_booked': 4, 'hours_unbooked': null, 'cost': {'USD': 100.0}, 'unpriced_days': 0},
    ],
  };

  Future<SnapshotFarm> open(WidgetTester tester) async {
    tester.view.physicalSize = const Size(1280, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /attendance/day'] = day;
    farm.api.snapshot['GET /labour/summary'] = labour;
    await tester.pumpWidget(farm.app(const Scaffold(body: EmployeesScreen())));
    await settle(tester);
    return farm;
  }

  Map body(SnapshotFarm farm, String path) => farm.api.writes.lastWhere((w) => w.$1 == 'POST' && w.$2 == path).$3! as Map;

  testWidgets('present with the hours worked, sent for the day shown', (tester) async {
    final farm = await open(tester);
    expect(find.text('Attendance'), findsOneWidget);
    expect(find.text('Present · 8 h'), findsOneWidget); // Layla, already recorded
    await tester.tap(find.byKey(const ValueKey('attendance-present-user-worker-1')));
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('attendance-hours')), '7.5');
    await tester.tap(find.byKey(const ValueKey('attendance-hours-save')));
    await settle(tester);
    final sent = body(farm, '/attendance');
    expect(sent['user_id'], 'user-worker-1');
    expect(sent['status'], 'present');
    expect(sent['hours'], 7.5);
    expect(sent['work_date'], matches(RegExp(r'^\d{4}-\d{2}-\d{2}$')));
    expect(find.text('Present · 7.5 h'), findsOneWidget);
  });

  testWidgets('sick in one tap; offline it waits to be sent', (tester) async {
    final farm = await open(tester);
    farm.api.offline = true;
    await tester.tap(find.byKey(const ValueKey('attendance-sick-user-worker-1')));
    await settle(tester);
    expect(body(farm, '/attendance')['status'], 'sick');
    expect(find.text('Sick'), findsOneWidget);
    expect(find.text('Waiting to send'), findsOneWidget);
    // In the sync panel it reads as attendance, under Employees.
    expect(describeWrite('/attendance'), (labelKey: 'outboxAttendance', moduleCode: FarmModule.employees));
    expect(describeWrite('/attendance/att-1/void').labelKey, 'outboxAttendance');
  });

  testWidgets('a wrong day is corrected with its reason, then recorded again', (tester) async {
    final farm = await open(tester);
    await tester.tap(find.byKey(const ValueKey('attendance-void-user-vet-1')));
    await settle(tester);
    // No reason: not sent.
    await tester.tap(find.byKey(const ValueKey('attendance-void-save')));
    await settle(tester);
    expect(farm.api.writes.where((w) => w.$2 == '/attendance/att-1/void'), isEmpty);
    await tester.tap(find.byKey(const ValueKey('attendance-void-user-vet-1')));
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('attendance-void-reason')), 'She left at noon');
    await tester.tap(find.byKey(const ValueKey('attendance-void-save')));
    await settle(tester);
    expect(body(farm, '/attendance/att-1/void')['reason'], 'She left at noon');
    expect(find.byKey(const ValueKey('attendance-present-user-vet-1')), findsOneWidget);
  });

  testWidgets("the month's labour: hours against work booked, and its cost", (tester) async {
    await open(tester);
    final card = find.byKey(const ValueKey('labour-user-worker-1'));
    expect(card, findsOneWidget);
    expect(find.descendant(of: card, matching: find.textContaining('3 days present, 1 away')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.textContaining('14 h worked, 4 h booked on work')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.textContaining('1 days without hours')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.textContaining('100.00 USD')), findsOneWidget);
    expect(find.text('Labour cost: 100.00 USD'), findsOneWidget);
  });

  testWidgets('a pay rate from a date', (tester) async {
    final farm = await open(tester);
    final pay = find.byKey(const ValueKey('pay-user-worker-1'));
    await tester.ensureVisible(pay);
    await tester.tap(pay);
    await settle(tester);
    expect(find.text('No pay rate yet.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('pay-basis-hourly')));
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('pay-amount')), '5');
    await tester.tap(find.byKey(const ValueKey('pay-save')));
    await settle(tester);
    final sent = body(farm, '/employees/user-worker-1/pay-rates');
    expect(sent['basis'], 'hourly');
    expect(sent['amount'], 5);
    expect(sent['currency'], 'USD');
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
