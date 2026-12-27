CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS memory_spaces (
  id BIGSERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  kind TEXT DEFAULT 'project',
  created_at TIMESTAMPTZ DEFAULT now()
);

INSERT INTO memory_spaces(name, kind) VALUES ('shared:general', 'shared')
ON CONFLICT (name) DO NOTHING;

CREATE TABLE IF NOT EXISTS memories (
  id BIGSERIAL PRIMARY KEY,
  tier TEXT NOT NULL DEFAULT 'space' CHECK (tier IN ('runtime','space')),
  type TEXT NOT NULL CHECK (type IN ('profile','fact','decision','episode','procedure')),
  space_id BIGINT REFERENCES memory_spaces(id),
  summary TEXT NOT NULL,
  detail TEXT,
  content_hash TEXT NOT NULL UNIQUE,
  tags JSONB DEFAULT '[]',
  source_agent TEXT NOT NULL,
  priority TEXT DEFAULT 'normal' CHECK (priority IN ('low','normal','critical')),
  status TEXT DEFAULT 'active' CHECK (status IN ('active','pending','frozen','archived','deleted')),
  importance REAL DEFAULT 0.5,
  confidence REAL DEFAULT 1.0,
  revision BIGINT DEFAULT 1,
  embedding vector(1024),
  expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS memories_embedding_hnsw
  ON memories USING hnsw (embedding vector_cosine_ops)
  WHERE status = 'active';
CREATE INDEX IF NOT EXISTS memories_tags_gin ON memories USING gin(tags);
CREATE INDEX IF NOT EXISTS memories_filter_idx ON memories(tier, type, space_id, status);

CREATE TABLE IF NOT EXISTS memory_revisions (
  id BIGSERIAL PRIMARY KEY,
  memory_id BIGINT NOT NULL REFERENCES memories(id),
  revision BIGINT NOT NULL,
  action TEXT NOT NULL,
  snapshot JSONB NOT NULL,
  actor TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE(memory_id, revision)
);

CREATE TABLE IF NOT EXISTS api_tokens (
  id BIGSERIAL PRIMARY KEY,
  token_hash TEXT UNIQUE NOT NULL,
  agent TEXT UNIQUE NOT NULL,
  read_only BOOLEAN DEFAULT FALSE,
  allowed_spaces JSONB DEFAULT '["*"]',
  created_at TIMESTAMPTZ DEFAULT now()
);
