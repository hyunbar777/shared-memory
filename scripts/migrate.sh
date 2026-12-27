#!/usr/bin/env bash
# Run pending migrations via app.migrate (recommended) or apply a single SQL file.
# usage:
#   ./scripts/migrate.sh                     # run all pending migrations with dynamic EMBEDDING_DIM
#   ./scripts/migrate.sh migrations/00x.sql  # apply one specific SQL file
set -euo pipefail
REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO_DIR"
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PGUSER=${PGUSER:-shared_memory}
PGDATABASE=${PGDATABASE:-shared_memory}

if [ $# -eq 0 ]; then
  docker compose exec -T memory-api python -m app.migrate
  exit 0
fi

FILE=$1
if [ -n "${PG_CONTAINER:-}" ]; then
  docker exec -i "$PG_CONTAINER" psql -U "$PGUSER" -v ON_ERROR_STOP=1 -d "$PGDATABASE" < "$FILE"
else
  docker compose exec -T postgres psql -U "$PGUSER" -v ON_ERROR_STOP=1 -d "$PGDATABASE" < "$FILE"
fi
