# Next-session handoff (2026-11-28)

## Released
Integrated release **v0.8.20**: PRs #34–#43 merged through `claude/release-integration` into
`claude/origami-farmos-tablet-mvp-u88i3e`, which has Packages 1–7 and 11–13. The APK and web zip are built by
`build-apk.yml` / `build-web.yml` on push to that branch (see the GitHub pre-releases `tablet-v0.8.20-build-*` and
`web-v0.8.20-build-*`). The migration merge revision is `e5a7c9b1d3f6`.

Final state, checked 2026-12-01:
- Release commit: `d6422513db131021f8b909f81210ee9ebc6ff14d` (merge of PR #44, merged by the repository owner).
- APK: https://github.com/achamseddine/OrigamiFarmOS/releases/download/tablet-v0.8.20-build-105/app-release.apk
- Web zip: https://github.com/achamseddine/OrigamiFarmOS/releases/download/web-v0.8.20-build-34/origami-farmos-web.zip
- Actions on that commit, all green: Backend tests (run 46125221204), Build tablet APK (46125221153),
  Build web app (46125221126). PR #44's head `dc149cf`: backend `test` and app `analyze-and-test` green.
- Two integration fixes in `dc149cf`: `python -m app.seed` now creates every table from `app.domain.registry`
  (it missed the Package 7 and 11–13 tables), and the offline-milk clearance tests count only the held records
  tablet A's write adds (the demo cow's own recent milking is correctly held as well). No milk-safety rule changed.
- Both builds are pre-releases. Not production-ready; not deployed to any farm database.

## Repository state (checked 2026-12-01)
- `claude/origami-farmos-tablet-mvp-u88i3e` (default branch, Ali's) is still at `d642251`: no commits since the
  v0.8.20 merge. Ali's own last code commits are from 2026-11-15 (morning screen: never blank, Retry, reload on
  reconnect; ApiException/ConnectionMonitor imports) and 2026-11-14 (merge of Rami's review, a restored brace).
  Ali merged PR #44 on 2026-11-28; every other PR is opened by Rami's account.
- PRs #34, #35, #36, #38, #39, #40 and #44 are closed as merged. PRs #37, #41, #42 and #43 are still **open** only
  because their bases are the stacked package branches (p1, p2, p11, p12); their commits are all in the default
  branch already. They can be closed as superseded by #44 (owner's call).
- PR #14 (docs: animal/feed flow audit, 2026-11-13, based on `feat/qr-animal-quick-entry`) is still open and stale.
- Other non-Claude branches (Rami's, 2026-11-10 to 11-24): `import/origami-farmos-v0.8`, `fix/login-*`,
  `fix/azure-app-url-vs-db-secret`, `docs/animal-feed-flow-audit-20261113`, `feat/qr-animal-quick-entry`,
  `origami-farmos-baseline-*`. Nothing new there since the release.

## Not released: work that exists, unmerged
| Package | Branch | State |
|---|---|---|
| 8 Corn silage | `claude/p8-corn-silage` (local worktree only, **not pushed**) | verify-all passed on the retry (the first run hit one flaky `test_migrations[postgresql]` race). Uncommitted: a P7 snapshot commit is its base. Re-stack on `cefc7ed` (P7), commit, push, PR. Migration `e3f5a7c9b1d4` must then revise `e5a7c9b1d3f6`'s chain (re-point onto the current head). |
| 9 Equipment maintenance | `claude/p9-equipment-maintenance` (local only) | Code, app and tests complete; full verify not finished (interrupted). Migration `f1b3d5a7c9e2`. |
| 10 Animal photos | `claude/p10-animal-photos` (local only) | Code, app and tests complete; full verify not run. Adds `Pillow` and `image_picker`. Physical camera test NOT RUN. |
| Group F integration journey | `claude/f-integration-acceptance` (local only) | `backend/tests/test_integration_journey_pg.py` and `docs/FINAL-ACCEPTANCE.md` include P8–P10; port the journey without steps 6–7 if those stay out. |

The local worktrees live in this container only (`/home/user/OrigamiFarmOS-p8`, `-p9`, `-p10`, `-f`); they are lost when the
container is reclaimed. To keep P8–P10, the next session should push them first (branches above), even as drafts.

## Known issues
- `tests/test_migrations.py::...[postgresql]` failed once under the parallel suite (`NoSuchTableError` while
  inspecting); it passed 3/3 alone and in the dedicated PostgreSQL step. Likely another test sharing the PostgreSQL
  test database's `public` schema. Investigate before relying on CI as a merge gate.
- GitHub's `ubuntu-latest` is Ubuntu 26.04: `postgresql-client-16` is not in its sources; CI takes `pg_dump` /
  `pg_restore` from the `postgres:16` image (PR #38).
- `scripts/verify-all.sh` runs the Mouneh PostgreSQL tests twice (its own step and the money step): harmless, ~2 min.

## Not done (needs a person or outside access)
- A physical Android tablet: install the APK, offline sign-in after restart, offline milk, QR, outbox after a day offline.
- Real farm acceptance, the farm's nutritionist's requirements, lab analyses, real prices.
- Any production deployment or reconciliation `--apply` on real data.
