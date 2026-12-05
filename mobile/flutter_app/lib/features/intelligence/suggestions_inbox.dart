import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/status_pill.dart';
import '../../core/widgets/ux_blocks.dart';
import '../../providers/approvals_provider.dart';
import '../../providers/intelligence_provider.dart';
import '../navigation/entity_router.dart';
import 'intelligence_panel.dart';

/// Suggestions from the farm's records (v0.8.31), the same on the tablet and the web.
///
/// Each says what the records show, what to do, who decides, what should follow and when it is
/// looked at again. The manager (the vet, for a veterinary one) reviews it and modifies, rejects or
/// accepts it. Accepting changes nothing on the farm: it records the decision and opens the usual
/// screen, where the change, if any, is made, checked and recorded as always. Offline, a decision
/// waits in the outbox; if the suggestion changed meanwhile the server refuses it and it is decided again.
class SuggestionsInbox extends StatefulWidget {
  const SuggestionsInbox({super.key});

  @override
  State<SuggestionsInbox> createState() => _SuggestionsInboxState();
}

class _SuggestionsInboxState extends State<SuggestionsInbox> {
  final Map<String, String> _done = {}; // suggestion id → what happened, in words
  final Map<String, Map<String, dynamic>> _handoff = {};
  final Set<String> _busy = {};
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<IntelligenceProvider>().loadSuggestions();
    });
  }

  Future<void> _decide(Map<String, dynamic> s, String action, {String? note, Map<String, dynamic>? changes}) async {
    final id = '${s['id']}';
    setState(() {
      _busy.add(id);
      _error = null;
    });
    try {
      final out = await context.read<IntelligenceProvider>().decide(s, action, note: note, changes: changes);
      if (!mounted) return;
      setState(() {
        if (out['queued'] == true) {
          _done[id] = context.t('sgQueued');
        } else {
          _done[id] = context.t({'accept': 'sgAccepted', 'reject': 'sgRejected', 'modify': 'sgModified'}[action]!);
          if (out['handoff'] is Map) _handoff[id] = Map<String, dynamic>.from(out['handoff'] as Map);
        }
      });
    } on ApiException catch (e) {
      // 409: changed since it was read, or already decided; 403: the vet's decision — the server's words.
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy.remove(id));
    }
  }

  Future<void> _reject(Map<String, dynamic> s) async {
    final note = await showDialog<String>(context: context, builder: (_) => const _RejectDialog());
    if (note != null) await _decide(s, 'reject', note: note);
  }

  Future<void> _modify(Map<String, dynamic> s) async {
    final out = await showDialog<_Modified>(context: context, builder: (_) => _ModifyDialog(suggestion: s));
    if (out != null) await _decide(s, 'modify', note: out.note, changes: out.changes.isEmpty ? null : out.changes);
  }

  String _role(String? r) => context.t('sgRole_${r ?? 'manager'}');

  /// The usual purchase request, filled from the suggestion: the person checks the quantity and sends it to the
  /// manager's approval. Nothing is ordered, received or paid here.
  Future<void> _requestPurchase(Map<String, dynamic> prefill) async {
    final qty = await showDialog<double>(context: context, builder: (_) => _PurchaseDialog(prefill: prefill));
    if (qty == null || !mounted) return;
    final r = await context.read<ApprovalsProvider>().requestPurchase(
          inventoryItemId: '${prefill['inventory_item_id']}',
          quantity: qty,
          unit: '${prefill['unit']}',
          preferredSupplierId: prefill['preferred_supplier_id'] as String?,
          estimatedUnitPrice: (prefill['estimated_unit_price'] as num?)?.toDouble(),
          note: context.t('sgPurchaseNote').replaceAll('{item}', '${prefill['item_name'] ?? ''}'),
        );
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
        content: Text(r.error ?? context.t(r.queued ? 'sgPurchaseQueued' : 'sgPurchaseSent'))));
  }

  List<String> _impactLines(BuildContext context, Map<String, dynamic> impact) => [
        if (impact['litres_per_day'] != null) context.t('sgImpactLitres').replaceAll('{n}', '${impact['litres_per_day']}'),
        if (impact['expected_cost_usd'] != null) context.t('sgImpactCost').replaceAll('{n}', _money(impact['expected_cost_usd'])),
        if (impact['margin_usd'] != null) context.t('sgImpactMargin').replaceAll('{n}', _money(impact['margin_usd'])),
        if (impact['monthly_saving_usd'] != null) context.t('sgImpactSaving').replaceAll('{n}', _money(impact['monthly_saving_usd'])),
        if (impact['above_usual_usd'] != null) context.t('sgImpactAbove').replaceAll('{n}', _money(impact['above_usual_usd'])),
      ];

  static String _money(dynamic v) => v is num ? v.toStringAsFixed(2) : '$v';

  @override
  Widget build(BuildContext context) {
    final p = context.watch<IntelligenceProvider>();
    final small = FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.muted);
    return Column(key: const ValueKey('sg-inbox'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      NoticeBanner(tone: NoticeTone.info, text: context.t('sgHelp')),
      if (!p.online) ...[const SizedBox(height: FarmSpacing.sm), NoticeBanner(tone: NoticeTone.info, text: context.t('sgOffline'))],
      if (_error != null) ...[
        const SizedBox(height: FarmSpacing.sm),
        NoticeBanner(key: const ValueKey('sg-error'), tone: NoticeTone.danger, text: _error!),
      ],
      if (p.suggestionsError != null && p.suggestions.isEmpty) mutedLine(p.suggestionsError!),
      if (p.suggestionsError == null && p.suggestions.isEmpty && _done.isEmpty) mutedLine(context.t('sgNone'), key: const ValueKey('sg-none')),
      for (final s in p.suggestions) _card(context, p, s, small),
      // Decided here: the outcome stays in view, with the screen to open.
      for (final id in _done.keys)
        if (!p.suggestions.any((s) => s['id'] == id)) _decided(context, id),
      if (p.canDecide)
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: TextButton.icon(
            key: const ValueKey('sg-refresh'),
            icon: const Icon(Icons.refresh, size: 18),
            label: Text(context.t('sgRefresh')),
            onPressed: !p.online
                ? null
                : () async {
                    try {
                      await p.refreshSuggestions();
                    } on ApiException catch (e) {
                      if (mounted) setState(() => _error = e.message);
                    }
                  },
          ),
        ),
    ]);
  }

  Widget _decided(BuildContext context, String id) {
    final h = _handoff[id];
    final wf = h == null ? null : Map<String, dynamic>.from(h['workflow'] as Map? ?? const {});
    return Padding(
      key: ValueKey('sg-done-$id'),
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(_done[id]!, style: FarmTypography.textTheme.bodyMedium),
        if (h != null) mutedLine(context.t('sgHandoff')),
        if (wf != null && wf['action'] == 'request_purchase' && wf['prefill'] is Map)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: FilledButton.icon(
              key: ValueKey('sg-request-$id'),
              icon: const Icon(Icons.shopping_cart_outlined, size: 18),
              label: Text(context.t('sgRequestPurchase')),
              onPressed: () => _requestPurchase(Map<String, dynamic>.from(wf['prefill'] as Map)),
            ),
          ),
        if (wf != null && wf['entity_type'] != null)
          OutlinedButton.icon(
            key: ValueKey('sg-open-$id'),
            icon: const Icon(Icons.open_in_new, size: 18),
            label: Text(context.t('sgOpenWorkflow').replaceAll('{label}', '${wf['label'] ?? ''}')),
            onPressed: () => EntityRouter.openEntityOrExplain(context, '${wf['entity_type']}', '${wf['entity_id']}'),
          ),
      ]),
    );
  }

  Widget _card(BuildContext context, IntelligenceProvider p, Map<String, dynamic> s, TextStyle? small) {
    final id = '${s['id']}';
    final vet = s['requires_vet'] == true;
    final mayDecide = vet ? p.isVet : p.canDecide;
    final mayModify = p.canDecide || (vet && p.isVet);
    // Queued offline: decided here (or before a restart), not yet by the server.
    final waiting = _done[id] ?? (p.waitingDecision.contains(id) ? context.t('sgQueued') : null);
    final refused = p.refusedDecision[id];
    final busy = _busy.contains(id) || waiting != null;
    final level = '${(s['uncertainty'] as Map?)?['level'] ?? 'high'}';
    final impact = Map<String, dynamic>.from(s['impact'] as Map? ?? const {});
    final evidence = [for (final e in (s['evidence'] as List? ?? const [])) Map<String, dynamic>.from(e as Map)];
    final related = [for (final r in (s['related'] as List? ?? const [])) Map<String, dynamic>.from(r as Map)];
    return Card(
      key: ValueKey('sg-$id'),
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(FarmSpacing.md),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Wrap(spacing: FarmSpacing.sm, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Text('${s['subject_label'] ?? ''}', style: FarmTypography.textTheme.titleSmall),
            StatusPill(label: context.t('sgKind_${s['kind']}'), level: FarmStatusLevel.info, dense: true),
            if (vet) StatusPill(key: ValueKey('sg-vet-$id'), label: context.t('sgVetDecides'), level: FarmStatusLevel.alert, dense: true),
            StatusPill(
                label: context.t('aiUnc_$level'),
                level: level == 'low' ? FarmStatusLevel.good : FarmStatusLevel.watch,
                dense: true),
          ]),
          const SizedBox(height: 6),
          Text('${s['issue']}', style: FarmTypography.textTheme.bodyMedium),
          const SizedBox(height: 6),
          Text('${context.t('sgProposed')}: ${s['proposed_action']}', key: ValueKey('sg-action-$id')),
          Text('${context.t('sgWho')}: ${_role(s['responsible_role'] as String?)}', style: small),
          if (s['responsible_person'] is Map)
            Text(context.t('sgOwner').replaceAll('{name}', '${(s['responsible_person'] as Map)['name']}'),
                key: ValueKey('sg-owner-$id'), style: small),
          Text('${context.t('sgExpected')}: ${s['expected_outcome']}', style: small),
          Text(context.t('sgFollowUp').replaceAll('{n}', '${s['follow_up_days']}'), style: small),
          for (final line in _impactLines(context, impact)) Text(line, style: small),
          if (related.isNotEmpty)
            ExpansionTile(
              key: ValueKey('sg-related-$id'),
              tilePadding: EdgeInsets.zero,
              title: Text(context.t('sgRelated').replaceAll('{n}', '${related.length}'), style: small),
              children: [
                for (final r in related)
                  Align(
                    alignment: AlignmentDirectional.centerStart,
                    child: Padding(
                      padding: const EdgeInsets.only(bottom: 4),
                      child: Text('• ${context.t('sgKind_${r['kind']}')} — ${r['subject_label'] ?? ''}: ${r['issue'] ?? ''}', style: small),
                    ),
                  ),
                Align(alignment: AlignmentDirectional.centerStart, child: Text(context.t('sgRelatedNote'), style: small)),
              ],
            ),
          if (evidence.isNotEmpty)
            ExpansionTile(
              key: ValueKey('sg-evidence-$id'),
              tilePadding: EdgeInsets.zero,
              title: Text(context.t('sgEvidence').replaceAll('{n}', '${evidence.length}'), style: small),
              children: [
                for (final e in evidence)
                  Align(
                    alignment: AlignmentDirectional.centerStart,
                    child: Padding(
                      padding: const EdgeInsets.only(bottom: 4),
                      child: Text('• ${e['statement']}${e['category'] == 'hypothesis' ? ' (${context.t('sgHypothesis')})' : ''}', style: small),
                    ),
                  ),
                for (final a in (s['assumptions'] as List? ?? const []))
                  Align(alignment: AlignmentDirectional.centerStart, child: Text('${context.t('sgAssumes')}: $a', style: small)),
              ],
            ),
          const SizedBox(height: 6),
          if (waiting != null) Text(waiting, key: ValueKey('sg-waiting-$id'), style: FarmTypography.textTheme.bodyMedium),
          if (waiting == null && refused != null)
            Text(context.t('sgRefusedEarlier').replaceAll('{reason}', refused),
                key: ValueKey('sg-refused-$id'), style: const TextStyle(color: FarmColors.danger)),
          Wrap(spacing: FarmSpacing.sm, children: [
            FilledButton(
              key: ValueKey('sg-accept-$id'),
              onPressed: !mayDecide || busy ? null : () => _decide(s, 'accept'),
              child: Text(context.t('sgAccept')),
            ),
            OutlinedButton(
              key: ValueKey('sg-modify-$id'),
              onPressed: !mayModify || busy ? null : () => _modify(s),
              child: Text(context.t('sgModify')),
            ),
            TextButton(
              key: ValueKey('sg-reject-$id'),
              onPressed: !mayDecide || busy ? null : () => _reject(s),
              child: Text(context.t('sgReject')),
            ),
          ]),
          if (vet && !p.isVet) mutedLine(context.t('sgVetOnly')),
        ]),
      ),
    );
  }
}


/// The reason for a rejection (optional). Returns the note, or null when cancelled.
class _RejectDialog extends StatefulWidget {
  const _RejectDialog();

  @override
  State<_RejectDialog> createState() => _RejectDialogState();
}

class _RejectDialogState extends State<_RejectDialog> {
  final _note = TextEditingController();

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(context.t('sgRejectTitle')),
        content: TextField(key: const ValueKey('sg-reject-note'), controller: _note, maxLength: 1000, decoration: InputDecoration(labelText: context.t('sgWhy'))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
          FilledButton(key: const ValueKey('sg-reject-save'), onPressed: () => Navigator.pop(context, _note.text), child: Text(context.t('sgReject'))),
        ],
      );
}

typedef _Modified = ({Map<String, dynamic> changes, String note});

/// What may change on a suggestion: the action and when to look again (checked here and by the server).
class _ModifyDialog extends StatefulWidget {
  const _ModifyDialog({required this.suggestion});
  final Map<String, dynamic> suggestion;

  @override
  State<_ModifyDialog> createState() => _ModifyDialogState();
}

class _ModifyDialogState extends State<_ModifyDialog> {
  late final _action = TextEditingController(text: '${widget.suggestion['proposed_action'] ?? ''}');
  late final _days = TextEditingController(text: '${widget.suggestion['follow_up_days'] ?? 7}');
  final _note = TextEditingController();
  String? _problem;

  @override
  void dispose() {
    _action.dispose();
    _days.dispose();
    _note.dispose();
    super.dispose();
  }

  void _save() {
    final d = int.tryParse(_days.text.trim());
    if (d == null || d < 1 || d > 60) {
      setState(() => _problem = context.t('sgDaysRange'));
      return;
    }
    if (_action.text.trim().length < 3) {
      setState(() => _problem = context.t('sgActionShort'));
      return;
    }
    final s = widget.suggestion;
    Navigator.pop<_Modified>(context, (
      changes: {
        if (_action.text.trim() != '${s['proposed_action']}') 'proposed_action': _action.text.trim(),
        if (d != s['follow_up_days']) 'follow_up_days': d,
      },
      note: _note.text,
    ));
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(context.t('sgModifyTitle')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(key: const ValueKey('sg-mod-action'), controller: _action, maxLines: 4, maxLength: 2000,
                decoration: InputDecoration(labelText: context.t('sgProposed'))),
            TextField(key: const ValueKey('sg-mod-days'), controller: _days, keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: context.t('sgFollowDays'))),
            TextField(key: const ValueKey('sg-mod-note'), controller: _note, maxLength: 1000, decoration: InputDecoration(labelText: context.t('sgNote'))),
            if (_problem != null) Text(_problem!, key: const ValueKey('sg-mod-problem'), style: const TextStyle(color: FarmColors.danger)),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
          FilledButton(key: const ValueKey('sg-mod-save'), onPressed: _save, child: Text(context.t('save'))),
        ],
      );
}


/// The quantity to request, from the suggestion's figure; the person may change it. Returns it, or null.
class _PurchaseDialog extends StatefulWidget {
  const _PurchaseDialog({required this.prefill});
  final Map<String, dynamic> prefill;

  @override
  State<_PurchaseDialog> createState() => _PurchaseDialogState();
}

class _PurchaseDialogState extends State<_PurchaseDialog> {
  late final _qty = TextEditingController(text: '${widget.prefill['quantity'] ?? ''}');
  String? _problem;

  @override
  void dispose() {
    _qty.dispose();
    super.dispose();
  }

  void _send() {
    final q = double.tryParse(_qty.text.trim().replaceAll(',', '.'));
    if (q == null || q <= 0) {
      setState(() => _problem = context.t('sgPurchaseQty'));
      return;
    }
    Navigator.pop<double>(context, q);
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.prefill;
    final price = p['estimated_unit_price'];
    return AlertDialog(
      title: Text(context.t('sgRequestPurchase')),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${p['item_name'] ?? ''}', style: FarmTypography.textTheme.titleSmall),
        TextField(
          key: const ValueKey('sg-purchase-qty'),
          controller: _qty,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: context.t('sgPurchaseQtyLabel').replaceAll('{unit}', '${p['unit'] ?? ''}')),
        ),
        if (price != null) mutedLine(context.t('sgPurchasePrice').replaceAll('{n}', '$price')),
        mutedLine(context.t('sgPurchaseHelp')),
        if (_problem != null) Text(_problem!, key: const ValueKey('sg-purchase-problem'), style: const TextStyle(color: FarmColors.danger)),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
        FilledButton(key: const ValueKey('sg-purchase-send'), onPressed: _send, child: Text(context.t('sgPurchaseSend'))),
      ],
    );
  }
}
