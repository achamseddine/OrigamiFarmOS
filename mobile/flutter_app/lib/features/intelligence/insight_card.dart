import 'package:flutter/material.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/status_pill.dart';

/// "12 min", "3 h", "2 days": how long ago the server analysed the records.
String ageText(BuildContext context, Duration age) {
  if (age.inMinutes < 60) return context.t('aiAgeMin').replaceAll('{n}', '${age.inMinutes < 1 ? 1 : age.inMinutes}');
  if (age.inHours < 48) return context.t('aiAgeHour').replaceAll('{n}', '${age.inHours}');
  return context.t('aiAgeDay').replaceAll('{n}', '${age.inDays}');
}

FarmStatusLevel severityLevel(String? s) => switch (s) {
      'act' => FarmStatusLevel.alert,
      'watch' => FarmStatusLevel.watch,
      _ => FarmStatusLevel.info,
    };

/// One finding from the records. The worker's version is what it is and
/// what to do; the manager's adds the evidence (each fact with how many
/// records it rests on), the assumptions, how complete the records are and
/// the uncertainty, in words, never a made-up percentage.
class InsightCard extends StatelessWidget {
  const InsightCard({super.key, required this.insight, this.full = false});

  final Map<String, dynamic> insight;
  final bool full;

  @override
  Widget build(BuildContext context) {
    final small = FarmTypography.textTheme.bodySmall;
    final muted = small?.copyWith(color: FarmColors.muted);
    final actions = [for (final a in (insight['actions'] as List? ?? const [])) Map<String, dynamic>.from(a as Map)];
    final facts = [for (final f in (insight['facts'] as List? ?? const [])) Map<String, dynamic>.from(f as Map)];
    final assumptions = [for (final a in (insight['assumptions'] as List? ?? const [])) '$a'];
    final unc = insight['uncertainty'] is Map ? Map<String, dynamic>.from(insight['uncertainty'] as Map) : null;
    final comp = insight['completeness'] is Map ? Map<String, dynamic>.from(insight['completeness'] as Map) : null;
    final key = '${insight['key']}';
    // The server's fixed Arabic wording of the title and summary (same numbers); English where it has none.
    final ar = Localizations.localeOf(context).languageCode == 'ar' && insight['i18n'] is Map && (insight['i18n'] as Map)['ar'] is Map
        ? Map<String, dynamic>.from((insight['i18n'] as Map)['ar'] as Map)
        : const <String, dynamic>{};
    final withheld = [for (final w in (insight['withheld_facts'] as List? ?? const [])) '$w'];
    final head = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        StatusPill(label: context.t('aiSev_${insight['severity']}'), level: severityLevel(insight['severity'] as String?), dense: true),
        const SizedBox(width: 8),
        Expanded(child: Text('${ar['title'] ?? insight['title']}', style: FarmTypography.textTheme.titleSmall)),
      ]),
      const SizedBox(height: 4),
      Text('${ar['summary'] ?? insight['summary']}', style: small),
      for (final a in actions) Padding(padding: const EdgeInsets.only(top: 4), child: Text('→ ${a['text']}', key: ValueKey('ai-action-$key'), style: small)),
    ]);
    if (!full) return Padding(key: ValueKey('ai-insight-$key'), padding: const EdgeInsets.only(bottom: 12), child: head);
    final details = <Widget>[
      Text(context.t('aiEvidence'), style: FarmTypography.textTheme.labelLarge),
      for (final f in facts)
        Text(
            // A forecast or a hypothesis is labelled as such; a measured fact needs no label.
            // A figure the server judged provisional or unavailable says so, with the same word on every screen.
            '[${f['id']}] ${f['category'] == 'forecast' || f['category'] == 'hypothesis' ? '(${context.t('aiCat_${f['category']}')}) ' : ''}'
            '${f['quality'] is String ? '(${context.t('aiQ_${f['quality']}')}) ' : ''}${f['statement']}'
            '${(f['records'] as List? ?? const []).isNotEmpty ? '  (${context.t('aiRecordsN').replaceAll('{n}', '${(f['records'] as List).length}')})' : ''}',
            style: small),
      for (final f in facts)
        for (final r in (f['quality'] == 'verified' ? const [] : (f['quality_reasons'] as List? ?? const [])))
          Text('   ${f['id']}: $r', key: ValueKey('ai-quality-$key-${f['id']}'), style: muted),
      if (withheld.isNotEmpty) Text(context.t('aiWithheldN').replaceAll('{n}', '${withheld.length}'), key: ValueKey('ai-withheld-$key'), style: muted),
      if (assumptions.isNotEmpty) ...[
        const SizedBox(height: 6),
        Text(context.t('aiAssumptions'), style: FarmTypography.textTheme.labelLarge),
        for (final a in assumptions) Text('• $a', style: small),
      ],
      if (unc != null) ...[
        const SizedBox(height: 6),
        Text(context.t('aiUncertainty'), style: FarmTypography.textTheme.labelLarge),
        for (final r in (unc['reasons'] as List? ?? const [])) Text('• $r', style: small),
      ],
      if ((insight['method'] ?? '') != '') ...[
        const SizedBox(height: 6),
        Text('${context.t('aiMethod')}: ${insight['method']}', style: muted),
      ],
    ];
    return Padding(
      key: ValueKey('ai-insight-$key'),
      padding: const EdgeInsets.only(bottom: 12),
      child: _Expandable(
        toggleKey: ValueKey('ai-expand-$key'),
        head: head,
        line: unc == null ? null : '${context.t('aiUnc_${unc['level']}')}${comp?['note'] != null ? ' · ${comp!['note']}' : ''}',
        details: details,
      ),
    );
  }
}

class _Expandable extends StatefulWidget {
  const _Expandable({required this.toggleKey, required this.head, required this.line, required this.details});

  final Key toggleKey;
  final Widget head;
  final String? line;
  final List<Widget> details;

  @override
  State<_Expandable> createState() => _ExpandableState();
}

class _ExpandableState extends State<_Expandable> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final muted = FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.muted);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      widget.head,
      Row(children: [
        if (widget.line != null) Expanded(child: Text(widget.line!, style: muted)) else const Spacer(),
        TextButton(
          key: widget.toggleKey,
          onPressed: () => setState(() => _open = !_open),
          child: Text(context.t('aiEvidence')),
        ),
      ]),
      if (_open) Padding(padding: const EdgeInsetsDirectional.only(start: 8), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: widget.details)),
    ]);
  }
}
