# Entity: Trading
# Relationship: Stores immutable Trade Count configurations and resolves exact forecast evidence for their application.

import json

from app.python_models.forecast_components import COMPONENTS
from app.python_models.trade_count import (
    TradeCountConfiguration, calculate_trade_count, configuration_version, timestamp,
)
from app.python_models.trading_contract import TradingBoundaryError


def save_configuration(cursor, project, deck, card, configuration):
    model_ids = [item.modelId for item in configuration.models]
    if len(model_ids) != len(set(model_ids)) or any(model not in COMPONENTS for model in model_ids):
        raise TradingBoundaryError('Choose distinct model IDs from the forecast catalog.')
    if any(not 1 <= horizon <= 64 for item in configuration.models for horizon in item.horizons):
        raise TradingBoundaryError('Configured horizons must be between one and 64 bars.')
    version = configuration_version(configuration)
    cursor.execute("""INSERT INTO ag_catalog.trade_count_configurations
        (project_id, deck_id, card_id, version, configuration)
        VALUES (%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING""",
        (project, deck, card, version, json.dumps(configuration.model_dump(mode='json'), allow_nan=False)))
    return version


def read_configuration(cursor, project, deck, card, version=None):
    cursor.execute("""SELECT configuration FROM ag_catalog.trade_count_configurations
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND (%s::text IS NULL OR version=%s)
        ORDER BY created_at DESC, version DESC LIMIT 1""", (project, deck, card, version, version))
    record = cursor.fetchone()
    if not record:
        if version:
            raise TradingBoundaryError('Trade Count configuration was not found in this Card scope.')
        return TradeCountConfiguration()
    return TradeCountConfiguration.model_validate(record['configuration'])


def read_forecasts(cursor, project, deck, card, trade, configuration, cutoff, *, execution_id=None, historical=False,
                   configuration_ids=None):
    model_ids = [item.modelId for item in configuration.models if item.enabled]
    if not model_ids:
        return {}
    cursor.execute("""SELECT DISTINCT ON ((payload->>'cutoff')::timestamptz, payload->>'component') forecast_id, payload
        FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'kind'='workbench'
          AND payload->>'status'='complete' AND payload->>'symbol'=%s AND payload->>'timeframe'=%s
          AND payload->>'horizon'=%s AND payload->>'component'=ANY(%s)
          AND (payload->>'cutoff')::timestamptz<=%s
          AND (%s OR payload->>'evidenceMode'='issued')
          AND (%s::text IS NULL OR payload->>'rollingExecutionId'=%s)
          AND (%s OR payload->>'configurationId'=ANY(%s))
        ORDER BY (payload->>'cutoff')::timestamptz DESC, payload->>'component', created_at DESC, forecast_id DESC
        LIMIT 5000""",
        (project, deck, card, trade.symbol, trade.timeframe, str(trade.horizon), model_ids,
         timestamp(cutoff), historical, execution_id, execution_id, configuration_ids is None, configuration_ids or []))
    windows = {}
    for row in cursor.fetchall():
        payload = row['payload']
        windows.setdefault(timestamp(payload['cutoff']), {}).setdefault(payload['component'], {
            **payload, 'forecastId': str(row['forecast_id']),
        })
    return windows


def calculate_series(cursor, project, deck, card, trade, configuration, cutoff, *, execution_id=None,
                     historical=False, previous=None, configuration_ids=None):
    windows = read_forecasts(cursor, project, deck, card, trade, configuration, cutoff,
                             execution_id=execution_id, historical=historical, configuration_ids=configuration_ids)
    target = timestamp(cutoff)
    windows.setdefault(target, {})
    series = []
    result = None
    for origin in sorted(windows)[-60:]:
        result = calculate_trade_count(trade, configuration, windows[origin], origin.isoformat(), previous)
        series.append(dict(cutoff=result['cutoff'], count=result['count']))
        if result['count'] is not None:
            previous = result['count']
    return {**result, 'series': series}, windows[target]
