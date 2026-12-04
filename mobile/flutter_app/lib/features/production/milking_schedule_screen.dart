import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../api/api_client.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/ux_blocks.dart';
import '../../providers/intelligence_provider.dart';
import '../../providers/livestock_provider.dart';

/// The milkings the farm, or a group, is milked at, from a date (v0.8.31).
///
/// A cow-day is complete only when every milking of the schedule in force
/// that day is recorded for her: a missed evening never makes a whole day.
/// Without a schedule the server reads the routine from the records and
/// marks every figure that rests on it provisional. Setting a schedule is a
/// manager's setting, checked and audited by the server; it never touches a
/// milk record, and the days before it keep the schedule they had.
class MilkingScheduleScreen extends StatefulWidget {
  const MilkingScheduleScreen({super.key});

  static const sessions = ['morning', 'midday', 'evening'];

  @override
  State<MilkingScheduleScreen> createState() => _MilkingScheduleScreenState();
}

class _MilkingScheduleScreenState extends State<MilkingScheduleScreen> {
  List<Map<String, dynamic>> _rows = const [];
  bool _loading = true;
  bool _busy = false;
  String? _error;
  String? _saved;
  final Set<String> _sessions = {'morning', 'evening'};
  DateTime _from = DateTime.now();
  String? _groupId;
  final _note = TextEditingController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final livestock = context.read<LivestockProvider>();
      if (livestock.groups.isEmpty) livestock.load();
      _load();
    });
  }

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final body = await context.read<IntelligenceProvider>().milkingSchedules();
      if (mounted) {
        setState(() {
          _rows = [for (final r in (body['schedules'] as List? ?? const [])) Map<String, dynamic>.from(r as Map)];
          _error = null;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String _label(String s) => context.t('session${s[0].toUpperCase()}${s.substring(1)}');

  String _day(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  Future<void> _save() async {
    if (_sessions.isEmpty) {
      setState(() => _error = context.t('msNeedOne'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _saved = null;
    });
    try {
      final ordered = [for (final s in MilkingScheduleScreen.sessions) if (_sessions.contains(s)) s];
      await context.read<IntelligenceProvider>().setMilkingSchedule(ordered, _from, groupId: _groupId, note: _note.text);
      if (mounted) setState(() => _saved = context.t('msSaved'));
      await _load();
    } on ApiException catch (e) {
      // 403: not the manager; 409: a schedule already starts on or after that day — the server's words.
      if (mounted) setState(() => _error = e.statusCode == 0 ? context.t('aiOffline') : e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _end(Map<String, dynamic> row) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<IntelligenceProvider>().endMilkingSchedule('${row['id']}', DateTime.now());
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final online = context.watch<IntelligenceProvider>().online;
    final groups = context.watch<LivestockProvider>().groups.where((g) => g.status != 'closed' && g.status != 'archived').toList();
    final small = FarmTypography.textTheme.bodySmall;
    return Scaffold(
      appBar: AppBar(title: Text(context.t('msTitle'))),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(FarmSpacing.md), children: [
          NoticeBanner(tone: NoticeTone.info, text: context.t('msHelp')),
          if (!online) ...[
            const SizedBox(height: FarmSpacing.sm),
            NoticeBanner(tone: NoticeTone.info, text: context.t('aiOffline')),
          ],
          const SizedBox(height: FarmSpacing.md),
          SectionCard(
            title: context.t('msInForce'),
            child: Column(key: const ValueKey('ms-list'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              if (_loading && _rows.isEmpty) const Center(child: CircularProgressIndicator()),
              if (!_loading && _rows.isEmpty) Text(context.t('msNone'), key: const ValueKey('ms-none')),
              for (final r in _rows)
                Padding(
                  key: ValueKey('ms-row-${r['id']}'),
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Row(children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(
                            '${r['group_name'] ?? r['group_id'] ?? context.t('msFarm')}: '
                            '${[for (final s in (r['sessions'] as List? ?? const [])) _label('$s')].join(', ')}',
                            style: FarmTypography.textTheme.bodyMedium),
                        Text(
                            context
                                .t(r['effective_to'] == null ? 'msFromOpen' : 'msFromTo')
                                .replaceAll('{from}', '${r['effective_from']}')
                                .replaceAll('{to}', '${r['effective_to']}'),
                            style: small?.copyWith(color: FarmColors.muted)),
                      ]),
                    ),
                    if (r['group_id'] != null && r['effective_to'] == null)
                      TextButton(
                        key: ValueKey('ms-end-${r['id']}'),
                        onPressed: !online || _busy ? null : () => _end(r),
                        child: Text(context.t('msEnd')),
                      ),
                  ]),
                ),
            ]),
          ),
          const SizedBox(height: FarmSpacing.md),
          SectionCard(
            title: context.t('msSet'),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              DropdownButtonFormField<String>(
                key: const ValueKey('ms-group'),
                initialValue: _groupId ?? '',
                isExpanded: true,
                decoration: InputDecoration(labelText: context.t('msWho')),
                items: [
                  DropdownMenuItem(value: '', child: Text(context.t('msFarm'))),
                  for (final g in groups) DropdownMenuItem(value: g.id, child: Text(g.name, overflow: TextOverflow.ellipsis)),
                ],
                onChanged: (v) => setState(() => _groupId = (v == null || v.isEmpty) ? null : v),
              ),
              const SizedBox(height: FarmSpacing.sm),
              Wrap(spacing: FarmSpacing.sm, children: [
                for (final s in MilkingScheduleScreen.sessions)
                  FilterChip(
                    key: ValueKey('ms-session-$s'),
                    label: Text(_label(s)),
                    selected: _sessions.contains(s),
                    onSelected: (on) => setState(() => on ? _sessions.add(s) : _sessions.remove(s)),
                  ),
              ]),
              const SizedBox(height: FarmSpacing.sm),
              Row(children: [
                Expanded(child: Text(context.t('msFrom').replaceAll('{date}', _day(_from)))),
                TextButton(
                  key: const ValueKey('ms-date'),
                  onPressed: () async {
                    final now = DateTime.now();
                    final p = await showDatePicker(
                        context: context, initialDate: _from, firstDate: DateTime(2020), lastDate: now.add(const Duration(days: 366)));
                    if (p != null) setState(() => _from = p);
                  },
                  child: Text(context.t('msPickDate')),
                ),
              ]),
              TextField(controller: _note, maxLength: 500, decoration: InputDecoration(labelText: context.t('msNote'))),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: FarmSpacing.sm),
                  child: NoticeBanner(key: const ValueKey('ms-error'), tone: NoticeTone.danger, text: _error!),
                ),
              if (_saved != null)
                Padding(padding: const EdgeInsets.only(bottom: FarmSpacing.sm), child: Text(_saved!, key: const ValueKey('ms-saved'))),
              FilledButton(
                key: const ValueKey('ms-save'),
                onPressed: !online || _busy ? null : _save,
                child: Text(context.t('msSave')),
              ),
            ]),
          ),
          const SizedBox(height: FarmSpacing.lg),
        ]),
      ),
    );
  }
}
