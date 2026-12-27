-- OSS hardening: per-space deduplication, space-scoped entities/skills, and token lifecycle.

-- 1. Scope memory content_hash deduplication per space (prevents cross-space oracle leaks).
UPDATE memories
SET space_id = (SELECT id FROM memory_spaces WHERE name = 'shared:general')
WHERE space_id IS NULL;

ALTER TABLE memories DROP CONSTRAINT IF EXISTS memories_content_hash_key;
ALTER TABLE memories ALTER COLUMN space_id SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS memories_space_content_hash_idx
  ON memories(space_id, content_hash);

-- 2. Scope entities and relations per space.
ALTER TABLE entities ADD COLUMN IF NOT EXISTS space_id BIGINT REFERENCES memory_spaces(id);
UPDATE entities
SET space_id = (SELECT id FROM memory_spaces WHERE name = 'shared:general')
WHERE space_id IS NULL;
UPDATE entities SET type = '' WHERE type IS NULL;
ALTER TABLE entities ALTER COLUMN type SET DEFAULT '';
ALTER TABLE entities ALTER COLUMN type SET NOT NULL;
ALTER TABLE entities ALTER COLUMN space_id SET NOT NULL;
ALTER TABLE entities DROP CONSTRAINT IF EXISTS entities_name_type_key;
CREATE UNIQUE INDEX IF NOT EXISTS entities_space_name_type_idx
  ON entities(space_id, name, type);

ALTER TABLE entity_relations ADD COLUMN IF NOT EXISTS space_id BIGINT REFERENCES memory_spaces(id);
UPDATE entity_relations er
SET space_id = e.space_id
FROM entities e
WHERE er.src_entity_id = e.id AND er.space_id IS NULL;
ALTER TABLE entity_relations ALTER COLUMN space_id SET NOT NULL;
CREATE INDEX IF NOT EXISTS entity_relations_space_idx ON entity_relations(space_id);

-- 3. Scope skills per space.
ALTER TABLE skills ADD COLUMN IF NOT EXISTS space_id BIGINT REFERENCES memory_spaces(id);
UPDATE skills
SET space_id = (SELECT id FROM memory_spaces WHERE name = 'shared:general')
WHERE space_id IS NULL;
ALTER TABLE skills ALTER COLUMN space_id SET NOT NULL;
ALTER TABLE skills DROP CONSTRAINT IF EXISTS skills_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS skills_space_name_idx
  ON skills(space_id, name);

-- 4. Token lifecycle: expiration, revocation, last-used tracking, partial active uniqueness.
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ;
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ;
ALTER TABLE api_tokens DROP CONSTRAINT IF EXISTS api_tokens_agent_key;
CREATE UNIQUE INDEX IF NOT EXISTS api_tokens_active_agent_idx
  ON api_tokens(agent)
  WHERE revoked_at IS NULL;
