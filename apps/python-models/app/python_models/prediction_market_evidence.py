# Entity: Trading
# Relationship: Reads sourced event markets on demand for research and preserves their indicative quote and resolution context.

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from math import isfinite
import re
from time import time

import httpx

from app.python_models.trading_contract import TradingBoundaryError

_GAMMA = 'https://gamma-api.polymarket.com'
_SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def read_event_markets(*, query=None, market_slug=None, include_history=False, scope=None, subject=None):
    if bool(query) == bool(market_slug):
        raise TradingBoundaryError('prediction_market_choose_query_or_slug')
    query = ' '.join(query.split()) if isinstance(query, str) else None
    if query is not None and (not query or len(query) > 160):
        raise TradingBoundaryError('prediction_market_query_invalid')
    if market_slug and (len(market_slug) > 220 or not _SLUG.fullmatch(market_slug)):
        raise TradingBoundaryError('prediction_market_slug_invalid')
    return _read(query, market_slug, int(time()) // 60, include_history, scope, subject)


@lru_cache(maxsize=32)
def _price_points(token, minute):
    response = httpx.get('https://clob.polymarket.com/prices-history',
        params={"market":token, "interval":"1m", "fidelity":360}, timeout=7, follow_redirects=False)
    response.raise_for_status()
    points = response.json()["history"]
    values = {row["t"]: _number(row.get("p"), 1) for row in points
              if isinstance(row, dict) and type(row.get("t")) is int and row["t"] > 0}
    return [{"timestamp": datetime.fromtimestamp(t, timezone.utc).isoformat(), "value": value}
            for t, value in sorted(values.items()) if value is not None]


def _history(market):
    """Use the exact outcome token supplied by Gamma for each named contract."""
    outcomes, tokens = _array(market.get("outcomes")), _array(market.get("clobTokenIds"))
    series = []
    failed = 0
    for label,token in zip(outcomes[:6], tokens[:6]):
        if not isinstance(label,str) or not isinstance(token,str) or not re.fullmatch(r'[0-9]{1,80}',token):
            continue
        try:
            series.append({"outcome":label,"points":_price_points(token,int(time()) // 300)})
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
            failed += 1
    status = ("partial" if failed else "available") if any(row["points"] for row in series) else (
        "provider_unavailable" if failed else "no_history")
    return {"status":status,
            "provider":"Polymarket CLOB","series":series}


def _number(value, maximum=None):
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if isfinite(parsed) and parsed >= 0 and (maximum is None or parsed <= maximum) else None


@lru_cache(maxsize=32)
def read_market_activity(slug: str, _minute: int):
    """Read one real book snapshot and a bounded matched-trades page for the exact market."""
    if not _SLUG.fullmatch(slug) or len(slug) > 220:
        raise TradingBoundaryError("prediction_market_slug_invalid")
    response = httpx.get(f"{_GAMMA}/markets/slug/{slug}", timeout=8, follow_redirects=False)
    response.raise_for_status()
    market = response.json()
    if not isinstance(market, dict) or market.get("slug") != slug:
        raise TradingBoundaryError("prediction_market_identity_mismatch")
    tokens = _array(market.get("clobTokenIds"))
    labels = _array(market.get("outcomes"))
    token = tokens[0] if tokens else None
    condition = market.get("conditionId")
    if not isinstance(condition, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", condition):
        return {"status":"unavailable"}
    quote = None
    trades = None
    with ThreadPoolExecutor(max_workers=2) as executor:
        book_read = executor.submit(httpx.get, "https://clob.polymarket.com/book",
            params={"token_id":token}, timeout=8, follow_redirects=False) if isinstance(token,str) and token.isdecimal() else None
        trade_read = executor.submit(httpx.get,"https://data-api.polymarket.com/v2/trades",
            params={"condition":condition,"limit":200}, timeout=10, follow_redirects=False)
        if book_read:
            try:
                book_reply = book_read.result()
                book_reply.raise_for_status()
                book = book_reply.json()
                if book.get("asset_id") == token and book.get("market") == condition:
                    sides = [[price for level in book.get(side,[]) if isinstance(level,dict)
                              if (price:=_number(level.get("price"),1)) is not None] for side in ("bids","asks")]
                    stamp = int(book["timestamp"])
                    moment = datetime.fromtimestamp(stamp/1000,timezone.utc)
                    quote = {"timestamp":moment.isoformat(), "outcome":labels[0] if labels else None,
                             "bid":max(sides[0],default=None),"ask":min(sides[1],default=None),
                             "source":"Polymarket CLOB"}
            except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OSError, OverflowError):
                pass
        try:
            traded = trade_read.result()
            traded.raise_for_status()
            payload = traded.json()
            rows = []
            for row in payload["data"]:
                if not isinstance(row,dict) or row.get("condition_id") != condition:
                    continue
                size, price, stamp = _number(row.get("size")), _number(row.get("price"),1), row.get("timestamp")
                if size is not None and price is not None and type(stamp) is int and 0 < stamp < 253402300799:
                    rows.append((stamp,size*price))
            bins = {}
            for stamp,value in rows:
                bucket = (stamp//3600)*3600
                bins[bucket] = bins.get(bucket,0)+value
            trades = {"points":[{"timestamp":datetime.fromtimestamp(stamp,timezone.utc).isoformat(),"value":value}
                                 for stamp,value in sorted(bins.items())],
                      "tradeCount":len(rows),"firstTradeAt":datetime.fromtimestamp(min(row[0] for row in rows),timezone.utc).isoformat() if rows else None,
                      "partial":bool(payload.get("pagination",{}).get("next_cursor")), "source":"Polymarket Data API"}
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            pass
    return {"status":"available" if quote or trades else "provider_unavailable",
            "marketSlug":slug,"quote":quote,"trades":trades}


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
    resolved = row.get('resolved') is True or str(row.get('umaResolutionStatus','')).lower() == 'resolved'
    return {'marketId': str(identity), 'marketSlug': slug, 'eventSlug': event_slug, 'question': question,
            'status': 'resolved' if resolved else 'active' if live else 'closed' if row.get('closed') is True else 'unavailable',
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


def _requested_market(market, event, subject, scope, observed):
    if subject:
        def normalized(text):
            return " ".join(re.findall(r"\w+", str(text or "").casefold()))
        name = normalized(subject)
        labels = (market["question"], event.get("title"), market["eventSlug"])
        if not name or not any(f" {name} " in f" {normalized(label)} " for label in labels):
            return False
    if scope == "historical":
        return market["status"] in {"closed", "resolved"}
    if scope != "active":
        return True
    if market["status"] != "active":
        return False
    try:
        deadline = datetime.fromisoformat(str(market["eventDeadline"]).replace("Z", "+00:00"))
        if deadline.tzinfo and deadline <= datetime.fromisoformat(observed):
            return False
    except ValueError:
        pass
    return True


@lru_cache(maxsize=64)
def _read(query, market_slug, _minute, include_history=False, scope=None, subject=None):
    path = f'/markets/slug/{market_slug}' if market_slug else '/public-search'
    params = None if market_slug else {'q': query, 'limit_per_type': 5, 'keep_closed_markets': int(scope == 'historical'),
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
    identified = []
    for row, event in candidates:
        event = event if isinstance(event, dict) else {}
        market = _market(row, event, observed)
        if market and (not market_slug or market["marketSlug"] == market_slug) and (
                include_history or market_slug or market['status'] == 'active') and _requested_market(
                    market, event, subject, scope, observed):
            identified.append((market,row))
        if len(identified) >= (4 if include_history else 6):
            break
    markets = [market for market,_ in identified]
    if include_history and identified:
        with ThreadPoolExecutor(max_workers=4) as executor:
            for market,history in zip(markets,executor.map(_history,(row for _,row in identified)),strict=True):
                market["priceHistory"] = history
        markets.sort(key=lambda market: (
            not any(series["points"] for series in market["priceHistory"]["series"]),
            market["status"] != "active",
        ))
    return {**response_base, 'status': 'available' if markets else 'no_market_found', 'markets': markets}
