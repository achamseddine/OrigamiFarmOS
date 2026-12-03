import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/util/number_input.dart';
import '../../core/util/record_dates.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../providers/access_provider.dart';
import '../../providers/animals_provider.dart';

/// Her milk tests from the lab (vision gap W5): somatic cells, fat, protein
/// and the residue screen, each judged against the farm's limit by the
/// server; a result over its limit says what to do. Recorded from the
/// tablet in a few taps; a wrong sample is voided by a manager, never edited.
class LabResultsCard extends StatefulWidget {
  const LabResultsCard({super.key, required this.animalId});

  final String animalId;

  @override
  State<LabResultsCard> createState() => _LabResultsCardState();
}

class _LabResultsCardState extends State<LabResultsCard> {
  late Future<List<Map<String, dynamic>>> _future;

  @override
  void initState() {
    super.initState();
    _future = context.read<AnimalsProvider>().labSamples(widget.animalId);
  }

  void _reload() => setState(() => _future = context.read<AnimalsProvider>().labSamples(widget.animalId));

  Future<void> _add() async {
    final scc = TextEditingController(), fat = TextEditingController(), protein = TextEditingController(), lab = TextEditingController();
    String? residue;
    var day = DateTime.now();
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setLocal) => AlertDialog(
          title: Text(dialogContext.t('labAdd')),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: RecordDateButton(
                    key: const ValueKey('lab-sampled-on'), label: dialogContext.t('labSampledOn'), value: day, maxDaysBack: 90,
                    onPicked: (d) => setLocal(() => day = d)),
              ),
              TextField(key: const ValueKey('lab-scc'), controller: scc, keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: dialogContext.t('labScc'), suffixText: 'cells/mL')),
              TextField(key: const ValueKey('lab-fat'), controller: fat, keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(labelText: dialogContext.t('labFat'), suffixText: '%')),
              TextField(key: const ValueKey('lab-protein'), controller: protein, keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(labelText: dialogContext.t('labProtein'), suffixText: '%')),
              DropdownButtonFormField<String?>(
                key: const ValueKey('lab-residue'),
                value: residue,
                decoration: InputDecoration(labelText: dialogContext.t('labResidue')),
                items: [
                  DropdownMenuItem(value: null, child: Text(dialogContext.t('labNotTested'))),
                  DropdownMenuItem(value: 'negative', child: Text(dialogContext.t('labNegative'))),
                  DropdownMenuItem(value: 'positive', child: Text(dialogContext.t('labPositive'))),
                ],
                onChanged: (v) => setLocal(() => residue = v),
              ),
              TextField(controller: lab, decoration: InputDecoration(labelText: dialogContext.t('labLab'))),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(dialogContext).pop(false), child: Text(dialogContext.t('cancel'))),
            FilledButton(key: const ValueKey('lab-save'), onPressed: () => Navigator.of(dialogContext).pop(true), child: Text(dialogContext.t('save'))),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    final results = <Map<String, dynamic>>[
      if (parseLocalizedDouble(scc.text) case final v?) {'analyte_code': 'SCC', 'value': v},
      if (parseLocalizedDouble(fat.text) case final v?) {'analyte_code': 'FAT', 'value': v},
      if (parseLocalizedDouble(protein.text) case final v?) {'analyte_code': 'PROTEIN', 'value': v},
      if (residue != null) {'analyte_code': 'RESIDUE', 'qualitative': residue},
    ];
    if (results.isEmpty) return;
    final result = await context.read<AnimalsProvider>().recordMilkTest(widget.animalId, sampledAt: sampledAtFor(day), lab: lab.text, results: results);
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
    ));
    _reload();
  }

  @override
  Widget build(BuildContext context) {
    final access = context.watch<AccessProvider>();
    final canAdd = access.canCreate(FarmModule.animalHealth) || access.canCreate(FarmModule.milkProduction);
    final small = FarmTypography.textTheme.bodySmall;
    return FutureBuilder<List<Map<String, dynamic>>>(
      future: _future,
      builder: (context, snap) {
        final samples = snap.data ?? const [];
        if (samples.isEmpty && !canAdd) return const SizedBox.shrink();
        return Padding(
          padding: const EdgeInsets.only(top: 12),
          child: SectionCard(
            title: context.t('labTitle'),
            trailing: canAdd ? context.t('labAdd') : null,
            onTrailingTap: canAdd ? _add : null,
            child: samples.isEmpty
                ? Text(context.t('labNone'), style: small)
                : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    for (final s in samples) ...[
                      Text('${'${s['sampled_at']}'.substring(0, 10)}${s['lab_name'] != null ? ' · ${s['lab_name']}' : ''}'
                          '${s['status'] == 'voided' ? ' · ${context.t('labVoided')}' : ''}',
                          style: FarmTypography.textTheme.titleSmall?.copyWith(
                              color: s['status'] == 'voided' ? FarmColors.muted : null,
                              decoration: s['status'] == 'voided' ? TextDecoration.lineThrough : null)),
                      for (final r in (s['results'] as List? ?? const []).cast<Map>())
                        Row(children: [
                          Expanded(child: Text(
                              '${r['name']}: ${r['qualitative'] ?? '${r['value']} ${r['unit'] ?? ''}'}', style: small)),
                          if (r['flag'] != null && s['status'] != 'voided')
                            StatusPill(label: '${(r['flag'] as Map)['priority']}', level: FarmStatusLevel.alert, dense: true),
                        ]),
                      for (final r in (s['results'] as List? ?? const []).cast<Map>())
                        if (r['flag'] != null && s['status'] != 'voided')
                          Text('→ ${(r['flag'] as Map)['action']}', style: small?.copyWith(color: FarmColors.danger)),
                      const SizedBox(height: 8),
                    ],
                  ]),
          ),
        );
      },
    );
  }
}
