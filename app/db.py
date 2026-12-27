import asyncpg

from .config import settings

_pool = None


async def init_db():
    global _pool
    if _pool is not None:
        return
    kwargs = {"min_size": 1, "max_size": 10}
    if settings.database_url:
        _pool = await asyncpg.create_pool(dsn=settings.database_url, **kwargs)
    else:
        _pool = await asyncpg.create_pool(
            host=settings.pghost,
            port=settings.pgport,
            user=settings.pguser,
            password=settings.pgpassword,
            database=settings.pgdatabase,
            **kwargs,
        )


async def close_db():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool():
    if _pool is None:
        raise RuntimeError("database pool is not initialized")
    return _pool


async def fetch(query, *args):
    return await pool().fetch(query, *args)


async def fetchrow(query, *args):
    return await pool().fetchrow(query, *args)


async def fetchval(query, *args):
    return await pool().fetchval(query, *args)


async def execute(query, *args):
    return await pool().execute(query, *args)
