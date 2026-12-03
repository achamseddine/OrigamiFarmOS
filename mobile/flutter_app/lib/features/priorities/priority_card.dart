import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/app_icon.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../domain/entities/notification.dart';
import '../../providers/access_provider.dart';
import '../../providers/notifications_provider.dart';
import '../../providers/tasks_provider.dart';
import '../navigation/entity_router.dart';
import '../notifications/notification_panel.dart' show priorityLevel, priorityColor;
import '../../core/widgets/directional_icon.dart';

/// One Today's Priorities card (tech spec §4).
///
/// The whole card is a tap target that opens the record behind it — the
/// version this replaces rendered the same information as flat, dead text.
/// A card for a task also carries a Done button, so the most common action
/// does not need a trip to another screen.
class PriorityCard extends StatelessWidget {
  const PriorityCard({super.key, required this.priority, this.onChanged, this.dense = false});

  final FarmPriority priority;
  final VoidCallback? onChanged;
  final bool dense;

  static const _iconForModule = {
    FarmModule.animals: FarmIcon.cow,
    FarmModule.animalHealth: FarmIcon.stethoscope,
    FarmModule.feedNutrition: FarmIcon.feedBag,
    FarmModule.inventory: FarmIcon.inventory,
    FarmModule.milkProduction: FarmIcon.milkBottle,
    FarmModule.eggProduction: FarmIcon.egg,
    FarmModule.agriculture: FarmIcon.leaf,
    FarmModule.produceHarvest: FarmIcon.harvestBasket,
    FarmModule.mounehProduction: FarmIcon.inventory,
    FarmModule.mounehInventory: FarmIcon.inventory,
    FarmModule.farmVisits: FarmIcon.calendar,
    FarmModule.finance: FarmIcon.money,
    FarmModule.sales: FarmIcon.money,
    FarmModule.tasks: FarmIcon.task,
    FarmModule.aiIntelligence: FarmIcon.chartLine,
  };

  @override
  Widget build(BuildContext context) {
    // Watched: a card drawn before the access loaded gains its menu then.
    final access = context.watch<AccessProvider>();
    final language = Localizations.localeOf(context).languageCode;
    final accent = priorityColor(priority.priority);
    final icon = _iconForModule[priority.moduleCode] ?? FarmIcon.warning;
    // The server decides; this only spares a menu that would be refused.
    final canAct = access.canCreate(priority.moduleCode) || access.canEdit(priority.moduleCode) || access.can(priority.moduleCode, PermissionAction.approve);

    // Paper fill inside the white panel this sits in, like every other row
    // in the product. The card used to carry a border on three sides plus
    // a 3px accent rail on the fourth — but the roundel below is already
    // tinted with that same accent and the row ends in a status pill, so
    // the rail was the third telling of one fact. Urgency reads from the
    // roundel and the pill; the row is allowed to be a row.
    return Material(
      color: FarmColors.stone,
      borderRadius: BorderRadius.circular(FarmRadii.sm + 2),
      child: InkWell(
        onTap: () => EntityRouter.openEntityOrExplain(context, priority.entityType, priority.entityId),
        borderRadius: BorderRadius.circular(FarmRadii.sm + 2),
        child: Container(
          padding: EdgeInsets.all(dense ? 12 : FarmSpacing.md),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: FarmColors.tint(accent, 0.18),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Center(child: AppIcon(icon, size: 18, color: accent)),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(priority.title, style: FarmTypography.textTheme.titleSmall),
                    if (priority.description != null && priority.description!.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Text(
                          priority.description!,
                          style: FarmTypography.textTheme.bodySmall,
                          maxLines: dense ? 1 : 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    if (priority.isSituation) _SituationDetails(priority: priority, dense: dense),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        StatusPill(label: priority.priority, level: priorityLevel(priority.priority), dense: true),
                        StatusPill(
                          label: access.moduleLabel(priority.moduleCode, language),
                          level: FarmStatusLevel.neutral,
                          dense: true,
                        ),
                        if (priority.isTask)
                          StatusPill(label: context.t('task'), level: FarmStatusLevel.info, dense: true),
                        if (priority.isSituation)
                          StatusPill(label: context.t('situationPill'), level: FarmStatusLevel.watch, dense: true),
                        if (priority.stillOpenAfterAction)
                          StatusPill(label: context.t('priorityStillOpen'), level: FarmStatusLevel.watch, dense: true),
                        if (priority.assignedToName != null)
                          Text('· ${priority.assignedToName}', style: const TextStyle(fontSize: 11, color: FarmColors.muted)),
                        if (priority.dueAt != null)
                          Text(
                            '· ${TimeOfDay.fromDateTime(priority.dueAt!).format(context)}',
                            style: const TextStyle(fontSize: 11, color: FarmColors.muted),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
              if (priority.taskId != null)
                Padding(
                  padding: const EdgeInsets.only(left: 6),
                  child: Tooltip(
                    message: context.t('markDone'),
                    child: IconButton(
                      icon: const Icon(Icons.check_circle_outline, size: 20),
                      color: FarmColors.success,
                      onPressed: () async {
                        await context.read<TasksProvider>().toggle(priority.taskId!);
                        if (!context.mounted) return;
                        await context.read<NotificationsProvider>().load();
                        onChanged?.call();
                      },
                    ),
                  ),
                )
              else ...[
                if (canAct) _ActionsMenu(priority: priority, onChanged: onChanged),
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: ForwardChevron(size: 18, color: FarmColors.muted),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}


/// What a connected card stands for: each finding about the animal, and
/// what her milk drop costs a day when there is one. The findings are said
/// side by side, not as a cause: the manager decides what links them.
class _SituationDetails extends StatelessWidget {
  const _SituationDetails({required this.priority, required this.dense});

  final FarmPriority priority;
  final bool dense;

  @override
  Widget build(BuildContext context) {
    final impact = priority.impact;
    final litres = impact?['litres_per_day'];
    final value = impact?['value_per_day'];
    final related = priority.related;
    return Padding(
      key: ValueKey('situation-${priority.id}'),
      padding: const EdgeInsets.only(top: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (litres != null)
          Text(
            [
              context.t('impactLitres').replaceAll('{l}', '$litres'),
              if (value != null) context.t('impactValue').replaceAll('{v}', '$value').replaceAll('{c}', '${impact?['currency'] ?? ''}'),
            ].join(', '),
            key: const ValueKey('situation-impact'),
            style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.warning, fontWeight: FontWeight.w600),
          ),
        if (!dense && related.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(context.t('situationRelated'), style: FarmTypography.textTheme.labelSmall),
          for (final r in related)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Padding(
                  padding: const EdgeInsets.only(top: 5),
                  child: Container(width: 6, height: 6,
                      decoration: BoxDecoration(color: priorityColor('${r['priority']}'), shape: BoxShape.circle)),
                ),
                const SizedBox(width: 6),
                Expanded(child: Text('${r['title']}', style: FarmTypography.textTheme.bodySmall)),
              ]),
            ),
        ],
      ]),
    );
  }
}

/// One supplier's quote in a purchase proposal: price, lead time and what
/// the farm's records say about their deliveries.
class _QuoteTile extends StatelessWidget {
  const _QuoteTile({required this.option, required this.recommended, required this.selected, required this.onTap});

  final Map<String, dynamic> option;
  final bool recommended;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final q = (option['quality'] as Map?)?.cast<String, dynamic>();
    final level = q?['level'] as String?;
    final lots = q?['lots_received'] ?? 0;
    final problems = (q?['problem_lots'] as List?)?.length ?? 0;
    final record = switch (level) {
      'concerns' => context.t('qualityConcerns').replaceAll('{n}', '$problems').replaceAll('{m}', '$lots'),
      'no_problems_recorded' => context.t('qualityClean').replaceAll('{m}', '$lots'),
      _ => context.t('qualityUnknown'),
    };
    final lead = option['lead_time_days'];
    return InkWell(
      key: ValueKey('quote-${option['supplier_id']}'),
      onTap: onTap,
      borderRadius: BorderRadius.circular(8),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(selected ? Icons.radio_button_checked : Icons.radio_button_unchecked, size: 20,
              color: selected ? FarmColors.cedar : FarmColors.muted),
          const SizedBox(width: 8),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${option['supplier_name']}${recommended ? ' · ${context.t('proposalRecommended')}' : ''}',
                  style: FarmTypography.textTheme.titleSmall),
              Text('${option['quantity']} ${option['unit'] ?? ''} · USD ${option['total_usd']}'
                  '${lead != null ? ' · ${context.t('proposalLead')}: $lead d' : ''}'
                  '${option['arrives_before_stockout'] == false ? ' · ${context.t('proposalLate')}' : ''}',
                  style: FarmTypography.textTheme.bodySmall),
              Text(record,
                  key: ValueKey('quote-quality-${option['supplier_id']}'),
                  style: FarmTypography.textTheme.bodySmall?.copyWith(
                      color: level == 'concerns' ? FarmColors.danger : FarmColors.muted, fontWeight: level == 'concerns' ? FontWeight.w600 : null)),
            ]),
          ),
        ]),
      ),
    );
  }
}

/// Done / remind later / dismiss with a reason — the three things a manager
/// does with an alert that is not a task. What it opens is still the card
/// itself; this only records what was done about it.
class _ActionsMenu extends StatelessWidget {
  const _ActionsMenu({required this.priority, this.onChanged});

  final FarmPriority priority;
  final VoidCallback? onChanged;

  Future<void> _run(BuildContext context, String action, {int? snoozeHours}) async {
    final provider = context.read<NotificationsProvider>();
    final messenger = ScaffoldMessenger.maybeOf(context);
    String? note;
    if (action == 'dismissed') {
      note = await _askReason(context);
      if (note == null || note.trim().isEmpty) return;
    }
    final result = await provider.actOn(priority, action, note: note, snoozeHours: snoozeHours);
    if (!context.mounted) return;
    messenger?.showSnackBar(SnackBar(
      content: Text(result.success
          ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved')
          : (result.error ?? 'Could not save')),
    ));
    onChanged?.call();
  }

  /// A feed running short: the recommended supplier, quantity, cost and
  /// why, beside every other quote with its delivery record on this farm
  /// (lots over a lab limit, held or rejected). The manager may pick
  /// another supplier; confirmed, it becomes a draft order for approval.
  Future<void> _order(BuildContext context) async {
    final provider = context.read<NotificationsProvider>();
    final messenger = ScaffoldMessenger.maybeOf(context);
    Map<String, dynamic>? proposal;
    try {
      proposal = await provider.purchaseProposal(priority.entityId);
    } catch (_) {
      proposal = null;
    }
    if (!context.mounted) return;
    final best = (proposal?['recommended'] as Map?)?.cast<String, dynamic>();
    final options = [
      for (final o in (proposal?['options'] as List? ?? const []))
        if ((o as Map)['total_usd'] != null) o.cast<String, dynamic>(),
    ];
    var chosen = best?['supplier_id'] as String?;
    final picked = await showDialog<String>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setLocal) => AlertDialog(
          title: Text(dialogContext.t('proposalTitle')),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${proposal?['why'] ?? dialogContext.t('proposalNone')}', key: const ValueKey('proposal-why'),
                  style: FarmTypography.textTheme.bodySmall),
              const SizedBox(height: 8),
              for (final o in options)
                _QuoteTile(
                  option: o,
                  recommended: o['supplier_id'] == best?['supplier_id'],
                  selected: o['supplier_id'] == chosen,
                  onTap: () => setLocal(() => chosen = o['supplier_id'] as String?),
                ),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(dialogContext).pop(), child: Text(dialogContext.t('cancel'))),
            if (best != null && chosen != null)
              FilledButton(
                  key: const ValueKey('proposal-draft'),
                  onPressed: () => Navigator.of(dialogContext).pop(chosen),
                  child: Text(dialogContext.t('proposalDraft'))),
          ],
        ),
      ),
    );
    if (picked == null || !context.mounted) return;
    final result = await provider.orderFromProposal(priority.entityId, supplierId: picked == best?['supplier_id'] ? null : picked);
    if (!context.mounted) return;
    final po = result.data is Map ? (result.data as Map)['po_no'] : null;
    messenger?.showSnackBar(SnackBar(
      content: Text(result.success
          ? (result.queued ? context.t('priorityActionQueued') : '${context.t('proposalDrafted')} ${po ?? ''}'.trim())
          : (result.error ?? 'Could not save')),
    ));
    onChanged?.call();
  }

  Future<String?> _askReason(BuildContext context) {
    final controller = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(dialogContext.t('priorityDismissTitle')),
        content: TextField(
          controller: controller,
          autofocus: true,
          maxLength: 300,
          decoration: InputDecoration(hintText: dialogContext.t('priorityDismissHint')),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(dialogContext).pop(), child: Text(dialogContext.t('cancel'))),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(controller.text),
            child: Text(dialogContext.t('priorityDismiss').replaceAll('…', '')),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final access = context.read<AccessProvider>();
    return PopupMenuButton<String>(
      tooltip: context.t('priorityActions'),
      icon: const Icon(Icons.more_vert, size: 20, color: FarmColors.muted),
      onSelected: (value) => switch (value) {
        'order' => _order(context),
        'done' => _run(context, 'done'),
        'snooze4' => _run(context, 'snoozed', snoozeHours: 4),
        'snooze24' => _run(context, 'snoozed', snoozeHours: 24),
        _ => _run(context, 'dismissed'),
      },
      itemBuilder: (menuContext) => [
        if (priority.sourceType == 'feed_reorder' && access.canCreate(priority.moduleCode))
          PopupMenuItem(value: 'order', child: Text(menuContext.t('proposalOrder'))),
        PopupMenuItem(value: 'done', child: Text(menuContext.t('priorityDone'))),
        PopupMenuItem(value: 'snooze4', child: Text(menuContext.t('prioritySnooze4h'))),
        PopupMenuItem(value: 'snooze24', child: Text(menuContext.t('prioritySnoozeTomorrow'))),
        if (access.can(priority.moduleCode, PermissionAction.approve) && priority.priority != 'critical')
          PopupMenuItem(value: 'dismiss', child: Text(menuContext.t('priorityDismiss'))),
      ],
    );
  }
}
