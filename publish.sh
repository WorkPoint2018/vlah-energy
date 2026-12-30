#!/bin/sh
# Push this folder to the public GitHub repo as single commits (no local history, no-reply author).
#   ./publish.sh            code -> main, page -> gh-pages (keeps the data already online)
#   ./publish.sh --seed     also overwrite the online data with site/data (first publish only)
#   WITH_WORKFLOW=1 ...     include .github/workflows (needs a token with the "workflow" scope)
set -eu
REPO="${REPO:-WorkPoint2018/vlah-energy}"
URL="https://github.com/$REPO.git"
WHO="-c user.name=WorkPoint2018 -c user.email=60185786+WorkPoint2018@users.noreply.github.com"
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

mkdir "$TMP/main" && cd "$TMP/main" && git init -q -b main
cp -R "$HERE/collector.py" "$HERE/tariff_check.py" "$HERE/README.md" "$HERE/publish.sh" "$HERE/site" .
[ "${WITH_WORKFLOW:-0}" = 1 ] && cp -R "$HERE/.github" .
git add -A && git $WHO commit -q -m "Energy page" && git push -q -f "$URL" main

mkdir "$TMP/pages" && cd "$TMP/pages" && git init -q -b gh-pages
if [ "${1:-}" != "--seed" ] && git fetch -q --depth=1 "$URL" gh-pages 2>/dev/null; then
  git checkout -q FETCH_HEAD -- . 2>/dev/null || true      # keep the data that is online
else
  mkdir -p data && cp -R "$HERE/site/data/." data/
fi
cp "$HERE/site/index.html" index.html && touch .nojekyll
git add -A && git $WHO commit -q -m "Energy page" && git push -q -f "$URL" gh-pages
echo "published to $REPO"
