BEGIN;
CREATE TABLE IF NOT EXISTS ag_catalog.trade_count_configurations (
  project_id UUID NOT NULL,
  deck_id TEXT NOT NULL,
  card_id TEXT NOT NULL,
  version TEXT NOT NULL CHECK (length(version) = 64),
  configuration JSONB NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (project_id, deck_id, card_id, version),
  FOREIGN KEY (project_id, deck_id, card_id)
    REFERENCES ag_catalog.agent_cards(project_id, deck_id, card_id) ON DELETE CASCADE
);
GRANT SELECT, INSERT ON ag_catalog.trade_count_configurations TO "liquidaity-user";
COMMIT;
