BEGIN;

-- The ticker stores its mandate, one-trade assignments and broker reconciliation evidence.
-- Cash, positions, order acceptance and fills continue to come from the paper broker.
CREATE TABLE ag_catalog.trading_ticker_mandates (
  ticker_id uuid PRIMARY KEY,
  project_id uuid NOT NULL,
  deck_id text NOT NULL,
  trader_card_id text NOT NULL,
  symbol text NOT NULL,
  mandate jsonb NOT NULL CHECK (jsonb_typeof(mandate) = 'object'),
  assignments jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(assignments) = 'array'),
  status text NOT NULL CHECK (status IN ('monitoring','exit_requested','closed')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (project_id, deck_id, symbol),
  FOREIGN KEY (project_id, deck_id, trader_card_id)
    REFERENCES ag_catalog.agent_cards(project_id, deck_id, card_id) ON DELETE RESTRICT
);
GRANT SELECT, INSERT, UPDATE ON ag_catalog.trading_ticker_mandates TO "liquidaity-user";

COMMIT;
