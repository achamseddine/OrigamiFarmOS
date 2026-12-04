#!/usr/bin/env bash
# One version for every release label (v0.8.31, after builds 123/52 were published as v0.8.29).
#
# VERSION at the repository root is the release being built. The APK and web workflows read it for
# their tag, name and build name, and nothing else in them names a release; this check, run by both
# workflows before publishing and by scripts/verify-all.sh, fails when the labels could disagree:
#   1. VERSION is MAJOR.MINOR.PATCH;
#   2. the newest section of product/RELEASES.md is that version;
#   3. the APK release body's first "what is new" line is that version;
#   4. no tag_name or name line of either workflow hardcodes a version;
#   5. the APK release body is short enough for GitHub to accept the workflow.
# Prints "release=<version>" and "series=<major.minor>" for $GITHUB_OUTPUT.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
fail() { echo "release labels: $*" >&2; exit 1; }

version="$(tr -d '[:space:]' < "$root/VERSION")"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "VERSION must be MAJOR.MINOR.PATCH, not '$version'"

notes="$(grep -m1 -oE '^## v[0-9]+\.[0-9]+\.[0-9]+' "$root/product/RELEASES.md" | sed 's/^## v//')"
[[ "$notes" == "$version" ]] || fail "product/RELEASES.md starts with v$notes; VERSION says $version"

apk="$root/.github/workflows/build-apk.yml"
web="$root/.github/workflows/build-web.yml"
first="$(grep -m1 -oE '^\s+- \*\*v[0-9]+\.[0-9]+\.[0-9]+:\*\*' "$apk" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')"
[[ "$first" == "$version" ]] || fail "the APK release body's first line is v$first; VERSION says $version"

# 5. the APK release body stays well under GitHub's 21,000-character limit on a string with
#    expressions (the body grew a line per release until v0.8.31's build was refused unparsed).
body_chars="$(awk '/^ +body: \|$/ {on=1; ind=match($0, /[^ ]/); next}
  on && NF && match($0, /[^ ]/) <= ind {on=0}
  on {n += length($0) + 1} END {print n + 0}' "$apk")"
(( body_chars <= 15000 )) || fail "the APK release body is $body_chars characters; keep it under 15000 (GitHub refuses 21000 with its expressions): move old releases out"

for wf in "$apk" "$web"; do
  if grep -nE '^\s+(tag_name|name):.*v[0-9]+\.[0-9]+\.[0-9]+' "$wf"; then
    fail "$(basename "$wf") names a release in a tag or name: use the version step's output"
  fi
done

echo "release=$version"
echo "series=${version%.*}"
