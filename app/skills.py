import hashlib
import json

import asyncpg

from . import db
from .core import check_space, clean, space_filter, space_id
from .llm import LLMNotConfigured, chat_json, llm_configured, redact
from .security import require_admin


def _score100(value) -> float:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(100.0, x))


async def assert_skill_access(skill_id: int, auth):
    row = await db.fetchrow(
        """SELECT s.id, s.name, s.space_id, s.current_version_id, sp.name AS space
           FROM skills s JOIN memory_spaces sp ON sp.id=s.space_id
           WHERE s.id=$1""",
        skill_id,
    )
    if not row:
        raise ValueError("skill_not_found")
    check_space(auth, row["space"])
    return dict(row)


async def create_skill(payload, auth):
    auth.require_write()
    name = str(payload["name"]).strip()
    content = str(payload["content"]).strip()
    if not name or not content:
        raise ValueError("name_and_content_required")
    space = payload.get("space") or "shared:general"
    check_space(auth, space)
    sid = await space_id(space)
    try:
        async with db.pool().acquire() as conn, conn.transaction():
            skill = await conn.fetchrow(
                "INSERT INTO skills(space_id,name,description) VALUES($1,$2,$3) RETURNING id,name,description",
                sid, name, payload.get("description", ""),
            )
            version = await conn.fetchrow(
                "INSERT INTO skill_versions(skill_id,version,content,status) VALUES($1,1,$2,'current') RETURNING id,version",
                skill["id"], content,
            )
            await conn.execute("UPDATE skills SET current_version_id=$1 WHERE id=$2", version["id"], skill["id"])
    except asyncpg.exceptions.UniqueViolationError as exc:
        raise ValueError("skill_already_exists") from exc
    return {
        "skill_id": skill["id"],
        "name": skill["name"],
        "space": space,
        "current_version_id": version["id"],
        "version": 1,
    }


async def add_skill_case(payload, auth):
    auth.require_write()
    skill_id = int(payload["skill_id"])
    await assert_skill_access(skill_id, auth)
    name = str(payload["name"]).strip()
    case_input = str(payload["input"]).strip()
    expected = str(payload["expected"]).strip()
    if not name or not case_input or not expected:
        raise ValueError("case_fields_required")
    row = await db.fetchrow(
        "INSERT INTO skill_cases(skill_id,name,input,expected) VALUES($1,$2,$3,$4) RETURNING id,name",
        skill_id, name, case_input, expected,
    )
    return clean(dict(row))


async def list_skills(payload, auth):
    condition, extra, _ = space_filter(auth, 1, alias="sp")
    rows = await db.fetch(
        f"""SELECT s.id,s.name,s.description,s.status,s.current_version_id,sp.name AS space,v.version,v.content
            FROM skills s
            JOIN memory_spaces sp ON sp.id=s.space_id
            LEFT JOIN skill_versions v ON v.id=s.current_version_id
            WHERE {condition}
            ORDER BY sp.name, s.name""",
        *extra,
    )
    return {"items": clean([dict(r) for r in rows])}


async def suggest_skill(payload, auth):
    auth.require_write()
    if not llm_configured():
        raise LLMNotConfigured("llm_not_configured")
    skill_id = int(payload["skill_id"])
    await assert_skill_access(skill_id, auth)
    material = redact(str(payload["review_material"]))
    current = await db.fetchrow(
        """SELECT v.id,v.content FROM skills s JOIN skill_versions v ON v.id=s.current_version_id
           WHERE s.id=$1""",
        skill_id,
    )
    if not current:
        raise ValueError("skill_not_found")
    result = await chat_json(
        "Improve an Agent skill from review material. Return JSON only: "
        "{suggestion:string,rationale:string,evidence:string[],draft_content:string}. "
        "Each evidence item must be an exact quote copied from the review material. "
        "draft_content must be a complete SKILL.md, not a diff. Do not invent corrections absent from evidence.",
        json.dumps({"current_skill": current["content"], "review_material": material}, ensure_ascii=False),
    )
    evidence = [str(x) for x in result.get("evidence", []) if str(x).strip()]
    if not evidence or not any(x in material for x in evidence):
        raise ValueError("evidence_not_grounded")
    draft = str(result.get("draft_content", "")).strip()
    if not draft:
        raise ValueError("empty_skill_draft")
    async with db.pool().acquire() as conn, conn.transaction():
        version = await conn.fetchval(
            "SELECT COALESCE(MAX(version),0)+1 FROM skill_versions WHERE skill_id=$1", skill_id
        )
        draft_row = await conn.fetchrow(
            """INSERT INTO skill_versions(skill_id,version,content,status,parent_version_id)
               VALUES($1,$2,$3,'draft',$4) RETURNING id,version""",
            skill_id, version, draft, current["id"],
        )
        suggestion = await conn.fetchrow(
            """INSERT INTO skill_suggestions(skill_id,draft_version_id,suggestion,rationale,evidence)
               VALUES($1,$2,$3,$4,$5::jsonb) RETURNING id""",
            skill_id, draft_row["id"], result.get("suggestion", ""), result.get("rationale", ""),
            json.dumps({"quotes": evidence, "material_sha256": hashlib.sha256(material.encode()).hexdigest()}),
        )
    return {
        "suggestion_id": suggestion["id"],
        "draft_version_id": draft_row["id"],
        "draft_version": draft_row["version"],
        "evidence": evidence,
    }


async def backtest_skill(payload, auth):
    auth.require_write()
    if not llm_configured():
        raise LLMNotConfigured("llm_not_configured")
    skill_id = int(payload["skill_id"])
    await assert_skill_access(skill_id, auth)
    draft_id = int(payload["draft_version_id"])
    current = await db.fetchrow(
        "SELECT v.id,v.content FROM skills s JOIN skill_versions v ON v.id=s.current_version_id WHERE s.id=$1",
        skill_id,
    )
    draft = await db.fetchrow(
        "SELECT id,content FROM skill_versions WHERE id=$1 AND skill_id=$2 AND status='draft'",
        draft_id, skill_id,
    )
    cases = await db.fetch("SELECT id,name,input,expected FROM skill_cases WHERE skill_id=$1 ORDER BY id", skill_id)
    if not current or not draft:
        raise ValueError("current_or_draft_version_not_found")
    if len(cases) < 2:
        raise ValueError("at_least_two_skill_cases_required")
    results = []
    for case in cases:
        judged = await chat_json(
            "Evaluate two skill versions against one test case. Return JSON "
            "{current_score:number,draft_score:number,reason:string}. Scores are 0..100. "
            "Judge instruction adherence and expected output; do not reward verbosity.",
            json.dumps({"case": dict(case), "current": current["content"], "draft": draft["content"]},
                       ensure_ascii=False, default=str),
        )
        current_score = _score100(judged.get("current_score", 0))
        draft_score = _score100(judged.get("draft_score", 0))
        results.append({
            "case_id": case["id"],
            "current_score": current_score,
            "draft_score": draft_score,
            "reason": judged.get("reason", ""),
        })
    current_avg = sum(x["current_score"] for x in results) / len(results)
    draft_avg = sum(x["draft_score"] for x in results) / len(results)
    passed = draft_avg > current_avg and all(x["draft_score"] >= x["current_score"] for x in results)
    row = await db.fetchrow(
        """INSERT INTO skill_backtests(skill_id,draft_version_id,current_version_id,current_score,draft_score,results,passed)
           VALUES($1,$2,$3,$4,$5,$6::jsonb,$7) RETURNING id,current_score,draft_score,passed,created_at""",
        skill_id, draft_id, current["id"], current_avg, draft_avg, json.dumps(results), passed,
    )
    return clean(dict(row)) | {"results": results}


async def adopt_skill(payload, auth):
    require_admin(auth)
    skill_id = int(payload["skill_id"])
    await assert_skill_access(skill_id, auth)
    draft_id = int(payload["draft_version_id"])
    backtest = await db.fetchrow(
        """SELECT id,passed FROM skill_backtests WHERE skill_id=$1 AND draft_version_id=$2
           ORDER BY id DESC LIMIT 1""",
        skill_id, draft_id,
    )
    if not backtest or not backtest["passed"]:
        raise ValueError("passing_backtest_required")
    async with db.pool().acquire() as conn, conn.transaction():
        current_id = await conn.fetchval("SELECT current_version_id FROM skills WHERE id=$1 FOR UPDATE", skill_id)
        draft = await conn.fetchrow(
            "SELECT id FROM skill_versions WHERE id=$1 AND skill_id=$2 AND status='draft'", draft_id, skill_id
        )
        if not draft:
            raise ValueError("draft_not_found")
        await conn.execute("UPDATE skill_versions SET status='archived' WHERE id=$1", current_id)
        await conn.execute("UPDATE skill_versions SET status='current' WHERE id=$1", draft_id)
        await conn.execute("UPDATE skills SET current_version_id=$1 WHERE id=$2", draft_id, skill_id)
        await conn.execute(
            "UPDATE skill_suggestions SET status='adopted' WHERE skill_id=$1 AND draft_version_id=$2",
            skill_id, draft_id,
        )
    return {
        "skill_id": skill_id,
        "previous_version_id": current_id,
        "current_version_id": draft_id,
        "backtest_id": backtest["id"],
    }


async def rollback_skill(payload, auth):
    require_admin(auth)
    skill_id = int(payload["skill_id"])
    await assert_skill_access(skill_id, auth)
    target_id = int(payload["target_version_id"])
    async with db.pool().acquire() as conn, conn.transaction():
        current_id = await conn.fetchval("SELECT current_version_id FROM skills WHERE id=$1 FOR UPDATE", skill_id)
        target = await conn.fetchval(
            "SELECT id FROM skill_versions WHERE id=$1 AND skill_id=$2 AND status='archived'", target_id, skill_id
        )
        if not target:
            raise ValueError("archived_target_version_not_found")
        await conn.execute("UPDATE skill_versions SET status='archived' WHERE id=$1", current_id)
        await conn.execute("UPDATE skill_versions SET status='current' WHERE id=$1", target_id)
        await conn.execute("UPDATE skills SET current_version_id=$1 WHERE id=$2", target_id, skill_id)
    return {"skill_id": skill_id, "previous_version_id": current_id, "current_version_id": target_id}
