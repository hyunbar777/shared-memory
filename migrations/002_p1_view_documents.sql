CREATE TABLE IF NOT EXISTS documents (
  id BIGSERIAL PRIMARY KEY,
  space_id BIGINT REFERENCES memory_spaces(id),
  title TEXT NOT NULL,
  summary TEXT,
  content TEXT NOT NULL,
  revision BIGINT DEFAULT 1,
  status TEXT DEFAULT 'active' CHECK (status IN ('active','archived','deleted')),
  source_agent TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_chunks (
  id BIGSERIAL PRIMARY KEY,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  content TEXT NOT NULL,
  embedding vector(1024),
  UNIQUE(document_id, seq)
);

CREATE INDEX IF NOT EXISTS document_chunks_embedding_hnsw
  ON document_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS documents_space_idx ON documents(space_id, status);

CREATE TABLE IF NOT EXISTS view_revisions (
  id BIGSERIAL PRIMARY KEY,
  agent TEXT NOT NULL,
  task TEXT,
  project TEXT,
  content_hash TEXT NOT NULL,
  runtime_snapshot JSONB NOT NULL,
  searchable JSONB NOT NULL,
  writable JSONB NOT NULL,
  budget JSONB NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE(agent, content_hash)
);

CREATE TABLE IF NOT EXISTS turn_receipts (
  id BIGSERIAL PRIMARY KEY,
  view_revision BIGINT REFERENCES view_revisions(id),
  agent TEXT NOT NULL,
  session_id TEXT,
  reads JSONB DEFAULT '{}',
  writes JSONB DEFAULT '{}',
  skills_used JSONB DEFAULT '[]',
  save_receipts JSONB DEFAULT '[]',
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS turn_receipts_view_idx ON turn_receipts(view_revision, agent);
