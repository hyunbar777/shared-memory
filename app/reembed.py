"""Batch regenerate embeddings for memories and document chunks."""
import argparse
import asyncio
import logging

from . import db
from .embeddings import embed, embedding_configured, vector_literal

log = logging.getLogger("shared-memory.reembed")


async def reembed_all(batch_size: int = 32, only_missing: bool = False) -> dict[str, int]:
    if not embedding_configured():
        raise RuntimeError(
            "Embedding API is not configured. Set EMBEDDING_BASE_URL, EMBEDDING_API_KEY, and EMBEDDING_MODEL."
        )
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    await db.init_db()
    updated = {"memories": 0, "document_chunks": 0}
    try:
        mem_where = "WHERE status != 'deleted' AND embedding IS NULL" if only_missing else "WHERE status != 'deleted'"
        mem_rows = await db.fetch(f"SELECT id, summary FROM memories {mem_where} ORDER BY id")
        for start in range(0, len(mem_rows), batch_size):
            batch = mem_rows[start:start + batch_size]
            vectors = await embed([r["summary"] for r in batch])
            async with db.pool().acquire() as conn, conn.transaction():
                for row, vector in zip(batch, vectors, strict=True):
                    await conn.execute(
                        "UPDATE memories SET embedding=$2::vector WHERE id=$1",
                        row["id"], vector_literal(vector),
                    )
            updated["memories"] += len(batch)
            log.info("reembedded_memories=%d/%d", updated["memories"], len(mem_rows))

        chunk_where = "WHERE embedding IS NULL" if only_missing else ""
        chunk_rows = await db.fetch(f"SELECT id, content FROM document_chunks {chunk_where} ORDER BY id")
        for start in range(0, len(chunk_rows), batch_size):
            batch = chunk_rows[start:start + batch_size]
            vectors = await embed([r["content"] for r in batch])
            async with db.pool().acquire() as conn, conn.transaction():
                for row, vector in zip(batch, vectors, strict=True):
                    await conn.execute(
                        "UPDATE document_chunks SET embedding=$2::vector WHERE id=$1",
                        row["id"], vector_literal(vector),
                    )
            updated["document_chunks"] += len(batch)
            log.info("reembedded_chunks=%d/%d", updated["document_chunks"], len(chunk_rows))
        return updated
    finally:
        await db.close_db()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Regenerate pgvector embeddings.")
    parser.add_argument("--batch-size", type=int, default=32, help="Texts per embedding API request.")
    parser.add_argument("--only-missing", action="store_true", help="Only fill NULL embeddings.")
    args = parser.parse_args()
    result = asyncio.run(reembed_all(batch_size=args.batch_size, only_missing=args.only_missing))
    print(result)


if __name__ == "__main__":
    main()
