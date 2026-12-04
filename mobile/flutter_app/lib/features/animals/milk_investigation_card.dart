import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../providers/animals_provider.dart';

/// "Why did her milk drop?" (vision gap W4): her last 3 days against the 14
/// before, and when it fell, the explanations the farm's records support —
/// each with its evidence and how well the records support it — what cannot
/// be judged, and what to check next. Shown only when she has milk records.
class MilkInvestigationCard extends StatefulWidget {
  const MilkInvestigationCard({super.key, required this.animalId});

  final String animalId;

  @override
  State<MilkInvestigationCard> createState() => _MilkInvestigationCardState();
}

class _MilkInvestigationCardState extends State<MilkInvestigationCard> {
  Future<Map<String, dynamic>?>? _future;

  @override
  void initState() {
    super.initState();
    _future = context.read<AnimalsProvider>().milkInvestigation(widget.animalId);
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>?>(
      future: _future,
      builder: (context, snap) {
        final r = snap.data;
        if (r == null || r['status'] == 'insufficient_data') return const SizedBox.shrink();
        final drop = r['status'] == 'drop';
        // Missing milkings that explain the fall: a records problem, not a drop and not "steady".
        final incomplete = r['status'] == 'incomplete_records';
        final small = FarmTypography.textTheme.bodySmall;
        final explanations = [for (final e in (r['explanations'] as List? ?? const [])) Map<String, dynamic>.from(e as Map)];
        final unknowns = [for (final u in (r['unknowns'] as List? ?? const [])) '$u'];
        final actions = [for (final a in (r['actions'] as List? ?? const [])) Map<String, dynamic>.from(a as Map)];
        return Padding(
          padding: const EdgeInsets.only(top: 12),
          child: SectionCard(
            title: context.t('miTitle'),
            subtitle: '${r['recent_avg_l']} L/${context.t('miDay')} · ${r['baseline_avg_l']} L ${context.t('miBefore')} · '
                '${(r['change_pct'] as num) > 0 ? '+' : ''}${r['change_pct']} %',
            child: Column(
              key: ValueKey('mi-${widget.animalId}'),
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (incomplete) Text(context.t('miIncomplete'), key: ValueKey('mi-incomplete-${widget.animalId}'), style: small),
                if (!drop && !incomplete) Text(context.t('miSteady'), style: small),
                for (final e in explanations) ...[
                  Row(children: [
                    Expanded(child: Text('${e['title']}', style: FarmTypography.textTheme.titleSmall)),
                    // How well her records support it, in words: the score is a
                    // ranking of the explanations, not a measured probability (ADR-011).
                    StatusPill(
                      label: context.t((e['confidence'] as num) >= 0.7
                          ? 'miSupportStrong'
                          : (e['confidence'] as num) >= 0.4
                              ? 'miSupportSome'
                              : 'miSupportWeak'),
                      level: (e['confidence'] as num) >= 0.7 ? FarmStatusLevel.alert : FarmStatusLevel.watch,
                      dense: true,
                    ),
                  ]),
                  for (final ev in (e['evidence'] as List? ?? const [])) Text('• $ev', style: small),
                  if (e['meaning'] != null) Text('${e['meaning']}', style: small?.copyWith(fontStyle: FontStyle.italic)),
                  const SizedBox(height: 8),
                ],
                if (drop && explanations.isEmpty) Text(context.t('miNothing'), style: small),
                if (unknowns.isNotEmpty) ...[
                  Text(context.t('miUnknown'), style: FarmTypography.textTheme.titleSmall?.copyWith(color: FarmColors.muted)),
                  for (final u in unknowns) Text('• $u', style: small),
                  const SizedBox(height: 8),
                ],
                if ((drop || incomplete) && actions.isNotEmpty) ...[
                  Text(context.t('miNext'), style: FarmTypography.textTheme.titleSmall),
                  for (final a in actions) Text('→ ${a['text']}', style: small),
                ],
                if (drop) Padding(padding: const EdgeInsets.only(top: 6), child: Text('${r['note']}', style: small?.copyWith(color: FarmColors.muted))),
              ],
            ),
          ),
        );
      },
    );
  }
}
