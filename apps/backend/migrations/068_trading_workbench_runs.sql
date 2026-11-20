-- Manual Workbench run envelopes share the existing Trading lifecycle owner.
-- Retained local Card backtests keep their Hermes-only execution constraint.
BEGIN;
ALTER TABLE ag_catalog.trading_lifecycle_runs
  DROP CONSTRAINT trading_lifecycle_runs_mode_check,
  DROP CONSTRAINT trading_lifecycle_runs_source_execution_check,
  DROP CONSTRAINT trading_lifecycle_runs_model_provider_calls_check;
ALTER TABLE ag_catalog.trading_lifecycle_runs
  ADD CONSTRAINT trading_lifecycle_runs_mode_check CHECK (mode IN ('local_backtest','workbench')),
  ADD CONSTRAINT trading_lifecycle_runs_model_provider_calls_check
    CHECK (mode = 'workbench' OR model_provider_calls = FALSE),
  ADD CONSTRAINT trading_lifecycle_runs_source_execution_check CHECK (COALESCE(
    jsonb_typeof(source_execution) = 'object' AND (
      (mode = 'local_backtest' AND source_execution->>'runtime' = 'hermes'
        AND NULLIF(source_execution->>'profile','') IS NOT NULL
        AND NULLIF(source_execution->>'sessionId','') IS NOT NULL
        AND NULLIF(source_execution->>'turnId','') IS NOT NULL
        AND NULLIF(source_execution->>'toolCallId','') IS NOT NULL)
      OR (mode = 'workbench' AND source_execution->>'runtime' = 'workbench'
        AND NULLIF(source_execution->>'ownerUserId','') IS NOT NULL)
    ),FALSE));
COMMIT;
