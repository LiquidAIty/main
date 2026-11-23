-- Closed paper trades retain broker provenance in the existing Trading lifecycle.
BEGIN;

ALTER TABLE ag_catalog.trading_lifecycle_runs
  DROP CONSTRAINT trading_lifecycle_runs_mode_check,
  DROP CONSTRAINT trading_lifecycle_runs_source_execution_check;

ALTER TABLE ag_catalog.trading_lifecycle_runs
  ADD CONSTRAINT trading_lifecycle_runs_mode_check CHECK (mode IN ('local_backtest', 'workbench', 'broker_paper')),
  ADD CONSTRAINT trading_lifecycle_runs_source_execution_check CHECK (COALESCE(
    jsonb_typeof(source_execution) = 'object' AND (
      (mode = 'local_backtest' AND source_execution->>'runtime' = 'hermes'
        AND NULLIF(source_execution->>'profile','') IS NOT NULL
        AND NULLIF(source_execution->>'sessionId','') IS NOT NULL
        AND NULLIF(source_execution->>'turnId','') IS NOT NULL
        AND NULLIF(source_execution->>'toolCallId','') IS NOT NULL)
      OR (mode = 'workbench' AND source_execution->>'runtime' = 'workbench'
        AND NULLIF(source_execution->>'ownerUserId','') IS NOT NULL)
      OR (mode = 'broker_paper' AND source_execution->>'runtime' = 'alpaca_paper'
        AND NULLIF(source_execution->>'entryOrderId','') IS NOT NULL)
    ), FALSE));

COMMIT;
