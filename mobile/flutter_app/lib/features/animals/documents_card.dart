import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/section_card.dart';
import '../../providers/access_provider.dart';
import '../../providers/animal_photos_provider.dart';
import '../../providers/animals_provider.dart';
import 'animal_photos_card.dart' show PhotoPicker, pickWithImagePicker;

/// Documents of a record (vision gap W7): the vet's report, a certificate, a
/// delivery note — photographed on the tablet (camera or gallery) or sent as
/// a PDF from the web. The server keeps a photographed page without its
/// camera metadata; a document is removed by a manager with a reason, never
/// deleted.
class DocumentsCard extends StatefulWidget {
  const DocumentsCard({super.key, required this.entityType, required this.entityId, required this.moduleCode, this.picker = pickWithImagePicker});

  final String entityType;
  final String entityId;
  final String moduleCode;
  final PhotoPicker picker;

  @override
  State<DocumentsCard> createState() => _DocumentsCardState();
}

class _DocumentsCardState extends State<DocumentsCard> {
  late Future<List<Map<String, dynamic>>> _future = _load();

  Future<List<Map<String, dynamic>>> _load() => context.read<AnimalsProvider>().documents(widget.entityType, widget.entityId);

  Future<void> _add({required bool camera}) async {
    final Uint8List? bytes = await widget.picker(camera: camera);
    if (bytes == null || !mounted) return;
    final title = TextEditingController();
    String docType = 'vet_report';
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setLocal) => AlertDialog(
          title: Text(dialogContext.t('docAdd')),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(key: const ValueKey('doc-title'), controller: title, autofocus: true, decoration: InputDecoration(labelText: dialogContext.t('docTitle'))),
            DropdownButtonFormField<String>(
              key: const ValueKey('doc-type'),
              value: docType,
              decoration: InputDecoration(labelText: dialogContext.t('docType')),
              items: [
                for (final t in const ['vet_report', 'certificate', 'lab_report', 'invoice', 'receipt', 'delivery_note', 'other'])
                  DropdownMenuItem(value: t, child: Text(dialogContext.t('docType_$t'))),
              ],
              onChanged: (v) => setLocal(() => docType = v ?? docType),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.of(dialogContext).pop(false), child: Text(dialogContext.t('cancel'))),
            FilledButton(key: const ValueKey('doc-save'), onPressed: () => Navigator.of(dialogContext).pop(true), child: Text(dialogContext.t('save'))),
          ],
        ),
      ),
    );
    if (ok != true || title.text.trim().isEmpty || !mounted) return;
    final result = await context.read<AnimalsProvider>().addDocument(
        entityType: widget.entityType, entityId: widget.entityId, docType: docType, title: title.text.trim(), dataBase64: base64Encode(bytes));
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(result.success ? context.t(result.queued ? 'priorityActionQueued' : 'priorityActionSaved') : (result.error ?? 'Could not save')),
    ));
    setState(() => _future = _load());
  }

  void _view(Map<String, dynamic> d) {
    if (d['content_type'] != 'image/jpeg' || d['file_url'] == null) return;
    final photos = context.read<AnimalPhotosProvider>();
    showDialog<void>(
      context: context,
      builder: (dialogContext) => Dialog(
        child: InteractiveViewer(child: Image.network(photos.resolve('${d['file_url']}'), headers: photos.imageHeaders, fit: BoxFit.contain)),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final canAdd = context.watch<AccessProvider>().canCreate(widget.moduleCode);
    final small = FarmTypography.textTheme.bodySmall;
    return FutureBuilder<List<Map<String, dynamic>>>(
      future: _future,
      builder: (context, snap) {
        final docs = snap.data ?? const [];
        if (docs.isEmpty && !canAdd) return const SizedBox.shrink();
        return Padding(
          padding: const EdgeInsets.only(top: 12),
          child: SectionCard(
            title: context.t('docTitleCard'),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (docs.isEmpty) Text(context.t('docNone'), style: small),
              for (final d in docs)
                // Its own Material: the card's white box would hide the row's ink.
                Material(
                  type: MaterialType.transparency,
                  child: ListTile(
                    key: ValueKey('doc-${d['id']}'),
                    contentPadding: EdgeInsets.zero,
                    dense: true,
                    leading: Icon(d['content_type'] == 'application/pdf' ? Icons.picture_as_pdf_outlined : Icons.image_outlined, color: FarmColors.muted),
                    title: Text('${d['title']}'),
                    subtitle: Text('${context.t('docType_${d['doc_type']}')} · ${'${d['created_at'] ?? ''}'.split('T').first}'
                        '${d['content_type'] == 'application/pdf' ? ' · ${context.t('docPdfWeb')}' : ''}'),
                    onTap: () => _view(d),
                  ),
                ),
              if (canAdd)
                Wrap(spacing: 8, children: [
                  OutlinedButton.icon(key: const ValueKey('doc-camera'), onPressed: () => _add(camera: true), icon: const Icon(Icons.photo_camera_outlined, size: 18),
                      label: Text(context.t('docPhotograph'))),
                  OutlinedButton.icon(onPressed: () => _add(camera: false), icon: const Icon(Icons.photo_library_outlined, size: 18),
                      label: Text(context.t('docFromGallery'))),
                ]),
            ]),
          ),
        );
      },
    );
  }
}
