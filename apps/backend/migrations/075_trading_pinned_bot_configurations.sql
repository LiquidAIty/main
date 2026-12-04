BEGIN;

ALTER TABLE ag_catalog.trading_bot_run_contracts
  ADD COLUMN pinned_configuration JSONB;

COMMIT;
