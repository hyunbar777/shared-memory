import asyncio
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_optional_stubs() -> None:
    """Allow pure-logic unit tests to run even if heavy runtime packages are absent."""
    if "asyncpg" not in sys.modules:
        try:
            import asyncpg  # noqa: F401
        except ModuleNotFoundError:
            asyncpg_mod = types.ModuleType("asyncpg")
            exc_mod = types.ModuleType("asyncpg.exceptions")
            exc_mod.UniqueViolationError = type("UniqueViolationError", (Exception,), {})
            asyncpg_mod.exceptions = exc_mod
            asyncpg_mod.Connection = object
            asyncpg_mod.connect = AsyncMock()
            asyncpg_mod.create_pool = AsyncMock()
            sys.modules["asyncpg"] = asyncpg_mod
            sys.modules["asyncpg.exceptions"] = exc_mod

    if "httpx" not in sys.modules:
        try:
            import httpx  # noqa: F401
        except ModuleNotFoundError:
            httpx_mod = types.ModuleType("httpx")
            httpx_mod.RequestError = type("RequestError", (Exception,), {})
            httpx_mod.AsyncClient = object
            sys.modules["httpx"] = httpx_mod

    if "pydantic_settings" not in sys.modules:
        try:
            import pydantic_settings  # noqa: F401
        except ModuleNotFoundError:
            ps_mod = types.ModuleType("pydantic_settings")

            class BaseSettings:
                def __init__(self, **kwargs):
                    for name, val in self.__class__.__dict__.items():
                        if not name.startswith("_") and name != "model_config":
                            setattr(self, name, val)
                    for k, v in kwargs.items():
                        setattr(self, k, v)

            ps_mod.BaseSettings = BaseSettings
            ps_mod.SettingsConfigDict = lambda **kwargs: kwargs
            sys.modules["pydantic_settings"] = ps_mod


_ensure_optional_stubs()

from app import config, core, embeddings, entities, governance, llm, migrate, security, skills  # noqa: E402


class TestConfigAndMigrate(unittest.TestCase):
    def test_public_url_helpers(self):
        with patch.object(config.settings, "public_base_url", "https://example.org:8443/"), patch.object(
            config.settings, "public_path_prefix", "/memory/"
        ):
            self.assertEqual(config.public_origin(), "https://example.org:8443")
            self.assertEqual(config.public_host(), "example.org")
            self.assertEqual(config.public_api_base(), "https://example.org:8443/memory")

    def test_default_spaces_and_cors(self):
        with patch.object(config.settings, "default_allowed_spaces", "shared:general, project:a "):
            self.assertEqual(config.default_spaces_list(), ["shared:general", "project:a"])
        with patch.object(config.settings, "default_allowed_spaces", "  "):
            self.assertEqual(config.default_spaces_list(), ["shared:general"])
        with patch.object(config.settings, "cors_origins", "https://a.example, https://b.example"):
            self.assertEqual(config.cors_origins_list(), ["https://a.example", "https://b.example"])

    def test_validate_startup_security(self):
        for bad in ("", "   ", "REPLACE_WITH_RANDOM_TOKEN", "REPLACE_ME"):
            with patch.object(config.settings, "mcp_auth_token", bad):
                with self.assertRaises(RuntimeError):
                    config.validate_startup_security()
        with patch.object(config.settings, "mcp_auth_token", "strong-test-token-123456"):
            config.validate_startup_security()

    def test_migrate_dynamic_embedding_dim(self):
        self.assertEqual(migrate.validate_embedding_dim(1536), 1536)
        with self.assertRaises(ValueError):
            migrate.validate_embedding_dim(0)
        with self.assertRaises(ValueError):
            migrate.validate_embedding_dim(3072)

        files = migrate.list_migration_files()
        names = [f.name for f in files]
        self.assertIn("001_p0_core.sql", names)
        self.assertIn("007_oss_hardening.sql", names)
        self.assertEqual(names, sorted(names))

        core_sql = (migrate.DEFAULT_MIGRATIONS_DIR / "001_p0_core.sql").read_text(encoding="utf-8")
        rendered = migrate.render_migration_sql(core_sql, 1536)
        self.assertIn("vector(1536)", rendered)
        self.assertNotIn("vector(1024)", rendered)

        doc_sql = (migrate.DEFAULT_MIGRATIONS_DIR / "002_p1_view_documents.sql").read_text(encoding="utf-8")
        rendered_doc = migrate.render_migration_sql(doc_sql, 512)
        self.assertIn("vector(512)", rendered_doc)


class TestCoreHelpers(unittest.TestCase):
    def test_unit01_normalization(self):
        self.assertEqual(core.unit01(0.7, 0.5), 0.7)
        self.assertEqual(core.unit01(10, 0.5), 1.0)
        self.assertAlmostEqual(core.unit01(8, 0.5), 0.8)
        self.assertEqual(core.unit01(-2, 0.5), 0.0)
        self.assertEqual(core.unit01("invalid", 0.4), 0.4)

    def test_token_budget_truncation(self):
        items = [
            {"id": 1, "summary": "a" * 400},
            {"id": 2, "summary": "b" * 400},
            {"id": 3, "summary": "c" * 400},
        ]
        selected, truncated, used = core.apply_token_budget(items, 220)
        self.assertEqual([x["id"] for x in selected], [1, 2])
        self.assertTrue(truncated)
        self.assertLessEqual(used, 220)

        # Single item larger than budget is still returned so top-1 recall is never empty.
        selected_one, truncated_one, _ = core.apply_token_budget(items[:2], 10)
        self.assertEqual([x["id"] for x in selected_one], [1])
        self.assertTrue(truncated_one)

    def test_chunks_and_fit_entries(self):
        text = "\n\n".join(["Paragraph " + ("x" * 500) for _ in range(4)])
        parts = core.chunks(text, size=800)
        self.assertGreaterEqual(len(parts), 3)
        self.assertTrue(all(len(p) <= 800 for p in parts))

        rows = [
            {"id": 1, "summary": "short", "tags": "[]"},
            {"id": 2, "summary": "y" * 200, "tags": "[]"},
        ]
        accepted, overflow, used = core.fit_entries(rows, 50)
        self.assertEqual([x["id"] for x in accepted], [1])
        self.assertEqual(overflow, [2])
        self.assertEqual(used, len(b"short\n"))

    def test_space_filter_and_sensitive_regex(self):
        admin_auth = security.Auth("admin", False, ["*"])
        empty_auth = security.Auth("none", True, [])
        scoped_auth = security.Auth("dev", False, ["shared:general", "project:demo"])

        self.assertEqual(core.space_filter(admin_auth, 1), ("TRUE", [], 1))
        self.assertEqual(core.space_filter(empty_auth, 1), ("FALSE", [], 1))
        self.assertEqual(core.space_filter(scoped_auth, 2), ("s.name = ANY($2::text[])", [["shared:general", "project:demo"]], 3))

        self.assertIsNotNone(core.SENSITIVE.search("api_key=sk-abcdefghijklmnopqrstuvwxyz"))
        self.assertIsNotNone(core.SENSITIVE.search("password: mysecretvalue"))
        self.assertIsNone(core.SENSITIVE.search("The database runs on PostgreSQL 16"))

    def test_content_hash_normalization(self):
        self.assertEqual(core.content_hash("  Hello   WORLD\n"), core.content_hash("hello world"))


class TestLLMAndEmbeddings(unittest.IsolatedAsyncioTestCase):
    def test_redact_and_parse_json(self):
        redacted = llm.redact("api_key=sk-1234567890abcdef token: abcdefg Bearer my.jwt.token12345")
        self.assertNotIn("sk-1234567890abcdef", redacted)
        self.assertNotIn("abcdefg", redacted)
        self.assertNotIn("my.jwt.token12345", redacted)

        self.assertEqual(llm.parse_json('```json\n{"ok": true}\n```'), {"ok": True})
        self.assertEqual(llm.parse_json('Sure, here you go: {"a": 1, "b": 2} thanks'), {"a": 1, "b": 2})

    async def test_post_with_retry_handles_transient_and_hard_errors(self):
        class FakeResp:
            def __init__(self, status_code):
                self.status_code = status_code

        client = types.SimpleNamespace()
        calls = []

        async def flaky_post(url, headers, json, timeout):
            calls.append(url)
            return FakeResp(429 if len(calls) == 1 else 200)

        client.post = flaky_post
        with patch.object(asyncio, "sleep", new=AsyncMock()):
            resp = await llm.post_with_retry(client, "https://api.example/v1", {}, {})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(calls), 2)

        async def bad_req(url, headers, json, timeout):
            return FakeResp(400)

        client.post = bad_req
        with self.assertRaises(llm.UpstreamError):
            await llm.post_with_retry(client, "https://api.example/v1", {}, {})

    async def test_embeddings_unconfigured_and_vector_literal(self):
        with patch.object(embeddings.settings, "embedding_base_url", ""):
            self.assertIsNone(await embeddings.embed("hello"))
        self.assertEqual(embeddings.vector_literal([0.5, -1]), "[0.50000000,-1.00000000]")
        self.assertIsNone(embeddings.vector_literal(None))


class TestSecurityAndPermissions(unittest.IsolatedAsyncioTestCase):
    def test_auth_helpers(self):
        ro = security.Auth("reader", True, ["shared:general"])
        self.assertTrue(ro.can_read_space("shared:general"))
        self.assertFalse(ro.can_read_space("shared:qa"))
        with self.assertRaises(PermissionError):
            ro.require_write()
        with self.assertRaises(PermissionError):
            security.require_admin(ro)
        with self.assertRaises(PermissionError):
            security.require_admin(security.Auth(config.settings.admin_agent, True, ["*"]))
        security.require_admin(security.Auth(config.settings.admin_agent, False, ["*"]))

    def test_skill_score_clamp(self):
        self.assertEqual(skills._score100(120), 100.0)
        self.assertEqual(skills._score100(-5), 0.0)
        self.assertEqual(skills._score100("oops"), 0.0)
        self.assertEqual(skills._score100("85.5"), 85.5)

    async def test_admin_only_guards(self):
        non_admin = security.Auth("writer", False, ["*"])
        for fn, payload in [
            (core.create_space, {"name": "project:x"}),
            (governance.list_reviews, {}),
            (governance.resolve_review, {"review_id": 1, "action": "reject"}),
            (entities.run_consolidation, {}),
            (skills.adopt_skill, {"skill_id": 1, "draft_version_id": 2}),
            (skills.rollback_skill, {"skill_id": 1, "target_version_id": 1}),
        ]:
            with self.assertRaises(PermissionError):
                await fn(payload, non_admin)

    async def test_search_memories_multi_term_keyword_sql(self):
        captured = {}

        async def fake_fetch(sql, *args):
            captured["sql"] = sql
            captured["args"] = args
            return []

        with patch.object(embeddings.settings, "embedding_base_url", ""), patch.object(
            core.db, "fetch", new=fake_fetch
        ), patch.object(core, "log_read", new=AsyncMock()):
            result = await core.search_memories(
                {"query": "checkout LCP", "limit": 5},
                security.Auth("writer", False, ["shared:general"]),
            )
        self.assertEqual(result["mode"], "keyword_fallback")
        self.assertEqual(result["items"], [])
        self.assertIn("%checkout%", captured["args"])
        self.assertIn("%LCP%", captured["args"])
        self.assertEqual(captured["sql"].count("ILIKE"), 4)  # summary+detail for each term

    async def test_memory_save_checks_space_before_llm(self):
        called = {"llm": False}

        async def should_not_call(*args, **kwargs):
            called["llm"] = True
            return {}

        with patch.object(governance, "chat_json", new=should_not_call):
            with self.assertRaises(PermissionError):
                await governance.memory_save(
                    {"content": "secret project fact", "space": "shared:qa"},
                    security.Auth("general-agent", False, ["shared:general"]),
                )
        self.assertFalse(called["llm"])


class TestMainAppWiring(unittest.TestCase):
    def test_mcp_and_rest_tool_parity(self):
        try:
            main = importlib.import_module("app.main")
        except ModuleNotFoundError:
            self.skipTest("fastapi/mcp runtime dependencies not installed in this interpreter")
        mcp_tools = {t.name for t in main.mcp._tool_manager.list_tools()}
        rest_tools = set(main.TOOL_HANDLERS.keys())
        admin_only = {"space_create", "token_create", "token_list", "token_revoke", "token_rotate"}
        self.assertEqual(mcp_tools, rest_tools - admin_only)
        self.assertIn("turn_receipt_list", mcp_tools)
        self.assertIn("space_list", mcp_tools)
        self.assertFalse(mcp_tools & {"token_create", "token_revoke", "token_rotate", "token_list"})

    def test_token_expiry_parser(self):
        try:
            main = importlib.import_module("app.main")
        except ModuleNotFoundError:
            self.skipTest("fastapi/mcp runtime dependencies not installed in this interpreter")
        self.assertIsNone(main._parse_expiry({}))
        self.assertIsNotNone(main._parse_expiry({"expires_in_days": 7}))
        self.assertIsNotNone(main._parse_expiry({"expires_at": "2030-01-01T00:00:00Z"}))
        with self.assertRaises(ValueError):
            main._parse_expiry({"expires_in_days": 0})
        with self.assertRaises(ValueError):
            main._parse_expiry({"expires_at": "not-a-date"})


if __name__ == "__main__":
    unittest.main()
