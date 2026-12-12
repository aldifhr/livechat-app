#!/bin/sh
# Back up all StreamKit state from PostgreSQL (rooms, events, sessions, logs).
#
# State lives in the database the Rust backend owns, so the backup is a
# pg_dump of that database rather than the Convex export this script used to
# run: the Convex store is retired, and exporting it backed up nothing that
# the running service reads.
#
# Kept dated + a latest symlink + age pruning, as before. Run as root from
# streamkit-rooms-backup.service; the connection string comes from the same
# environment file the backend reads.
set -eu

BACKUP_DIR="${STREAMKIT_BACKUP_DIR:-/var/backups/streamkit}"
KEEP_DAYS=14
ENV_FILE="${STREAMKIT_ENV_FILE:-/etc/streamkit/backend.env}"

mkdir -p "$BACKUP_DIR"
stamp=$(date +%Y%m%d-%H%M%S)

set -a
. "$ENV_FILE"
set +a

if [ -z "${STREAMKIT_DB_URL:-}" ]; then
  echo "STREAMKIT_DB_URL is not set in $ENV_FILE" >&2
  exit 1
fi

# The dump contains every chat message and user id; keep it owner-only.
umask 077

pg_dump --dbname="$STREAMKIT_DB_URL" --format=custom --file="$BACKUP_DIR/streamkit-$stamp.dump"
ln -sfn "streamkit-$stamp.dump" "$BACKUP_DIR/streamkit-latest.dump"
find "$BACKUP_DIR" -name 'streamkit-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "backed up to $BACKUP_DIR/streamkit-$stamp.dump"
