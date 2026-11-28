#!/usr/bin/env sh
# Block personal strings listed in the gitignored .identifying-denylist
# (one case-insensitive extended regex per line, '#' comments allowed).
#
#   scan-denylist.sh            scan lines added in the staged diff
#   scan-denylist.sh FILE...    scan the given files (e.g. a commit message)
#   scan-denylist.sh --history  scan every commit's diff and message
#
# Without a denylist file this is a no-op, so CI and other clones pass.
set -eu

root=$(git rev-parse --show-toplevel)
denylist="$root/.identifying-denylist"
[ -s "$denylist" ] || exit 0

patterns=$(mktemp)
trap 'rm -f "$patterns"' EXIT
grep -vE '^[[:space:]]*(#|$)' "$denylist" >"$patterns" || exit 0

if [ "${1:-}" = "--history" ]; then
  content() { git log --all -p --format='%H%n%B'; }
elif [ "$#" -gt 0 ]; then
  content() { cat "$@"; }
else
  content() { git diff --cached -U0 --no-color | grep -E '^\+' | grep -vE '^\+\+\+ '; }
fi

if matches=$(content "$@" | grep -inEf "$patterns"); then
  echo "Denylisted identifying information found (from .identifying-denylist):" >&2
  echo "$matches" | cut -c1-200 >&2
  exit 1
fi
