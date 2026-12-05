import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/features/intelligence/ask_screen.dart';
import 'package:farmos/features/intelligence/intelligence_panel.dart';
import 'package:farmos/features/intelligence/intelligence_screen.dart';

import '../support/snapshot_farm.dart';

/// Origami Intelligence (ADR-011), the same on the tablet and the web: the
/// manager's findings with their evidence, Ask Origami with the answer from
/// the records at once and the model's checked wording after it, and the
/// panels on the milk, feed and animal pages. Offline nothing is asked and
/// what was downloaded says how old it is.
void main() {
  final now = DateTime.now().toUtc();
  Map<String, dynamic> insight(String key, String severity, String title, {List<String> actions = const []}) => {
        'key': key, 'domain': 'milk', 'title': title, 'summary': 'Summary of $title.', 'severity': severity,
        'facts': [
          {'id': 'F1', 'statement': 'Luna gave 24.0 L a day, then 16.0 L.', 'value': 16.0, 'unit': 'L', 'kind': 'measure',
            'records': [{'type': 'milk_record', 'id': 'm1'}, {'type': 'milk_record', 'id': 'm2'}]},
        ],
        'assumptions': ['Whole farm days only.'],
        'completeness': {'expected': 14, 'present': 12, 'note': '12 of 14 expected milk records are recorded.'},
        'uncertainty': {'level': 'moderate', 'reasons': ['Only 3 days since the drop.']},
        'actions': [for (final a in actions) {'text': a}],
        'method': 'last 7 days vs the 14 before',
        'subject': null,
        'generated_at': now.subtract(const Duration(minutes: 5)).toIso8601String(),
      };
  final workspace = {
    'generated_at': now.subtract(const Duration(minutes: 5)).toIso8601String(),
    'audience': 'manager',
    'insights': [
      insight('milk.cows.drops', 'act', "Luna's milk fell", actions: ['Check her udder and feet today.']),
      insight('milk.forecast', 'info', 'Next 7 days: about 180 L a day'),
    ],
    'withheld_modules': [],
    'outcomes': [
      {'id': 'o1', 'title': 'Dairy mix runs out in 3 days', 'outcome': 'resolved', 'acted_by_name': 'Ali', 'note': 'Ordered'},
    ],
    'model': {'available': true, 'model': 'qwen3.5:4b'},
  };
  Map<String, dynamic> answer(String status, {String? text, String? error}) => {
        'id': 'q-1', 'question': "Why did Luna's milk drop?", 'status': status, 'language': 'en', 'answer': text,
        'evidence_answer': "From the farm's records:\n• Luna's milk fell — Summary.", 'answer_source': text == null ? 'evidence' : 'model',
        'evidence': [insight('milk.cow.luna', 'act', "Luna's milk fell")], 'facts': [], 'model': 'qwen3.5:4b', 'error': error,
        'validation': {}, 'created_at': now.toIso8601String(),
      };

  Future<SnapshotFarm> open(WidgetTester tester, Widget body, {Locale locale = const Locale('en'), Map<String, dynamic> extra = const {}}) async {
    tester.view.physicalSize = const Size(1280, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final farm = await SnapshotFarm.open();
    farm.api.snapshot['GET /intelligence/status'] = {'provider': 'ollama', 'model': 'qwen3.5:4b', 'available': true, 'mode': 'narrative'};
    farm.api.snapshot['GET /intelligence/insights'] = workspace;
    farm.api.snapshot.addAll(extra);
    await tester.pumpWidget(farm.app(Scaffold(body: body), locale: locale));
    await settle(tester);
    return farm;
  }

  Map sent(SnapshotFarm farm) => farm.api.writes.lastWhere((w) => w.$2 == '/intelligence/ask').$3! as Map;

  testWidgets("the manager's findings: most urgent first, with the evidence behind each and what came of the last actions", (tester) async {
    await open(tester, const IntelligenceScreen());
    expect(find.text('Origami Intelligence'), findsWidgets);
    expect(find.text('Language model: qwen3.5:4b'), findsOneWidget);
    expect(find.text('Updated 5 min ago'), findsOneWidget);
    final drop = tester.getTopLeft(find.byKey(const ValueKey('ai-insight-milk.cows.drops'))).dy;
    final forecast = tester.getTopLeft(find.byKey(const ValueKey('ai-insight-milk.forecast'))).dy;
    expect(drop < forecast, isTrue);
    expect(find.text('→ Check her udder and feet today.'), findsOneWidget);
    expect(find.textContaining('Moderate uncertainty'), findsWidgets);
    expect(find.textContaining('%'), findsNothing); // no made-up confidence
    await tester.tap(find.byKey(const ValueKey('ai-expand-milk.cows.drops')));
    await settle(tester);
    expect(find.text('[F1] Luna gave 24.0 L a day, then 16.0 L.  (2 records)'), findsOneWidget);
    expect(find.text('• Only 3 days since the drop.'), findsOneWidget);
    expect(find.text('Resolved'), findsOneWidget);
  });

  testWidgets('a question: the answer from the records at once, the checked wording after it', (tester) async {
    final farm = await open(tester, const AskOrigamiScreen(), extra: {
      'POST /intelligence/ask': answer('explaining'),
      'GET /intelligence/ask/q-1': answer('answered', text: 'Luna fell from 24.0 to 16.0 L [E1].'),
    });
    await tester.enterText(find.byKey(const ValueKey('ai-question')), "Why did Luna's milk drop?");
    await tester.tap(find.byKey(const ValueKey('ai-send')));
    await settle(tester);
    final body = sent(farm);
    expect(body['question'], "Why did Luna's milk drop?");
    expect(body['language'], 'en');
    expect('${body['client_ref']}', startsWith('ask-'));
    expect(find.byKey(const ValueKey('ai-evidence-answer')), findsOneWidget);
    expect(find.text('Wording the answer…'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
    await settle(tester);
    expect(find.text('Luna fell from 24.0 to 16.0 L [E1].'), findsOneWidget);
    expect(find.text('Worded by qwen3.5:4b, checked against the records'), findsOneWidget);
    expect(find.byKey(const ValueKey('ai-evidence-answer')), findsOneWidget); // the records stay underneath
    expect(farm.api.writes.where((w) => w.$2 == '/intelligence/ask').length, 1);
  });

  testWidgets("a model's wording that failed the check: the records' answer, and the manager sees why", (tester) async {
    await open(tester, const AskOrigamiScreen(), extra: {
      'POST /intelligence/ask': answer('fallback', error: "The model's text was not used: numbers not in the evidence: 49.8"),
    });
    await tester.tap(find.byKey(const ValueKey('ai-suggest-aiSuggestMilk')));
    await settle(tester);
    expect(find.byKey(const ValueKey('ai-narrative')), findsNothing);
    expect(find.byKey(const ValueKey('ai-evidence-answer')), findsOneWidget);
    expect(find.textContaining('numbers not in the evidence: 49.8'), findsOneWidget);
  });

  testWidgets('offline: nothing is asked or queued, and what was downloaded says how old it is', (tester) async {
    final farm = await open(tester, const AskOrigamiScreen());
    farm.api.monitor.reportFailure();
    await settle(tester);
    expect(find.byKey(const ValueKey('ai-offline')), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('ai-send'))).onPressed, isNull);
    expect(farm.api.writes.where((w) => w.$2 == '/intelligence/ask'), isEmpty);
    farm.api.monitor.reportSuccess(); // back on the farm network: asking works again
    await settle(tester);
    expect(find.byKey(const ValueKey('ai-offline')), findsNothing);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('ai-send'))).onPressed, isNotNull);
  });

  testWidgets("a worker's panel: what to do, not the evidence; no Ask without the right", (tester) async {
    await open(tester, const IntelligencePanel(what: 'milk', contextType: 'milk'), extra: {
      'GET /me/access': {'user_id': 'u', 'role': 'worker', 'full_access': false,
        'modules': {'milk_production': {'view': true, 'create': true}}},
      'GET /intelligence/context/milk': {
        'generated_at': now.subtract(const Duration(hours: 3)).toIso8601String(), 'audience': 'worker',
        'insights': [
          {'key': 'milk.records.missing', 'domain': 'milk', 'title': 'Milk not recorded for 2 cows', 'summary': 'Record their milk.',
            'severity': 'watch', 'actions': [{'text': 'Record Bella and Daisy this evening.'}], 'subject': null,
            'generated_at': now.subtract(const Duration(hours: 3)).toIso8601String()},
        ],
      },
    });
    expect(find.byKey(const ValueKey('ai-panel-milk')), findsOneWidget);
    expect(find.text('Updated 3 h ago'), findsOneWidget);
    expect(find.text('→ Record Bella and Daisy this evening.'), findsOneWidget);
    expect(find.textContaining('[F1]'), findsNothing);
    expect(find.byKey(const ValueKey('ai-ask-milk')), findsNothing);
  });

  testWidgets('milk against feed on the Milk page: the cost per litre, in the manager view', (tester) async {
    await open(tester, const IntelligencePanel(what: 'dairy', contextType: 'dairy'), extra: {
      'GET /intelligence/context/dairy': {
        'generated_at': now.subtract(const Duration(minutes: 5)).toIso8601String(), 'audience': 'manager',
        'insights': [
          {...insight('dairy.economics.herd', 'watch', 'Feed cost per litre up 40 %'),
            'summary': '0.280 USD of feed per litre over the last 14 days against 0.200 USD the 14 before.'},
        ],
      },
    });
    expect(find.byKey(const ValueKey('ai-panel-dairy')), findsOneWidget);
    expect(find.text('Feed cost per litre up 40 %'), findsOneWidget);
  });

  testWidgets('v0.8.32: in Arabic the records come first and the model\'s wording follows, marked secondary', (tester) async {
    await open(tester, const AskOrigamiScreen(), locale: const Locale('ar'), extra: {
      'POST /intelligence/ask': {...answer('explaining'), 'language': 'ar'},
      'GET /intelligence/ask/q-1': {...answer('answered', text: 'نزل حليب Luna من 24.0 إلى 16.0 لتر [E1].'), 'language': 'ar', 'primary': 'evidence'},
    });
    await tester.enterText(find.byKey(const ValueKey('ai-question')), 'ليش نزل حليب Luna؟');
    await tester.tap(find.byKey(const ValueKey('ai-send')));
    await settle(tester);
    await tester.pump(const Duration(seconds: 3));
    await settle(tester);
    expect(find.byKey(const ValueKey('ai-narrative-secondary')), findsOneWidget);
    final records = tester.getTopLeft(find.byKey(const ValueKey('ai-records-card'))).dy;
    final model = tester.getTopLeft(find.byKey(const ValueKey('ai-narrative'))).dy;
    expect(records, lessThan(model));
    expect(find.textContaining('السجلات هي المرجع'), findsOneWidget);
  });

  for (final (what, ctx, key, title) in [
    ('crops', 'crops', 'crop.cycle.weak.c1', 'Tomatoes 2026-A: margin per m² below the farm\'s other cycles'),
    ('supply', 'stock', 'supply.shortage', 'Fertiliser 20-20-20 to buy soon'),
    ('finance', 'finance', 'finance.margins.2026-11', 'Margins in 2026-11: net profit not known (costs missing)'),
  ]) {
    testWidgets('v0.8.32: the $what panel shows the server\'s findings', (tester) async {
      await open(tester, IntelligencePanel(what: what, contextType: ctx), extra: {
        'GET /intelligence/context/$what': {
          'generated_at': now.subtract(const Duration(minutes: 5)).toIso8601String(), 'audience': 'manager',
          'insights': [insight(key, 'watch', title)],
        },
      });
      expect(find.byKey(ValueKey('ai-panel-$ctx')), findsOneWidget);
      expect(find.text(title), findsOneWidget);
    });
  }

  testWidgets('in Arabic', (tester) async {
    final farm = await open(tester, const IntelligenceScreen(), locale: const Locale('ar'), extra: {
      'POST /intelligence/ask': answer('evidence_only'),
    });
    expect(find.text('ذكاء Origami'), findsWidgets);
    await tester.enterText(find.byKey(const ValueKey('ai-question')), 'ليش نزل حليب Luna؟');
    await tester.tap(find.byKey(const ValueKey('ai-send')));
    await settle(tester);
    expect(sent(farm)['language'], 'ar');
    expect(find.text('من السجلات'), findsOneWidget);
  });

  testWidgets("in Arabic the server's fixed wording is shown; forecasts and hypotheses are labelled; withheld facts are said",
      (tester) async {
    final ins = insight('milk.herd.forecast', 'info', 'Next week: about 180 L a day')
      ..['i18n'] = {
        'ar': {'title': 'الأسبوع القادم: نحو 180 لتر يوميًا', 'summary': null},
      }
      ..['facts'] = [
        {'id': 'F1', 'statement': 'Forecast for the next 7 days: 18.0 L per cow per day.', 'kind': 'forecast', 'category': 'forecast', 'records': []},
        {'id': 'F2', 'statement': 'Feed change: mix #12 replaced mix #11.', 'kind': 'explanation', 'category': 'hypothesis', 'records': []},
      ]
      ..['withheld_facts'] = ['animal cow-ghost not found in this farm'];
    await open(tester, const IntelligenceScreen(), locale: const Locale('ar'), extra: {
      'GET /intelligence/insights': {...workspace, 'insights': [ins]},
    });
    expect(find.text('الأسبوع القادم: نحو 180 لتر يوميًا'), findsOneWidget);
    expect(find.text('Summary of Next week: about 180 L a day.'), findsOneWidget); // no template: the English, never a guess
    await tester.tap(find.byKey(const ValueKey('ai-expand-milk.herd.forecast')));
    await settle(tester);
    expect(find.text('[F1] (توقّع) Forecast for the next 7 days: 18.0 L per cow per day.'), findsOneWidget);
    expect(find.text('[F2] (تفسير محتمل) Feed change: mix #12 replaced mix #11.'), findsOneWidget);
    expect(find.byKey(const ValueKey('ai-withheld-milk.herd.forecast')), findsOneWidget);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 150));
  }
}
