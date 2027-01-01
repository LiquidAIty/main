"""Trading-owned immutable forecasts and explicitly requested outcome comparisons."""
# Entity: Trading
# Relationship: Retains Card-scoped stock screens, predictions, studies, validations, and actual-bar comparisons in PostgreSQL.

from __future__ import annotations

from dataclasses import asdict
import json
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError

ANALYST_SCREEN = 'analyst_fundamental_screen'
HEDGER_SCREEN = 'hedger_fundamental_screen'
STOCK_PICKER_GRANT = 'trading.pick_stocks'


def _require_forecast_card(cursor: Any, project_id: str, deck_id: str, card_id: str, *,
                           write: bool = True, grant: str | None = None) -> dict[str, Any]:
    from app.python_models.forecast_components import current_forecast_grants

    allowed = [grant] if grant else list(current_forecast_grants()) + ['backtest_market_bars']
    cursor.execute(
        """SELECT card.current_revision_id, revision.runtime_kind, revision.runtime_mode,
                  revision.runtime_profile, revision.enabled,
                  EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants grant_row
                          WHERE grant_row.revision_id=card.current_revision_id
                            AND grant_row.grant_kind='tool' AND grant_row.grant_id=ANY(%s)) AS can_forecast,
                  EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants grant_row
                          WHERE grant_row.revision_id=card.current_revision_id
                            AND grant_row.grant_kind='tool' AND grant_row.grant_id='trading.backtest'
                            AND revision.runtime_profile='quant-analyst') AS can_backtest,
                  EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants grant_row
                          WHERE grant_row.revision_id=card.current_revision_id
                            AND grant_row.grant_kind='tool' AND grant_row.grant_id='graphiti.get_know') AS can_read_knows
           FROM ag_catalog.agent_cards card
           JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=card.current_revision_id
           WHERE card.project_id=%s AND card.deck_id=%s AND card.card_id=%s""",
        (allowed, project_id, deck_id, card_id),
    )
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError("forecast_card_not_found")
    if write and (row["runtime_kind"] != "hermes" or row["runtime_mode"] != "delegate"
                  or not row["runtime_profile"] or row["enabled"] is False or not row["can_forecast"]):
        raise TradingBoundaryError("stock_picker_saved_card_grant_required" if grant == STOCK_PICKER_GRANT
                                   else "forecast_card_grant_required")
    return dict(row)


def require_forecast_card(project_id: str, deck_id: str, card_id: str, *, grant: str | None = None) -> dict[str, Any]:
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return _require_forecast_card(cursor, project_id, deck_id, card_id, grant=grant)


def read_saved_market_candles(project, deck, card, symbol, timeframe):
    from re import fullmatch
    from app.python_models.trading_forecast import _INTERVALS
    symbol=symbol.strip().upper()
    if not fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',symbol) or timeframe not in _INTERVALS:
        raise TradingBoundaryError('Choose a supported ticker and timeframe.')
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        authority=_require_forecast_card(cur,project,deck,card,write=False)
        if not authority['enabled'] or not (authority['can_forecast'] or authority['runtime_profile']=='trading'):
            raise TradingBoundaryError('A trading or forecast-enabled Card is required.')
        cur.execute("""SELECT payload->'history' AS history, payload#>>'{marketData,feed}' AS feed
            FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s
            AND payload#>>'{marketData,symbol}'=%s AND payload#>>'{marketData,timeframe}'=%s
            AND jsonb_typeof(payload->'history')='array' AND payload->'history'!='[]'::jsonb
            ORDER BY created_at DESC LIMIT 1""", (project,deck,symbol,timeframe))
        row=cur.fetchone()
    if not row and timeframe=='1Day':
        from app.python_models.quant_backtests import _attached_study, _read_report
        root,scope=_attached_study(project)
        if root and symbol in scope['symbols']:
            report=_read_report(root,f'market/{symbol}-daily.json') or {}
            if report.get('rows'):
                row={'history':report['rows'],'feed':scope['feed']}
    if row:
        return dict(status='available',symbol=symbol,timeframe=timeframe,feed=row['feed'],history=row['history'][-400:])
    return dict(status='unavailable',symbol=symbol,timeframe=timeframe,history=[],
                diagnostics='No saved candles for this ticker and timeframe.')


def save_forecast(project_id: str, deck_id: str, card_id: str, result: dict[str, Any], card_revision_id: str,
                  *, immutable_cache: bool = False, grant: str | None = None) -> None:
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        screen_kind = result.get('kind') in {ANALYST_SCREEN, HEDGER_SCREEN}
        grant = STOCK_PICKER_GRANT if screen_kind else grant
        owner = _require_forecast_card(cursor, project_id, deck_id, card_id, grant=grant)
        if result.get('kind') == HEDGER_SCREEN and owner['runtime_profile'] != 'bear':
            raise TradingBoundaryError('trading_hedger_screener_card_required')
        if result.get('kind') == ANALYST_SCREEN and owner['runtime_profile'] != 'signal-analyst':
            raise TradingBoundaryError('trading_analyst_screener_card_required')
        _insert_forecast(cursor,project_id,deck_id,card_id,result,card_revision_id,immutable_cache=immutable_cache)


def _insert_forecast(cursor, project_id, deck_id, card_id, result, card_revision_id, *, immutable_cache=False):
    cursor.execute(
        """INSERT INTO ag_catalog.trading_forecasts
           (forecast_id, project_id, deck_id, card_id, card_revision_id, payload)
           VALUES (%s,%s,%s,%s,%s,%s::jsonb)""" + (" ON CONFLICT (forecast_id) DO NOTHING" if immutable_cache else ""),
        (result["forecastId"],project_id,deck_id,card_id,card_revision_id,json.dumps(result,allow_nan=False)),
    )


def read_qualification_forecast(project_id: str, deck_id: str, forecast_id: str) -> dict[str, Any] | None:
    """Internal lookup of exact immutable forecast evidence in the caller's authenticated scope."""
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND forecast_id=%s AND payload->>'kind'='qualification'""",
            (project_id, deck_id, forecast_id))
        row = cursor.fetchone()
        return row['payload'] if row else None


def read_forecasts(project_id: str, deck_id: str, card_id: str, forecast_id: str | None = None, *,
                   neutral_return_percent: float = 0., direction_share_percent: float = 50., kind: str = "forecast",
                   limit: int = 20, offset: int = 0, symbol: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
    if kind not in {"forecast", "validation", "study", ANALYST_SCREEN, HEDGER_SCREEN}:
        raise TradingBoundaryError("trading_forecast_kind_invalid")
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise TradingBoundaryError("trading_forecast_page_invalid")
    if forecast_id:
        try:
            forecast_id = str(UUID(forecast_id))
        except ValueError:
            raise TradingBoundaryError("trading_forecast_id_invalid") from None
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        grant = STOCK_PICKER_GRANT if kind in {ANALYST_SCREEN, HEDGER_SCREEN} else None
        card = _require_forecast_card(cursor, project_id, deck_id, card_id, write=False, grant=grant)
        if kind == HEDGER_SCREEN:
            if card['runtime_profile'] not in {'bear', 'signal-analyst'} or not card['enabled'] or not card['can_forecast']:
                raise TradingBoundaryError('trading_hedger_screener_card_required')
            cursor.execute("""SELECT f.forecast_id,f.card_id,f.created_at,r.title AS producer,
                    CASE WHEN %s::uuid IS NULL THEN NULL ELSE f.payload END AS original,
                    jsonb_array_length(f.payload->'candidates') AS count
                FROM ag_catalog.trading_forecasts f JOIN ag_catalog.agent_card_revisions r ON r.revision_id=f.card_revision_id
                WHERE f.project_id=%s AND f.deck_id=%s AND (%s::uuid IS NULL OR f.forecast_id=%s)
                  AND ((r.runtime_profile='signal-analyst' AND f.payload->>'kind'=%s)
                    OR (r.runtime_profile='bear' AND f.payload->>'kind'=%s AND (%s OR f.card_id=%s)))
                ORDER BY f.created_at DESC,f.forecast_id DESC LIMIT %s OFFSET %s""",
                (forecast_id,project_id,deck_id,forecast_id,forecast_id,ANALYST_SCREEN,HEDGER_SCREEN,
                 card['runtime_profile']=='signal-analyst',card_id,limit+1,offset))
            screens = cursor.fetchall()
            if forecast_id:
                if not screens:
                    raise TradingBoundaryError('trading_forecast_not_found')
                row = screens[0]
                return {**row['original'],'candidateBookId':forecast_id,'producerCardId':row['card_id'],'producer':row['producer']}
            return {'forecasts':[{'forecastId':str(row['forecast_id']),'savedAt':row['created_at'].isoformat(),
                                  'producer':row['producer'],'producerCardId':row['card_id'],'candidateCount':row['count']}
                                 for row in screens[:limit]],'nextOffset':offset+limit if len(screens)>limit else None}
        if kind == ANALYST_SCREEN:
            if card['runtime_profile'] != 'signal-analyst' or not card['enabled'] or not card['can_forecast']:
                raise TradingBoundaryError('trading_analyst_screener_card_required')
            if not forecast_id:
                cursor.execute("""SELECT forecast_id, created_at,
                    jsonb_array_length(payload->'candidates') AS candidate_count
                    FROM ag_catalog.trading_forecasts
                    WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'kind'=%s
                    ORDER BY created_at DESC, forecast_id DESC LIMIT %s OFFSET %s""",
                    (project_id, deck_id, card_id, ANALYST_SCREEN, limit + 1, offset))
                screens = cursor.fetchall()
                return {'forecasts': [{'forecastId': str(row['forecast_id']), 'savedAt': row['created_at'].isoformat(),
                    'candidateCount': row['candidate_count']}
                    for row in screens[:limit]], 'nextOffset': offset + limit if len(screens) > limit else None}
        if not forecast_id and kind == 'study':
            cursor.execute("""SELECT jsonb_build_object(
                'forecastId',forecast_id,'generatedAt',payload->'generatedAt','marketData',payload->'marketData',
                'cutoff',payload->'cutoff','modelRef',payload->'modelRef','status',payload->'status',
                'kind',payload->'kind','parameters',payload->'parameters','studySummary',payload->'studySummary') AS summary
                FROM ag_catalog.trading_forecasts
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'kind'='study'
                  AND (%s::text IS NULL OR payload->'marketData'->>'symbol'=%s)
                  AND (%s::text IS NULL OR payload->'marketData'->>'timeframe'=%s)
                ORDER BY created_at DESC,forecast_id DESC LIMIT %s OFFSET %s""",
                (project_id,deck_id,card_id,symbol,symbol,timeframe,timeframe,limit+1,offset))
            summaries=[row['summary'] for row in cursor.fetchall()]
            return {'forecasts':summaries[:limit], 'nextOffset':offset+limit if len(summaries)>limit else None}
        cursor.execute(
            """SELECT payload FROM ag_catalog.trading_forecasts
               WHERE project_id=%s AND deck_id=%s AND card_id=%s
                 AND (%s::uuid IS NULL OR forecast_id=%s::uuid)
                 AND (%s::uuid IS NOT NULL OR COALESCE(payload->>'kind','forecast')=%s)
               ORDER BY created_at DESC LIMIT 20""",
            (project_id, deck_id, card_id, forecast_id, forecast_id, forecast_id, kind),
        )
        payloads = [row["payload"] for row in cursor.fetchall()]
    if forecast_id:
        if not payloads:
            raise TradingBoundaryError("trading_forecast_not_found")
        result = dict(payloads[0])
        if kind == ANALYST_SCREEN and result.get('kind') != ANALYST_SCREEN:
            raise TradingBoundaryError('trading_forecast_not_found')
        if result.get('kind') in {ANALYST_SCREEN, HEDGER_SCREEN}:
            return {**result, 'candidateBookId': forecast_id}
        if result.get("kind") in ("validation", "workbench", "calibrain_evaluation", "jev_trade_cc_review"):
            return result
        result['comparisonHistory'] = read_comparisons(project_id, deck_id, card_id, forecast_id)
        from app.python_models.trading_forecast import forecast_presentation
        return forecast_presentation(result, neutral_return_percent=neutral_return_percent,
                                      direction_share_percent=direction_share_percent)
    return {"forecasts": [{key: payload.get(key) for key in
                          ("forecastId", "generatedAt", "marketData", "cutoff", "modelRef", "status", "kind")}
                         for payload in payloads]}


def read_comparisons(project_id: str, deck_id: str, card_id: str, forecast_id: str) -> dict[str, Any]:
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute('''SELECT c.comparison_id,c.created_at,c.payload
                FROM ag_catalog.trading_forecast_comparisons c
                JOIN ag_catalog.trading_forecasts f ON f.forecast_id=c.forecast_id
                WHERE f.project_id=%s AND f.deck_id=%s AND f.card_id=%s AND f.forecast_id=%s
                ORDER BY c.created_at DESC,c.comparison_id DESC LIMIT 20''',
                (project_id, deck_id, card_id, forecast_id))
            return {'status': 'available', 'comparisons': [dict(row['payload'],
                comparisonId=str(row['comparison_id']), savedAt=row['created_at'].isoformat())
                for row in cursor.fetchall()]}
    except psycopg.Error:
        return {'status': 'unavailable', 'comparisons': [],
                'reason': 'Optional comparison history could not be read; original forecast is unchanged.'}


def retain_comparison(project_id: str, deck_id: str, card_id: str, forecast_id: str) -> dict[str, Any]:
    result = compare_forecast(project_id, deck_id, card_id, forecast_id)
    comparison_id = str(uuid4())
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute('''INSERT INTO ag_catalog.trading_forecast_comparisons
                (comparison_id,forecast_id,payload)
                SELECT %s,f.forecast_id,%s::jsonb FROM ag_catalog.trading_forecasts f
                WHERE f.project_id=%s AND f.deck_id=%s AND f.card_id=%s AND f.forecast_id=%s
                RETURNING comparison_id''',
                (comparison_id, json.dumps(result, allow_nan=False), project_id, deck_id, card_id, forecast_id))
            if not cursor.fetchone():
                raise TradingBoundaryError('trading_forecast_not_found')
    except psycopg.Error:
        return {**result, 'persistence': {'status': 'unconfirmed', 'reference': comparison_id,
                'reason': 'Comparison completed; its optional save was not confirmed. Original forecast is unchanged.'}}
    return {**result, 'comparisonId': comparison_id, 'persistence': {'status': 'saved'}}


def compare_forecast(project_id: str, deck_id: str, card_id: str, forecast_id: str) -> dict[str, Any]:
    from datetime import datetime, timezone
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
    from app.python_models.trading_forecast import _bar_windows, _timestamp, _valid_bar
    import pandas as pd
    forecast = read_forecasts(project_id, deck_id, card_id, forecast_id)
    if forecast.get("kind") == "validation":
        raise TradingBoundaryError("validation_has_its_own_held_out_comparison")
    if not forecast.get("points"):
        raise TradingBoundaryError("forecast_has_no_forward_output")
    points = forecast["points"]
    data = forecast["marketData"]
    first, last = _timestamp(points[0]["timestamp"]), _timestamp(points[-1]["timestamp"])
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    provenance = {'forecastId': forecast_id, 'evaluatedAt': now.isoformat(),
                  'evaluationKind': 'retrospective_observation', 'producer': 'application_forecast_comparison',
                  'forecastGeneratedAt': forecast.get('generatedAt'), 'sourceCutoff': forecast.get('cutoff')}
    if first > now:
        return {**provenance, "status": "pending", "actual": [], "metrics": None,
                "diagnostics": "Forecast target bars have not occurred yet."}
    if not forecast.get("history"):
        raise TradingBoundaryError("forecast_has_no_forward_output")
    bars = get_historical_bars(AlpacaInstrumentRef(symbol=data["symbol"]), data["timeframe"],
                               start=first.isoformat(), end=min(now, last + pd.Timedelta(days=1)).isoformat(),
                               limit=1000, feed=data["feed"])
    if bars.status != "available":
        return {**provenance, "status": bars.status, "actual": [], "metrics": None, "diagnostics": bars.diagnostics}
    windows = dict(_bar_windows(first, last, data["timeframe"]))
    actual = { _timestamp(bar.timestamp): asdict(bar) for bar in bars.bars
               if _valid_bar(asdict(bar)) and _timestamp(bar.timestamp) in windows
               and windows[_timestamp(bar.timestamp)] <= now }
    matched = [(point, actual[_timestamp(point["timestamp"])]) for point in points
               if point.get("valid") and _timestamp(point["timestamp"]) in actual]
    baseline = forecast["history"][-1]["close"]
    metrics = None
    if matched:
        sign = lambda value: (value > 0) - (value < 0)
        metrics = {
            "matchedBars": len(matched), "horizon": len(points),
            "closeMae": sum(abs(p["close"] - a["close"]) for p, a in matched) / len(matched),
            "lastCloseBaselineMae": sum(abs(baseline - a["close"]) for _, a in matched) / len(matched),
            "closeInsidePredictedRange": sum(p["low"] <= a["close"] <= p["high"] for p, a in matched) / len(matched),
            "highMae": sum(abs(p["high"] - a["high"]) for p, a in matched) / len(matched),
            "lowMae": sum(abs(p["low"] - a["low"]) for p, a in matched) / len(matched),
            "terminalDirectionCorrect": (sign(points[-1]["close"] - baseline) == sign(actual[last]["close"] - baseline))
                if points[-1].get("valid") and last in actual else None,
        }
    return {**provenance, "status": "complete" if len(matched) == len(points) else "partial",
            "actual": [actual[_timestamp(point["timestamp"])] for point in points if _timestamp(point["timestamp"]) in actual],
            "metrics": metrics, "fetchedAt": bars.fetchedAt, 'marketData': data,
            "diagnostics": "Retrospective forecast comparison, not a backtest or calibrated interval. Invalid predictions excluded from metrics."}
