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
| Laboratory / quality (milk tests, feed analyses) | 🔴 → ✅ (W5, W13) | Milk (cow, tank), water and feed-lot samples with results, judged against limits, in the feed and the milk-drop investigation. A positive residue now holds the milk (W13). Feed nutrient analyses already existed (lab source). |
| Documents (invoices, certificates, vet reports) | 🔴 → 🟡 (W7) | Documents attach to 9 kinds of record, kept safely; the tablet card is on animals, health cases and expenses. |
| Explaining the analyses (ask in EN/AR) | 🔴 → 🟡 (AI-1, A1–A3) | Ask Origami answers milk, feed, stock and milk-against-feed questions from the records with their evidence; a local model words the answer, checked number by number and claim by claim (cause, diagnosis, action, directive, animal); every citation is looked up in the farm; fixed Arabic wording for every insight. Reads run in a database-enforced read-only session. No crops, procurement or health/reproduction evidence yet. |
| Dairy production & feed economics | 🟡 → 🟡+ (B1) | Feed cost per litre and milk value over feed, 14 days against 14, with record completeness; the dearest cows per litre; measured vs offered intake; lot price changes and supplier differences; mix changes beside milk (association only); a read-only price/substitution what-if on the active formula. No nutrient check of a what-if, no per-cow intake from group feedings, no lactation-stage adjustment yet. |
| Personnel (attendance, payroll) | 🔴 → 🟡 (W9–W12) | Attendance per day, now also clocked in and out by the worker on their own tablet (W12); pay rates, uncovered-duty alerts; hours put on a group, crop cycle, work order or activity and priced at the rate of the day; labour cost per cow, group, crop cycle, work order and cost centre, in cow profitability and crop margin. No payroll run or payslips (a payroll draft is parked unmerged). |

## Workflow review W1–W6 (2026-12-03, W13)

Each workflow was read against the cycle observe → record → analyze → detect → recommend → decide → act → measure → learn.
Current = before W13; proposed = what W13 did or what comes next.

| Workflow | Where it broke | Decision |
|---|---|---|
| W1 Morning command center | Each alert stood alone: a cow's milk drop, her lab result and her health observation were three cards, handled three times, with no money attached. | **Done (W13b):** the findings about one animal are one card ("+N related"), with what the drop costs a day at the last milk price; one action records on each finding, each keeps its own outcome; a critical finding blocks dismissing the whole. |
| W2 Feed formulation | Sound: drafts against stock, approval before activation, numbered mixes, performance with baselines. | No change. Next: carry a feed-lot lab failure into the feed-performance confounders. |
| W3 Procurement | The recommendation was the cheapest in time; a supplier whose lots failed aflatoxin or were quarantined ranked first on price alone. | **Done (W13c):** each quote carries the supplier's record on this farm over a year (lots over a lab limit, held, partly rejected; none received = unknown, never good); the cheapest is passed over, with why, for one in time without a recorded problem; the manager sees every quote and may pick any. |
| W4 Milk investigation | Real drop vs missing records, evidence, confidence, no diagnosis: sound. The outcome is binary (resolved or not). | Money impact added (W13b). Next: the outcome measured as litres recovered over the following days. |
| W5 Lab and milk safety | **Gap:** a positive residue only raised an alert — her milk still went to the tank, and a positive tank could still be sold or collected. Lab samples were dated at entry, not when taken. | **Done (W13a):** a positive cow screen is a withdrawal window from the sample until a negative retest (her milk since the sample held for review, new milk refused unless withheld); a positive tank screen stops every sale and collection from the tank until a negative tank sample, with no override. The records hold the tank; they never claim the tank was physically closed — the item tells the manager to close it and record what was done with the milk. Samples carry the day they were taken. |
| W6 Crop performance | Cycles compared to the median of the same crop's other cycles; missing data said, not zero. Sound. | No change. Next: an external benchmark source when the farm has too few cycles. |

## Prioritized backlog

Next after W13: milk-drop outcome measured as litres recovered; feed-lot lab failures as feed-performance confounders; supplier record on the Buying tab; water samples in the app.


1. **W1 Command center: missing sources and handling with outcome.** Done (this branch).
2. **W2 Feed: stock-aware least-cost.** Done. Approve → activate → mix already works in three existing steps; a single shortcut is low value.
3. **W3 Procurement proposal from a shortage.** Done (this branch).
4. **W4 Per-cow milk drop investigation.** Done (this branch).
5. **W5 Lab and quality.** Done. Tank tests from the Milk page done (v0.8.23 branch). Follow-up: water samples in the app; a positive residue holding the cow's milk automatically after a vet decision rule.
6. **W6 Crop cycle comparison and underperformance explanation.** Done (branch `claude/w6-crop-comparison`).
7. **W7 Documents and attachments.** Done on animals, health cases and expenses (branch `claude/w6-crop-comparison`). Follow-up: purchase orders and suppliers; open PDFs in the app.
8. **W9 Personnel: attendance, pay rates, labour cost.** Done (branch `claude/w9-personnel`). Clock-in by the worker's own tablet: done in W12.
9. **W10 Labour cost attribution.** Done (branch `claude/w10-labour-attribution`). A payroll run that posts wages to expenses is built on `claude/w10-payroll` but parked: the owner asked for no automatic payroll posting. Follow-up: labour per head over time.
10. **W11 My work today and dairy labour per litre.** Done (branch `claude/w11-my-work`, stacked on W10).
11. **W12 Clock in and out on the worker's own tablet.** Done (branch `claude/w12-clock-in`). Follow-up: a farm setting to
    require the manager's confirmation of self-recorded days; a location or QR check at clock-in.
12. **W13 Workflow review: residue hold, connected findings, supplier quality.** Done (branch `claude/w13-workflow-intelligence`).
13. **AI-1 Origami Intelligence: Ask Origami and explained insights on a local model.** Done (branch
    `claude/origami-intelligence`). Next: panels and evidence for crops, procurement and inventory; cross-module
    insights; fixed Arabic sentence templates for the main figures; evaluate `qwen3.5:9b` and a GPU.

14. **Track A (A1–A3) and B1, v0.8.30.** Done (branches `claude/intel-a-hardening`, `claude/intel-b-dairy-economics`).
    Next: B1 follow-ups (lactation-stage-adjusted comparison, per-group economics, suggestion objects with manager
    approve/modify/reject routed through the least-cost formulation and procurement workflows); B2 health and
    reproduction insights; B6 deterministic proactive alerts; physical-tablet and real-farm acceptance runs.

## Completed workflows

### Track A1–A3 and B1 — Intelligence hardening and milk against feed (v0.8.30)
- **Farm problem:**
  - The read-only promise rested on code review alone.
  - Missing milkings were averaged as low milk, and a gap in the calendar was joined up in the forecast.
  - The model could word an association as a cause, or say it had done something, as long as its numbers were
    right.
  - A manager could not see what the feed costs per litre against the period before, which cows are dearest,
    which prices moved, or what a cheaper barley would mean for the active formula.
- **The user can now:**
  - read herd and cow milk figures that count only complete cow-days and name the missing milkings;
  - see a cow flagged as "milkings not recorded" instead of a false milk drop;
  - read insights in fixed Arabic wording with the same numbers;
  - see which facts are forecasts or possible explanations, and when a fact was withheld because its record could
    not be found;
  - as a manager with milk and feed access, see milk against feed on the Milk page and in the workspace, ask about
    margin and prices in English or Arabic, and try a price or substitution on a formula without changing it.
- **Rules kept:**
  - Database-level read-only sessions (PostgreSQL `READ ONLY` transaction, SQLite `query_only`) plus an ORM guard.
    Only the question and its audit entry are written, after the read.
  - The what-if writes nothing and says its substitution is not nutrient-checked.
  - Associations are worded as associations.
  - Group feed shared per head is stated as an assumption.
  - Per-litre figures with incomplete milk records say they may be overstated.
- **Tested:**
  - `tests/test_intelligence_readonly.py` (31) and `_pg.py` (6 on PostgreSQL 16, now including the dairy
    insights and the what-if);
  - `tests/test_intelligence_milk_series.py` (10), `tests/test_intelligence_claims.py` (50),
    `tests/test_intelligence_dairy.py` (12);
  - `test/records/intelligence_test.dart` (8);
  - the bilingual evaluation suite (`app/intelligence/evaluate.py`, 21 questions; results in
    `docs/evaluations/AI-EVALUATION-2026-12-04.md`).
- **Not done or not claimed:**
  - No physical-tablet or real-farm validation was performed.
  - `qwen3.5:9b` was not run: this container has 4 CPUs and 15 GB of RAM and no GPU.
  - No suggestion/approval objects yet: the AI recommends in text and the manager acts through the existing
    workflows.


### AI-1 — Origami Intelligence: Ask Origami and explained insights (branch `claude/origami-intelligence`)
- **Farm problem:** the analyses existed (milk-drop investigation, feed performance, stock forecasts), but a manager
  had to know where each one lives and read its figures; there was no way to ask "why did Luna's milk drop?" in
  Arabic or English and get an answer tied to the records.
- **The user can now:**
  - ask Origami about milk, feed or stock, in English or Arabic, from the Intelligence page or from an animal, the
    Milk page or the Feed page;
  - read the records' answer at once (facts, records counted, assumptions, missing data, uncertainty), then the local
    model's wording of it when the farm runs one;
  - as a manager, see the milk and feed insights by severity, the modules withheld from them and the outcomes of
    handled priorities;
  - as a worker, see the insights on the page with their actions only.
- **Origami detects or calculates:** nothing new. The evidence comes from the existing services: the milk-drop
  investigation, feed performance, stock cover and the daily milk series. The milk forecast picks, by a rolling backtest, among
  the last day, a 7-day mean, a 14-day drift and (when StatsForecast is installed) AutoETS, and reports the backtest
  error as its range.
- **Rules kept:**
  - The model only words verified results. Every number in a sentence must be in the facts that sentence cites; a
    dose or an unknown citation rejects the text; the records' answer is shown instead and the rejected text is kept
    for the manager.
  - Medication and dose questions are answered by rule; the model is not asked.
  - Retrieval is read-only and permission-filtered: a module the user cannot see is withheld and named. The model
    runs no SQL and changes no record.
  - No numeric confidence: support is said in words, with the reasons.
  - Offline, Ask is disabled; cached insights show their age; the panel says how many records are still in the
    outbox and not yet in the answer.
  - Each farm sees only its own questions; every question is kept with its evidence and audited.
- **Tested:** `tests/test_intelligence.py` (14); `tests/test_intelligence_forecast.py` (8, one only where StatsForecast is installed); `test/records/intelligence_test.dart` (6); a real-model evaluation
  (`docs/evaluations/AI-EVALUATION-2026-12-03.md`).
- **Still incomplete:**
  - Crops, procurement and inventory pages have no Intelligence panel yet; crops are out of the evidence.
  - Arabic wording by `qwen3.5:4b` omits figures and adds small phrases the number check cannot catch.
  - `qwen3.5:9b` and GPU speed are not evaluated; on 4 CPUs an answer takes 23–70 s and about 6 GB of RAM.
  - No scikit-learn model and no pgvector: the farm's history is too short to justify either.
  - Insights are computed on request, not cached on the server.

### W13 — Residue hold, connected findings, supplier quality (branch `claude/w13-workflow-intelligence`)
- **Farm problem:** a positive antibiotic screen raised an alert but did not stop the milk; a cow's milk drop, her high cell
  count and her health note were three separate cards; the cheapest feed supplier was recommended even when their last lots
  failed aflatoxin or were quarantined.
- **The user can now:**
  - record a lab sample on the day it was taken ("Sampled on");
  - see "The tank is held" before typing a sale;
  - see one card per cow with her related findings and "About 8 L a day less, about 4.40 USD a day at the last milk price";
    act on it once;
  - in a purchase proposal, see every supplier's quote with their record on this farm, and pick another than the one
    recommended (EN/AR, tablet and web).
- **Origami detects or calculates:**
  - from a positive cow residue screen, a withdrawal window from the sample until a later negative one. Her milk recorded
    since the sample is held for review; new milk is refused unless withheld;
  - from a positive tank screen, a tank hold: no sale and no collector handover until a negative tank sample;
  - the litres a drop costs a day and their value at the last recorded milk sale price (none recorded: the litres only);
  - per supplier over a year: lots received, over a lab limit (latest result per analyte, so a passing retest clears it),
    quarantined/blocked/recalled, partly rejected at receipt.
- **Rules kept:**
  - The hold is in the records only. Nothing says the physical tank was closed: the critical item tells the manager to
    close it, keep the collector away and record what was done with its milk.
  - Nothing already sold is changed.
  - A voided sample no longer judges anything.
  - The supplier record is evidence for a recommendation, never a block: the manager may order from any quoted supplier.
  - No supplier history is "unknown", never "good".
  - A situation cannot be dismissed while one of its findings is critical.
- **Also fixed:**
  - `test_reproduction_dates_become_work` failed whenever it ran after 18:00 UTC. The test put the due date at now + 54 h,
    which is a third calendar day; it now uses a date two days ahead, matching the calendar-day rule.
  - A priority card drawn before the access had loaded never showed its menu; it now watches the access.
- **Tested:**
  - `tests/test_residue_hold.py` (3);
  - `tests/test_connected_findings.py` (3);
  - `tests/test_procurement_proposals.py` (+2: passed over with why, retest clears, rejections, a year's window);
  - `test/records/connected_findings_test.dart` (4);
  - `test/records/milk_sales_test.dart` (+2: sample date, tank-held banner).
- **Still incomplete:**
  - The residue rule is the farm's default (until a negative retest), not a vet-approved per-drug rule.
  - The tank hold does not compute which cows contaminated it.
  - The money impact uses the last sale price, not the contract price.
  - The supplier record is not on the Buying tab.
  - A situation joins findings by animal only (not by group, or by feed lot across animals).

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
  so nothing is counted twice); no payroll run, payslips or advances; no worker self clock-in; coverage compares the same
  scope only (a species-wide responsibility does not cover one group).

### W10 — Where the hours went and what each piece of work cost in labour (branch `claude/w10-labour-attribution`)
- **Farm problem:** wages were one lump; nobody could say what the dairy herd, a greenhouse cycle or a repair cost in labour,
  hours at work were never set against hours on work, and the cow profitability report took labour only from expenses.
- **The user can now:** on the Employees page, see each person's day — hours at work (attendance) against hours on work, and
  the hours on no work — and put time on a group, crop cycle, open work order or activity in three taps (the work, the hours,
  defaulting to the unallocated hours, save), with an optional task; correct an entry by voiding it with its reason. Work
  already recorded with hours (crop operations, work order labour, visit rosters) shows as it is and is not entered twice.
  The month's labour by work: hours and cost per target with its cost centre, "partial" where hours are unpriced, totals
  allocated and unallocated, cost per centre, and on a tap every line: who, which day, which rate, which record. Offline,
  an entry waits in the outbox with its client reference (EN/AR, tablet and web).
- **Origami calculates:** each hour priced at the rate in force that day — hourly × hours; a daily rate or a monthly salary
  per calendar day spread over the larger of the hours at work and the hours on work; LBP at that day's exchange rate; a
  recorded labour cost on a crop operation or work order kept as it is. Unpriced hours carry their reason (no rate, no
  attendance hours, no attendance, no exchange rate), never zero. Cow profitability: work on a cow or group goes to it
  (a group's cost shared among its members that day), other dairy work to dairy overheads, the rest elsewhere; staff wage
  expenses are not added on top once attendance exists (no double count with future payroll); contractor labour still counts.
  Crop margins and work orders add labour priced from rates.
- **Origami detects:** a person with more hours on work than at work, work on a day without attendance, and a target whose
  labour cost is at least 1.5× (and $20 above) the period before, with hours, people and the baseline as evidence and an
  action — in Today's Priorities on farms that record work time.
- **Rules kept:** an entry is never edited (void with a reason, then record again); one client reference is one entry; the
  same hours on the same target and day is a retry, different hours there is a conflict; time already on a crop operation
  or work order that day is refused (no double allocation); hours 0–24; people record their own time, others' need the
  Employees create right; money only with Employees approve or Finance. No expense, payroll or cash is created.
- **Tested:** `tests/test_labour_attribution.py` (4: the 8 h scenario at $40/day — dairy $15, greenhouse $10, work order $5,
  2 h and $10 unallocated, cost centres, profitability and crop margin; retries, duplicates, corrections, overallocation;
  missing rates and permissions; high cost against the previous period); Flutter `work_time_test.dart` (5). Migration
  `f6c8e0a2b4d6`.
- **Still incomplete:** task choice
  is a fixed list; a group's labour is shared equally among members, not by need; the high-cost baseline is only the
  previous equal period.

### W11 — My work today, and dairy labour per litre (branch `claude/w11-my-work`, stacked on W10)
- **Farm problem:** only a manager could put hours on work (W10), long after the day, from memory; and dairy labour had no
  unit to compare months by.
- **The user can now:** on My Day, a worker sees their own hours today — at work against on work, and what is left — and
  the work they look after as chips (their groups and animals, their species as its activity, their fields' active crop
  cycles). One tap on a chip opens with that work chosen, their duty there as the task (milking, feeding, crop care) and the
  hours left; choosing the hours and saving is two more. "Other work" lists their own work first, then the farm's. Their own
  entry is corrected with its reason. The day sent is the farm's day from the server. Offline, an entry waits in the outbox
  with its client reference (EN/AR, tablet and web). The labour cost card shows dairy labour per litre milked.
- **Origami calculates:** dairy labour (priced hours on dairy cows and groups and the dairy activity) per litre milked on
  the same farm days, against the equal period before (only when that period was complete); "partial" while a dairy hour is
  unpriced; nothing without dairy work or milk. Money only with Employees approve or Finance.
- **Rules kept:** a person records only their own time without the Employees create right (W10's server check); duties
  that are not tasks (observation, egg collection) are not offered as tasks; the card is hidden for someone not at work with
  no work and nothing to look after.
- **Tested:** `tests/test_labour_attribution.py::test_my_work_suggestions_and_dairy_labour_per_litre` (suggestions from
  group, field and species responsibilities; own entry; $20 of dairy labour over 200 L = 0.10 per litre; no money without the
  right); Flutter `my_work_test.dart` (4) and the layout sweep.
- **Still incomplete:** no clock-in by the worker (attendance is still the manager's); per litre uses every litre milked,
  not saleable litres; no per-head figure yet.

### W12 — Clock in and out on the worker's own tablet (branch `claude/w12-clock-in`)
- **Farm problem:** attendance was typed by the manager, often late and from memory; hours at work were guessed, so the
  unallocated hours (W10) and the labour cost were guesses too. A worker could not say they had arrived.
- **The user can now:** on My Day, a worker taps "Clock in" when they start and "Clock out" when they leave. The time sent is
  the tablet's at the tap, so a tap made offline keeps its real time and a resend from the outbox is the same record. The
  shift shows "At work since 06:02 · 3.5 h so far", then "Worked 06:02–14:10 · 8.1 h". On the Employees page the manager sees
  "In since 06:02" and "Own tablet" on that day, and sets the time out of a shift left open (EN/AR, tablet and web).
- **Origami detects or calculates:** hours at work from the times in and out (feeding W10's unallocated hours and the pay of
  the day); a shift clocked in more than 14 h ago and not clocked out — an item on Today's Priorities, because that day's
  labour cost is partial until the time out is set; a time in the future (a wrong tablet clock); a clock-in over a day the
  manager recorded absent, on leave or sick.
- **Rules kept:** clocking in is the day's one attendance record (present, time in); clocking out completes that open
  record once (time out, hours) and never rewrites it — a wrong day is voided with its reason and recorded again, as in W9.
  A worker cannot close their own shift more than 14 h after clocking in (that is a forgotten clock-out, not a shift): the
  manager sets the time they left (Employees edit), up to 24 h, a night shift running past midnight included. A forgotten
  shift does not block the next day's clock-in. Audit and events: `attendance_clocked_in`, `attendance_clocked_out` (with who
  closed it).
- **Connected:** attendance (W9), work time and labour pricing (W10), My work today (W11), Today's Priorities, outbox.
- **Tested:** `tests/test_clock_in.py` (3: in/out, replay and refusals, the hours in the day sheet, audit and events; future
  time and a recorded absence; a forgotten shift: item, not blocking, worker refused, manager closes, item gone);
  `test/records/clock_in_test.dart` (5: in at the tap and out, offline waiting with its time, forgotten shift said, the
  manager sets the time out, Arabic).
- **Still incomplete:** no farm setting to turn self clock-in off or require the manager's confirmation (the manager sees
  "Own tablet" and can void); no location, QR or photo check at clock-in; breaks are not deducted; no clock-in for someone
  else on a shared tablet (the manager records them as in W9).
