/// A photo of an animal (master prompt Package 10; ADR-009), as the farm
/// server answers it: its signed links (relative to the server), sizes and
/// whether it is the animal's primary photo.
class AnimalPhoto {
  const AnimalPhoto({
    required this.id,
    required this.animalId,
    required this.isPrimary,
    required this.url,
    required this.thumbUrl,
    this.caption,
    this.takenAt,
    this.uploadedByName,
    this.width,
    this.height,
  });

  final String id;
  final String animalId;
  final bool isPrimary;
  final String? url;
  final String? thumbUrl;
  final String? caption;
  final DateTime? takenAt;
  final String? uploadedByName;
  final int? width;
  final int? height;

  factory AnimalPhoto.fromJson(Map<String, dynamic> j) => AnimalPhoto(
        id: '${j['id']}',
        animalId: '${j['animal_id']}',
        isPrimary: j['is_primary'] == true,
        url: j['url'] as String?,
        thumbUrl: j['thumb_url'] as String?,
        caption: j['caption'] as String?,
        takenAt: j['taken_at'] == null ? null : DateTime.tryParse('${j['taken_at']}'),
        uploadedByName: j['uploaded_by_name'] as String?,
        width: (j['width'] as num?)?.toInt(),
        height: (j['height'] as num?)?.toInt(),
      );
}
