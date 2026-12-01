import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../api/api_client.dart' show WriteResult;
import '../../auth/session_controller.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/farm_icon_map.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/util/number_input.dart';
import '../../core/widgets/app_icon.dart';
import '../../core/widgets/form_dialog.dart';
import '../../core/widgets/hero_band.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../domain/entities/equipment.dart';
import '../../domain/entities/user_profile.dart';
import '../../providers/access_provider.dart';
import '../../providers/maintenance_provider.dart';
import '../health/pharmacy_tab.dart' show askReason;

/// The farm's equipment (master prompt Package 9): what is due on each
/// machine, the work orders open, and the machines with their meters. The
/// same page on the tablet and in the browser; the server decides who may,
/// how much stock there is and when the next service is due.
const kAssetTypes = [
  'mixer', 'crusher', 'tractor', 'pump', 'sprinkler', 'generator', 'solar_inverter', 'milking_machine', 'cooling_tank', 'incubator', //
  'greenhouse_equipment', 'sprayer', 'vehicle', 'building', 'other',
];
const kMeterTypes = ['engine_hours', 'pump_hours', 'km', 'energy_kwh', 'cycles', 'other'];
const kPlanTypes = ['combined', 'meter', 'calendar'];
const kWorkTypes = ['preventive', 'corrective', 'inspection'];
const kPriorities = ['low', 'medium', 'high', 'urgent'];

String _qty(double v) {
  final r = v.roundToDouble();
  final s = v == r ? r.toStringAsFixed(0) : v.toStringAsFixed(1);
  return s.replaceAllMapped(RegExp(r'^(\d+)(\d{3})'), (m) => '${m[1]},${m[2]}');
}

String _money(double v) => '\$${v.toStringAsFixed(2)}';

bool _canWork(AccessProvider a) => a.canCreate(FarmModule.inventory) || a.canEdit(FarmModule.inventory) || a.canCreate(FarmModule.feedNutrition);
bool _canPlan(AccessProvider a) => a.can(FarmModule.inventory, PermissionAction.approve) || a.can(FarmModule.feedNutrition, PermissionAction.approve);

Future<void> _say(BuildContext context, WriteResult r, String ok) async {
  if (!context.mounted) return;
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(r.success ? context.t(r.queued ? 'finSavedOffline' : ok) : (r.error ?? context.t('couldNotSave')))));
}

(String, FarmStatusLevel) _planStatus(BuildContext context, PlanStatus p) => switch (p.status) {
      'overdue' => (context.t('eqOverdue'), FarmStatusLevel.alert),
      'due' => (context.t('eqDue'), FarmStatusLevel.alert),
      'soon' => (context.t('eqSoon'), FarmStatusLevel.watch),
      _ => (context.t('eqOk'), FarmStatusLevel.good),
    };

String _planDetail(BuildContext context, PlanStatus p) {
  final parts = <String>[];
  final unit = p.meterUnit ?? '';
  if (p.meterOver != null && p.meterOver! > 0) {
    parts.add(context.t('eqMeterOver').replaceAll('{qty}', '${_qty(p.meterOver!)} $unit'));
  } else if (p.meterLeft != null) {
    parts.add(context.t('eqMeterLeft').replaceAll('{qty}', '${_qty(p.meterLeft!)} $unit'));
  }
  if (p.daysOver != null && p.daysOver! > 0) {
    parts.add(context.t('eqDaysOver').replaceAll('{days}', '${p.daysOver}'));
  } else if (p.daysLeft != null) {
    parts.add(context.t('eqDaysLeft').replaceAll('{days}', '${p.daysLeft}'));
  }
  return parts.join(' · ');
}

class EquipmentScreen extends StatefulWidget {
  const EquipmentScreen({super.key});

  @override
  State<EquipmentScreen> createState() => _EquipmentScreenState();
}

class _EquipmentScreenState extends State<EquipmentScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<MaintenanceProvider>().load();
    });
  }

  @override
  Widget build(BuildContext context) {
    final m = context.watch<MaintenanceProvider>();
    final access = context.watch<AccessProvider>();
    final canWork = _canWork(access);
    final attention = m.needingWork;
    return SingleChildScrollView(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        HeroBand(
          eyebrow: context.t('eqEyebrow'),
          title: context.t('eqTitle'),
          subtitle: context.t('eqSubtitle'),
          icon: FarmIcon.tractor,
          trailing: attention.where((p) => p.needsWork).isEmpty
              ? null
              : StatusPill(label: context.t('eqNeedWork').replaceAll('{n}', '${attention.where((p) => p.needsWork).length}'), level: FarmStatusLevel.alert),
          actions: [
            if (canWork)
              HeroAction(primary: true, icon: FarmIconMap.add, label: context.t('eqAddAsset'), onPressed: () => showAddAssetDialog(context)),
            if (canWork && m.assets.isNotEmpty)
              HeroAction(icon: FarmIcon.task, label: context.t('eqOpenWorkOrder'), onPressed: () => showWorkOrderDialog(context)),
          ],
        ),
        const SizedBox(height: FarmSpacing.md),
        SectionCard(
          key: const ValueKey('eq-due'),
          title: context.t('eqDueTitle'),
          subtitle: context.t('eqDueSubtitle'),
          child: attention.isEmpty
              ? Text(context.t('eqNothingDue'), style: FarmTypography.textTheme.bodySmall)
              : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [for (final p in attention) _DueRow(plan: p, canWork: canWork)]),
        ),
        const SizedBox(height: FarmSpacing.md),
        SectionCard(
          key: const ValueKey('eq-work-orders'),
          title: context.t('eqWorkOrdersTitle'),
          child: m.openWorkOrders.isEmpty
              ? Text(context.t('eqNoWorkOrders'), style: FarmTypography.textTheme.bodySmall)
              : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [for (final w in m.openWorkOrders) _WorkOrderRow(order: w, canWork: canWork, canAssign: _canPlan(access))]),
        ),
        const SizedBox(height: FarmSpacing.md),
        SectionCard(
          key: const ValueKey('eq-assets'),
          title: context.t('eqAssetsTitle'),
          child: m.assets.isEmpty
              ? Text(context.t('eqNoAssets'), style: FarmTypography.textTheme.bodySmall)
              : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [for (final a in m.assets) _AssetRow(asset: a)]),
        ),
      ]),
    );
  }
}

Widget _box({required Key key, required List<Widget> children}) => Container(
      key: key,
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
      decoration: BoxDecoration(color: FarmColors.stone, borderRadius: BorderRadius.circular(10), border: Border.all(color: FarmColors.border)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
    );

class _DueRow extends StatelessWidget {
  const _DueRow({required this.plan, required this.canWork});
  final PlanStatus plan;
  final bool canWork;

  @override
  Widget build(BuildContext context) {
    final p = plan;
    final (label, level) = _planStatus(context, p);
    return _box(key: ValueKey('eq-plan-${p.planId}'), children: [
      Row(children: [
        Expanded(child: Text('${p.title} · ${p.asset}', style: FarmTypography.textTheme.titleSmall)),
        StatusPill(label: label, level: level, dense: true),
      ]),
      Text(_planDetail(context, p), style: const TextStyle(fontSize: 12, color: FarmColors.muted)),
      if (canWork && p.openWorkOrderId == null)
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: TextButton(
            key: ValueKey('eq-plan-open-${p.planId}'),
            onPressed: () => showWorkOrderDialog(context, assetId: p.assetId, plan: p),
            child: Text(context.t('eqOpenWorkOrder')),
          ),
        )
      else if (p.openWorkOrderId != null)
        Text(context.t('eqWorkOrderOpen'), style: const TextStyle(fontSize: 12, color: FarmColors.olive)),
    ]);
  }
}

class _WorkOrderRow extends StatelessWidget {
  const _WorkOrderRow({required this.order, required this.canWork, this.canAssign = false});
  final WorkOrder order;
  final bool canWork;

  /// The manager gives the work to someone (the server checks it again).
  final bool canAssign;

  @override
  Widget build(BuildContext context) {
    final w = order;
    final provider = context.read<MaintenanceProvider>();
    return _box(key: ValueKey('eq-wo-${w.id}'), children: [
      Row(children: [
        Expanded(child: Text('${w.number} · ${w.asset} · ${context.t('eqWork_${w.workType}')}', style: FarmTypography.textTheme.titleSmall)),
        StatusPill(label: context.t('eqWoStatus_${w.status}'), level: w.status == 'in_progress' ? FarmStatusLevel.info : FarmStatusLevel.neutral, dense: true),
      ]),
      if (w.problem != null) Text(w.problem!, style: FarmTypography.textTheme.bodySmall),
      if (w.tookOutOfService) Text(context.t('eqOutOfServiceNow'), style: const TextStyle(fontSize: 12, color: FarmColors.warning)),
      if (w.assignedToName != null)
        Text(context.t('eqAssignedTo').replaceAll('{name}', w.assignedToName!), key: ValueKey('eq-wo-assigned-${w.id}'), style: const TextStyle(fontSize: 12)),
      for (final p in w.parts)
        Row(children: [
          Expanded(
            child: Text(
              '${p.name} × ${_qty(p.quantity)} ${p.unit}${p.returned ? ' · ${context.t('eqPartReturned')}' : p.cost == null ? ' · ${context.t('eqNoPrice')}' : ' · ${_money(p.cost!)}'}',
              style: TextStyle(fontSize: 12, decoration: p.returned ? TextDecoration.lineThrough : null, color: p.returned ? FarmColors.muted : null),
            ),
          ),
          if (canWork && w.isOpen && !p.returned)
            TextButton(
              key: ValueKey('eq-part-return-${p.id}'),
              onPressed: () async {
                final reason = await askReason(context, title: context.t('eqReturnTitle').replaceAll('{part}', p.name), label: context.t('eqReturnWhy'));
                if (reason == null || !context.mounted) return;
                await _say(context, await provider.returnPart(w.id, p.id, reason: reason), 'eqPartReturnedSaved');
              },
              child: Text(context.t('eqReturnPart')),
            ),
        ]),
      for (final l in w.labour)
        Text('${l.name}${l.hours != null ? ' · ${_qty(l.hours!)} h' : ''}${l.cost == null ? '' : ' · ${_money(l.cost!)}'}${l.expensed ? ' · ${context.t('eqInExpenses')}' : ''}',
            style: const TextStyle(fontSize: 12)),
      Text(context.t('eqCost').replaceAll('{parts}', _money(w.costs.parts)).replaceAll('{labour}', _money(w.costs.labour)).replaceAll('{total}', _money(w.costs.total)),
          style: const TextStyle(fontSize: 12, color: FarmColors.muted)),
      if (canWork)
        Wrap(spacing: 8, children: [
          if (w.status == 'open')
            TextButton(key: ValueKey('eq-wo-start-${w.id}'), onPressed: () async => _say(context, await provider.start(w.id), 'eqStarted'),
                child: Text(context.t('eqStart'))),
          TextButton(key: ValueKey('eq-wo-part-${w.id}'), onPressed: () => showPartDialog(context, w), child: Text(context.t('eqAddPart'))),
          TextButton(key: ValueKey('eq-wo-labour-${w.id}'), onPressed: () => showLabourDialog(context, w), child: Text(context.t('eqAddLabour'))),
          if (canAssign)
            TextButton(key: ValueKey('eq-wo-assign-${w.id}'), onPressed: () => showAssignDialog(context, w), child: Text(context.t('eqAssign'))),
          FilledButton.tonal(key: ValueKey('eq-wo-complete-${w.id}'), onPressed: () => showCompleteDialog(context, w), child: Text(context.t('eqComplete'))),
          TextButton(
            key: ValueKey('eq-wo-cancel-${w.id}'),
            onPressed: () async {
              final reason = await askReason(context, title: context.t('eqCancelTitle').replaceAll('{no}', w.number), label: context.t('eqCancelWhy'));
              if (reason == null || !context.mounted) return;
              await _say(context, await provider.cancel(w.id, reason: reason), 'eqCancelled');
            },
            child: Text(context.t('cancel')),
          ),
        ]),
    ]);
  }
}

class _AssetRow extends StatelessWidget {
  const _AssetRow({required this.asset});
  final FarmAsset asset;

  @override
  Widget build(BuildContext context) {
    final a = asset;
    final access = context.watch<AccessProvider>();
    return _box(key: ValueKey('eq-asset-${a.id}'), children: [
      Row(children: [
        Expanded(child: Text('${a.name} · ${context.t('eqType_${a.assetType}')}', style: FarmTypography.textTheme.titleSmall)),
        if (a.outOfService) StatusPill(label: context.t('eqOutOfService'), level: FarmStatusLevel.watch, dense: true),
      ]),
      if (a.manufacturer != null) Text([a.manufacturer, a.model].whereType<String>().join(' '), style: FarmTypography.textTheme.bodySmall),
      Wrap(spacing: 8, children: [
        TextButton(key: ValueKey('eq-asset-history-${a.id}'), onPressed: () => showAssetHistoryDialog(context, a), child: Text(context.t('eqHistory'))),
        if (_canWork(access))
          TextButton(key: ValueKey('eq-asset-meter-${a.id}'), onPressed: () => showMeterDialog(context, a), child: Text(context.t('eqAddMeter'))),
        if (_canPlan(access))
          TextButton(key: ValueKey('eq-asset-plan-${a.id}'), onPressed: () => showPlanDialog(context, a), child: Text(context.t('eqAddPlan'))),
      ]),
    ]);
  }
}

// ---------------------------------------------------------------- dialogs
abstract class _FormState<T extends StatefulWidget> extends State<T> {
  bool saving = false;
  String? error;

  Future<void> run(Future<WriteResult> Function() call, String ok) async {
    setState(() {
      saving = true;
      error = null;
    });
    final r = await call();
    if (!mounted) return;
    if (r.success) {
      Navigator.of(context).pop();
      await _say(context, r, ok);
      return;
    }
    setState(() {
      saving = false;
      error = r.error;
    });
  }

  void fail(String key) => setState(() => error = context.t(key));

  Widget shell({required String title, required List<Widget> children, required VoidCallback onSave, required Key saveKey}) => FarmFormDialog(
        title: Text(title),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          ...children,
          if (error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(error!, style: const TextStyle(color: FarmColors.danger))),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('cancel'))),
          FilledButton(key: saveKey, onPressed: saving ? null : onSave, child: Text(context.t('save'))),
        ],
      );
}

Future<void> showAddAssetDialog(BuildContext context) => showDialog<void>(context: context, builder: (_) => const _AssetDialog());

class _AssetDialog extends StatefulWidget {
  const _AssetDialog();

  @override
  State<_AssetDialog> createState() => _AssetDialogState();
}

class _AssetDialogState extends _FormState<_AssetDialog> {
  final _name = TextEditingController();
  final _maker = TextEditingController();
  String _type = 'tractor';

  @override
  void dispose() {
    _name.dispose();
    _maker.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => shell(
        title: context.t('eqAddAsset'),
        saveKey: const ValueKey('eq-asset-save'),
        onSave: () {
          if (_name.text.trim().isEmpty) return fail('eqNameIt');
          run(() => context.read<MaintenanceProvider>().addAsset(name: _name.text, assetType: _type, manufacturer: _maker.text), 'eqAssetSaved');
        },
        children: [
          TextField(key: const ValueKey('eq-asset-name'), controller: _name, decoration: InputDecoration(labelText: context.t('eqName'))),
          DropdownButtonFormField<String>(
            key: const ValueKey('eq-asset-type'),
            isExpanded: true,
            value: _type,
            decoration: InputDecoration(labelText: context.t('eqKind')),
            items: [for (final t in kAssetTypes) DropdownMenuItem(value: t, child: Text(context.t('eqType_$t')))],
            onChanged: (v) => setState(() => _type = v ?? _type),
          ),
          TextField(controller: _maker, decoration: InputDecoration(labelText: context.t('eqMaker'))),
        ],
      );
}

Future<void> showMeterDialog(BuildContext context, FarmAsset asset) => showDialog<void>(context: context, builder: (_) => _MeterDialog(asset: asset));

class _MeterDialog extends StatefulWidget {
  const _MeterDialog({required this.asset});
  final FarmAsset asset;

  @override
  State<_MeterDialog> createState() => _MeterDialogState();
}

class _MeterDialogState extends _FormState<_MeterDialog> {
  String _type = 'engine_hours';
  final _unit = TextEditingController(text: 'h');
  final _rollover = TextEditingController();

  static const _units = {'engine_hours': 'h', 'pump_hours': 'h', 'km': 'km', 'energy_kwh': 'kWh', 'cycles': 'cycles', 'other': ''};

  @override
  void dispose() {
    _unit.dispose();
    _rollover.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => shell(
        title: '${context.t('eqAddMeter')} · ${widget.asset.name}',
        saveKey: const ValueKey('eq-meter-save'),
        onSave: () {
          if (_unit.text.trim().isEmpty) return fail('eqUnitIt');
          run(() => context.read<MaintenanceProvider>().addMeter(widget.asset.id, meterType: _type, unit: _unit.text.trim(),
              rollover: parseLocalizedDouble(_rollover.text)), 'eqMeterSaved');
        },
        children: [
          DropdownButtonFormField<String>(
            key: const ValueKey('eq-meter-type'),
            isExpanded: true,
            value: _type,
            decoration: InputDecoration(labelText: context.t('eqMeterKind')),
            items: [for (final t in kMeterTypes) DropdownMenuItem(value: t, child: Text(context.t('eqMeter_$t')))],
            onChanged: (v) => setState(() {
              _type = v ?? _type;
              _unit.text = _units[_type] ?? _unit.text;
            }),
          ),
          TextField(controller: _unit, decoration: InputDecoration(labelText: context.t('unit'))),
          TextField(
            controller: _rollover,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: context.t('eqRollover'), helperText: context.t('eqRolloverHelp')),
          ),
        ],
      );
}

Future<void> showReadingDialog(BuildContext context, FarmAsset asset, AssetMeter meter) =>
    showDialog<void>(context: context, builder: (_) => _ReadingDialog(asset: asset, meter: meter));

class _ReadingDialog extends StatefulWidget {
  const _ReadingDialog({required this.asset, required this.meter});
  final FarmAsset asset;
  final AssetMeter meter;

  @override
  State<_ReadingDialog> createState() => _ReadingDialogState();
}

class _ReadingDialogState extends _FormState<_ReadingDialog> {
  final _value = TextEditingController();
  bool _rolled = false;

  @override
  void dispose() {
    _value.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final m = widget.meter;
    return shell(
      title: '${context.t('eqReading')} · ${widget.asset.name}',
      saveKey: const ValueKey('eq-reading-save'),
      onSave: () {
        final v = parseLocalizedDouble(_value.text);
        if (v == null || v < 0) return fail('eqEnterReading');
        run(() => context.read<MaintenanceProvider>().recordReading(m.id, value: v, rolledOver: _rolled), 'eqReadingSaved');
      },
      children: [
        if (m.latest != null)
          Text(context.t('eqLastReading').replaceAll('{qty}', '${_qty(m.latest!)} ${m.unit}'), style: FarmTypography.textTheme.bodySmall),
        TextField(
          key: const ValueKey('eq-reading-value'),
          controller: _value,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: '${context.t('eqMeter_${m.meterType}')} (${m.unit})'),
        ),
        if (m.rollover != null)
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            value: _rolled,
            onChanged: (v) => setState(() => _rolled = v ?? false),
            title: Text(context.t('eqRolledOver')),
          ),
      ],
    );
  }
}

Future<void> showPlanDialog(BuildContext context, FarmAsset asset) => showDialog<void>(context: context, builder: (_) => _PlanDialog(asset: asset));

class _PlanDialog extends StatefulWidget {
  const _PlanDialog({required this.asset});
  final FarmAsset asset;

  @override
  State<_PlanDialog> createState() => _PlanDialogState();
}

class _PlanDialogState extends _FormState<_PlanDialog> {
  final _title = TextEditingController();
  final _days = TextEditingController();
  final _meterQty = TextEditingController();
  final _instructions = TextEditingController();
  String _type = 'combined';
  String? _meterId;
  late final Future<AssetMaintenance?> _history = context.read<MaintenanceProvider>().history(widget.asset.id);

  @override
  void dispose() {
    for (final c in [_title, _days, _meterQty, _instructions]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<AssetMaintenance?>(
        future: _history,
        builder: (context, snap) {
          final meters = snap.data?.meters ?? const <AssetMeter>[];
          final usesDays = _type != 'meter';
          final usesMeter = _type != 'calendar';
          return shell(
            title: '${context.t('eqAddPlan')} · ${widget.asset.name}',
            saveKey: const ValueKey('eq-plan-save'),
            onSave: () {
              final days = parseLocalizedInt(_days.text);
              final qty = parseLocalizedDouble(_meterQty.text);
              if (_title.text.trim().isEmpty) return fail('eqPlanNameIt');
              if (usesDays && (days == null || days <= 0)) return fail('eqPlanDays');
              if (usesMeter && (_meterId == null || qty == null || qty <= 0)) return fail('eqPlanMeter');
              run(() => context.read<MaintenanceProvider>().addPlan(
                  assetId: widget.asset.id,
                  title: _title.text,
                  planType: _type,
                  intervalDays: usesDays ? days : null,
                  meterId: usesMeter ? _meterId : null,
                  intervalMeter: usesMeter ? qty : null,
                  instructions: _instructions.text), 'eqPlanSaved');
            },
            children: [
              TextField(key: const ValueKey('eq-plan-title'), controller: _title, decoration: InputDecoration(labelText: context.t('eqPlanTitle'))),
              DropdownButtonFormField<String>(
                key: const ValueKey('eq-plan-type'),
                isExpanded: true,
                value: _type,
                decoration: InputDecoration(labelText: context.t('eqPlanKind')),
                items: [for (final t in kPlanTypes) DropdownMenuItem(value: t, child: Text(context.t('eqPlan_$t')))],
                onChanged: (v) => setState(() => _type = v ?? _type),
              ),
              if (usesDays)
                TextField(
                  key: const ValueKey('eq-plan-days'),
                  controller: _days,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: context.t('eqEveryDays')),
                ),
              if (usesMeter) ...[
                DropdownButtonFormField<String>(
                  key: const ValueKey('eq-plan-meter'),
                  isExpanded: true,
                  value: _meterId,
                  decoration: InputDecoration(labelText: context.t('eqMeter')),
                  items: [for (final m in meters) DropdownMenuItem(value: m.id, child: Text('${context.t('eqMeter_${m.meterType}')} (${m.unit})'))],
                  onChanged: (v) => setState(() => _meterId = v),
                ),
                if (snap.connectionState == ConnectionState.done && meters.isEmpty)
                  Text(context.t('eqNoMeterYet'), style: const TextStyle(fontSize: 12, color: FarmColors.warning)),
                TextField(
                  key: const ValueKey('eq-plan-meter-qty'),
                  controller: _meterQty,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(labelText: context.t('eqEveryMeter')),
                ),
              ],
              TextField(controller: _instructions, maxLines: 2, decoration: InputDecoration(labelText: context.t('eqInstructions'))),
            ],
          );
        },
      );
}

Future<void> showWorkOrderDialog(BuildContext context, {String? assetId, PlanStatus? plan}) =>
    showDialog<void>(context: context, builder: (_) => _WorkOrderDialog(assetId: assetId, plan: plan));

class _WorkOrderDialog extends StatefulWidget {
  const _WorkOrderDialog({this.assetId, this.plan});
  final String? assetId;
  final PlanStatus? plan;

  @override
  State<_WorkOrderDialog> createState() => _WorkOrderDialogState();
}

class _WorkOrderDialogState extends _FormState<_WorkOrderDialog> {
  late String? _assetId = widget.assetId;
  late String _type = widget.plan != null ? 'preventive' : 'corrective';
  late String _priority = widget.plan?.status == 'overdue' ? 'high' : 'medium';
  final _problem = TextEditingController();
  bool _outOfService = false;

  @override
  void dispose() {
    _problem.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final assets = context.watch<MaintenanceProvider>().assets;
    return shell(
      title: widget.plan == null ? context.t('eqOpenWorkOrder') : '${context.t('eqOpenWorkOrder')} · ${widget.plan!.title}',
      saveKey: const ValueKey('eq-wo-save'),
      onSave: () {
        if (_assetId == null) return fail('eqPickAsset');
        run(() => context.read<MaintenanceProvider>().openWorkOrder(
            assetId: _assetId!, workType: _type, planId: widget.plan?.planId, priority: _priority, problem: _problem.text, takeOutOfService: _outOfService),
            'eqWorkOrderSaved');
      },
      children: [
        if (widget.assetId == null)
          DropdownButtonFormField<String>(
            key: const ValueKey('eq-wo-asset'),
            isExpanded: true,
            value: _assetId,
            decoration: InputDecoration(labelText: context.t('eqAsset')),
            items: [for (final a in assets) DropdownMenuItem(value: a.id, child: Text(a.name))],
            onChanged: (v) => setState(() => _assetId = v),
          ),
        Row(children: [
          Expanded(
            child: DropdownButtonFormField<String>(
              isExpanded: true,
              value: _type,
              decoration: InputDecoration(labelText: context.t('eqWorkKind')),
              items: [for (final t in kWorkTypes) DropdownMenuItem(value: t, child: Text(context.t('eqWork_$t')))],
              onChanged: widget.plan != null ? null : (v) => setState(() => _type = v ?? _type),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: DropdownButtonFormField<String>(
              key: const ValueKey('eq-wo-priority'),
              isExpanded: true,
              value: _priority,
              decoration: InputDecoration(labelText: context.t('eqPriority')),
              items: [for (final p in kPriorities) DropdownMenuItem(value: p, child: Text(context.t('eqPriority_$p')))],
              onChanged: (v) => setState(() => _priority = v ?? _priority),
            ),
          ),
        ]),
        TextField(key: const ValueKey('eq-wo-problem'), controller: _problem, maxLines: 2, decoration: InputDecoration(labelText: context.t('eqProblem'))),
        CheckboxListTile(
          key: const ValueKey('eq-wo-out'),
          contentPadding: EdgeInsets.zero,
          value: _outOfService,
          onChanged: (v) => setState(() => _outOfService = v ?? false),
          title: Text(context.t('eqTakeOutOfService')),
        ),
      ],
    );
  }
}

Future<void> showPartDialog(BuildContext context, WorkOrder order) => showDialog<void>(context: context, builder: (_) => _PartDialog(order: order));

class _PartDialog extends StatefulWidget {
  const _PartDialog({required this.order});
  final WorkOrder order;

  @override
  State<_PartDialog> createState() => _PartDialogState();
}

class _PartDialogState extends _FormState<_PartDialog> {
  String? _itemId;
  final _amount = TextEditingController();

  @override
  void dispose() {
    _amount.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final parts = context.watch<MaintenanceProvider>().parts;
    ({String id, String name, String unit, double inStock})? chosen;
    for (final p in parts) {
      if (p.id == _itemId) chosen = p;
    }
    return shell(
      title: '${context.t('eqAddPart')} · ${widget.order.number}',
      saveKey: const ValueKey('eq-part-save'),
      onSave: () {
        final q = parseLocalizedDouble(_amount.text);
        if (_itemId == null || q == null || q <= 0) return fail('eqEnterPart');
        run(() => context.read<MaintenanceProvider>().addPart(widget.order.id, itemId: _itemId!, quantity: q), 'eqPartSaved');
      },
      children: [
        if (parts.isEmpty) Text(context.t('eqNoParts'), style: const TextStyle(color: FarmColors.warning)),
        DropdownButtonFormField<String>(
          key: const ValueKey('eq-part-item'),
          isExpanded: true,
          value: _itemId,
          decoration: InputDecoration(
            labelText: context.t('eqPart'),
            helperText: chosen == null ? null : context.t('eqInStock').replaceAll('{qty}', '${_qty(chosen.inStock)} ${chosen.unit}'),
          ),
          items: [for (final p in parts) DropdownMenuItem(value: p.id, child: Text(p.name, overflow: TextOverflow.ellipsis))],
          onChanged: (v) => setState(() => _itemId = v),
        ),
        TextField(
          key: const ValueKey('eq-part-qty'),
          controller: _amount,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: context.t('eqQuantity')),
        ),
      ],
    );
  }
}

Future<void> showLabourDialog(BuildContext context, WorkOrder order) => showDialog<void>(context: context, builder: (_) => _LabourDialog(order: order));

class _LabourDialog extends StatefulWidget {
  const _LabourDialog({required this.order});
  final WorkOrder order;

  @override
  State<_LabourDialog> createState() => _LabourDialogState();
}

class _LabourDialogState extends _FormState<_LabourDialog> {
  bool _outside = false;
  bool _paidNow = false;
  final _who = TextEditingController();
  final _hours = TextEditingController();
  final _cost = TextEditingController();

  @override
  void dispose() {
    for (final c in [_who, _hours, _cost]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => shell(
        title: '${context.t('eqAddLabour')} · ${widget.order.number}',
        saveKey: const ValueKey('eq-labour-save'),
        onSave: () {
          if (_outside && _who.text.trim().isEmpty) return fail('eqWhoIt');
          final me = context.read<SessionController>().user?.id;
          run(() => context.read<MaintenanceProvider>().addLabour(widget.order.id,
              userId: _outside ? null : me, provider: _outside ? _who.text : null, hours: parseLocalizedDouble(_hours.text),
              cost: parseLocalizedDouble(_cost.text), paidNow: _outside && _paidNow), 'eqLabourSaved');
        },
        children: [
          SwitchListTile(
            key: const ValueKey('eq-labour-outside'),
            contentPadding: EdgeInsets.zero,
            value: _outside,
            onChanged: (v) => setState(() => _outside = v),
            title: Text(context.t('eqOutsideMechanic')),
            subtitle: Text(context.t(_outside ? 'eqOutsideHelp' : 'eqDoneByMe')),
          ),
          if (_outside) TextField(key: const ValueKey('eq-labour-who'), controller: _who, decoration: InputDecoration(labelText: context.t('eqWho'))),
          Row(children: [
            Expanded(
              child: TextField(
                key: const ValueKey('eq-labour-hours'),
                controller: _hours,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: context.t('eqHours')),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: TextField(
                key: const ValueKey('eq-labour-cost'),
                controller: _cost,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: context.t('eqLabourCost'), helperText: context.t('eqLabourCostHelp')),
              ),
            ),
          ]),
          if (_outside)
            SwitchListTile(
              key: const ValueKey('eq-labour-paid'),
              contentPadding: EdgeInsets.zero,
              value: _paidNow,
              onChanged: (v) => setState(() => _paidNow = v),
              title: Text(context.t('eqPaidNow')),
              subtitle: Text(context.t(_paidNow ? 'eqPaidNowHelp' : 'eqOwedHelp')),
            ),
        ],
      );
}

Future<void> showAssignDialog(BuildContext context, WorkOrder order) => showDialog<void>(context: context, builder: (_) => _AssignDialog(order: order));

/// The manager gives the work to someone: the server makes it their task
/// (on their Tasks and My Day), and closes it when the work order is done.
class _AssignDialog extends StatefulWidget {
  const _AssignDialog({required this.order});
  final WorkOrder order;

  @override
  State<_AssignDialog> createState() => _AssignDialogState();
}

class _AssignDialogState extends _FormState<_AssignDialog> {
  late String? _userId = widget.order.assignedTo;
  List<UserProfile>? _people;

  @override
  void initState() {
    super.initState();
    context.read<MaintenanceProvider>().people().then((p) {
      if (mounted) setState(() => _people = p);
    });
  }

  @override
  Widget build(BuildContext context) {
    final people = _people;
    return shell(
      title: '${context.t('eqAssign')} · ${widget.order.number}',
      saveKey: const ValueKey('eq-assign-save'),
      onSave: () {
        if (_userId == null) return fail('eqChoosePerson');
        run(() => context.read<MaintenanceProvider>().assign(widget.order.id, _userId!), 'eqAssigned');
      },
      children: [
        if (people == null)
          const Center(child: Padding(padding: EdgeInsets.all(12), child: CircularProgressIndicator()))
        else if (people.isEmpty)
          Text(context.t('eqNoPeople'), style: const TextStyle(color: FarmColors.warning))
        else
          DropdownButtonFormField<String>(
            key: const ValueKey('eq-assign-person'),
            isExpanded: true,
            value: people.any((p) => p.id == _userId) ? _userId : null,
            decoration: InputDecoration(labelText: context.t('eqAssignWho'), helperText: context.t('eqAssignHelp')),
            items: [for (final p in people) DropdownMenuItem(value: p.id, child: Text(p.name, overflow: TextOverflow.ellipsis))],
            onChanged: (v) => setState(() => _userId = v),
          ),
      ],
    );
  }
}

Future<void> showCompleteDialog(BuildContext context, WorkOrder order) => showDialog<void>(context: context, builder: (_) => _CompleteDialog(order: order));

class _CompleteDialog extends StatefulWidget {
  const _CompleteDialog({required this.order});
  final WorkOrder order;

  @override
  State<_CompleteDialog> createState() => _CompleteDialogState();
}

class _CompleteDialogState extends _FormState<_CompleteDialog> {
  final _resolution = TextEditingController();
  final _downtime = TextEditingController();
  final _meter = TextEditingController();

  @override
  void dispose() {
    for (final c in [_resolution, _downtime, _meter]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => shell(
        title: '${context.t('eqComplete')} · ${widget.order.number}',
        saveKey: const ValueKey('eq-complete-save'),
        onSave: () => run(() => context.read<MaintenanceProvider>().complete(widget.order.id, resolution: _resolution.text,
            downtimeMinutes: parseLocalizedInt(_downtime.text), meterReading: parseLocalizedDouble(_meter.text)), 'eqCompleted'),
        children: [
          TextField(key: const ValueKey('eq-complete-resolution'), controller: _resolution, maxLines: 2, decoration: InputDecoration(labelText: context.t('eqResolution'))),
          Row(children: [
            Expanded(
              child: TextField(
                key: const ValueKey('eq-complete-downtime'),
                controller: _downtime,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: context.t('eqDowntime')),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: TextField(
                key: const ValueKey('eq-complete-meter'),
                controller: _meter,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: context.t('eqMeterNow'), helperText: context.t('eqMeterNowHelp')),
              ),
            ),
          ]),
        ],
      );
}

Future<void> showAssetHistoryDialog(BuildContext context, FarmAsset asset) =>
    showDialog<void>(context: context, builder: (_) => _HistoryDialog(asset: asset));

class _HistoryDialog extends StatelessWidget {
  const _HistoryDialog({required this.asset});
  final FarmAsset asset;

  @override
  Widget build(BuildContext context) {
    final canWork = _canWork(context.watch<AccessProvider>());
    return FarmFormDialog(
      title: Text(asset.name),
      content: FutureBuilder<AssetMaintenance?>(
        future: context.read<MaintenanceProvider>().history(asset.id),
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()));
          final h = snap.data;
          if (h == null) return Text(context.t('eqHistoryOffline'), style: FarmTypography.textTheme.bodySmall);
          return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(
              key: const ValueKey('eq-history-totals'),
              context
                  .t('eqTotals')
                  .replaceAll('{n}', '${h.workOrdersDone}')
                  .replaceAll('{cost}', _money(h.cost))
                  .replaceAll('{hours}', (h.downtimeMinutes / 60).toStringAsFixed(1)),
              style: FarmTypography.textTheme.titleSmall,
            ),
            const SizedBox(height: 8),
            for (final m in h.meters)
              Row(children: [
                Expanded(
                  child: Text('${context.t('eqMeter_${m.meterType}')}: ${m.latest == null ? '—' : '${_qty(m.latest!)} ${m.unit}'}',
                      style: FarmTypography.textTheme.bodySmall),
                ),
                if (canWork)
                  TextButton(key: ValueKey('eq-read-${m.id}'), onPressed: () => showReadingDialog(context, asset, m), child: Text(context.t('eqReading'))),
              ]),
            for (final p in h.plans) Text('${p.title} · ${_planDetail(context, p)}', style: FarmTypography.textTheme.bodySmall),
            const Divider(height: 16, color: FarmColors.border),
            if (h.workOrders.isEmpty) Text(context.t('eqNoHistory'), style: FarmTypography.textTheme.bodySmall),
            for (final w in h.workOrders)
              Text('${w.number} · ${context.t('eqWork_${w.workType}')} · ${context.t('eqWoStatus_${w.status}')} · ${_money(w.costs.total)}'
                  '${w.downtimeMinutes != null ? ' · ${w.downtimeMinutes} min' : ''}', style: FarmTypography.textTheme.bodySmall),
          ]);
        },
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('close')))],
    );
  }
}
