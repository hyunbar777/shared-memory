-- P5 fix: server-side read log so turn receipts reflect what the agent actually read,
-- instead of relying on the client to self-report `reads`.
CREATE TABLE IF NOT EXISTS read_log (
  id BIGSERIAL PRIMARY KEY,
  agent TEXT NOT NULL,
  tool TEXT NOT NULL,
  space TEXT,
  query TEXT,
  result_count INT DEFAULT 0,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS read_log_agent_time_idx ON read_log(agent, created_at);
