CREATE TABLE IF NOT EXISTS review_items (
  id BIGSERIAL PRIMARY KEY,
  kind TEXT NOT NULL,
  memory_id BIGINT REFERENCES memories(id),
  payload JSONB DEFAULT '{}',
  status TEXT DEFAULT 'pending' CHECK (status IN ('pending','resolved','rejected')),
  resolution TEXT,
  actor TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS review_items_status_idx ON review_items(status, kind);

CREATE TABLE IF NOT EXISTS save_receipts (
  id BIGSERIAL PRIMARY KEY,
  receipt_id TEXT UNIQUE NOT NULL,
  agent TEXT NOT NULL,
  memory_id BIGINT REFERENCES memories(id),
  review_id BIGINT REFERENCES review_items(id),
  route TEXT NOT NULL,
  reason TEXT NOT NULL,
  mode TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);
