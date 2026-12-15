#!/bin/sh
# What: takes the redesign's screenshots: starts the offline stack on a fresh data folder,
#       loads the mockup fixture, runs web/e2e/design-baseline.spec.ts, and stops everything.
# Why: every redesign phase compares its pages with the state before it (docs/design/). One
#      command makes that comparison repeatable: same data, same sizes, both colour schemes.
#      Nothing leaves the machine (offline mode) and the owner's data folder is never used.
# Run: from the repository root, after `uv sync` and `cd web && npm ci`:
#        sh scripts/design_baseline.sh                      # → docs/design/baseline/
#        DESIGN_SHOTS_DIR=../docs/design/screenshots/p1 \
#        DESIGN_SIZES=1585x992,1280x800,768x1024,390x844 sh scripts/design_baseline.sh
#      DESIGN_SKIP_BUILD=1 reuses the existing production build of web/.
#      DESIGN_LOGOS=1 shows company logos with local stand-in pictures (see the spec's header).
#      Ports: DESIGN_API_PORT (8020), DESIGN_WEB_PORT (3020), DESIGN_DEV_PORT (3021).
#      DESIGN_NOW=2026-12-15T09:00:00Z sets the frozen clock the fixture is seeded on and the
#      browser runs on (default: 09:00 UTC today), so the pages don't depend on the hour.
# Used by: docs/design/PROGRESS.md, docs/OFFLINE.md ("Mockup fixture").
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
API_PORT=${DESIGN_API_PORT:-8020}
WEB_PORT=${DESIGN_WEB_PORT:-3020}
DEV_PORT=${DESIGN_DEV_PORT:-3021}
EMAIL=${DESIGN_EMAIL:-mockup@example.com}
PASSWORD=${DESIGN_PASSWORD:-correct horse battery staple}
NOW=${DESIGN_NOW:-$(date -u +%Y-%m-%dT09:00:00Z)}

RUNTIME_DIR=$(mktemp -d)
# A placeholder key: with DESIGN_LOGOS=1 the spec answers every logo request itself.
if [ -n "${DESIGN_LOGOS:-}" ]; then export NEXT_PUBLIC_LOGO_DEV_KEY=pk_design_stand_in; fi
export RUNTIME_DIR JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false STARTUP_KEY_CHECK=false \
    COOKIE_SECURE=false ALLOW_REGISTRATION=true NEXT_TELEMETRY_DISABLED=1
PIDS=""
# `next dev` writes web/AGENTS.md when it is missing; remove it again if this run created it.
AGENTS_FILE="$ROOT/web/AGENTS.md"
if [ -e "$AGENTS_FILE" ]; then AGENTS_EXISTED=1; else AGENTS_EXISTED=""; fi
cleanup() {
    for pid in $PIDS; do kill "$pid" 2>/dev/null || true; done
    rm -rf "$RUNTIME_DIR"
    if [ -z "$AGENTS_EXISTED" ]; then rm -f "$AGENTS_FILE"; fi
}
trap cleanup EXIT INT TERM

wait_for() { # wait_for <url> <name>
    tries=0
    until curl -sf -o /dev/null "$1"; do
        tries=$((tries + 1))
        if [ "$tries" -gt 240 ]; then echo "$2 did not start ($1)" >&2; exit 1; fi
        sleep 0.5
    done
}

cd "$ROOT"
echo "1. Mockup fixture in $RUNTIME_DIR, on the frozen clock ($NOW)"
printf '%s\n' "$PASSWORD" | uv run python -m app.offline.seed_mockup --email "$EMAIL" \
    --password-stdin --now "$NOW" 2>/dev/null

echo "2. API on :$API_PORT, web on :$WEB_PORT, dev server (gallery only) on :$DEV_PORT"
uv run uvicorn app.api.main:app --host 127.0.0.1 --port "$API_PORT" --log-level warning \
    >"$RUNTIME_DIR/api.out" 2>&1 &
PIDS="$PIDS $!"
cd "$ROOT/web"
if [ -z "${DESIGN_SKIP_BUILD:-}" ]; then npm run build >/dev/null; fi
API_ORIGIN="http://127.0.0.1:$API_PORT" npx next start -p "$WEB_PORT" -H 127.0.0.1 \
    >"$RUNTIME_DIR/web.out" 2>&1 &
PIDS="$PIDS $!"
API_ORIGIN="http://127.0.0.1:$API_PORT" npx next dev -p "$DEV_PORT" -H 127.0.0.1 \
    >"$RUNTIME_DIR/dev.out" 2>&1 &
PIDS="$PIDS $!"
wait_for "http://127.0.0.1:$API_PORT/api/ready" "API"
wait_for "http://127.0.0.1:$WEB_PORT/login" "web server"
wait_for "http://127.0.0.1:$DEV_PORT/login" "dev server"

echo "3. Screenshots"
DESIGN_BASELINE=1 DESIGN_EMAIL="$EMAIL" DESIGN_PASSWORD="$PASSWORD" DESIGN_NOW="$NOW" \
    DESIGN_DEV_URL="http://127.0.0.1:$DEV_PORT" E2E_BASE_URL="http://127.0.0.1:$WEB_PORT" \
    npx playwright test e2e/design-baseline.spec.ts --reporter=list
echo "Saved to ${DESIGN_SHOTS_DIR:-docs/design/baseline} (problems seen: _problems.txt)"
