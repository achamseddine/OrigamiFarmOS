import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../domain/entities/access.dart';
import '../../providers/access_provider.dart';
import '../../providers/intelligence_provider.dart';
import '../../sync/sync_controller.dart';
import 'ask_screen.dart';
import 'insight_card.dart';

/// Origami Intelligence on a module's or an animal's own page: the few
/// findings that matter there, how old they are, and a way to ask about
/// them. Shown only when there is something to say; never blocks the page.
class IntelligencePanel extends StatefulWidget {
  const IntelligencePanel({super.key, required this.what, required this.contextType, this.contextId, this.limit = 3});

  /// `milk`, `feed` or `animal/<id>`.
  final String what;
  final String contextType;
  final String? contextId;
  final int limit;

  @override
  State<IntelligencePanel> createState() => _IntelligencePanelState();
}

class _IntelligencePanelState extends State<IntelligencePanel> {
  Future<Map<String, dynamic>?>? _future;

  @override
  void initState() {
    super.initState();
    _future = context.read<IntelligenceProvider>().context(widget.what);
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>?>(
      future: _future,
      builder: (context, snap) {
        final body = snap.data;
        final items = [for (final i in (body?['insights'] as List? ?? const [])) Map<String, dynamic>.from(i as Map)];
        final shown = items.where((i) => i['severity'] != 'info').take(widget.limit).toList();
        if (body == null || shown.isEmpty) return const SizedBox.shrink();
        final full = body['audience'] == 'manager';
        return Padding(
          padding: const EdgeInsets.only(top: 12),
          child: SectionCard(
            title: context.t('aiTitle'),
            subtitle: freshness(context, body),
            child: Column(
              key: ValueKey('ai-panel-${widget.contextType}'),
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final i in shown) InsightCard(insight: i, full: full),
                if (context.read<AccessProvider>().canView(FarmModule.aiIntelligence))
                Align(
                  alignment: AlignmentDirectional.centerEnd,
                  child: TextButton(
                    key: ValueKey('ai-ask-${widget.contextType}'),
                    onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                        builder: (_) => AskOrigamiScreen(contextType: widget.contextType, contextId: widget.contextId))),
                    child: Text(context.t('aiAskAbout')),
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

/// "Updated 5 min ago", or, offline, that it may be out of date; and the
/// records still on this tablet that no analysis has seen.
String freshness(BuildContext context, Map<String, dynamic> payload) {
  final online = context.read<IntelligenceProvider>().online;
  final age = ageText(context, ageOf(payload));
  final pending = context.read<SyncController>().pendingCount;
  final parts = [
    (online ? context.t('aiUpdated') : context.t('aiStale')).replaceAll('{age}', age),
    if (pending > 0) context.t('aiPending').replaceAll('{n}', '$pending'),
  ];
  return parts.join(' ');
}

/// The muted line under a heading.
Widget mutedLine(String text, {Key? key}) =>
    Text(text, key: key, style: FarmTypography.textTheme.bodySmall?.copyWith(color: FarmColors.muted));
