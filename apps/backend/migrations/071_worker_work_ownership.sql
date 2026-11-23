-- Authoritative worker storage ownership, separate from Hermes and AgentGraph execution history.
BEGIN;

CREATE TABLE ag_catalog.worker_work_ownership (
  project_id UUID NOT NULL,
  deck_id TEXT NOT NULL,
  card_id TEXT NOT NULL,
  magnetic_card_id TEXT NOT NULL,
  table_name NAME NOT NULL,
  storage_kind TEXT NOT NULL CHECK (storage_kind IN ('worker', 'analyst', 'designer', 'hedger', 'quant', 'trader')),
  schema_version INTEGER NOT NULL CHECK (schema_version > 0),
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (project_id, deck_id, card_id),
  FOREIGN KEY (project_id, deck_id, card_id) REFERENCES ag_catalog.agent_cards(project_id, deck_id, card_id)
);
CREATE UNIQUE INDEX worker_work_owned_table ON ag_catalog.worker_work_ownership(table_name) WHERE storage_kind='worker';

COMMIT;
