import json
import uuid

import asyncpg

from . import db
from .core import (
    MEMORY_FIELDS,
    SENSITIVE,
    add_memory,
    assert_memory_access,
    audit,
    check_space,
    clean,
    content_hash,
    get_view,
    j,
    memory_dict,
    space_id,
    unit01,
)
from .embeddings import embed, vector_literal
from .llm import chat_json, llm_configured, redact
from .security import require_admin


async def create_review(kind, payload, memory_id=None, actor="system"):
    row = await db.fetchrow(
        "INSERT INTO review_items(kind,memory_id,payload,actor) VALUES($1,$2,$3::jsonb,$4) RETURNING id,kind,status",
        kind, memory_id, json.dumps(clean(payload), ensure_ascii=False), actor,
    )
    return dict(row)


async def create_receipt(agent, memory_id, review_id, route, reason, mode):
    receipt_id = "sr_" + uuid.uuid4().hex
    await db.execute(
        """INSERT INTO save_receipts(receipt_id,agent,memory_id,review_id,route,reason,mode)
           VALUES($1,$2,$3,$4,$5,$6,$7)""",
        receipt_id, agent, memory_id, review_id, route, reason, mode,
    )
    return receipt_id


async def conflict_candidates(summary, space, limit=3):
    """Return the nearest active memories in the same space; the true conflict is not always the nearest one."""
    vectors = await embed(summary)
    if not vectors:
        return []
    rows = await db.fetch(
        """SELECT m.id,m.summary,1-(m.embedding <=> $1::vector) AS sim
           FROM memories m JOIN memory_spaces s ON s.id=m.space_id
           WHERE m.status='active' AND s.name=$2 AND m.embedding IS NOT NULL
           ORDER BY m.embedding <=> $1::vector LIMIT $3""",
        vector_literal(vectors[0]), space, limit,
    )
    return [dict(r) for r in rows if r["sim"] >= 0.90]


async def judge_conflict(candidates, summary):
    if not candidates:
        return None, "no_conflict_detected"
    if not llm_configured():
        return None, "no_auto_conflict_judgment"
    for candidate in candidates:
        judged = await chat_json(
            "Return JSON {conflict:boolean,reason:string}. Conflict means the two statements cannot both be currently true. "
            "Mere similarity, extra detail, or statements about different times are not conflict.",
            json.dumps({"old": candidate["summary"], "new": summary}, ensure_ascii=False),
        )
        if judged.get("conflict"):
            return candidate, judged.get("reason", "semantic_conflict")
    return None, "no_conflict_detected"


async def memory_save(payload, auth):
    auth.require_write()
    content = str(payload.get("content") or payload.get("summary") or "").strip()
    if not content:
        raise ValueError("content_required")
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space)

    if SENSITIVE.search(content):
        review = await create_review("sensitive_content", {"redacted": redact(content), "space": space}, actor=auth.agent)
        receipt = await create_receipt(auth.agent, None, review["id"], "review", "sensitive_content_requires_confirmation", "blocked")
        return {"status": "pending", "review": clean(review), "receipt_id": receipt}

    distilled = payload.get("distilled", False)
    if llm_configured() and not distilled:
        extracted = await chat_json(
            "You distill agent memories. Return JSON only. Never invent facts. "
            "Schema: {summary:string,type:profile|fact|decision|episode|procedure,"
            "tier:runtime|space,tags:string[],importance:number,confidence:number}. "
            "importance and confidence are numbers between 0 and 1. "
            "Runtime is only for durable preferences or facts needed every turn; most facts use space.",
            content,
        )
        summary = str(extracted.get("summary", "")).strip()
        if not summary:
            raise ValueError("llm_empty_summary")
        candidate = {
            "summary": summary,
            "detail": redact(content),
            "type": extracted.get("type", payload.get("type", "fact")),
            "tier": extracted.get("tier", payload.get("tier", "space")),
            "tags": extracted.get("tags", payload.get("tags", [])),
            "importance": unit01(extracted.get("importance"), unit01(payload.get("importance"), 0.5)),
            "confidence": unit01(extracted.get("confidence"), 0.8),
            "space": space,
            "priority": payload.get("priority", "normal"),
        }
        mode = "llm_distilled"
    elif distilled or len(content) <= 300:
        candidate = {
            "summary": content,
            "detail": payload.get("detail"),
            "type": payload.get("type", "fact"),
            "tier": payload.get("tier", "space"),
            "space": space,
            "tags": payload.get("tags", []),
            "priority": payload.get("priority", "normal"),
            "importance": unit01(payload.get("importance"), 0.5),
            "confidence": unit01(payload.get("confidence"), 1.0 if distilled else 0.7),
        }
        mode = "manual_distilled" if distilled else "short_explicit"
    else:
        review = await create_review(
            "distillation_pending", {"content": redact(content), "requested": payload, "space": space}, actor=auth.agent
        )
        receipt = await create_receipt(auth.agent, None, review["id"], "review", "llm_not_configured_for_distillation", "pending")
        return {"status": "pending", "review": clean(review), "receipt_id": receipt}

    digest = content_hash(candidate["summary"])
    existing = await db.fetchrow(
        "SELECT id FROM memories WHERE space_id=$1 AND content_hash=$2", sid, digest
    )
    if existing:
        receipt = await create_receipt(auth.agent, existing["id"], None, "existing", "exact_duplicate", mode)
        return {"status": "duplicate", "memory_id": existing["id"], "receipt_id": receipt}

    conflict, reason = await judge_conflict(
        await conflict_candidates(candidate["summary"], space), candidate["summary"]
    )
    is_conflict = conflict is not None

    result = await add_memory(candidate, auth, forced_status="frozen" if is_conflict else "active")
    memory = result["memory"]
    if result.get("duplicate"):
        receipt = await create_receipt(auth.agent, memory["id"], None, "existing", "exact_duplicate", mode)
        return {"status": "duplicate", "memory_id": memory["id"], "receipt_id": receipt}

    review = None
    route = f"{memory['tier']}:{space}"
    if is_conflict:
        review = await create_review(
            "memory_conflict",
            {"old_memory_id": conflict["id"], "new_memory_id": memory["id"], "reason": reason},
            memory_id=memory["id"], actor=auth.agent,
        )
        route = "review:memory_conflict"
    receipt = await create_receipt(auth.agent, memory["id"], review["id"] if review else None, route, reason, mode)
    return {
        "status": "frozen" if is_conflict else "saved",
        "memory": memory,
        "review": clean(review),
        "receipt_id": receipt,
        "mode": mode,
    }


async def list_reviews(payload, auth):
    require_admin(auth)
    status = payload.get("status", "pending")
    limit = max(1, min(int(payload.get("limit", 50)), 100))
    rows = await db.fetch(
        "SELECT * FROM review_items WHERE status=$1 ORDER BY id DESC LIMIT $2", status, limit
    )
    return {"items": clean([dict(r) for r in rows])}


async def change_memory_status(conn, memory_id, status, actor, action, tier=None):
    row = await conn.fetchrow(
        f"""UPDATE memories SET status=$2,tier=COALESCE($3,tier),revision=revision+1,updated_at=now()
            WHERE id=$1 RETURNING {MEMORY_FIELDS}""",
        memory_id, status, tier,
    )
    if not row:
        raise ValueError("memory_not_found")
    await audit(conn, memory_id, row["revision"], action, dict(row), actor)
    return row


async def resolve_review(payload, auth):
    require_admin(auth)
    review_id = int(payload["review_id"])
    action = payload["action"]
    review = await db.fetchrow("SELECT * FROM review_items WHERE id=$1 AND status='pending'", review_id)
    if not review:
        raise ValueError("pending_review_not_found")
    data = j(review["payload"], {})
    merged = None
    review_status = "rejected" if action in ("reject", "keep") else "resolved"

    async with db.pool().acquire() as conn, conn.transaction():
        if review["kind"] == "memory_conflict":
            old_id, new_id = data["old_memory_id"], data["new_memory_id"]
            if action == "adopt_new":
                await change_memory_status(conn, old_id, "archived", auth.agent, "conflict_old_archived")
                await change_memory_status(conn, new_id, "active", auth.agent, "conflict_new_adopted")
            elif action == "keep_old":
                await change_memory_status(conn, new_id, "archived", auth.agent, "conflict_new_rejected")
            elif action == "merge":
                summary = str(payload.get("merged_summary", "")).strip()
                if not summary:
                    raise ValueError("merged_summary_required")
                old = await conn.fetchrow(
                    "SELECT m.type, s.name AS space FROM memories m JOIN memory_spaces s ON s.id=m.space_id WHERE m.id=$1",
                    old_id,
                )
                if not old:
                    raise ValueError("memory_not_found")
                await change_memory_status(conn, old_id, "archived", auth.agent, "conflict_old_merged")
                await change_memory_status(conn, new_id, "archived", auth.agent, "conflict_new_merged")
                merged = await add_memory(
                    {"summary": summary, "type": old["type"], "space": old["space"]}, auth, conn=conn
                )
            else:
                raise ValueError("unsupported_conflict_resolution")
        elif review["kind"] == "duplicate_candidate":
            first_id, second_id = data["first_id"], data["second_id"]
            if action == "keep_first":
                await change_memory_status(conn, second_id, "archived", auth.agent, "duplicate_second_archived")
            elif action == "keep_second":
                await change_memory_status(conn, first_id, "archived", auth.agent, "duplicate_first_archived")
            elif action == "merge":
                summary = str(payload.get("merged_summary", "")).strip()
                if not summary:
                    raise ValueError("merged_summary_required")
                first = await conn.fetchrow(
                    "SELECT m.type, s.name AS space FROM memories m JOIN memory_spaces s ON s.id=m.space_id WHERE m.id=$1",
                    first_id,
                )
                if not first:
                    raise ValueError("memory_not_found")
                await change_memory_status(conn, first_id, "archived", auth.agent, "duplicate_first_merged")
                await change_memory_status(conn, second_id, "archived", auth.agent, "duplicate_second_merged")
                merged = await add_memory(
                    {"summary": summary, "type": first["type"], "space": first["space"]}, auth, conn=conn
                )
            elif action in ("resolve", "reject"):
                pass
            else:
                raise ValueError("unsupported_duplicate_resolution")
        elif review["kind"] == "archive_candidate":
            if action in ("archive", "resolve"):
                if review["memory_id"] is None:
                    raise ValueError("memory_not_found")
                await change_memory_status(conn, review["memory_id"], "archived", auth.agent, "consolidation_archived")
            elif action in ("keep", "reject"):
                pass
            else:
                raise ValueError("unsupported_archive_resolution")
        elif action in ("resolve", "reject"):
            pass
        else:
            raise ValueError("unsupported_review_action")

        await conn.execute(
            "UPDATE review_items SET status=$2,resolution=$3,actor=$4,resolved_at=now() WHERE id=$1",
            review_id, review_status, action, auth.agent,
        )
    return {
        "review_id": review_id,
        "status": review_status,
        "resolution": action,
        "merged_memory_id": merged["memory"]["id"] if merged else None,
    }


async def update_memory(payload, auth):
    auth.require_write()
    memory_id = int(payload["memory_id"])
    await assert_memory_access(memory_id, auth)
    summary = str(payload["summary"]).strip()
    if not summary:
        raise ValueError("summary_required")
    if len(summary) > 20000:
        raise ValueError("summary_too_long")
    if SENSITIVE.search(summary):
        raise ValueError("sensitive_content_not_allowed")
    vectors = await embed(summary)
    try:
        async with db.pool().acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"""UPDATE memories SET summary=$2,content_hash=$3,embedding=$4::vector,
                           revision=revision+1,updated_at=now()
                    WHERE id=$1 RETURNING {MEMORY_FIELDS}""",
                memory_id, summary, content_hash(summary),
                vector_literal(vectors[0]) if vectors else None,
            )
            if not row:
                raise ValueError("memory_not_found")
            await audit(conn, memory_id, row["revision"], "update", dict(row), auth.agent)
    except asyncpg.exceptions.UniqueViolationError as exc:
        raise ValueError("duplicate_memory_in_space") from exc
    return {"memory": memory_dict(row), "warning": None if vectors else "embedding_not_configured"}


async def forget_memory(payload, auth):
    auth.require_write()
    memory_id = int(payload["memory_id"])
    await assert_memory_access(memory_id, auth)
    async with db.pool().acquire() as conn, conn.transaction():
        row = await change_memory_status(conn, memory_id, "deleted", auth.agent, "forget")
    return {"memory": memory_dict(row)}


async def archive_runtime(payload, auth):
    auth.require_write()
    view = await get_view(payload, auth)
    overflow = view["runtime"]["overflow"]
    if payload.get("memory_ids"):
        overflow = [int(x) for x in payload["memory_ids"]]
    archived = []
    async with db.pool().acquire() as conn, conn.transaction():
        for memory_id in overflow:
            row = await conn.fetchrow(
                """SELECT m.priority,m.tier,s.name AS space FROM memories m
                   JOIN memory_spaces s ON s.id=m.space_id WHERE m.id=$1""",
                memory_id,
            )
            if not row:
                raise ValueError("memory_not_found")
            check_space(auth, row["space"])
            if row["tier"] == "runtime" and row["priority"] != "critical":
                changed = await change_memory_status(conn, memory_id, "active", auth.agent, "runtime_archive", "space")
                archived.append(changed["id"])
    return {"archived": archived, "remaining_overflow": sorted(set(overflow) - set(archived))}
