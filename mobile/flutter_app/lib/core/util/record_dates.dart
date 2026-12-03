import 'package:flutter/material.dart';

import 'farm_clock.dart';

/// The instant a record picked as a calendar day is sent with: now for
/// today (the time it actually happened, as near as the tablet knows), else
/// local midday of that day — never in the future, which the server refuses.
DateTime recordedInstant(DateTime day) {
  final now = DateTime.now();
  if (day.year == now.year && day.month == now.month && day.day == now.day) return now;
  final noon = DateTime(day.year, day.month, day.day, 12);
  return noon.isAfter(now) ? now : noon;
}

String dayLabel(DateTime d) => '${d.day}/${d.month}/${d.year}';

/// True when [d] falls on the device's today.
bool isToday(DateTime d) {
  final now = DateTime.now();
  return d.year == now.year && d.month == now.month && d.day == now.day;
}

/// When a milking on [day] happened, for the record: now for today; on an
/// earlier day — milk noted on paper and entered later — that session's
/// usual hour on the farm's clock (morning 07:00, midday 12:00, evening
/// 18:00; audit I-16), so the record falls in the right farm day and
/// session whatever zone the tablet is set to, and is never in the future.
DateTime milkingInstant(DateTime day, String session, {FarmClock? clock, DateTime? now}) {
  final c = clock ?? FarmClock.current;
  final at0 = now ?? DateTime.now();
  final deviceToday = day.year == at0.year && day.month == at0.month && day.day == at0.day;
  if (deviceToday || c.isFarmToday(day, now: at0)) return at0;
  final hour = switch (session) { 'evening' => 18, 'midday' => 12, _ => 7 };
  final at = c.instantOf(day, hour);
  return at.isAfter(at0) ? at0 : at;
}

/// A "when did it happen" button for a record form: shows the chosen day
/// and opens the calendar. Defaults are the caller's (usually today).
class RecordDateButton extends StatelessWidget {
  const RecordDateButton({super.key, required this.label, required this.value, required this.onPicked, this.maxDaysBack = 730});

  final String label;
  final DateTime value;
  final ValueChanged<DateTime> onPicked;
  final int maxDaysBack;

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    return OutlinedButton.icon(
      onPressed: () async {
        final picked = await showDatePicker(
          context: context,
          initialDate: value.isAfter(now) ? now : value,
          firstDate: now.subtract(Duration(days: maxDaysBack)),
          lastDate: now,
          helpText: label,
        );
        if (picked != null) onPicked(picked);
      },
      icon: const Icon(Icons.event, size: 18),
      label: Text('$label: ${dayLabel(value)}', overflow: TextOverflow.ellipsis),
    );
  }
}


/// When a lab sample was taken, from the day picked (W13): today is now;
/// an earlier day is its start, so a positive result reaches every milking
/// of that day. The lab's results usually come days after the sample, and
/// the server judges milk from the sample's time, not the time it is typed.
DateTime sampledAtFor(DateTime day) {
  final now = DateTime.now();
  if (day.year == now.year && day.month == now.month && day.day == now.day) return now;
  return DateTime(day.year, day.month, day.day);
}
