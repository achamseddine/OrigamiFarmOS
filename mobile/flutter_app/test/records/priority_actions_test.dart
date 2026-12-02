import 'package:flutter_test/flutter_test.dart';
import 'package:farmos/api/api_client.dart';
import 'package:farmos/domain/entities/notification.dart';
import 'package:farmos/providers/notifications_provider.dart';

/// Today's Priorities: done / snoozed / dismissed leaves the list at once
/// and reaches the server with the item's own key, encoded.
class _RecordingApi extends ApiClient {
  _RecordingApi() : super(baseUrl: 'https://farm.example/api/v1', token: 't');
  final List<(String, Object?)> posts = [];
  bool fail = false;

  @override
  Future<dynamic> post(String path, {Object? body, Map<String, dynamic>? query}) async {
    if (fail) throw ApiException(422, 'Say why it is dismissed.');
    posts.add((path, body));
    return {'id': 'action-1'};
  }

  @override
  Future<dynamic> get(String path, {Map<String, dynamic>? query}) async {
    if (path == '/procurement/proposals') {
      return [
        {'feed_product_id': 'fp-layer-feed', 'status': 'ready', 'why': 'The cheapest quote that arrives before the stock runs out.',
         'recommended': {'supplier_id': 'sup-near', 'supplier_name': 'Near Feeds', 'quantity': 900, 'unit': 'kg', 'total_usd': 450.0}},
      ];
    }
    if (path == '/priorities/handled') {
      return [
        {'item_id': 'held_milk:cow-744', 'action': 'done', 'outcome': 'resolved'},
      ];
    }
    return {'priorities': [], 'total': 0, 'counts_by_priority': {}, 'counts_by_module': {}, 'notifications': [], 'unread_count': 0};
  }
}

FarmPriority _item(String id, {Map<String, dynamic> metadata = const {}}) => FarmPriority.fromJson({
      'id': id, 'kind': 'alert', 'module_code': 'milk_production', 'notification_type': 'milk_held', 'title': 'Milk held for review — Bella',
      'description': '2 record(s)', 'priority': 'high', 'status': 'pending', 'entity_type': 'animal', 'entity_id': 'cow-744',
      'source_type': 'held_milk', 'source_id': 'cow-744', 'metadata': metadata,
    });

void main() {
  test('an action posts to the item, with its reason, and the item leaves the list', () async {
    final api = _RecordingApi();
    final provider = NotificationsProvider(apiClient: api);
    final item = _item('pharmacy_stock_alert:lot-1|user-rami');
    final result = await provider.actOn(item, 'dismissed', note: '  Discarded by hand  ');
    expect(result.success, isTrue);
    expect(api.posts.single.$1, '/priorities/${Uri.encodeComponent('pharmacy_stock_alert:lot-1|user-rami')}/actions');
    expect(api.posts.single.$2, {'action': 'dismissed', 'note': 'Discarded by hand'});
    expect(provider.priorities.where((p) => p.id == item.id), isEmpty);
  });

  test('a snooze carries its hours; a refusal reloads the list', () async {
    final api = _RecordingApi();
    final provider = NotificationsProvider(apiClient: api);
    await provider.actOn(_item('held_milk:cow-744'), 'snoozed', snoozeHours: 4);
    expect(api.posts.single.$2, {'action': 'snoozed', 'snooze_hours': 4});
    api.fail = true;
    final refused = await provider.actOn(_item('held_milk:cow-744'), 'dismissed');
    expect(refused.success, isFalse);
    expect(refused.error, contains('Say why'));
  });

  test('an item back after being handled says so; the history reads outcomes', () async {
    final back = _item('held_milk:cow-744', metadata: {
      'handled': {'action': 'done', 'still_open_after_action': true},
    });
    expect(back.handled?['action'], 'done');
    expect(back.stillOpenAfterAction, isTrue);
    expect(_item('held_milk:cow-744').stillOpenAfterAction, isFalse);
    final history = await NotificationsProvider(apiClient: _RecordingApi()).handled();
    expect(history.single['outcome'], 'resolved');
  });

  test('a feed running short: its proposal, then a draft order at the recommended supplier', () async {
    final api = _RecordingApi();
    final provider = NotificationsProvider(apiClient: api);
    final p = await provider.purchaseProposal('fp-layer-feed');
    expect((p!['recommended'] as Map)['supplier_name'], 'Near Feeds');
    expect(await provider.purchaseProposal('fp-other'), isNull);
    final result = await provider.orderFromProposal('fp-layer-feed');
    expect(result.success, isTrue);
    expect(api.posts.single.$1, '/procurement/proposals/fp-layer-feed/order');
    expect(api.posts.single.$2, <String, dynamic>{});
  });
}
