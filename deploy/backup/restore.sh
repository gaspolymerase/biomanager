#!/usr/bin/env bash
# Put a backup back. Stop the app first (docker compose stop app).
#
#   restore.sh /backups/db/biomanager-X.dump.age [/backups/files/biomanager-files-X.tar.gz.age]
#
# A backup locked with the lab's key (.age) is opened with the key in
# /labkey, or with the lab's recovery key given as BIOMANAGER_RECOVERY_KEY
# (a new server, before the lab is back: labkey.sh).
#
# The uploads a files archive lists as stored (backup.sh, labkey.sh) come
# from the uploads folder beside its files folder (/backups/uploads for
# /backups/files/…), or from UPLOADS_STORE.
#
# Nothing is deleted: the current database is renamed biomanager_before_<time>
# and the current files are moved into /appdata/.before-restore-<time>/, so a
# wrong restore can itself be undone.
set -euo pipefail
: "${APPDATA_DIR:=/appdata}" "${PGDATABASE:=biomanager}" "${UPLOADS_SUBDIR:=uploads}"
# shellcheck source=labkey.sh
. "$(dirname "$0")/labkey.sh"
dump=${1:?usage: restore.sh DUMP [FILES_TARBALL]}
files=${2:-}
stamp=$(date -u +%Y%m%d%H%M%S)
opened=$(mktemp -d)
trap 'rm -rf -- "$opened"' EXIT
[ -f "$dump" ] || { echo "no such dump: $dump — nothing was changed"; exit 1; }
dump=$(labkey_open "$dump" "$opened/db.dump") || { echo "nothing was changed"; exit 1; }
if [ -n "$files" ]; then
  [ -f "$files" ] || { echo "no such files archive: $files — nothing was changed"; exit 1; }
  : "${UPLOADS_STORE:=$(cd "$(dirname "$files")/.." && pwd)/uploads}"
  files=$(labkey_open "$files" "$opened/files.tar.gz") || { echo "nothing was changed"; exit 1; }
fi
# Both backups are checked before anything changes: a mistyped files path
# found only after the database was replaced left the app with no files
# (and a new signing key).
[ -f "$dump" ] || { echo "no such dump: $dump — nothing was changed"; exit 1; }
pg_restore --list "$dump" > /dev/null || { echo "$dump is not a readable backup — nothing was changed"; exit 1; }
if [ -n "$files" ]; then
  [ -f "$files" ] || { echo "no such files archive: $files — nothing was changed"; exit 1; }
  tar -tzf "$files" > "$opened/members" || { echo "$files is not a readable archive — nothing was changed"; exit 1; }
  # Every upload it lists must be in the store before anything changes.
  : > "$opened/uploads"
  if grep -qx './.uploads-in-store' "$opened/members"; then
    tar -xzOf "$files" ./.uploads-in-store > "$opened/uploads"
    missing=0
    while IFS=$'\t' read -r name _rel; do
      [ -n "$(labkey_stored "$UPLOADS_STORE" "$name")" ] || missing=$(( missing + 1 ))
    done < "$opened/uploads"
    if [ "$missing" -gt 0 ]; then
      echo "$missing of the $(wc -l < "$opened/uploads") uploads this backup lists are not in $UPLOADS_STORE — nothing was changed."
      echo "Copy the backups' uploads folder there too (or give its place as -e UPLOADS_STORE=…)."
      exit 1
    fi
  fi
fi

others=$(psql -XAtd postgres -c "SELECT count(*) FROM pg_stat_activity WHERE datname = '$PGDATABASE' AND pid <> pg_backend_pid()")
if [ "$others" != "0" ]; then
  echo "$others connection(s) to $PGDATABASE are open. Stop the app first: docker compose stop app"
  exit 1
fi

kept="${PGDATABASE}_before_${stamp}"
psql -XAtd postgres -c "ALTER DATABASE \"$PGDATABASE\" RENAME TO \"$kept\""
createdb "$PGDATABASE"
if ! pg_restore --no-owner --exit-on-error --dbname="$PGDATABASE" "$dump"; then
  echo "Restore failed; putting the previous database back."
  dropdb "$PGDATABASE"
  psql -XAtd postgres -c "ALTER DATABASE \"$kept\" RENAME TO \"$PGDATABASE\""
  exit 1
fi
echo "database restored from $(basename "$dump"); the previous one is kept as $kept"

# The stored uploads the archive lists, put back where they were, owned as
# the uploads folder is (the app's user).
unstore_uploads() {
  local up="$APPDATA_DIR/$UPLOADS_SUBDIR" name rel
  rm -f -- "$APPDATA_DIR/.uploads-in-store"
  [ -s "$opened/uploads" ] || return 0
  mkdir -p "$up"
  while IFS=$'\t' read -r name rel; do
    mkdir -p "$(dirname "$up/$rel")"
    labkey_unstore "$(labkey_stored "$UPLOADS_STORE" "$name")" "$up/$rel" || return 1
  done < "$opened/uploads"
  chown -R --reference="$up" "$up" 2>/dev/null || true
  find "$up" -type f -exec chmod 644 {} + && find "$up" -type d -exec chmod 755 {} +
  echo "$(wc -l < "$opened/uploads") uploads put back from $UPLOADS_STORE"
}

if [ -n "$files" ]; then
  aside="$APPDATA_DIR/.before-restore-$stamp"
  mkdir -p "$aside"
  find "$APPDATA_DIR" -mindepth 1 -maxdepth 1 ! -name '.before-restore-*' -exec mv -t "$aside" {} +
  if ! tar -C "$APPDATA_DIR" -xzf "$files" || ! unstore_uploads; then
    echo "Unpacking the files failed; putting the previous ones back (the database restore stands)."
    find "$APPDATA_DIR" -mindepth 1 -maxdepth 1 ! -name '.before-restore-*' -exec rm -rf {} +
    find "$aside" -mindepth 1 -maxdepth 1 -exec mv -t "$APPDATA_DIR" {} +
    exit 1
  fi
  echo "files restored from $(basename "$files"); the previous ones are in $aside"
fi
echo "Start the app again: docker compose start app"
