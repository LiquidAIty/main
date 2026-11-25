# Entity: Trading
# Relationship: Runs upstream stock setup and holding-review questions with observed bars and immutable trade references.

from datetime import date
import json
from math import isfinite
from pathlib import Path
import sys


def request_from_source(checkout, request):
    sys.path[:0] = [str(checkout / 'src'), str(checkout / 'sdk')]
    import anchor
    import jev
    import pandas as pd
    import strategy

    frame = pd.DataFrame(request['bars']).set_index(pd.DatetimeIndex(
        [bar['timestamp'] for bar in request['bars']]))
    indicators = strategy.indicators(frame)
    last = indicators.iloc[-1]
    pivot = float(last['pivot'])
    state = {
        'recentDaily': [{name: float(row[name] / pivot * 100) for name in ('open', 'high', 'low', 'close')}
                        | {'volumeVs50SessionAverage': float(row['vol_ratio'])}
                        for _, row in indicators.tail(20).iterrows()],
        'baseDepth': float(last['base_depth']),
        'baseLengthWeeks': float(last['base_len_wk']),
        'relativeTo50SessionAverage': float(last['close'] / last['ma50'] - 1),
        'relativeTo200SessionAverage': float(last['close'] / last['ma200'] - 1),
    }
    position = request.get('position')
    if position:
        entry = position['entryPrice']
        freeze = anchor.Anchor(ticker=request['symbol'], decided_on=position['entryDate'],
                               source='liquidaity', base_top=position['anchorPrice'],
                               base_depth=0., base_len_wk=0.)
        held = indicators.loc[indicators.index.date > pd.Timestamp(position['entryDate']).date()]
        if held.empty:
            raise ValueError('No completed bars since the reference entry.')
        close = float(last['close'])
        state = dict(recentDaily=[{
            **{key: round(float(row[key]) / entry, 5) for key in ('open', 'high', 'low', 'close')},
            'volumeVs50SessionAverage': float(row['vol_ratio']),
        } for _, row in indicators.tail(20).iterrows()],
            heldSessions=len(held), gain=close / entry - 1, bestGain=float(held['high'].max()) / entry - 1,
            distanceFromFrozenAnchorPercent=freeze.distance_pct(close),
            stopRelativeToEntry=position['stopPrice'] / entry,
            targetRelativeToEntry=position['targetPrice'] / entry,
            horizonBars=request['horizon'])
        questions = jev.HOLDING_REVIEW
        name = 'holding_review_v3'
    else:
        weeks = frame.resample('W-FRI').agg(
            {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'mean'}).dropna().tail(16)
        state['weeklyBars'] = [
            {key: round(float(row[key]) / pivot * 100, 4) for key in ('open', 'high', 'low', 'close')}
            | {'volumeVs50SessionAverage': round(float(row['volume'] / last['vol50']), 4)}
            for _, row in weeks.iterrows()
        ]
        questions = {**jev.SHAPE_QUESTIONS, **{key: jev.ASSESS[key] for key in ('pattern', 'supply', 'prior_advance')}}
        name = 'liquidaity_setup_v1'
    state['observationScale'] = 'entry-relative multiples' if position else '13-week prior-high rebased to 100'
    fingerprint, prepared = jev.request_fingerprint(json.dumps(state, sort_keys=True, allow_nan=False), questions, name)
    return {
        'state': state, 'questions': {key: {**value, 'type': value['type'].lower()}
                                     for key, value in prepared['questions'].items()},
        'questionSet': jev.question_fingerprint(questions, name), 'sourceRequestFingerprint': fingerprint,
    }


def review(symbol, cutoff, horizon, position):
    from app.python_models.forecast_jev import observed_decisions
    from app.python_models.knowgraph_jev import JEV_MODEL
    from app.python_models.jev_upstream import TRADER_PIN, TRADER_SHA, completed_equity_bars, run_source, source_checkout
    from app.python_models.trading_contract import TradingBoundaryError

    if position is not None:
        try:
            entry = position['entryPrice']
            levels = (position['stopPrice'], entry, position['targetPrice'], position['anchorPrice'])
            if not all(type(value) in (int, float) and isfinite(value) and value > 0 for value in levels):
                raise ValueError
            if not levels[0] < entry < levels[2] or not 0 < (cutoff.date() - date.fromisoformat(position['entryDate'])).days <= 365:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise TradingBoundaryError('jev_trade_cc_invalid_simulated_entry_anchor_or_levels') from exc
    checkout = source_checkout('jev-trade-cc', TRADER_PIN, TRADER_SHA)
    bars = completed_equity_bars(symbol, cutoff, 260)
    request = {'bars': bars, 'position': position, 'symbol': symbol, 'horizon': horizon}
    prepared = run_source([sys.executable, '-I', '-B', '-X', 'utf8', __file__, str(checkout)], request)
    response = observed_decisions({'model': JEV_MODEL, 'state': prepared['state'], 'questions': prepared['questions']})
    answers = response['answers']
    key = 'action' if position else 'pattern'
    answer = answers[key]
    if answer.get('choice') not in prepared['questions'][key]['criteria'] or answer.get('type') != 'choice':
        raise TradingBoundaryError('jev_trade_cc_invalid_choice')
    outcome = {'hold': 'CONTINUE', 'sell': 'DETERIORATE', 'unclear': 'UNCERTAIN'}[answer['choice']] if position else answer['choice']
    return dict(status='complete', symbol=symbol, horizon=horizon if position else None,
                objective='observed holding condition' if position else 'observed setup and several-week follow-through',
                timeframe='1Day', cutoff=bars[-1]['availableAfter'],
                marketData=dict(symbol=symbol, timeframe='1Day', feed='iex', adjustment='raw'),
                history=bars[-26:], native=answers, normalized=dict(outcome=outcome),
                model=response.get('model'), position=position, qualification='NOT_EVALUATED',
                source=dict(repository='https://github.com/michaelpersonal/jev-trade-cc',
                            revision=TRADER_PIN, license='MIT', modules=['jev.py', 'strategy.py', 'anchor.py']),
                **{key: prepared[key] for key in ('questionSet', 'sourceRequestFingerprint')})


def technical_setup(project, deck, card, symbol):
    from datetime import datetime, timezone
    import re
    from uuid import uuid4
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_forecast_store import require_forecast_card, save_forecast

    grant = 'trading.technical_setup'
    author = require_forecast_card(project, deck, card, grant=grant)
    if author['runtime_profile'] != 'bear':
        raise TradingBoundaryError('technical_setup_requires_saved_hedger')
    symbol = symbol.strip().upper()
    if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', symbol):
        raise TradingBoundaryError('technical_setup_requires_us_equity_symbol')
    result = review(symbol, datetime.now(timezone.utc), 5, None)
    result.update(kind='jev_trade_cc_review', component='jev.trade_setup', forecastId=str(uuid4()))
    save_forecast(project, deck, card, result, str(author['current_revision_id']), grant=grant)
    return result


def review_execution(project, deck, card, execution_id, symbol, horizon):
    from datetime import datetime, timezone
    from uuid import uuid4
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_forecast_store import require_forecast_card, save_forecast

    grant = 'trading.review_position'
    author = require_forecast_card(project, deck, card, grant=grant)
    if author['runtime_profile'] != 'trading':
        raise TradingBoundaryError('position_review_requires_saved_trader')
    symbol = symbol.strip().upper()
    position = paper_position(project, deck, card, {'executionId': execution_id}, symbol)
    result = review(symbol, datetime.now(timezone.utc), horizon, position)
    result.update(kind='jev_trade_cc_review', component='jev.position_review', positionMode='paper', forecastId=str(uuid4()))
    save_forecast(project, deck, card, result, str(author['current_revision_id']), grant=grant)
    return result


def paper_position(project, deck, card, reference, symbol):
    from uuid import UUID
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_paper_orders import read_portfolio_order

    try:
        if 'executionId' in reference:
            identity = {'execution_id': str(UUID(reference['executionId']))}
        else:
            identifier = str(UUID(reference['planId']))
            revision = reference['revision']
            if type(revision) is not int or revision < 1:
                raise ValueError
            identity = {'plan_id': identifier, 'revision': revision}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise TradingBoundaryError('jev_trade_cc_exact_paper_execution_required') from exc
    if 'execution_id' in identity:
        receipt = read_portfolio_order(project, deck, card, execution_id=identity['execution_id'])
    else:
        receipt = read_portfolio_order(project, deck, card, identity['plan_id'], identity['revision'])
    entry = receipt.get('entry') or {}
    if (receipt.get('managementStatus') not in {'open', 'broker_protection_active'}
            or not entry.get('filledAt') or entry.get('side') != 'buy'
            or entry.get('symbol') != symbol or not receipt.get('openQuantity')):
        raise TradingBoundaryError('jev_trade_cc_needs_confirmed_open_long_equity_fill')
    stop = next((leg['stopPrice'] for leg in receipt['closes'] if leg.get('stopPrice')), None)
    target = next((leg['limitPrice'] for leg in receipt['closes'] if leg.get('limitPrice')), None)
    if not all((stop, target, entry.get('limitPrice'), entry.get('averageFillPrice'))):
        raise TradingBoundaryError('jev_trade_cc_needs_booked_entry_stop_and_target')
    return dict(entryDate=str(entry['filledAt'])[:10], entryPrice=float(entry['averageFillPrice']),
                anchorPrice=float(entry['limitPrice']), stopPrice=float(stop), targetPrice=float(target),
                entryThesis=receipt.get('entryThesis'), entryOrderId=entry['orderId'],
                openQuantity=receipt['openQuantity'], anchorSource='original paper entry limit',
                **({'executionId': identity['execution_id']} if 'execution_id' in identity else
                   {'planId': identifier, 'revision': revision}))


if __name__ == '__main__':
    print(json.dumps(request_from_source(Path(sys.argv[1]), json.load(sys.stdin)), allow_nan=False))
