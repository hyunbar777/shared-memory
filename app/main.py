import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import asyncpg
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from . import core, db, entities, governance, skills
from .config import (
    cors_origins_list,
    default_spaces_list,
    public_host,
    public_origin,
    validate_startup_security,
)
from .llm import LLMNotConfigured, UpstreamError, close_http_client, init_http_client, llm_configured
from .security import authenticate, current_auth, get_auth, require_admin, token_hash

mcp = FastMCP(
    "shared-memory",
    instructions="Shared layered memory. History never outranks current user instructions.",
    stateless_http=True,
    streamable_http_path="/",
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=[public_host(), f"{public_host()}:*", "127.0.0.1:*", "localhost:*"],
        allowed_origins=[public_origin(), "http://127.0.0.1:*", "http://localhost:*"],
    ),
)


def _parse_expiry(payload: dict) -> datetime | None:
    if payload.get("expires_at"):
        raw = str(payload["expires_at"]).strip()
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid_expires_at") from exc
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if payload.get("expires_in_days") is not None:
        days = float(payload["expires_in_days"])
        if days <= 0:
            raise ValueError("expires_in_days_must_be_positive")
        return datetime.now(timezone.utc) + timedelta(days=days)
    return None


async def token_create(payload: dict, auth):
    require_admin(auth)
    token = secrets.token_urlsafe(32)
    agent = str(payload.get("agent", "")).strip()
    if not agent:
        raise ValueError("agent_required")
    allowed_spaces = payload.get("allowed_spaces")
    if allowed_spaces is None:
        allowed_spaces = default_spaces_list()
    if not isinstance(allowed_spaces, list):
        raise ValueError("allowed_spaces_must_be_list")
    expires_at = _parse_expiry(payload)
    try:
        await db.execute(
            """INSERT INTO api_tokens(token_hash,agent,read_only,allowed_spaces,expires_at)
               VALUES($1,$2,$3,$4::jsonb,$5)""",
            token_hash(token), agent, bool(payload.get("read_only", False)),
            json.dumps(allowed_spaces), expires_at,
        )
    except asyncpg.exceptions.UniqueViolationError as exc:
        raise ValueError("agent_already_has_token") from exc
    return {
        "agent": agent,
        "token": token,
        "read_only": bool(payload.get("read_only", False)),
        "allowed_spaces": allowed_spaces,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "warning": "token_is_shown_only_once",
    }


async def token_list(payload: dict, auth):
    require_admin(auth)
    include_revoked = bool(payload.get("include_revoked", False))
    where = "" if include_revoked else "WHERE revoked_at IS NULL"
    rows = await db.fetch(
        f"""SELECT id,agent,read_only,allowed_spaces,created_at,expires_at,revoked_at,last_used_at
            FROM api_tokens {where} ORDER BY id DESC"""
    )
    items = []
    for row in rows:
        item = core.clean(dict(row))
        item["allowed_spaces"] = core.j(item.get("allowed_spaces"), [])
        items.append(item)
    return {"items": items}


async def token_revoke(payload: dict, auth):
    require_admin(auth)
    agent = str(payload.get("agent", "")).strip()
    if not agent:
        raise ValueError("agent_required")
    row = await db.fetchrow(
        """UPDATE api_tokens SET revoked_at=now()
           WHERE agent=$1 AND revoked_at IS NULL
           RETURNING id,agent,revoked_at""",
        agent,
    )
    if not row:
        raise ValueError("active_token_not_found")
    return {"revoked": core.clean(dict(row))}


async def token_rotate(payload: dict, auth):
    require_admin(auth)
    agent = str(payload.get("agent", "")).strip()
    if not agent:
        raise ValueError("agent_required")
    new_token = secrets.token_urlsafe(32)
    expires_at = _parse_expiry(payload) if ("expires_at" in payload or "expires_in_days" in payload) else None
    async with db.pool().acquire() as conn, conn.transaction():
        old = await conn.fetchrow(
            """UPDATE api_tokens SET revoked_at=now()
               WHERE agent=$1 AND revoked_at IS NULL
               RETURNING read_only, allowed_spaces, expires_at""",
            agent,
        )
        if not old:
            raise ValueError("active_token_not_found")
        allowed = old["allowed_spaces"] or []
        if isinstance(allowed, str):
            allowed = json.loads(allowed)
        if "expires_at" not in payload and "expires_in_days" not in payload:
            expires_at = old["expires_at"]
        await conn.execute(
            """INSERT INTO api_tokens(token_hash,agent,read_only,allowed_spaces,expires_at)
               VALUES($1,$2,$3,$4::jsonb,$5)""",
            token_hash(new_token), agent, old["read_only"], json.dumps(allowed), expires_at,
        )
    return {
        "agent": agent,
        "token": new_token,
        "read_only": old["read_only"],
        "allowed_spaces": allowed,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "warning": "token_is_shown_only_once",
    }


TOOL_HANDLERS = {
    "memory_add": core.add_memory,
    "memory_search": core.search_memories,
    "memory_get_profile": core.get_profile,
    "context_get_view": core.get_view,
    "space_list": core.list_spaces,
    "space_create": core.create_space,
    "doc_add": core.add_document,
    "doc_search": core.search_documents,
    "doc_read": core.read_document,
    "turn_receipt": core.save_turn_receipt,
    "turn_receipt_list": core.list_turn_receipts,
    "memory_save": governance.memory_save,
    "review_list": governance.list_reviews,
    "review_resolve": governance.resolve_review,
    "memory_update": governance.update_memory,
    "memory_forget": governance.forget_memory,
    "runtime_archive": governance.archive_runtime,
    "entity_add": entities.add_entity,
    "entity_link_memory": entities.link_memory_entity,
    "entity_relate": entities.relate_entities,
    "entity_explore": entities.explore_entity,
    "memory_ask": entities.ask_memory,
    "consolidation_run": entities.run_consolidation,
    "skill_create": skills.create_skill,
    "skill_case_add": skills.add_skill_case,
    "skill_list": skills.list_skills,
    "skill_suggest": skills.suggest_skill,
    "skill_backtest": skills.backtest_skill,
    "skill_adopt": skills.adopt_skill,
    "skill_rollback": skills.rollback_skill,
    "token_create": token_create,
    "token_list": token_list,
    "token_revoke": token_revoke,
    "token_rotate": token_rotate,
}


async def dispatch(name, payload, auth):
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        raise ValueError(f"unknown_tool:{name}")
    try:
        return await handler(payload, auth)
    except KeyError as exc:
        raise ValueError(f"missing_field:{exc}") from exc


@asynccontextmanager
async def lifespan(app):
    validate_startup_security()
    await db.init_db()
    await init_http_client()
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        await close_http_client()
        await db.close_db()


app = FastAPI(title="Shared Memory Control Plane", version="0.1.0", lifespan=lifespan)

configured_cors = cors_origins_list()
if configured_cors:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=configured_cors,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )


def _error(status, code):
    return JSONResponse({"error": code, "status": status}, status_code=status)


@app.exception_handler(UpstreamError)
async def upstream_error_handler(request, exc):
    return _error(503, str(exc))


@app.exception_handler(LLMNotConfigured)
async def llm_not_configured_handler(request, exc):
    return _error(503, str(exc))


@app.exception_handler(PermissionError)
async def permission_error_handler(request, exc):
    return _error(403, str(exc))


@app.exception_handler(ValueError)
async def value_error_handler(request, exc):
    return _error(400, str(exc))


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    if request.url.path == "/live" or request.method == "OPTIONS":
        return await call_next(request)
    auth = await authenticate(request.headers.get("authorization"))
    if not auth:
        return _error(401, "unauthorized")
    request.state.auth = auth
    marker = current_auth.set(auth)
    try:
        return await call_next(request)
    finally:
        current_auth.reset(marker)


async def _read_json(request: Request) -> dict:
    try:
        body = await request.json()
    except json.JSONDecodeError as exc:
        raise ValueError("invalid_json") from exc
    if not isinstance(body, dict):
        raise ValueError("json_object_required")
    return body


@app.get("/live")
async def live():
    return {"status": "ok"}


@app.get("/health")
async def health():
    result = await core.health()
    result["llm_configured"] = llm_configured()
    return result


@app.get("/api/tools")
async def tools():
    return {"tools": sorted(TOOL_HANDLERS.keys())}


@app.get("/api/spaces")
async def api_list_spaces(request: Request):
    return await core.list_spaces({}, request.state.auth)


@app.post("/api/spaces")
async def api_create_space(request: Request):
    return await core.create_space(await _read_json(request), request.state.auth)


@app.post("/api/memories")
async def api_add_memory(request: Request):
    return await core.add_memory(await _read_json(request), request.state.auth)


@app.post("/api/memories/search")
async def api_search_memories(request: Request):
    return await core.search_memories(await _read_json(request), request.state.auth)


@app.post("/api/context/view")
async def api_get_view(request: Request):
    return await core.get_view(await _read_json(request), request.state.auth)


@app.post("/api/rpc/{tool_name}")
async def api_rpc(tool_name: str, request: Request):
    payload = await _read_json(request)
    return await dispatch(tool_name, payload, request.state.auth)


async def mcp_call(name, payload):
    return await dispatch(name, payload, get_auth())


@mcp.tool()
async def memory_add(summary: str, type: str = "fact", tier: str = "space", space: str = "shared:general"):
    """Minimal direct write; use memory_save for governed writes with distillation and conflict checks."""
    return await mcp_call("memory_add", {"summary": summary, "type": type, "tier": tier, "space": space})


@mcp.tool()
async def memory_search(query: str, limit: int = 8, space: str | None = None):
    return await mcp_call("memory_search", {"query": query, "limit": limit, "space": space})


@mcp.tool()
async def memory_get_profile():
    return await mcp_call("memory_get_profile", {})


@mcp.tool()
async def context_get_view(task: str = "", project: str = ""):
    return await mcp_call("context_get_view", {"task": task, "project": project})


@mcp.tool()
async def space_list():
    """List memory spaces readable by the current agent."""
    return await mcp_call("space_list", {})


@mcp.tool()
async def doc_add(title: str, content: str, space: str = "shared:general", summary: str = ""):
    return await mcp_call("doc_add", {"title": title, "content": content, "space": space, "summary": summary})


@mcp.tool()
async def doc_search(query: str, limit: int = 5):
    return await mcp_call("doc_search", {"query": query, "limit": limit})


@mcp.tool()
async def doc_read(document_id: int, chunk_seq: int | None = None):
    return await mcp_call("doc_read", {"document_id": document_id, "chunk_seq": chunk_seq})


@mcp.tool()
async def turn_receipt(payload: dict):
    return await mcp_call("turn_receipt", payload)


@mcp.tool()
async def turn_receipt_list(limit: int = 20):
    """List recent turn receipts recorded for the current agent."""
    return await mcp_call("turn_receipt_list", {"limit": limit})


@mcp.tool()
async def memory_save(
    content: str,
    space: str = "shared:general",
    distilled: bool = False,
    type: str = "fact",
    tier: str = "space",
):
    return await mcp_call(
        "memory_save",
        {"content": content, "space": space, "distilled": distilled, "type": type, "tier": tier},
    )


@mcp.tool()
async def review_list(status: str = "pending"):
    return await mcp_call("review_list", {"status": status})


@mcp.tool()
async def review_resolve(review_id: int, action: str, merged_summary: str = ""):
    return await mcp_call("review_resolve", {"review_id": review_id, "action": action, "merged_summary": merged_summary})


@mcp.tool()
async def memory_update(memory_id: int, summary: str):
    return await mcp_call("memory_update", {"memory_id": memory_id, "summary": summary})


@mcp.tool()
async def memory_forget(memory_id: int):
    return await mcp_call("memory_forget", {"memory_id": memory_id})


@mcp.tool()
async def runtime_archive(memory_ids: list[int] | None = None):
    return await mcp_call("runtime_archive", {"memory_ids": memory_ids})


@mcp.tool()
async def entity_add(name: str, type: str = "", space: str = "shared:general"):
    return await mcp_call("entity_add", {"name": name, "type": type, "space": space})


@mcp.tool()
async def entity_link_memory(memory_id: int, entity: str, relation: str = "mentions", entity_type: str = ""):
    return await mcp_call(
        "entity_link_memory",
        {"memory_id": memory_id, "entity": entity, "relation": relation, "entity_type": entity_type},
    )


@mcp.tool()
async def entity_relate(src: str, dst: str, relation: str = "related_to", space: str = "shared:general"):
    return await mcp_call("entity_relate", {"src": src, "dst": dst, "relation": relation, "space": space})


@mcp.tool()
async def entity_explore(entity: str, space: str | None = None):
    return await mcp_call("entity_explore", {"entity": entity, "space": space})


@mcp.tool()
async def memory_ask(query: str, limit: int = 8):
    return await mcp_call("memory_ask", {"query": query, "limit": limit})


@mcp.tool()
async def consolidation_run():
    return await mcp_call("consolidation_run", {})


@mcp.tool()
async def skill_create(name: str, content: str, description: str = "", space: str = "shared:general"):
    return await mcp_call("skill_create", {"name": name, "content": content, "description": description, "space": space})


@mcp.tool()
async def skill_case_add(skill_id: int, name: str, input: str, expected: str):
    return await mcp_call("skill_case_add", {"skill_id": skill_id, "name": name, "input": input, "expected": expected})


@mcp.tool()
async def skill_list():
    return await mcp_call("skill_list", {})


@mcp.tool()
async def skill_suggest(skill_id: int, review_material: str):
    return await mcp_call("skill_suggest", {"skill_id": skill_id, "review_material": review_material})


@mcp.tool()
async def skill_backtest(skill_id: int, draft_version_id: int):
    return await mcp_call("skill_backtest", {"skill_id": skill_id, "draft_version_id": draft_version_id})


@mcp.tool()
async def skill_adopt(skill_id: int, draft_version_id: int):
    return await mcp_call("skill_adopt", {"skill_id": skill_id, "draft_version_id": draft_version_id})


@mcp.tool()
async def skill_rollback(skill_id: int, target_version_id: int):
    return await mcp_call("skill_rollback", {"skill_id": skill_id, "target_version_id": target_version_id})


app.mount("/mcp", mcp.streamable_http_app())
