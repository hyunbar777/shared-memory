# Contributing

Thank you for your interest in improving Shared Memory Control Plane!

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Start PostgreSQL with pgvector locally (or run the full stack via Compose):

```bash
cp .env.example .env
# Edit .env with strong MCP_AUTH_TOKEN and PGPASSWORD
docker compose up -d postgres
python -m app.migrate
uvicorn app.main:app --reload --port 18080
```

## Checks Before Opening a Pull Request

```bash
ruff check app tests scripts
pytest
```

For schema changes:
1. Add a new numbered migration in `migrations/` (never rewrite previously released migrations).
2. Keep migrations idempotent where practical and compatible with `app.migrate` dynamic `EMBEDDING_DIM` substitution.
3. Cover authorization, space isolation, and error responses in tests.

## Pull Request Guidelines

- Keep PRs focused and small.
- Never commit `.env` files, API keys, tokens, or personal deployment details.
- Update `README.md` / `docs/` when changing endpoints, environment variables, or MCP tools.
