CREATE TABLE IF NOT EXISTS skills (
  id BIGSERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  description TEXT,
  current_version_id BIGINT,
  status TEXT DEFAULT 'active',
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS skill_versions (
  id BIGSERIAL PRIMARY KEY,
  skill_id BIGINT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
  version BIGINT NOT NULL,
  content TEXT NOT NULL,
  status TEXT DEFAULT 'draft' CHECK (status IN ('draft','current','archived','rejected')),
  parent_version_id BIGINT REFERENCES skill_versions(id),
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE(skill_id, version)
);

CREATE TABLE IF NOT EXISTS skill_cases (
  id BIGSERIAL PRIMARY KEY,
  skill_id BIGINT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  input TEXT NOT NULL,
  expected TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS skill_suggestions (
  id BIGSERIAL PRIMARY KEY,
  skill_id BIGINT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
  draft_version_id BIGINT NOT NULL REFERENCES skill_versions(id),
  suggestion TEXT NOT NULL,
  rationale TEXT,
  evidence JSONB NOT NULL,
  status TEXT DEFAULT 'pending' CHECK (status IN ('pending','adopted','rejected')),
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS skill_backtests (
  id BIGSERIAL PRIMARY KEY,
  skill_id BIGINT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
  draft_version_id BIGINT NOT NULL REFERENCES skill_versions(id),
  current_version_id BIGINT REFERENCES skill_versions(id),
  current_score REAL NOT NULL,
  draft_score REAL NOT NULL,
  results JSONB NOT NULL,
  passed BOOLEAN NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);
