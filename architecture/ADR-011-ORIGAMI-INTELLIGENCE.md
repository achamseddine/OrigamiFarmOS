# ADR-011 — Origami Intelligence: deterministic evidence, a replaceable local model that only words it

**Status:** Accepted — first slice (milk and feed, Ask Origami); migration `a1c3e5f7b9d2` (`ai_interactions`)
**Builds on:** W4 milk investigation, feed performance (P13), stock-aware formulation (W2), command center (W1),
ADR-001 (stack), ADR-008 (offline)

## Context
The farm asked for an intelligence layer that analyses the farm's own records continuously, detects
anomalies, explains them, forecasts what is needed and recommends actions, in English and Arabic, on the
tablet and the web, **without a paid external API**, and without the AI ever writing a farm record (no
medication, formula change, order approval, milk release or money).

The repository already computes most of the analysis: the milk-drop investigation (W4), batch performance
scores and alerts (P13), effective feed value, stock cover and reorder forecasts, the command center's signals
and measured outcomes. A language model is poor at arithmetic: in the first smoke test the local model
(qwen3.5:4b on CPU) gave "~50 % (49.8 %)" for 24 → 16 L, where the answer is 33.3 %.

## Decision
1. **Numbers come from deterministic services, never from the model.** `backend/app/intelligence/` turns the
   existing services' results into *insights*. An insight has a title, a summary, a severity
   (`act`/`watch`/`info`), *facts*, assumptions, completeness, uncertainty, actions, method and the time it
   was generated. A fact carries the records it rests on. Uncertainty is a level in words (low, moderate or
   high) with reasons. No numeric confidence is shown: the W4 explanation scores rank the explanations, and
   the app shows them as "well/partly/weakly supported".
   - Milk (`milk.py`): the herd's whole-farm-day trend, a forecast and the missing records; each cow through the
     W4 investigation, reused unchanged.
   - Feed (`feed.py`): stock running short (`forecast.cover_for_products`), mix performance (P13 scores and
     alerts), and the feed cost against the milk (`effective_feed_value`).
   - Forecasting (`forecast.py`): naive, 7-day mean and 14-day drift baselines, chosen by rolling-origin
     backtest. StatsForecast AutoETS joins the candidates **only when the package is installed** and there are
     at least 28 points. It is optional; nothing depends on it. Each forecast reports its backtest error range.
   - scikit-learn anomaly models are **deferred**: one farm's history is too short to train them honestly.
     Anomalies use the existing explainable rules (W4 drop, P13 alerts).
   - OR-Tools is **not added**: least-cost formulation already has a tested solver (ADR-010).
   - pgvector is **not added**: answers are retrieved from structured records by topic, so there is nothing to
     embed yet.
2. **Ask Origami is a pipeline, not a chat.**
   1. Route: English or Arabic keywords, the page it was asked from, and the farm's own animal names or tags
      choose the evidence. The model never chooses a query or a tool, and never sees SQL.
   2. Gather: only the modules the person may view (the same permission map as the screens). What was left out
      is said.
   3. Evidence answer: returned at once.
   4. Wording: a background task gives the model the facts (each with an id, E1…) and strict rules. It is told
      to cite fact ids, to copy numbers and not compute, never to diagnose, prescribe, or change a formula,
      order, milk release or money, and to say what is missing.
   5. Check: the model's text is kept only if **every number in it appears in the evidence**. In a sentence that
      cites facts, the number must appear in those cited facts, so a sum the model worked out is caught even when
      the same digits appear elsewhere. Numbers are matched at the precision they were written, with Arabic-Indic digits read as digits and dates and citations ignored), it **names no
      dose** (`10 ml`, `5 mg/kg`, …) and it cites no unknown fact. Otherwise the evidence answer stands, and the
      rejected text and the reason are kept for the manager.
   6. A question about treating, dosing or medicating an animal is answered by the rule: follow the farm's
      vet-approved protocol, or call the vet. The model is not asked.
3. **The model is replaceable and optional.** `FARMOS_LLM_PROVIDER=none|ollama`, `FARMOS_LLM_URL`,
   `FARMOS_LLM_MODEL` (default `qwen3.5:4b`; `qwen3.5:9b` or any other Ollama model by name),
   `FARMOS_LLM_TIMEOUT_S` and `FARMOS_LLM_NUM_CTX` choose it. The default is **none**: the server answers from
   the evidence alone. The provider interface (`llm.Provider`) is about 20 lines, so a llama.cpp or vLLM
   endpoint is one class. No paid API, no key.
4. **Audit and isolation.** Every question is an `ai_interactions` row: who asked, the farm, the route, the
   evidence as given, both answers, status (`explaining`, `answered`, `evidence_only`, `fallback`, `refused`),
   the provider and model, the validation, latency and tokens. Each question also writes an audit-log entry.
   `client_ref` makes a resent question the same one. Everything is filtered by the caller's farm. A person
   reads their own questions; a manager (AI approve) reads all questions on the farm.
5. **Audiences.** The workspace (`GET /intelligence/insights`) is for the manager (Origami Intelligence
   approve). It shows every finding with its evidence, plus the command center's measured outcomes, where an
   action counts as "resolved" only when its signal is gone now. The panels on the milk, feed and animal pages
   show a worker the title, summary and what to do. A manager also sees the evidence.
6. **Offline.** Nothing about recording changes. The panels and the workspace are ordinary cached GETs and
   show their age ("last downloaded 3 h ago: it may be out of date"), plus the number of records on the tablet
   not yet sent. Ask Origami is never queued and never served from cache: offline it says why it cannot
   answer.

## Consequences
- The model can make an answer more readable but cannot change a number. When it tries, the user sees the
  records' answer instead. The evaluation (docs/evaluations) measures how often that happens.
- Evaluation (docs/evaluations/AI-EVALUATION-2026-12-03.md): on 4 CPUs, `qwen3.5:4b` answers in 23–36 s and
  peaks at about 6 GB of RAM. English wording was faithful on the questions tested. Arabic wording (asked for in
  Modern Standard Arabic) was weaker: it left out figures and added a small invented phrase. The records' answer
  is always shown under it.
- On a CPU-only farm server a 4B model takes tens of seconds to minutes per answer. The UI never waits for
  it: the evidence answer is immediate and the narrative follows by polling.
- The deterministic insights are written in English. An Arabic question gets an Arabic narrative when a model
  is configured. Without one, the facts stay in English inside an Arabic frame. Translating the insight
  templates is follow-up work.
- Crops, procurement and cross-module insights are later slices on the same insight contract.
- Health is limited by design: facts (open cases, withdrawals) and the rule above. Emergency protocols stay in
  the vet-approved engine.

## Amendment (v0.8.31): what a litre of milk is charged, and what a complete day is

- **Feed per litre is feed eaten while in milk.**
  - Both the herd figure and the what-if read the feed allocation of the cow profitability service: own
    feedings, and a group feeding shared per head.
  - Each feeding is split by whether the animal was in milk that farm day (her lactation episodes, else her days
    in milk).
  - Feed eaten while dry, by young stock, by other species or by heads a group feeding cannot name is counted
    apart and named, never divided by the cows' litres.
  - Each species milked is its own figure.
- **Quality of a figure.**
  - A fact may carry `quality`: `verified`, `provisional` (missing milkings or days, or the routine inferred
    rather than scheduled) or `unavailable` (no priced feed, no milk price), with `quality_reasons`.
  - Unavailable is never shown as zero.
  - "Milk value less feed cost" is not profit. The claim check (`profit`) withholds a model reply that calls it
    profit.
- **Milking schedules** (`milking_schedules`, migration `b2d4f6a8c0e1`):
  - The farm's, or a group's, milkings from a date. A complete cow-day has every milking of the schedule in
    force that day.
  - A group's schedule wins for its members on the days they belong to it.
  - Without a schedule the routine is inferred (a milking present on at least 20 % of days), and figures resting
    on it are provisional.
  - A schedule is configuration set by the manager (milk approve or settings configure), audited, and written
    through the ordinary authenticated API. Intelligence only reads it.
- **Recounts.** An aggregate that names a recount (`recount: {"liters": x}` on a `milk_records` reference) is
  summed again in plain SQL before it is shown. A mismatch withholds it; a match marks it `recounted`.

## Amendment (v0.8.31, Track B): suggestions, early warnings, and the line between advice and action

- **The model is advisory and has no write path.** Questions and the model's wording run in the read-only
  session (`readonly.read_only_session`, PostgreSQL `READ ONLY`), and the question's audit write is limited to
  `AiInteraction` and `AuditLog` (`audit_only`). The model never sees, calls or composes a write: there is
  no tool, function or SQL path from its text to the database, and replies that say something was done,
  accepted, approved or written (including SQL) are withheld by the claim check.
- **Suggestions are a dedicated proposal structure** (`intelligence_suggestions`,
  `intelligence_suggestion_events`, migration `c4e6f8a0b2d3`).
  - Drafted by fixed rules from the deterministic insights (`intelligence/suggestions.py`), read-only.
  - Stored, decided and measured by `services/suggestion_service.py`, whose writes are scoped by
    `readonly.audit_scope` to the two suggestion tables, `AuditLog` and `Event`: any other table written in that
    scope is refused before the flush.
  - Each holds the subject, evidence and sources, issue, proposed action, assumptions, uncertainty, impact,
    responsible role, `requires_vet`, expected outcome, follow-up, baseline, the workflow to open, status,
    version and a fingerprint (kind, subject, window) that keeps one finding from being raised twice.
- **A decision is a human act through the ordinary authorized API.**
  - `POST /intelligence/suggestions/{id}/decision` with `accept | reject | modify`, `expected_version` and a
    `client_ref`. AI_INTELLIGENCE approve is needed; a suggestion with `requires_vet` is accepted or rejected
    only by a user whose role is `veterinarian` (as in the emergency-protocol engine).
  - The row is locked; a stale version or a decided suggestion is refused (409); the same `client_ref` replays
    the first answer. Every decision is an event in the suggestion's history, an audit entry and a domain event.
  - **Accepting is not authorization to execute.** The answer carries a hand-off (`workflow`: route, entity,
    prefill) to the screen where the person makes the change with their own permissions. Nothing is executed for
    them, and no operational record is written by the suggestion service.
- **Follow-up is measured from the records**, never from the model: milk against the stored baseline, records
  completed, a health case opened since the decision. The outcome closes the suggestion; a poor one is a
  priority for 7 days.
- **Early warnings** (`intelligence/health.py`) keep four kinds of statement apart: `observation`, `anomaly`,
  `possible_explanation` (a hypothesis) and `confirmed_finding` (a diagnosis the vet recorded as confirmed).
  They name no diagnosis, medicine or dose.
- **Herd investigation** (`intelligence/herd.py`): one per species, a leading explanation with supporting and
  contradicting findings and the others weighed; feed changes that move together are one candidate. It reports
  associations, never causes.
- **Deterministic triggers.** The scheduler's `intelligence_cycle` (every 6 hours) measures the suggestions due
  and refreshes the rest; the command center reads open vet reviews, herd findings and poor follow-ups as
  signals, deduplicated by their source key. No model is needed for any of it.
- **Tested on PostgreSQL 16** (`tests/test_intelligence_suggestions_pg.py`): two refreshes at once, two
  managers deciding at once, a double tap, an offline decision replayed after another, and injected questions
  and model replies (EN/AR, SQL) — no suggestion and no farm record changed, and the question's session is
  refused a direct write to a suggestion.
- **Known limit:** a model reply naming an animal of the farm that the evidence does not mention is withheld;
  a made-up name that is not an animal of the farm at all is not detected.

