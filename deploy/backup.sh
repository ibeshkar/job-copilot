#!/usr/bin/env sh
# What: makes one consistent backup archive of everything Job-Copilot stores.
# Why: the data volume holds several SQLite databases and the knowledge base; they belong
#      together, so the API is stopped for the few seconds the copy takes.
# Run: deploy/backup.sh [target-directory]          (default: ./backups)
#      COMPOSE="docker compose -f compose.yaml -f compose.offline.yaml" deploy/backup.sh
set -eu

COMPOSE="${COMPOSE:-docker compose}"
TARGET="${1:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="jobcopilot-data-$STAMP.tar.gz"

mkdir -p "$TARGET"
TARGET_ABS="$(cd "$TARGET" && pwd)"

echo "Stopping the API (the web app shows an error for a moment)…"
$COMPOSE stop api >/dev/null

restart() { $COMPOSE start api >/dev/null && echo "API started again."; }
trap restart EXIT

# A throwaway container of the same image reads the volume as the app's own unprivileged user
# and streams the archive to this host: no bind mount and no root needed.
$COMPOSE run --rm --no-deps -T --entrypoint tar api -czf - -C /data . > "$TARGET_ABS/$NAME.part"
tar -tzf "$TARGET_ABS/$NAME.part" >/dev/null   # a truncated archive must not look like a backup
mv "$TARGET_ABS/$NAME.part" "$TARGET_ABS/$NAME"
chmod 600 "$TARGET_ABS/$NAME"

echo "Backup written: $TARGET_ABS/$NAME"
echo "It contains CVs, drafts and (encrypted) mailbox tokens: store it like a secret."
