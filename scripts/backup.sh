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

PGUSER=${PGUSER:-shared_memory}
PGDATABASE=${PGDATABASE:-shared_memory}
BACKUP_DIR=${BACKUP_DIR:-"$REPO_DIR/backups"}
BACKUP_KEEP=${BACKUP_KEEP:-30}

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
umask 077
FILE="$BACKUP_DIR/shared-memory-$(date +%Y%m%d-%H%M%S).sql.gz"

if [ -n "${PG_CONTAINER:-}" ]; then
  docker exec "$PG_CONTAINER" pg_dump -U "$PGUSER" -d "$PGDATABASE" | gzip > "$FILE"
else
  docker compose exec -T postgres pg_dump -U "$PGUSER" -d "$PGDATABASE" | gzip > "$FILE"
fi

test -s "$FILE"
python3 - "$BACKUP_DIR" "$BACKUP_KEEP" <<'PY'
from pathlib import Path
import sys
keep = int(sys.argv[2])
files = sorted(Path(sys.argv[1]).glob('shared-memory-*.sql.gz'), key=lambda p: p.stat().st_mtime, reverse=True)
for path in files[keep:]:
    path.unlink()
PY
printf 'backup_ok %s\n' "$FILE"
