import json

from . import db
from .core import assert_memory_access, check_space, clean, search_memories, space_filter, space_id
from .llm import chat_json, llm_configured
from .security import require_admin


async def ensure_entity(name, sid, entity_type=""):
    entity_type = (entity_type or "").strip()
    if not entity_type:
        existing = await db.fetchrow(
            "SELECT id,space_id,name,type FROM entities WHERE space_id=$1 AND name=$2 ORDER BY id LIMIT 1",
            sid, name,
        )
        if existing:
            return dict(existing)
    row = await db.fetchrow(
        """INSERT INTO entities(space_id,name,type) VALUES($1,$2,$3)
           ON CONFLICT(space_id,name,type) DO UPDATE SET name=EXCLUDED.name
           RETURNING id,space_id,name,type""",
        sid, name, entity_type,
    )
    return dict(row)


async def add_entity(payload, auth):
    auth.require_write()
    name = str(payload.get("name", "")).strip()
    if not name:
        raise ValueError("entity_name_required")
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space)
    return {"entity": clean(await ensure_entity(name, sid, payload.get("type", "")))}


async def link_memory_entity(payload, auth):
    auth.require_write()
    memory_id = int(payload["memory_id"])
    mem_space = await assert_memory_access(memory_id, auth)
    entity_name = str(payload["entity"]).strip()
    if not entity_name:
        raise ValueError("entity_name_required")
    entity = await ensure_entity(entity_name, mem_space["space_id"], payload.get("entity_type", ""))
    relation = payload.get("relation", "mentions")
    await db.execute(
        "INSERT INTO memory_entities(memory_id,entity_id,relation) VALUES($1,$2,$3) ON CONFLICT DO NOTHING",
        memory_id, entity["id"], relation,
    )
    return {"memory_id": memory_id, "entity": clean(entity), "relation": relation}


async def relate_entities(payload, auth):
    auth.require_write()
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space)
    memory_id = payload.get("memory_id")
    if memory_id is not None:
        mem_space = await assert_memory_access(int(memory_id), auth)
        if mem_space["space_id"] != sid:
            raise ValueError("memory_space_mismatch")
        memory_id = int(memory_id)
    src_name = str(payload["src"]).strip()
    dst_name = str(payload["dst"]).strip()
    if not src_name or not dst_name:
        raise ValueError("entity_name_required")
    src = await ensure_entity(src_name, sid, payload.get("src_type", ""))
    dst = await ensure_entity(dst_name, sid, payload.get("dst_type", ""))
    relation = payload.get("relation", "related_to")
    await db.execute(
        """INSERT INTO entity_relations(src_entity_id,dst_entity_id,relation,memory_id,space_id)
           VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING""",
        src["id"], dst["id"], relation, memory_id, sid,
    )
    return {"src": clean(src), "dst": clean(dst), "relation": relation, "space": space}


async def explore_entity(payload, auth):
    name = str(payload.get("entity") or payload.get("name") or "").strip()
    space = payload.get("space")
    if space:
        check_space(auth, space)
    args = [name]
    where = ["e.name=$1"]
    if space:
        args.append(space)
        where.append(f"s.name=${len(args)}")
    condition, extra, _ = space_filter(auth, len(args) + 1)
    args.extend(extra)
    where.append(condition)

    rows = await db.fetch(
        f"""SELECT e.id,e.name,e.type,s.name AS space
            FROM entities e JOIN memory_spaces s ON s.id=e.space_id
            WHERE {' AND '.join(where)}""",
        *args,
    )
    if not rows:
        return {"entity": None, "memories": [], "related_entities": []}

    entity_ids = [r["id"] for r in rows]
    direct = await db.fetch(
        """SELECT DISTINCT m.id,m.type,m.summary,m.updated_at,s.name AS space_name,0 AS hop
           FROM memories m JOIN memory_entities me ON me.memory_id=m.id
           JOIN memory_spaces s ON s.id=m.space_id
           WHERE me.entity_id=ANY($1::bigint[]) AND m.status='active'""",
        entity_ids,
    )
    rel_cond, rel_extra, _ = space_filter(auth, 2)
    related = await db.fetch(
        f"""SELECT DISTINCT e.id,e.name,e.type,er.relation,s.name AS space
            FROM entities e
            JOIN memory_spaces s ON s.id=e.space_id
            JOIN entity_relations er ON (e.id=er.dst_entity_id AND er.src_entity_id=ANY($1::bigint[]))
                                     OR (e.id=er.src_entity_id AND er.dst_entity_id=ANY($1::bigint[]))
            WHERE {rel_cond}""",
        entity_ids,
        *rel_extra,
    )
    related_ids = [r["id"] for r in related]
    one_hop = []
    if related_ids:
        one_hop = await db.fetch(
            """SELECT DISTINCT m.id,m.type,m.summary,m.updated_at,s.name AS space_name,1 AS hop
               FROM memories m JOIN memory_entities me ON me.memory_id=m.id
               JOIN memory_spaces s ON s.id=m.space_id
               WHERE me.entity_id=ANY($1::bigint[]) AND m.status='active'""",
            related_ids,
        )
    seen, memories = set(), []
    for row in list(direct) + list(one_hop):
        if row["id"] not in seen and auth.can_read_space(row["space_name"]):
            seen.add(row["id"])
            memories.append(clean(dict(row)))
    return {
        "entity": clean([dict(r) for r in rows]),
        "related_entities": clean([dict(r) for r in related]),
        "memories": memories,
        "max_hop": 1,
    }


async def ask_memory(payload, auth):
    recalled = await search_memories(payload, auth)
    items = recalled["items"]
    if not llm_configured():
        return {
            "answer": None, "memory_ids": [], "evidence": items,
            "warning": "llm_not_configured; evidence returned without generated answer",
        }
    context = [{"id": x["id"], "summary": x["summary"], "updated_at": x["updated_at"]} for x in items]
    result = await chat_json(
        "Answer only from supplied memories. Return JSON {answer:string,memory_ids:integer[]}. "
        "Every key conclusion must be supported by the cited IDs. If evidence is insufficient, say so and cite nothing.",
        json.dumps({"question": payload.get("query"), "memories": context}, ensure_ascii=False),
    )
    valid = {x["id"] for x in items}
    citations = []
    for raw_id in result.get("memory_ids", []):
        try:
            mid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if mid in valid and mid not in citations:
            citations.append(mid)
    return {
        "answer": result.get("answer"),
        "memory_ids": citations,
        "evidence": items,
        "warning": None if citations else "no_valid_citations",
    }


async def run_consolidation(payload, auth):
    require_admin(auth)
    created = []
    duplicates = await db.fetch(
        """SELECT m1.id AS first_id,m2.id AS second_id,
                  1-(m1.embedding <=> m2.embedding) AS sim
           FROM memories m1 JOIN memories m2 ON m1.id<m2.id AND m1.space_id=m2.space_id
           WHERE m1.status='active' AND m2.status='active'
             AND m1.embedding IS NOT NULL AND m2.embedding IS NOT NULL
             AND 1-(m1.embedding <=> m2.embedding) > 0.97
           LIMIT 20"""
    )
    for row in duplicates:
        exists = await db.fetchval(
            """SELECT COUNT(*) FROM review_items WHERE kind='duplicate_candidate' AND status='pending'
               AND payload->>'first_id'=$1 AND payload->>'second_id'=$2""",
            str(row["first_id"]), str(row["second_id"]),
        )
        if not exists:
            created_row = await db.fetchrow(
                "INSERT INTO review_items(kind,payload,actor) VALUES('duplicate_candidate',$1::jsonb,$2) RETURNING id",
                json.dumps(clean(dict(row))), auth.agent,
            )
            created.append(created_row["id"])
    stale = await db.fetch(
        """SELECT id FROM memories WHERE status='active' AND importance<0.3
           AND updated_at<now()-interval '90 days' LIMIT 20"""
    )
    for row in stale:
        exists = await db.fetchval(
            "SELECT COUNT(*) FROM review_items WHERE kind='archive_candidate' AND status='pending' AND memory_id=$1",
            row["id"],
        )
        if not exists:
            created_row = await db.fetchrow(
                "INSERT INTO review_items(kind,memory_id,payload,actor) VALUES('archive_candidate',$1,'{}',$2) RETURNING id",
                row["id"], auth.agent,
            )
            created.append(created_row["id"])
    run = await db.fetchrow(
        "INSERT INTO consolidation_runs(kind,status,summary) VALUES('scheduled','completed',$1::jsonb) RETURNING id,created_at",
        json.dumps({"review_items_created": created}),
    )
    return {"run": clean(dict(run)), "review_items_created": created}
