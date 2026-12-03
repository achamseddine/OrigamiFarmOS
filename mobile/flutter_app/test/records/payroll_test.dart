import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/features/employees/employees_screen.dart';

import '../support/snapshot_farm.dart';

/// Payroll (vision gap W10) on the Employees page, the same on the tablet and
/// the web: last month's wages previewed, a person with unpriced days left out
/// with a reason, the month posted once; posted wages paid per person, and a
/// run voided with its reason while none of it is paid.
void main() {
  Map<String, dynamic> preview({String? runId}) => {
        'month': '2026-11',
        'label': 'November 2026',
        'over': true,
        'total': {'USD': 990.0},
        'warnings': <String>[],
        'labour_by_hand': {'count': 1, 'amount': 50.0, 'currency': 'USD'},
        'posted_run_id': runId,
        'people': [
          {'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'days_present': 3, 'days_away': 1, 'hours_attended': 24,
            'pay': {'USD': 90.0}, 'problem': null, 'problem_code': null, 'unpriced_days': 0},
          {'user_id': 'user-acct-1', 'name': 'Nadine Khoury', 'days_present': 1, 'days_away': 0, 'hours_attended': 6,
            'pay': <String, double>{}, 'problem': '1 day(s) present without a pay rate', 'problem_code': 'unpriced', 'unpriced_days': 1},
        ],
      };
  Map<String, dynamic> run({bool laylaPaid = false}) => {
        'id': 'run-1',
        'month': '2026-11',
        'state': 'posted',
        'total': {'USD': 990.0},
        'excluded': [
          {'user_id': 'user-acct-1', 'name': 'Nadine Khoury', 'reason': 'Volunteer that day'}
        ],
        'lines': [
          {'id': 'line-1', 'user_id': 'user-worker-1', 'name': 'Karim Youssef', 'amount': 90.0, 'currency': 'USD', 'days_present': 3,
            'days_away': 1, 'expense_id': 'exp-1', 'paid': false},
          {'id': 'line-2', 'user_id': 'user-vet-1', 'name': 'Dr. Layla Haddad', 'amount': 900.0, 'currency': 'USD', 'days_present': 20,
            'days_away': 0, 'expense_id': 'exp-2', 'paid': laylaPaid},
        ],
      };

  Future<SnapshotFarm> open(WidgetTester tester, {String? runId, bool laylaPaid = false}) async {
    tester.view.physicalSize = const Size(1280, 3200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /payroll/preview'] = preview(runId: runId);
    farm.api.snapshot['GET /payroll/runs/run-1'] = run(laylaPaid: laylaPaid);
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

  testWidgets('unpriced days stop the run until the person is left out with a reason', (tester) async {
    final farm = await open(tester);
    expect(find.text('Payroll'), findsOneWidget);
    expect(find.text('November 2026'), findsOneWidget);
    final karim = find.byKey(const ValueKey('payroll-person-user-worker-1'));
    expect(find.descendant(of: karim, matching: find.textContaining('90.00 USD · 3 days present, 1 away')), findsOneWidget);
    expect(find.textContaining('1 days present without a pay rate'), findsOneWidget);
    expect(find.byKey(const ValueKey('payroll-by-hand')), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('payroll-post'))).onPressed, isNull);

    await tap(tester, 'payroll-leave-user-acct-1');
    await tester.enterText(find.byKey(const ValueKey('payroll-leave-reason')), 'Volunteer that day');
    await tap(tester, 'payroll-leave-save');
    expect(find.text('Nadine Khoury left out: Volunteer that day'), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('payroll-post'))).onPressed, isNotNull);

    await tap(tester, 'payroll-post');
    final sent = body(farm, '/payroll/runs');
    expect(sent['month'], matches(RegExp(r'^\d{4}-\d{2}$')));
    expect(sent['exclude'], [
      {'user_id': 'user-acct-1', 'reason': 'Volunteer that day'}
    ]);
    expect(describeWrite('/payroll/runs'), (labelKey: 'outboxPayroll', moduleCode: FarmModule.employees));
  });

  testWidgets('posted wages paid per person; a paid run is not voided', (tester) async {
    final farm = await open(tester, runId: 'run-1', laylaPaid: true);
    expect(find.text('Posted'), findsOneWidget);
    expect(find.text('Nadine Khoury left out: Volunteer that day'), findsOneWidget);
    expect(find.byKey(const ValueKey('payroll-void')), findsNothing); // Layla is paid
    await tap(tester, 'payroll-pay-user-worker-1');
    expect(farm.api.writes.any((w) => w.$1 == 'POST' && w.$2 == '/finance/expenses/exp-1/paid'), isTrue);
    expect(find.byKey(const ValueKey('payroll-pay-user-worker-1')), findsNothing);
    expect(find.text('Paid'), findsNWidgets(2));
  });

  testWidgets('a run with nothing paid is voided with its reason', (tester) async {
    final farm = await open(tester, runId: 'run-1');
    await tap(tester, 'payroll-void');
    await tap(tester, 'payroll-void-save'); // no reason: not sent
    expect(farm.api.writes.where((w) => w.$2 == '/payroll/runs/run-1/void'), isEmpty);
    await tap(tester, 'payroll-void');
    await tester.enterText(find.byKey(const ValueKey('payroll-void-reason')), "Karim's rate was wrong");
    await tap(tester, 'payroll-void-save');
    expect(body(farm, '/payroll/runs/run-1/void')['reason'], "Karim's rate was wrong");
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
