CREATE TABLE IF NOT EXISTS entities (
  id BIGSERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  type TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE(name, type)
);

CREATE TABLE IF NOT EXISTS memory_entities (
  memory_id BIGINT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
  entity_id BIGINT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  relation TEXT DEFAULT 'mentions',
  PRIMARY KEY(memory_id, entity_id, relation)
);

CREATE TABLE IF NOT EXISTS entity_relations (
  src_entity_id BIGINT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  dst_entity_id BIGINT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  relation TEXT NOT NULL,
  memory_id BIGINT REFERENCES memories(id),
  PRIMARY KEY(src_entity_id, dst_entity_id, relation)
);

CREATE TABLE IF NOT EXISTS consolidation_runs (
  id BIGSERIAL PRIMARY KEY,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  summary JSONB DEFAULT '{}',
  created_at TIMESTAMPTZ DEFAULT now()
);
