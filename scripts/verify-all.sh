#!/usr/bin/env bash
# Everything that must pass before a commit is pushed (CLAUDE.md, "Before
# every commit"). The tablet APK and the web app are one Flutter codebase,
# so one run checks both; the APK itself is built by CI (.github/workflows/
# build-apk.yml) because Android's SDK host is not reachable everywhere.
#
#   scripts/verify-all.sh
#
# Environment (all optional):
#   PYTHON                    backend Python with requirements.txt -c constraints.txt installed (python3)
#   FLUTTER                   flutter executable (flutter)
#   FARMOS_TEST_POSTGRES_URL  a disposable PostgreSQL database: migration parity
#                             and data backfill are then checked on PostgreSQL too
#   MAIN_REF                  the main tablet branch to check merging against
#                             (origin/claude/origami-farmos-tablet-mvp-u88i3e)
#   SKIP_WEB_BUILD=1          skip the release web build (the slowest step)
#
# Exit status is non-zero when any step fails; the summary says which.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
FLUTTER="${FLUTTER:-flutter}"
MAIN_REF="${MAIN_REF:-origin/claude/origami-farmos-tablet-mvp-u88i3e}"
LOG_DIR="$(mktemp -d "${TMPDIR:-/tmp}/farmos-verify.XXXXXX")"
declare -a RESULTS=()
FAILED=0

step() { # name, command...
  local name="$1"; shift
  local log="$LOG_DIR/$(echo "$name" | tr ' /' '__').log"
  printf '\n=== %s\n' "$name"
  local start=$SECONDS
  if "$@" >"$log" 2>&1; then
    RESULTS+=("PASS  $name ($((SECONDS - start))s)")
    tail -n 3 "$log"
  else
    RESULTS+=("FAIL  $name ($((SECONDS - start))s) — log: $log")
    FAILED=1
    tail -n 40 "$log"
  fi
}

# --- 0. Still merges cleanly with the main tablet branch -----------------
merge_check() {
  cd "$ROOT"
  if ! git rev-parse --verify --quiet "$MAIN_REF" >/dev/null; then
    echo "$MAIN_REF is not fetched; fetch it first (git fetch origin <branch>)."; return 1
  fi
  if git merge-base --is-ancestor "$MAIN_REF" HEAD; then
    echo "HEAD already contains $MAIN_REF."; return 0
  fi
  # A merge of the main branch under way (the usual step before pushing):
  # it passes once every conflict is resolved in the work tree.
  if [[ "$(git rev-parse -q --verify MERGE_HEAD)" == "$(git rev-parse "$MAIN_REF")" ]]; then
    if [[ -z "$(git diff --name-only --diff-filter=U)" ]] && ! git grep -nE '^(<<<<<<<|>>>>>>>) ' -- . >/dev/null; then
      echo "Merge of $MAIN_REF in progress; every conflict is resolved (commit the merge)."; return 0
    fi
    echo "Merge of $MAIN_REF in progress with unresolved conflicts:"; git diff --name-only --diff-filter=U; return 1
  fi
  # A trial merge in memory only: nothing in the work tree changes.
  if git merge-tree --write-tree --name-only HEAD "$MAIN_REF" >"$LOG_DIR/merge-tree.txt"; then
    echo "Merges cleanly with $MAIN_REF (not yet merged: merge it before pushing)."; return 0
  fi
  echo "CONFLICTS with $MAIN_REF:"; sed -n '2,200p' "$LOG_DIR/merge-tree.txt"; return 1
}
step "merge check against main branch" merge_check
# One version for the APK and web labels (VERSION, product/RELEASES.md, the workflows).
step "release labels from VERSION" bash "$ROOT/scripts/check-release-labels.sh"
# The backend packages CI installs (requirements.txt -c constraints.txt), so a pass here means a pass there.
step "backend packages match constraints.txt" "$PYTHON" "$ROOT/scripts/check-python-deps.py"

# --- 1. Backend ------------------------------------------------------------
backend_tests() {
  cd "$ROOT/backend"
  local parallel=()
  "$PYTHON" -c "import xdist" 2>/dev/null && parallel=(-n 4)
  # Parallel workers on SQLite only: the PostgreSQL tests share one database and
  # drop its schema, so they run serially in the steps below. Left in the
  # environment here, they raced each other (test_migrations[postgresql]:
  # NoSuchTableError while inspecting a schema another worker had dropped).
  "$PYTHON" -c "import app.main" && env -u FARMOS_TEST_POSTGRES_URL "$PYTHON" -m pytest -q tests -p no:cacheprovider "${parallel[@]}"
}
step "backend tests (SQLite, incl. OpenAPI + schema artifacts)" backend_tests

if [[ -n "${FARMOS_TEST_POSTGRES_URL:-}" ]]; then
  # One database for all: serial, not in parallel workers. The feed-stock
  # tests (v0.8.4) prove the migration and two simultaneous last-stock
  # feedings on a real PostgreSQL, each in a schema of its own.
  step "backend migrations on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_migrations.py tests/test_livestock_backfill.py tests/test_feed_stock_migration.py tests/test_feed_stock_concurrency_pg.py tests/test_feeding_plan_policy_pg.py tests/test_feeding_event_integrity_pg.py tests/test_staging_chain_pg.py"
else
  RESULTS+=("SKIP  backend migrations on PostgreSQL (set FARMOS_TEST_POSTGRES_URL)")
fi
if [[ -n "${FARMOS_TEST_POSTGRES_URL:-}" ]]; then
  # Packages 11–13: requirements, assessments, least-cost drafts, feed actions and outcomes, and their races.
  step "nutrition, least-cost and feed actions on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_nutrition_assessment_pg.py tests/test_least_cost_formulation_pg.py tests/test_feed_actions_pg.py"
  # Package 3: each cow's milk value, costs and margin, reconciled with the records.
  step "cow profitability on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_animal_profitability_pg.py"
fi
if [[ -n "${FARMOS_TEST_POSTGRES_URL:-}" ]]; then
  # v0.8.8 (I-8): Mouneh sales in the books, paid / owed / part paid,
  # cancellations and the reconciliation of past sales, on PostgreSQL.
  step "Mouneh sales in the books on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_mouneh_revenue_pg.py"
  # v0.8.8 (I-8) Mouneh sales and v0.8.9 (I-9, I-14) purchases in the books —
  # paid, owed, in parts, reversals, reconciliation, a payment race — on PostgreSQL.
  step "money in the books on PostgreSQL (Mouneh sales, purchases)" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_mouneh_revenue_pg.py tests/test_purchase_payables_pg.py tests/test_procurement_orders_pg.py"
  # v0.8.14 (Package 7): a crop cycle from planting to its margin, and two
  # people taking the last fertiliser or selling the last produce at once.
  # v0.8.15 (Package 8): the corn silage chain, and two ensilings of the last forage.
  # v0.8.16 (Package 9): equipment maintenance, and two work orders taking the last filter.
  # v0.8.17 (Package 10): animal photos, checked and stored by the server.
  step "crop cycles, silage, equipment and photos on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_crop_cycles_pg.py tests/test_silage_chain_pg.py tests/test_equipment_maintenance_pg.py tests/test_animal_photos_pg.py"
fi

if [[ -n "${FARMOS_TEST_POSTGRES_URL:-}" ]]; then
  # v0.8.11 (I-11, I-16): milk a tablet entered offline, cleared by the
  # server from the treatment history; the farm's clock for the tablet.
  step "offline milk cleared by the server on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_offline_milk_clearance_pg.py"
  # v0.8.30 (Intelligence A1): every insight, context panel and Ask question is
  # gathered in a READ ONLY transaction; PostgreSQL itself refuses a write there.
  step "Intelligence read-only boundary and suggestions on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_intelligence_readonly_pg.py tests/test_intelligence_suggestions_pg.py"
  # Final integration acceptance: one farm through every package, on PostgreSQL.
  step "integration journey on PostgreSQL" bash -c \
    "cd '$ROOT/backend' && '$PYTHON' -m pytest -q -p no:cacheprovider tests/test_integration_journey_pg.py"
fi
# --- 2. The app: tablet and web from one codebase --------------------------
cd "$ROOT/mobile/flutter_app"
step "app dependencies" "$FLUTTER" pub get
step "app analyzer (errors fail; warnings as in CI)" "$FLUTTER" analyze --no-fatal-infos --no-fatal-warnings
step "app tests (tablet + web code, layout sweep EN/AR)" "$FLUTTER" test
if [[ "${SKIP_WEB_BUILD:-}" != "1" ]]; then
  step "web release build" "$FLUTTER" build web --release --base-href / --no-web-resources-cdn
else
  RESULTS+=("SKIP  web release build (SKIP_WEB_BUILD=1)")
fi

printf '\n=== Summary\n'
printf '%s\n' "${RESULTS[@]}"
printf 'Logs: %s\n' "$LOG_DIR"
[[ $FAILED -eq 0 ]] && echo "All checks passed." || echo "Some checks FAILED — do not commit."
exit $FAILED
