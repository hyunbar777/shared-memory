# Shared Memory Control Plane

[English](README.md) | [简体中文](README.zh-CN.md)

**A lightweight, governed shared memory MCP server for multi-agent coding workflows — built on FastAPI + PostgreSQL/pgvector.**

Give Cursor, Claude Code, Codex, Gemini CLI, OpenCode, Cline, Trae, Kimi, and DeepSeek Harness one shared, audited long-term memory across devices without heavy vector cluster overhead.

---

## Why This Project?

Instead of dumping raw chat history into a vector database, Shared Memory Control Plane adds a lightweight governance layer on top of a single PostgreSQL/pgvector instance:

- **Governed write pipeline**: Secret/token blocking → optional LLM distillation → per-space deduplication → Top-3 semantic conflict detection → freeze & human review queue → save receipts.
- **Layered runtime context view (`context_get_view`)**: Byte-budgeted `user_md` and `memory_md` snapshots with deterministic `view_revision` hashes for prompt-cache stability.
- **Truthful turn receipts**: Server-side `read_log` automatically aggregates what an agent actually read and saved during a turn instead of trusting client self-reporting.
- **Space-scoped isolation**: Per-agent bearer tokens (with expiration, revocation, rotation, and read-only mode) enforce isolation across memories, documents, entities, relations, and skills.
- **Zero-dependency graceful degradation**: Runs in keyword fallback mode even without Embedding or LLM API keys; upgrade to semantic search and governed distillation anytime by setting OpenAI-compatible env vars.
- **Skill evolution loop**: Draft skill revisions grounded by exact evidence quotes, backtest against multi-case rubrics, require admin adoption, and support instant rollback.
- **Dual interface**: Streamable HTTP MCP (`/mcp/`) + REST RPC (`/api/rpc/{tool}`).

---

## Architecture

```mermaid
flowchart LR
    subgraph Clients["AI Coding Agents"]
        C1["Cursor / Cline / Trae"]
        C2["Claude Code / Codex / Gemini CLI"]
        C3["OpenCode / Kimi / DSH / REST"]
    end

    subgraph Proxy["HTTPS Reverse Proxy"]
        P["Nginx / Caddy\nTLS + Rate Limit"]
    end

    subgraph API["Shared Memory Control Plane (FastAPI)"]
        M["MCP Streamable HTTP\n+ REST RPC"]
        G["Governed Save\n& Review Queue"]
        V["Layered View\n& Turn Receipts"]
        S["Skill Evolution\n& Entity Graph"]
    end

    subgraph DB["PostgreSQL 16 + pgvector"]
        T["memories · documents · entities\nreview_items · skills · api_tokens"]
    end

    Clients -->|Bearer Token| Proxy --> API --> DB
    API -.->|Optional OpenAI-compatible API| LLM["Embedding / LLM Provider"]
```

---

## Quick Start (Docker Compose)

No external database or API keys required to start:

```bash
git clone https://github.com/hyunbar777/shared-memory.git
cd shared-memory

cp .env.example .env
# Generate a strong admin token and database password
openssl rand -hex 32   # paste into MCP_AUTH_TOKEN in .env
openssl rand -hex 24   # paste into PGPASSWORD in .env
chmod 600 .env

# Starts PostgreSQL 16 + pgvector + runs migrations automatically + launches memory-api on 127.0.0.1:18080
docker compose up -d --build
```

Verify the server:

```bash
./scripts/smoke_test.sh
```

Create a dedicated least-privilege token for your coding agent and print ready-to-paste configs:

```bash
./scripts/add_agent.sh cursor --spaces shared:general
./scripts/add_agent.sh reviewer --read-only --spaces shared:general
```

> **Note:** When mounting behind a reverse proxy subpath (e.g. `/memory`), keep the trailing slash on the MCP URL: `https://your.domain.example/memory/mcp/`.

---

## Key Capabilities & Tools

| Area | Tools |
| --- | --- |
| **Memory & Context** | `memory_add`, `memory_save`, `memory_search`, `memory_get_profile`, `memory_update`, `memory_forget`, `context_get_view`, `runtime_archive` |
| **Documents** | `doc_add`, `doc_search`, `doc_read` |
| **Audit & Receipts** | `turn_receipt`, `turn_receipt_list` |
| **Governance (Admin)** | `review_list`, `review_resolve`, `consolidation_run` |
| **Entities & QA** | `entity_add`, `entity_link_memory`, `entity_relate`, `entity_explore`, `memory_ask` |
| **Skills** | `skill_create`, `skill_list`, `skill_case_add`, `skill_suggest`, `skill_backtest`, `skill_adopt` *(admin)*, `skill_rollback` *(admin)* |
| **Spaces & Tokens** | `space_list`, `space_create` *(admin)*, `token_create` *(admin)*, `token_list` *(admin)*, `token_revoke` *(admin)*, `token_rotate` *(admin)* |

---

## Optional: Dynamic Embedding Dimension & Re-embedding

`app.migrate` dynamically applies `EMBEDDING_DIM` from `.env` (up to `2000` for pgvector HNSW, e.g. `1024` for BGE-M3 or `1536` for `text-embedding-3-small`) on fresh schemas and guards against silent mismatches on existing databases.

To backfill or refresh vectors after configuring or swapping an embedding model of the same dimension:

```bash
docker compose exec memory-api python -m app.reembed
```

---

## Documentation

- [Deployment & Self-Hosting Guide (ZH)](docs/deployment.md) — Standalone Compose, external Postgres override, Nginx/Caddy, backups, upgrades
- [Architecture Specification (ZH)](docs/architecture.md) — Three-tier × five-type model, conflict rules, scoring formula
- [Client Integration Manual (ZH)](docs/clients.md) — Copy-paste setup for Cursor, Claude Code, Codex, Gemini CLI, OpenCode, Cline, Trae, Kimi, DSH, Cherry Studio, and REST
- [Agent System Prompt Template (ZH)](docs/agent-instructions.md) — Global instructions to make agents consistently read, save, and issue turn receipts

---

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check app tests scripts
pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for guidelines.

## License

[MIT](LICENSE)
