import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../core/widgets/ux_blocks.dart';
import '../../domain/entities/feeding.dart';
import '../../providers/feeding_provider.dart';
import '../../providers/intelligence_provider.dart';

FarmStatusLevel qualityLevel(String? q) => switch (q) {
      'verified' => FarmStatusLevel.good,
      'provisional' => FarmStatusLevel.watch,
      'unavailable' => FarmStatusLevel.alert,
      _ => FarmStatusLevel.neutral,
    };

/// What a feed formula would cost at a price or a replacement feed the
/// manager types in (v0.8.31), and what that means per litre for the animals
/// in milk that ate it.
///
/// A cost comparison only. The server works it out in a session that cannot
/// write: the formula, its versions, prices, stock, orders and feeding
/// programs stay as they are. A replacement is checked against the farm's
/// feed-usage rules (a feed not allowed for the species is refused), but not
/// for nutrients, and it is not approved for use: changing a formula stays
/// the formula workflow, decided by the people allowed to.
class DairyScenarioScreen extends StatefulWidget {
  const DairyScenarioScreen({super.key});

  @override
  State<DairyScenarioScreen> createState() => _DairyScenarioScreenState();
}

class _DairyScenarioScreenState extends State<DairyScenarioScreen> {
  String? _formulaId;
  String? _versionId;
  final Map<String, String> _replace = {}; // component feed → the feed it is replaced by
  final Map<String, TextEditingController> _prices = {};
  Map<String, dynamic>? _result;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final feeding = context.read<FeedingProvider>();
      if (mounted && feeding.formulas.isEmpty) feeding.load();
    });
  }

  @override
  void dispose() {
    for (final c in _prices.values) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _price(String productId) => _prices.putIfAbsent(productId, TextEditingController.new);

  List<FeedFormula> _formulas(FeedingProvider f) => [for (final x in f.formulas) if (x.versions.isNotEmpty) x];

  FormulaVersion? _version(FeedingProvider f) {
    for (final x in f.formulas) {
      for (final v in x.versions) {
        if (v.id == _versionId) return v;
      }
    }
    return null;
  }

  void _pickFormula(FeedFormula x) {
    setState(() {
      _formulaId = x.id;
      _versionId = (x.active ?? x.versions.last).id;
      _replace.clear();
      _result = null;
      _error = null;
    });
  }

  Future<void> _run(FormulaVersion v) async {
    final used = <String>{for (final c in v.components) _replace[c.feedProductId] ?? c.feedProductId};
    final prices = <String, String>{};
    for (final id in used) {
      final text = _prices[id]?.text.trim() ?? '';
      if (text.isEmpty) continue;
      final n = double.tryParse(text.replaceAll(',', '.'));
      if (n == null || !n.isFinite || n < 0 || n > 1000) {
        setState(() => _error = context.t('scnBadPrice'));
        return;
      }
      prices[id] = '$n';
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await context.read<IntelligenceProvider>().scenario(v.id, prices: prices, substitutes: Map.of(_replace));
      if (mounted) setState(() => _result = r);
    } on ApiException catch (e) {
      // The server's refusal, in its words: a feed not allowed in this formula, a price it cannot use…
      if (mounted) setState(() => _error = e.statusCode == 0 ? context.t('aiOffline') : e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final feeding = context.watch<FeedingProvider>();
    final online = context.watch<IntelligenceProvider>().online;
    final lang = Localizations.localeOf(context).languageCode;
    final formulas = _formulas(feeding);
    final formula = formulas.where((x) => x.id == _formulaId).firstOrNull;
    final version = _version(feeding);
    final candidates = [for (final p in feeding.products) if (p.status == 'active' && (p.isIngredient || p.isFeedable)) p];
    return Scaffold(
      appBar: AppBar(title: Text(context.t('scnTitle'))),
      body: ListView(padding: const EdgeInsets.all(FarmSpacing.md), children: [
        NoticeBanner(key: const ValueKey('scn-cost-only'), title: context.t('scnCostOnly'), text: context.t('scnCostOnlyBody')),
        if (!online) ...[
          const SizedBox(height: FarmSpacing.sm),
          NoticeBanner(tone: NoticeTone.info, text: context.t('aiOffline')),
        ],
        const SizedBox(height: FarmSpacing.md),
        SectionCard(
          title: context.t('scnFormula'),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (feeding.loading && formulas.isEmpty) const Center(child: CircularProgressIndicator()),
            if (!feeding.loading && formulas.isEmpty) Text(context.t('scnNoFormulas')),
            if (formulas.isNotEmpty)
              DropdownButtonFormField<String>(
                key: const ValueKey('scn-formula'),
                initialValue: formula?.id,
                isExpanded: true,
                decoration: InputDecoration(labelText: context.t('scnFormula')),
                items: [for (final x in formulas) DropdownMenuItem(value: x.id, child: Text(x.name, overflow: TextOverflow.ellipsis))],
                onChanged: (id) => _pickFormula(formulas.firstWhere((x) => x.id == id)),
              ),
            if (formula != null && formula.versions.length > 1) ...[
              const SizedBox(height: FarmSpacing.sm),
              DropdownButtonFormField<String>(
                key: const ValueKey('scn-version'),
                initialValue: _versionId,
                isExpanded: true,
                items: [
                  for (final v in formula.versions)
                    DropdownMenuItem(
                        value: v.id,
                        child: Text(context.t('scnVersion').replaceAll('{n}', '${v.version}').replaceAll('{status}', v.status))),
                ],
                onChanged: (id) => setState(() {
                  _versionId = id;
                  _replace.clear();
                  _result = null;
                }),
              ),
            ],
          ]),
        ),
        if (version != null) ...[
          const SizedBox(height: FarmSpacing.md),
          SectionCard(
            title: context.t('scnChanges'),
            subtitle: context.t('scnChangesHelp'),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (final c in version.components) _componentRow(c, version, feeding, candidates, lang),
              const SizedBox(height: FarmSpacing.sm),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: FarmSpacing.sm),
                  child: NoticeBanner(key: const ValueKey('scn-error'), tone: NoticeTone.danger, text: _error!),
                ),
              FilledButton(
                key: const ValueKey('scn-run'),
                onPressed: !online || _busy ? null : () => _run(version),
                child: _busy
                    ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : Text(context.t('scnRun')),
              ),
            ]),
          ),
        ],
        if (_result != null) ...[
          const SizedBox(height: FarmSpacing.md),
          _ResultCard(result: _result!),
        ],
        const SizedBox(height: FarmSpacing.lg),
      ]),
    );
  }

  Widget _componentRow(FormulaComponent c, FormulaVersion v, FeedingProvider feeding, List<FeedProduct> candidates, String lang) {
    final total = v.components.fold<double>(0, (s, x) => s + x.targetQuantity);
    final share = total > 0 ? c.targetQuantity / total * 100 : 0.0;
    final to = _replace[c.feedProductId];
    final usedId = to ?? c.feedProductId;
    final name = feeding.productById(c.feedProductId)?.label(lang) ?? c.productName ?? c.feedProductId;
    final small = FarmTypography.textTheme.bodySmall;
    return Padding(
      key: ValueKey('scn-line-${c.feedProductId}'),
      padding: const EdgeInsets.only(bottom: FarmSpacing.sm),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('$name · ${share.toStringAsFixed(1)} %', style: FarmTypography.textTheme.titleSmall),
        Wrap(spacing: FarmSpacing.sm, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
          SizedBox(
            width: 260,
            child: DropdownButtonFormField<String>(
              key: ValueKey('scn-replace-${c.feedProductId}'),
              initialValue: to ?? '',
              isExpanded: true,
              decoration: InputDecoration(labelText: context.t('scnReplaceWith'), isDense: true),
              items: [
                DropdownMenuItem(value: '', child: Text(context.t('scnKeep'))),
                for (final p in candidates)
                  if (p.id != c.feedProductId) DropdownMenuItem(value: p.id, child: Text(p.label(lang), overflow: TextOverflow.ellipsis)),
              ],
              onChanged: (id) => setState(() {
                if (id == null || id.isEmpty) {
                  _replace.remove(c.feedProductId);
                } else {
                  _replace[c.feedProductId] = id;
                }
                _result = null;
              }),
            ),
          ),
          SizedBox(
            width: 200,
            child: TextField(
              key: ValueKey('scn-price-$usedId'),
              controller: _price(usedId),
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('scnPrice'), isDense: true),
            ),
          ),
        ]),
        if (to != null) Text(context.t('scnNotApproved'), style: small?.copyWith(color: FarmColors.muted)),
      ]),
    );
  }
}

class _ResultCard extends StatelessWidget {
  const _ResultCard({required this.result});

  final Map<String, dynamic> result;

  String _n(Object? v, int digits) => v is num ? v.toStringAsFixed(digits) : '—';

  @override
  Widget build(BuildContext context) {
    final r = result;
    final small = FarmTypography.textTheme.bodySmall;
    final perLitre = [for (final x in (r['per_litre'] as List? ?? const [])) Map<String, dynamic>.from(x as Map)];
    final reasons = [for (final x in (r['quality_reasons'] as List? ?? const [])) '$x'];
    final notes = [for (final x in (r['notes'] as List? ?? const [])) '$x'];
    final quality = '${r['quality']}';
    return SectionCard(
      key: const ValueKey('scn-result'),
      title: context.t('scnResult'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          StatusPill(label: context.t('aiQ_$quality'), level: qualityLevel(quality), dense: true),
          const SizedBox(width: 8),
          Expanded(child: Text(context.t('scnCostOnly'), style: small?.copyWith(fontWeight: FontWeight.w700))),
        ]),
        const SizedBox(height: FarmSpacing.sm),
        if (r['cost_per_kg_now'] == null)
          Text(context.t('scnNoPrice'), key: const ValueKey('scn-no-price'))
        else ...[
          Text(context.t('scnNowPerKg').replaceAll('{v}', _n(r['cost_per_kg_now'], 3)), key: const ValueKey('scn-now')),
          Text(context.t('scnScenarioPerKg').replaceAll('{v}', _n(r['cost_per_kg_scenario'], 3)), key: const ValueKey('scn-what-if')),
          if (r['change_pct'] != null)
            Text(context.t('scnChange').replaceAll('{v}', '${(r['change_pct'] as num) > 0 ? '+' : ''}${_n(r['change_pct'], 1)}')),
        ],
        for (final s in perLitre)
          Text(
            context
                .t('scnPerLitre')
                .replaceAll('{species}', '${s['species']}')
                .replaceAll('{kg}', _n(s['kg_per_litre'], 3))
                .replaceAll('{chg}', s['cost_per_litre_change'] == null ? '—' : '${(s['cost_per_litre_change'] as num) > 0 ? '+' : ''}${_n(s['cost_per_litre_change'], 4)}'),
            key: ValueKey('scn-per-litre-${s['species']}'),
          ),
        if (reasons.isNotEmpty) ...[
          const SizedBox(height: FarmSpacing.sm),
          for (final x in reasons) Text('• $x', style: small),
        ],
        if (notes.isNotEmpty) ...[
          const SizedBox(height: FarmSpacing.sm),
          Text(context.t('scnNotes'), style: FarmTypography.textTheme.labelLarge),
          for (final x in notes) Text('• $x', style: small?.copyWith(color: FarmColors.muted)),
        ],
      ]),
    );
  }
}
