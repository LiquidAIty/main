BEGIN;

-- Retain the actual automated Quant source for a registered ticker. Other producers
-- keep their existing origin requirements.
ALTER TABLE ag_catalog.trading_lifecycle_runs DROP CONSTRAINT trading_lifecycle_runs_source_execution_check;
ALTER TABLE ag_catalog.trading_lifecycle_runs ADD CONSTRAINT trading_lifecycle_runs_source_execution_check CHECK (COALESCE(
    jsonb_typeof(source_execution) = 'object' AND (
      (mode = 'local_backtest' AND source_execution->>'runtime' = 'hermes'
        AND NULLIF(source_execution->>'profile','') IS NOT NULL
        AND NULLIF(source_execution->>'sessionId','') IS NOT NULL
        AND NULLIF(source_execution->>'turnId','') IS NOT NULL
        AND NULLIF(source_execution->>'toolCallId','') IS NOT NULL)
      OR (mode = 'local_backtest' AND source_execution->>'runtime' = 'ticker_qualification'
        AND source_execution->>'profile' = 'quant-analyst'
        AND NULLIF(source_execution->>'tickerId','') IS NOT NULL
        AND NULLIF(source_execution->>'forecastId','') IS NOT NULL
        AND NULLIF(source_execution->>'strategy','') IS NOT NULL)
      OR (mode = 'workbench' AND source_execution->>'runtime' = 'workbench'
        AND NULLIF(source_execution->>'ownerUserId','') IS NOT NULL)
      OR (mode = 'broker_paper' AND source_execution->>'runtime' = 'alpaca_paper'
        AND NULLIF(source_execution->>'entryOrderId','') IS NOT NULL)
    ), FALSE));

COMMIT;
