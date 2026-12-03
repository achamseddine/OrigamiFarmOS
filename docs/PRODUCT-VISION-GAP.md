# Product vision gap: the live backlog

Baseline v0.8.21 (`78953b5`). The vision chain is: observation → record → analysis → alert → recommended action → decision →
execution → measured outcome. Each row says where that chain breaks today. Keep this short; update it with every workflow.

Status: ✅ usable · 🟡 incomplete or disconnected · 🔴 missing

## Assessment (2026-12-02)

| Area | Status | Where the chain breaks |
|---|---|---|
| Morning command center | 🟡 → ✅ (W1) | The feed had no approvals, held milk, reproduction dates, maintenance or stale cases; alerts could only be opened, not handled, and nothing recorded whether handling worked. |
| Milk safety (withdrawal, held milk) | ✅ | Judged at milking time; held milk reviewed. Now also visible in the feed (W1). |
| Feed inventory, numbered mixes, lots | ✅ | Ledger-driven, traced. |
| Nutrition assessment, least-cost drafts | 🟡 → ✅ (W2) | Drafts ignored the stock; now each says whether today's stock makes it, and can be limited to it. One-tap "mix this draft now" after approval is still to do. |
| Feed performance (alert → action → outcome) | ✅ | Per monitor; measured outcome exists. |
| Procurement from shortage | 🟡 → ✅ (W3) | Shortage → quotes compared (lead time vs stock-out, minimum order) → one-tap draft order; covered shortages stop alerting. |
| Per-cow production anomaly | 🟡 → ✅ (W4) | A drop is now explained from her records: recording gaps, health, feed changes, heat, lactation stage, her group; evidence, confidence, unknowns, next checks. |
| Health: protocols, emergency, pharmacy | ✅ | Vet-approved protocols, dose rules, stock checks, reassessments. |
| Reproduction reminders | 🟡 → ✅ (W1) | Dates were on the animal's page only; now in the feed: check due, birth due, dry-off, heat watch. |
| Equipment maintenance | 🟡 → ✅ (W1) | Due/overdue plans now reach the feed. |
| Crop/greenhouse performance | 🟡 → ✅ (W6) | Each cycle against the median of the same crop's other cycles; gaps ranked by what they cost the margin. |
| Barn-speed entry, QR, offline | ✅ | Quick entry, scan, outbox. Sync feedback per record could be clearer. |
| Laboratory / quality (milk tests, feed analyses) | 🔴 → ✅ (W5) | Milk (cow, tank), water and feed-lot samples with results, judged against limits, in the feed and the milk-drop investigation. Feed nutrient analyses already existed (lab source). |
| Documents (invoices, certificates, vet reports) | 🔴 → 🟡 (W7) | Documents attach to 9 kinds of record, kept safely; the tablet card is on animals, health cases and expenses. |
| Personnel (attendance, payroll) | 🔴 → 🟡 (W9, W10) | Attendance per day, pay rates, labour hours and cost against booked work, uncovered-duty alerts; a month's wages posted once as labour owed per person (W10). No payslip document or advances. |

## Prioritized backlog

Next after W10: labour cost per animal group and crop cycle from attendance, a worker's own pay on their tablet, or the per-workflow follow-ups below.


1. **W1 Command center: missing sources and handling with outcome.** Done (this branch).
2. **W2 Feed: stock-aware least-cost.** Done. Approve → activate → mix already works in three existing steps; a single shortcut is low value.
3. **W3 Procurement proposal from a shortage.** Done (this branch).
4. **W4 Per-cow milk drop investigation.** Done (this branch).
5. **W5 Lab and quality.** Done. Tank tests from the Milk page done (v0.8.23 branch). Follow-up: water samples in the app; a positive residue holding the cow's milk automatically after a vet decision rule.
6. **W6 Crop cycle comparison and underperformance explanation.** Done (branch `claude/w6-crop-comparison`).
7. **W7 Documents and attachments.** Done on animals, health cases and expenses (branch `claude/w6-crop-comparison`). Follow-up: purchase orders and suppliers; open PDFs in the app.
8. **W9 Personnel: attendance, pay rates, labour cost.** Done (branch `claude/w9-personnel`). Follow-up: clock-in by the worker's own tablet.
9. **W10 Payroll run.** Done (branch `claude/w10-payroll`). Follow-up: a payslip document; advances deducted; each person's own pay on their tablet (the endpoint `/me/pay` exists).

## Completed workflows

### W1 — Morning command center (branch `claude/gifted-davinci-mu9fjj`)
- **Farm problem:** the morning screen showed alerts that could only be opened; approvals, held milk, births, dry-offs, pregnancy
  checks and overdue machine services were scattered over other pages.
- **The user can now:** see them all in Today's Priorities, each opening its record; mark an alert done, snooze it 4 h or to
  tomorrow, or dismiss it with a reason (approval right). Offline, the action waits in the outbox.
- **Origami detects:** pending approvals; milk held for review per animal; pregnancy checks due after service; births due within
  14 days (urgent ≤ 3 or overdue); dry-offs due; heat watch; maintenance due/overdue; health cases open more than 7 days.
- **Outcome tracking:** an item marked done comes back after 24 h if its condition is still there, flagged "still open after it was
  handled"; `GET /priorities/handled` gives each action's outcome (resolved / still open) from the records.
- **Connected:** approvals, milk safety, reproduction, maintenance, health cases, audit log, domain events.
- **Tested:** `tests/test_command_center.py` (9: each source, permissions, done/snooze/dismiss, replay, outcome, farm scope);
  `test/records/priority_actions_test.dart` (3); priorities and farm-scope suites unchanged (125 passed).
- **Still incomplete:** the outcome is binary (condition gone or not); no per-person "my items" digest notification; snooze is per
  farm, not per person.

### W2 — Least-cost against today's stock (branch `claude/gifted-davinci-mu9fjj`)
- **Farm problem:** the cheapest formula could need 300 kg of soy the barn does not have; the manager found out at the mixer.
- **The user can now:** see under every draft whether today's stock makes it, how many batches, and what is short; switch on
  "only what is in stock now" so the drafts only use what is available (EN/AR).
- **Origami detects:** available kg per ingredient from the inventory's one derivation (usable lots less reservations and open
  exceptions); a stock below a minimum the manager set (refused, named); a batch larger than the whole stock (said plainly). An
  ingredient whose stock is unknown (unit not convertible) is "unknown", never "covered".
- **Connected:** feed inventory ledger, least-cost solver, nutrition requirements; the run keeps the stock it was solved against.
- **Tested:** `tests/test_least_cost_stock.py` (6); least-cost and nutrition suites unchanged (20); Flutter `least_cost_test.dart` (7).
- **Still incomplete:** stock arriving on open purchase orders is not counted; no one-tap mix from an approved draft.

### W3 — From a shortage to a purchase order (branch `claude/gifted-davinci-mu9fjj`)
- **Farm problem:** the reorder alert said "buy layer feed" but the manager still had to compare suppliers, size the order and
  type the purchase order; an order already placed kept the alert ringing.
- **The user can now:** open a reorder alert → "Order from the best supplier…" → see supplier, quantity, cost, lead time and why →
  one tap drafts the purchase order, approved like any order (EN/AR). `GET /procurement/proposals` lists every shortage.
- **Origami detects:** what is already on order (open lines less accepted deliveries) and subtracts it; each quote's quantity raised
  to the supplier's minimum, USD cost at today's rate, whether it arrives before the stock runs out; recommends the cheapest that
  arrives in time (or says none does). No quote → "no quote", never a guessed price. A shortage fully on order leaves the feed.
- **Connected:** feed forecast/reorder, supplier quotes, purchase orders and their approval, receipts, Today's Priorities.
- **Tested:** `tests/test_procurement_proposals.py` (4); feeding, procurement and recommendation suites unchanged (78); Flutter (4).
- **Still incomplete:** proposals cover feed items only (not spare parts or medicine); no grouping of several shortages into one
  order per supplier.

### W4 — Why did her milk drop? (branch `claude/gifted-davinci-mu9fjj`)
- **Farm problem:** a cow giving less milk was a number on a chart; the manager had to search feed, health and breeding records
  by hand, and a forgotten milking looked like a sick cow.
- **The user can now:** see on the cow's page her last 3 whole days against the 14 before and, when it fell, the possible
  explanations with their evidence and a confidence, what the records cannot say, and what to check next (EN/AR). Today's
  Priorities lists each cow in milk whose milk fell ≥ 10 % with its likeliest explanation.
- **Origami detects:** missing milkings (per-milking litres held up → "probably not a real drop"); health signs, cases and
  treatments from 3 days before; a new feed, lot or mix, or less feed per head (her and her groups' feeding records); heat or
  service; late lactation or pregnancy; whether her herd mates fell too (a shared cause lowers individual ones). No feeding
  records, no lactation, too few herd mates → listed as unknown. Too few milk records → insufficient data.
- **Never:** a diagnosis, a prescription or a dose; the checks are observations to record.
- **Connected:** milk records, observations, health cases, treatments, feeding events (lots, numbered mixes), groups,
  reproduction summary, Today's Priorities, the Digital Twin.
- **Tested:** `tests/test_milk_investigation.py` (4: drop with health and feed, missing milkings, insufficient/steady, farm
  isolation); priorities suites unchanged (150); Flutter twin test with the card (8).
- **Still incomplete:** confidences are fixed weights, not learned from this farm's outcomes; weather and water are not recorded
  so cannot be judged; the drop item does not yet open straight onto the card (it opens the cow).

### W5 — Laboratory and quality (branch `claude/gifted-davinci-mu9fjj`)
- **Farm problem:** the lab's somatic-cell, bacteria and residue reports lived on paper; a cow with subclinical mastitis or a
  tank over the raw-milk limit was noticed only when the buyer complained.
- **The user can now:** record a cow's milk test from her page in a few taps (cells, fat, protein, residue screen; EN/AR), see
  each result with its limit and what to do; record tank, water and feed-lot samples through the API; a manager voids a wrong
  sample with a reason (never edited).
- **Origami detects:** a cow over 200,000 cells/mL (check her udder), the tank over 400,000 cells/mL or 100,000 cfu/mL, coliforms
  in water, aflatoxin B1 over 5 µg/kg in a feed lot (critical), a positive residue (critical: keep the milk out of the tank and
  sales). Each becomes an item in Today's Priorities while it is the latest result (30 days); a cow's high count is evidence in
  her milk-drop investigation. Limits are reference defaults for the vet to confirm; analytes without a limit are shown, not judged.
- **Connected:** animals, feed lots, Today's Priorities, the milk-drop investigation, audit log and domain events.
- **Tested:** `tests/test_lab_quality.py` (4); migration parity and artifacts (11 with the investigation tests); Flutter twin
  card (21 with the layout sweep). Migration `c6e8a0b2d4f5`.
- **Still incomplete:** limits are not editable per farm yet; the tank test has a form on the Milk page, water samples none yet; a positive residue raises a
  critical item but does not itself hold milk (the milk-safety rules hold milk from treatments, not from lab results).

### W6 — How did this crop cycle do, and why? (branch `claude/w6-crop-comparison`)
- **Farm problem:** a greenhouse cycle's margin was a number with nothing to compare it to; a weak cycle looked like bad luck.
- **The user can now:** open a cycle's margin and see it against the farm's other cycles of the same crop: below, in line or
  better, and each figure worse by more than 15 % with what it cost the margin, the costliest first (EN/AR).
  `GET /crops/{id}/cycles-compared` lists the crop's cycles side by side.
- **Origami compares:** yield and margin per m² (planted area, else the field's; m², ha, dunum, acre), the share lost, the price
  realised, inputs, labour hours and water per unit harvested — against the median of the other cycles with a harvest.
- **Said, not filled in:** fewer than 2 other cycles (no comparison), no area, unpriced inputs or labour, nothing harvested.
- **Tested:** `tests/test_crop_performance.py` (2: the weak cycle explained, too few cycles); Flutter `crop_cycles_test.dart` (13).
- **Still incomplete:** no comparison across farms or seasons' weather; varieties are compared together within a crop.

### W7 — Documents on the farm's records (branch `claude/w6-crop-comparison`)
- **Farm problem:** the vet's report, the brucellosis certificate and the supplier's delivery note were paper in a drawer, not
  with the cow or the bill they belong to.
- **The user can now:** photograph a page (camera or gallery) on the animal's page, give it a title and kind, and find it there
  later; offline, it waits in the outbox like any record (EN/AR). Through the API, a PDF or photo attaches to an animal, a
  health case, an expense, a purchase order, a supplier, a lab sample, a feed lot, a crop cycle or equipment.
- **Origami keeps it safe:** only PDFs (complete, without scripts, launch actions or embedded files) and photos (re-encoded,
  camera metadata removed), at most 10 MB; the same file twice is one document; served only to a signed-in person who may see
  the record; removed by an approver with a reason, never deleted (listed as removed, no longer served); audit log and events.
- **Tested:** `tests/test_documents.py` (9: PDF, photo metadata, refusals, rules, removal, farm isolation); Flutter twin test (10).
  Migration `d8f0a2c4e6b7`.
- **Still incomplete:** the tablet card is on animals, health cases and expenses, not yet on purchase orders, suppliers or
  feed lots; PDFs are listed but opened from the web app (no PDF viewer
  dependency yet); no text search inside documents.

### W9 — Who is at work, who is covering, what the labour costs (branch `claude/w9-personnel`)
- **Farm problem:** a sick milker was found out at milking time; labour cost was a guess, and hours paid were never set
  against the work they were spent on.
- **The user can now:** on the Employees page, record today's attendance in one tap per person (present with hours, absent,
  on leave, sick), correct a wrong day with its reason, read each person's last 30 days (days, hours worked, hours booked on
  work, cost), and set a pay rate (hourly, daily or monthly, USD or LBP) from a date. Offline, attendance waits in the outbox
  (EN/AR, tablet and web).
- **Origami detects:** an absence that leaves a duty with nobody present responsible for it ("Milking of Dairy Herd: nobody
  today — Karim is sick"), and attendance not recorded by 10:00 for people due at work — only on a farm that records it.
- **Rules kept:** one record per person and farm day (a database constraint); a retry is one record; a correction is a void
  with its reason; no future days; times on the day and in order; hours from 0 to 24; no hours on a day away. Rates never
  edited or back-dated; each day priced at the rate in force; a monthly salary accrues per calendar day (absences are not
  deducted: the farm's leave policy is not recorded); a day without hours on an hourly rate, or without a rate, is unpriced,
  never zero. Pay needs the Employees approval right; money in the summary only for that right or Finance.
- **Connected:** employees and responsibilities, crop operations, equipment work orders and visit rosters (booked hours),
  Today's Priorities, audit log and events.
- **Tested:** `tests/test_personnel.py` (6: one record per day and correction, the rules, rates and the summary, monthly
  accrual, uncovered duties, attendance not recorded); Flutter `attendance_test.dart` (5) and the layout sweep. Migration
  `e2a4c6e8f0b1`.
- **Still incomplete:** labour cost is computed, not posted to expenses (cow profitability still reads labour from expenses,
  so nothing is counted twice) — W10 posts it; no worker self clock-in; coverage compares the same scope only (a
  species-wide responsibility does not cover one group).

### W10 — A month's wages, posted once (branch `claude/w10-payroll`)
- **Farm problem:** wages were computed (W9) but never reached the books: the month's labour cost, what is still owed to
  whom, and cow profitability's labour all depended on someone typing a labour expense by hand, once, correctly.
- **The user can now:** on the Employees page (Employees approval right), preview last month's wages person by person
  (days present and away, pay per currency), see what stops the run, leave a person out with a reason, and post the month.
  Each person's wages become one labour expense owed to them, in the month they were earned; pay it per person from the
  card (or in Sales & Finance). A run is voided with its reason while none of it is paid, then posted again. EN/AR, tablet
  and web; offline the post waits in the outbox (one run however often it is sent).
- **Origami detects:** days present with no rate (or no hours on an hourly rate) and a daily or hourly rate with no
  attendance recorded all month — the run stops until fixed or the person is left out with a reason; labour expenses already
  typed by hand for the month — pointed out so wages are not counted twice.
- **Rules kept:** only a month that is over; one posted run per farm and month (a database constraint), so a retry returns
  the same run; one expense per payroll line (the expenses' linked-record constraint); lines kept as computed at posting
  (a later rate or attendance correction means void and post again); a void cancels its expenses with the reason and is
  refused once anything is paid; LBP wages need the month-end exchange rate (refused, never guessed). The expense's activity
  is the one activity of everything the person looked after that month (dairy herd → dairy, so cow profitability picks it up
  as dairy labour), else general. Posting and voiding need the Employees approval right; Finance reads runs; each person
  reads their own pay (`/me/pay`).
- **Connected:** W9 attendance and pay rates, responsibilities, Sales & Finance expenses (owed, P&L, cash), cow
  profitability, audit log and events (`payroll_posted`, `payroll_voided`).
- **Tested:** `tests/test_payroll.py` (2: the month posted once with its rules, permissions, void, repost and a paid run;
  hourly pay without attendance stops the run); Flutter `payroll_test.dart` (3). Migration `f4b6d8a0c2e3`.
- **Still incomplete:** no payslip document; advances and deductions are not recorded; the worker's own pay is an endpoint
  without a screen yet; a salary is not reduced for unpaid leave (the farm's leave policy is not recorded).
