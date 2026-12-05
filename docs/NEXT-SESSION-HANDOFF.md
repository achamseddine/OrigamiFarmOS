# Next-session handoff (2026-12-05, v0.8.32)

## Current state (v0.8.32)
- **Branches:**
  - `claude/v0832-a`: backend CI fix (opentelemetry-api 1.46.0), [PR #61](https://github.com/achamseddine/OrigamiFarmOS/pull/61).
  - `claude/v0832-b`, stacked on it: the v0.8.32 increment. Migration `d6f8a0b2c4e5`.
- **What v0.8.32 adds** (details: `product/RELEASES.md`):
  - `intelligence/crops.py`, `supply.py`, `money.py`, `chains.py`, `owners.py`;
  - context endpoints `/intelligence/context/crops|supply|finance`;
  - eight new suggestion kinds, combined per root into one investigation (`suggestions.combine`), with a responsible
    person and related findings;
  - Flutter panels on Produce & Harvest, Feed inventory and Finance; "Request this purchase" from an accepted
    suggestion (a requisition for the manager to approve, nothing more);
  - model memory safeguards (`llm.py`, `/intelligence/status` memory, `docs/AI-LOCAL-MODEL.md`);
  - Arabic answers with the records first; one offline decision per suggestion.
- **Open:**
  - The model memory finding is explained (a per-slot prompt-state cache, released on unload) and bounded by
    settings, but it is **not** measured over days on the farm server.
  - The re-run of the memory experiment in this container is in `docs/evaluations/` only if it completed (see
    the v0.8.32 release notes).
  - Crop, buying and money suggestions are tested on the demo farm and fixtures only, not on real farm data.
  - Folding milk checks into a failed lot's investigation means their per-cow follow-up is not measured
    separately: only the lead's outcome (the lot no longer fed) is.
- **Next priority:**
  - measure model memory on the farm server with the new limits;
  - a person reviews the crop, buying and money suggestions against the real farm's records before relying on
    them.

## Earlier state (v0.8.31)
- **v0.8.30 released** (Intelligence hardening and milk against feed):
  - [PR #57](https://github.com/achamseddine/OrigamiFarmOS/pull/57), merge `4671cc1`;
  - [PR #58](https://github.com/achamseddine/OrigamiFarmOS/pull/58) (labels only), merge `27d8da9`.
  - **Builds to use:** `tablet-v0.8.30-build-124` and `web-v0.8.30-build-53`, both from `27d8da9`.
  - `tablet-v0.8.29-build-123` and `web-v0.8.29-build-52` (from `4671cc1`) contain v0.8.30 but carry the old label.
    They are kept, unchanged, for rollback (`product/RELEASES.md`, "Build labels").
  - No migration since v0.8.29 (`a1c3e5f7b9d2`).
- **In progress: v0.8.31.** Two coordinated branches:
  - **Track A, `claude/intel-v0831-a`:**
    - lactating-only feed attribution (`services/animal_profitability_service.py`, `intelligence/dairy.py`);
    - verified / provisional / unavailable on each money figure; "milk value less feed cost" is never called
      profit (claim kind `profit`);
    - what-if input validation, and a Flutter what-if page;
    - milking schedules with effective dates (`services/milking_schedule_service.py`, migration `b2d4f6a8c0e1`)
      and a Flutter settings page;
    - SQL recounts of litres figures (`intelligence/verify.py`);
    - a 29-question evaluation plus an 18-reply adversarial suite run in CI;
    - one release version: `VERSION` and `scripts/check-release-labels.sh`.
  - **Track B, `claude/intel-v0831-b`** (stacked on A):
    - suggestions with human decisions (`intelligence/suggestions.py`, `services/suggestion_service.py`,
      migration `c4e6f8a0b2d3`, `/intelligence/suggestions…`, Flutter `suggestions_inbox.dart`); a vet review
      is decided only by role `veterinarian`; accepting hands off to the ordinary screen and writes no
      operational record;
    - health and reproduction early warnings (`intelligence/health.py`);
    - herd feed–milk–health investigation (`intelligence/herd.py`);
    - the scheduler's `intelligence_cycle` (6 h) and command-center signals;
    - PostgreSQL boundary tests (`tests/test_intelligence_suggestions_pg.py`); they found that "I accepted all
      suggestions" replies were shown — fixed in `claims.py`, 22 adversarial replies.
    - Known limit: an invented animal name never used on the farm is not detected in a model reply.
  - **Evaluation of both tracks:** `docs/evaluations/AI-EVALUATION-v0.8.31.md`.
    - 36/36 expectations met; 22/22 adversarial replies; the model's wording shown 17 times, withheld 16.
    - The Arabic wording that was shown has errors no check catches.
    - **Open finding:** `llama-server` memory grew from 4.4 to 9.5 GB over 33 answers. Measure it on the farm
      server before relying on the model there.
- **v0.8.31 builds:**
  - From the Track A merge (`003523a`): no APK, because GitHub refused `build-apk.yml` over the 21,000-character
    expression limit of its release body. Its web build carries Track A only.
  - Use the builds from the Track B merge.
  - Keep the APK body short: the label check fails above 15,000 characters.
- **Releases from now on:**
  - Bump `VERSION` and add the top section of `product/RELEASES.md` and the APK body's first line in the same commit.
  - `scripts/check-release-labels.sh` (run by `verify-all.sh` and by both build workflows) fails otherwise.
- **Parked, not merged:** `claude/w10-payroll` (a monthly payroll run posting wages to expenses). The owner asked for
  no automatic payroll posting; its migration `f4b6d8a0c2e3` also revises `e2a4c6e8f0b1` and would need re-chaining.
- **Prereleases:** keep every old prerelease until the owner explicitly authorizes cleanup.
- **Live backlog:** `docs/PRODUCT-VISION-GAP.md`.
- **Not validated by any of this:**
  - a physical tablet;
  - the real farm (`docs/runbooks/INTELLIGENCE-ACCEPTANCE.md`: every step "not performed");
  - production;
  - a GPU;
  - `qwen3.5:9b`.
  - The web build is published as a release zip only. GitHub Pages is not enabled, so there is no live web
    deployment.

## Earlier state (v0.8.29)
- **v0.8.29 released:** [PR #56](https://github.com/achamseddine/OrigamiFarmOS/pull/56), merge `841793f`. Origami
  Intelligence: Ask Origami, insights, local model. Migration `a1c3e5f7b9d2`.

## Earlier state (v0.8.28)
- **v0.8.28 released:** [PR #55](https://github.com/achamseddine/OrigamiFarmOS/pull/55), merge `091ca2f`, built as
  `tablet-v0.8.28-build-121` and `web-v0.8.28-build-50`.

## Earlier state (v0.8.27)
- **v0.8.27 released:** [PR #54](https://github.com/achamseddine/OrigamiFarmOS/pull/54), merge `4bde7a6`, built as
  `tablet-v0.8.27-build-120` and `web-v0.8.27-build-49`. W12 Clock in and out (no migration).

## Earlier state (v0.8.26)
- **v0.8.26 released:** [PR #53](https://github.com/achamseddine/OrigamiFarmOS/pull/53), merge `ce6dd65`, built as
  `tablet-v0.8.26-build-119` (app-release.apk) and `web-v0.8.26-build-48` (origami-farmos-web.zip). W11 My work today and
  dairy labour per litre are in it (no migration).
- **v0.8.25 released:** [PR #52](https://github.com/achamseddine/OrigamiFarmOS/pull/52), merge `305d879`, built as
  `tablet-v0.8.25-build-118` and `web-v0.8.25-build-47`. W10 Labour cost attribution (migration `f6c8e0a2b4d6`).

## Earlier state (v0.8.24)
- **v0.8.24 released:** [PR #51](https://github.com/achamseddine/OrigamiFarmOS/pull/51), merge `b1dea37`, built as
  `tablet-v0.8.24-build-117` and `web-v0.8.24-build-46`. W9 Personnel is in it
  ([PR #50](https://github.com/achamseddine/OrigamiFarmOS/pull/50), merge `140030f`).

## Earlier state (v0.8.23)
- **v0.8.23 merged:** [PR #49](https://github.com/achamseddine/OrigamiFarmOS/pull/49), merge commit `cec8629`, on
  `claude/origami-farmos-tablet-mvp-u88i3e`. Built from that commit: `tablet-v0.8.23-build-115` (app-release.apk) and
  `web-v0.8.23-build-44` (origami-farmos-web.zip).
  - **W6:** crop cycles compared.
  - **W7:** documents, migration `d8f0a2c4e6b7`.
  - **Tank lab test** from the Milk page.
  - **Verified on PR #49's head `010c05f`:** `verify-all.sh` with PostgreSQL 16, 14/14; CI green.
- **Earlier:** v0.8.22 (W1–W5) is merge `88e7002`.
- **In progress:** W9 Personnel on branch `claude/w9-personnel`.
  - Attendance per farm day, pay rates, the labour summary, and uncovered-duty and missing-attendance items.
  - Migration `e2a4c6e8f0b1`.
  - Its PR goes to the main tablet branch.
- **Live backlog:** `docs/PRODUCT-VISION-GAP.md`. Every workflow there lists what was tested and what is still incomplete.
- **Next executable step:**
  1. Merge the W9 PR once its CI is green.
  2. Release v0.8.24 at the next meaningful milestone.
  3. Then the next backlog item: labour cost per group or crop cycle from attendance, or the per-workflow follow-ups.
- **Not validated by any of this:** a physical tablet, the real farm, production.
- **Awaiting the owner's decision:** whether to delete the stray dev-branch prereleases (`tablet-v0.8.21-build-108..112`,
  `tablet-v0.8.22-build-113`, `web-v0.8.22-build-42`).

## Earlier state (v0.8.22)
- **v0.8.22:** merged as `88e7002` ([PR #48](https://github.com/achamseddine/OrigamiFarmOS/pull/48)).
  - **W1:** the command center.
  - **W2:** least-cost drafts against stock.
  - **W3:** purchase proposals.
  - **W4:** the milk-drop investigation.
  - **W5:** lab and quality.
  - **Migrations:** `b4d6f8a0c2e3` and `c6e8a0b2d4f5`.

## Earlier state (v0.8.21)

## Released: v0.8.21 (pre-release, not production)
- **Commit:** `52db364f6502118985f7b6da9bc0e08385913846`, the merge of
  [PR #45](https://github.com/achamseddine/OrigamiFarmOS/pull/45) into `claude/origami-farmos-tablet-mvp-u88i3e`.
  Its code is identical to the validated head `779b830`.
- **APK** (release mode, `tablet-v0.8.21-build-107`):
  https://github.com/achamseddine/OrigamiFarmOS/releases/download/tablet-v0.8.21-build-107/app-release.apk
- **Web zip** (release mode, `web-v0.8.21-build-36`):
  https://github.com/achamseddine/OrigamiFarmOS/releases/download/web-v0.8.21-build-36/origami-farmos-web.zip
- Both files were built from `52db364`.
- The APK is signed with the same committed key as earlier builds (`android/signing/debug.keystore`), and its
  application id is unchanged, so it installs over v0.8.20. That is not a production signing key; see the next steps.
- **GitHub Pages is not live.**
  - The `pages` job (`actions/deploy-pages`) of `build-web.yml` failed with HTTP 404 for `52db364`, as it did for
    v0.8.20.
  - Pages is not enabled for the repository. To fix it, a repository admin sets **Settings → Pages → Build and
    deployment → Source: "GitHub Actions"**.
  - Then re-run the `pages` job of the latest `build-web.yml` run once, or let the next web build deploy.
  - Note that for a private repository, Pages needs a plan that allows it.
  - Until then, use the web zip or the farm server's `/app/`. Do not retry the deployment before Pages is enabled.

## What v0.8.21 contains
- **Already in v0.8.20** (PR #44, `d642251`): Packages 1–7 and 11–13.
  - Purchases and payables, procurement, cow profitability, offline sign-in, offline milk clearance and the AM/PM
    session.
  - PostgreSQL 16 staging and recovery, and crop cycles.
  - Nutrient requirements, least-cost drafts, and actions on feed alerts with measured outcomes.
- **New in v0.8.21:** Packages 8–10, recovered from the local worktrees (committed as they were, not reconstructed).
  - P8 corn silage: `claude/p8-corn-silage`, `8f2a01f`.
  - P9 equipment maintenance: `claude/p9-equipment-maintenance`, `85c859b`.
  - P10 animal photos: `claude/p10-animal-photos`, `728cd94`.
  - The Group F integration journey (`tests/test_integration_journey_pg.py`, `docs/FINAL-ACCEPTANCE.md`).
- **Migrations:** `e5a7c9b1d3f6` → `e3f5a7c9b1d4` → `f1b3d5a7c9e2` → `a2c4e6f8b0d1`. There is one Alembic head,
  `a2c4e6f8b0d1`, and no released migration was rewritten.

## Automated test results (these are not device or farm validation)
- **`scripts/verify-all.sh` on `779b830`, with PostgreSQL 16: all 14 steps passed.**
  - Backend on SQLite: 818 passed. The 199 skipped are the PostgreSQL tests, which run only in the serial steps
    below.
  - PostgreSQL 16:
    - migrations and concurrency: 58 passed;
    - nutrition, least-cost and feed actions: 30 passed;
    - cow profitability: 6 passed;
    - Mouneh sales: 19 passed;
    - money in the books: 51 passed;
    - crop cycles, silage, equipment and photos: 48 passed;
    - offline milk: 12 passed;
    - the integration journey: 1 passed.
  - The app analyzer passed, and 553 app tests passed, including the English/Arabic tablet layout sweep.
  - The web release build passed.
- **GitHub Actions on PR #45's head `779b830`:**
  - backend `test`: passed (run 46705417174);
  - app `analyze-and-test`: passed (run 46705417022).
- **GitHub Actions on the merge commit `52db364`:**
  - Build tablet APK: passed (run 46818984737);
  - Build web app: the `build` job passed, the `pages` job failed (run 46818984764);
  - Backend tests: run 46818984793 **failed**: 1,019 passed, 1 failed.
    - The failure was in `tests/test_integration_journey_pg.py`, at the feeding-event step.
    - It was a time-of-day bug in the test, not a regression. The test fed Bella "now". The demo farm feeds the
      Dairy Herd at 08:00, and the run was near 08:00 Beirut, so the server's overlap guard (I-12) correctly returned
      `feeding_overlap` (fed 14 minutes after the group).
- **Correction:** [PR #47](https://github.com/achamseddine/OrigamiFarmOS/pull/47), test-only.
  - The test sends the feeding. If the server refuses it, the test asserts the refusal is `feeding_overlap` and
    confirms it as a genuine additional feeding with a reason. The production guard is unchanged.
  - On PostgreSQL 16 it failed at 09:00 Beirut before the fix and passed after it. At 09:32 it passed together with
    the guard's own tests (`test_feeding_event_integrity.py`, 22 passed).
  - PR #47's own backend run passed: [run 46833775481](https://github.com/achamseddine/OrigamiFarmOS/actions/runs/46833775481).
  - PR #47 was merged as `3ddb555c3233c462eff71902b8a492efb0d3ad7c`. The backend run on that default-branch commit
    passed: **1,020 passed, 0 failed**, [run 46845480837](https://github.com/achamseddine/OrigamiFarmOS/actions/runs/46845480837).
  - An earlier backend run with the same test change (on this PR's first head `03f9de5`) also passed:
    run 46829308105.
  - No `mobile/` change, so no new APK or web build. The v0.8.21 assets stay those built from `52db364`.

## Not validated (needs a person, a device or the farm)
- **A physical Android tablet:**
  - install over v0.8.20;
  - sign in offline after a restart;
  - record milk offline, then sync;
  - scan QR codes;
  - check the outbox after a day offline;
  - take a photo with the camera and choose one from the gallery (Package 10, never run on a device);
  - queue a photo offline and upload it after reconnecting.
- **On the farm:**
  - real-farm acceptance;
  - the farm's nutritionist's requirements, lab analyses and real prices;
  - a real silage season;
  - real equipment meters.
- **The web app** in the browsers the farm uses, served from the farm server.

## Production backend and database: NOT deployed
- No live farm database has been migrated, and no reconciliation `--apply` has run on real data.
- Before a server takes v0.8.21:
  - back it up (`docs/runbooks/STAGING-POSTGRES.md`);
  - run `alembic upgrade head`, which adds `e3f5a7c9b1d4`, `f1b3d5a7c9e2` and `a2c4e6f8b0d1` after v0.8.20's
    migrations;
  - give it persistent photo storage: `FARMOS_MEDIA_DIR` must point at a backed-up volume. The default,
    `backend/media`, is lost with the container;
  - make sure the server has Pillow (it is in `backend/requirements.txt`).
- Rehearse on staging first.

## Known issues
- GitHub Pages deployment fails (see above).
- The APK is signed with the committed debug key. A production key would have to be introduced with an upgrade plan,
  because it changes the signing identity.
- GitHub's `ubuntu-latest` is Ubuntu 26.04, whose package sources lack `postgresql-client-16`. CI takes
  `pg_dump` / `pg_restore` from the `postgres:16` image instead.
- `verify-all.sh` runs the Mouneh PostgreSQL tests twice, once in their own step and once in the money step.
  Harmless; about 2 minutes.
- Fixed in v0.8.21: the intermittent `test_migrations[postgresql]` failure.
  - Cause: `verify-all.sh` ran PostgreSQL tests in parallel workers on one shared database.
  - Fix: the parallel step now runs without `FARMOS_TEST_POSTGRES_URL`.
  - CI was never affected.
- Open PRs #37, #41, #42 and #43 are already merged through PR #44 (their bases were package branches). They can be
  closed as superseded. PR #14 (docs) is stale.

## Remaining work
No coding package is outstanding. What remains is the device, farm and production checklist above.
