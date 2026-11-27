BEGIN;

CREATE TABLE ag_catalog.trading_bot_run_contracts (
  contract_id UUID NOT NULL,
  revision INTEGER NOT NULL CHECK (revision > 0),
  project_id UUID NOT NULL,
  deck_id TEXT NOT NULL,
  trader_card_id TEXT NOT NULL,
  decision_card_id TEXT NOT NULL,
  decision_revision_id UUID NOT NULL REFERENCES ag_catalog.agent_card_revisions(revision_id) ON DELETE CASCADE,
  workbench_run_id UUID NOT NULL REFERENCES ag_catalog.trading_lifecycle_runs(lifecycle_run_id) ON DELETE CASCADE,
  activation_mode TEXT NOT NULL CHECK (activation_mode IN ('desk', 'preauthorized')),
  state TEXT NOT NULL CHECK (state IN ('draft', 'active', 'paused')),
  qualification TEXT NOT NULL CHECK (qualification IN ('qualified', 'declined')),
  capital_percent NUMERIC(6, 4) CHECK (capital_percent > 0 AND capital_percent <= 3),
  review_at TIMESTAMPTZ,
  expires_at TIMESTAMPTZ,
  criteria TEXT NOT NULL CHECK (length(btrim(criteria)) BETWEEN 1 AND 2000),
  decision TEXT NOT NULL CHECK (length(btrim(decision)) BETWEEN 1 AND 2000),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (contract_id, revision),
  FOREIGN KEY (project_id, deck_id, trader_card_id)
    REFERENCES ag_catalog.agent_cards(project_id, deck_id, card_id) ON DELETE CASCADE,
  FOREIGN KEY (project_id, deck_id, decision_card_id)
    REFERENCES ag_catalog.agent_cards(project_id, deck_id, card_id) ON DELETE CASCADE,
  CHECK (state <> 'active' OR (capital_percent IS NOT NULL AND review_at IS NOT NULL
    AND expires_at IS NOT NULL AND review_at <= expires_at AND qualification = 'qualified'))
);

CREATE INDEX trading_bot_contracts_trader
  ON ag_catalog.trading_bot_run_contracts(project_id, deck_id, trader_card_id, contract_id, revision DESC);
CREATE UNIQUE INDEX trading_bot_contracts_original
  ON ag_catalog.trading_bot_run_contracts(project_id, deck_id, trader_card_id, workbench_run_id)
  WHERE revision = 1;
GRANT SELECT, INSERT ON ag_catalog.trading_bot_run_contracts TO "liquidaity-user";

COMMIT;
