import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../domain/entities/access.dart';
import '../../providers/access_provider.dart';
import '../../providers/intelligence_provider.dart';
import 'insight_card.dart';
import 'intelligence_panel.dart';

/// Ask Origami: a question about the farm, answered from its records.
///
/// The answer from the records comes at once. When the farm server runs a
/// language model, its wording follows and replaces it only if every number
/// in it was found in the records; the facts it cites stay underneath, so
/// anyone can check. Offline nothing is asked: the answer would leave out
/// what the server knows.
class AskOrigamiScreen extends StatefulWidget {
  const AskOrigamiScreen({super.key, this.contextType, this.contextId, this.initialQuestion, this.embedded = false});

  final String? contextType;
  final String? contextId;
  final String? initialQuestion;

  /// Inside the Intelligence page rather than a page of its own.
  final bool embedded;

  @override
  State<AskOrigamiScreen> createState() => _AskOrigamiScreenState();
}

class _AskOrigamiScreenState extends State<AskOrigamiScreen> {
  final _question = TextEditingController();
  Map<String, dynamic>? _answer;
  String? _error;
  bool _busy = false;
  int _generation = 0;

  static const pollEvery = Duration(seconds: 3);
  static const pollFor = 100; // about five minutes on a farm server's CPU

  @override
  void initState() {
    super.initState();
    if (widget.initialQuestion != null) {
      _question.text = widget.initialQuestion!;
      WidgetsBinding.instance.addPostFrameCallback((_) => _send());
    }
  }

  @override
  void dispose() {
    _generation++;
    _question.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final q = _question.text.trim();
    if (q.length < 2 || _busy) return;
    final provider = context.read<IntelligenceProvider>();
    final language = Localizations.localeOf(context).languageCode == 'ar' ? 'ar' : 'en';
    final gen = ++_generation;
    setState(() {
      _busy = true;
      _error = null;
      _answer = null;
    });
    try {
      var a = await provider.ask(q, language: language, contextType: widget.contextType, contextId: widget.contextId);
      if (!mounted || gen != _generation) return;
      setState(() => _answer = a);
      for (var i = 0; i < pollFor && a['status'] == 'explaining'; i++) {
        await Future<void>.delayed(pollEvery);
        if (!mounted || gen != _generation) return;
        a = await provider.poll('${a['id']}');
        if (!mounted || gen != _generation) return;
        setState(() => _answer = a);
      }
    } on ApiException catch (e) {
      if (!mounted || gen != _generation) return;
      setState(() => _error = e.isOffline ? context.t('aiOffline') : e.message);
    } finally {
      if (mounted && gen == _generation) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<IntelligenceProvider>();
    final access = context.watch<AccessProvider>();
    final manager = access.can(FarmModule.aiIntelligence, PermissionAction.approve);
    final body = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (!provider.online) _note(context, context.t(context.read<IntelligenceProvider>().demo ? 'aiDemo' : 'aiOffline'), key: 'ai-offline'),
        Row(children: [
          Expanded(
            child: TextField(
              key: const ValueKey('ai-question'),
              controller: _question,
              enabled: provider.online,
              maxLength: 500,
              minLines: 1,
              maxLines: 3,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => _send(),
              decoration: InputDecoration(labelText: context.t('aiAsk'), hintText: context.t('aiAskHint'), counterText: ''),
            ),
          ),
          const SizedBox(width: 8),
          FilledButton(
            key: const ValueKey('ai-send'),
            onPressed: provider.online && !_busy ? _send : null,
            child: Text(context.t('aiSend')),
          ),
        ]),
        if (_answer == null && !_busy && provider.online)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(spacing: 8, runSpacing: 4, children: [
              for (final k in ['aiSuggestMilk', 'aiSuggestStock', 'aiSuggestMix'])
                ActionChip(
                  key: ValueKey('ai-suggest-$k'),
                  label: Text(context.t(k)),
                  onPressed: () {
                    _question.text = context.t(k);
                    _send();
                  },
                ),
            ]),
          ),
        if (_busy && _answer == null) const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())),
        if (_error != null) _note(context, _error!, key: 'ai-error'),
        if (_answer != null) _AnswerView(answer: _answer!, manager: manager),
        const SizedBox(height: FarmSpacing.md),
        mutedLine(context.t('aiSafety')),
      ],
    );
    if (widget.embedded) return body;
    return Scaffold(
      appBar: AppBar(title: Text(context.t('aiAsk'))),
      body: SingleChildScrollView(padding: const EdgeInsets.all(FarmSpacing.md), child: body),
    );
  }

  Widget _note(BuildContext context, String text, {required String key}) => Container(
        key: ValueKey(key),
        margin: const EdgeInsets.only(bottom: 8),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: FarmColors.gold.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(8)),
        child: Text(text, style: FarmTypography.textTheme.bodyMedium),
      );
}

class _AnswerView extends StatelessWidget {
  const _AnswerView({required this.answer, required this.manager});

  final Map<String, dynamic> answer;
  final bool manager;

  @override
  Widget build(BuildContext context) {
    final status = answer['status'];
    final evidence = [for (final i in (answer['evidence'] as List? ?? const [])) Map<String, dynamic>.from(i as Map)];
    final small = FarmTypography.textTheme.bodySmall;
    final recordsFirst = answer['primary'] == 'evidence';
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (status == 'answered' && !recordsFirst)
          SectionCard(
            title: context.t('aiAsk'),
            subtitle: context.t('aiWorded').replaceAll('{model}', '${answer['model']}'),
            child: Text('${answer['answer']}', key: const ValueKey('ai-narrative'), style: FarmTypography.textTheme.bodyLarge),
          ),
        if (status == 'explaining')
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(key: const ValueKey('ai-explaining'), children: [
              const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
              const SizedBox(width: 8),
              Text(context.t('aiExplaining'), style: small),
            ]),
          ),
        if (status == 'fallback' && manager && answer['error'] != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: mutedLine(context.t('aiNotUsed').replaceAll('{reason}', '${answer['error']}'), key: const ValueKey('ai-not-used')),
          ),
        if (status == 'answered' && !recordsFirst) const SizedBox(height: 12),
        SectionCard(
          key: const ValueKey('ai-records-card'),
          title: context.t('aiFromRecords'),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${answer['evidence_answer']}', key: const ValueKey('ai-evidence-answer'), style: small),
            const SizedBox(height: 12),
            for (final i in evidence) InsightCard(insight: i, full: true),
          ]),
        ),
        // v0.8.32: in Arabic the verified wording above comes first; the model's wording follows, marked secondary.
        if (status == 'answered' && recordsFirst) ...[
          const SizedBox(height: 12),
          SectionCard(
            key: const ValueKey('ai-narrative-secondary'),
            title: context.t('aiAsk'),
            subtitle: context.t('aiWordedSecondary').replaceAll('{model}', '${answer['model']}'),
            child: Text('${answer['answer']}', key: const ValueKey('ai-narrative'), style: FarmTypography.textTheme.bodyMedium),
          ),
        ],
      ]),
    );
  }
}
