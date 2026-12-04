import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/app_icon.dart';
import '../../core/widgets/hero_band.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../providers/access_provider.dart';
import '../../providers/intelligence_provider.dart';
import '../production/milking_schedule_screen.dart';
import 'ask_screen.dart';
import 'dairy_scenario_screen.dart';
import 'insight_card.dart';
import 'intelligence_panel.dart';
import 'suggestions_inbox.dart';

/// Origami Intelligence: Ask Origami for everyone it is granted to; for the
/// farm manager, the findings of the farm's records, most urgent first, each
/// with its evidence, and what was done about the last ones and whether it
/// worked.
class IntelligenceScreen extends StatefulWidget {
  const IntelligenceScreen({super.key});

  @override
  State<IntelligenceScreen> createState() => _IntelligenceScreenState();
}

class _IntelligenceScreenState extends State<IntelligenceScreen> {
  bool _askedWorkspace = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<IntelligenceProvider>().loadStatus();
    });
  }

  bool _manager(AccessProvider access) => access.can(FarmModule.aiIntelligence, PermissionAction.approve);

  @override
  Widget build(BuildContext context) {
    final access = context.watch<AccessProvider>();
    final p = context.watch<IntelligenceProvider>();
    final manager = _manager(access);
    final vet = access.access.role == 'veterinarian';
    // The rights arrive after the page opens: the workspace is asked for once they say manager.
    if (manager && !_askedWorkspace) {
      _askedWorkspace = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) context.read<IntelligenceProvider>().loadWorkspace();
      });
    }
    final ws = p.workspace;
    final insights = [for (final i in (ws?['insights'] as List? ?? const [])) Map<String, dynamic>.from(i as Map)];
    final outcomes = [for (final o in (ws?['outcomes'] as List? ?? const [])) Map<String, dynamic>.from(o as Map)];
    final model = p.status;
    return RefreshIndicator(
      onRefresh: () async {
        await p.loadStatus();
        if (manager) await p.loadWorkspace();
      },
      child: SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          HeroBand(
            eyebrow: context.t('ebOperations'),
            title: context.t('aiTitle'),
            subtitle: context.t(manager ? 'aiSubtitleManager' : 'aiSubtitleWorker'),
            icon: FarmIcon.chartLine,
            scenery: false,
          ),
          const SizedBox(height: FarmSpacing.md),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: FarmSpacing.md),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              SectionCard(
                title: context.t('aiAsk'),
                subtitle: model == null
                    ? null
                    : model['available'] == true
                        ? context.t('aiModelReady').replaceAll('{model}', '${model['model']}')
                        : context.t('aiNoModel'),
                child: const AskOrigamiScreen(embedded: true),
              ),
              // Suggestions: the manager sees all; the vet the veterinary ones (the server decides who sees what).
              if (manager || vet) ...[
                const SizedBox(height: FarmSpacing.md),
                SectionCard(title: context.t('sgTitle'), child: const SuggestionsInbox()),
              ],
              if (manager) ...[
                const SizedBox(height: FarmSpacing.md),
                // Tools that read the records (a what-if) or set how they are judged (the milking schedule):
                // neither writes a farm record; the schedule is the manager's own, audited setting.
                Wrap(spacing: FarmSpacing.sm, runSpacing: FarmSpacing.sm, children: [
                  OutlinedButton.icon(
                    key: const ValueKey('ai-open-scenario'),
                    icon: const Icon(Icons.calculate_outlined, size: 18),
                    label: Text(context.t('scnOpen')),
                    onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const DairyScenarioScreen())),
                  ),
                  OutlinedButton.icon(
                    key: const ValueKey('ai-open-schedule'),
                    icon: const Icon(Icons.schedule, size: 18),
                    label: Text(context.t('msOpen')),
                    onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const MilkingScheduleScreen())),
                  ),
                ]),
                const SizedBox(height: FarmSpacing.md),
                SectionCard(
                  title: context.t('aiTitle'),
                  subtitle: ws == null ? null : freshness(context, ws),
                  child: Column(key: const ValueKey('ai-workspace'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    if (p.loading && ws == null) const Center(child: Padding(padding: EdgeInsets.all(16), child: CircularProgressIndicator())),
                    if (p.workspaceError != null && ws == null) mutedLine(p.workspaceError!),
                    if (ws != null && insights.isEmpty) mutedLine(context.t('aiNothing')),
                    for (final i in insights) InsightCard(insight: i, full: true),
                  ]),
                ),
                if (outcomes.isNotEmpty) ...[
                  const SizedBox(height: FarmSpacing.md),
                  SectionCard(
                    title: context.t('aiOutcomes'),
                    child: Column(key: const ValueKey('ai-outcomes'), children: [
                      for (final o in outcomes.take(10))
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 6),
                          child: Row(children: [
                            Expanded(
                              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text('${o['title']}', style: FarmTypography.textTheme.bodyMedium),
                                mutedLine([o['acted_by_name'], o['note']].where((x) => x != null && '$x'.isNotEmpty).join(' · ')),
                              ]),
                            ),
                            StatusPill(
                              label: context.t(o['outcome'] == 'resolved' ? 'aiResolved' : 'aiStillOpen'),
                              level: o['outcome'] == 'resolved' ? FarmStatusLevel.good : FarmStatusLevel.watch,
                              dense: true,
                            ),
                          ]),
                        ),
                    ]),
                  ),
                ],
              ],
              const SizedBox(height: FarmSpacing.lg),
            ]),
          ),
        ]),
      ),
    );
  }
}
