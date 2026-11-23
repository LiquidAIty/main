# Entity: Trading
# Relationship: Ranks provider-discovered stocks against completed benchmark sessions for the existing Analyst Opportunity Book.

from datetime import datetime, timedelta, timezone
from math import log
from statistics import mean, stdev
from urllib.error import URLError
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from app.python_models import alpaca_market_data as market
from app.python_models.edgar_filing_reads import TICKERS, _CONTACT, _fetch, _read_json
from app.python_models.provider_config import sec_edgar_user_agent


def _get(creds, path, parameters):
    return market._default_get(creds.data_url + path + "?" + urlencode(parameters), market._auth_headers(creds))


def _completed_bars(creds, symbols, now):
    # Use previous New York dates only. Provider daily bars can include a still-forming current session.
    day = now.astimezone(ZoneInfo("America/New_York")).date()
    params = {
        "timeframe": "1Day", "feed": "iex", "adjustment": "split", "sort": "asc",
        "start": (day - timedelta(days=66)).isoformat(), "end": day.isoformat(), "limit": 10000,
    }
    bars, incomplete = {}, []
    for offset in range(0, len(symbols), 64):
        chunk = symbols[offset:offset + 64]
        page_params = {**params, "symbols": ",".join(chunk)}
        tokens = set()
        try:
            while True:
                page = _get(creds, "/v2/stocks/bars", page_params)
                for symbol, rows in page["bars"].items():
                    bars.setdefault(symbol, []).extend(row for row in rows if row["t"][:10] < day.isoformat())
                token = page.get("next_page_token")
                if not token:
                    break
                if token in tokens or len(tokens) == 3:
                    incomplete.extend(chunk)
                    break
                tokens.add(token)
                page_params["page_token"] = token
        except (KeyError, ValueError, URLError):
            incomplete.extend(chunk)
    return {key: value for key, value in bars.items() if key not in incomplete}, incomplete


def _measure(rows, dates, benchmark):
    by_date = {row["t"][:10]: row for row in rows}
    if any(day not in by_date for day in dates):
        return None
    close = [market._as_float(by_date[day].get("c")) for day in dates]
    volume = [market._as_float(by_date[day].get("v")) for day in dates]
    if any(n is None or n <= 0 for n in close) or any(n is None or n < 0 for n in volume):
        return None
    base_volume = mean(volume[-21:-1])
    if not base_volume:
        return None
    change = {days: close[-1] / close[-days-1] - 1 for days in (1, 5, 20)}
    returns = [log(right / left) for left, right in zip(close, close[1:])]
    return {
        "history": [{"timestamp": by_date[day]["t"], "close": by_date[day]["c"]} for day in dates[-21:]],
        "return1": change[1], "return5": change[5], "return20": change[20],
        "relative5": change[5] - benchmark[5], "relative20": change[20] - benchmark[20],
        "relativeVolume": volume[-1] / base_volume,
        "averageDollarVolume": mean(c * v for c, v in zip(close[-20:], volume[-20:])),
        "breakoutDistance": close[-1] / max(close[-21:-1]) - 1,
        "realizedDailyVolatility": stdev(returns[-20:]),
        "dailyVolatilityChange": stdev(returns[-5:]) - stdev(returns[-25:-5]),
    }


def discover_stocks(benchmark, now=None):
    now = now or datetime.now(timezone.utc)
    benchmark = market._validated_symbol(market.AlpacaInstrumentRef(benchmark))
    result = {"kind": "stock_discovery", "benchmark": benchmark, "timeframe": "1Day", "horizon": 20,
              "provider": "Alpaca", "cutoff": None, "observedAt": now.isoformat(), "candidates": [],
              "coverage": {"universe": "Alpaca US stock movers and most actives", "seeds": 0, "measured": 0,
                           "barsFeed": "iex", "adjustment": "split", "sources": [], "errors": []}}
    coverage = result["coverage"]
    creds, blocking = market._resolve_paper_creds(None, None)
    if blocking:
        return {**result, "status": blocking}
    seeds = {}
    for name, path, params, fields in (
        ("most actives", "/v1beta1/screener/stocks/most-actives", {"by": "volume", "top": 100}, ("most_actives",)),
        ("movers", "/v1beta1/screener/stocks/movers", {"top": 50}, ("gainers", "losers")),
    ):
        try:
            page = _get(creds, path, params)
            for field in fields:
                for row in page[field]:
                    symbol = market._validated_symbol(market.AlpacaInstrumentRef(row["symbol"]))
                    if symbol != benchmark:
                        seeds.setdefault(symbol, []).append(field)
            coverage["sources"].append({"name": name, "observedAt": page.get("last_updated"), "feed": "sip"})
        except (KeyError, ValueError, URLError):
            coverage["errors"].append(name)
    coverage["seeds"] = len(seeds)
    if not seeds:
        return {**result, "status": "no_candidates"}
    bars, incomplete = _completed_bars(creds, [benchmark, *seeds], now)
    coverage["unavailableBars"] = len(incomplete)
    baseline = sorted(bars.get(benchmark, ()), key=lambda row: row["t"])[-26:]
    if len(baseline) < 26:
        return {**result, "status": "benchmark_unavailable"}
    prices = [market._as_float(row.get("c")) for row in baseline]
    if any(p is None or p <= 0 for p in prices):
        return {**result, "status": "benchmark_unavailable"}
    days = [row["t"][:10] for row in baseline]
    relative = {period: prices[-1] / prices[-period-1] - 1 for period in (5, 20)}
    candidates = []
    for symbol, discovered_by in seeds.items():
        metrics = _measure(bars.get(symbol, ()), days, relative)
        if metrics:
            candidates.append({"symbol": symbol, "status": "complete", "cutoff": baseline[-1]["t"],
                               "discoveredBy": discovered_by, "marketData": {"feed": "iex"},
                               "history": metrics.pop("history"), "discovery": metrics})
    coverage["measured"] = len(candidates)
    # Relative return orders the observed screen. Volume and volatility remain inspectable measurements.
    candidates.sort(key=lambda row: (-row["discovery"]["relative20"], -row["discovery"]["relative5"], row["symbol"]))
    # Jev's fundamental screen requires a unique EDGAR issuer. Market ranks include ETFs and other products.
    company_candidates = []
    agent = sec_edgar_user_agent()
    try:
        if not _CONTACT.search(agent):
            raise ValueError("EDGAR contact missing")
        issuers = {}
        for row in _read_json(_fetch, TICKERS, agent).values():
            if isinstance(row, dict) and type(row.get("cik_str")) is int and row["cik_str"] > 0:
                issuers.setdefault(row.get("ticker"), set()).add(row["cik_str"])
        companies = [row for row in candidates if len(issuers.get(row["symbol"], ())) == 1]
        liquidity = {item["symbol"]: i for i, item in enumerate(sorted(
            companies, key=lambda row: -row["discovery"]["averageDollarVolume"]))}
        # Balance the rank of matched excess return with the rank of observed liquidity.
        company_candidates = [row for _, row in sorted(enumerate(companies),
            key=lambda item: (item[0] + liquidity[item[1]["symbol"]], liquidity[item[1]["symbol"]]))[:8]]
    except (TypeError, ValueError, URLError):
        coverage["errors"].append("EDGAR issuer directory")
    displayed = dict.fromkeys(row["symbol"] for row in [*candidates[:24], *company_candidates])
    return {**result, "status": "available" if candidates else "no_comparable_bars",
            "cutoff": baseline[-1]["t"], "asOf": days[-1],
            "ranking": "20-session excess return, then 5-session excess return vs " + benchmark,
            "fundamentalSelectionBasis": "Equal rank weight for 20-session excess return and average IEX dollar volume among mapped issuers.",
            "fundamentalCandidates": [row["symbol"] for row in company_candidates],
            "shortlist": list(displayed), "candidates": [row for row in candidates if row["symbol"] in displayed]}
