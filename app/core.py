import hashlib
import json
import logging
import re
from datetime import date, datetime

import asyncpg

from . import db
from .config import settings
from .embeddings import embed, embedding_configured, vector_literal
from .security import require_admin

log = logging.getLogger("shared-memory")

MEMORY_FIELDS = (
    "id,tier,type,space_id,summary,detail,content_hash,tags,source_agent,"
    "priority,status,importance,confidence,revision,expires_at,created_at,updated_at"
)

VALID_TIERS = {"runtime", "space"}
VALID_TYPES = {"profile", "fact", "decision", "episode", "procedure"}
VALID_PRIORITIES = {"low", "normal", "critical"}
VALID_STATUSES = {"active", "pending", "frozen", "archived", "deleted"}
SPACE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9:._-]{0,127}$")

# Same pattern as the governed save path: raw writes must not store secrets either.
SENSITIVE = re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]\s*[^\s]+|\bsk-[A-Za-z0-9_-]{12,}")


def unit01(value, default):
    """Coerce a 0-1 score; LLMs sometimes answer on a 1-10 scale."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return default
    if x > 1:
        x = x / 10 if x <= 10 else 1.0
    return max(0.0, min(1.0, x))


def estimate_tokens(text: str) -> int:
    """Cheap language-agnostic token estimate (ASCII ~4 chars/tok, CJK/non-ASCII ~1.5 chars/tok)."""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii_chars = len(text) - ascii_chars
    return max(1, int(ascii_chars / 4 + non_ascii_chars / 1.5 + 0.5))


def apply_token_budget(items: list[dict], max_tokens: int) -> tuple[list[dict], bool, int]:
    """Keep top-ranked items within max_tokens; always retain the first item if present."""
    if max_tokens <= 0 or not items:
        return items, False, sum(estimate_tokens(str(x.get("summary", ""))) for x in items)
    selected: list[dict] = []
    used = 0
    truncated = False
    for item in items:
        cost = estimate_tokens(str(item.get("summary", "")))
        if selected and used + cost > max_tokens:
            truncated = True
            break
        selected.append(item)
        used += cost
    return selected, truncated, used


async def log_read(auth, tool, space=None, query=None, result_count=0):
    """Server-side read log so turn receipts do not depend on the client self-reporting."""
    try:
        await db.execute(
            "INSERT INTO read_log(agent,tool,space,query,result_count) VALUES($1,$2,$3,$4,$5)",
            auth.agent, tool, space, (str(query)[:200] if query else None), int(result_count),
        )
    except Exception:  # never let bookkeeping break a read
        log.warning("read_log_failed", exc_info=True)


def clean(value):
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def j(value, default=None):
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def memory_dict(row):
    if not row:
        return None
    result = clean(dict(row))
    result.pop("embedding", None)
    result.pop("_inserted", None)
    if "tags" in result:
        result["tags"] = j(result["tags"], [])
    return result


def normalized(text):
    return re.sub(r"\s+", " ", text.strip().lower())


def content_hash(text):
    return hashlib.sha256(normalized(text).encode()).hexdigest()


def space_filter(auth, start_index, alias="s"):
    if auth.allowed_spaces and "*" in auth.allowed_spaces:
        return "TRUE", [], start_index
    if not auth.allowed_spaces:
        return "FALSE", [], start_index
    return f"{alias}.name = ANY(${start_index}::text[])", [auth.allowed_spaces], start_index + 1


async def space_id(name, conn=None):
    executor = conn or db.pool()
    row = await executor.fetchrow("SELECT id FROM memory_spaces WHERE name=$1", name)
    if not row:
        raise ValueError(f"unknown_space:{name}")
    return row["id"]


def check_space(auth, space):
    if not auth.can_read_space(space):
        raise PermissionError(f"space_not_allowed:{space}")


async def assert_memory_access(memory_id, auth, conn=None):
    """Explicit-ID paths must not expose or mutate other spaces; returns {space_id, space}."""
    executor = conn or db.pool()
    row = await executor.fetchrow(
        """SELECT m.space_id, s.name AS space
           FROM memories m LEFT JOIN memory_spaces s ON s.id=m.space_id
           WHERE m.id=$1""",
        memory_id,
    )
    if not row:
        raise ValueError("memory_not_found")
    check_space(auth, row["space"])
    return dict(row)


async def list_spaces(payload, auth):
    rows = await db.fetch("SELECT id, name, kind, created_at FROM memory_spaces ORDER BY name")
    items = [clean(dict(r)) for r in rows if auth.can_read_space(r["name"])]
    return {"items": items}


async def create_space(payload, auth):
    require_admin(auth)
    name = str(payload.get("name", "")).strip()
    if not SPACE_NAME_RE.match(name):
        raise ValueError("invalid_space_name")
    kind = str(payload.get("kind", "project")).strip() or "project"
    try:
        row = await db.fetchrow(
            "INSERT INTO memory_spaces(name, kind) VALUES($1,$2) RETURNING id, name, kind, created_at",
            name, kind,
        )
    except asyncpg.exceptions.UniqueViolationError as exc:
        raise ValueError("space_already_exists") from exc
    return {"space": clean(dict(row))}


async def audit(conn, memory_id, revision, action, snapshot, actor):
    snapshot = dict(snapshot)
    snapshot.pop("embedding", None)
    snapshot.pop("_inserted", None)
    await conn.execute(
        "INSERT INTO memory_revisions(memory_id,revision,action,snapshot,actor) VALUES($1,$2,$3,$4::jsonb,$5)",
        memory_id, revision, action, json.dumps(clean(snapshot), ensure_ascii=False), actor,
    )


def _validate_enum(value, valid, field):
    if value not in valid:
        raise ValueError(f"invalid_{field}:{value}")
    return value


async def _insert_memory_with_conn(conn, fields):
    digest, tier, mtype, sid, summary, detail, tags, agent, priority, status, importance, confidence, vector, expires_at = fields
    row = await conn.fetchrow(
        f"""INSERT INTO memories(
            tier,type,space_id,summary,detail,content_hash,tags,source_agent,priority,status,
            importance,confidence,embedding,expires_at
        ) VALUES($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10,$11,$12,$13::vector,$14)
        ON CONFLICT(space_id, content_hash) DO UPDATE SET updated_at=now()
        RETURNING {MEMORY_FIELDS}, (xmax = 0) AS _inserted""",
        tier, mtype, sid, summary, detail, digest,
        json.dumps(tags, ensure_ascii=False), agent, priority, status,
        importance, confidence, vector, expires_at,
    )
    if not row["_inserted"]:
        return {"memory": memory_dict(row), "duplicate": True, "mode": "deduplicated"}
    await audit(conn, row["id"], row["revision"], "create", dict(row), agent)
    return {"memory": memory_dict(row), "duplicate": False}


async def add_memory(payload, auth, forced_status=None, conn=None):
    auth.require_write()
    summary = str(payload.get("summary", "")).strip()
    if not summary:
        raise ValueError("summary_required")
    if len(summary) > 20000:
        raise ValueError("summary_too_long")
    detail = payload.get("detail")
    if SENSITIVE.search(summary) or (detail and SENSITIVE.search(str(detail))):
        raise ValueError("sensitive_content_requires_memory_save")

    mtype = _validate_enum(payload.get("type", "fact"), VALID_TYPES, "type")
    tier = _validate_enum(
        payload.get("tier") or ("runtime" if mtype == "profile" else "space"),
        VALID_TIERS,
        "tier",
    )
    priority = _validate_enum(payload.get("priority", "normal"), VALID_PRIORITIES, "priority")
    status = _validate_enum(forced_status or payload.get("status", "active"), VALID_STATUSES, "status")
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space, conn=conn)
    digest = content_hash(summary)

    executor = conn or db.pool()
    existing = await executor.fetchrow(
        f"SELECT {MEMORY_FIELDS} FROM memories WHERE space_id=$1 AND content_hash=$2",
        sid, digest,
    )
    if existing:
        await executor.execute("UPDATE memories SET updated_at=now() WHERE id=$1", existing["id"])
        return {"memory": memory_dict(existing), "duplicate": True, "mode": "deduplicated"}

    vectors = await embed(summary)
    vector = vector_literal(vectors[0]) if vectors else None
    tags = payload.get("tags", [])
    insert_fields = (
        digest, tier, mtype, sid, summary, detail, tags, auth.agent,
        priority, status, unit01(payload.get("importance"), 0.5),
        unit01(payload.get("confidence"), 1.0), vector, payload.get("expires_at"),
    )

    if conn is not None:
        outcome = await _insert_memory_with_conn(conn, insert_fields)
    else:
        async with db.pool().acquire() as pooled_conn, pooled_conn.transaction():
            outcome = await _insert_memory_with_conn(pooled_conn, insert_fields)

    if outcome["duplicate"]:
        return outcome
    return {
        "memory": outcome["memory"],
        "duplicate": False,
        "mode": "semantic" if vectors else "keyword_only",
        "warning": None if vectors else "embedding_not_configured",
    }


async def search_memories(payload, auth):
    query = str(payload.get("query", "")).strip()
    limit = max(1, min(int(payload.get("limit", settings.recall_max_items)), 20))
    space = payload.get("space")
    if space:
        check_space(auth, space)
    vectors = await embed(query) if query else None
    mode = "semantic" if vectors else "keyword_fallback"
    args = []
    where = ["m.status='active'", "(m.expires_at IS NULL OR m.expires_at > now())"]
    if space:
        args.append(space)
        where.append(f"s.name=${len(args)}")
    if payload.get("type"):
        args.append(payload["type"])
        where.append(f"m.type=${len(args)}")
    if payload.get("tier"):
        args.append(payload["tier"])
        where.append(f"m.tier=${len(args)}")
    condition, extra, _ = space_filter(auth, len(args) + 1)
    args.extend(extra)
    where.append(condition)

    if vectors:
        args.append(vector_literal(vectors[0]))
        vec_pos = len(args)
        args.append(settings.recall_candidates)
        cand_limit_pos = len(args)
        args.append(settings.recency_lambda)
        lambda_pos = len(args)
        args.append(limit)
        limit_pos = len(args)
        sql = f"""WITH cand AS (
            SELECT m.id,m.tier,m.type,m.summary,m.source_agent,m.priority,m.updated_at,m.importance,
                   s.name AS space,1-(m.embedding <=> ${vec_pos}::vector) AS sim
            FROM memories m JOIN memory_spaces s ON s.id=m.space_id
            WHERE {' AND '.join(where)} AND m.embedding IS NOT NULL
            ORDER BY m.embedding <=> ${vec_pos}::vector LIMIT ${cand_limit_pos}
        ) SELECT id,tier,type,summary,source_agent,priority,updated_at,space,
                 0.6*sim + 0.2*exp(-(${lambda_pos}::float8)*GREATEST(0,EXTRACT(EPOCH FROM now()-updated_at)/86400.0))
                 + 0.2*importance AS score
          FROM cand ORDER BY score DESC LIMIT ${limit_pos}"""
    else:
        if query:
            terms = [t for t in query.split() if t][:10]
            for term in terms:
                args.append(f"%{term}%")
                qpos = len(args)
                where.append(f"(m.summary ILIKE ${qpos} OR COALESCE(m.detail, '') ILIKE ${qpos})")
        args.append(limit)
        limit_pos = len(args)
        sql = f"""SELECT m.id,m.tier,m.type,m.summary,m.source_agent,m.priority,m.updated_at,
                         s.name AS space,NULL::real AS score
                  FROM memories m JOIN memory_spaces s ON s.id=m.space_id
                  WHERE {' AND '.join(where)}
                  ORDER BY m.updated_at DESC LIMIT ${limit_pos}"""
    rows = await db.fetch(sql, *args)
    items = clean([dict(r) for r in rows])
    items, truncated, estimated_tokens = apply_token_budget(items, settings.recall_max_tokens)
    await log_read(auth, "memory_search", space, query, len(items))
    return {
        "items": items,
        "mode": mode,
        "truncated": truncated,
        "estimated_tokens": estimated_tokens,
        "warning": None if vectors else "embedding_not_configured; keyword/recency fallback only",
    }


async def get_profile(payload, auth):
    condition, extra, _ = space_filter(auth, 1)
    fields = ",".join("m." + field for field in MEMORY_FIELDS.split(","))
    rows = await db.fetch(
        f"""SELECT {fields}, s.name AS space_name
            FROM memories m JOIN memory_spaces s ON s.id=m.space_id
            WHERE m.type='profile' AND m.status='active' AND {condition}
            ORDER BY m.updated_at DESC LIMIT 50""",
        *extra,
    )
    return {"items": [memory_dict(r) for r in rows]}


async def health():
    version = await db.fetchval("SELECT version()")
    ext = await db.fetchval("SELECT COUNT(*) FROM pg_extension WHERE extname='vector'")
    return {
        "status": "ok",
        "postgres": version.split()[1],
        "pgvector": bool(ext),
        "embedding_configured": embedding_configured(),
    }


def chunks(text, size=1200):
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    result, current = [], ""
    for paragraph in paragraphs:
        while len(paragraph) > size:
            if current:
                result.append(current)
                current = ""
            result.append(paragraph[:size])
            paragraph = paragraph[size:]
        if len(current) + len(paragraph) + 2 > size and current:
            result.append(current)
            current = paragraph
        else:
            current = (current + "\n\n" + paragraph).strip()
    if current:
        result.append(current)
    return result or [text]


async def add_document(payload, auth):
    auth.require_write()
    title = str(payload.get("title", "")).strip()
    content = str(payload.get("content", "")).strip()
    if not title or not content:
        raise ValueError("title_and_content_required")
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space)
    parts = chunks(content)
    vectors = await embed(parts)
    async with db.pool().acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "INSERT INTO documents(space_id,title,summary,content,source_agent) VALUES($1,$2,$3,$4,$5) RETURNING id,revision",
            sid, title, payload.get("summary", content[:300]), content, auth.agent,
        )
        for index, part in enumerate(parts):
            vector = vector_literal(vectors[index]) if vectors else None
            await conn.execute(
                "INSERT INTO document_chunks(document_id,seq,content,embedding) VALUES($1,$2,$3,$4::vector)",
                row["id"], index, part, vector,
            )
    return {
        "document_id": row["id"], "revision": row["revision"], "chunks": len(parts),
        "mode": "semantic" if vectors else "keyword_only",
        "warning": None if vectors else "embedding_not_configured",
    }


async def search_documents(payload, auth):
    query = str(payload.get("query", "")).strip()
    if not query:
        raise ValueError("query_required")
    limit = max(1, min(int(payload.get("limit", 5)), 10))
    args = []
    where = ["d.status='active'"]
    condition, extra, _ = space_filter(auth, 1)
    args.extend(extra)
    where.append(condition)
    vectors = await embed(query)
    if vectors:
        args.append(vector_literal(vectors[0]))
        vpos = len(args)
        args.append(limit)
        lpos = len(args)
        sql = f"""SELECT d.id AS document_id,d.title,d.revision,c.id AS chunk_id,c.seq,
                         left(c.content,500) AS excerpt,1-(c.embedding <=> ${vpos}::vector) AS score
                  FROM document_chunks c JOIN documents d ON d.id=c.document_id
                  JOIN memory_spaces s ON s.id=d.space_id
                  WHERE {' AND '.join(where)} AND c.embedding IS NOT NULL
                  ORDER BY c.embedding <=> ${vpos}::vector LIMIT ${lpos}"""
    else:
        terms = [t for t in query.split() if t][:10]
        for term in terms:
            args.append(f"%{term}%")
            qpos = len(args)
            where.append(f"(d.title ILIKE ${qpos} OR c.content ILIKE ${qpos})")
        args.append(limit)
        lpos = len(args)
        sql = f"""SELECT d.id AS document_id,d.title,d.revision,c.id AS chunk_id,c.seq,
                         left(c.content,500) AS excerpt,NULL::real AS score
                  FROM document_chunks c JOIN documents d ON d.id=c.document_id
                  JOIN memory_spaces s ON s.id=d.space_id
                  WHERE {' AND '.join(where)}
                  ORDER BY d.updated_at DESC,c.seq LIMIT ${lpos}"""
    rows = await db.fetch(sql, *args)
    await log_read(auth, "doc_search", None, query, len(rows))
    return {
        "items": clean([dict(r) for r in rows]),
        "mode": "semantic" if vectors else "keyword_fallback",
        "warning": None if vectors else "embedding_not_configured",
    }


async def read_document(payload, auth):
    document_id = int(payload["document_id"])
    row = await db.fetchrow(
        """SELECT d.id,d.title,d.summary,d.content,d.revision,s.name AS space
           FROM documents d JOIN memory_spaces s ON s.id=d.space_id
           WHERE d.id=$1 AND d.status='active'""",
        document_id,
    )
    if not row:
        raise ValueError("document_not_found")
    check_space(auth, row["space"])
    await log_read(auth, "doc_read", row["space"], f"document:{document_id}", 1)
    if payload.get("chunk_seq") is not None:
        chunk = await db.fetchrow(
            "SELECT content FROM document_chunks WHERE document_id=$1 AND seq=$2",
            document_id, int(payload["chunk_seq"]),
        )
        if not chunk:
            raise ValueError("chunk_not_found")
        return {
            "document_id": document_id, "title": row["title"],
            "chunk_seq": payload["chunk_seq"], "content": chunk["content"],
        }
    return clean(dict(row))


def fit_entries(rows, max_bytes):
    accepted, overflow, used = [], [], 0
    for row in rows:
        item = memory_dict(row)
        size = len((item["summary"] + "\n").encode())
        if used + size <= max_bytes:
            accepted.append(item)
            used += size
        else:
            overflow.append(item["id"])
    return accepted, overflow, used


async def get_view(payload, auth):
    condition, extra, _ = space_filter(auth, 1)
    fields = ",".join("m." + field for field in MEMORY_FIELDS.split(","))
    rows = await db.fetch(
        f"""SELECT {fields}, s.name AS space_name
            FROM memories m JOIN memory_spaces s ON s.id=m.space_id
            WHERE m.tier='runtime' AND m.status='active' AND {condition}
            ORDER BY CASE m.priority WHEN 'critical' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, m.updated_at DESC""",
        *extra,
    )
    profiles = [r for r in rows if r["type"] == "profile"]
    working = [r for r in rows if r["type"] != "profile"]
    user_items, user_overflow, user_bytes = fit_entries(profiles, settings.runtime_user_max_bytes)
    work_items, work_overflow, work_bytes = fit_entries(working, settings.runtime_memory_max_bytes)
    user_md = "# User Profile\n" + "\n".join(f"- {x['summary']}" for x in user_items)
    memory_md = "# Working Memory\n" + "\n".join(f"- [{x['priority']}] {x['summary']}" for x in work_items)
    spaces = await db.fetch("SELECT name FROM memory_spaces ORDER BY name")
    readable = [r["name"] for r in spaces if auth.can_read_space(r["name"])]
    writable = [] if auth.read_only else readable
    snapshot = {
        "user_md": user_md, "memory_md": memory_md,
        "revision": max([r["revision"] for r in rows] or [0]),
        "overflow": user_overflow + work_overflow,
        "used_bytes": {"user": user_bytes, "working": work_bytes},
    }
    searchable = {"document_sets": readable, "memory_spaces": readable}
    write_scope = {"memory_spaces": writable, "runtime": [] if auth.read_only else ["working_memory"]}
    budget = {
        "runtime_user_max_bytes": settings.runtime_user_max_bytes,
        "runtime_memory_max_bytes": settings.runtime_memory_max_bytes,
        "recall_max_tokens": settings.recall_max_tokens,
    }
    digest = hashlib.sha256(
        json.dumps(clean([snapshot, searchable, write_scope, budget]), sort_keys=True).encode()
    ).hexdigest()
    row = await db.fetchrow(
        """INSERT INTO view_revisions(agent,task,project,content_hash,runtime_snapshot,searchable,writable,budget)
           VALUES($1,$2,$3,$4,$5::jsonb,$6::jsonb,$7::jsonb,$8::jsonb)
           ON CONFLICT(agent,content_hash) DO UPDATE SET agent=EXCLUDED.agent
           RETURNING id""",
        auth.agent, payload.get("task"), payload.get("project"), digest,
        json.dumps(snapshot, ensure_ascii=False), json.dumps(searchable),
        json.dumps(write_scope), json.dumps(budget),
    )
    await log_read(auth, "context_get_view", None, payload.get("task"), len(rows))
    return {
        "view_revision": row["id"], "runtime": snapshot, "searchable": searchable,
        "writable": write_scope, "budget": budget,
    }


async def save_turn_receipt(payload, auth):
    """Close the turn. The server fills reads/writes from its own logs since the agent's
    previous receipt, so a client that passes empty fields still gets a truthful receipt."""
    view_revision = payload.get("view_revision")
    session_id = payload.get("session_id")
    since = await db.fetchval("SELECT max(created_at) FROM turn_receipts WHERE agent=$1", auth.agent)

    if since is None:
        read_rows = await db.fetch(
            "SELECT tool,space,query,count(*)::int AS n FROM read_log WHERE agent=$1 GROUP BY tool,space,query ORDER BY min(id)",
            auth.agent,
        )
        receipt_rows = await db.fetch(
            "SELECT receipt_id,memory_id,review_id,route,reason,mode FROM save_receipts WHERE agent=$1 ORDER BY id",
            auth.agent,
        )
        view_id = await db.fetchval("SELECT max(id) FROM view_revisions WHERE agent=$1", auth.agent)
    else:
        read_rows = await db.fetch(
            "SELECT tool,space,query,count(*)::int AS n FROM read_log WHERE agent=$1 AND created_at>$2 GROUP BY tool,space,query ORDER BY min(id)",
            auth.agent, since,
        )
        receipt_rows = await db.fetch(
            "SELECT receipt_id,memory_id,review_id,route,reason,mode FROM save_receipts WHERE agent=$1 AND created_at>$2 ORDER BY id",
            auth.agent, since,
        )
        view_id = await db.fetchval(
            "SELECT max(id) FROM view_revisions WHERE agent=$1 AND created_at>$2", auth.agent, since,
        )

    reads = dict(payload.get("reads") or {})
    for r in read_rows:
        reads.setdefault(r["tool"], []).append(
            {"space": r["space"], "query": r["query"], "count": r["n"]}
        )
    writes = dict(payload.get("writes") or {})
    receipts = list(payload.get("save_receipts") or [])
    for r in receipt_rows:
        entry = {"receipt_id": r["receipt_id"], "route": r["route"], "reason": r["reason"], "mode": r["mode"]}
        if r["memory_id"]:
            entry["memory_id"] = r["memory_id"]
            writes.setdefault("memory_save", []).append(entry)
        else:
            writes.setdefault("review", []).append(entry)
        if r["receipt_id"] not in receipts:
            receipts.append(r["receipt_id"])
    if view_revision is None and reads.get("context_get_view") and view_id:
        view_revision = view_id

    row = await db.fetchrow(
        """INSERT INTO turn_receipts(view_revision,agent,session_id,reads,writes,skills_used,save_receipts)
           VALUES($1,$2,$3,$4::jsonb,$5::jsonb,$6::jsonb,$7::jsonb) RETURNING id,created_at""",
        view_revision, auth.agent, session_id,
        json.dumps(reads, ensure_ascii=False), json.dumps(writes, ensure_ascii=False),
        json.dumps(payload.get("skills_used", [])), json.dumps(receipts),
    )
    return clean(dict(row))


async def list_turn_receipts(payload, auth):
    limit = max(1, min(int(payload.get("limit", 20)), 100))
    rows = await db.fetch(
        "SELECT * FROM turn_receipts WHERE agent=$1 ORDER BY id DESC LIMIT $2", auth.agent, limit
    )
    return {"items": clean([dict(r) for r in rows])}
