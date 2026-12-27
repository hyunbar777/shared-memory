#!/usr/bin/env bash
set -euo pipefail
REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO_DIR"
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

FILE=${1:?usage: restore_test.sh backup.sql.gz}
PGUSER=${PGUSER:-shared_memory}
DB="shared_memory_restore_$(date +%s)"

pg_exec() {
  if [ -n "${PG_CONTAINER:-}" ]; then
    docker exec -i "$PG_CONTAINER" "$@"
  else
    docker compose exec -T postgres "$@"
  fi
}

cleanup() {
  pg_exec psql -U "$PGUSER" -d postgres -c "DROP DATABASE IF EXISTS \"$DB\"" >/dev/null || true
}
trap cleanup EXIT
pg_exec psql -U "$PGUSER" -d postgres -c "CREATE DATABASE \"$DB\"" >/dev/null
gunzip -c "$FILE" | pg_exec psql -U "$PGUSER" -d "$DB" >/dev/null
pg_exec psql -U "$PGUSER" -d "$DB" -c "SELECT count(*) AS memories FROM memories; SELECT count(*) AS vector_extension FROM pg_extension WHERE extname='vector';"
printf 'restore_test_ok %s\n' "$DB"
