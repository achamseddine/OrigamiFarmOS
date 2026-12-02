# Next-session handoff (2026-11-28)

## Released
Integrated release **v0.8.20**: PRs #34–#43 merged through `claude/release-integration` into
`claude/origami-farmos-tablet-mvp-u88i3e`, which has Packages 1–7 and 11–13. The APK and web zip are built by
`build-apk.yml` / `build-web.yml` on push to that branch (see the GitHub pre-releases `tablet-v0.8.20-build-*` and
`web-v0.8.20-build-*`). The migration merge revision is `e5a7c9b1d3f6`.

## v0.8.21 release candidate: Packages 8–10 (recovered 2026-12-01)
The local worktrees survived; their work was committed as it stood and pushed, not reconstructed:
`claude/p8-corn-silage` (`8f2a01f`, on P7), `claude/p9-equipment-maintenance` (`85c859b`, on P8),
`claude/p10-animal-photos` (`728cd94`, on P9), and the Group F journey on `claude/f-integration-acceptance` (`3252f55`).
The local "snapshot … (not for push)" commits were left out. `claude/release-v0.8.21` merges P10's branch into
v0.8.20; Package 8's migration `e3f5a7c9b1d4` now revises `e5a7c9b1d3f6`, so the one head is `a2c4e6f8b0d1`. The
Group F journey (`tests/test_integration_journey_pg.py`) and `docs/FINAL-ACCEPTANCE.md` are in it, with a verify step.
Not tested: the camera and gallery on a physical Android tablet (Package 10).

## Known issues
- Fixed in v0.8.21: `test_migrations[postgresql]` failed once with `NoSuchTableError` because `verify-all.sh` ran
  the whole suite in 4 parallel workers with `FARMOS_TEST_POSTGRES_URL` still set, so PostgreSQL tests sharing one
  database dropped its schema under each other. The parallel step now runs without that variable; every PostgreSQL
  test file has its own serial step (checked). CI was never affected (it runs serially).
- GitHub's `ubuntu-latest` is Ubuntu 26.04: `postgresql-client-16` is not in its sources; CI takes `pg_dump` /
  `pg_restore` from the `postgres:16` image (PR #38).
- `scripts/verify-all.sh` runs the Mouneh PostgreSQL tests twice (its own step and the money step): harmless, ~2 min.

## Not done (needs a person or outside access)
- A physical Android tablet: install the APK, offline sign-in after restart, offline milk, QR, outbox after a day offline.
- Real farm acceptance, the farm's nutritionist's requirements, lab analyses, real prices.
- Any production deployment or reconciliation `--apply` on real data.
