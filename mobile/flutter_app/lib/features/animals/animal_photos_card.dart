import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../../api/api_client.dart' show WriteResult;
import '../../core/i18n/strings.dart';
import '../../core/theme/colors.dart';
import '../../core/theme/spacing.dart';
import '../../core/theme/typography.dart';
import '../../core/widgets/form_dialog.dart';
import '../../core/widgets/section_card.dart';
import '../../core/widgets/status_pill.dart';
import '../../domain/entities/access.dart';
import '../../domain/entities/animal.dart';
import '../../domain/entities/animal_photo.dart';
import '../../providers/access_provider.dart';
import '../../providers/animal_photos_provider.dart';
import '../../providers/animals_provider.dart';
import '../health/pharmacy_tab.dart' show askReason;

/// Takes a photo: from the camera or the gallery, at most 1,600 px (the
/// server re-encodes it anyway, ADR-009). Replaced in tests.
typedef PhotoPicker = Future<Uint8List?> Function({required bool camera});

Future<Uint8List?> pickWithImagePicker({required bool camera}) async {
  final file = await ImagePicker().pickImage(
    source: camera ? ImageSource.camera : ImageSource.gallery,
    maxWidth: 1600,
    maxHeight: 1600,
    imageQuality: 85,
  );
  return file?.readAsBytes();
}

/// An animal's photos on its page (master prompt Package 10): the main one
/// first, the others after, the ones taken here waiting for the server, and
/// for whoever looks after the animals, *Take a photo* and *From the
/// gallery*. The same card on the tablet and in the browser.
class AnimalPhotosCard extends StatefulWidget {
  const AnimalPhotosCard({super.key, required this.animal});
  final Animal animal;

  /// The picker the card uses (the device's camera or gallery).
  static PhotoPicker picker = pickWithImagePicker;

  @override
  State<AnimalPhotosCard> createState() => _AnimalPhotosCardState();
}

class _AnimalPhotosCardState extends State<AnimalPhotosCard> {
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AnimalPhotosProvider>().load(widget.animal.id);
    });
  }

  Future<void> _take({required bool camera}) async {
    Uint8List? bytes;
    try {
      bytes = await AnimalPhotosCard.picker(camera: camera);
    } on PlatformException catch (e) {
      if (!mounted) return;
      final key = e.code.contains('camera_access') || e.code.contains('denied') ? 'phCameraDenied' : 'phCouldNotOpen';
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.t(key))));
      return;
    }
    if (bytes == null || !mounted) return;
    setState(() => _busy = true);
    final r = await context.read<AnimalPhotosProvider>().upload(widget.animal.id, bytes);
    if (!mounted) return;
    setState(() => _busy = false);
    await _said(r, 'phSaved');
  }

  Future<void> _said(WriteResult r, String ok) async {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(r.success ? context.t(r.queued ? 'phWaiting' : ok) : (r.error ?? context.t('couldNotSave')))));
    // The main photo shows on every list of animals: refresh them.
    if (r.success && !r.queued) await context.read<AnimalsProvider>().load().catchError((_) {});
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<AnimalPhotosProvider>();
    final access = context.watch<AccessProvider>();
    final canTake = access.canCreate(FarmModule.animals) || access.canEdit(FarmModule.animals);
    final photos = provider.photosOf(widget.animal.id);
    final waiting = provider.waitingFor(widget.animal.id);
    return SectionCard(
      key: const ValueKey('animal-photos'),
      title: context.t('phTitle'),
      subtitle: context.t('phSubtitle'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (photos.isEmpty && waiting.isEmpty) Text(context.t('phNone'), style: FarmTypography.textTheme.bodySmall),
        if (photos.isNotEmpty || waiting.isNotEmpty)
          SizedBox(
            height: 112,
            child: ListView(scrollDirection: Axis.horizontal, children: [
              for (final p in photos)
                Padding(
                  padding: const EdgeInsetsDirectional.only(end: 8),
                  child: InkWell(
                    key: ValueKey('ph-${p.id}'),
                    onTap: () => showPhotoViewer(context, widget.animal, p, canEdit: canTake),
                    borderRadius: BorderRadius.circular(FarmRadii.sm),
                    child: Stack(children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(FarmRadii.sm),
                        child: SizedBox(
                          width: 112,
                          height: 112,
                          child: p.thumbUrl == null
                              ? const ColoredBox(color: FarmColors.mist)
                              : Image.network(provider.resolve(p.thumbUrl!), headers: provider.imageHeaders, fit: BoxFit.cover,
                                  errorBuilder: (_, __, ___) => const ColoredBox(color: FarmColors.mist)),
                        ),
                      ),
                      if (p.isPrimary)
                        PositionedDirectional(
                          top: 4,
                          start: 4,
                          child: StatusPill(label: context.t('phMain'), level: FarmStatusLevel.good, dense: true),
                        ),
                    ]),
                  ),
                ),
              for (var i = 0; i < waiting.length; i++)
                Padding(
                  padding: const EdgeInsetsDirectional.only(end: 8),
                  child: Stack(children: [
                    ClipRRect(
                      key: ValueKey('ph-waiting-$i'),
                      borderRadius: BorderRadius.circular(FarmRadii.sm),
                      child: SizedBox(width: 112, height: 112, child: Image.memory(waiting[i], fit: BoxFit.cover,
                          errorBuilder: (_, __, ___) => const ColoredBox(color: FarmColors.mist))),
                    ),
                    PositionedDirectional(
                      bottom: 4,
                      start: 4,
                      child: StatusPill(label: context.t('phWaitingShort'), level: FarmStatusLevel.neutral, dense: true),
                    ),
                  ]),
                ),
            ]),
          ),
        if (canTake) ...[
          const SizedBox(height: FarmSpacing.sm),
          Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(
              key: const ValueKey('ph-camera'),
              onPressed: _busy ? null : () => _take(camera: true),
              icon: const Icon(Icons.photo_camera_outlined, size: 17),
              label: Text(context.t('phTake')),
            ),
            OutlinedButton.icon(
              key: const ValueKey('ph-gallery'),
              onPressed: _busy ? null : () => _take(camera: false),
              icon: const Icon(Icons.photo_library_outlined, size: 17),
              label: Text(context.t('phGallery')),
            ),
          ]),
        ],
      ]),
    );
  }
}

Future<void> showPhotoViewer(BuildContext context, Animal animal, AnimalPhoto photo, {required bool canEdit}) =>
    showDialog<void>(context: context, builder: (_) => _PhotoViewer(animal: animal, photo: photo, canEdit: canEdit));

class _PhotoViewer extends StatelessWidget {
  const _PhotoViewer({required this.animal, required this.photo, required this.canEdit});
  final Animal animal;
  final AnimalPhoto photo;
  final bool canEdit;

  Future<void> _done(BuildContext context, WriteResult r, String ok) async {
    if (!context.mounted) return;
    Navigator.of(context).pop();
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(r.success ? context.t(r.queued ? 'phWaiting' : ok) : (r.error ?? context.t('couldNotSave')))));
    if (r.success && !r.queued) await context.read<AnimalsProvider>().load().catchError((_) {});
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.read<AnimalPhotosProvider>();
    final taken = photo.takenAt?.toLocal();
    return FarmFormDialog(
      title: Text(animal.name),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (photo.url != null)
          ClipRRect(
            borderRadius: BorderRadius.circular(FarmRadii.sm),
            child: Image.network(provider.resolve(photo.url!), headers: provider.imageHeaders, fit: BoxFit.contain,
                errorBuilder: (_, __, ___) => Padding(padding: const EdgeInsets.all(24), child: Text(context.t('phNotLoaded')))),
          ),
        const SizedBox(height: 8),
        Text(
          [
            if (taken != null) '${taken.day}/${taken.month}/${taken.year}',
            if (photo.uploadedByName != null) photo.uploadedByName!,
            if (photo.caption != null) photo.caption!,
          ].join(' · '),
          style: FarmTypography.textTheme.bodySmall,
        ),
      ]),
      actions: [
        if (canEdit && !photo.isPrimary)
          TextButton(
            key: const ValueKey('ph-make-main'),
            onPressed: () async => _done(context, await provider.makePrimary(photo), 'phMainSaved'),
            child: Text(context.t('phMakeMain')),
          ),
        if (canEdit)
          TextButton(
            key: const ValueKey('ph-remove'),
            onPressed: () async {
              final reason = await askReason(context, title: context.t('phRemoveTitle'), label: context.t('phRemoveWhy'));
              if (reason == null || !context.mounted) return;
              await _done(context, await provider.remove(photo, reason: reason), 'phRemoved');
            },
            child: Text(context.t('phRemove')),
          ),
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('close'))),
      ],
    );
  }
}
