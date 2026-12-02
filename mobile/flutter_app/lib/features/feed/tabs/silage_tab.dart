import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../../api/api_client.dart' show WriteResult;
import '../../../core/i18n/strings.dart';
import '../../../core/theme/colors.dart';
import '../../../core/theme/typography.dart';
import '../../../core/util/number_input.dart';
import '../../../core/widgets/form_dialog.dart';
import '../../../core/widgets/section_card.dart';
import '../../../core/widgets/status_pill.dart';
import '../../../domain/entities/access.dart';
import '../../../domain/entities/crop.dart';
import '../../../domain/entities/silage.dart';
import '../../../providers/access_provider.dart';
import '../../../providers/agriculture_provider.dart';
import '../../../providers/feed_provider.dart';
import '../../../providers/feeding_provider.dart';
import '../../../providers/silage_provider.dart';
import '../../health/pharmacy_tab.dart' show askReason;
import '../feed_workspace_screen.dart';

/// The corn silage chain (master prompt Package 8): the harvest taken in as
/// the farm's own feed, the silos and what is fermenting in them, the
/// checks at the silo, opening it, and the trace from field to animal. The
/// same page on the tablet and in the browser; every number is the
/// server's, read from the one feed ledger.
class SilageTab extends StatefulWidget {
  const SilageTab({super.key});

  @override
  State<SilageTab> createState() => _SilageTabState();
}

class _SilageTabState extends State<SilageTab> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      context.read<SilageProvider>().load();
      final agriculture = context.read<AgricultureProvider>();
      if (agriculture.plantings.isEmpty) agriculture.load().catchError((_) {});
    });
  }

  @override
  Widget build(BuildContext context) {
    final silage = context.watch<SilageProvider>();
    final access = context.watch<AccessProvider>();
    final canHarvest = access.canCreate(FarmModule.agriculture) || access.canCreate(FarmModule.produceHarvest) || access.canCreate(FarmModule.feedNutrition);
    final canEnsile = access.canCreate(FarmModule.feedNutrition);
    return FeedTabScaffold(children: [
      SectionCard(
        key: const ValueKey('silage-card'),
        title: context.t('silTitle'),
        subtitle: context.t('silSubtitle'),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (canHarvest || canEnsile)
            Wrap(spacing: 8, runSpacing: 8, children: [
              if (canHarvest)
                OutlinedButton.icon(
                  key: const ValueKey('sil-harvest'),
                  onPressed: () => showFeedHarvestDialog(context),
                  icon: const Icon(Icons.agriculture_outlined, size: 17),
                  label: Text(context.t('silHarvest')),
                ),
              if (canEnsile)
                FilledButton.icon(
                  key: const ValueKey('sil-ensile'),
                  onPressed: () => showEnsileDialog(context),
                  icon: const Icon(Icons.warehouse_outlined, size: 17),
                  label: Text(context.t('silEnsile')),
                ),
            ]),
          const SizedBox(height: 10),
          if (silage.batches.isEmpty)
            Text(context.t('silNone'), style: FarmTypography.textTheme.bodySmall)
          else
            for (final b in silage.batches) _BatchRow(batch: b),
        ]),
      ),
      SectionCard(
        key: const ValueKey('forage-card'),
        title: context.t('silForageTitle'),
        subtitle: context.t('silForageSubtitle'),
        child: silage.forageLots.isEmpty
            ? Text(context.t('silForageNone'), style: FarmTypography.textTheme.bodySmall)
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (final f in silage.forageLots)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Text(
                      '${f.lot.lotCode} · ${f.lot.feedProduct ?? ''} · ${_qty(f.lot.onHand)} ${f.lot.unit}'
                      '${f.field != null ? ' · ${context.t('silFrom').replaceAll('{field}', f.field!)}' : ''}',
                      style: FarmTypography.textTheme.bodySmall,
                    ),
                  ),
              ]),
      ),
    ]);
  }
}

String _qty(double v) {
  final r = v.roundToDouble();
  if (v == r) {
    final s = r.toStringAsFixed(0);
    return s.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => ',');
  }
  return v.toStringAsFixed(v.abs() < 10 ? 2 : 1);
}

/// A percentage as the server gave it (two decimals at most, no trailing zeros).
String _pct(double v) => v.toStringAsFixed(2).replaceFirst(RegExp(r'\.?0+$'), '');

Future<void> _say(BuildContext context, WriteResult r, String ok) async {
  if (!context.mounted) return;
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(r.success ? context.t(r.queued ? 'finSavedOffline' : ok) : (r.error ?? context.t('couldNotSave')))));
  // The silage lot and the forage are feed stock: the feed page's figures are stale.
  if (r.success && !r.queued) {
    await Future.wait([context.read<FeedingProvider>().load(), context.read<FeedProvider>().load()].map((f) => f.catchError((_) {})));
  }
}

(String, FarmStatusLevel) _statusOf(BuildContext context, SilageBatch b) {
  if (b.pending) return (context.t('silPending'), FarmStatusLevel.neutral);
  if (!b.fermenting) return (context.t('silOpen'), FarmStatusLevel.good);
  if (b.ready) return (context.t('silReady'), FarmStatusLevel.info);
  return (context.t('silFermenting').replaceAll('{days}', '${b.daysToReady ?? 0}'), FarmStatusLevel.watch);
}

class _BatchRow extends StatelessWidget {
  const _BatchRow({required this.batch});
  final SilageBatch batch;

  String _check(BuildContext context) {
    final parts = <String>[];
    for (final entry in batch.latest.entries) {
      final v = entry.value;
      final label = context.t('silObs_${entry.key}');
      parts.add(v.value != null ? '$label ${_qty(v.value!)}${v.unit == null || v.unit == 'pH' ? '' : ' ${v.unit}'}' : '$label ${v.text ?? ''}');
    }
    return parts.join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final b = batch;
    final access = context.watch<AccessProvider>();
    final (label, level) = _statusOf(context, b);
    final m = b.balance;
    final canCheck = access.canCreate(FarmModule.feedNutrition) || access.canCreate(FarmModule.agriculture);
    final canOpen = b.fermenting && access.canCreate(FarmModule.feedNutrition) && (b.ready || access.canApproveFeed);
    return Container(
      key: ValueKey('sil-${b.id}'),
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
      decoration: BoxDecoration(color: FarmColors.stone, borderRadius: BorderRadius.circular(10), border: Border.all(color: FarmColors.border)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          Expanded(child: Text('${b.code} · ${b.siloName}', style: FarmTypography.textTheme.titleSmall)),
          StatusPill(label: label, level: level, dense: true),
        ]),
        if (b.outputProduct != null)
          Text('${b.outputProduct} · ${context.t('silOnHand').replaceAll('{qty}', '${_qty(m.onHand)} ${m.unit}')}', style: FarmTypography.textTheme.bodySmall),
        Text(
          key: ValueKey('sil-balance-${b.id}'),
          context
              .t('silBalance')
              .replaceAll('{in}', _qty(m.inputs))
              .replaceAll('{ensiled}', _qty(m.ensiled))
              .replaceAll('{loss}', _qty(m.processLoss))
              .replaceAll('{pct}', m.processLossPct == null ? '—' : _pct(m.processLossPct!))
              .replaceAll('{fed}', _qty(m.fed))
              .replaceAll('{adjusted}', '${m.adjusted > 0 ? '+' : ''}${_qty(m.adjusted)}')
              .replaceAll('{unit}', m.unit),
          style: const TextStyle(fontSize: 12, color: FarmColors.muted),
        ),
        if (b.latest.isNotEmpty) Text(_check(context), style: const TextStyle(fontSize: 12)),
        if (b.openedEarlyReason != null)
          Text(context.t('silOpenedEarly').replaceAll('{reason}', b.openedEarlyReason!), style: const TextStyle(fontSize: 12, color: FarmColors.muted)),
        if (b.alerts.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Wrap(spacing: 6, runSpacing: 4, children: [
              for (final a in b.alerts)
                StatusPill(key: ValueKey('sil-alert-${b.id}-$a'), label: context.t('silAlert_$a'), level: FarmStatusLevel.alert, dense: true),
            ]),
          ),
        if (!b.pending)
          Wrap(spacing: 8, children: [
            if (canCheck)
              TextButton(key: ValueKey('sil-check-${b.id}'), onPressed: () => showSiloCheckDialog(context, b), child: Text(context.t('silCheck'))),
            if (canOpen)
              FilledButton.tonal(key: ValueKey('sil-open-${b.id}'), onPressed: () => _open(context, b), child: Text(context.t('silOpenSilo'))),
            TextButton(key: ValueKey('sil-trace-${b.id}'), onPressed: () => showSilageTraceDialog(context, b), child: Text(context.t('silTrace'))),
          ]),
      ]),
    );
  }

  Future<void> _open(BuildContext context, SilageBatch b) async {
    final provider = context.read<SilageProvider>();
    String? reason;
    if (!b.ready) {
      reason = await askReason(context, title: context.t('silOpenEarlyTitle').replaceAll('{days}', '${b.daysToReady ?? 0}'),
          label: context.t('silOpenEarlyWhy'));
      if (reason == null || !context.mounted) return;
    }
    final r = await provider.openSilo(b.id, earlyReason: reason);
    if (context.mounted) await _say(context, r, 'silOpened');
  }
}

// ------------------------------------------------------------ the harvest
Future<void> showFeedHarvestDialog(BuildContext context) => showDialog<void>(context: context, builder: (_) => const _FeedHarvestDialog());

class _FeedHarvestDialog extends StatefulWidget {
  const _FeedHarvestDialog();

  @override
  State<_FeedHarvestDialog> createState() => _FeedHarvestDialogState();
}

class _FeedHarvestDialogState extends State<_FeedHarvestDialog> {
  String? _cycleId;
  final _gross = TextEditingController();
  final _loss = TextEditingController(text: '0');
  final _lossReason = TextEditingController();
  final _moisture = TextEditingController();
  final _forage = TextEditingController();
  final _chop = TextEditingController();
  bool _saving = false;
  String? _error;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_forage.text.isEmpty) _forage.text = context.t('silDefaultForage');
  }

  @override
  void dispose() {
    for (final c in [_gross, _loss, _lossReason, _moisture, _forage, _chop]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final gross = parseLocalizedDouble(_gross.text);
    final loss = parseLocalizedDouble(_loss.text) ?? 0;
    if (_cycleId == null) {
      setState(() => _error = context.t('silPickCycle'));
      return;
    }
    if (gross == null || gross <= 0 || loss < 0 || loss >= gross) {
      setState(() => _error = context.t('silEnterHarvest'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final r = await context.read<SilageProvider>().harvestForFeed(_cycleId!,
        grossKg: gross,
        lossKg: loss,
        lossReason: _lossReason.text,
        moisturePct: parseLocalizedDouble(_moisture.text),
        forageName: _forage.text.trim().isEmpty ? context.t('silDefaultForage') : _forage.text.trim(),
        chopCost: parseLocalizedDouble(_chop.text));
    if (!mounted) return;
    if (r.success) {
      Navigator.of(context).pop();
      await _say(context, r, 'silHarvested');
      return;
    }
    setState(() {
      _saving = false;
      _error = r.error;
    });
  }

  @override
  Widget build(BuildContext context) {
    final agriculture = context.watch<AgricultureProvider>();
    // Open cycles, those grown for feed first.
    final cycles = [for (final p in agriculture.plantings) if (!p.closed) p]
      ..sort((a, b) => (a.productionPurpose == 'feed' ? 0 : 1).compareTo(b.productionPurpose == 'feed' ? 0 : 1));
    String label(CropPlanting p) => [p.cycleCode ?? agriculture.cropName(p.cropId), agriculture.cropName(p.cropId)].toSet().join(' · ');
    return FarmFormDialog(
      title: Text(context.t('silHarvest')),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(context.t('silHarvestHelp'), style: FarmTypography.textTheme.bodySmall),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(
          key: const ValueKey('sil-h-cycle'),
          isExpanded: true,
          value: _cycleId,
          decoration: InputDecoration(labelText: context.t('silCycle')),
          items: [for (final p in cycles) DropdownMenuItem(value: p.id, child: Text(label(p), overflow: TextOverflow.ellipsis))],
          onChanged: (v) => setState(() => _cycleId = v),
        ),
        if (cycles.isEmpty) Text(context.t('silNoCycles'), style: const TextStyle(fontSize: 12, color: FarmColors.warning)),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: TextField(
              key: const ValueKey('sil-h-gross'),
              controller: _gross,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silGross')),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: TextField(
              key: const ValueKey('sil-h-loss'),
              controller: _loss,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silLoss')),
            ),
          ),
        ]),
        TextField(controller: _lossReason, decoration: InputDecoration(labelText: context.t('silLossReason'))),
        Row(children: [
          Expanded(
            child: TextField(
              key: const ValueKey('sil-h-moisture'),
              controller: _moisture,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silMoisture')),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: TextField(
              key: const ValueKey('sil-h-chop'),
              controller: _chop,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silChopCost'), helperText: context.t('silChopHelp')),
            ),
          ),
        ]),
        TextField(key: const ValueKey('sil-h-forage'), controller: _forage, decoration: InputDecoration(labelText: context.t('silForageName'))),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: const TextStyle(color: FarmColors.danger))),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
        FilledButton(key: const ValueKey('sil-h-save'), onPressed: _saving ? null : _save, child: Text(context.t('save'))),
      ],
    );
  }
}

// ------------------------------------------------------------- ensiling
Future<void> showEnsileDialog(BuildContext context) => showDialog<void>(context: context, builder: (_) => const _EnsileDialog());

class _EnsileDialog extends StatefulWidget {
  const _EnsileDialog();

  @override
  State<_EnsileDialog> createState() => _EnsileDialogState();
}

class _EnsileDialogState extends State<_EnsileDialog> {
  final Map<String, TextEditingController> _amounts = {};
  final Set<String> _chosen = {};
  String? _siloId;
  final _newSilo = TextEditingController();
  final _silageName = TextEditingController();
  final _output = TextEditingController();
  final _dm = TextEditingController();
  final _density = TextEditingController();
  final _days = TextEditingController(text: '21');
  bool _saving = false;
  String? _error;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_silageName.text.isEmpty) _silageName.text = context.t('silDefaultSilage');
  }

  @override
  void dispose() {
    for (final c in [..._amounts.values, _newSilo, _silageName, _output, _dm, _density, _days]) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _qtyFor(ForageLot f) => _amounts.putIfAbsent(f.lot.id, () => TextEditingController(text: _plain(f.lot.onHand)));

  static String _plain(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toString();

  double get _totalIn {
    var total = 0.0;
    for (final id in _chosen) {
      total += parseLocalizedDouble(_amounts[id]?.text ?? '') ?? 0;
    }
    return total;
  }

  Future<void> _save() async {
    final inputs = <({String lotId, double quantity})>[];
    for (final id in _chosen) {
      final q = parseLocalizedDouble(_amounts[id]?.text ?? '');
      if (q == null || q <= 0) {
        setState(() => _error = context.t('silEnterInputs'));
        return;
      }
      inputs.add((lotId: id, quantity: q));
    }
    if (inputs.isEmpty) {
      setState(() => _error = context.t('silEnterInputs'));
      return;
    }
    if (_siloId == null && _newSilo.text.trim().isEmpty) {
      setState(() => _error = context.t('silPickSilo'));
      return;
    }
    final output = parseLocalizedDouble(_output.text);
    if (output != null && output > _totalIn + 1e-6) {
      setState(() => _error = context.t('silMoreThanIn'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final r = await context.read<SilageProvider>().ensile(
          inputs: inputs,
          siloId: _siloId,
          newSiloName: _siloId == null ? _newSilo.text : null,
          silageName: _silageName.text.trim().isEmpty ? context.t('silDefaultSilage') : _silageName.text.trim(),
          outputKg: output,
          minFermentationDays: parseLocalizedInt(_days.text) ?? 21,
          dryMatterPct: parseLocalizedDouble(_dm.text),
          densityKgM3: parseLocalizedDouble(_density.text),
        );
    if (!mounted) return;
    if (r.success) {
      Navigator.of(context).pop();
      await _say(context, r, 'silEnsiled');
      return;
    }
    setState(() {
      _saving = false;
      _error = r.error;
    });
  }

  @override
  Widget build(BuildContext context) {
    final silage = context.watch<SilageProvider>();
    return FarmFormDialog(
      title: Text(context.t('silEnsile')),
      width: 620,
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(context.t('silEnsileHelp'), style: FarmTypography.textTheme.bodySmall),
        const SizedBox(height: 8),
        if (silage.forageLots.isEmpty) Text(context.t('silForageNone'), style: const TextStyle(color: FarmColors.warning)),
        for (final f in silage.forageLots)
          Row(children: [
            Checkbox(
              key: ValueKey('sil-e-lot-${f.lot.id}'),
              value: _chosen.contains(f.lot.id),
              onChanged: (v) => setState(() => v == true ? _chosen.add(f.lot.id) : _chosen.remove(f.lot.id)),
            ),
            Expanded(
              child: Text('${f.lot.lotCode} · ${f.lot.feedProduct ?? ''}\n${_qty(f.lot.onHand)} ${f.lot.unit}${f.field != null ? ' · ${f.field}' : ''}',
                  style: FarmTypography.textTheme.bodySmall),
            ),
            SizedBox(
              width: 110,
              child: TextField(
                key: ValueKey('sil-e-qty-${f.lot.id}'),
                controller: _qtyFor(f),
                enabled: _chosen.contains(f.lot.id),
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(labelText: f.lot.unit),
              ),
            ),
          ]),
        const SizedBox(height: 8),
        DropdownButtonFormField<String?>(
          key: const ValueKey('sil-e-silo'),
          isExpanded: true,
          value: _siloId,
          decoration: InputDecoration(labelText: context.t('silSilo')),
          items: [
            DropdownMenuItem<String?>(value: null, child: Text(context.t('silNewSilo'))),
            for (final s in silage.silos) DropdownMenuItem<String?>(value: s.id, child: Text(s.name)),
          ],
          onChanged: (v) => setState(() => _siloId = v),
        ),
        if (_siloId == null)
          TextField(key: const ValueKey('sil-e-new-silo'), controller: _newSilo, decoration: InputDecoration(labelText: context.t('silNewSiloName'))),
        TextField(key: const ValueKey('sil-e-name'), controller: _silageName, decoration: InputDecoration(labelText: context.t('silSilageName'))),
        Row(children: [
          Expanded(
            child: TextField(
              key: const ValueKey('sil-e-output'),
              controller: _output,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                labelText: context.t('silOutput'),
                helperText: context.t('silOutputHelp').replaceAll('{qty}', _qty(_totalIn)),
              ),
            ),
          ),
          const SizedBox(width: 12),
          SizedBox(
            width: 120,
            child: TextField(
              key: const ValueKey('sil-e-days'),
              controller: _days,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(labelText: context.t('silDays')),
            ),
          ),
        ]),
        Row(children: [
          Expanded(
            child: TextField(
              key: const ValueKey('sil-e-dm'),
              controller: _dm,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silDryMatter')),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: TextField(
              key: const ValueKey('sil-e-density'),
              controller: _density,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: context.t('silDensity')),
            ),
          ),
        ]),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: const TextStyle(color: FarmColors.danger))),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
        FilledButton(key: const ValueKey('sil-e-save'), onPressed: _saving ? null : _save, child: Text(context.t('silEnsile'))),
      ],
    );
  }
}

// ------------------------------------------------------- a check at the silo
const _numericChecks = ['temperature', 'ph', 'dry_matter', 'density'];
const _wordChecks = ['smell', 'mould', 'visual'];

Future<void> showSiloCheckDialog(BuildContext context, SilageBatch batch) =>
    showDialog<void>(context: context, builder: (_) => _CheckDialog(batch: batch));

class _CheckDialog extends StatefulWidget {
  const _CheckDialog({required this.batch});
  final SilageBatch batch;

  @override
  State<_CheckDialog> createState() => _CheckDialogState();
}

class _CheckDialogState extends State<_CheckDialog> {
  String _type = 'temperature';
  final _value = TextEditingController();
  String? _word;
  bool _saving = false;
  String? _error;

  static const _words = {
    'smell': ['good', 'acceptable', 'poor'],
    'mould': ['none', 'slight', 'heavy'],
    'visual': ['good', 'dark', 'slimy'],
  };

  @override
  void dispose() {
    _value.dispose();
    super.dispose();
  }

  bool get _numeric => _numericChecks.contains(_type);

  Future<void> _save() async {
    final value = _numeric ? parseLocalizedDouble(_value.text) : null;
    if (_numeric && value == null) {
      setState(() => _error = context.t('silEnterValue'));
      return;
    }
    if (!_numeric && _word == null) {
      setState(() => _error = context.t('silEnterValue'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final r = await context.read<SilageProvider>().observe(widget.batch.id, type: _type, value: value, text: _word);
    if (!mounted) return;
    if (r.success) {
      Navigator.of(context).pop();
      await _say(context, r, 'silChecked');
      return;
    }
    setState(() {
      _saving = false;
      _error = r.error;
    });
  }

  @override
  Widget build(BuildContext context) {
    return FarmFormDialog(
      title: Text('${context.t('silCheck')} · ${widget.batch.code}'),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        DropdownButtonFormField<String>(
          key: const ValueKey('sil-c-type'),
          isExpanded: true,
          value: _type,
          decoration: InputDecoration(labelText: context.t('silCheckWhat')),
          items: [for (final t in [..._numericChecks, ..._wordChecks]) DropdownMenuItem(value: t, child: Text(context.t('silObs_$t')))],
          onChanged: (v) => setState(() {
            _type = v ?? _type;
            _word = null;
          }),
        ),
        const SizedBox(height: 8),
        if (_numeric)
          TextField(
            key: const ValueKey('sil-c-value'),
            controller: _value,
            keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
            decoration: InputDecoration(labelText: context.t('silValue_$_type')),
          )
        else
          Wrap(spacing: 8, children: [
            for (final w in _words[_type]!)
              ChoiceChip(
                key: ValueKey('sil-c-word-$w'),
                label: Text(context.t('silWord_$w')),
                selected: _word == w,
                onSelected: (_) => setState(() => _word = w),
              ),
          ]),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: const TextStyle(color: FarmColors.danger))),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
        FilledButton(key: const ValueKey('sil-c-save'), onPressed: _saving ? null : _save, child: Text(context.t('save'))),
      ],
    );
  }
}

// ------------------------------------------------------------- the trace
Future<void> showSilageTraceDialog(BuildContext context, SilageBatch batch) =>
    showDialog<void>(context: context, builder: (_) => _TraceDialog(batch: batch));

class _TraceDialog extends StatelessWidget {
  const _TraceDialog({required this.batch});
  final SilageBatch batch;

  @override
  Widget build(BuildContext context) {
    return FarmFormDialog(
      title: Text('${context.t('silTrace')} · ${batch.code}'),
      content: FutureBuilder<SilageTrace?>(
        future: context.read<SilageProvider>().trace(batch.id),
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()));
          final t = snap.data;
          if (t == null) return Text(context.t('silTraceOffline'), style: FarmTypography.textTheme.bodySmall);
          return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(context.t('silTraceFrom'), style: FarmTypography.textTheme.titleSmall),
            if (t.fields.isEmpty) Text('—', style: FarmTypography.textTheme.bodySmall),
            for (final f in t.fields)
              Text('${f.field ?? ''} · ${f.cycleCode ?? ''} · ${f.crop ?? ''} · ${_qty(f.quantity)} ${f.unit}', style: FarmTypography.textTheme.bodySmall),
            const SizedBox(height: 12),
            Text(context.t('silTraceTo'), style: FarmTypography.textTheme.titleSmall),
            if (t.fedTo.isEmpty) Text(context.t('silTraceNotFed'), style: FarmTypography.textTheme.bodySmall),
            for (final e in t.fedTo) Text('${e.name ?? e.subjectId} · ${_qty(e.quantity)} kg', style: FarmTypography.textTheme.bodySmall),
          ]);
        },
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('close')))],
    );
  }
}
