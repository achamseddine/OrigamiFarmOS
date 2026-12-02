import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:farmos/app/nav_config.dart';
import 'package:farmos/core/i18n/strings.dart';
import 'package:farmos/data/local/outbox_labels.dart';
import 'package:farmos/domain/entities/access.dart';
import 'package:farmos/domain/entities/equipment.dart';
import 'package:farmos/features/equipment/equipment_screen.dart';
import 'package:farmos/providers/access_provider.dart';

import '../support/snapshot_farm.dart';

/// Equipment preventive maintenance (master prompt Package 9) on the tablet
/// and the web: what is due by date or meter, a work order from the plan,
/// the parts out of the stock and the labour, completing it, the history.
void main() {
  final tractor = {'id': 'a-tractor', 'name': 'Tractor MF 375', 'asset_type': 'tractor', 'status': 'active', 'manufacturer': 'Massey Ferguson'};
  Map<String, dynamic> due({String status = 'due', String? openWo}) => {
        'plan_id': 'plan-oil', 'asset_id': 'a-tractor', 'asset': 'Tractor MF 375', 'title': 'Oil and filter change', 'plan_type': 'combined',
        'status': status, 'next_due_date': '2027-05-20T08:00:00Z', 'days_left': 175, 'next_due_meter': 1450, 'meter_reading': 1455,
        'meter_over': 5, 'meter_unit': 'h', 'open_work_order_id': openWo,
      };
  final workOrder = {
    'id': 'wo-1', 'work_order_no': 'WO-000001', 'asset_id': 'a-tractor', 'asset': 'Tractor MF 375', 'maintenance_plan_id': 'plan-oil',
    'work_type': 'preventive', 'priority': 'high', 'status': 'in_progress', 'problem_description': 'Oil and filter change', 'took_out_of_service': true,
    'parts': [{'id': 'part-oil', 'name': 'Engine oil 15W-40', 'quantity': 15, 'unit': 'L', 'cost': 90, 'status': 'used'}],
    'labour': [{'name': 'Abu Fadi garage', 'hours': 1, 'cost_amount': 30, 'expense_id': 'exp-1'}],
    'costs': {'parts': 90, 'labour': 30, 'total': 120, 'unpriced': []},
  };
  final history = {
    'asset': tractor,
    'meters': [{'id': 'm-hours', 'meter_type': 'engine_hours', 'unit': 'h', 'latest': 1455}],
    'plans': [due()],
    'work_orders': [{...workOrder, 'status': 'completed', 'downtime_minutes': 180}],
    'totals': {'work_orders': 1, 'cost': 165.0, 'downtime_minutes': 180},
  };

  Future<SnapshotFarm> open(WidgetTester tester, {Map<String, Object?> extra = const {}, Map<String, Object?>? access, Locale locale = const Locale('en')}) async {
    tester.view.physicalSize = const Size(1200, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    if (access != null) farm.api.snapshot['GET /me/access'] = access;
    farm.api.snapshot.addAll({
      'GET /assets': [tractor],
      'GET /maintenance/due': [due()],
      'GET /maintenance/work-orders': [workOrder],
      'GET /maintenance/parts': [
        {'id': 'oil', 'name': 'Engine oil 15W-40', 'unit': 'L', 'current_qty': 40},
        {'id': 'filter', 'name': 'Oil filter MF', 'unit': 'piece', 'current_qty': 3},
      ],
      'GET /assets/a-tractor/maintenance': history,
      ...extra,
    });
    await tester.pumpWidget(farm.app(const Scaffold(body: EquipmentScreen()), locale: locale));
    await settle(tester);
    return farm;
  }

  Map body(SnapshotFarm farm, String path) => farm.api.writes.lastWhere((w) => w.$1 == 'POST' && w.$2 == path).$3! as Map;

  group('the equipment page', () {
    testWidgets('what is due, the work orders and the machines', (tester) async {
      await open(tester);
      expect(find.text('Oil and filter change · Tractor MF 375'), findsOneWidget);
      expect(find.text('5 h over · in 175 days'), findsOneWidget);
      expect(find.text('WO-000001 · Tractor MF 375 · Preventive'), findsOneWidget);
      expect(find.text('Out of service until this is done.'), findsOneWidget);
      expect(find.text('Parts \$90.00 · labour \$30.00 · total \$120.00'), findsOneWidget);
      expect(find.text('Tractor MF 375 · Tractor'), findsOneWidget);
      expect(find.text('1 need work'), findsOneWidget);
    });

    testWidgets('a work order from the plan that is due, taken out of service', (tester) async {
      final farm = await open(tester, extra: {'GET /maintenance/work-orders': []});
      await tester.tap(find.byKey(const ValueKey('eq-plan-open-plan-oil')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-wo-out')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-wo-save')));
      await settle(tester);
      final sent = body(farm, '/maintenance/work-orders');
      expect(sent['asset_id'], 'a-tractor');
      expect(sent['maintenance_plan_id'], 'plan-oil');
      expect(sent['work_type'], 'preventive');
      expect(sent['take_out_of_service'], true);
    });

    testWidgets('a part out of the stock, then completed with downtime and the meter', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-wo-part-wo-1')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-part-item')));
      await settle(tester);
      await tester.tap(find.text('Oil filter MF').last);
      await settle(tester);
      expect(find.text('3 piece in stock'), findsOneWidget);
      await tester.enterText(find.byKey(const ValueKey('eq-part-qty')), '1');
      await tester.tap(find.byKey(const ValueKey('eq-part-save')));
      await settle(tester);
      expect(body(farm, '/maintenance/work-orders/wo-1/parts'), {'inventory_item_id': 'filter', 'quantity': 1});

      await tester.tap(find.byKey(const ValueKey('eq-wo-complete-wo-1')));
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-complete-resolution')), 'Oil and filter changed');
      await tester.enterText(find.byKey(const ValueKey('eq-complete-downtime')), '180');
      await tester.enterText(find.byKey(const ValueKey('eq-complete-meter')), '1458');
      await tester.tap(find.byKey(const ValueKey('eq-complete-save')));
      await settle(tester);
      final sent = body(farm, '/maintenance/work-orders/wo-1/complete');
      expect(sent['resolution_notes'], 'Oil and filter changed');
      expect(sent['downtime_minutes'], 180);
      expect(sent['meter_reading'], 1458);
    });

    testWidgets('an outside mechanic\'s labour, priced', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-wo-labour-wo-1')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-labour-outside')));
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-labour-who')), 'Abu Fadi garage');
      await tester.enterText(find.byKey(const ValueKey('eq-labour-hours')), '1');
      await tester.enterText(find.byKey(const ValueKey('eq-labour-cost')), '30');
      await tester.tap(find.byKey(const ValueKey('eq-labour-save')));
      await settle(tester);
      // Owed unless said paid: it goes to Expenses as owed to the garage.
      expect(body(farm, '/maintenance/work-orders/wo-1/labour'), {'external_provider': 'Abu Fadi garage', 'hours': 1, 'cost_amount': 30, 'payment': 'pending'});
      expect(find.text('Abu Fadi garage · 1 h · \$30.00 · in Expenses'), findsOneWidget);
    });

    testWidgets('an outside mechanic paid on the spot', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-wo-labour-wo-1')));
      await settle(tester);
      expect(find.byKey(const ValueKey('eq-labour-paid')), findsNothing); // the farm's own people are not an expense
      await tester.tap(find.byKey(const ValueKey('eq-labour-outside')));
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-labour-who')), 'Solar Tech');
      await tester.enterText(find.byKey(const ValueKey('eq-labour-cost')), '45');
      await tester.tap(find.byKey(const ValueKey('eq-labour-paid')));
      await settle(tester);
      expect(find.text('Recorded in Expenses as paid.'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('eq-labour-save')));
      await settle(tester);
      expect(body(farm, '/maintenance/work-orders/wo-1/labour'), {'external_provider': 'Solar Tech', 'cost_amount': 45, 'payment': 'paid'});
    });

    testWidgets('a part recorded by mistake goes back to stock, with the reason', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-part-return-part-oil')));
      await settle(tester);
      expect(find.text('Return Engine oil 15W-40 to stock'), findsOneWidget);
      await tester.enterText(find.byType(TextField).last, 'Recorded twice');
      await tester.tap(find.text('Save').last);
      await settle(tester);
      expect(body(farm, '/maintenance/work-orders/wo-1/parts/part-oil/return'), {'reason': 'Recorded twice'});
    });

    testWidgets('a returned part shows as returned and cannot be returned again', (tester) async {
      await open(tester, extra: {
        'GET /maintenance/work-orders': [
          {...workOrder, 'parts': [{'id': 'part-oil', 'name': 'Engine oil 15W-40', 'quantity': 15, 'unit': 'L', 'cost': 90, 'status': 'returned'}]},
        ],
      });
      expect(find.text('Engine oil 15W-40 × 15 L · returned to stock'), findsOneWidget);
      expect(find.byKey(const ValueKey('eq-part-return-part-oil')), findsNothing);
    });

    testWidgets('the manager gives the work to someone: it becomes their task', (tester) async {
      final farm = await open(tester, extra: {
        'GET /users': [
          {'id': 'user-rami', 'farm_id': 'farm-origami', 'name': 'Rami', 'role': 'manager', 'language': 'en', 'active': true},
          {'id': 'user-karim', 'farm_id': 'farm-origami', 'name': 'Karim', 'role': 'worker', 'language': 'ar', 'active': true},
          {'id': 'user-left', 'farm_id': 'farm-origami', 'name': 'Left the farm', 'role': 'worker', 'language': 'ar', 'active': false},
        ],
      });
      await tester.tap(find.byKey(const ValueKey('eq-wo-assign-wo-1')));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-assign-save')));
      await settle(tester);
      expect(find.text('Choose who does it.'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('eq-assign-person')));
      await settle(tester);
      expect(find.text('Left the farm'), findsNothing);
      await tester.tap(find.text('Karim').last);
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-assign-save')));
      await settle(tester);
      expect(body(farm, '/maintenance/work-orders/wo-1/assign'), {'user_id': 'user-karim'});
    });

    testWidgets('who the work was given to shows on it', (tester) async {
      await open(tester, extra: {'GET /maintenance/work-orders': [{...workOrder, 'assigned_to': 'user-karim', 'assigned_to_name': 'Karim'}]});
      expect(find.text('Assigned to Karim'), findsOneWidget);
    });

    testWidgets('the crusher, the sprinklers, the solar inverter and the greenhouse are equipment too', (tester) async {
      await open(tester);
      await tester.tap(find.text('Add equipment'));
      await settle(tester);
      await tester.tap(find.byKey(const ValueKey('eq-asset-type')));
      await settle(tester);
      for (final label in ['Feed crusher', 'Sprinkler / irrigation', 'Solar inverter', 'Greenhouse equipment']) {
        expect(find.text(label), findsWidgets);
      }
      for (final t in kAssetTypes) {
        expect(FarmStrings.arabic('eqType_$t'), isNot('eqType_$t'), reason: t);
      }
      expect(FarmStrings.arabic('eqType_solar_inverter'), 'إنفرتر طاقة شمسية');
    });

    testWidgets('the history: services, cost, downtime; and a meter read from it', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-asset-history-a-tractor')));
      await settle(tester);
      expect(find.text('1 services done · \$165.00 · 3.0 h down'), findsOneWidget);
      expect(find.text('Engine hours: 1,455 h'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('eq-read-m-hours')));
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-reading-value')), '1460');
      await tester.tap(find.byKey(const ValueKey('eq-reading-save')));
      await settle(tester);
      final sent = body(farm, '/meters/m-hours/readings');
      expect(sent['reading_value'], 1460);
      expect(DateTime.parse(sent['measured_at'] as String).isUtc, isTrue);
    });

    testWidgets('the manager sets a plan: every 250 hours or 180 days', (tester) async {
      final farm = await open(tester);
      await tester.tap(find.byKey(const ValueKey('eq-asset-plan-a-tractor')));
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-plan-title')), 'Oil and filter change');
      await tester.enterText(find.byKey(const ValueKey('eq-plan-days')), '180');
      await tester.tap(find.byKey(const ValueKey('eq-plan-meter')));
      await settle(tester);
      await tester.tap(find.text('Engine hours (h)').last);
      await settle(tester);
      await tester.enterText(find.byKey(const ValueKey('eq-plan-meter-qty')), '250');
      await tester.tap(find.byKey(const ValueKey('eq-plan-save')));
      await settle(tester);
      final sent = body(farm, '/maintenance/plans');
      expect(sent['plan_type'], 'combined');
      expect(sent['interval_days'], 180);
      expect(sent['meter_id'], 'm-hours');
      expect(sent['interval_meter_quantity'], 250);
    });
  });

  group('who may', () {
    testWidgets('a worker with stock rights does the work but sets no plan', (tester) async {
      await open(tester, access: {
        'user_id': 'user-mech', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.inventory: {'view': true, 'create': true}},
      });
      expect(find.byKey(const ValueKey('eq-wo-part-wo-1')), findsOneWidget);
      expect(find.byKey(const ValueKey('eq-asset-meter-a-tractor')), findsOneWidget);
      expect(find.byKey(const ValueKey('eq-asset-plan-a-tractor')), findsNothing);
      // He returns a part he recorded by mistake, but gives the work to no one.
      expect(find.byKey(const ValueKey('eq-part-return-part-oil')), findsOneWidget);
      expect(find.byKey(const ValueKey('eq-wo-assign-wo-1')), findsNothing);
    });

    testWidgets('someone who only views records nothing', (tester) async {
      await open(tester, access: {
        'user_id': 'user-view', 'role': 'worker', 'full_access': false,
        'modules': {FarmModule.inventory: {'view': true}},
      });
      expect(find.text('Oil and filter change · Tractor MF 375'), findsOneWidget);
      expect(find.byKey(const ValueKey('eq-wo-part-wo-1')), findsNothing);
      expect(find.byKey(const ValueKey('eq-plan-open-plan-oil')), findsNothing);
      expect(find.text('Add equipment'), findsNothing);
    });

    testWidgets('in Arabic', (tester) async {
      await open(tester, locale: const Locale('ar'));
      expect(find.text('المعدّات'), findsWidgets);
      expect(find.text('أوامر الشغل'), findsOneWidget);
    });
  });

  group('the records', () {
    test('a plan and a work order read from the server', () {
      final p = PlanStatus.fromJson(due());
      expect(p.needsWork && p.meterOver == 5, isTrue);
      expect(PlanStatus.fromJson(due(status: 'soon')).needsWork, isFalse);
      final w = WorkOrder.fromJson(workOrder);
      expect(w.isOpen && w.costs.total == 120 && w.parts.single.quantity == 15, isTrue);
    });

    testWidgets('the equipment tab is there for whoever holds the stock or the feed, not for others', (tester) async {
      final farm = await open(tester);
      final access = tester.element(find.byType(EquipmentScreen)).read<AccessProvider>();
      farm.api.snapshot['GET /me/access'] = {'user_id': 'u', 'role': 'worker', 'full_access': false,
                                             'modules': {FarmModule.inventory: {'view': true}}};
      await access.load();
      expect(buildNavForAccess(access).entries.map((e) => e.labelKey), contains('navEquipment'));
      farm.api.snapshot['GET /me/access'] = {'user_id': 'u', 'role': 'worker', 'full_access': false,
                                             'modules': {FarmModule.milkProduction: {'view': true, 'create': true}}};
      await access.load();
      expect(buildNavForAccess(access).entries.map((e) => e.labelKey), isNot(contains('navEquipment')));
    });

    test('its writes are named in the sync panel', () {
      expect(describeWrite('/maintenance/work-orders/wo-1/parts').labelKey, 'outboxMaintenance');
      expect(describeWrite('/meters/m-hours/readings').labelKey, 'outboxMeterReading');
      expect(describeWrite('/assets'), (labelKey: 'outboxAsset', moduleCode: FarmModule.inventory));
    });
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
