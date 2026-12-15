#!/bin/sh
# What: the visual regression tests (web/e2e/visual.spec.ts), run entirely in Docker: a fresh
#       offline Compose stack with the mockup fixture, and the Playwright image as the browser.
# Why: screenshots are only comparable when the fonts, their rendering and the data are the
#      same. The page fonts are self-hosted, but anti-aliasing and fallback glyphs differ
#      between macOS and Linux, so the baselines are made and checked in the official
#      Playwright image (Linux) of the version in web/package-lock.json. Nothing leaves the
#      machine during the run: the stack is offline and the test container sits on the
#      stack's internal network, which has no route out.
# Run: from the repository root, with Docker running and `cd web && npm ci` done once:
#        sh scripts/visual_baselines.sh                       # compare with the baselines
#        sh scripts/visual_baselines.sh --update-snapshots    # accept the new look, then
#                                                              # review and commit the PNGs
#        VISUAL_ROUTES=board,overview sh scripts/visual_baselines.sh   # only some pages
#      Other arguments go to `playwright test` (e.g. -g "board--390"). The report of a failed
#      run, with expected/actual/diff images, is in web/test-results/visual/.
#      VISUAL_KEEP=1 leaves the stack running afterwards (docker compose -p jobcopilot-visual).
#      VISUAL_NOW=2026-12-15T09:00:00Z sets the frozen clock (default: 09:00 UTC today).
# Clock: the fixture is seeded on a frozen clock, 09:00 UTC on the day of the run, and the
#        browser's clock is pinned 15 minutes later (web/e2e/visual.spec.ts), so the data and
#        the pages don't depend on the hour of the run (an Inbox seeded at 07:00 used to list
#        its mail in another order than one seeded at 23:30).
# Used by: docs/design/PROGRESS.md (P8), web/DESIGN.md ("Visual regression tests").
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROJECT=jobcopilot-visual
EMAIL=${VISUAL_EMAIL:-mockup@example.com}
PASSWORD=${VISUAL_PASSWORD:-correct horse battery staple}
NODE_VOLUME=jobcopilot-visual-node-modules
VERSION=$(node -p "require('$ROOT/web/package-lock.json').packages['node_modules/@playwright/test'].version")
IMAGE=mcr.microsoft.com/playwright:v$VERSION-noble
# The stack publishes no port the run needs; these only avoid clashing with another stack.
export HTTP_PORT=${VISUAL_HTTP_PORT:-18080} HTTPS_PORT=${VISUAL_HTTPS_PORT:-18443}
NOW=${VISUAL_NOW:-$(date -u +%Y-%m-%dT09:00:00Z)}

compose() {
    docker compose -p "$PROJECT" -f "$ROOT/compose.yaml" -f "$ROOT/compose.offline.yaml" "$@"
}
cleanup() {
    if [ -z "${VISUAL_KEEP:-}" ]; then compose down -v --remove-orphans >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT INT TERM

echo "1. A fresh offline stack ($PROJECT), images built from this checkout"
compose down -v --remove-orphans >/dev/null 2>&1 || true
compose up -d --build --wait >/dev/null

echo "2. The mockup fixture, on the frozen clock ($NOW)"
printf '%s\n' "$PASSWORD" | compose exec -T api python -m app.offline.seed_mockup \
    --email "$EMAIL" --password-stdin --now "$NOW" >/dev/null

echo "3. Linux node_modules for the test runner ($IMAGE, volume $NODE_VOLUME)"
docker run --rm -v "$ROOT/web:/src:ro" -v "$NODE_VOLUME:/work/node_modules" -w /work "$IMAGE" \
    sh -c 'cp /src/package.json /src/package-lock.json . && npm ci --no-audit --no-fund --loglevel=error'

echo "4. Screenshots (the browser opens https://localhost, forwarded to the stack's proxy)"
mkdir -p "$ROOT/web/e2e/visual-baselines" "$ROOT/web/test-results/visual"
# Inside the container: copy the web app (without the host's macOS node_modules and build),
# forward localhost:443 to Caddy so the session cookie (Secure) works as in production, start
# `next dev` for /dev/components (404 in production builds), then run the spec.
docker run --rm --init --ipc=host --network "${PROJECT}_internal" \
    -v "$ROOT/web:/src:ro" \
    -v "$NODE_VOLUME:/work/node_modules" \
    -v "$ROOT/web/e2e/visual-baselines:/work/e2e/visual-baselines" \
    -v "$ROOT/web/test-results/visual:/work/test-results" \
    -e VISUAL=1 -e VISUAL_EMAIL="$EMAIL" -e VISUAL_PASSWORD="$PASSWORD" \
    -e VISUAL_ROUTES="${VISUAL_ROUTES:-}" -e VISUAL_DEV_URL=http://127.0.0.1:3021 \
    -e VISUAL_NOW="$NOW" \
    -e E2E_BASE_URL=https://localhost -e E2E_IGNORE_HTTPS_ERRORS=1 \
    -e NEXT_TELEMETRY_DISABLED=1 -e CI=1 \
    -w /work "$IMAGE" sh -c '
        set -e
        tar -C /src --exclude=./node_modules --exclude=./.next --exclude=./test-results \
            --exclude=./e2e/visual-baselines -cf - . | tar -C /work -xf -
        node -e "
          const net = require(\"net\");
          net.createServer((c) => { const s = net.connect(443, \"proxy\");
            c.pipe(s); s.pipe(c); c.on(\"error\", () => s.destroy()); s.on(\"error\", () => c.destroy());
          }).listen(443, \"127.0.0.1\");" &
        API_ORIGIN=http://api:8000 npx next dev -p 3021 -H 127.0.0.1 >/tmp/dev.log 2>&1 &
        npx playwright test e2e/visual.spec.ts --reporter=list "$@"
    ' visual "$@"
echo "Baselines: web/e2e/visual-baselines/ (report of a failed run: web/test-results/visual/)"
