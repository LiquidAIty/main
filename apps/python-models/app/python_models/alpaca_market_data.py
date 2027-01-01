"""Alpaca read-only paper/market-data provider boundary — WorldSignals rail.

Read-only only. This module NEVER places an order, mutates a position/account/watchlist,
streams, polls, or touches a live trading endpoint. It exposes three bounded reads:

  * ``get_market_snapshot``         — latest snapshot for an explicit instrument
  * ``get_historical_bars``         — bounded historical bars for an explicit instrument
  * ``get_paper_account_readiness`` — paper account availability/status ONLY

Credentials come from the environment only (paper family), are never returned, logged,
or placed in any result. Live-mode credentials are rejected for this lane. When
credentials are absent the providers return the honest ``provider_unconfigured`` status;
provider/HTTP failures return ``provider_error``. Nothing is ever fabricated.
"""
# Entity: Market Data
# Relationship: This file performs bounded read-only Alpaca requests and reports raw bar provenance, coverage limits, and chronological price-performance summaries without order authority.
# Entity: Credentials
# Relationship: This file consumes validated paper-provider credentials without returning, logging, or forwarding their secret values.

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional

# Credential resolution lives in the shared typed config boundary; this
# provider module consumes it and never reads os.getenv directly.
from app.python_models.provider_config import (
    AlpacaCredentials,
    DEFAULT_DATA_URL,
    DEFAULT_PAPER_TRADING_URL,
    DEFAULT_STREAM_URL,
    INVALID_CONFIG,
    MODE_PAPER,
    MODE_UNAVAILABLE,
    resolve_alpaca_credentials,
)

PROVIDER = "alpaca"

STATUS_AVAILABLE = "available"
STATUS_EMPTY = "empty"  # valid response, no bars in the requested window
STATUS_UNCONFIGURED = "provider_unconfigured"
STATUS_ERROR = "provider_error"
STATUS_INVALID = "invalid_response"
STATUS_INVALID_CONFIG = INVALID_CONFIG

MAX_BARS_LIMIT = 1000
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
ALLOWED_FEEDS = frozenset({"iex", "sip", "otc"})
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,31}$")
_CRYPTO_PAIR = re.compile(r"^[A-Z0-9]{1,12}/[A-Z0-9]{1,12}$")
_TIMEFRAME = re.compile(r"^[1-9][0-9]{0,3}(?:Min|Hour|Day|Week|Month)$")

# A transport is callable(url, headers) -> parsed JSON dict. Injected in tests so
# mapping/validation run deterministically against labeled protocol fixtures with no
# network and no live endpoint.
Transport = Callable[[str, dict[str, str]], dict[str, Any]]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _freshness(observed_at: Optional[str], fetched_at: str) -> Optional[str]:
    if not observed_at:
        return None
    try:
        observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        fetched = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        return f"age_seconds={max(int((fetched - observed).total_seconds()), 0)}"
    except (ValueError, AttributeError):
        return None


def _auth_headers(creds: AlpacaCredentials) -> dict[str, str]:
    return {
        "APCA-API-KEY-ID": creds.key_id,
        "APCA-API-SECRET-KEY": creds.secret_key,
        "Accept": "application/json",
    }


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_ALPACA_OPENER = urllib.request.build_opener(_RejectRedirects())


def _default_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    with _ALPACA_OPENER.open(request, timeout=20) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("alpaca_response_too_large")
        return json.loads(raw.decode("utf-8"))


# ---------------------------------------------------------------------------
# Market data: snapshot + historical bars.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AlpacaInstrumentRef:
    symbol: str
    assetClass: str = "us_equity"

    def is_explicit(self) -> bool:
        return bool((self.symbol or "").strip())


@dataclass(frozen=True)
class MarketSnapshot:
    provider: str
    feed: Optional[str]
    symbol: str
    status: str
    fetchedAt: str
    observedAt: Optional[str] = None
    latestTradePrice: Optional[float] = None
    latestQuoteBid: Optional[float] = None
    latestQuoteAsk: Optional[float] = None
    quoteObservedAt: Optional[str] = None
    freshness: Optional[str] = None
    diagnostics: Optional[str] = None
    quoteStatus: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MarketBar:
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class HistoricalBars:
    provider: str
    feed: Optional[str]
    symbol: str
    timeframe: str
    status: str
    fetchedAt: str
    start: Optional[str] = None
    end: Optional[str] = None
    bars: list[MarketBar] = field(default_factory=list)
    diagnostics: Optional[str] = None
    truncated: bool = False
    assetClass: str = "us_equity"

    def to_dict(self) -> dict[str, Any]:
        # Keep the bounded summary ahead of the long raw series in model tool output.
        return {"barCount": len(self.bars), "adjustment": "raw", "assetClass": self.assetClass,
                "timestampMeaning": "Bar-start/session labels, not trade execution or market-close timestamps.",
                "summary": _historical_summary(self), **asdict(self)}


def _historical_summary(history: HistoricalBars) -> dict[str, Any]:
    """Exact observed close-series arithmetic, never a forecast or calendar-completeness claim."""
    summary: dict[str, Any] = {
        "status": "unavailable", "basis": "raw close-to-close price performance; dividends excluded",
        "calendarCompletenessVerified": False, "truncated": history.truncated,
    }
    if history.status != STATUS_AVAILABLE or history.diagnostics or len(history.bars) < 2:
        return {**summary, "reason": history.diagnostics or "at_least_two_valid_bars_required"}
    try:
        rows = sorted(history.bars, key=lambda b: datetime.fromisoformat(b.timestamp.replace("Z", "+00:00")))
        times = [datetime.fromisoformat(b.timestamp.replace("Z", "+00:00")) for b in rows]
        if len(set(times)) != len(rows) or any(t.tzinfo is None for t in times):
            return {**summary, "reason": "duplicate_or_invalid_bar_timestamps"}
        if any(not all(math.isfinite(v) and v > 0 for v in (b.open, b.high, b.low, b.close))
               or b.high < max(b.open, b.close, b.low) or b.low > min(b.open, b.close)
               for b in rows):
            return {**summary, "reason": "invalid_observed_prices"}
    except (TypeError, ValueError):
        return {**summary, "reason": "invalid_observed_bars"}
    peak, drawdown, peak_at, trough_at = rows[0], 0.0, None, None
    for bar in rows:
        if bar.close > peak.close:
            peak = bar
        decline = bar.close / peak.close - 1
        if decline < drawdown:
            drawdown, peak_at, trough_at = decline, peak.timestamp, bar.timestamp
    return {**summary, "status": "available", "firstBarAt": rows[0].timestamp,
            "lastBarAt": rows[-1].timestamp, "firstClose": rows[0].close, "lastClose": rows[-1].close,
            "priceReturnPercent": 100 * (rows[-1].close / rows[0].close - 1),
            "maxDrawdownPercent": 100 * drawdown, "drawdownPeakAt": peak_at, "drawdownTroughAt": trough_at}


@dataclass(frozen=True)
class PaperAccountReadiness:
    provider: str
    status: str  # available | provider_unconfigured | provider_error | invalid_response
    mode: str
    fetchedAt: str
    accountStatus: Optional[str] = None  # e.g. "ACTIVE" — status only, no balances
    diagnostics: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _resolve_paper_creds(
    credentials: Optional[AlpacaCredentials],
    env: Mapping[str, str] | None,
) -> tuple[Optional[AlpacaCredentials], Optional[str]]:
    """Return (paper_credentials, blocking_status). blocking_status is a STATUS_* when
    the lane must not proceed (unconfigured / live rejected)."""
    creds = credentials if credentials is not None else resolve_alpaca_credentials(env)
    if creds is None:
        return None, STATUS_UNCONFIGURED
    if (
        creds.mode != MODE_PAPER
        or creds.data_url != DEFAULT_DATA_URL
        or creds.paper_trading_url != DEFAULT_PAPER_TRADING_URL
        or creds.stream_url != DEFAULT_STREAM_URL
    ):
        return None, STATUS_INVALID_CONFIG
    return creds, None


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _validated_symbol(instrument: AlpacaInstrumentRef, *, allow_crypto: bool = False) -> str:
    if not isinstance(instrument, AlpacaInstrumentRef):
        raise ValueError("alpaca_explicit_instrument_required")
    symbol = str(instrument.symbol or "").strip().upper()
    if allow_crypto and instrument.assetClass == "crypto" and _CRYPTO_PAIR.fullmatch(symbol):
        return symbol
    if instrument.assetClass != "us_equity" or _SYMBOL.fullmatch(symbol) is None:
        raise ValueError("alpaca_instrument_invalid")
    return symbol


def _validated_feed(value: str) -> str:
    feed = str(value or "").strip().lower()
    if feed not in ALLOWED_FEEDS:
        raise ValueError("alpaca_feed_invalid")
    return feed


def _validated_timestamp(value: Optional[str], field: str) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"alpaca_{field}_invalid") from error
    if parsed.tzinfo is None:
        raise ValueError(f"alpaca_{field}_invalid")
    return text


def read_option_open_interest(instrument: AlpacaInstrumentRef, *, strike_low: float, strike_high: float,
                              first_expiration: str, last_expiration: str, deliverables: bool = False,
                              page_size: int = 500, page_budget: int = 3,
                              transport: Optional[Transport] = None):
    """Read a bounded chain of dated interest from the existing paper credential."""
    symbol = _validated_symbol(instrument)
    creds, blocking = _resolve_paper_creds(None, None)
    if blocking:
        return dict(status=blocking, rows=[])
    url = f'{creds.paper_trading_url}/v2/options/contracts'
    params = dict(underlying_symbols=symbol, strike_price_gte=strike_low, strike_price_lte=strike_high,
                  expiration_date_gte=first_expiration, expiration_date_lte=last_expiration, limit=page_size)
    if deliverables:
        params['show_deliverables'] = 'true'
    return _read_evidence_pages(transport or _default_get, url, _auth_headers(creds), params, 'option_contracts', page_budget)


def read_indicative_option_snapshots(contracts: list[str]):
    creds, blocking = _resolve_paper_creds(None, None)
    if blocking or not 1 <= len(contracts) <= 100 or not all(re.fullmatch(r'[A-Z0-9]+', code) for code in contracts):
        return dict(status='unavailable', rows={})
    url = f'{creds.data_url}/v1beta1/options/snapshots'
    query = urllib.parse.urlencode(dict(symbols=','.join(contracts), feed='indicative'))
    try:
        payload = _default_get(f'{url}?{query}', _auth_headers(creds))
        rows = payload.get('snapshots')
        if not isinstance(rows, dict) or payload.get('next_page_token'):
            return dict(status='unavailable', rows={})
    except (urllib.error.URLError, TypeError, ValueError, AttributeError):
        return dict(status='unavailable', rows={})
    return dict(status='available' if rows else 'unavailable', rows=rows, feed='indicative', fetchedAt=_now_iso())


def read_option_bars(symbols: list[str], *, start: str, end: str, page_budget: int = 4,
                     transport: Optional[Transport] = None):
    """Read bounded historical daily bars for explicit listed option contracts."""
    if (not isinstance(symbols, list) or not 1 <= len(symbols) <= 100
            or len(set(symbols)) != len(symbols)
            or any(not isinstance(symbol, str) or not re.fullmatch(r'[A-Z0-9]{1,32}', symbol) for symbol in symbols)):
        raise ValueError('alpaca_option_symbols_invalid')
    start, end = _validated_timestamp(start, 'start'), _validated_timestamp(end, 'end')
    creds, blocking = _resolve_paper_creds(None, None)
    if blocking:
        return dict(status=blocking, rows={}, incomplete=False)
    rows: dict[str, list[dict[str, Any]]] = {}
    token = None
    for _ in range(max(1, page_budget)):
        params = dict(symbols=','.join(symbols), timeframe='1Day', start=start, end=end,
                      limit=1000, sort='asc')
        if token:
            params['page_token'] = token
        url = f'{creds.data_url}/v1beta1/options/bars?{urllib.parse.urlencode(params)}'
        try:
            payload = (transport or _default_get)(url, _auth_headers(creds))
            if not isinstance(payload, dict) or not isinstance(payload.get('bars', {}), dict):
                return dict(status=STATUS_INVALID, rows={}, incomplete=False)
            page = payload.get('bars') or {}
            for symbol, bars in page.items():
                if symbol in symbols and isinstance(bars, list):
                    rows.setdefault(symbol, []).extend(bars)
            token = payload.get('next_page_token')
        except (urllib.error.URLError, TypeError, ValueError, AttributeError):
            return dict(status=STATUS_ERROR, rows={}, incomplete=False)
        if not token:
            return dict(status=STATUS_AVAILABLE if any(rows.values()) else STATUS_EMPTY,
                        rows=rows, incomplete=False, fetchedAt=_now_iso())
    return dict(status='incomplete', rows=rows, incomplete=True, fetchedAt=_now_iso())


def read_equity_tape(instrument: AlpacaInstrumentRef, *, start: str, end: str, feed: str,
                     transport: Optional[Transport] = None, include_quotes: bool = True):
    """Read completed-window trades and quotes with separately reported completeness."""
    symbol = urllib.parse.quote(_validated_symbol(instrument), safe='')
    start, end = _validated_timestamp(start, 'start'), _validated_timestamp(end, 'end')
    feed = _validated_feed(feed)
    creds, blocking = _resolve_paper_creds(None, None)
    fields = ('trades', 'quotes') if include_quotes else ('trades',)
    if blocking:
        return {name:dict(status=blocking, rows=[]) for name in fields}
    params = dict(start=start, end=end, feed=feed, sort='asc', limit=1000)
    return {name: _read_evidence_pages(transport or _default_get, f'{creds.data_url}/v2/stocks/{symbol}/{name}',
                    _auth_headers(creds), params, name, 4) for name in fields}


def read_last_equity_quote(instrument: AlpacaInstrumentRef, *, start: str, end: str, feed: str = 'iex'):
    """Return the newest valid quote in a completed interval, with its original time."""
    symbol = urllib.parse.quote(_validated_symbol(instrument), safe='')
    start, end = _validated_timestamp(start, 'start'), _validated_timestamp(end, 'end')
    creds, blocking = _resolve_paper_creds(None, None)
    if blocking:
        return None
    params = urllib.parse.urlencode(dict(start=start, end=end, feed=_validated_feed(feed), sort='desc', limit=100))
    try:
        payload = _default_get(f'{creds.data_url}/v2/stocks/{symbol}/quotes?{params}', _auth_headers(creds))
        first, last = (datetime.fromisoformat(value.replace('Z', '+00:00')) for value in (start, end))
        for row in payload.get('quotes') or []:
            try:
                observed = datetime.fromisoformat(row['t'].replace('Z', '+00:00'))
                bid, ask = float(row['bp']), float(row['ap'])
                if first <= observed < last and 0 < bid <= ask and math.isfinite(ask):
                    return dict(bid=bid, ask=ask, observedAt=row['t'], feed=feed)
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
    except (urllib.error.URLError, ValueError, TypeError, AttributeError):
        return None
    return None


def _read_evidence_pages(send, url, headers, params, field, max_pages):
    rows, seen, token = [], set(), None
    fetched = _now_iso()
    try:
        for _ in range(max_pages):
            query = {**params, **({'page_token':token} if token else {})}
            payload = send(f'{url}?{urllib.parse.urlencode(query)}', headers)
            page = payload.get(field)
            if page is None and field in payload:
                page = []
            if not isinstance(page, list) or not all(isinstance(item, dict) for item in page):
                raise ValueError('Unexpected market evidence response.')
            rows.extend(page)
            token = payload.get('next_page_token')
            if not token:
                return dict(status='available' if rows else 'empty', rows=rows, fetchedAt=fetched)
            if token in seen:
                raise ValueError('Repeated evidence page.')
            seen.add(token)
    except urllib.error.HTTPError as error:
        return dict(status='unavailable', reason=f'Alpaca returned HTTP {error.code}.', rows=[])
    except (urllib.error.URLError, TypeError, ValueError, AttributeError):
        return dict(status='unavailable', reason='Alpaca market evidence response was unavailable.', rows=[])
    return dict(status='incomplete', reason='Market evidence exceeded the bounded complete-page budget.', rows=[])


def get_market_snapshot(
    instrument: AlpacaInstrumentRef,
    *,
    feed: str = "iex",
    transport: Optional[Transport] = None,
    credentials: Optional[AlpacaCredentials] = None,
    env: Mapping[str, str] | None = None,
) -> MarketSnapshot:
    """Latest market snapshot for an EXPLICIT instrument (read-only)."""
    symbol = _validated_symbol(instrument)
    feed = _validated_feed(feed)
    fetched = _now_iso()
    creds, blocking = _resolve_paper_creds(credentials, env)
    if blocking is not None:
        return MarketSnapshot(
            provider=PROVIDER, feed=None, symbol=symbol, status=blocking,
            fetchedAt=fetched,
            diagnostics=(
                "alpaca paper credentials not configured"
                if blocking == STATUS_UNCONFIGURED
                else "alpaca paper configuration invalid"
            ),
        )
    encoded_symbol = urllib.parse.quote(symbol, safe="")
    query = urllib.parse.urlencode({"feed": feed})
    url = f"{creds.data_url}/v2/stocks/{encoded_symbol}/snapshot?{query}"
    send = transport or _default_get
    try:
        payload = send(url, _auth_headers(creds))
    except urllib.error.HTTPError as exc:
        reason=({401:'alpaca_authentication_required',403:'alpaca_feed_permission_denied',
                 404:'alpaca_symbol_not_found',422:'alpaca_invalid_symbol_or_request'}).get(exc.code,'alpaca_request_failed')
        return MarketSnapshot(provider=PROVIDER,feed=feed,symbol=symbol,status=STATUS_ERROR,
                              fetchedAt=fetched,diagnostics=f'{reason}: HTTP {exc.code}')
    except urllib.error.URLError as exc:
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_ERROR,
                              fetchedAt=fetched, diagnostics=f"alpaca_request_failed: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_ERROR,
                              fetchedAt=fetched, diagnostics=f"alpaca_transport_error: {type(exc).__name__}")
    if not isinstance(payload, dict):
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_invalid_snapshot_shape")
    trade = payload.get("latestTrade") or {}
    quote = payload.get("latestQuote") or {}
    if not isinstance(trade, dict) or not isinstance(quote, dict):
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_invalid_snapshot_shape")
    observed = str(trade.get("t") or quote.get("t") or "").strip() or None
    try:
        observed = _validated_timestamp(observed, "snapshot_timestamp")
    except ValueError:
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_invalid_snapshot_timestamp")
    if observed is None:
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_snapshot_timestamp_missing")
    try:
        quote_observed = _validated_timestamp(quote.get("t"), "snapshot_quote_timestamp")
    except ValueError:
        quote_observed = None
    price = _as_float(trade.get("p"))
    bid = _as_float(quote.get("bp"))
    ask = _as_float(quote.get("ap"))
    if any(
        raw is not None and parsed is None
        for raw, parsed in (
            (trade.get("p"), price),
            (quote.get("bp"), bid),
            (quote.get("ap"), ask),
        )
    ):
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_invalid_snapshot_number")
    if price is None and bid is None and ask is None:
        return MarketSnapshot(provider=PROVIDER, feed=feed, symbol=symbol, status=STATUS_INVALID,
                              fetchedAt=fetched, diagnostics="alpaca_snapshot_value_missing")
    quote_status='two_sided' if bid is not None and ask is not None and 0<bid<=ask else 'unavailable'
    if quote_status=='unavailable' and transport is None and feed in ('iex','sip'):
        from datetime import timedelta
        from pandas_market_calendars import get_calendar

        now=datetime.fromisoformat(fetched)
        sessions=get_calendar('NYSE').schedule(start_date=(now-timedelta(days=10)).date(),end_date=now.date())
        active=sessions[(sessions.market_open<=now)&(sessions.market_close>now)]
        closed=sessions[sessions.market_close<=now]
        if active.empty and not closed.empty:
            close=closed.iloc[-1].market_close
            reference=read_last_equity_quote(instrument,start=(close-timedelta(minutes=15)).isoformat(),
                                              end=close.isoformat(),feed=feed)
            quote_status='market_closed'
            if reference:
                bid,ask,quote_observed=reference['bid'],reference['ask'],reference['observedAt']
                quote_status='last_regular_session'
    return MarketSnapshot(
        provider=PROVIDER,
        feed=feed,
        symbol=symbol,
        status=STATUS_AVAILABLE,
        fetchedAt=fetched,
        observedAt=observed,
        latestTradePrice=price,
        latestQuoteBid=bid,
        latestQuoteAsk=ask,
        quoteObservedAt=quote_observed,
        quoteStatus=quote_status,
        freshness=_freshness(observed, fetched),
    )


def get_historical_bars(
    instrument: AlpacaInstrumentRef,
    timeframe: str,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    limit: int = 100,
    feed: str = "iex",
    sort: str = "asc",
    transport: Optional[Transport] = None,
    credentials: Optional[AlpacaCredentials] = None,
    env: Mapping[str, str] | None = None,
) -> HistoricalBars:
    """Bounded historical bars for an EXPLICIT instrument + timeframe (read-only)."""
    symbol = _validated_symbol(instrument, allow_crypto=True)
    crypto = instrument.assetClass == "crypto"
    timeframe = str(timeframe or "").strip()
    if not timeframe:
        raise ValueError("alpaca_explicit_timeframe_required")
    if _TIMEFRAME.fullmatch(timeframe) is None:
        raise ValueError("alpaca_timeframe_invalid")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_BARS_LIMIT:
        raise ValueError(f"alpaca_bars_limit_out_of_range_1_{MAX_BARS_LIMIT}")
    feed = "crypto_us" if crypto else _validated_feed(feed)
    if sort not in {"asc", "desc"}:
        raise ValueError("alpaca_sort_invalid")
    start = _validated_timestamp(start, "start")
    end = _validated_timestamp(end, "end")
    if start and end:
        start_time = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end_time = datetime.fromisoformat(end.replace("Z", "+00:00"))
        if start_time > end_time:
            raise ValueError("alpaca_time_range_invalid")
    fetched = _now_iso()
    provenance = {"assetClass": instrument.assetClass, "fetchedAt": fetched, "start": start, "end": end}
    creds, blocking = _resolve_paper_creds(credentials, env)
    if blocking is not None:
        return HistoricalBars(provider=PROVIDER, feed=None, symbol=symbol, timeframe=timeframe,
                              status=blocking, **provenance,
                              diagnostics=(
                                  "alpaca paper credentials not configured"
                                  if blocking == STATUS_UNCONFIGURED
                                  else "alpaca paper configuration invalid"
                              ))
    params: list[tuple[str, str]] = [
        ("timeframe", timeframe),
        ("limit", str(limit)),
        ("sort", sort),
    ]
    if crypto:
        params.append(("symbols", symbol))
        path = "/v1beta3/crypto/us/bars"
    else:
        params.extend([("feed", feed), ("adjustment", "raw")])
        path = f"/v2/stocks/{urllib.parse.quote(symbol, safe='')}/bars"
    if start:
        params.append(("start", start))
    if end:
        params.append(("end", end))
    url = f"{creds.data_url}{path}?{urllib.parse.urlencode(params)}"
    send = transport or _default_get

    def read_page(address: str) -> dict[str, Any]:
        page = send(address, _auth_headers(creds))
        if crypto and isinstance(page, dict) and isinstance(page.get("bars"), dict):
            return {**page, "bars": page["bars"].get(symbol, [])}
        return page

    truncated = False
    try:
        payload = read_page(url)
        # A page may contain fewer than limit bars even when more are available.
        # Bound pagination and report incompleteness instead of inventing history.
        if isinstance(payload, dict) and isinstance(payload.get("bars"), list):
            payload = dict(payload)
            collected = list(payload["bars"])
            seen_tokens: set[str] = set()
            while payload.get("next_page_token") and len(collected) < limit and len(seen_tokens) < 10:
                token = str(payload["next_page_token"])
                if token in seen_tokens:
                    raise ValueError("alpaca_repeated_page_token")
                seen_tokens.add(token)
                page = read_page(url + "&" + urllib.parse.urlencode({"page_token": token}))
                if not isinstance(page, dict) or not isinstance(page.get("bars"), list):
                    raise ValueError("alpaca_invalid_bars_page")
                collected.extend(page["bars"])
                payload["next_page_token"] = page.get("next_page_token")
            if payload.get("next_page_token") and len(collected) < limit:
                raise ValueError("alpaca_pagination_limit")
            truncated = bool(payload.get("next_page_token")) or len(collected) > limit
            payload["bars"] = collected[:limit]
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        return HistoricalBars(provider=PROVIDER, feed=feed, symbol=symbol, timeframe=timeframe,
                              status=STATUS_ERROR, **provenance,
                              diagnostics=f"alpaca_request_failed: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001
        return HistoricalBars(provider=PROVIDER, feed=feed, symbol=symbol, timeframe=timeframe,
                              status=STATUS_ERROR, **provenance,
                              diagnostics=f"alpaca_transport_error: {type(exc).__name__}")
    if not isinstance(payload, dict) or "bars" not in payload:
        return HistoricalBars(provider=PROVIDER, feed=feed, symbol=symbol, timeframe=timeframe,
                              status=STATUS_INVALID, **provenance,
                              diagnostics="alpaca_invalid_bars_shape")
    raw_bars = payload.get("bars")
    if raw_bars is None:
        raw_bars = []  # valid response, empty window (e.g. no date range) — honest, not invented
    if not isinstance(raw_bars, list):
        return HistoricalBars(provider=PROVIDER, feed=feed, symbol=symbol, timeframe=timeframe,
                              status=STATUS_INVALID, **provenance,
                              diagnostics="alpaca_invalid_bars_shape")
    bars: list[MarketBar] = []
    malformed_count = 0
    for raw in raw_bars[:limit]:
        if not isinstance(raw, dict):
            malformed_count += 1
            continue
        ts = str(raw.get("t") or "").strip()
        o, h, l, c = (_as_float(raw.get(k)) for k in ("o", "h", "l", "c"))
        v = _as_float(raw.get("v"))
        try:
            _validated_timestamp(ts or None, "bar_timestamp")
        except ValueError:
            ts = ""
        if not ts or None in (o, h, l, c, v) or v < 0:
            malformed_count += 1
            continue
        bars.append(MarketBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=v))
    return HistoricalBars(provider=PROVIDER, feed=feed,
                          symbol=symbol, timeframe=timeframe,
                          status=(
                              STATUS_AVAILABLE if bars
                              else STATUS_INVALID if malformed_count
                              else STATUS_EMPTY
                          ),
                          **provenance, bars=bars, truncated=truncated,
                          diagnostics=(
                              f"alpaca_malformed_bars_omitted:{malformed_count}"
                              if malformed_count else None
                          ))


def get_paper_account_readiness(
    *,
    transport: Optional[Transport] = None,
    credentials: Optional[AlpacaCredentials] = None,
    env: Mapping[str, str] | None = None,
) -> PaperAccountReadiness:
    """Confirm paper account availability/status ONLY. No positions, orders, balances."""
    fetched = _now_iso()
    creds, blocking = _resolve_paper_creds(credentials, env)
    if blocking is not None:
        return PaperAccountReadiness(provider=PROVIDER, status=blocking, mode=MODE_UNAVAILABLE,
                                     fetchedAt=fetched, diagnostics=(
                                         "alpaca paper credentials not configured"
                                         if blocking == STATUS_UNCONFIGURED
                                         else "alpaca paper configuration invalid"
                                     ))
    url = f"{creds.paper_trading_url}/v2/account"
    send = transport or _default_get
    try:
        payload = send(url, _auth_headers(creds))
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        return PaperAccountReadiness(provider=PROVIDER, status=STATUS_ERROR, mode=MODE_PAPER,
                                     fetchedAt=fetched, diagnostics=f"alpaca_request_failed: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001
        return PaperAccountReadiness(provider=PROVIDER, status=STATUS_ERROR, mode=MODE_PAPER,
                                     fetchedAt=fetched, diagnostics=f"alpaca_transport_error: {type(exc).__name__}")
    account_status = str(payload.get("status") or "").strip() if isinstance(payload, dict) else ""
    if (
        not account_status
        or len(account_status) > 32
        or re.fullmatch(r"[A-Z][A-Z0-9_-]*", account_status) is None
    ):
        return PaperAccountReadiness(provider=PROVIDER, status=STATUS_INVALID, mode=MODE_PAPER,
                                     fetchedAt=fetched, diagnostics="alpaca_invalid_account_shape")
    # Status ONLY — deliberately ignore cash/equity/positions/account_number.
    return PaperAccountReadiness(provider=PROVIDER, status=STATUS_AVAILABLE, mode=MODE_PAPER,
                                 fetchedAt=fetched, accountStatus=account_status)
