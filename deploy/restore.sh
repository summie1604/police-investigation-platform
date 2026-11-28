#!/usr/bin/env bash
# Restore a backup made by backup.sh into an EMPTY deployment, then verify every evidence hash.
#
#   ./restore.sh /mnt/backup-disk/pip-backup-20261128T030000Z
#   PIP_BACKUP_MODE=local PIP_PG_DSN=... PIP_EVIDENCE_ROOT=... ./restore.sh DIR
#
# Refuses to run if the target database already contains evidence (never overwrites live evidence).
set -euo pipefail
SRC="${1:?usage: restore.sh <backup dir>}"
MODE="${PIP_BACKUP_MODE:-docker}"
COMPOSE="docker compose -f $(dirname "$0")/docker-compose.yml"

echo "[1/5] checking backup manifest"
( cd "$SRC" && shasum -a 256 -c MANIFEST.sha256 )

# docker    : Compose deployment (db service)
# container : PostgreSQL tools run inside an existing container (PIP_PG_CONTAINER), evidence on the host
# local     : pg_dump/psql on PATH, evidence on the host
pg() {  # pg <tool> [args...]  — runs a PostgreSQL client tool against the platform database
  case "$MODE" in
    docker) $COMPOSE exec -T db "$1" -U pip -d pip "${@:2}" ;;
    container) docker exec -i "${PIP_PG_CONTAINER:?}" "$1" -U "${PIP_PG_USER:-pip}" -d "${PIP_PG_DB:-pip}" "${@:2}" ;;
    *) "$1" -d "${PIP_PG_DSN:?set PIP_PG_DSN}" "${@:2}" ;;
  esac
}
sql() { pg psql -At -c "$1"; }

echo "[2/5] refusing to overwrite existing evidence"
existing="$(sql "SELECT to_regclass('public.evidence_items') IS NOT NULL" || echo f)"
if [ "$existing" = "t" ] && [ "$(sql 'SELECT count(*) FROM evidence_items')" != "0" ]; then
  echo "target already holds evidence; restore into a fresh deployment instead" >&2; exit 2
fi

echo "[3/5] restoring database"
pg pg_restore --clean --if-exists --no-owner < "$SRC/db.dump"

echo "[4/5] restoring evidence store"
if [ "$MODE" = docker ]; then
  $COMPOSE run --rm --no-deps -T --entrypoint tar worker -C /data/evidence -xpf - < "$SRC/evidence.tar"
else
  mkdir -p "$PIP_EVIDENCE_ROOT" && tar -C "$PIP_EVIDENCE_ROOT" -xpf "$SRC/evidence.tar"
fi

echo "[5/5] verifying every evidence file against the database hash"
if [ "$MODE" = docker ]; then
  $COMPOSE run --rm --no-deps -T worker python -m scripts.verify_evidence
else
  ( cd "$(dirname "$0")/../backend" && "${PYTHON:-python}" -m scripts.verify_evidence )
fi
