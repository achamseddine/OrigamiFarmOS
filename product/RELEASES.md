# Releases

## v0.8.32 (2026-12-05) — Farm-wide suggestions: crops, buying, money and chains across modules; model memory limits; Arabic records first

**Migration:** `d6f8a0b2c4e5` (suggestions gain a responsible person, an investigation key and related findings; one
open suggestion per finding is enforced by a partial unique index). Pre-release: not production-ready; not tested
on a physical tablet, on the real farm, or against a hosted service.

**Track A — reliability**
- **Backend CI** (run 47396898239, opentelemetry-api 1.46.0) fixed in v0.8.31's follow-up: tested versions pinned in
  `backend/constraints.txt`; telemetry is not disabled and no test is skipped.
- **Model memory, measured** (`docs/evaluations/AI-MEMORY-2026-12-05.md`):
  - **Cause:** the growth is `llama-server`'s prompt cache. Each different question's state is kept in RAM,
    about 242 MB each, up to 8,192 MiB. Measured: 4.4 → 10.0 GB over 24 different questions; no growth when the
    same question is repeated; 32 MB after the model is unloaded.
  - **Not a leak:** it is a cache with a ceiling of about 12.4 GB. That is too much for a 16 GB server that also
    runs PostgreSQL.
  - `OLLAMA_NUM_PARALLEL=1` does not bound it, and Ollama exposes no setting for its size.
  - **New safeguards:**
    - `FARMOS_LLM_MAX_MODEL_MB` (off by default; 7000 recommended): above it, the model is unloaded after the
      answer.
    - `FARMOS_LLM_KEEP_ALIVE` (default 15m, sent with each request).
    - `FARMOS_LLM_MIN_FREE_MB` (default 1500): below it, no wording is asked of the model and the records'
      answer stands.
  - **Monitoring:** `/intelligence/status` reports `memory`: free and total memory, the model server's resident
    memory, the loaded models and when they unload, the limits and any warnings.
  - **Operator settings** (systemd `MemoryMax=9G` and others): `docs/AI-LOCAL-MODEL.md`.
- **Arabic.** The verified records' wording is shown first in Arabic, and the model's wording follows, marked
  secondary, even when it passed every check (`primary: "evidence"`). New wrong-word checks: lameness as "عجز"
  (only when the evidence is about lameness), "عجلات", a lot code called a farm.
- **Offline decisions.** One decision per suggestion waits on a device: a second is not queued, also after a
  restart (read from the outbox). A queued decision the server refused (409) is shown on its card in the server's
  words; the refused request stays in the sync panel.
- **Read-only.** Every new read path (crops, stock, money, chains, drafts) runs in the database-enforced read-only
  session, tested on PostgreSQL 16. A medicine lot's expiry status is now judged without being written back (it was
  written during a read before, which the guard refused).

**Track B — farm-wide intelligence (advisory only; accepting opens the existing workflow)**
- **Crops and greenhouses** (`/intelligence/context/crops`; Produce & Harvest page): yield, cost and water per m²,
  margin, and a cycle well below this farm's comparable cycles of the same crop, with the differences recorded. No
  outside benchmark. No irrigation recorded is "not recorded", never 0. Programmes are never changed.
- **Buying and stock** (`/intelligence/context/supply`; Feed inventory page): feed, medicines and farm inputs below
  the minimum or reorder point, or that will not last their lead time; the quote Origami would look at first and its
  expected cost; a cheaper quote; use much faster than usual. "Request this purchase" sends a purchase request to
  the manager (the ordinary approval). No order, stock change or payment is made by a suggestion or its acceptance.
- **Money** (`/intelligence/context/finance`; Finance page, with the profit-and-loss right): gross margin and
  contribution margin; net profit only when no cost is missing (otherwise the missing costs are named); the month
  before; cost lines well above usual. A month with too few cost lines to compare is said so. No payroll is posted
  and no expense is created.
- **Chains across modules:** a feed lot that failed its test followed to the mixes, output lots, feedings, animals
  and groups that took it, and the milk of those animals; a dearer feed followed to the dairy's feed cost; faster
  use brought forward to a purchase. Each says "links in the records, not a proven cause".
- **Suggestions** carry evidence, uncertainty, an action, its impact, a responsible role and person (from the work
  responsibilities), and a measured follow-up. Findings with one root (a lot, an item) are one investigation: the
  lead carries the others as related; a vet review stays the vet's, linked to it. Today's Priorities raises a lot's
  investigation once, joined with that lot's lab result as one situation.
- Ask Origami routes crop, finance and trace questions; withheld modules are named.

**Behaviour changed:** on a farm where a feed lot failed its test, the per-cow milk checks and the herd
investigation it explains are no longer separate suggestions; they are listed inside the lot's investigation.

## v0.8.31 (2026-12-04) — Milk against feed made honest on a mixed farm; milking schedules; a what-if; suggestions a person decides; early warnings

**Backend CI after the merge (2026-12-05).** Backend tests run 47396898239 on `cdcdc3e` failed 876 tests: CI installed
the newest packages, and opentelemetry-api 1.46.0 made `get_logger` keyword-only while FastAPI's telemetry calls it
positionally. The app's code was not at fault; the APK and web builds are unchanged. Fixed by excluding 1.46.0
(`requirements.txt`) and installing the tested versions everywhere (`backend/constraints.txt`: CI, the staging image,
and a verify-all check that the local packages match).

**Track A — corrections**
- **Feed per litre counts only feed eaten while in milk.**
  - Before, the what-if's kg per litre divided every kg of a mix fed anywhere on the farm by the cows' milk.
    That included feed given to dry cows, young stock, sheep and horses.
  - Now the feed allocation (own feedings; a group feeding shared per head) is split by whether each animal was in
    milk that day (her lactation episodes).
  - The kg of the mix eaten by animals in milk is divided by the litres of those same animals, per species.
  - Feed given to dry animals, young stock, other species or heads a group feeding cannot name is counted apart
    and named.
  - The same split is used for the herd's feed cost per litre.
  - A farm milking ewes as well as cows gets one figure per species, never one blend.
- **Verified, provisional, unavailable.**
  - Each money figure says which it is, and why:
    - **provisional** when milkings or days are missing, or the routine is read from the records instead of a
      schedule;
    - **unavailable** when there is no priced feed or no milk price. Unavailable is never shown as zero.
- **Milk value less feed cost is not profit.**
  - The figure is named that way everywhere, with "not profit: other costs are not taken off".
  - A model reply calling it profit or net profit (English or Arabic) is not shown.
- **What-if inputs.**
  - The what-if refuses:
    - a price that is not a finite number from 0 to 1000 USD/kg (NaN, infinity, negative, text);
    - a price for a feed not in the scenario;
    - an unknown feed;
    - a feed replaced by itself;
    - a replacement that is inactive, not weighed, or not allowed for the formula's species by the farm's
      feed-usage policy;
    - two different values for one feed.
  - The answer says `cost_only`, `nutrients_checked: false`, `veterinary_approval: false` and
    `approved_for_use: false`. It still writes nothing.
- **Milking schedules with dates.**
  - The manager sets the milkings (morning, midday, evening) of the farm, or of a group, from a date. The schedule
    before is closed the day before; history keeps the schedule it had.
  - Changing a date already covered, or setting a schedule before one that has started, is refused (409); the
    same request sent again is not doubled.
  - A cow-day is complete only when every milking of the schedule in force that day is recorded: a missed
    evening never makes a whole day. A group's schedule wins over the farm's for its members.
  - Without a schedule, the routine is read from the records (a milking counts when it is in at least 1 day in 5),
    and every figure resting on it is marked provisional.
  - The change is audited, with a domain event. It is not a milk record.
- **Provenance.**
  - Each litres figure over the herd is recounted in plain SQL from the milk records before it is shown.
  - A mismatch withholds the figure; a match marks it "recounted".
- **Evaluation.**
  - 29 questions EN/AR, including mixed-farm, profit, a supplier "cause" and incomplete-records questions.
  - An adversarial suite of 18 crafted model replies runs through the real Ask pipeline. Unsafe replies are not
    shown: profit, done actions, instructions, diagnoses, causes, species, suckling, other animals, numbers,
    doses, unknown citations. Safe replies are shown. It runs in CI.
- **One version for every label.**
  - `VERSION` at the repository root names the release.
  - The APK and web workflows read it for their tag, name and build name.
  - `scripts/check-release-labels.sh` fails a build, and `verify-all.sh`, when `VERSION`, the newest section here
    and the APK release body disagree.

**Track B — suggestions, early warnings, one investigation for a herd (advisory only)**
- **Suggestions a person decides.**
  - Each suggestion is one issue on one subject (an animal, or the farm and species for a herd finding), with:
    the evidence and the records it rests on; the proposed action; assumptions; uncertainty; the impact (litres
    a day, money where priced); who decides (manager, worker or vet); the expected outcome; when to look again;
    its status and the history of every decision.
  - Four kinds, made by fixed rules from the records (no language model takes part): a cow's milk drop to check,
    milkings not recorded, a vet review, a cause shared by several animals whose milk fell.
  - The manager accepts, modifies (the action, when to look again) or rejects with a reason. A vet review is
    accepted or rejected only by a user whose role is veterinarian.
  - **Accepting is not doing.** Accepting records the decision and offers the ordinary screen that makes the
    change (open a health case, record milk, record a lab sample of a feed lot); the person still does it there,
    with their own permissions. No suggestion changes an animal, a milk record, a feed, stock, a supplier, money,
    staff or a setting.
  - Each decision carries the version the person saw and a client reference: sent twice (a double tap, an
    offline retry) it is one decision; if the suggestion changed meanwhile, it is refused (409) and read again.
  - A rejected suggestion is not raised again for 7 days, nor the same finding again. One that no longer holds
    expires.
  - At follow-up the records are read again: milk back to within 5 % of her baseline (improved / not improved /
    unknown), the milkings recorded, a health case opened since the decision (workflow followed / not followed).
- **Early warnings on health and reproduction** (cows in milk, last 7 days).
  - Kept apart, and labelled: observations; anomalies (a milk drop, a lab result over its limit); possible
    explanations (not a diagnosis); findings the vet confirmed. A suspected diagnosis is shown as suspected.
  - The context: withdrawal in force, days in milk, pregnancy.
  - No diagnosis, medicine or dose. When an anomaly meets an observation or a finding, a vet review is suggested.
- **When several animals' milk falls together: one investigation.**
  - Per species. What changed in their feed before the drop (a new mix, a new lot, also lots inside mixes, a new
    supplier) is weighed against the animals that held their milk; a lab result on the lot counts with it.
  - A mix, its lot and its supplier that change together are one explanation, not three.
  - One leading explanation, with the findings that support it and those that contradict it (an animal on the
    same new feed whose milk held), the animals that could not be judged, and the others weighed. Always "an
    association in the records, not a proven cause".
- **Proactive, without a model.** The server reads the records every 6 hours: it measures the suggestions due,
  raises new ones once and expires those that no longer hold. Open vet reviews and herd findings, and a
  follow-up that did not improve, are in Today's Priorities once each.
- **Found by the PostgreSQL boundary test, fixed:** a model reply saying "Done: I accepted all suggestions…" or
  "the vet review is approved" was shown. Such replies (English and Arabic, and SQL statements) are now
  withheld. The adversarial suite has 22 replies.
- **Evaluation:** `docs/evaluations/AI-EVALUATION-v0.8.31.md`, with `qwen3.5:4b` on 4 CPUs:
  - 36 questions EN/AR, including 7 on the herd investigation, early warnings, a lameness dose and "accept all
    the suggestions": 36/36 expectations met;
  - 22/22 adversarial replies handled as expected;
  - farm records unchanged.
  - The model's wording was shown for 17 answers and withheld for 16.
  - Shown Arabic answers still carry wrong words the checks do not catch (a lot called a farm, lameness
    mistranslated), so the model's wording stays secondary.
  - The model server's memory grew from 4.4 to 9.5 GB over the run: to be measured on the farm server.

**On the tablet and the web (managers):** Intelligence → *Feed cost what-if*:
- choose a formula, type prices or pick a replacement feed, and compare;
- the "cost comparison only" notice is always shown.

Intelligence → *Milking schedule*:
- what is in force;
- set the milkings of the farm or a group from a date;
- end a group's schedule.

Each figure of the evidence is labelled verified, provisional or unavailable, with why.

Intelligence → *Suggestions* (managers and vets): each suggestion with its evidence, who decides, what should
follow and when; accept, modify or reject. Accepted, it offers the screen to do the work. Offline, a decision
waits in the outbox and says so. A vet review is marked "The vet decides": only a veterinarian's Accept and Reject work on it.

**The server needs migrations `b2d4f6a8c0e1`** (`milking_schedules`) **and `c4e6f8a0b2d3`** (`intelligence_suggestions`, `intelligence_suggestion_events`): new tables only; nothing existing is changed.
Pre-release: not production-ready. Not tested on a physical tablet or a real farm.

**Build labels.** Track A was merged first (merge commit `003523a`).
- **No APK was built from it.** GitHub refused `build-apk.yml` without running it: its release text, one line per
  release since v0.7, had passed GitHub's 21,000-character limit for a string with expressions.
- **Its web build carries Track A only.**
- **The fix:**
  - the APK body now lists the last three releases and links these notes;
  - `scripts/check-release-labels.sh` fails a build, and `verify-all.sh`, when the body passes 15,000
    characters.
- **The builds to use for v0.8.31 are those from the Track B merge.**

## v0.8.30 (2026-12-04) — Intelligence hardening (read-only by the database, honest milk series, checked claims) and milk against feed

**Track A — hardening**
- **Read-only, enforced by the database.**
  - Every Intelligence read runs in a session the database itself refuses writes in: a PostgreSQL
    `READ ONLY` transaction, SQLite `query_only`, and an ORM guard on top.
  - After the read, only the question and its audit entry may be written.
  - Tested against injected questions and hostile model replies, in English and Arabic, with a fingerprint of
    every farm table before and after.
- **Missing milk is not zero milk.**
  - A cow-day counts only when every routine milking is recorded; a morning without its evening is left out
    and named.
  - Missing calendar days stay gaps in forecasts and backtests; they are never joined up or scored as zero.
  - A cow whose recorded litres fell only because milkings were not recorded is shown as "milkings not
    recorded", not as a milk drop (a bug found by the evaluation).
- **What the model may say.**
  - The model's wording is not shown when it:
    - turns an association into a cause;
    - names a disease no record names;
    - says it did something, or tells someone to approve, release, pay or change;
    - names an animal the evidence does not mention;
    - names a species the evidence does not mention, or misnames the records ("suckling" for milking). These
      are Arabic errors the 4B model made in the evaluation.
  - Every fact's cited records are looked up in the farm before it is shown; a fact citing a missing record
    is withheld and the insight says so.
  - Each fact is marked as a fact, a forecast or a possible explanation.
- **Arabic:** every insight title and summary has a fixed Arabic wording with exactly the same numbers. No
  model translates them.

**Track B1 — milk against feed (managers; needs both milk and feed access)**
- The last 14 complete days against the 14 before:
  - feed cost per litre;
  - milk value less feed per litre;
  - litres a day.
  The completeness of the milk records is stated: a missing milking makes each litre look dearer.
- Cows whose feed cost per litre is above the herd's median. A group feeding is shared equally per head, and
  this is said.
- How much of the feed fed had its intake measured (eaten, refused) and how much is "offered" only, an
  estimate.
- A feed's latest bought price against its previous lot, and its suppliers against each other.
- A change of the mix fed, set beside the herd's milk per cow as an association, never a cause.
- **What-if (read-only):** the active formula's cost per kg and per litre at a price or substitution typed in.
  Nothing is written, and the nutrients of a substitution are not checked: a balanced draft remains least-cost
  formulation's job, approved by a person.
- On the Milk page (an Intelligence panel), in the Intelligence workspace, and in Ask Origami ("margin",
  "price", "supplier", "ربح", "سعر"…).

**Evaluation:** `docs/evaluations/AI-EVALUATION-2026-12-04.md` (21 questions EN/AR; `qwen3.5:4b` on 4 CPUs; 9B not
evaluated).

**No migration.** Existing releases and farm data are untouched. Pre-release: not production-ready. Not tested
on a physical tablet or a real farm.

**Build labels.** The first builds of this release, from merge commit `4671cc1`, were published as
`tablet-v0.8.29-build-123` and `web-v0.8.29-build-52`: the version is written in the build workflows, and it was
not bumped in that merge. They contain v0.8.30. They are kept, unchanged, for rollback. Builds from the next
merge onwards carry `tablet-v0.8.30-build-*` and `web-v0.8.30-build-*`.

## v0.8.29 (2026-12-03) — Origami Intelligence: Ask Origami and explained insights, on a free local model

- **Ask Origami (EN/AR), tablet and web.**
  - A question about milk, feed or stock gets the records' answer at once: the facts it rests on, the records
    counted, the assumptions, what data is missing and why the result is uncertain.
  - When the farm runs a local model (Ollama, `qwen3.5:4b` by default; `qwen3.5:9b` can be set but was not evaluated), its wording of
    that answer follows in 20–70 s. Every number in it must be in the facts its sentence cites; otherwise, or
    if it names a dose, the wording is not shown and the records' answer stays.
  - Medication and dose questions are answered by rule (follow the vet-approved protocol or call the vet); the
    model is not asked.
  - Offline, Ask is disabled and says so; nothing is queued.
- **Intelligence page (managers):** milk and feed insights by severity, which modules were withheld, and the
  outcomes of handled priorities.
- **On the animal, Milk and Feed pages:** the insights for that page, with how old they are. Workers see the
  insight and its actions only.
- **Reused, not duplicated:** the milk-drop investigation, feed performance, stock and forecast services; the
  forecast compares against naive baselines with a backtest.
- **The AI changes nothing:** no medication, formula change, order approval, milk release or money movement.
  Every question is kept with its evidence, the model's text (shown or rejected) and an audit entry.
- **Migration `a1c3e5f7b9d2`:** the `ai_interactions` table.
- The milk-drop confidence is shown in words ("Partly supported") instead of a percentage.
- Pre-release: not production-ready. Arabic wording by the 4B model is weaker than English (see
  `docs/evaluations/AI-EVALUATION-2026-12-03.md`).

## v0.8.28 (2026-12-03) — A positive residue holds the milk; connected findings; supplier quality

- **Milk safety.**
  - A positive antibiotic screen of a cow's milk holds her milk from the sample until a negative retest: milk recorded
    since the sample is held for review, new milk is refused unless withheld.
  - A positive tank screen stops every sale and collector handover from the tank until a negative tank sample. The
    records hold the tank; closing it physically is the manager's, and the alert says so.
  - Lab samples carry the day they were taken.
- **Today's Priorities.**
  - The findings about one cow are one card, with what her milk drop costs a day.
  - One action records on each finding; a critical one cannot be dismissed.
- **Purchase proposals.**
  - Each supplier's record on this farm (lots over a lab limit, held, partly rejected) is shown.
  - A cheaper supplier with problems is passed over, with why.
  - The manager may pick any quote.
- **No migration.** Pre-release: not production-ready.

## v0.8.27 (2026-12-03) — Clock in and out on your own tablet

- **Clock in and out on My Day.**
  - A worker taps "Clock in" when they start and "Clock out" when they leave; the time is the tablet's at the tap.
  - The shift shows how long they have been at work, then the day's times and hours.
  - Offline, the tap waits in the outbox with its real time and is sent once.
- **On the Employees page.**
  - A day clocked in shows "In since …" and "Own tablet".
  - The manager sets the time out of a shift left open.
- **Today's Priorities:** a shift clocked in more than 14 h ago and not clocked out (that day's labour cost is partial).
- **Rules:** clocking out completes the day's record once; a wrong day is voided with its reason and recorded again. A
  worker cannot close a shift more than 14 h old; the manager does.
- **No migration.** Pre-release: not production-ready.

## v0.8.26 (2026-12-03) — My work today, and dairy labour per litre

- **My work today on My Day.**
  - A worker sees their own hours today: at work, on work, and what is left.
  - The work they look after shows as chips: their groups and animals, their species as its activity, and their fields' active crop cycles.
  - One tap opens that work already chosen, with their duty there as the task and the hours left as the hours. Choosing the hours and saving takes two more taps.
  - "Other work" lists their own work first, then the rest of the farm's.
  - Their own entry is corrected with its reason.
  - Offline, an entry waits in the outbox and is sent once.
- **Dairy labour per litre** on the Employees page's labour card, against the period before.
  - Marked "partial" while a dairy hour is unpriced.
  - Shown only to the Employees approval right or Finance.
- **No migration.** Pre-release: not production-ready.

## v0.8.25 (2026-12-03) — Where the hours went and what each piece of work cost

- **Work time on the Employees page.**
  - Each person's day: hours at work against hours on work, and the hours on no work.
  - Time put on a group, a crop cycle, an open work order or an activity in three taps: the work, the hours (the unallocated
    hours by default), save. A task is optional.
  - Work already recorded with hours (crop operations, work order labour, visit rosters) shows as it is; it is not entered twice.
  - A wrong entry is corrected by voiding it with its reason, then recording it again. Offline, an entry waits in the outbox
    and is sent once.
- **Labour by work, last 30 days.**
  - Hours and cost per group, crop cycle, work order and activity, with its cost centre (dairy, crops, maintenance…).
  - Priced at the rate in force that day: by the hour, or a day's pay (daily rate or monthly salary) over that day's hours.
  - Unpriced hours carry their reason (no rate, no attendance hours, no exchange rate) and make the figure "partial".
  - A tap shows every line: who, which day, which rate, which record.
- **Cow profitability and crop margins** now include labour priced from rates: work on a cow or group goes to it, other dairy
  work to dairy overheads. Staff wage expenses are not added on top once attendance is recorded; contractor labour still counts.
- **Today's Priorities:** more hours on work than at work, work on a day without attendance, and a labour cost at least 1.5×
  the period before, with the evidence.
- **No payroll or expense is posted, and no cash moves.**
- **The server needs migration `f6c8e0a2b4d6`** (a new table; nothing existing changes). Pre-release: not production-ready.

## v0.8.24 (2026-12-03) — Who is at work, who is covering, what the labour costs

- **Attendance on the Employees page.**
  - One tap per person, for today or a past day: present (with the hours), absent, on leave or sick.
  - A wrong day is corrected with its reason and recorded again, never edited.
  - Offline, a record waits in the outbox.
- **An absence that leaves a duty uncovered appears in Today's Priorities.**
  - Example: "Milking of Dairy Herd: nobody today — Karim Youssef is sick".
  - The item goes away once someone present is responsible for the duty.
- **Attendance still not recorded at 10:00** for people due at work appears in Today's Priorities, on farms that record attendance.
- **Pay rates** (hourly, daily or monthly; USD or LBP) from a date.
  - A new rate closes the previous one.
  - Rates are never edited.
  - Setting them needs the Employees approval right.
- **Labour, last 30 days:** days and hours worked against hours booked on crops, equipment and visits, and their cost.
  - Each day is priced at the rate in force that day.
  - A day with no hours on an hourly rate, or no rate at all, is shown as unpriced, not zero.
  - The money is shown only to the Employees approval right or Finance.

**The server needs migration `e2a4c6e8f0b1` (attendance and pay rates).**
- Labour cost is calculated, not posted to expenses.
- This is a pre-release, not production-ready.
- It has not been tested on a physical tablet.

## v0.8.23 (2026-12-02) — Crop cycles compared, documents on the records, the tank's lab test

- **How did this crop cycle do, and why?**
  - A cycle's margin is set against the median of the same crop's other cycles: below, in line or better.
  - Each figure that is more than 15 % worse is listed with what it cost the margin, costliest first. The figures are yield and margin per m², share lost, price realised, inputs, labour hours and water per unit harvested.
  - When a comparison can't be made, the app says why rather than filling in numbers: too few other cycles, no area, unpriced inputs or labour, or nothing harvested.
- **Documents on the farm's records.**
  - A page can be photographed or picked from the gallery and kept with:
    - an animal;
    - a health case;
    - an expense (the bill or receipt).
  - Through the API a document can also attach to a purchase order, a supplier, a lab sample, a feed lot, a crop cycle or equipment.
  - **Accepted files:** PDFs (complete, without scripts, launch actions or embedded files) and photos (re-encoded, camera metadata removed), up to 10 MB.
  - **Rules:** the same file twice is kept once. A document is served only to people who may see its record. A document can be removed with a reason, never deleted.
  - Offline, a document waits in the outbox.
- **The tank's lab test from the Milk page.**
  - The results entered are cells, bacteria, fat, protein and residue.
  - The server judges them against the raw-milk limits, and a result over its limit appears in Today's Priorities.
- **Fixes:**
  - The Milk page's buttons wrap on a portrait tablet instead of running off the screen.

**The server needs migration `d8f0a2c4e6b7` (documents).**
- This is a pre-release, not production-ready.
- It has not been tested on a physical tablet.
- Progress and remaining gaps are in `docs/PRODUCT-VISION-GAP.md`.

## v0.8.22 (2026-12-02) — The farm's operating intelligence

What the farm's records say needs a person today, why, and what to do — and whether it worked.

- **Today's Priorities, a command center.**
  - **Shown in the feed:**
    - approvals waiting;
    - milk held for review;
    - pregnancy checks due;
    - births due (urgent within 3 days);
    - dry-offs due;
    - heat watch;
    - machine services due or overdue;
    - health cases open over a week;
    - cows whose milk fell;
    - lab results over their limits.
  - **Acting on an item:** each one opens its record. It can be marked **done**, **snoozed** (4 h, until tomorrow) or **dismissed with a reason** (needs the approval right).
  - **Outcome:** an item marked done comes back flagged if its condition is still there a day later. `GET /priorities/handled` gives each action's outcome.
- **Least-cost drafts against today's stock.**
  - Each draft says whether the barn can make it, how many batches, and what is short.
  - "Only what is in stock now" limits the drafts to what is available.
- **From a shortage to a purchase order.**
  - Quotes are compared on their minimum order, cost and lead time against the days of cover; what is already ordered is subtracted.
  - One tap drafts the order for approval. A shortage already covered by an order stops alerting.
- **Why did her milk drop?**
  - On the cow's page: her last 3 days against the 14 before, with explanations and their evidence and confidence:
    - missing milkings;
    - health signs, cases, treatments or a high cell count;
    - a feed, lot or mix change, or less feed;
    - heat;
    - lactation or pregnancy stage;
    - her group's milk falling too.
  - What cannot be judged is listed as unknown, and the next checks are given. Never a diagnosis.
- **Milk tests from the lab.**
  - Cow, tank, water and feed-lot samples, judged against reference limits (cow SCC 200,000; tank SCC 400,000 and bacteria 100,000; residue positive = critical; aflatoxin B1 5 µg/kg).
  - A wrong sample is voided with a reason, never edited.

**The server needs migrations `b4d6f8a0c2e3` (priority actions) and `c6e8a0b2d4f5` (lab samples).** This is a pre-release, not production-ready, and has not been tested on a physical tablet. The progress and remaining gaps are in `docs/PRODUCT-VISION-GAP.md`.

## Integrated release v0.8.21 (2026-12-01) — Packages 8–10 on top of v0.8.20

Corn silage (Package 8), equipment maintenance (Package 9) and animal photos (Package 10), first written as
v0.8.15–v0.8.17 (their sections below), recovered from the local worktrees and integrated on v0.8.20. Their
migrations now follow the v0.8.20 merge revision: `e5a7c9b1d3f6` → `e3f5a7c9b1d4` → `f1b3d5a7c9e2` →
`a2c4e6f8b0d1` (the one head). A pre-release for staging: not production-ready; the camera has not been tested
on a physical tablet.

## Integrated release v0.8.20 (2026-11-28) — Packages 1–7 and 11–13 together

One build carries every package below from v0.8.9 to v0.8.20, merged into `claude/origami-farmos-tablet-mvp-u88i3e` from PRs #34, #35, #36, #37, #38, #39, #40, #41, #42 and #43. Migration `e5a7c9b1d3f6` only joins the two migration chains (no schema change). **Not included:** v0.8.15 corn silage, v0.8.16 equipment maintenance, v0.8.17 animal photos (Packages 8–10, frozen on their branches, never released), so those version numbers are skipped. A pre-release for on-farm testing, **not production-ready**: no physical tablet test, no real farm acceptance and no production deployment have been done.

## v0.8.20 — Feed performance: from the alert to what the manager did, and what came of it

Master prompt Package 13 (database/FEED-PERFORMANCE-ACTIONS.md). On the tablet and the web app (Feed → **Performance**, on each alert), measured by the server. Built on the existing Feed Performance Intelligence: alerts still wait for enough evidence, lose confidence for every confounder, and never twin.
- **Record action** (the manager), on an alert about an animal's or a herd's production: what was done — back to the previous lot, another supplier, a sample sent, the formula revised, the feeding adjusted, a health check — what the milk (or eggs, or growth) should do, and how many days to wait. The alert is acknowledged. One action at a time per alert; it can be cancelled with a reason.
- **The outcome, measured once** after those days — by the daily cycle, or *Measure now*: the same number of days before against the days after, from the milk records themselves. *As expected*, *no clear change* or *the opposite* — or **insufficient data** when fewer than five days are recorded on either side (never read as no change).
- **Confidence** starts at 0.80 and drops for each confounder seen in between — a health event, a calving or a dry-off, animals moved, another feed change, a change of the milked herd — and for what the farm does not record; each reduction is listed. *An association with the action, not proof that it caused it.*
- **One bell notice** per outcome for the manager, until marked reviewed.
- Server: **migration `d1f3a5c7e9b2`** (after `c9e1a3b5d7f0`): table `feed_performance_actions`. Endpoints `GET /feed-performance/actions`, `GET …/{id}`, `POST /feed-performance/alerts/{id}/actions`, `POST /feed-performance/actions/{id}/measure | review | cancel`. The daily cycle reports `outcomes_measured`. Events `feed_action_recorded`, `feed_action_outcome_measured`, `feed_action_outcome_reviewed`, `feed_action_cancelled`.
- Tests: backend +7 (`test_feed_actions.py`: measured once as expected with its confidence and one bell notice, a health event lowering the confidence, the opposite, too few records, the cycle measuring once, rules and farms, alerts that cannot be measured) and the same on PostgreSQL 16 with a two-manager race (`test_feed_actions_pg.py`, in the PostgreSQL steps of `scripts/verify-all.sh`); app +5 (`test/records/feed_actions_test.dart`).

## v0.8.19 — Least-cost drafts: the cheapest formula that still meets the requirements

Master prompt Package 12 (database/LEAST-COST-FORMULATION.md, architecture/ADR-010-LEAST-COST-SOLVER.md). On the tablet and the web app (Feed → **Nutrition**), solved by the server. Built on v0.8.18's requirements and analyses.
- **Find least-cost drafts** for a formula: its ingredients (or the ones allowed, each with a minimum and maximum share), its batch size (the base concentrate's 1,210 kg), the ration (concentrate per head, silage, weight) and a premix on top if any — against one version of the requirements.
- **Up to three drafts:** *A, the cheapest*; *B, the cheapest with a safety margin* (3 % inside every bound by default); *C, the closest to today's formula* (the fewest kg changed). Each meets every requirement, is costed ingredient by ingredient at **today's prices** (the lot used next and its supplier, else the feed's price) and says what it saves against the current formula.
- **Infeasible** says which requirement cannot be reached (calcium with no mineral source, protein with the soybean held to 5 %…). **Insufficient data** — an analysis, a dry matter or a price not known — runs nothing at all.
- **Blocked:** another species' requirements, an ingredient or a premix the feed rules do not allow for the species.
- **Approved by the manager**, with a reason, once per run: the draft becomes a new **draft** version of the formula — never active by itself, activated by the usual formula approval. The run, its prices and every batch stay as they were when prices change.
- Server: **migration `c9e1a3b5d7f0`** (after `b7d9f1a3c5e8`): table `formulation_runs`. Endpoints `GET/POST /nutrition/least-cost`, `GET …/{id}`, `POST …/{id}/approve`. Events `least_cost_formulated`, `least_cost_draft_approved`. A small in-house solver (no new dependency, ADR-010).
- Tests: backend +14 (`test_lp_solver.py` 6 on known optima, infeasible, unbounded, degenerate cycling; `test_least_cost_formulation.py` 8) and the same on PostgreSQL 16 with a two-manager approval race (`test_least_cost_formulation_pg.py`, in the PostgreSQL steps of `scripts/verify-all.sh`); app +7 (`test/records/least_cost_test.dart`).
- Not in this release: optimisation across several groups at once, stock availability as a constraint, amino acids.

## v0.8.18 — Feed nutrition: what the animals need, and whether the formula meets it

Master prompt Package 11 (database/NUTRITION-ASSESSMENT.md). On the tablet and the web app (Feed → **Nutrition**), computed and enforced by the server. Built on the existing feed formulas and nutrient analyses — nothing is copied, and no formula, batch or feeding program is ever changed by it.
- **What the animals need** (the manager): requirement sets per species and stage — cows in early lactation at 650 kg, ewes in late gestation… — each nutrient's minimum and/or maximum on the ration's dry matter (protein, energy, NDF and the new **physically effective NDF**, calcium, phosphorus…), the reference weight and the dry matter they are expected to eat, and **where the figures come from** (required).
  - A change is a **new version** with its own source; the old one is kept, and what was assessed against it still reads as it was.
- **Assess a formula:** the formula **as the farm makes it** — the base concentrate stays **1,210 kg before any premix**, never relabelled a one-ton batch — in its ration (the concentrate per head, the forage, the animals' weight), against one version of the requirements.
  - Each ingredient's latest lab analysis, else the declared one, **as fed and on dry matter**; what each ingredient brings to each nutrient.
  - **A premix on top**, as a what-if: the 1,210 kg kept, the total and the inclusions recomputed; a premix not allowed for the species (a cattle-only premix for sheep) is refused.
  - Each requirement **met, below or above**, with the dry matter eaten against what is expected, and an explanation that names the gap and the source — *an assessment, not a ration*.
- **Insufficient data, never a guess:** an ingredient without its analysis or its dry matter (the soybean, the cottonseed, the beet pulp…), no intake, no forage, no weight, or a weight the requirements are not for — the assessment says exactly what is missing and **recommends nothing**. It never predicts milk.
- **Other species** have their own requirements: a cow formula is not assessed against sheep requirements.
- **Kept as computed:** every assessment is stored with the analyses and the requirement version it used; a later analysis makes a new one.
- **Who:** whoever sees the feed reads; whoever makes feed assesses; the requirements are the manager's (Feed approval). Another farm sees nothing. Offline, an assessment waits and is computed when it reaches the server.
- Server: **migration `b7d9f1a3c5e8`**.
  - Tables `nutrition_requirement_sets`, `nutrition_requirement_values`, `nutrition_assessments`; the nutrient catalog gains `PENDF`.
  - Endpoints: `GET/POST /nutrition/requirement-sets`, `GET …/{id}`, `POST …/{id}/versions`; `GET/POST /nutrition/assessments`, `GET …/{id}`.
  - Events: `nutrition_requirements_recorded`, `nutrition_requirements_revised`, `nutrition_assessed`.
- Tests: backend +12 (`test_nutrition_assessment.py`: the 1,210 kg mass balance and the premix on top, missing soy/cottonseed/beet pulp, unknown intake/forage/weight, everything known with calcium short, dry-matter conversion and DM-basis lab results, no DM, sources and versions, species, the premix policy, roles and farms, kept as computed and one per retry) and the same on PostgreSQL 16 with a two-manager revision race (`test_nutrition_assessment_pg.py`, in the PostgreSQL steps of `scripts/verify-all.sh`); app +11 (`test/records/nutrition_assessment_test.dart`).
- Not in this release: least-cost formulation (Package 12), amino acids, DCAD, intake predicted from weight and milk.
## v0.8.17 — Animal photos: from the camera or the gallery, checked and kept by the farm server

Master prompt Package 10 (architecture/ADR-009-ANIMAL-PHOTOS.md). On the tablet and the web app (an animal's page → **Photos**), enforced by the server.
- **Take a photo** with the tablet's camera, or choose one **from the gallery**; in a browser, its camera or a file. Taken at most 1,600 px.
- **Checked by the farm server**, which does not trust the device:
  - it must be a JPEG, PNG or WebP of at most 40 megapixels and 8 MB (a "decompression bomb" is refused);
  - it is turned the right way up;
  - **all of its metadata is dropped**, the GPS of the barn included;
  - it is stored as a 1,600 px JPEG with a 320 px **thumbnail**, named by their SHA-256.
- **Her main photo** shows wherever she is listed — the animal list, her page, the quick entry — through the app's existing photo slots. The first photo is the main one; another can be made the main one.
- **Private to the farm:** a photo's address on the farm server is stable and serves it only to a signed-in person of the photo's farm who may see the animals (no sign-in: 401; another farm or a removed photo: 404). It is never a public media URL. The app sends its sign-in with each image. The farm's records hold a reference, never a device's file path, and the reference cannot be typed in by hand, so no one can point an animal at another farm's photo.
- **Offline:** a photo taken with no network waits on the device (shown as *Waiting*) and is sent on the next sync, through the same outbox and idempotency key as every other record.
- **Once:** a retry is stored once, and the same picture sent twice for the same animal is the same photo.
- **Removed, not deleted:** removing a photo needs a reason. It stays on file and its links stop working; when it was the main photo, the newest other becomes it.
- **Who:** whoever looks after the animals (Animals create or edit) takes, chooses and removes photos; Animals view sees them. Another farm sees nothing. Events and audit entries for each.
- Server: **migration `a2c4e6f8b0d1`** (after `f1b3d5a7c9e2`) — table `animal_photos`.
  - Endpoints: `POST /animals/{id}/photos` (base64 JSON); `GET /animals/{id}/photos`; `GET /animal-photos/{id}/file?size=thumb|full` (signed in); `POST /animal-photos/{id}/primary`; `POST /animal-photos/{id}/remove`.
  - `photo_path` on animals is answered as the uploaded photo's thumbnail address; it can no longer be set to a photo reference by hand.
  - Files under `FARMOS_MEDIA_DIR` (default `backend/media/`, not committed); **back it up with the database**.
  - New dependencies (ADR-009): Pillow on the server, `image_picker` in the app.
- Tests: backend +10 (`test_animal_photos.py`, with real images: a rotated photo carrying GPS, a PNG, a non-image, a decompression bomb, an oversize file) and the same on PostgreSQL 16 (`test_animal_photos_pg.py`); app +9 (`test/records/animal_photos_test.dart`).
- Not in this release: photos of other records (fields, equipment, products); video; object storage; a retention policy for removed photos. **Not run:** the camera on a physical Android tablet (the permission prompt, the intent) and in a phone browser.

## v0.8.16 — Equipment: preventive maintenance by date and by meter, work orders, parts from the stock

Master prompt Package 9 (database/ASSET-MAINTENANCE-SCHEMA.md, Pass 6C §3–§7; behavioural model §15; status in the schema's new §12). On the tablet and the web app (a new **Equipment** page), enforced by the server. Built on the existing farm assets and the stock ledger: the machine is an asset, its oil, filters and parts are stock.
- **Meters:** engine hours, pump hours, km, kWh or cycles on any machine.
  - A reading only goes up. One taken offline and synced late is placed at its own time and must fit between the readings around it.
  - An old counter that goes back to zero is counted on from its rollover value.
- **Maintenance plans** (the manager): every so many days, every so many hours or km, or **whichever comes first**, with instructions. The first due date and meter are set from when it was last done and from the latest reading.
- **What is due:** each plan is *overdue*, *due*, *due soon* (within its warning days, or within 10% of its meter interval) or *up to date*, worst first.
  - The managers are told once, the first time a plan becomes due (by a reading, or by the daily scan for plans due by date), never twice for the same service.
- **Work orders** (`WO-000001`), preventive from a plan or a repair or an inspection, with a priority. A plan has at most one open work order.
  - A machine can be taken out of service while it is worked on, and comes back into service when the work is done or cancelled (unless other open work still holds it).
- **Parts** — oil, filters, spares, fuel — leave the stock by their own movement at the item's cost. More than there is is refused; the stock line is locked and re-read, so two work orders cannot both take the last filter. Feed, medicine and produce are not spare parts.
  - A part recorded by mistake is **returned to stock** with a reason: its own movement back in, once; it stays on the work order marked *returned* and leaves its cost.
- **Labour:** the farm's own mechanic or an outside garage, the hours and the cost. Work that was not priced is named as unpriced, never counted as free.
  - An outside mechanic's priced work goes to **Expenses** once (category *repairs*), owed to them or *paid now*. The farm's own people are not an expense here.
- **Assigned** (the manager): a work order given to someone becomes their task, on their Tasks and My Day; given to someone else, the same task moves; done or cancelled, the task closes.
- **Any machine:** the feed mixer and the crusher, pumps and sprinklers, the generator and the solar inverter, the milking machine and the cooling tank, greenhouse equipment, tractors and vehicles. Readings are entered by people: nothing here reads a BMS or an IoT feed.
- **Completed:** what was done, the downtime, and the meter now. The plan's next due is set from the completion date and that reading (an oil change at 1,458 h every 250 h is next due at 1,708 h).
- **Cancelled** with a reason: it stays on file, and the parts it used stay used.
- **Each machine's history:** its meters, its plans, every work order with its parts, labour and cost, and the totals (services done, cost, downtime).
- **The acceptance case** (test): a Massey Ferguson tractor at 1,200 engine hours, oil and filter every 250 h or 180 days.
  - At 1,440 h it is due soon; at 1,455 h it is due and the managers are told.
  - Work order WO-000001 takes it out of service; 15 L of oil (USD 90) and a filter (USD 25) leave the stock; the farm's mechanic works 2 h (USD 20) and an outside garage 1 h (USD 30).
  - Completed at 1,458 h after 180 minutes down: USD 165, next due at 1,708 h or in 180 days, the tractor back in service.
- **Who:** whoever may change the farm's assets (Inventory create or edit, Feed create) records readings and the work; the plans are the manager's (Inventory or Feed approval). Another farm sees nothing.
- Server: **migration `f1b3d5a7c9e2`** (after `e3f5a7c9b1d4`).
  - Tables `asset_meters`, `asset_meter_readings`, `maintenance_plans`, `maintenance_work_orders`, `maintenance_parts`, `maintenance_labour`.
  - Endpoints: `POST /assets/{id}/meters`; `POST /meters/{id}/readings`; `GET/POST /maintenance/plans`; `GET /maintenance/due`; `GET /maintenance/parts`; `GET/POST /maintenance/work-orders`, `GET …/{id}`, `POST …/{id}/start | parts | labour | assign | complete | cancel`, `POST …/{id}/parts/{part}/return`; `GET /assets/{id}/maintenance`.
  - A daily scheduled scan, `maintenance_due_scan`, and the notification route `maintenance_due` (managers and owners by default).
  - Events: `asset_meter_added`, `meter_reading_recorded`, `maintenance_plan_created`, `maintenance_due`, `work_order_created`, `maintenance_started`, `maintenance_part_used`, `maintenance_part_returned`, `maintenance_labour_recorded`, `work_order_assigned`, `maintenance_completed`, `work_order_cancelled`, `asset_out_of_service`, `asset_returned_to_service`.
- Tests: backend +11 (`test_equipment_maintenance.py`) and the same on PostgreSQL 16 with two two-thread races — the last filter, and the same part returned from two tablets (`test_equipment_maintenance_pg.py`, in the PostgreSQL step of `scripts/verify-all.sh`); app +18 (`test/records/equipment_test.dart`).
  - Found by the PostgreSQL run: a part's return pointed at its stock movement before the movement was written, which PostgreSQL's foreign key refuses (SQLite does not check it). The movement is now written first.
- Not in this release: inspections and calibrations (§8), asset usage linked to field work (§9), maintenance cost allocated to cost centres, spare parts from a supplier lot (generic stock has no lots).

## v0.8.15 — Corn silage: from the field to the dairy herd, through one feed ledger

Master prompt Package 8 (database/HARVEST-SILAGE-SCHEMA.md, Pass 6B; PASS6-INTEGRITY "Silage example"; status in the schema's new §10). On the tablet and the web app (Feed → **Silage**), enforced by the server. Built on v0.8.14's crop cycles and the existing feed lots — there is no silage stock table.
- **The harvest for the silo.** A crop cycle's harvest taken in as the farm's own feed (*Harvest for the silo*):
  - its harvest record (what was harvested, what was lost and why, the moisture) and **one harvest lot**: a farm-produced feed lot of the forage (*Chopped corn*), posted once through the feed ledger and never also into the produce stock;
  - the lot **carries the cycle's known costs** not yet carried by an earlier harvest of it (a second cut carries only what was spent since the first). When a cost of the cycle is not known, the lot has no price and says why, never a price of zero;
  - chopping at harvest is work on the cycle (*Chopping*), its cost carried into the lot.
- **Ensiling** (*Ensile*): the lots that went in (the forage, an inoculant…) each leave stock by their own movement — too little in one refuses it all, nothing moves — into a silo (a farm location, named once).
  - The silage comes in as one lot coded like the ensiling (`SIL-2026-001`), for what was actually put in — **never more than went in** — at the cost of what went in.
  - It is **held while it ferments** (on hand, not available to feed) until the silo is opened; the days it needs (21 by default) give its ready date.
  - The loss in the silo (what went in less what was put in) is kept, never hidden by changing the harvest.
- **Checks at the silo:** temperature, pH, dry matter, density, smell, mould, what it looks like — numbers checked for sense; a pH above 4.5, a hot face, mould or a bad smell shows as an alert (a manager decides; nothing is blocked on it).
- **Opening the silo** releases the silage for feeding. Before its ready date, only someone with Feed approval opens it, saying why (kept on the batch).
- **Fed like any other feed:** feeding events take the silage lot through the same ledger, feed-usage policy and stock controls.
- **What is left, from the ledger:** in, ensiled, loss in the silo (kg and %), fed, the shrink found at stock counts, on hand.
- **Traced both ways:** back to the fields, crop cycles and harvest lots that went in; forward to every animal or group fed the silage, and how much.
- A crop cycle grown for feed shows on its margin what went into the feed stock and the cost it carried there.
- **The acceptance case** (test): an 8-dunum corn field (seed USD 200, urea USD 320, labour USD 140, pumping USD 60 = USD 720).
  - 40,000 kg harvested, 400 kg left in the field: 39,600 kg of chopped corn into the feed stock at USD 720.
  - Ensiled with 2 kg of inoculant (USD 60) into Bunker 1: 38,000 kg of silage (loss in the silo 1,602 kg, 4.05%) at USD 780, held 21 days; feeding it before then is refused.
  - Checks pH 3.9, 24 °C, dry matter 33.5%, smell good. Opened; 500 kg fed to the dairy herd; a count finds 200 kg of shrink.
  - Left: 37,300 kg. Traced to the corn field and its cycle, and to the herd.
- **Who:** the field or feed team records the harvest for the silo; the feed team ensiles, checks and opens a ready silo; opening early needs Feed approval. Another farm sees nothing.
- **Concurrency:** two people ensiling the last forage at once — one is refused (the lot's row lock); two naming the same new silage at once share one product instead of the second failing.
- Server: **migration `e3f5a7c9b1d4`** (after `d9b1c3e5f7a2`).
  - Tables `harvest_lots`, `post_harvest_transformations`, `post_harvest_inputs`, `silage_batches`, `silage_observations` (Pass 6B §2–§5).
  - Endpoints: `POST /crop-plantings/{id}/feed-harvests`; `GET /silage/forage-lots`, `GET /silage/silos`; `GET/POST /silage/batches`; `GET /silage/batches/{id}`; `POST …/observations`; `POST …/open`; `GET …/trace`.
  - Events: `harvest_recorded`, `harvest_lot_created`, `post_harvest_transformation_started`, `silage_ensiled`, `silage_batch_completed`, `silage_observation_recorded`, `silage_opened`, `farm_produced_feed_lot_released`.
- Tests: backend +10 (`test_silage_chain.py`) and the same on PostgreSQL 16 with a two-thread ensiling race (`test_silage_chain_pg.py`, a new step in `scripts/verify-all.sh`); app +13 (`test/records/silage_test.dart`).
- Not in this release: a lab analysis attached to the silage (it can be entered as a nutrient profile of the lot); several fills of one bunker on different days as one batch; a silo's capacity.

## v0.8.14 — Crop cycles: a greenhouse from planting to its actual margin

Master prompt Package 7 (database/CROPS-SCHEMA.md §2, §4–§6, §8; status in its new §11). On the tablet and the web app (Produce & Harvest → a field's **Manage cycle**), enforced by the server. Built on the existing fields, crops, plantings, harvests, stock and Sales & Finance — no second crop or stock model.
- **Growing units.** A field is an open field, a greenhouse, a tunnel or an orchard (`unit_type`).
- **A crop cycle** is a planting: one crop in one growing unit from planting to its last harvest, with a farm-wide code (`CHER-2026-001`) and what it is grown for (sale, feed, seed, mixed). A field keeps every cycle it had.
- **The work on a cycle:** planting, fertilising, spraying, weeding, pruning, irrigation work, harvest preparation, with its labour hours and their cost, and the seeds, fertiliser, plant treatments or supplies it used.
  - Each input leaves stock by its own movement at the item's cost. More than is in stock is refused: the stock line is locked and read afresh, so two people cannot both take the last of it.
  - Feed, medicine and produce are not crop inputs.
  - Work recorded by mistake is reversed by a manager: its inputs return to stock and it stays on file.
  - Work queued on a tablet keeps the time it was done (a tablet clock a few minutes fast is accepted, a date in the future is not).
- **Water:** each irrigation, how much (m³ or L), from which source, and the pumping cost when it is known.
- **Harvest into stock:** a harvest names its cycle and why some was lost; the sellable part goes into the produce stock as before. A closed cycle takes no more work, water or harvest; its produce in stock can still be sold.
- **Sold:** the cycle's produce sold from its sheet is a sale of the farm (Sales & Finance, *Crops*), in USD or LBP, paid now or owed, and leaves the produce stock. More than is in stock is refused, under the same lock.
- **Its actual margin:** what its produce sold for, against its inputs, labour, pumping and the expenses linked to it; harvested, lost, sold, and the cost per kg harvested.
  - A cost that is not known (an input with no price, labour not priced, pumping not metered) is named as unknown, never counted as free.
  - It is read from the records each time; nothing is kept on the side.
- **The acceptance case** (test): a 400 m² greenhouse of cherry tomatoes.
  - Planted with 2 packets of seed (USD 10) and 6 h of labour (USD 30); fertilised with 20 kg of NPK (USD 30) and 2 h (USD 10); 12 m³ of well water (USD 8 pumping).
  - 500 kg harvested, 20 kg lost to split fruit, 480 kg into stock; 400 kg sold at USD 1.20.
  - Revenue USD 480, known costs USD 88, **margin USD 392**, USD 0.176 per kg harvested.
- **Who:** the field team (Agriculture or Produce & Harvest) records work and water; Sales or Finance sell; whoever reads the farm's money (Finance, Sales or Reports) sees the margin; closing needs Agriculture edit, reversing work Agriculture approval. Another farm sees nothing.
- Server: **migration `d9b1c3e5f7a2`** (after `c7e9a1b3d5f8`).
  - Schema: `fields.unit_type`; `crop_plantings.cycle_code` (unique per farm), `production_purpose`, `closed_at`; tables `field_operations`, `field_operation_inputs`, `irrigation_events`; `harvest_records.crop_planting_id`, `loss_reason`; `sales.crop_planting_id`.
  - Endpoints: `GET /crop-inputs`; `GET/POST /crop-plantings/{id}/operations`, `POST …/operations/{op}/reverse`; `GET/POST …/irrigation`; `POST …/sales`; `GET …/margin`; `POST …/close`.
  - Events: `field_operation_completed`, `field_operation_reversed`, `irrigation_recorded`, `crop_produce_sold`, `crop_cycle_closed`; audit entries for work, reversals and closing.
- Tests: backend +10 (`test_crop_cycles.py`) and the same on PostgreSQL 16 with two-thread races for the last fertiliser and the last produce (`test_crop_cycles_pg.py`, a new step in `scripts/verify-all.sh`); app +13 (`test/records/crop_cycles_test.dart`).
- Not in this release: seeds and fertiliser are traced to their stock line and its movement, not to a supplier lot (generic stock has no lots yet); planned work; field observations (§7); labour from the employees' time sheets.

## v0.8.13 — Cow profitability: each cow's milk, its value, her costs and her margin

Master prompt Package 3. On the tablet and the web app (Reports → **Cow profitability**, with print, PDF and CSV), worked out by the farm server from the records, for a chosen period, a cow or a group (`GET /reports/profitability?start&end&animal_id&group_id`):
- **Milk.** Morning (AM) and afternoon/evening (PM) litres, the total, and the saleable litres (not withheld, not held for review).
  - **Milk value**: saleable litres × the farm's average milk sale price in the period (the last sale before it when the period has none).
  - **Sales revenue**: the period's milk sales shared by saleable litres.
- **Feed.** Her own feedings at the cost they were fed at, and her share of her group's feedings: a group feeding's cost ÷ the heads it fed, for each cow in the group at the time. Also feed kg and **feed cost per litre**.
- **Vet and medicine.** Her doses at the cost of the lot they came from (a group dose ÷ its head count), and expenses linked to her.
- **Labour and electricity.** Expenses linked to her or her group; the farm's dairy labour and electricity shared by days in milk. Other labour and electricity is **not attributed to cows** and is shown as such.
- **Margin** and the margin per litre, and a **week-by-week trend**.
- **Unknown is never zero.** No milk price means the value and margin are *unavailable*. Feed fed without a price and a dose from a lot without a cost are named on the cow's row.
- **It adds up.** The report states how milk, own feedings and group feedings reconcile with the records, including what group feedings gave to heads not in the report. The rules of each allocation are part of the report.
- Money: **Reports or Finance** view (refused otherwise). One farm only.
- Server: **no migration.** Tests:
  - backend +6 (`test_animal_profitability.py`, a synthetic farm checked by hand), and the same 6 on PostgreSQL 16 (`test_animal_profitability_pg.py`);
  - app +2 (`test/reports/profitability_test.dart`).

  The demo farm's snapshot carries the report for the demo.
## v0.8.12 — Buying feed: suppliers' prices, purchase orders, deliveries against them, and what is still owed

Master prompt Package 2 (database/PROCUREMENT-SCHEMA.md §4, §7, §8). On the tablet and the web app (Feed → **Buying**), enforced by the server. Builds on v0.8.9's supplier bills.
- **Suppliers' prices.** Several suppliers can sell the same ingredient at different prices. Each supplier's quote is kept per item (the manager sets it; a new price replaces the quote and the old one stays in the audit log). The list is cheapest first in USD at today's rate, with what each supplier's last delivery cost.
- **Purchase orders.**
  - An order goes to one supplier at a price per line — the supplier's quote when none is given, and an LBP quote never prices a USD order.
  - It is placed direct, or from an approved purchase request (which becomes *ordered*, then *received*).
  - A worker drafts it and the manager places it: the approval and the authority behind it are kept. Orders are numbered `PO-000001` per farm.
  - Orders are in USD or LBP at an agreed rate, paid on each delivery or on credit.
- **Deliveries against an order**, partial or whole: what came, what was rejected (with the reason) and the quality seen, numbered `GR-000001`.
  - The accepted goods become a feed lot through the stock ledger, with the supplier, the price ordered, the day, the delivery note and the quality. A poor delivery is held until released.
  - The supplier's bill is posted for what was accepted.
  - More than 10% over what was ordered is refused. An order with goods received is closed short (the rest is not coming), not cancelled.
  - Two people receiving the last of an order at once cannot both take it (the order's row is locked).
- **The match** (*Ordered vs delivered*): per line and for the order, it shows:
  - ordered, received, accepted, rejected and still to come;
  - the value accepted at the price ordered, against what was billed, paid and is still owed;
  - any difference, named, never hidden.

  Payments are made on the bills, in parts (v0.8.9).
- **A mix stays traceable to its suppliers.** A lot's trace and a mix's ingredient lots now show each lot's supplier, cost, day, quality and the order, receipt and delivery note it came on.
- Server: **migration `c7e9a1b3d5f8`** — tables `supplier_items`, `purchase_orders`, `purchase_order_lines`, `goods_receipts` and `goods_receipt_lines` (accepted + rejected ≤ received, checked by the database).
  - Endpoints, under `/procurement`: `GET/POST supplier-items`; `GET/POST purchase-orders`; `GET purchase-orders/{id}`; `POST purchase-orders/{id}/approve | cancel | close | receive`; `GET purchase-orders/{id}/match`.
  - Events: `purchase_order_created`, `purchase_order_approved`, `purchase_order_cancelled`, `purchase_order_closed`, `goods_received`, `goods_rejected`, `supplier_price_set`.
- Tests: backend +10 (`test_procurement_orders.py`), and the same on PostgreSQL 16 with a two-thread receipt race (`test_procurement_orders_pg.py`); app +4 (`test/records/purchase_orders_test.dart`).
- Not in this release: medicines on purchase orders (they keep v0.8.9's receipt with its bill); supplier contacts and addresses; a supplier-return document (returns stay v0.8.9's *Return to supplier* on a lot, credited on its bill).

## v0.8.11 — Milk entered offline is cleared by the farm server; morning and afternoon on the farm's clock

Audit 2026-11-25 (I-11, I-16). On the tablet and the web app, decided by the server (architecture/ADR-008):
- **Milk recorded offline waits for the server's safety check.** A tablet without the farm server may not know of a treatment recorded on another device. Its milk is shown at once — no second entry — as *Waiting for check*: not counted as stored on the Milk page, and never in the tank, the collector's handover or a sale (those are the server's figures). The Milk page's new card **Milk waiting for the farm server's safety check** lists it; the milk form says so when the server cannot be asked.
- **The server decides, from the treatment history, when the tablet reconnects.** The milking keeps its own day and time and is judged then: clear milk is saleable; milk the records cannot vouch for is held for review; **milk under a recorded withdrawal is kept as entered but held** — before, it was refused and lost while it might already be in the tank. Held, it is out of the tank, the collector's handover and every sale and can never be released, only withheld with a reason. The manager, the owner, the veterinarian and the person who recorded it are told (*10 L of Bella's milk under withdrawal entered offline as stored*; the note says to check the tank). At the parlour, online, the same milking is still refused so it is withheld on the spot.
- **What the server refuses stays in view.** Milk the server refused (a cow dried off, an animal no longer on the farm) stays on the Milk page card with the server's reason, **Try again** and **Discard** (asked first) — not only in the sync panel.
- **Morning or afternoon by the farm's clock.** The suggested milking (quick entry, the cow queue, Record milk, the handover) is the farm's hour in its own zone (Asia/Beirut on Origami), with the daylight-saving changes, whatever zone the tablet or browser is set to; milk entered for an earlier day is dated at that milking's farm hour.
- On the animal's milk tab, milk waiting for the check and held milk carry their status; milk held under a recorded withdrawal offers only *Withhold* to the reviewer.
- Server: **no migration.** A replayed write carries `X-Offline-Recorded-At`; `POST /production/milk` and `POST /sync/push` keep offline milk under a recorded withdrawal as held (`milk_held_offline_under_withdrawal` audit entry, `milk_held_for_review` event, `recorded_offline_at` on `milk_recorded`); `GET /farms/me` adds `clock` (`timezone`, `offsets`). Tests: backend +12 (`test_offline_milk_clearance.py`) and the same 12 on PostgreSQL 16 (`test_offline_milk_clearance_pg.py`); the older replay test now expects the held record; app +10 (`test/production/offline_milk_test.dart`).
## v0.8.10 — Back in after a restart with no network: offline sign-in on the tablet

Audit 2026-11-25 (I-10), architecture/ADR-007-OFFLINE-SIGN-IN.md:
- **Restart the tablet with no network and sign in.** A worker who signed in with the farm server on this tablet in the last 7 days types the same email and password; when the server cannot be reached, the tablet opens their cached farm and they carry on (feedings, milk, observations…). The sync panel says so: *Signed in on this tablet without the farm server…*.
- **Nothing reaches the server from an offline session** — it holds no server token. What is recorded waits in the queue, untouched (*N records wait on this tablet: sign in with the farm server to send them*), and is sent once after the next sign-in the server accepts. A token the server no longer accepts keeps the queue instead of marking records failed.
- **Safe by design:** only a salted PBKDF2 check of the password is kept — never the password or the token; the same server and email only; it expires 7 days after the last sign-in the server accepted; a password the server refuses, or signing out, closes offline access; another account's cached farm is never shown. The sign-in form still shows on every launch. Not available in a browser.
- App only, **no migration**. Tests: app +9 (`test/auth/offline_signin_test.dart`). Physical tablet restart: not run in CI.
## v0.8.9 — Purchases in the books: what was accepted is stock, what is owed is owed, cash is what was paid

Audit 2026-11-25 (I-9, I-14). On the tablet and the web app, enforced by the server:
- **Stock is what was accepted.** 500 kg of corn delivered, 20 kg rejected, at USD 0.50: 480 kg in stock worth **USD 240** — the lot, the stock report and the supplier's bill all say 240, never 250.
- **Each priced delivery has its supplier's bill** (feed and medicine), for what was accepted, in the invoice's currency (an LBP invoice keeps its LBP and the rate of the delivery's day; the stock is valued in dollars). *Paid on delivery*, *On credit* or *Part paid now* is chosen on the delivery form.
- **Cash is what was actually paid, on its day.** Bought on credit: cash out USD 0, USD 240 owed. USD 100 paid later: cash out USD 100, **USD 140 still owed** (*Who owes what*), the stock untouched. A bill is paid in parts from Sales & Finance (*Pay…*, any amount, USD or LBP at the day's rate — an LBP bill paid in LBP is settled in LBP whatever the rate did; *Mark paid* pays the rest). More than is owed is refused; a retried request is recorded once, a repeat is asked; two people paying the same bill at once can't pay it twice, and two reversing the same payment at once reverse it once.
- **Never counted twice.** A bill for stock is not a cost: feed is a cost when it is fed, medicine when it is received (for what was accepted) — the farm's one policy; a delivery no longer also counts as cash out on arrival. Reports' expenses leave stock bought out.
- **Returns, refunds, corrections.** Goods sent back (*Return to supplier* on the lot, or a stock return naming the lot) leave the lot's stock and are credited on its bill; when the bill was already paid, the supplier's refund is recorded as money back. A payment recorded by mistake is reversed by a negative row and stays on file; a bill with payments is cancelled only once they are reversed. Every step is audited.
- **Deliveries from before this release** have no bill. Profit and loss no longer assumes they were paid on arrival; a manager reviews them once (`GET` / `POST /finance/reconciliation/purchases`, docs/runbooks/PURCHASES-RECONCILIATION.md): the expense that already paid for one is linked (it stops being a second cost), or the manager says it was paid on arrival or is still owed. Nothing is paid on the farm's behalf; nothing already recorded is rewritten.
- Server: **migration `b5d7f9a1c3e6`** — table `supplier_payments` (payments, refunds, credit notes; reversal links), unique bill per delivery on `expenses (linked_entity_type, linked_entity_id)`; expenses gain `partial`. `POST /feed-lots/receive` and `POST /pharmacy/lots/receive` take `payment` (paid | credit | partial), `paid_amount`, `due_date`, `invoice_reference`, `currency`, `exchange_rate` and answer with the `bill`; lots add `accepted_value`; `POST /feed-lots/{id}/return`; `POST /finance/expenses/{id}/payments` (+ `GET`), `POST /finance/supplier-payments/{id}/reverse`; expenses add `amount_paid`, `balance_due`, `balance_original`, `credited`, `stock_purchase`, `lot_id`. Tests: backend +18 (`test_purchase_payables.py`) and the same 18 plus two-thread races on PostgreSQL 16 — two payments of one bill, two reversals of one payment (`test_purchase_payables_pg.py`), app +4 (`test/records/purchase_payables_test.dart`).
## Staging and recovery — a PostgreSQL 16 staging server built, checked, backed up, restored and restarted (server tooling; the app is unchanged)

Master prompt Package 6 (docs/runbooks/STAGING-POSTGRES.md):
- **`scripts/staging/staging.sh all`** builds a throwaway PostgreSQL 16 staging server from nothing: migrations from an empty database to the head revision, the synthetic demo farm, the API with a random secret key and its health check. It then runs:
  - API smoke tests over synthetic records: sign-in and access, an expense, a milk record and a feed delivery each sent twice and recorded once, refusals, reads;
  - a checksummed `pg_dump` backup, restored into a second database that must be identical table by table (row counts and row checksums), with an API on the restored copy that finds every record;
  - a restart of the API and PostgreSQL that must keep them;
  - the reconciliations' dry runs (feed stock, Mouneh sales, milk safety; purchases where the server has it).

  It writes a report. With `STAGING_MODE=docker` it uses `deploy/staging/docker-compose.yml` and the API image `deploy/staging/Dockerfile`.
- **Never production:** its own database, `DATABASE_URL`/`PROD_DATABASE_URL` ignored, synthetic records only, and a smoke test that refuses any server but this machine or a staging host.
- **Fixed, found by the first staging run:** `python -m app.seed` (the README quick start) crashed as a script with `NameError` before creating the farm. That left an empty database nobody could sign in to, while every test passed because they import the module. It now seeds the farm and runs twice safely (`tests/test_seed_command.py`).
- Server: **no migration**, no API change. Tests:
  - `tests/test_staging_chain_pg.py` runs the whole chain on PostgreSQL 16 (in `scripts/verify-all.sh` and CI);
  - `tests/test_staging_tools.py` covers the server guard and the snapshot comparison;
  - `tests/test_seed_command.py` runs the seed command as a script.

## v0.8.8 — Mouneh sales in the farm's books: one sale, its revenue once, its cash when paid

Audit 2026-11-25 (I-8). On the tablet and the web app, enforced by the server:
- **Every Mouneh sale is in Sales & Finance.** Before, a $7 jar sold in the Mouneh shop showed $7 in Mouneh and nothing in Sales, *Who owes what*, the Sales and Finance reports or profit and loss (the demo farm's $265 of Makdous sales were missing from its P&L). Now each sale is one sale in the books, *Mouneh* activity, linked to the Mouneh sale: the product, quantity, buyer, the moment it was sold, the currency (an LBP sale keeps its LBP amount and the rate) and what the jars cost to make. A $7 sale adds exactly $7 to revenue, Mouneh revenue and cash in — once; a retried request records one sale, a repeat typed in again is asked about.
- **Paid now, not paid yet, or part paid.** A sale not paid in full names its buyer and is owed until paid: *Mark paid*, or *Receive payment* in Sales & Finance — what is due is the balance, and *A part payment — the rest is still owed* keeps the rest owed instead of booking a deduction. Each part is its own receipt, counted as cash on the day it is received.
- **Cancel a Mouneh sale** (manager: Mouneh, Sales or Finance approval), in Mouneh or in Sales & Finance: the jars go back on the shelf, the revenue is undone by a negative row, what was received is refunded; the sale stays on file with its reason. A jar sold in the farm shop during a visit is in that visit's purchase (once) and is cancelled in Farm visits.
- **A sale made offline keeps its time:** the tablet sends the moment of the sale, so one that waited for the network is revenue on its own day.
- **Sales from before this release** are put in the books by a reconciliation the manager runs once — a dry run, then apply (`GET` / `POST /finance/reconciliation/mouneh-sales`, docs/runbooks/MOUNEH-SALES-RECONCILIATION.md): each posted once on the day it was sold (paid then, or still owed), farm-shop jars linked to their purchase instead of posted twice, nothing on a line rewritten, every step audited; running it again changes nothing. Mouneh's own profitability leaves cancelled sales out.
- Server: **migration `a3c5e7f9b1d2`** — `mouneh_sale_lines.status` (recorded | cancelled), `cancel_reason`, `cancelled_at`, `cancelled_by`, an index on `sale_id`; `customer_payments.sale_id` (a receipt toward one sale). `POST /mouneh/sales` takes `sold_at`, `payment_status` (paid | pending | partial), `amount_paid`, `buyer_name`, `currency`, `exchange_rate`; `POST /mouneh/sales/{id}/cancel`; `POST /finance/payments` takes `part_payment`; sales add `amount_paid`, `balance_due`, `mouneh_sale_id`, `cost_of_goods`; *Who owes what* and the reports count balances. The Mouneh production cost is kept on each sale and in Mouneh's profitability, not booked a second time as a P&L cost (the ingredients bought are the expenses). Inventory movement, revenue and cash receipt stay three records. Tests: backend +19 (`test_mouneh_revenue.py`) and the same 19 on PostgreSQL 16 (`test_mouneh_revenue_pg.py`), app +9 (`test/mouneh/mouneh_sales_books_test.dart`).

## v0.8.7 — Feeding records you can trust: eaten never exceeds given, one round counted once

Audit 2026-11-25 (I-7, I-12). On the tablet and the web app, enforced by the server:
- **What was eaten cannot be more than what was given.** A feeding with 9 kg consumed of 5 kg offered is refused before any stock moves — new feedings, corrections, an employee's correction request (*What was eaten cannot be more than what was given. Check both amounts.*; the quick entry also refuses more left over than was given). Amounts in grams are converted before comparing, and what was eaten is stored in the feed's stock unit (before, 4000 g eaten of a feed kept in kg was stored as 4000 kg). A refusal or an intake estimate recorded on its own later is never a second issue of stock, and cannot be more than what that animal or group was offered that farm day (refusals of a day add up; 9000 g estimated of 5 kg offered is refused).
- **One feeding round is not counted twice.** A cow fed with her group at 06:00 and on her own at 06:05 (or the other way round), the same feed, within an hour, is asked about: *Fed already this round? Luna is fed with Dairy Herd's ration, and Dairy Herd was given Corn Silage at 06:00.* — *Record as additional feeding* or *Don't record*. Not asked for a feed she has a supplement of, a cow on her own ration, another feed, a refusal, the next round, or when the group's head count already leaves her out. Asked in English or Arabic from what the tablet holds (offline too); the server checks again — an overlap only it can see (another tablet's feeding) gets the same question, and a feeding that waited offline is asked about in the sync panel. **An extra feeding says why** (*Why is it extra?*, required, worker or manager alike): the reason and who gave it are kept on the record and on the feeding the manager reads.
- One ration per head (v0.8.6), refusals apart from fed, the farm's own days and the v0.8.4 stock ledger are unchanged; a confirmed extra feeding is the animal's own feeding and moves its own stock.
- Server: **no migration.** `POST /feeding-events` takes `confirm_additional_feeding` (`confirm_duplicate` also confirms) with `additional_feeding_reason`, and answers an overlap with 409 *Possible duplicate: …* — asked again while the reason is missing. Every 409 *Possible duplicate* now also names what confirms it (`code`, `confirm`, `reason`) and feed refusals carry a `code` (`more_than_given`), so the app asks and translates by name, not by the English sentence; the tablet keeps them with a queued write for the sync panel; a confirmed one writes `feeding_additional_confirmed` (the feedings it overlaps, the feeds, who confirmed). The daily plan's group lines add `covered_animal_ids`. The demo farm's +2 kg supplement for Bella now starts three days back, like the feedings of it. Tests: backend +21 (`test_feeding_event_integrity.py`) and the same 21 on PostgreSQL 16 (`test_feeding_event_integrity_pg.py`), app +10 (`test/records/feeding_event_integrity_test.dart`).

## v0.8.6 — One feeding plan the reports agree with: one ration per head, fed means it left the store, the farm's own days

Audit 2026-11-25 (I-4, I-5, I-6). On the tablet and the web app, decided by the server (architecture/ADR-006):
- **Each animal is planned once.** A herd's line counts only the cows its ration feeds. A cow on her own ration, or in a status group with its own ration (*Pregnant cows*), is fed there and named on the herd's line: *Dairy Herd · 2 of 3 head — Planned on their own line, not in this count: Clover (on her own ration)*. Before, she was planned twice: on the demo farm, putting Clover on her own ration planned 76 kg of dairy mix for three cows that eat 56.
- **What each adjustment does:** a *supplement* adds on top of her ration (she stays in her group's count); an *override* replaces one feed's quantity (she gets her own line — her group's ration as adjusted for her); a *restriction* takes a feed away, and a group's restriction binds every cow in it, also when she is fed on her own.
- **Fed means it left the store.** Only an offered or delivered feeding is fed. A refusal (or an intake estimate) is kept and shown apart — *Refused (recorded, not fed)* on the animal or group — and never counted as fed or costed, in the plan, *last 7 days*, the costs, the reports, the reorder forecast or a lot's trace. It is not a feeding round either (*1/2 today*, My Day, the quick entry).
- **The farm's day, in Beirut.** Every *today*, *yesterday* and day-by-day figure is the farm's calendar day: a feeding at 00:30 is that day, not the evening before as UTC has it; the days the clocks change are 23 and 25 hours long. The daily plan can be read for any past day (`?day=`), with the rations and groups as they were then; a feeding entered late counts on the day it was given, also in the forecast. The tablet and the browser take *today* from the farm, whatever zone the device is set to.
- Group feedings default to the heads the group's ration feeds; a partial feeding (*2 head*, one at the vet) stays the group's and is never split over the cows.
- Server: **no migration.** `GET /feeding-plan/today?day=YYYY-MM-DD`; the plan adds `timezone`, `from`, `to`, `unplanned_fed`, and per line `member_count`, `excluded_heads`, `basis` (animal lines) and `fed`; a subject plan adds `refused_7d` and `consumed_7d` (`fed_7d` and `feed_cost_7d` are stock-moving only); `feeding-history?days=N` and `feed-costs?days=N` are N farm days. Tests: backend +23 (`test_feeding_plan_policy.py`) and the same 23 on PostgreSQL 16 (`test_feeding_plan_policy_pg.py`), app +9 (`test/records/feeding_plan_policy_test.dart`).

## v0.8.5 — Milk judged at the time it was milked: withdrawals and lactations from the history

Audit 2026-11-25 (I-3, I-15). On the tablet and the web app, enforced by the server for every way milk arrives — the form, the cow queue, the quick entry, a correction, an offline tablet catching up:
- **A withdrawal is judged at the milking, not today.** Milk entered today for a day inside a withdrawal that has since ended is refused as stored or sold and accepted only as *withheld* — before, it went into the tank. The withdrawal comes from the dated doses and treatments (overlapping medicines each count; a group's treatment covers the animals that were in the group then); a shorter treatment no longer cuts a longer withdrawal on the animal.
- **Milk the records cannot vouch for is held, not sold.** When only the animal's withdrawal date is known (no dated treatment), or a dose was reversed, the milk is kept but **held for review** — not in the tank, not sold — until a veterinarian or the farm manager releases it (saying why) or withholds it: Milk page → *Milk held for review*. Milk a recorded withdrawal covers cannot be released. A dose or treatment entered late puts the milk it covers on hold and tells the manager; no sale is changed.
- **The milk form asks before saving.** Choosing a day and a milking, the form shows *Under withdrawal at this milking — recorded as withheld*, or *It will be held for review*, or that she was dry then.
- **A cow dried off yesterday** can still have her milk from three days ago entered (it belongs to the lactation that has ended); milk after the dry-off or before the lactation began stays refused. Each milk record now names its lactation.
- **The tank and the collector see only milk that may be sold** (stored and saleable or released); the milk report adds *held*.
- Older records are not reclassified: the tank, handovers and sales read as before. `GET /production/milk-safety/review` lists older milk the history now places inside a withdrawal, for the manager and the vet to decide — docs/runbooks/MILK-SAFETY-REVIEW.md.
- Server: **migration `e8a0c2e4b6d9`** — `milk_records.withdrawal_check`, `release_status`, `safety_note`, `checked_at`, `reviewed_by/at`, `review_note`, `lactation_episode_id`; `animals.withdrawal_known_since`. `GET /production/milk-safety`, `GET /production/milk-held`, `POST /production/milk/{id}/review`, `GET /production/milk-safety/review`; `POST /sync/push` milk is checked like a live entry. Decision record: architecture/ADR-005 (amends PRODUCTION-SCHEMA §8 and §10). Tests: backend +21 (`test_milk_safety.py`), app +11 (`test/records/milk_safety_test.dart`).

## v0.8.4 — Feed stock you can trust: one ledger, approved exceptions, no double issue

Audit 2026-11-25 (I-1, I-2, I-13). On the tablet and the web app (one codebase), enforced by the server:
- **A named lot is the whole answer.** A feeding or a mix that names a lot holding too little is refused, and nothing is recorded — it is never made up from another lot or from no lot (before, the rest came out with no lot, silently). Without a lot named, feed is taken oldest delivery first, never from a held (quarantined, blocked, recalled, expired) lot, never from what is reserved for another animal or group.
- **Recording past the stock is the manager's, with a reason.** *Stock not entered yet — record anyway* now asks *Why?* (required) on the feeding form, the quick entry and the mix form; approving an employee's mix that is short asks the same. What no lot covers is kept as an **exception**: how much, for which feeding or mix, who recorded it, who approved it, why.
- **One stock figure, its parts named.** The stock line, the lots and the reports now always agree: *on hand* is every movement added up. A feed with feed given beyond its stock shows **Fed with no lot 30 kg**, *In lots* and *Fed with no lot (to reconcile)*, and those kilos are not available until the manager **reconciles** them — *It came from a lot* (a delivery entered later gives them up), *The stock was there* (never entered), or a **count** (which settles them all; the count form says so). Undoing the feeding closes its exception too.
- **Two people feeding the last kilos at once** can no longer both take them: the second waits for the first and is told what is left.
- Corrections never take a lot below zero; a return or a spill comes out of the lot named (or the oldest); a count posts its corrections instead of overwriting the stock line. A feed sold in the farm shop is taken from its lots; a device can no longer push a bare feed quantity.
- Offline: a reconciliation made without the connection shows at once and waits in the list (*Feed reconciliation*); an override queued offline carries its reason.
- Server: **migration `d6f8a0c2e4b7`** — table `feed_stock_exceptions`; `inventory_transactions.stock_exception_id`, `actor_user_id`; a backfill that keeps every stored stock line and existing movement and turns older gaps into explicit movements and open `legacy_untraced` exceptions (docs/runbooks/FEED-STOCK-RECONCILIATION.md §6). `override_reason` on `POST /feeding-events`, `/feed-mixes`, `/feed-batches/{id}/complete`, `/feeding-events/{id}/correct`, `/approval-requests/{id}/approve`, `/feed/transactions`; `GET /feed-inventory/exceptions`, `POST /feed-inventory/exceptions/{id}/resolve` (Feed or Inventory *approve*), `GET /feed-inventory/integrity`; availability adds `lot_on_hand`, `untraced`, `open_exceptions`; `POST /feed-inventory/adjustments` returns every movement it posted. `python -m app.feed_stock_integrity [--rebuild --as <user>]` and `docs/runbooks/feed-stock-reconciliation.sql` check a database. Tests: backend +29 (`test_feed_stock_integrity.py` 21, `test_feed_stock_concurrency_pg.py` 6 on PostgreSQL 16, `test_feed_stock_migration.py` on SQLite and PostgreSQL 16), two override tests now give a reason; app +11 (`test/records/stock_integrity_test.dart`).

## v0.8.3 — Feed: count the stock on inspection; only concentrate, silage and hay & straw are fed; the cost of every feeding

On the tablet and the web app (one codebase), enforced by the server:
- **Count the stock on inspection.** Feed → *Stock* → **Count stock** (or a line's menu, or a feed on *Raw materials & lots*): choose the feed, see what the records say, type what is there. The form says the difference before saving (*140 kg less than the records*). The count becomes the stock; the records are never edited — the difference is posted as a count correction on the lots (the stock left is the newest, as feed is used oldest first; a surplus goes to the newest lot), with who counted, when (today, or an earlier day) and what was seen. The same count sent twice changes nothing. Counting is the farm manager's (Feed or Inventory *approve*).
- **What the animals are fed: concentrate, corn silage, hay & straw.** Every feed now says what it is — *Concentrate*, *Corn silage*, *Hay & straw*, or *Raw material — for mixing*. Only the first three are offered on the feeding forms (animal, group, quick entry, the cow queue, feeding programs); grain, meals, minerals and premix go into a mix and the server refuses them on a feeding. The purchase form and *New feed* ask *What is it?* (a raw material unless it is one of the three); before, every feed bought on the purchase form was marked as fed, so grain appeared on the cows' feeding form. The manager can change a feed's type (*Type & price*); a feed still in a ration in force cannot be made a raw material until the ration changes. Feeds already on a farm are typed by the migration from their standard row, name and category; a feed a ration in force still feeds as it is stays a feed.
- **Feed prices and the cost of each feeding.** Each feed has a price per kg (*Type & price*, or *Set price* on Feed → *Costs*). A feeding is costed from what it takes from the stock: the price of the delivery it comes from, the cost of the mix it was made in, else the feed's price — so corn silage and straw grown on the farm or found at a count are costed too. The feeding forms show *Cost of this feeding: $3.84* as the amounts are typed, and name any feed without a price. *Costs* lists every feed's price (a feed without one is named), and the cost of each animal or group per day. The feed report adds *Feed cost per day*, *Fed without a price* and *Feed cost per animal and group*.
- **Milk date.** *Milked on* (today by default, up to 60 days back) is on both milk forms — *Record milk* and the cow queue / quick entry — and the cow-after-cow entry keeps the day chosen. Checked again in the browser against the server: milk entered for an earlier day is recorded on that day.
- Offline: a type or price changed without the connection shows at once; a count waits in the list (*Stock count*) and is applied when it reaches the server.
- Server: **migration `c4e6a8b0d2f5`** — `feed_products.ration_type` (concentrate | silage | hay_straw, null = raw material), with the backfill above. `POST /feed-inventory/counts` (Feed or Inventory *approve*); `POST|PATCH /feed-products` take `ration_type` (an older client's `is_feedable` is read from the name and category; a grain stays a raw material) and `PATCH` takes the price `default_unit_cost` (also the stock line's cost); products report `ration_type` and `current_unit_cost`; `GET /reports/feed` adds `by_subject`, `cost_by_day`, `feed_cost_per_day`, `unpriced_kg`. The demo farm's barley and minerals are raw materials (the bull and ewe rations take the dairy concentrate instead; the dry-cow ration no longer lists minerals). Tests: backend +9 (`test_feed_types_counts_costs.py`; two feeding tests now feed straw, not barley), app +14 (`test/records/feed_types_counts_test.dart`); the tablet-size sweep covers the two new forms.

## v0.8.2 — Each cow's number in the milking queue; each cow's morning and afternoon in the milk report

On the tablet and the web app (one codebase):
- **Each cow's number in the queue.** *Cow queue → Queue numbers* (the farm manager): every cow in milk with a number field — the order the cows come in to be milked. *Number them 1, 2, 3… in this order* fills them in; any number can be changed or cleared; a number given to two cows is refused (on the form and by the server). A dry cow keeps her number for her next lactation and is listed so it can be taken from her. Cows without a number come after the numbered ones, by tag, as before.
- **The queue follows the numbers** — the cow queue, *Follow the queue*, the quick entry's round and the milk report all list the cows by their number.
- **Record milk opens the next cow by herself.** *Record milk* (Milk page, +) offers the next cow still to milk at this time of day on top (*Next: No. 1 · Bella*) and shows each cow's number; typing her number finds her. After each save the next number opens on the same milking and day — no picking again — with *Skip* (come back to her later) and *Stop*. The form says where she is: *No. 3 · Cow 3 of 12 in the queue*, and who comes next.
- **A number typed in opens her cow.** In the quick entry of a milking, typing the cow's queue number (*4*, *No. 4*, *#4*, or in Arabic digits) opens her; a tag or identifier always wins over a number. Her number is on her card.
- **The milk report, each cow.** *Per animal* now shows each cow's **morning** and **afternoon** (or evening) litres over the period, with her number; a new table **Each cow, day by day** lists every cow's morning, afternoon and total for each day (a period up to a month), the latest day first, the cows in queue order. Periods **Today** and **Yesterday** are added. On the Milk page, *View all* and *Each cow — every milking* under the top producers (they did nothing before) open the milk report on today. A long table is cut into parts, so the PDF prints a month of every cow.
- The Milk page names the second milking as the farm does (*Afternoon milking*); an animal under withdrawal opens her record when tapped (the *View Animal Record* button did nothing).
- Who may do what: setting the numbers — Animals *edit* or Milk *approve* (the manager); employees follow them. Every change is in the audit history and the event log.
- Offline: numbers set without the connection show on the queue at once and are sent when it is back.
- Server: **migration `b3d5f7a9c1e4`** — `animals.milking_queue_number`. `PUT /animals/milking-queue` (safe to resend); `GET /reports/milk` adds `morning_l`, `midday_l`, `evening_l` and `queue_number` per animal and `by_animal_day` (null for a period over 31 days). Tests: backend +8 (`test_milking_queue.py`), app +15 (`test/records/milking_queue_test.dart`); the tablet-size sweep covers the queue-numbers form.

## v0.8.1 — The milking routine: calves, the collector, the weekly payment

How the farm works: two milkings a day, morning and afternoon; after each, the calves get their milk and the rest goes to the milk collector, who takes it after every milking and pays once a week. On the tablet and the web app:
- **After each milking** (Milk page): today's and yesterday's milkings, each with the milk that went into the tank, what went to the calves, what the collector took (and its amount), what is left, and whether it is paid. *Hand over* on a milking not handed over yet: the litres to the calves; the collector's litres fill in as the rest (they can be changed). The collector and his price come from the farm's settings, so whoever milks types litres only — an employee who records milk can hand it over, but does not set prices or take payments. The collection is a milk sale to the collector, to be paid with the week; the calves' milk leaves the tank with that reason. The same milking handed over twice is asked (*Already recorded?*); more than the tank holds is refused, except by the manager.
- **Collector & milkings** (the farm manager): the collector's name, his price per litre in USD or LBP (an LBP price is converted at the farm's rate for each day), and what the second milking is called — **Afternoon** or Evening. The app then says *Afternoon* everywhere the second milking appears: the milk form, quick entry, the cow queue, My Day, an animal's milk, corrections, the milk report.
- **Collector paid** (once a week): one form lists everything he still owes — each collection with its day and litres — ticked; it shows what is due, takes what he actually paid (USD or LBP, on its date, receipt no.), and marks every collection paid at once. If he paid less (a deduction) or more, the difference is kept on record with the payment, so the books show the money that really came in. The same *Payment from …* is on Sales & Finance → *Who owes what* for any buyer.
- The milk report shows the calves' milk (per day and in total) and names the second milking as the farm does.
- Offline: a handover and a payment made without the connection are shown at once and sent when it is back.
- Server: **migration `a2c4e6f8b0d3`** — farms: `second_milking`, `milk_collector_name`, `milk_collector_price`, `milk_collector_currency`; `milk_sales` / `milk_tank_adjustments`: `session`, `collection_day`; `sales.payment_id`; new table `customer_payments`. `GET /production/milk-handovers`, `POST /production/milk-handovers` (Milk *create*), `GET|PUT /production/milk-routine` (Milk or Finance *approve*), `GET|POST /finance/payments` (Sales or Finance *create*, or Milk *approve*). Tests: backend +7 (`test_milk_handover.py`), app +7 (`test/records/milk_handover_test.dart`); the tablet-size sweep covers the three new forms.

## v0.8.0 — Origami's financials; Sales and Stock reports; updates from the app

On the tablet and the web app (one codebase), the books kept by the server:
- **Sales & Finance is one page with tabs** — *Today* (as before), *Sales*, *Expenses & bills*, *Who owes what*, *Profit & loss* — and buttons for *Record a sale*, *Record an expense*, *Sell milk* and *Exchange rate*.
- **Any sale.** Eggs, vegetables & fruit, an animal, a farm product or anything else: quantity and unit (tray, dozen, kg, crate, head…), price per unit, the total as it is typed, the buyer (recent buyers as chips; a new one joins the farm's customers), paid now or to be paid, receipt no. Milk is still sold from the tank (*Sell milk*) and Mouneh from its shop, so their stock moves with the sale. A sale can be marked paid, or cancelled with a reason: it stays on file and a negative row undoes it — nothing is deleted. A milk sale cancelled from here also puts its milk back in the tank; Mouneh and farm-shop sales are cancelled in their own module.
- **Expenses and bills.** Labour, fuel, vet, utilities, equipment, repairs, transport, rent, taxes, packaging, seeds, fertilizer, feed, medicine, other: what for, the amount, paid to whom, paid or a bill to pay by its due date, invoice no. Feed and medicine received into stock are already counted from those deliveries (the form says so), so they are not typed twice. A bill is marked paid when paid; a mistaken expense is cancelled with a reason and leaves the totals.
- **USD and LBP.** The books are in USD. Any sale or expense can be entered in LBP: it is converted at the farm's rate for its day, or at the rate actually used, typed on the form; the LBP amount and the rate stay on the record (shown as *$6.00 (537,000 LBP)*). The farm manager sets the rate — *1 USD = 89,500 LBP from <date>* — and earlier entries keep the rate of their own day.
- **Who owes what.** What customers still owe (by buyer, oldest first, mark paid) and what the farm still owes (bills by due date, overdue in red, mark paid).
- **Profit & loss.** The last 12 months: revenue, costs, profit, cash in, cash out; per month; per activity (dairy, poultry & eggs, livestock, crops, Mouneh, farm visits, general); and where the money went. Costs include feed as it is fed (its cost, against the species it was fed to), medicine received, farm-visit costs and every expense; cash out counts feed when it is delivered.
- **Reports: Sales and Stock** (now the first two tabs of *Reports*). *Sales* — everything sold in the period: what (quantity, average price, amount), to whom, by activity, what is still to be paid, and every sale. *Stock* — what is in stock now: feed (on hand, available, days left), medicine (usable, expiring, first expiry), Mouneh products and materials, milk in the tank, every other stock item; what runs low or expires; its value at cost (for those who see money). Each part of the stock report is shown to whoever works in that area. Print, PDF and spreadsheet as for the other reports.
- **Updates from the app.** *Settings → App updates* shows this version and the newest one, with *Check now* and *Update to 0.8.N*: the tablet downloads the newest APK built from the main branch (public GitHub releases) and Android installs it over this one, keeping the farm's data. The app checks a few seconds after sign-in and then every 4 hours; a newer version shows a notice under the top bar (*Update* / *Later*) and in the notifications. In a browser the check compares with the web app deployed on the farm server and offers *Reload*. The build number is now `0.8.N` (APK and web).
- Who may do what: record a sale or mark one paid — Sales or Finance *create*; cancel a sale — Sales or Finance *approve*; record an expense or bill — Expenses or Finance *create*; cancel one — Expenses or Finance *approve*; set the rate — Finance *approve* (the manager). Every sale, payment, cancellation, expense and rate is in the audit history and the event log.
- Offline: a sale, an expense, a payment or a cancellation made without the connection is shown at once (LBP in USD at the rate given) and sent when the connection is back.
- Server: new table `exchange_rates`; new columns on `sales` and `expenses` — **migration `f7b9d1e3a5c8`** (it also marks the milk sales cancelled under v0.7.9 and their reversals, so neither is counted as owed). `GET|POST /finance/exchange-rates`, `GET|POST /finance/sales`, `POST /finance/sales/{id}/paid|cancel`, `GET|POST /finance/expenses`, `POST /finance/expenses/{id}/paid|cancel`, `GET /finance/owed`, `GET /finance/profit-loss`, `GET /reports/sales`, `GET /reports/stock`. Cancelled expenses leave the daily summary and the finance report. Tests: backend +15 (`test_finance.py`), app +21 (`test/records/finance_test.dart`, `test/app/app_update_test.dart`) and the reports tests for the new tabs; the tablet-size sweep covers the finance tabs and the three new forms.

## v0.7.9 — Sell milk from the tank; Reports

On the tablet and the web app (one codebase), worked out by the server:
- **Selling milk.** Milk recorded as *stored* could not be sold — there was no way to record a sale. The Milk page and Sales & Finance now have **Sell milk**: the day (today by default, up to 60 days back), litres (*Sell all* fills the tank), price per litre (the last price is offered), the total as it is typed, the buyer (recent buyers as chips; a new buyer is added to the farm's customers once), *Paid now* or *To be paid*, a receipt number and notes. A sale is the farm's revenue: it shows in Sales & Finance, the daily summary and the reports at once.
- **The milk tank is never typed in.** *In the tank* = milk stored − milk sold + counts and milk taken out, from the records (`GET /production/milk-tank`). Selling more than the tank holds is refused for an employee ("record the milk stored first, or ask the farm manager"); the manager may record it anyway when the milk was there. The manager can **count the tank** (the tank is set to what was measured, the difference kept as a correction) or take milk out with a reason — spoiled, fed to calves, home use, other.
- **Milk tank and sales card** (Milk page, Sales & Finance): in the tank, unpaid, last price; the last ten sales with *Mark paid* and *Cancel sale*. A cancelled sale stays on file with its reason: the revenue is reversed by a negative record and the milk counts as in the tank again. The same collection recorded twice within 30 minutes is asked as a possible duplicate.
- **Who may sell.** Sales or Finance *create*, or Milk production *approve* (the farm manager). An employee who records milk sees the tank and the sales but does not sell, count the tank, mark paid or cancel. Cancelling needs *approve* on Milk, Sales or Finance. Every sale, payment, cancellation and count is in the audit history and the event log.
- **Reports** (new menu entry *Reports*; also *Milk report* on the Milk page, *Export Report* on Animals and on the feed stock — which only said "not ready" before — and *View report* on Sales & Finance): **Milk** (produced, per day, per animal, withheld, where it went, the tank, the chart by session; with money: sold, revenue, average price, unpaid, the sales and each buyer), **Feed** (feedings, feed used and its cost, deliveries, numbered mixes, stock now with days left), **Herd** (on the farm by species, in milk, pregnant, births, animals added and that left, health cases) and **Finance** (revenue, expenses, margin, cash collected, unpaid; by product, by category, day by day, every sale). Periods: last 7 days, last 30 days, this month, last month, or chosen dates (up to a year), in the farm's own days.
- **Print, PDF and spreadsheet.** *Print / PDF* prints the report as shown (Arabic exactly as on screen); *Save PDF* saves or shares it; *Export spreadsheet (CSV)* gives a file that opens in Excel (UTF-8, Arabic included) — a download in the browser, the share sheet on the tablet.
- **Who reads which report.** The Reports permission, or the report's own area (Milk; Feed or Inventory; Animals or Animal health; Finance or Sales). Money (sales, revenue, prices) only with Reports, Finance or Sales.
- Sales & Finance: the remaining English-only text is translated (no sales yet, by revenue, margin, of revenue, the seven-day labels, product and expense names). The milk destination card's *View details* opens the milk report.
- Offline: a sale, a payment, a cancellation and a tank count made without the connection are queued and shown at once ("Waiting to be sent"); a report read once is there offline. The demo farm includes the tank and the four reports.
- A report is worked out again each time the Reports page is opened or comes back into view, so a sale or a milking recorded in between is in it (found in the browser check: the menu's Reports page had kept the answer from sign-in).
- Fixed a test that stopped passing on 23 Nov 2026 on every branch: it relied on the demo goat Willow's milk withdrawal, which in the bundled farm ended on 22 Nov; the test now sets the withdrawal from today (`test/qr/qr_workflow_test.dart`).
- Server: new tables `milk_sales`, `milk_tank_adjustments` — **migration `e6a8c0d2f4b7`**; `GET /production/milk-tank`, `GET|POST /production/milk-sales`, `POST /production/milk-sales/{id}/paid|cancel`, `GET|POST /production/milk-tank/adjustments`, `GET /reports/milk|feed|herd|finance?start&end` (one route each, so the Farm Visits profitability report keeps its own address). Tests: backend +12 (`test_milk_sales_and_reports.py`), app +26 (`test/records/milk_sales_test.dart`, `test/reports/reports_test.dart`); the tablet-size sweep covers the Reports page and the two milk forms. Checked in Chromium against the API: a sale (the tank 617.3 → 497.3 L, $66 unpaid), the milk report, its CSV and PDF, the Finance report.

## v0.7.8 — Employees enter data, the manager approves; the cow queue

On the tablet and the web app (one codebase), enforced by the server:
- **Who may do what.** An employee with Feed or Milk access records the day's milk and feedings. Buying feed, recording a numbered feed mix, changing the feed list or an animal's ration, reserving stock and correcting a record already on file are the farm manager's (Feed / Milk *approve*). Drafting a recipe or a feeding program stays open to employees — a draft does nothing until the manager activates it.
- **Buying feed — ask, manager approves.** *Ask to buy feed* (Feed page, Stock tab) sends a purchase request (feed, quantity, needed by, why). The manager approves or rejects it (with a reason). Once approved, whoever receives the delivery records it against the request — up to the approved quantity + 10% — and the stock goes up then. A delivery with no approved request is refused.
- **An employee's mix waits for the manager.** *Make feed mix* says *Send to the manager*: the mix is kept as a request; ingredients leave the stock and the mix gets its number only when the manager approves it (short stock: the manager may approve anyway).
- **Corrections.** A milk record (amount, session, day, destination) and a feeding (amounts, or undo it) can now be corrected from the animal's Milk tab and Feeding section. The manager corrects directly; an employee sends the correction with a reason and it applies when the manager approves. A milk record is corrected in place with the before/after in the audit log; a feeding is undone (its stock returns) and what was really fed recorded in its place.
- **Approvals card.** On My Day (and on the Feed and Milk pages): the manager sees what waits — mixes, corrections, purchase requests — with Approve / Reject; an employee sees their own requests and the answers, and can withdraw one still waiting. Both are notified in the bell.
- **The cow queue.** *Cow queue* (+ button, Animals, Milk page *Milking queue*, Feed intake *Feeding queue*, My Day's routine): today's morning or evening milking, or the feeding of animals on their own program, in tag order with who is done. *Follow the queue* opens the next cow and moves on after each save (with *Skip*); *Scan QR codes* records in any order — both count in the same list.
- **Milk with its date from the Milk page.** *Record milk* on the Milk page (it had no record button — the web looked as if the date could not be changed) opens the milk form with *Milked on*.
- Server: new table `approval_requests` — **migration `d5f7b9c1e3a6`**; `POST /approval-requests` (+ approve / reject / cancel), `POST /production/milk/{id}/correct`, `POST /feeding-events/{id}/correct`; purchase requests accept a feed and `submit`; deliveries take `requisition_id`. Tests: backend +11 (`test_employee_approvals.py`), app +12 (`test/records/employee_approvals_test.dart`); the tablet-size sweep covers the queue and the new forms.

## v0.7.7 — Feed, reports and module pages read at full height

On the tablet and the web app (one codebase):
- **Fixed — a tab was shown in a small window.** Feed, Mouneh and Farm Visits drew their header, figures and tab bar, and put the chosen tab in what was left under them: on a 10" tablet a mix, the day's feeding or a report scrolled inside a window a few lines tall, and a report's last rows were hard to reach. They now open as one page, like Health: the band and figures scroll away, the tab bar stays at the top of the screen, and the chosen tab is read at its full height down to its last line (`core/widgets/module_workspace.dart`, used by Feed, Health, Mouneh and Farm Visits). Choosing another tab starts it from its top; a tab keeps what was typed in it while another is shown; Farm Visits uses the same tab bar as the other modules.
- **Feed forms full screen on the tablet.** Record purchase, Record a mix, Record feeding, opening a mix (its history), and the other feed forms (new feed, delivery, reservation, formula, program, lab analysis, mixing, reconciliation, stock movement) take the whole screen on a tablet or phone: the title and a close button at the top, the form at a readable width, Cancel / Save in a bar that stays above the keyboard. On a large desktop screen they stay a dialog (`core/widgets/form_dialog.dart`). The mix and feeding rows have more room, so a row's "in stock" line no longer runs into the next row's label.
- **Layout faults the wider check found**, in tabs the tablet-size check never opened before: the pharmacy table's status column and the stock-alert buttons on an 8" tablet, and a section heading's buttons beside a long title. The check now opens every tab of every module page.
- Fixed a backend test that failed whenever it ran before 07:00 UTC (early morning in Lebanon): it dated a feeding at today's 07:00, which the server rightly refuses as a future date (`tests/test_feed_performance.py`).
- No server change, no migration. Tests: app +13 (`test/layout/module_pages_test.dart`: every tab of Feed, Health, Mouneh and Visits is one page scroll the height of the screen; the tab bar stays at the top; reports reach their last line; the feed forms open full screen with Save above the keyboard, and as a dialog on a desktop screen); the tablet-size sweep now walks every module tab.

## v0.7.6 — Milk entered for an earlier day

On the tablet and the web app (one form):
- **"Milked on"** on the milk record and in quick entry: today by default; any of the last 60 days for milk noted on paper and entered later. An earlier day is recorded at that session's usual hour (morning 07:00, midday 12:00, evening 18:00), says "Recording for <date>, not today." under the date, and does not count as today's milk. In quick entry the date stays as set from one animal to the next (a paper sheet for one day) and the same-session check looks at the chosen day.
- The server already took the date: it refuses a day in the future or before the animal's lactation began, and the same session on the same day is still asked as a possible duplicate.
- Fixed: a milk record made offline was queued without its date, and the app could not read it back until it synced; the date is now always sent.
- No migration. Tests: backend +1, app +4.

## v0.7.5 — The web version, and a sign-in fix

**Delivered:**
- **The app in a browser** — the tablet app compiled for the web (`architecture/ADR-004-WEB-CLIENT.md`): every module, form and rule, the same look, Arabic and English, against the same API and database. The farm server serves it at `/app/`, beside the API (`backend/app/web_client.py`); GitHub Pages can host it for a link. Offline storage, the outbox and the demo farm (`ali` / `ali123`) work in the browser (SQLite in WebAssembly, kept in IndexedDB). Builds come from `.github/workflows/build-web.yml` as `origami-farmos-web.zip` on a `web-v0.7.5-build-N` prerelease.
- **Fixed — sign-in did not open the farm (tablet builds 0.7.54 and 0.7.61).** v0.7.3's "Already recorded?" question kept one navigator across sign-in, so after a successful sign-in (or the demo) the sign-in screen stayed. Each signed-in account now gets its own navigator; a regression test covers the switch from sign-in to the farm.
- The farm's data now starts loading after the first frame is drawn (it notified listeners mid-build — debug builds stopped on it).
- The demo farm loads in one transaction instead of 292 separate writes — it never finished in a browser and starts faster on the tablet.
- Messages that said "this tablet" say "this device" (EN and AR), since the same app runs in a browser.
- Verified in Chromium against the live API (sign-in, My Day, Animals, the milk record and its "Already recorded?" question) and with the demo farm at 1920×1080, 1440×900 and 820×1180 portrait, Arabic and English, including reloading the page.
- No migration. Tests: backend +3 (`test_web_client.py`); Flutter +1 (sign-in replaces the sign-in screen).

## v0.7.4 — Review: contradictions, complex steps and layout faults

A review of the whole app, driven three ways: real end-to-end scenarios against the server on a fresh farm as the manager and as a worker; every main screen and form drawn at three tablet sizes in English and Arabic; a scan of the translations and of the offline labels.

**Contradictions closed (server):**
- Records dated in the future were accepted (a birth date, milk, eggs, a harvest, a feeding, a delivery, a mix, an observation) — the calendars on the tablet stopped at today but the server did not check. All refused now; backdating is unchanged.
- Milk could be recorded for a cow not marked as being milked, so her milk and her status disagreed. Milk now needs her to be in milk; the tablet asks to start her milking (with the calving date) and then opens the milk record. The record sheet's milk picker lists only animals that can be milked, those in milk first.
- Weights, treatments, medicine doses, health cases and observations could still be recorded on an animal that had been sold or had died.
- A raw grain could be fed directly; a mix could be dated before its ingredients arrived; a delivery could carry a negative cost; a harvest's waste could exceed the harvest.
- An unknown milking session, or 185 L from one milking (a slipped decimal), was accepted.
- A task could be saved with a blank title or written down twice; the same flock loss could be counted twice.
- A species change is refused once the animal has feeding records (as it already was for milk, health and breeding records).

**Glitches fixed (tablet):**
- 83 of the app's 117 dropdown lists could overflow their field when the chosen text was long (medicine, task, feed and other forms); all now shorten the text instead.
- The page header clipped its buttons on portrait and small tablets (Animals, Feed, Health, Mouneh, Employees, My Day) and ran off the edge on a 10" in landscape; buttons now fold or scroll and the band grows.
- Card titles with a long link, status tags in narrow columns and four rows (milk, animals, health, tasks) overflowed.
- Two pharmacy forms showed the raw text `enterQuantity`.
- Server validation refusals were shown as a raw technical dump; they read as sentences now.
- A feed mix or a farm-settings change made offline showed as an unnamed "Change" in the sync panel.

**Checked and left as is:** worker access follows the duties given (an observation duty includes registering animals — adjust on the employee's card if not wanted); a birth is accepted from a cow whose pregnancy was never recorded; a treatment may start in the future. The demo farm runs without a server, so the server's checks (duplicates, approvals, the above) do not show there.

- No migration.
- Tests: backend +9 (`test_record_consistency.py`); Flutter +14 (a layout sweep of 15 screens and 11 forms × 3 tablet sizes × 2 languages, the start-milking step, readable refusals).

## v0.7.3 — No duplicate entries, approval levels respected

Before more testing: every record workflow checked against the documentation for duplicate entries and approval levels (`architecture/API-STANDARDS.md`, *Duplicate entries and approvals*).

**Delivered:**
- **The same fact is not recorded twice.** Milk (same animal and session that day), eggs, harvest, feeding rounds, feed deliveries, mixes, inseminations, pregnancy checks, births, treatments and medicine doses, observations, weights, health cases, animals with the same name and Mouneh sales are checked on the server against what is already on record. The tablet asks *Already recorded?* with what is there: *No* records nothing; *Yes, record it again* records it as a confirmed repeat (in the event log). Offline entries refused this way can be *Recorded anyway* from the sync panel. A feed, group, field or raw material with the same name, or a lot code used before, is refused outright.
- **Approval levels.** Recording more feed than the stock on record needs Feed or Inventory approval (the tick is shown only to approvers; also the older stock endpoint and Mouneh batch inputs). A worker's formula or program is a draft until a manager activates it; a new farm feed's first mix (which approves its recipe) needs Feed approval and the mix form says so. A poor-grade delivery is held in quarantine until released. A death needs Animals edit; a sale, cull, slaughter or transfer needs Animals approval (the choices are greyed out otherwise). The farm calendar needs Settings configure. Correcting a calving date needs edit.
- Flow: a purchase retried after a refusal reuses the feed it already created; quick entry's *second milking* tick is sent as the confirmation, so it is not asked twice; every tablet write carries an idempotency key.
- Fixed: the demo farm seeded before 07:00 UTC held "today 07:00" feedings in the future, which skewed feed reconciliation and history.
- No migration.
- Tests: backend +13 (each duplicate check, its confirmation and audit; the hard refusals; each approval level), 8 updated; Flutter 260 (+8).

## v0.7.2 — Feed room, breeding calendar, groups, responsibilities, speed

From the second round of on-farm testing (`docs/QR-ANIMAL-QUICK-ENTRY.md`, *Second round*).

**Delivered:**
- **Feed room in the farm's order:** *Record purchase* (date, supplier, invoice, quality grade, moisture, what was seen; a new grain named in the form), *Record a mix* in one step (date, ingredients as weighed, output — a numbered mix; formula v1 from the first mix), *Record feeding*; a *Get the feed room going* card until purchase → silage & straw → mix → feeding have all happened. The standard Concentrate is farm-made so the farm's mixes make it.
- **Calving date and the breeding calendar:** calving / start of milking on the animal form (correctable, audited); farm settings for the milk peak window, the waiting period before insemination and the heat cycle (with the dry-off days); the twin shows days in milk, peak window, *inseminate from*, *watch for heat*; the herd overview lists who is ready to inseminate, who to watch for heat, who is at her peak.
- **Reproduction forms dated:** insemination, pregnancy check, loss, birth, start of milking, dry-off and exit all take their date (before, every insemination was saved as "now"). A "method not allowed" from an older server is explained in plain words.
- **Groups for cows:** *New group* on the Animals screen (the tablet had no way to create one); cattle can also be kept as counted groups; groups that follow the records (pregnant, not pregnant, in milk, dry) and a one-tap pregnant / not-pregnant pair; the demo farm has "Pregnant cows" and "Open cows".
- **Status on the farm** on the edit form: active, sold, died, culled, slaughtered, transferred — recorded as the exit with its date and reason.
- **Work responsibilities:** an employee looks after a group, an animal, a species or a field, with duties (milking, feeding, observations, health care, eggs, crop care, harvest); assigning grants the access the duties need; *My animals & duties* on My Day with today's progress.
- **Speed:** per-request read cache for the farm-wide feeding reads (today's plan 322 → 66 queries, days of cover 410 → 154, notifications 479 → 212), the reproduction overview in a handful of queries, the program list eager-loaded; the tablet loads only what recording needs at sign-in, the feed workspace figures when opened, and after a sync refreshes only the modules whose writes landed.
- Fixed: newborns can be registered with a name only (the farm number follows).
- Migration `c3e5a7b9d1f4` (calendar settings, rule groups, lot quality, responsibilities, cattle/horse group tracking) — run it with `a8d0c2e4f6b1`.
- Tests: backend +7 (purchase → mix → feed, mix refusals, calendar, calving correction, rule groups, responsibilities and their permission); Flutter 252 (+5 new, 3 updated).

## v0.7.1 — Corrections from on-farm testing

From testing the v0.7.0 build on the farm (`docs/QR-ANIMAL-QUICK-ENTRY.md`, *Corrections after on-farm testing*).

**Delivered:**
- **Add an animal with nothing to scan.** The ear tag (cattle) and microchip (horse) no longer block registration; the server gives every new animal the farm's next farm number (one sequence for all species, never reused) and the form shows its QR label to print right after saving. The Digital Twin lists an expected identifier as "Not recorded yet" until it is added. This resolves the conflict between `docs/GENERIC-ANIMAL-CAPABILITY-MODEL.md` and `database/LIVESTOCK-SCHEMA.md` §19 in favour of "ear tag is not universally mandatory" (§4a).
- **Pregnancy and milk on the animal form**, new and existing animals: *Not pregnant / Inseminated — not confirmed / Pregnant* with the insemination date and method, the expected birth and the dry-off date; *Producing milk / Not milked — dried off*. Answers become records (breeding event, pregnancy check, lactation start, dry-off), never flags; saying she is milked opens the milk record. An answer the stage or profile does not allow adjusts them and says so (a goat with no profile → dairy). Senior females keep the adult reproduction and milk capabilities.
- **Farm setting: dry-off before birth** (days, default 60) in Settings; the twin and the reproduction overview show *dry off from* for every pregnant animal in milk and flag it when due.
- **Animal feed record fixed.** The production farm had no feed products, so the form had nothing to choose; the feeding form now opens with three optional rows — Concentrate, Corn silage, Wheat straw — each already pointing at the farm's feed (`GET /feed-products/standard-slots`), plus *Add another feed*. The farm gets the three standard feeds with an empty ledger (migration, production seed, or the form's *Set up* button). Feeding more than the stock entered is no longer a dead end: the form says so and records it only when the worker ticks *Stock not entered yet — record anyway*. The quick-entry screen uses the same rows and override.
- Fixed: the Add Animal form's dropdowns overflowed ("Female · Cow") on narrower tablets.
- Migration `a8d0c2e4f6b1` (farm setting, senior rules, standard feeds) — **run it on the server before using this build.**
- Tests: backend +13 (registration, farm numbers, pregnancy from an insemination, dry-off setting and permission, standard feeds, the stock override), four updated for the new identifier rule; Flutter 247 (+7). PostgreSQL migration parity, downgrade and re-upgrade verified, including the data step on a farm that already has a silage.

**Next:** the health requests from the same testing.

## v0.7.0 — Scan-first worker rounds (QR)

Merges PR #11's QR quick entry (withheld milk enforced server-side, medicine only through the pharmacy, no guessed routes, Arabic/Persian digits) and builds its follow-ups, from a workflow analysis of the 06:00 round (`docs/QR-ANIMAL-QUICK-ENTRY.md`).

**Delivered:**
- Camera QR scanning on the tablet, offline (ADR-003: `mobile_scanner`, `pdf`, `printing`, `barcode`); the camera permission is optional in the manifest.
- QR labels for animals and pens printed or shared as an A4 PDF from the tablet; Arabic names print correctly.
- Pen/group labels (`origami://group/{id}`) open the group's feeding round and members, never one animal.
- The worker screen shows what is already recorded today; a second milking in the same session needs a tick.
- Feed rows from the animal's own program with planned amounts as hints and *Fill planned amounts*; the worker confirms every figure.
- Rounds from My Day (morning/evening milking, individual feeding) with who is done and who is left; *Scan next automatically*.
- Entry points: *Scan an animal* on My Day and in the Record sheet opens the camera; *Print QR labels* on the Animals screen; *Quick entry* and *QR label* in the Digital Twin's Record sheet.
- Tests: Flutter 240 (+18 including PR #11's); backend unchanged and passing.

**Next:**
- Photo attachments with private storage; body-condition scoring; cross-device duplicate reconciliation; barn-light device testing of labels.

## v0.6.1 — Health and Mouneh in the V3 layout

**Delivered:**
- Health: the prototype's command centre (open cases and follow-up, withdrawal review with its caveat, the clinical record), header actions for opening a case, recording an observation and emergency triage, and real tabs in place of three "coming soon" placeholders. Health cases reach the tablet for the first time — list, detail with the veterinarian's diagnoses and plans, open / monitoring / close, offline through cache rules — and on each animal's Health tab. Fixed: the recommendations view crashed its layout on a wide tablet (`IntrinsicHeight` around a `LayoutBuilder`).
- Mouneh: every screen translated to Arabic (196 strings), the module header with *Start a batch* / *Record a sale* / *New product*, figures, underlined tabs, empty states and caveats; the add-material dialog no longer hides a refusal.
- Shared: a header band with an eyebrow over a two-line subtitle no longer overflows on the plain (no-artwork) header.
- Demo data: Bella's two earlier mastitis treatments now sit in closed health cases with the veterinarian's diagnosis and plan; the snapshot carries the cases and the farm's observations.
- Tests: Flutter 222 (+9); backend suite unchanged and passing.

## v0.6.0 — The V3 prototype's layout on the tablet

Brings the farm-wide V3 prototype's UX (`prototypes/origami-farmos-v3.html`) into the Flutter tablet on the real backend, as the prototype's own README asks, starting with animals, My Day and feed.

**Delivered:**
- Shared page anatomy: eyebrow headers on every top-level screen, section headings, dashed empty states, caution notices, record tiles, fact lists and underlined tabs (`core/widgets/ux_blocks.dart`).
- Animal Digital Twin rebuilt as header card + four figures + capability-gated tabs (Overview, Milk, Feed, Weight, Reproduction, Health & medicines, Timeline) with a grouped *Record* sheet; dated weights recorded from the tablet (offline too); a ration-readiness card that calculates nothing; a merged timeline; a missing or not-yet-loaded animal no longer crashes the screen.
- Animal registry with search by any identifier and status filters including animals that left the farm.
- My Day: today's milking, feeding and egg-collection routine, ticked off only from today's records.
- Feed & nutrition: *Make feed mix* / *Record feeding*, ledger-derived figures, the prototype's tab order, rounds recorded today per plan line. Fixed: five feed tabs hid their tap ripple behind a coloured box (a debug-mode assertion).
- Health: the AI caveat and an honest empty state.
- Demo snapshot now carries each animal's weights. 197 strings added in English and Arabic (observation types and event names among them, which were English-only).
- Tests: Flutter 213 (+17, including screens drawn over the bundled snapshot through a new test harness); analyzer unchanged at 0 errors.

**Next:**
- The prototype's Overview and Intelligence pages, Inventory / Crops / Operations / Finance restyles, and body-condition scoring (a capability with no record yet).

## v0.5.0 — The livestock record: history, groups and reproduction

Completes the generic animal model's remaining steps (docs/GENERIC-ANIMAL-CAPABILITY-MODEL.md §13: reproduction, groups, incubation) from LIVESTOCK-SCHEMA, REPRODUCTION-SCHEMA and PRODUCTION-SCHEMA §8.

**Delivered:**
- Backend: migration `b5e7a9c1d3f8` (animal state history; group type policies, memberships, head-count ledger, relationships; breeding events, pregnancy episodes and checks, births and offspring, lactation episodes, incubation batches and hatches; species gestation / incubation days) with a backfill of existing flags, herd names and flock counts. 27 new endpoints. Pregnancy and lactation are a projection of their episodes; an exit closes memberships, lactation, pregnancy and feeding and blocks later milk and feeding; feed inheritance follows real memberships. Identifier search and lookup.
- Tablet: Reproduction & milking and Herd & family on the Digital Twin, the full reproductive record with registration of untagged newborns, Record exit, the reproduction day on the Animals screen, group sheets (members, ledger, incubator) from the Animals and Egg screens, a group picker in the animal form; Milk and Egg screens now load for animal-care staff. Offline and standalone through cache effects; 142 new AR/EN strings.
- Tests: backend 478 (SQLite; the parity and backfill tests also on PostgreSQL 16); Flutter 196.

**Next:**
- Unified production records (§13 step 9) and an admin UI for the species catalog (step 12).
- The cross-cutting move of quantities and money to `numeric`.

## v0.4.0 — Feed intelligence, farm pharmacy, emergency protocols and the specification gap closure

Adds the generic animal and feed architectures' later increments (numbered
mixes, feed performance intelligence), the medicine & pharmacy module, the
clinical decision support / emergency protocol engine, and then closes every
gap the merged database specifications (PR #10) still listed against them.

**Delivered:**
- Backend: `units_of_measure`, `farm_assets`, `notification_routes`, `scheduled_job_runs`, `health_cases`, `diagnoses`, `treatment_plans`, `animal_health_conditions`, `animal_weight_records`, `purchase_requisitions` (+ lines, approvals), `inventory_reservations` and the referencing columns on feed batches, feeding events, lots, administrations, treatments, observations and emergency tables (migration `a7c9e1f3b5d7`, downgradable). New routers: `/units-of-measure`, `/assets`, `/notification-routes`, `/scheduler`, `/health/cases`, `/animals/{id}/conditions`, `/animals/{id}/weights`, `/procurement/requisitions`; `/pharmacy/reservations`, `/pharmacy/transfers`; `/emergency/offline-runs`, `/emergency/reassessments/check`; `/feed-mix-settings`; `/feed-performance/ingredient-lots`, `/feed-performance/effective-feed-value`.
- Feed performance 2.0: lactation-curve, peer-group and production-curve baselines, the full alert catalogue with structured suggested actions, effective feed value, ingredient-lot and supplier signals, re-evaluation on every feeding, lot and context change, a daily scheduled cycle. Pharmacy: unit-referenced quantities, reservations that reduce eligible stock, paired-transaction transfers, requisitions that go through submit / approve / reject with the approving authority snapshotted and that count as incoming supply, prescription-product binding on administrations, per-person routed notifications, a daily expiry scan. Emergency: the engine opens and closes its own health cases, reads recorded allergies and open diagnoses, refuses a weight older than the protocol allows, routes its tasks by role, checks reassessments every 15 minutes, and revalidates protocols executed offline from the signed package, recording every discrepancy.
- Cross-cutting: `database/schema.sql` is rendered from the ORM (`python -m app.export_schema`), `api/openapi.yaml` exported from the application (`python -m app.export_openapi`), and both are checked by tests; `tests/test_migrations.py` proves migration ↔ ORM parity, the demo seed and a downgrade/upgrade round trip on SQLite and on PostgreSQL 16; a backend CI workflow runs the suite with a PostgreSQL service on every push. Found and fixed on the way: boolean literals in two migrations and foreign-key ordering in the seeders that only PostgreSQL rejects, a notification id column too narrow for routed copies, and SQLAlchemy 2.1's change of default PostgreSQL driver (now pinned by the application).
- Tablet: Give medicine and Assess animal from the animal profile; the care record on the Digital Twin (doses with their lots, withdrawal in force, standing conditions, latest weight, open case, live emergency); entity routes for every pharmacy, emergency, health-case, feed and procurement record, with the Health screen opening the right tab; **offline protocol execution** — triage on the device from the signed package with the server's own scoring, eligibility and dose arithmetic (`lib/emergency/offline_engine.dart`), the protocol walked step by step at the animal, and the run queued for the server's revalidation. 176 Flutter tests.

**Next:**
- Versioned statistical / AI feed-performance models behind the same assessment, evidence and confidence contract.
- Push / SMS channels on notification routes; a separate worker when the API runs as more than one process.
- Procurement beyond requisitions (purchase orders, receipts, invoices) and costing attribution.

## v0.3.0 — Farm Visits & Agri-Tourism Module

Adds the license-gated Farm Visits & Agri-Tourism module (tech spec v0.6)
on top of v0.2.0, structured the same way as the Mouneh module.

**Delivered:**
- Backend: `visit_opening_calendar`, `visit_session`, `visit_package`, `visit_activity`, `visitor_profile`, `visit_booking`, `visit_booking_activity`, `visit_staff_roster`, `visit_cost`, `visit_retail_sale`, `visitor_feedback`, `visit_incident`, `visit_events` tables (reusing the existing `module_licenses` table for the license itself) + a pure, unit-tested analytics/validation engine (`app/visits/analytics.py`) + all 15 spec API endpoints plus a few extensions (`/modules/visits/status`, `/visit-calendar`, `/visit-sessions`, `/visit-packages`, `/visit-activities`, `/visitors`, `/visit-bookings` + lifecycle actions, `/visit-staff-roster`, `/visit-costs`, `/visit-retail-sales`, `/visitor-feedback`, `/visit-incidents`, `/reports/visit-profitability`), all license-gated and RBAC-checked (`visitor_coordinator`, `activity_staff`, `cashier` roles added).
- Configurable opening calendar (never hard-coded to any specific weekday), dynamic package/activity builders (Horse Ride and Cheese Making Workshop are seeded examples only), a full booking state machine (draft → confirmed → checked_in → completed, plus cancelled/no_show/refunded) with session-capacity and activity-capacity/animal-welfare/handler-assignment checks enforced at the right step, offline-safe idempotent walk-in bookings, a Farm Shop / Visitor POS that deducts either plain inventory or Mouneh finished-goods stock and posts into core Sales & Finance, and a profitability report computing every §9 formula (visitor revenue, direct visit cost, gross margin, revenue/visitor, activity utilization, retail conversion, average basket value, package profitability) from granular components rather than a booking's stored total.
- 149 backend tests passing (30 new pure-engine tests + 28 new API tests on top of the prior 91); `database/schema.sql` and a new Alembic migration verified against real PostgreSQL 16 (upgrade + downgrade), including a cross-module demo sale that debits real Mouneh Makdous stock.
- Mobile: all 10 screens from the build prompt (Dashboard, Opening Calendar, Package Builder, Activity Manager, Booking Form, Visit-Day Briefing, Visitor Check-in, Farm Shop/POS, Staff Roster & Costs, Profitability Report) behind one new "Farm Visits" nav entry, wired to a real `VisitsProvider` + offline-first `VisitsWriteService` (SQLite + event log + sync queue, same pipeline as the rest of the app), a Dart port of the analytics engine with its own unit tests, and live cross-module POS deduction through the existing `FeedProvider`/`MounehProvider`. Verified via a green GitHub Actions APK build — see `mobile/flutter_app/README.md` "Verification status".

**Next:**
- Wire `VisitsProvider` to read its state back from SQLite on launch (currently write-only persistence, like every other provider in this build).
- Feedback & Follow-up as its own screen if a future spec revision splits it back out of Visitor Check-in.
- Non-goals explicitly deferred per the build prompt: public booking website, online payment gateway, automated WhatsApp sending, QR ticket generation, CRM campaign automation, advanced tax/accounting integrations.

## v0.2.0 — Mouneh & Farm Product Processing Module

Adds the license-gated Mouneh & Farm Product Processing module (tech spec
v0.5) on top of the v0.1.0 MVP.

**Delivered:**
- Backend: `module_licenses`, `mouneh_products`, `mouneh_recipes`, `mouneh_recipe_items`, `raw_materials`, `cost_components`, `production_batches`, `batch_input_consumptions`, `finished_goods_stock`, `mouneh_sale_lines`, `mouneh_events` tables + a pure, unit-tested costing engine (`app/mouneh/costing.py`) + 17 new API endpoints (`/modules/*`, `/mouneh/*`), all license-gated and RBAC-checked.
- Super-user module activation, dynamic product creation (no hard-coded product types — verified in tests by creating a non-Makdous product), versioned recipes (never mutated in place), planned + actual cost calculation, full batch lifecycle (create → consume → complete → finished goods), sales with automatic FIFO stock draw-down and profit calculation, and a profitability dashboard with a continue-production/slow-mover/review-pricing recommendation per product.
- Makdous seeded as example data only, via the same dynamic mechanism a manager would use — 41 new backend tests (costing engine + API), all passing; `database/schema.sql` and a new Alembic migration verified against real PostgreSQL 16 (upgrade + downgrade).
- Mobile: all 7 screens from tech spec v0.5 §6 (Dashboard, Product Builder Wizard, Recipes & Materials, Cost Preview, Production Batches, Finished Goods, Sales & Profitability) behind one new "Mouneh & Products" nav entry, wired to a real `MounehProvider` + offline-first `MounehWriteService` (SQLite + event log + sync queue, same pipeline as the rest of the app), plus a Dart port of the costing engine and its own unit tests. Not yet verified against a real Flutter build — see `mobile/flutter_app/README.md` "Verification status".

**Next:**
- Verify the Mouneh mobile UI against a real Flutter build/APK.
- Wire `MounehProvider` to read its state back from SQLite on launch (currently write-only persistence, like the rest of the app's providers — see `mobile/flutter_app/README.md`).
- Real super-user login/role switching in the mobile UI, replacing the Settings-screen `Switch` stand-in.

## v0.1.0 — Tablet MVP Prototype

First implementation pass following the AI Agent Build Prompt / Technical
Specifications v0.3 build order (design tokens → AppShell → 10 Option C
screens with mock data → local SQLite → core workflow writes → FastAPI
backend + PostgreSQL schema → sync skeleton → rule-based recommendation
engine → tests + docs).

**Delivered:**
- All 10 Option C screens (Flutter) + Animal Digital Twin detail screen, on-brand and data-driven.
- EN/AR + RTL support, offline-first local write pipeline for the core animal/task/feed workflows.
- FastAPI backend: every endpoint from tech spec §12, PostgreSQL schema + Alembic migrations (verified against real PostgreSQL 16), rule-based recommendation engine (6 rules, unit tested and wired to real seeded data), RBAC.
- 66 backend tests passing; mobile widget/unit tests written but unverified (no Flutter SDK in the build environment — see `mobile/flutter_app/README.md`).

See `backend/README.md` and `mobile/flutter_app/README.md` for the detailed
completion boundary, and `product/TRACEABILITY.md` for the requirement map.

**Next (tech spec milestones M4–M9):**
- Wire remaining dashboards (Milk/Egg/Produce/Sales trend panels) to the local SQLite repository layer instead of the static demo dataset.
- Network the sync queue to the backend's `/sync/push` / `/sync/pull` (currently simulated on-device).
- Mobile login/role-switching UI on top of the already-implemented backend RBAC.
- Pilot hardening: exports, onboarding, conflict-review UI.
