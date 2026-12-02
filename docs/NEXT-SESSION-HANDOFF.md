# Next-session handoff (2026-12-02)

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
- **GitHub Pages is not live.** The `pages` job of `build-web.yml` failed for `52db364`, as it has on earlier
  v0.8.20 builds. Pages has probably not been set to "GitHub Actions" in Settings → Pages; this was not confirmed.
  Use the web zip, or the farm server's `/app/`.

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
  - Backend tests: run 46818984793 **failed**: 1019 passed, 1 failed.
    - The failure was a time-of-day bug in the journey test (`test_integration_journey_pg.py`), not a regression.
    - It fed Bella "now". When that is within an hour of the demo farm's 08:00 Dairy Herd round (the run was near
      08:00 Beirut), the server's group/individual overlap guard (I-12) correctly asks for confirmation.
    - The test now accepts that refusal, asserts it is `feeding_overlap`, and confirms the feeding as additional with
      a reason, as a worker would. The guard is unchanged.
    - Reproduced and then passing locally at 09:00 Beirut. The fix touches only the test, so the published APK and
      web zip are unaffected.
    - It was merged through the handoff PR, whose backend CI must pass first.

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
