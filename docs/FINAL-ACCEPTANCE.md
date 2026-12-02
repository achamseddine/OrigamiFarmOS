# Final integration acceptance (master prompt Group F)

Updated 2026-12-01 for v0.8.21: Packages 1–7 and 11–13 were released in v0.8.20 (PR #44, commit `d642251`); Packages
8–10 are integrated on top of it in `claude/release-v0.8.21`, with Package 8's migration now revising the v0.8.20 merge
revision `e5a7c9b1d3f6`, so the one head is `a2c4e6f8b0d1`. The rows below were first written on 2026-11-27.

First written 2026-11-27. Branch `claude/f-integration-acceptance`: every package's branch merged into one tree, with the one
migration that joins the two package chains (`e5a7c9b1d3f6`, no schema change). It exists to prove the packages work
together; **it is not a merge request for the main branch**: each package goes in through its own PR, in the order below.

## 1. What was integrated

| Package | Branch | PR | Migration (revises) |
|---|---|---|---|
| 1 Purchases in the books | `claude/p1-purchase-payables` | achamseddine/OrigamiFarmOS#34 | `b5d7f9a1c3e6` (main `a3c5e7f9b1d2`) |
| 2 Procurement | `claude/p2-procurement` | achamseddine/OrigamiFarmOS#37 (on #34) | `c7e9a1b3d5f8` (`b5d7f9a1c3e6`) |
| 3 Cow profitability | `claude/p3-cow-profitability` | achamseddine/OrigamiFarmOS#39 | none |
| 4 Offline sign-in | `claude/p4-offline-signin` | achamseddine/OrigamiFarmOS#35 | none |
| 5 Offline milk, AM/PM | `claude/p5-offline-milk-safety` | achamseddine/OrigamiFarmOS#36 | none |
| 6 PostgreSQL staging | `claude/p6-postgres-staging` | achamseddine/OrigamiFarmOS#38 | none |
| 7 Crop cycles | `claude/p7-crop-cycles` | on #37 | `d9b1c3e5f7a2` (`c7e9a1b3d5f8`) |
| 8 Corn silage | `claude/p8-corn-silage` | on P7 | `e3f5a7c9b1d4` (`e5a7c9b1d3f6` since v0.8.21) |
| 9 Equipment maintenance | `claude/p9-equipment-maintenance` | on P8 | `f1b3d5a7c9e2` (`e3f5a7c9b1d4`) |
| 10 Animal photos | `claude/p10-animal-photos` | on P9 | `a2c4e6f8b0d1` (`f1b3d5a7c9e2`) |
| 11 Nutrient assessment | `claude/p11-nutrient-assessment` | isolated | `b7d9f1a3c5e8` (main `a3c5e7f9b1d2`) |
| 12 Least-cost drafts | `claude/p12-least-cost` | on P11 | `c9e1a3b5d7f0` (`b7d9f1a3c5e8`) |
| 13 Feed actions and outcomes | `claude/p13-feed-actions` | on P12 | `d1f3a5c7e9b2` (`c9e1a3b5d7f0`) |

PR numbers for 7–13 are in the hand-off; a PR's base is the package below it until that one merges.

**Merge order:** #34 → #37 → P7 → P8 → P9 → P10, then P11 → P12 → P13; #35, #36, #38, #39 at any point. The two migration
chains both start from `a3c5e7f9b1d2`: whichever chain merges second adds `e5a7c9b1d3f6` (this branch's, unchanged) so
Alembic has one head. Release notes and the workflows' "what is new" lists are unions; the version label is the highest.

## 2. Results — PASS / FAIL / NOT RUN

| Check | Result | Evidence |
|---|---|---|
| Backend tests, SQLite (each package branch) | PENDING | `scripts/verify-all.sh` per branch, see the hand-off table |
| Backend tests, PostgreSQL 16 (each package's `_pg` suite, races included) | PENDING | the PostgreSQL steps of `verify-all.sh` |
| Migrations from empty on PostgreSQL 16, one head, parity with the models (integration tree) | PASS | `test_migrations.py` with `FARMOS_TEST_POSTGRES_URL`; head `e5a7c9b1d3f6` |
| Integration journey on PostgreSQL 16 (`test_integration_journey_pg.py`) | PASS | §3 |
| Staging rehearsal on the integration tree (`scripts/staging/staging.sh all`: PostgreSQL 16 from empty, migrations, synthetic farm, 22 API smoke checks, `pg_dump` + checksum, restore compared table by table, restart persistence, reconciliation dry runs) | PASS | local cluster, report `summary-20261127T095226Z` |
| App tests (tablet and web code, EN/AR layout sweep) | PENDING | `verify-all.sh` app step |
| Web release build | PENDING | `verify-all.sh` web step |
| Android APK build | NOT RUN here | built by CI (`build-apk.yml`) on push; no Android SDK in this container |
| Staging with Docker (`STAGING_MODE=docker`) | NOT RUN | no Docker daemon in this container; the local PostgreSQL 16 mode ran |
| A physical Android tablet: camera photos, QR scanning, offline sign-in after restart, the outbox draining after a day offline | NOT RUN | no device attached |
| Real farm acceptance with the farm's own records and people | NOT RUN | synthetic records only, by rule |
| External deployment (the farm server, Azure or other hosting) | NOT RUN | not authorised; nothing deployed |
| Real lab analyses, the farm's requirement figures, real prices | NOT RUN | fixtures only; the app says *insufficient data* without them |

## 3. The journey (one farm, PostgreSQL 16)
`backend/tests/test_integration_journey_pg.py`, a step of `verify-all.sh` on this branch:

1. Two suppliers quote barley; the order goes to the cheaper (USD 0.46); 500 kg received on credit: a lot with its
   supplier, price, order and delivery note; the bill USD 230.00 = accepted value (Packages 1–2).
2. A numbered mix of the dairy formula from that lot; its output lot traces back to the order and the delivery note.
3. Bella fed 20 kg of the mix and milked; her week's profitability counts the feed at its cost, nothing unpriced (Package 3).
4. The formula (1,000 kg) assessed against the cows' requirements: *meets*; least-cost drafts A and C found and A approved
   as a **draft** version: the active version, the batch's version and its cost unchanged (Packages 11–12).
5. Gigi's milk-decline alert acted on; the outcome measured once, *as expected*, with its confidence; a second
   measurement refused (Package 13).
6. The mixer's repair by an outside mechanic: one expense of USD 40, linked to the labour (Package 9).
7. Bella's photo kept by the server and shown on her record (Package 10).
8. Each step on the audit log; another farm gets 404 on every record of it and sees no event.

Crop cycles and silage (7–8) have their own end-to-end PostgreSQL suites; offline sign-in and offline milk (4–5) are
app-side and covered by the app tests; the device checks are in §2 as NOT RUN.

## 4. Five-minute operator check (tablet or browser, after a deployment to staging)
Sign in as the manager, then:

1. **Sign-in offline** — sign out, put the tablet in airplane mode, sign in again with the same password: the farm opens
   with *Working offline*. Back online, the pending count drains to zero.
2. **Milk** — record a morning milking for one cow: it shows *Morning* in Beirut time; one that is under withdrawal is
   refused for the tank.
3. **Buying** — Feed → Buying: open the latest order, *Ordered vs delivered* shows accepted = billed.
4. **A mix** — Feed → Making: the last mix has its number; its trace names the supplier and the order.
5. **Nutrition** — Feed → Nutrition: open the last assessment: the base kg are the formula's own; without an analysis it
   says *Insufficient data* and recommends nothing.
6. **Least cost** — open the last run: drafts with costs, or *Infeasible* with the reason; nothing became active.
7. **Performance** — Feed → Performance: an alert with an action shows *Measuring* or its outcome with a confidence.
8. **Equipment** — Equipment: what is due; a work order's cost = parts + labour.
9. **Photo** — open a cow: her photo loads (signed in); in a private browser window its address answers 401.
10. **Reports** — Reports → Cow profitability for this week: no cost shows as 0 when it is unknown.

Anything that fails: stop, note the screen and the time, and roll back to the previous build (the staging runbook,
`docs/runbooks/STAGING-POSTGRES.md`).

## 5. Determination: staging, not production
**Ready for a staging deployment** on PostgreSQL 16 once the PRs are merged in the order above: every package's tests pass
on SQLite and PostgreSQL (subject to the PENDING rows above), the integrated schema migrates from empty to one head, the
journey passes on one farm, and the staging rehearsal (backup, restore, restart, reconciliation dry runs) passes on the
integrated tree.

**Not ready for production.** Before production, and not done here:
- a physical Android tablet test of camera, QR, offline sign-in and a day's outbox (§2);
- a real farm acceptance with the farm's people, on staging, with the farm's own figures (requirements from its
  nutritionist, lab analyses, prices);
- the APK built and installed from CI, and the web app served by the farm server;
- the production deployment itself, its backups and a restore drill on the production host, authorised by the owner;
- reconciliation dry runs on a copy of the real data, reviewed before any apply.
