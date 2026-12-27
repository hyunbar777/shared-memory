"""Live PostgreSQL/pgvector integration tests (executed in CI or when DB env vars are configured)."""
import os
import unittest
import uuid

try:
    import asyncpg  # noqa: F401

    from app import core, db, entities, main, migrate, security
    from app.config import settings
    HAS_DEPS = True
except ModuleNotFoundError:
    HAS_DEPS = False


def _db_configured() -> bool:
    return bool(HAS_DEPS and (os.environ.get("TEST_DATABASE_URL") or os.environ.get("PGPASSWORD")))


@unittest.skipUnless(_db_configured(), "PostgreSQL test environment not configured")
class TestPostgresIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if os.environ.get("TEST_DATABASE_URL"):
            settings.database_url = os.environ["TEST_DATABASE_URL"]
        await migrate.run_migrations()
        await db.init_db()

    async def asyncTearDown(self):
        await db.close_db()

    async def test_migrations_idempotent(self):
        applied = await migrate.run_migrations()
        self.assertEqual(applied, [])

    async def test_space_scoped_dedup_and_entities(self):
        admin = security.Auth(settings.admin_agent, False, ["*"])
        suffix = uuid.uuid4().hex[:8]
        s1 = f"test:a-{suffix}"
        s2 = f"test:b-{suffix}"
        await core.create_space({"name": s1, "kind": "project"}, admin)
        await core.create_space({"name": s2, "kind": "project"}, admin)

        agent_a = security.Auth(f"agent-a-{suffix}", False, [s1])
        agent_b = security.Auth(f"agent-b-{suffix}", False, [s2])
        summary = f"Shared phrase isolation check {suffix}"

        m1 = await core.add_memory({"summary": summary, "space": s1}, agent_a)
        m2 = await core.add_memory({"summary": summary, "space": s2}, agent_b)
        self.assertFalse(m1["duplicate"])
        self.assertFalse(m2["duplicate"])
        self.assertNotEqual(m1["memory"]["id"], m2["memory"]["id"])

        await entities.link_memory_entity(
            {"memory_id": m1["memory"]["id"], "entity": f"Service-{suffix}", "entity_type": "service"}, agent_a
        )
        await entities.relate_entities(
            {"src": f"Service-{suffix}", "dst": f"Secret-{suffix}", "space": s1}, agent_a
        )
        explored_b = await entities.explore_entity({"entity": f"Service-{suffix}"}, agent_b)
        self.assertEqual(explored_b["memories"], [])
        self.assertEqual(explored_b["related_entities"], [])

    async def test_token_lifecycle(self):
        admin = security.Auth(settings.admin_agent, False, ["*"])
        agent_name = f"lifecycle-{uuid.uuid4().hex[:8]}"

        created = await main.token_create({"agent": agent_name, "read_only": True}, admin)
        self.assertEqual(created["allowed_spaces"], ["shared:general"])
        auth1 = await security.authenticate(f"Bearer {created['token']}")
        self.assertIsNotNone(auth1)
        self.assertTrue(auth1.read_only)

        rotated = await main.token_rotate({"agent": agent_name}, admin)
        self.assertIsNone(await security.authenticate(f"Bearer {created['token']}"))
        self.assertIsNotNone(await security.authenticate(f"Bearer {rotated['token']}"))

        await main.token_revoke({"agent": agent_name}, admin)
        self.assertIsNone(await security.authenticate(f"Bearer {rotated['token']}"))

        # Recreating after revocation works thanks to partial unique index.
        recreated = await main.token_create({"agent": agent_name, "read_only": False}, admin)
        self.assertIsNotNone(await security.authenticate(f"Bearer {recreated['token']}"))
        await main.token_revoke({"agent": agent_name}, admin)
