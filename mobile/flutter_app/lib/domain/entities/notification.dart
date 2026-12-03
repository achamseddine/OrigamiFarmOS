/// Notification bell + Today's Priorities items (backend
/// `app/schemas/notifications.py`).
///
/// Both carry `entityType`/`entityId`: that pair is what turns a card into
/// a working link. "A displayed alert must navigate to the object that
/// caused it" — `features/navigation/entity_router.dart` does the opening.
library;

class FarmNotification {
  const FarmNotification({
    required this.id,
    required this.moduleCode,
    required this.notificationType,
    required this.title,
    this.description,
    required this.priority,
    this.entityType,
    this.entityId,
    this.readAt,
    required this.createdAt,
  });

  final String id;
  final String moduleCode;
  final String notificationType;
  final String title;
  final String? description;
  final String priority; // critical | high | medium | low | info
  final String? entityType;
  final String? entityId;
  final DateTime? readAt;
  final DateTime createdAt;

  bool get isRead => readAt != null;

  FarmNotification copyWith({DateTime? readAt}) => FarmNotification(
        id: id,
        moduleCode: moduleCode,
        notificationType: notificationType,
        title: title,
        description: description,
        priority: priority,
        entityType: entityType,
        entityId: entityId,
        readAt: readAt ?? this.readAt,
        createdAt: createdAt,
      );

  factory FarmNotification.fromJson(Map<String, dynamic> json) => FarmNotification(
        id: json['id'] as String,
        moduleCode: json['module_code'] as String,
        notificationType: json['notification_type'] as String,
        title: json['title'] as String,
        description: json['description'] as String?,
        priority: json['priority'] as String? ?? 'medium',
        entityType: json['entity_type'] as String?,
        entityId: json['entity_id'] as String?,
        readAt: json['read_at'] != null ? DateTime.parse(json['read_at'] as String) : null,
        createdAt: DateTime.parse(json['created_at'] as String),
      );
}

/// One card in Today's Priorities. `kind` separates an alert the farm
/// raised from a task someone was given — both belong in the same list
/// (tech spec §5) but they read and act differently.
class FarmPriority {
  const FarmPriority({
    required this.id,
    required this.kind,
    required this.moduleCode,
    required this.notificationType,
    required this.title,
    this.description,
    required this.priority,
    required this.status,
    required this.entityType,
    required this.entityId,
    required this.sourceType,
    required this.sourceId,
    this.dueAt,
    this.assignedTo,
    this.assignedToName,
    this.metadata = const {},
  });

  final String id;
  final String kind; // alert | task
  final String moduleCode;
  final String notificationType;
  final String title;
  final String? description;
  final String priority;
  final String status;
  final String entityType;
  final String entityId;
  final String sourceType;
  final String sourceId;
  final DateTime? dueAt;
  final String? assignedTo;
  final String? assignedToName;
  final Map<String, dynamic> metadata;

  bool get isTask => kind == 'task';

  /// What a person last did about this item (done, snoozed, dismissed), when
  /// the server returns it: an item back in the feed after being handled
  /// says so.
  Map<String, dynamic>? get handled => metadata['handled'] is Map ? Map<String, dynamic>.from(metadata['handled'] as Map) : null;
  bool get stillOpenAfterAction => handled?['still_open_after_action'] == true;

  /// The underlying task id, when this priority is one — used to complete
  /// it straight from the card.
  String? get taskId => entityType == 'task' ? entityId : null;

  /// Two or more findings about one animal (a milk drop, a feed change, a
  /// health observation…) are one situation to look into: the server marks
  /// each with it, and the list shows them as one card.
  Map<String, dynamic>? get situation => metadata['situation'] is Map ? Map<String, dynamic>.from(metadata['situation'] as Map) : null;

  /// The findings a situation card stands for, most urgent first.
  List<Map<String, dynamic>> get related =>
      [for (final r in (situation?['related'] as List? ?? const [])) Map<String, dynamic>.from(r as Map)];

  /// What a milk drop costs a day (litres, and money at the last sale price
  /// when one is recorded).
  Map<String, dynamic>? get impact {
    final i = situation?['impact'] ?? metadata['impact'];
    return i is Map ? Map<String, dynamic>.from(i) : null;
  }

  bool get isSituation => sourceType == 'animal_findings';

  factory FarmPriority.fromJson(Map<String, dynamic> json) => FarmPriority(
        id: json['id'] as String,
        kind: json['kind'] as String? ?? 'alert',
        moduleCode: json['module_code'] as String,
        notificationType: json['notification_type'] as String? ?? 'alert',
        title: json['title'] as String,
        description: json['description'] as String?,
        priority: json['priority'] as String? ?? 'medium',
        status: json['status'] as String? ?? 'pending',
        entityType: json['entity_type'] as String,
        entityId: json['entity_id'] as String,
        sourceType: json['source_type'] as String,
        sourceId: json['source_id'] as String,
        dueAt: json['due_at'] != null ? DateTime.tryParse(json['due_at'] as String) : null,
        assignedTo: json['assigned_to'] as String?,
        assignedToName: json['assigned_to_name'] as String?,
        metadata: Map<String, dynamic>.from(json['metadata'] as Map? ?? {}),
      );
}

/// The feed with the findings about one animal joined into one card per
/// situation, where the first of them stood. Acting on that card acts on
/// each finding behind it (the server does, and refuses a dismissal while
/// one of them is critical).
List<FarmPriority> connectSituations(List<FarmPriority> items) {
  final seen = <String>{};
  final out = <FarmPriority>[];
  for (final p in items) {
    final s = p.situation;
    final sid = s?['id'] as String?;
    if (s == null || sid == null) {
      out.add(p);
      continue;
    }
    if (!seen.add(sid)) continue;
    final members = items.where((x) => x.situation?['id'] == sid).toList();
    final lead = members.firstWhere((x) => x.id == s['lead'], orElse: () => members.first);
    out.add(FarmPriority(
      id: sid,
      kind: 'alert',
      moduleCode: lead.moduleCode,
      notificationType: 'animal_findings',
      title: s['title'] as String? ?? lead.title,
      description: s['summary'] as String?,
      priority: lead.priority,
      status: lead.status,
      entityType: lead.entityType,
      entityId: lead.entityId,
      sourceType: 'animal_findings',
      sourceId: lead.entityId,
      dueAt: lead.dueAt,
      metadata: {'situation': s, 'members': [for (final m in members) m.id]},
    ));
  }
  return out;
}

/// One entry in the Audit History (tech spec §23).
class AuditEvent {
  const AuditEvent({
    required this.id,
    required this.userId,
    this.userName,
    required this.action,
    required this.entityType,
    required this.entityId,
    this.moduleCode,
    this.summary,
    this.changes = const {},
    required this.timestamp,
  });

  final String id;
  final String userId;
  final String? userName;
  final String action;
  final String entityType;
  final String entityId;
  final String? moduleCode;
  final String? summary;

  /// `{field: {"from": x, "to": y}}` — the actual before/after values.
  final Map<String, dynamic> changes;
  final DateTime timestamp;

  factory AuditEvent.fromJson(Map<String, dynamic> json) => AuditEvent(
        id: json['id'] as String,
        userId: json['user_id'] as String,
        userName: json['user_name'] as String?,
        action: json['action'] as String,
        entityType: json['entity_type'] as String,
        entityId: json['entity_id'] as String,
        moduleCode: json['module_code'] as String?,
        summary: json['summary'] as String?,
        changes: Map<String, dynamic>.from(json['changes_json'] as Map? ?? {}),
        timestamp: DateTime.parse(json['timestamp'] as String),
      );
}
