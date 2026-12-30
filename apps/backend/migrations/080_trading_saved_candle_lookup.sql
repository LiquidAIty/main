BEGIN;
CREATE INDEX IF NOT EXISTS trading_forecasts_market_history_idx
ON ag_catalog.trading_forecasts (
    project_id, deck_id, (payload #>> '{marketData,symbol}'),
    (payload #>> '{marketData,timeframe}'), created_at DESC
)
INCLUDE (forecast_id)
WHERE jsonb_typeof(payload->'history')='array' AND payload->'history'!='[]'::jsonb;
COMMIT;
