#!/usr/bin/env bash
# Consistent backup of the database and the evidence store.
#
#   ./backup.sh /mnt/backup-disk            (Docker Compose deployment)
#   PIP_BACKUP_MODE=local ./backup.sh DIR   (non-Docker: uses pg_dump on PATH and $PIP_EVIDENCE_ROOT)
#
# Produces DIR/pip-backup-<UTC timestamp>/ with:
#   db.dump              pg_dump custom format
#   evidence.tar         evidence store (originals, derived clips, thumbnails, report PDFs)
#   MANIFEST.sha256      SHA-256 of every file above
#   evidence_index.tsv   evidence_id, case, sha256 and storage key from the DB, for restore verification
# Encrypt the folder before it leaves the server, e.g. `age -r <recipient> -o x.tar.age` (see docs/03-deployment.md).
set -euo pipefail
DEST="${1:?usage: backup.sh <destination dir>}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$DEST/pip-backup-$STAMP"
mkdir -p "$OUT"
umask 077
MODE="${PIP_BACKUP_MODE:-docker}"
COMPOSE="docker compose -f $(dirname "$0")/docker-compose.yml"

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

echo "[1/4] database dump"
pg pg_dump -Fc > "$OUT/db.dump"

echo "[2/4] evidence index"
sql "COPY (SELECT id, case_id, evidence_number, sha256, storage_key FROM evidence_items ORDER BY uploaded_at) TO STDOUT" \
  > "$OUT/evidence_index.tsv"

echo "[3/4] evidence store"
if [ "$MODE" = docker ]; then
  $COMPOSE run --rm --no-deps -T --entrypoint tar worker -C /data/evidence --exclude=./tmp -cf - . > "$OUT/evidence.tar"
else
  tar -C "${PIP_EVIDENCE_ROOT:?set PIP_EVIDENCE_ROOT}" --exclude=./tmp -cf "$OUT/evidence.tar" .
fi

echo "[4/4] manifest"
( cd "$OUT" && shasum -a 256 db.dump evidence.tar evidence_index.tsv > MANIFEST.sha256 )
echo "backup written to $OUT"
