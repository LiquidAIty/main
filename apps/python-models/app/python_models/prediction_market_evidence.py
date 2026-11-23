# Entity: Trading
# Relationship: Reads sourced event markets on demand for research and preserves their indicative quote and resolution context.

from datetime import datetime, timezone
from functools import lru_cache
import json
from math import isfinite
import re
from time import time

import httpx

from app.python_models.trading_contract import TradingBoundaryError

_GAMMA = 'https://gamma-api.polymarket.com'
_SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def read_event_markets(*, query=None, market_slug=None):
    if bool(query) == bool(market_slug):
        raise TradingBoundaryError('prediction_market_choose_query_or_slug')
    query = ' '.join(query.split()) if isinstance(query, str) else None
    if query is not None and (not query or len(query) > 160):
        raise TradingBoundaryError('prediction_market_query_invalid')
    if market_slug and (len(market_slug) > 220 or not _SLUG.fullmatch(market_slug)):
        raise TradingBoundaryError('prediction_market_slug_invalid')
    return _read(query, market_slug, int(time()) // 60)


def _number(value, maximum=None):
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if isfinite(parsed) and parsed >= 0 and (maximum is None or parsed <= maximum) else None


def _array(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def _market(row, event, observed):
    slug, question, identity = row.get('slug'), row.get('question'), row.get('id')
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or not question or not identity:
        return None
    event_slug = event.get('slug') if event else None
    event_slug = event_slug if isinstance(event_slug, str) and _SLUG.fullmatch(event_slug) else slug
    names, prices = _array(row.get('outcomes')), _array(row.get('outcomePrices'))
    references = [{'outcome': name, 'indicativePrice': _number(prices[i], 1) if i < len(prices) else None}
                  for i, name in enumerate(names[:20]) if isinstance(name, str)]
    live = row.get('active') is True and row.get('closed') is False
    return {'marketId': str(identity), 'marketSlug': slug, 'eventSlug': event_slug, 'question': question,
            'status': 'active' if live else 'closed' if row.get('closed') is True else 'unavailable',
            'outcomes': references, 'resolutionRules': row.get('description') or (event or {}).get('description'),
            'resolutionSource': row.get('resolutionSource') or (event or {}).get('resolutionSource'),
            'eventDeadline': row.get('endDate') or (event or {}).get('endDate'),
            'expectedResolutionAt': row.get('resolutionDate'), 'observedAt': observed,
            'providerUpdatedAt': row.get('updatedAt'), 'quoteTimestamp': None, 'quoteStatus': 'indicative_unverified_time',
            'firstOutcomeBid': _number(row.get('bestBid'), 1) if len(references) == 2 else None,
            'firstOutcomeAsk': _number(row.get('bestAsk'), 1) if len(references) == 2 else None,
            'lastTradePrice': _number(row.get('lastTradePrice'), 1), 'liquidity': _number(row.get('liquidityNum') or row.get('liquidity')),
            'volume': _number(row.get('volumeNum') or row.get('volume')), 'marketUrl': f'https://polymarket.com/event/{event_slug}',
            'sourceUrl': f'{_GAMMA}/markets/slug/{slug}'}


@lru_cache(maxsize=64)
def _read(query, market_slug, _minute):
    path = f'/markets/slug/{market_slug}' if market_slug else '/public-search'
    params = None if market_slug else {'q': query, 'limit_per_type': 5, 'keep_closed_markets': 0,
                                       'search_tags': 'false', 'search_profiles': 'false'}
    observed = datetime.now(timezone.utc).isoformat()
    response_base = {'provider': 'Polymarket Gamma', 'observedAt': observed, 'readOnly': True,
                     'interpretation': 'Indicative event-market data. Compare with independent evidence before using it as context.'}
    try:
        response = httpx.get(_GAMMA + path, params=params, timeout=7, follow_redirects=False)
        if market_slug and response.status_code == 404:
            return {**response_base, 'status': 'no_market_found', 'markets': []}
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError('unexpected provider response')
    except (httpx.HTTPError, ValueError):
        return {**response_base, 'status': 'provider_unavailable', 'markets': []}
    if market_slug:
        candidates = [(payload, next(iter(_array(payload.get('events'))), {}))]
    else:
        candidates = [(row, event) for event in _array(payload.get('events'))[:5] if isinstance(event, dict)
                      for row in _array(event.get('markets'))[:8] if isinstance(row, dict)]
    markets = []
    for row, event in candidates:
        market = _market(row, event if isinstance(event, dict) else {}, observed)
        if market and (market_slug or market['status'] == 'active'):
            markets.append(market)
        if len(markets) >= 6:
            break
    return {**response_base, 'status': 'available' if markets else 'no_market_found', 'markets': markets}
