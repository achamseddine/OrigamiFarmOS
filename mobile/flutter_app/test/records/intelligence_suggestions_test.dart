import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/api/api_client.dart';
import 'package:farmos/data/local/local_store.dart';
import 'package:farmos/features/intelligence/suggestions_inbox.dart';
import 'package:farmos/providers/intelligence_provider.dart';
import 'package:provider/provider.dart';

import '../support/snapshot_farm.dart';

/// v0.8.31, the same on the tablet and the web: suggestions from the records that a person decides
/// on. Accepting changes nothing on the farm — it records the decision and opens the usual screen;
/// a veterinary one is the vet's; offline, a decision waits in the outbox with its client_ref.
void main() {
  Map<String, dynamic> suggestion(String id, String kind, {bool vet = false, int version = 1}) => {
        'id': id, 'kind': kind, 'subject_type': vet ? 'animal' : 'farm', 'subject_id': vet ? 'cow-214' : 'farm-origami',
        'subject_label': vet ? 'Luna' : 'cow in milk',
        'issue': vet ? 'Luna: 1 anomaly(ies) and 2 observation(s) in the last 7 days. Not a diagnosis: the vet decides.'
            : 'Milk fell in 2 animals together: one investigation. Leading explanation: mix #9002 / feed lot NEW-7.',
        'proposed_action': vet ? 'The vet examines her and records what they find in a health case.' : 'Look at mix #9002 and send a sample for analysis.',
        'evidence': [
          {'statement': 'Observed 2026-12-02: lameness (moderate).', 'kind': 'observation', 'category': 'fact'},
          {'statement': 'Possible explanation (not a diagnosis): a feed change.', 'kind': 'possible_explanation', 'category': 'hypothesis'},
        ],
        'sources': [], 'assumptions': ['Associations in the records, not a proven cause.'],
        'uncertainty': {'level': 'moderate', 'reasons': []}, 'impact': vet ? {} : {'litres_per_day': 16.0},
        'responsible_role': vet ? 'vet' : 'manager', 'requires_vet': vet,
        'expected_outcome': vet ? 'A vet examination recorded in a health case.' : 'Their milk back to at least 45.6 L a day together.',
        'follow_up_days': vet ? 3 : 7,
        'workflow': vet
            ? {'route': '/health/cases/new', 'label': 'Open a health case', 'entity_type': 'animal', 'entity_id': 'cow-214'}
            : {'route': '/lab/samples/new', 'label': 'Record a lab sample of the lot', 'entity_type': 'feed_lot', 'entity_id': 'lot-new-7'},
        'status': 'open', 'version': version, 'generated_by': 'rules', 'writes': 'none',
      };

  Map<String, dynamic> listing({bool canDecide = true, bool isVet = false}) => {
        'suggestions': [suggestion('h1', 'herd_shared_cause'), suggestion('v1', 'vet_review', vet: true)],
        'can_decide': canDecide, 'is_vet': isVet,
      };

  Future<SnapshotFarm> open(WidgetTester tester, {Locale locale = const Locale('en'), Map<String, dynamic>? list}) async {
    tester.view.physicalSize = const Size(1280, 2800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /intelligence/suggestions'] = list ?? listing();
    await tester.pumpWidget(farm.app(const Scaffold(body: SingleChildScrollView(child: SuggestionsInbox())), locale: locale));
    await settle(tester);
    return farm;
  }

  testWidgets('accepting sends the decision with the version seen and a client_ref, and opens the usual screen — nothing else is written',
      (tester) async {
    final farm = await open(tester);
    farm.api.snapshot['POST /intelligence/suggestions/h1/decision'] = {
      'suggestion': {...suggestion('h1', 'herd_shared_cause', version: 2), 'status': 'accepted'},
      'replayed': false,
      'handoff': {'workflow': suggestion('h1', 'herd_shared_cause')['workflow'], 'note': 'Accepting records your decision only.'},
    };
    expect(find.text('Milk fell in 2 animals together: one investigation. Leading explanation: mix #9002 / feed lot NEW-7.'), findsOneWidget);
    expect(find.text('Suggested: Look at mix #9002 and send a sample for analysis.'), findsOneWidget);
    expect(find.text('About 16.0 L of milk a day at stake.'), findsOneWidget);
    expect(find.textContaining('Made from the farm\'s records by fixed rules. Accepting changes nothing on the farm'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('sg-accept-h1')));
    await settle(tester);
    final decisions = farm.api.writes.where((w) => w.$2.startsWith('/intelligence/')).toList();
    expect(decisions.length, 1);
    final body = decisions.single.$3! as Map;
    expect(body['action'], 'accept');
    expect(body['expected_version'], 1);
    expect('${body['client_ref']}', startsWith('sg-'));
    expect(decisions.single.$2, '/intelligence/suggestions/h1/decision');
    // No farm record written: the only write is the decision.
    expect(farm.api.writes.where((w) => !w.$2.startsWith('/intelligence/suggestions/')), isEmpty);
    expect(find.text('Accepted. Nothing on the farm was changed.'), findsOneWidget);
    expect(find.byKey(const ValueKey('sg-open-h1')), findsOneWidget);
    expect(find.text('Open: Record a lab sample of the lot'), findsOneWidget);
  });

  testWidgets('a veterinary suggestion is the vet\'s: the manager may modify it but not accept or reject it', (tester) async {
    await open(tester);
    expect(find.byKey(const ValueKey('sg-vet-v1')), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('sg-accept-v1'))).onPressed, isNull);
    expect(tester.widget<TextButton>(find.byKey(const ValueKey('sg-reject-v1'))).onPressed, isNull);
    expect(tester.widget<OutlinedButton>(find.byKey(const ValueKey('sg-modify-v1'))).onPressed, isNotNull);
    expect(find.text('Only the veterinarian accepts or rejects this one.'), findsOneWidget);
  });

  testWidgets('the vet accepts a veterinary suggestion', (tester) async {
    final farm = await open(tester, list: {'suggestions': [suggestion('v1', 'vet_review', vet: true)], 'can_decide': false, 'is_vet': true});
    await tester.tap(find.byKey(const ValueKey('sg-accept-v1')));
    await settle(tester);
    expect(farm.api.writes.any((w) => w.$2 == '/intelligence/suggestions/v1/decision'), isTrue);
  });

  testWidgets('modify: the days are checked before sending, and only what changed is sent', (tester) async {
    final farm = await open(tester);
    await tester.tap(find.byKey(const ValueKey('sg-modify-h1')));
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('sg-mod-days')), '0');
    await tester.tap(find.byKey(const ValueKey('sg-mod-save')));
    await settle(tester);
    expect(find.text('Days must be a whole number from 1 to 60.'), findsOneWidget);
    expect(farm.api.writes, isEmpty);
    await tester.enterText(find.byKey(const ValueKey('sg-mod-days')), '5');
    await tester.enterText(find.byKey(const ValueKey('sg-mod-action')), 'Sample lot NEW-7 and the water trough.');
    await tester.tap(find.byKey(const ValueKey('sg-mod-save')));
    await settle(tester);
    final body = farm.api.writes.single.$3! as Map;
    expect(body['action'], 'modify');
    expect(body['changes'], {'proposed_action': 'Sample lot NEW-7 and the water trough.', 'follow_up_days': 5});
  });

  testWidgets('a suggestion that changed since it was read is refused in the server\'s words', (tester) async {
    final farm = await open(tester);
    farm.api.refusedWrites['/intelligence/suggestions/h1/decision'] =
        ApiException(409, 'This suggestion changed since you saw it (version 2, you saw 1): read it again before deciding.');
    await tester.tap(find.byKey(const ValueKey('sg-reject-h1')));
    await settle(tester);
    await tester.tap(find.byKey(const ValueKey('sg-reject-save')));
    await settle(tester);
    expect(find.text('This suggestion changed since you saw it (version 2, you saw 1): read it again before deciding.'), findsOneWidget);
    expect(find.byKey(const ValueKey('sg-h1')), findsOneWidget); // still there, to decide again
  });

  testWidgets('offline: the decision waits in the outbox with its client_ref, and says so', (tester) async {
    final farm = await open(tester);
    farm.api.offline = true;
    farm.api.monitor.reportFailure();
    await settle(tester);
    expect(find.textContaining('A decision waits and is sent later'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('sg-accept-h1')));
    await settle(tester);
    final w = farm.api.writes.single;
    expect(w.$2, '/intelligence/suggestions/h1/decision');
    expect('${(w.$3! as Map)['client_ref']}', startsWith('sg-'));
    expect(find.text('Waiting to be sent: your decision goes when the farm server is back.'), findsOneWidget);
    expect(find.byKey(const ValueKey('sg-h1')), findsOneWidget); // not removed until the server has it
    farm.api.monitor.reportSuccess();
    await settle(tester);
  });

  testWidgets('v0.8.32: the named owner, related findings folded into one investigation, and the expected cost', (tester) async {
    final lot = {
      ...suggestion('l1', 'lot_exposure_check'),
      'subject_label': 'Lot NEW-7',
      'issue': 'Lot NEW-7 failed its aflatoxin test and 3 cows ate from it.',
      'responsible_person': {'user_id': 'u-1', 'name': 'Samir'},
      'related': [
        {'id': 'm1', 'kind': 'milk_drop', 'subject_label': 'Luna', 'issue': 'Luna gave 6 L a day less.'},
      ],
      'impact': {'litres_per_day': 6.0, 'expected_cost_usd': 120.5},
    };
    await open(tester, list: {'suggestions': [lot], 'can_decide': true, 'is_vet': false});
    expect(find.text('Looks after it (from the work responsibilities): Samir'), findsOneWidget);
    expect(find.text('1 related finding(s) in the same investigation'), findsOneWidget);
    expect(find.text('Expected cost: about 120.50 USD (a quote, not an order)'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('sg-related-l1')));
    await settle(tester);
    expect(find.textContaining('Luna gave 6 L a day less.'), findsOneWidget);
  });

  testWidgets('v0.8.32: accepting a shortage only opens the request form; the request goes to the manager, nothing is ordered',
      (tester) async {
    final buy = {
      ...suggestion('p1', 'purchase_review'),
      'subject_label': 'Fertiliser 20-20-20',
      'issue': 'Fertiliser 20-20-20 will not last its 10-day lead time.',
      'workflow': {
        'route': '/procurement/requisitions/new', 'label': 'Request this purchase', 'entity_type': 'inventory_item',
        'entity_id': 'item-fert', 'action': 'request_purchase',
        'prefill': {'inventory_item_id': 'item-fert', 'item_name': 'Fertiliser 20-20-20', 'quantity': 150.0, 'unit': 'kg',
            'preferred_supplier_id': 'sup-1', 'estimated_unit_price': 1.2},
      },
    };
    final farm = await open(tester, list: {'suggestions': [buy], 'can_decide': true, 'is_vet': false});
    farm.api.snapshot['POST /intelligence/suggestions/p1/decision'] = {
      'suggestion': {...buy, 'status': 'accepted', 'version': 2},
      'replayed': false,
      'handoff': {'workflow': buy['workflow'], 'note': 'Accepting records your decision only.'},
    };
    await tester.tap(find.byKey(const ValueKey('sg-accept-p1')));
    await settle(tester);
    // Accepting wrote the decision only.
    expect(farm.api.writes.map((w) => w.$2).toList(), ['/intelligence/suggestions/p1/decision']);
    await tester.tap(find.byKey(const ValueKey('sg-request-p1')));
    await settle(tester);
    // A quantity is required; the person may change the suggested one.
    await tester.enterText(find.byKey(const ValueKey('sg-purchase-qty')), '0');
    await tester.tap(find.byKey(const ValueKey('sg-purchase-send')));
    await settle(tester);
    expect(find.text('Enter a quantity above zero.'), findsOneWidget);
    expect(farm.api.writes.length, 1);
    await tester.enterText(find.byKey(const ValueKey('sg-purchase-qty')), '200');
    await tester.tap(find.byKey(const ValueKey('sg-purchase-send')));
    await settle(tester);
    final req = farm.api.writes.last;
    expect(req.$2, '/procurement/requisitions');
    final body = req.$3! as Map;
    expect(body['purpose_code'], 'farm_input');
    final line = (body['lines'] as List).single as Map;
    expect(line['inventory_item_id'], 'item-fert');
    expect(line['requested_quantity'], 200.0);
    expect(line['uom_code'], 'kg');
    expect(line['preferred_supplier_id'], 'sup-1');
    // Nothing else: no order, no receipt, no payment.
    expect(farm.api.writes.where((w) => w.$2.contains('purchase-orders') || w.$2.contains('receipts') || w.$2.contains('payments')),
        isEmpty);
  });

  testWidgets('v0.8.32 offline: one decision per suggestion waits; a second is not queued', (tester) async {
    final farm = await open(tester);
    farm.api.offline = true;
    farm.api.monitor.reportFailure();
    await settle(tester);
    final p = tester.element(find.byType(SuggestionsInbox)).read<IntelligenceProvider>();
    final s = p.suggestions.firstWhere((x) => x['id'] == 'h1');
    expect((await p.decide(s, 'accept'))['queued'], isTrue);
    final again = await p.decide(s, 'reject', note: 'changed my mind');
    expect(again['already_waiting'], isTrue);
    expect(farm.api.writes.where((w) => w.$2 == '/intelligence/suggestions/h1/decision').length, 1);
    farm.api.monitor.reportSuccess();
    await settle(tester);
  });

  test('v0.8.32: after a restart the outbox says which suggestions wait, and which the server refused', () {
    OutboxItem item(int id, String path, OutboxStatus status, [String? error]) => OutboxItem(
        id: id, method: 'POST', path: path, query: null, body: const {'action': 'accept'}, idempotencyKey: 'k$id', localId: null,
        label: 'decision', moduleCode: null, createdAt: DateTime.utc(2026, 12, 5), attempts: 1, lastError: error, status: status);
    final (waiting, refused) = IntelligenceProvider.decisionsIn([
      item(1, '/intelligence/suggestions/h1/decision', OutboxStatus.pending),
      item(2, '/intelligence/suggestions/v1/decision', OutboxStatus.failed, 'This suggestion changed since you saw it.'),
      item(3, '/production/milk', OutboxStatus.pending),
    ]);
    expect(waiting, {'h1'});
    expect(refused, {'v1': 'This suggestion changed since you saw it.'});
  });

  testWidgets('in Arabic', (tester) async {
    await open(tester, locale: const Locale('ar'));
    expect(find.text('اقبل'), findsWidgets);
    expect(find.text('البيطري بيقرّر'), findsOneWidget);
    expect(find.textContaining('القبول ما بيغيّر شي بالمزرعة'), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
