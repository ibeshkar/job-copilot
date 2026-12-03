#!/usr/bin/env sh
# What: replaces the data volume with the contents of a backup archive.
# Why: recovery after a failed upgrade or a lost host (docs/DEPLOYMENT.md, "Restore").
# Run: deploy/restore.sh backups/jobcopilot-data-<stamp>.tar.gz
#      It asks before deleting the current data. RESTORE_YES=1 skips the question.
set -eu

COMPOSE="${COMPOSE:-docker compose}"
ARCHIVE="${1:?usage: deploy/restore.sh <backup.tar.gz>}"
[ -f "$ARCHIVE" ] || { echo "No such file: $ARCHIVE" >&2; exit 1; }
ARCHIVE_NAME="$(basename "$ARCHIVE")"

# Refuse an archive with absolute paths or ".." before anything is deleted.
if tar -tzf "$ARCHIVE" | grep -Eq '(^/|(^|/)\.\.(/|$))'; then
  echo "This archive has unsafe paths; not restoring it." >&2
  exit 1
fi

if [ "${RESTORE_YES:-}" != "1" ]; then
  printf "This DELETES the current data and restores %s. Type 'restore' to continue: " "$ARCHIVE_NAME"
  read -r answer
  [ "$answer" = "restore" ] || { echo "Nothing changed."; exit 1; }
fi

echo "Stopping the API…"
$COMPOSE stop api >/dev/null

# The archive is streamed into a throwaway container that runs as the app's own user, which
# owns everything in the volume.
$COMPOSE run --rm --no-deps -T --entrypoint sh api -c '
    set -eu
    find /data -mindepth 1 -delete
    tar -xzf - -C /data
  ' < "$ARCHIVE"

$COMPOSE start api >/dev/null
echo "Restored. The API migrates the database on start if the backup is from an older version."
