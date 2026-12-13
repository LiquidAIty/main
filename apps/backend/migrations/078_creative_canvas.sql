BEGIN;
CREATE TABLE IF NOT EXISTS ag_catalog.project_creative_canvas (
  project_id UUID PRIMARY KEY REFERENCES ag_catalog.projects(id) ON DELETE CASCADE,
  revision BIGINT NOT NULL DEFAULT 1,
  layout JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
COMMIT;
