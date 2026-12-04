import '../../domain/entities/access.dart';

/// What a queued write is *about*, in words a farmer recognises.
///
/// The sync panel has to say "3 waiting: Milk record, Animal, Task" — not
/// "POST /production/milk". The label is stored as an i18n key so the
/// panel reads the same in Arabic; the module code lets the panel group
/// by area of the farm and lets a worker see which of their
/// responsibilities is waiting to sync.
typedef OutboxDescriptor = ({String labelKey, String moduleCode});

const OutboxDescriptor _unknown = (labelKey: 'outboxChange', moduleCode: FarmModule.morningOperations);

/// Longest-prefix wins, so `/mouneh/batches/{id}/complete` is described as
/// a batch rather than falling through to the generic label.
const Map<String, OutboxDescriptor> _byPathPrefix = {
  '/tasks': (labelKey: 'outboxTask', moduleCode: FarmModule.tasks),
  '/animals': (labelKey: 'outboxAnimal', moduleCode: FarmModule.animals),
  '/animals/milking-queue': (labelKey: 'outboxMilkingQueue', moduleCode: FarmModule.milkProduction),
  '/observations': (labelKey: 'outboxObservation', moduleCode: FarmModule.animals),
  '/animal-groups': (labelKey: 'outboxGroup', moduleCode: FarmModule.animals),
  '/births': (labelKey: 'outboxBirth', moduleCode: FarmModule.animals),
  '/incubations': (labelKey: 'outboxIncubation', moduleCode: FarmModule.animals),
  '/health/treatments': (labelKey: 'outboxTreatment', moduleCode: FarmModule.animalHealth),
  '/production/milk': (labelKey: 'outboxMilkRecord', moduleCode: FarmModule.milkProduction),
  '/production/milk-sales': (labelKey: 'outboxMilkSale', moduleCode: FarmModule.milkProduction),
  '/production/milk-tank': (labelKey: 'outboxMilkTank', moduleCode: FarmModule.milkProduction),
  '/finance/sales': (labelKey: 'outboxSale', moduleCode: FarmModule.sales),
  '/finance/expenses': (labelKey: 'outboxExpense', moduleCode: FarmModule.expenses),
  '/finance/exchange-rates': (labelKey: 'outboxExchangeRate', moduleCode: FarmModule.finance),
  '/finance/payments': (labelKey: 'outboxPayment', moduleCode: FarmModule.sales),
  '/production/milk-handovers': (labelKey: 'outboxMilkHandover', moduleCode: FarmModule.milkProduction),
  '/production/milk-routine': (labelKey: 'outboxMilkRoutine', moduleCode: FarmModule.milkProduction),
  '/production/eggs': (labelKey: 'outboxEggRecord', moduleCode: FarmModule.eggProduction),
  '/production/harvest': (labelKey: 'outboxHarvest', moduleCode: FarmModule.produceHarvest),
  '/harvest': (labelKey: 'outboxHarvest', moduleCode: FarmModule.produceHarvest),
  '/fields': (labelKey: 'outboxField', moduleCode: FarmModule.agriculture),
  '/crops': (labelKey: 'outboxCrop', moduleCode: FarmModule.agriculture),
  '/crop-plantings': (labelKey: 'outboxPlanting', moduleCode: FarmModule.agriculture),
  '/feed/transactions': (labelKey: 'outboxFeedMovement', moduleCode: FarmModule.feedNutrition),
  // The generic feed architecture (docs/GENERIC-FEED-ARCHITECTURE.md).
  '/feeding-events': (labelKey: 'outboxFeeding', moduleCode: FarmModule.feedNutrition),
  '/feed-lots': (labelKey: 'outboxFeedReceipt', moduleCode: FarmModule.feedNutrition),
  '/feed-products': (labelKey: 'outboxFeedProduct', moduleCode: FarmModule.feedNutrition),
  '/feed-formulas': (labelKey: 'outboxFormula', moduleCode: FarmModule.feedNutrition),
  // Nutrient requirements and formula assessments (Package 11).
  '/nutrition': (labelKey: 'outboxNutrition', moduleCode: FarmModule.feedNutrition),
  '/feed-batches': (labelKey: 'outboxFeedBatch', moduleCode: FarmModule.feedNutrition),
  // The one-step mix is a batch too: without this it showed as an unnamed
  // "Change" under My Day in the sync panel.
  '/feed-mixes': (labelKey: 'outboxFeedBatch', moduleCode: FarmModule.feedNutrition),
  '/farms': (labelKey: 'outboxFarmSettings', moduleCode: FarmModule.settings),
  '/feeding-programs': (labelKey: 'outboxFeedingProgram', moduleCode: FarmModule.feedNutrition),
  '/livestock-subjects': (labelKey: 'outboxFeedingAssignment', moduleCode: FarmModule.feedNutrition),
  '/feed-allocations': (labelKey: 'outboxFeedReservation', moduleCode: FarmModule.feedNutrition),
  '/feed-reconciliations': (labelKey: 'outboxReconciliation', moduleCode: FarmModule.feedNutrition),
  '/feed-inventory': (labelKey: 'outboxFeedAdjustment', moduleCode: FarmModule.feedNutrition),
  '/feed-inventory/counts': (labelKey: 'outboxStockCount', moduleCode: FarmModule.feedNutrition),
  '/feed-inventory/exceptions': (labelKey: 'outboxStockException', moduleCode: FarmModule.feedNutrition),
  '/feed-reorder-policies': (labelKey: 'outboxReorderPolicy', moduleCode: FarmModule.feedNutrition),
  '/feed-performance': (labelKey: 'outboxFeedPerformance', moduleCode: FarmModule.feedNutrition),
  // The farm pharmacy: stock moves are inventory; a dose given is health.
  '/pharmacy': (labelKey: 'outboxPharmacy', moduleCode: FarmModule.inventory),
  '/pharmacy/administrations': (labelKey: 'outboxMedication', moduleCode: FarmModule.animalHealth),
  '/emergency': (labelKey: 'outboxEmergency', moduleCode: FarmModule.animalHealth),
  // A protocol executed at the animal from the offline package (§14).
  '/emergency/offline-runs': (labelKey: 'outboxEmergencyOffline', moduleCode: FarmModule.animalHealth),
  '/health/cases': (labelKey: 'outboxHealthCase', moduleCode: FarmModule.animalHealth),
  '/procurement': (labelKey: 'outboxRequisition', moduleCode: FarmModule.inventory),
  // The corn silage chain (Package 8): ensilings, checks at the silo, opening it.
  '/silage': (labelKey: 'outboxSilage', moduleCode: FarmModule.feedNutrition),
  // Equipment and its preventive maintenance (Package 9).
  '/assets': (labelKey: 'outboxAsset', moduleCode: FarmModule.inventory),
  '/meters': (labelKey: 'outboxMeterReading', moduleCode: FarmModule.inventory),
  '/maintenance': (labelKey: 'outboxMaintenance', moduleCode: FarmModule.inventory),
  // Animal photos (Package 10): chosen as primary or removed.
  '/animal-photos': (labelKey: 'outboxAnimalPhoto', moduleCode: FarmModule.animals),
  '/procurement/purchase-orders': (labelKey: 'outboxPurchaseOrder', moduleCode: FarmModule.feedNutrition),
  '/procurement/supplier-items': (labelKey: 'outboxPurchaseOrder', moduleCode: FarmModule.feedNutrition),
  // A mix or a correction sent to the manager (approval requests).
  '/approval-requests': (labelKey: 'outboxApprovalRequest', moduleCode: FarmModule.feedNutrition),
  '/feed-nutrient-profiles': (labelKey: 'outboxNutrientProfile', moduleCode: FarmModule.feedNutrition),
  '/recommendations': (labelKey: 'outboxDecision', moduleCode: FarmModule.aiIntelligence),
  '/intelligence/suggestions': (labelKey: 'outboxDecision', moduleCode: FarmModule.aiIntelligence),
  '/notifications': (labelKey: 'outboxNotificationRead', moduleCode: FarmModule.morningOperations),
  '/employees': (labelKey: 'outboxEmployee', moduleCode: FarmModule.employees),
  '/attendance': (labelKey: 'outboxAttendance', moduleCode: FarmModule.employees),
  '/me/clock-in': (labelKey: 'outboxClock', moduleCode: FarmModule.employees),
  '/me/clock-out': (labelKey: 'outboxClock', moduleCode: FarmModule.employees),
  '/work-time': (labelKey: 'outboxWorkTime', moduleCode: FarmModule.employees),
  '/mouneh/products': (labelKey: 'outboxMounehProduct', moduleCode: FarmModule.mounehProduction),
  '/mouneh/raw-materials': (labelKey: 'outboxRawMaterial', moduleCode: FarmModule.mounehInventory),
  '/mouneh/batches': (labelKey: 'outboxMounehBatch', moduleCode: FarmModule.mounehProduction),
  '/mouneh/sales': (labelKey: 'outboxSale', moduleCode: FarmModule.sales),
  '/visit-bookings': (labelKey: 'outboxBooking', moduleCode: FarmModule.farmVisits),
  '/visit-sessions': (labelKey: 'outboxVisitSession', moduleCode: FarmModule.farmVisits),
  '/visit-calendar': (labelKey: 'outboxOpeningDay', moduleCode: FarmModule.farmVisits),
  '/visit-packages': (labelKey: 'outboxPackage', moduleCode: FarmModule.farmVisits),
  '/visit-activities': (labelKey: 'outboxActivity', moduleCode: FarmModule.farmVisits),
  '/visit-staff-roster': (labelKey: 'outboxRoster', moduleCode: FarmModule.farmVisits),
  '/visit-costs': (labelKey: 'outboxVisitCost', moduleCode: FarmModule.farmVisits),
  '/visit-retail-sales': (labelKey: 'outboxSale', moduleCode: FarmModule.sales),
  '/visit-incidents': (labelKey: 'outboxIncident', moduleCode: FarmModule.farmVisits),
  '/visitor-feedback': (labelKey: 'outboxFeedback', moduleCode: FarmModule.farmVisits),
  '/visitors': (labelKey: 'outboxVisitor', moduleCode: FarmModule.farmVisits),
  '/modules': (labelKey: 'outboxModuleLicense', moduleCode: FarmModule.settings),
};

/// A crop cycle's work, water, sales and closing (Package 7) sit under the
/// cycle's id — `/crop-plantings/{id}/operations` — so they are told apart
/// by the segment after the id.
const Map<String, OutboxDescriptor> _cropCycleParts = {
  'operations': (labelKey: 'outboxCropWork', moduleCode: FarmModule.agriculture),
  'irrigation': (labelKey: 'outboxIrrigation', moduleCode: FarmModule.agriculture),
  'sales': (labelKey: 'outboxSale', moduleCode: FarmModule.sales),
  'close': (labelKey: 'outboxCropCycleClose', moduleCode: FarmModule.agriculture),
  // A harvest taken in as the farm's own feed (Package 8).
  'feed-harvests': (labelKey: 'outboxFeedHarvest', moduleCode: FarmModule.agriculture),
};

OutboxDescriptor describeWrite(String path) {
  final segments = path.split('/');
  // A photo sent for an animal (`/animals/{id}/photos`, Package 10).
  if (segments.length == 4 && segments[1] == 'animals' && segments[3] == 'photos') {
    return (labelKey: 'outboxAnimalPhoto', moduleCode: FarmModule.animals);
  }
  if (segments.length > 3 && segments[1] == 'crop-plantings') {
    final part = _cropCycleParts[segments[3]];
    if (part != null) return part;
  }
  OutboxDescriptor? best;
  var bestLength = 0;
  for (final entry in _byPathPrefix.entries) {
    final prefix = entry.key;
    final matches = path == prefix || path.startsWith('$prefix/');
    if (matches && prefix.length > bestLength) {
      best = entry.value;
      bestLength = prefix.length;
    }
  }
  return best ?? _unknown;
}
