"""Idempotent SQL migration runner with dynamic embedding dimension support."""
import argparse
import asyncio
import logging
import re
from pathlib import Path

import asyncpg

from .config import settings

log = logging.getLogger("shared-memory.migrate")

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
ADVISORY_LOCK_ID = 824610935721
VECTOR_DIM_PATTERN = re.compile(r"\bvector\(\s*\d+\s*\)", re.IGNORECASE)


def validate_embedding_dim(dim: int) -> int:
    if dim <= 0 or dim > 16000:
        raise ValueError(f"EMBEDDING_DIM must be between 1 and 16000, got {dim}")
    if dim > 2000:
        raise ValueError(
            f"EMBEDDING_DIM={dim} exceeds pgvector HNSW limit of 2000 for type vector; "
            "configure your embedding model with dimensions<=2000 (e.g. 1024 or 1536)"
        )
    return dim


def render_migration_sql(sql: str, embedding_dim: int) -> str:
    """Replace hardcoded vector(N) declarations with the configured EMBEDDING_DIM."""
    dim = validate_embedding_dim(embedding_dim)
    return VECTOR_DIM_PATTERN.sub(f"vector({dim})", sql)


def list_migration_files(migrations_dir: Path = DEFAULT_MIGRATIONS_DIR) -> list[Path]:
    if not migrations_dir.is_dir():
        raise FileNotFoundError(f"migrations directory not found: {migrations_dir}")
    return sorted(p for p in migrations_dir.glob("*.sql") if p.is_file() and not p.name.startswith("."))


async def _connect() -> asyncpg.Connection:
    if settings.database_url:
        return await asyncpg.connect(dsn=settings.database_url)
    return await asyncpg.connect(
        host=settings.pghost,
        port=settings.pgport,
        user=settings.pguser,
        password=settings.pgpassword,
        database=settings.pgdatabase,
    )


async def run_migrations(
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
    embedding_dim: int | None = None,
    dry_run: bool = False,
) -> list[str]:
    dim = validate_embedding_dim(embedding_dim if embedding_dim is not None else settings.embedding_dim)
    files = list_migration_files(migrations_dir)
    if dry_run:
        return [f.name for f in files]

    conn = await _connect()
    applied_now: list[str] = []
    try:
        await conn.execute("SELECT pg_advisory_lock($1)", ADVISORY_LOCK_ID)
        await conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                   version TEXT PRIMARY KEY,
                   applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
               )"""
        )
        rows = await conn.fetch("SELECT version FROM schema_migrations")
        already_applied = {r["version"] for r in rows}

        # Guard against applying a mismatched EMBEDDING_DIM on an already-initialized schema.
        existing_dim = await conn.fetchval(
            """SELECT format_type(a.atttypid, a.atttypmod)
               FROM pg_attribute a
               JOIN pg_class c ON c.oid = a.attrelid
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE c.relname = 'memories' AND a.attname = 'embedding'
                 AND n.nspname = current_schema() AND NOT a.attisdropped"""
        )
        if existing_dim and existing_dim.startswith("vector("):
            actual_dim = int(existing_dim[len("vector("):-1])
            if actual_dim != dim:
                raise RuntimeError(
                    f"Existing memories.embedding column is vector({actual_dim}) "
                    f"but EMBEDDING_DIM is set to {dim}. Update EMBEDDING_DIM to {actual_dim} "
                    "or migrate the column and run `python -m app.reembed`."
                )

        for path in files:
            if path.name in already_applied:
                continue
            sql = render_migration_sql(path.read_text(encoding="utf-8"), dim)
            async with conn.transaction():
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO schema_migrations(version) VALUES($1)", path.name
                )
            applied_now.append(path.name)
            log.info("applied_migration=%s", path.name)
        return applied_now
    finally:
        try:
            await conn.execute("SELECT pg_advisory_unlock($1)", ADVISORY_LOCK_ID)
        finally:
            await conn.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Run Shared Memory SQL migrations.")
    parser.add_argument("--dry-run", action="store_true", help="List migration files without executing.")
    args = parser.parse_args()

    if not args.dry_run and not settings.auto_migrate:
        log.info("AUTO_MIGRATE=false; skipping migrations")
        return

    applied = asyncio.run(run_migrations(dry_run=args.dry_run))
    if args.dry_run:
        for name in applied:
            print(name)
    elif applied:
        log.info("migrations_applied=%d (%s)", len(applied), ", ".join(applied))
    else:
        log.info("migrations_up_to_date")


if __name__ == "__main__":
    main()
