# Entity: Trading
# Relationship: Measures the saved research universe and public activity leaders against matched sessions for Hedger’s Jev screen.

from datetime import date, datetime, timedelta, timezone
from math import log
from statistics import mean, stdev
from urllib.error import URLError
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from app.python_models import alpaca_market_data as market
from app.application_tool_error import ApplicationToolError
from app.python_models.edgar_filing_reads import TICKERS, _CONTACT, _fetch, _read_json
from app.python_models.provider_config import sec_edgar_user_agent


def _get(creds, path, parameters):
    return market._default_get(creds.data_url + path + "?" + urlencode(parameters), market._auth_headers(creds))


def _completed_bars(creds, symbols, now):
    # The daily feed can include extended hours. Admit today's bar only after that window closes.
    local = now.astimezone(ZoneInfo("America/New_York"))
    day = local.date()+timedelta(days=int(local.hour>=20))
    params = {
        "timeframe": "1Day", "feed": "iex", "adjustment": "split", "sort": "asc",
        "start": (day - timedelta(days=210)).isoformat(), "end": day.isoformat(), "limit": 10000,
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


def _matched_activity(creds, symbols, now, coverage):
    """Compare elapsed whole 30-minute windows at the same New York clock cut."""
    from pandas_market_calendars import get_calendar
    ny = ZoneInfo("America/New_York")
    local = now.astimezone(ny)
    days = get_calendar('NYSE').schedule(local.date()-timedelta(days=36), local.date())
    if days.empty:
        return {}
    target = days.index[-1].date()
    minute = min(960, local.hour*60+local.minute) if target == local.date() else 960
    minute = minute//30*30
    if minute <= 240:
        return {}
    labels = {d.date(): close.tz_convert(ny) for d,close in zip(days.index[-21:], days.market_close.iloc[-21:])}
    params = {"timeframe":"30Min","symbols":",".join(symbols),"feed":"iex","sort":"asc","adjustment":"split",
              "start":min(labels).isoformat(),"end":now.isoformat(),"limit":10000}
    try:
        series = {}
        tokens=set()
        # The upstream page size applies before intraday aggregation. A small
        # page can contain just one symbol even with the advertised 10k limit.
        for _ in range(2*len(symbols)+2):
            page=_get(creds,"/v2/stocks/bars",params)
            for symbol,rows in page["bars"].items():
                series.setdefault(symbol,[]).extend(rows)
            if not page.get("next_page_token"):
                break
            if page["next_page_token"] in tokens:
                raise ValueError("repeated activity page")
            tokens.add(page["next_page_token"])
            params["page_token"]=page["next_page_token"]
        else:
            raise ValueError("incomplete activity history")
    except (KeyError, ValueError, URLError, OSError):
        coverage["errors"].append("matched 30-minute activity unavailable")
        return {}
    coverage["intraday"] = {"day":target.isoformat(),"throughET":f"{minute//60:02}:{minute%60:02}",
                            "provider":"Alpaca IEX","periods":"prior observed sessions only, extended and regular separate"}
    output={}
    for symbol,bars in series.items():
        windows={"premarket":{}, "regular":{}}
        for b in bars:
            t=datetime.fromisoformat(b["t"].replace("Z","+00:00")).astimezone(ny)
            label=t.date()
            tick=t.hour*60+t.minute
            if label not in labels or tick<240 or tick+30>minute or t+timedelta(minutes=30)>local:
                continue
            part="premarket" if tick<570 else "regular"
            if part=="regular" and labels[label].hour*60+labels[label].minute<minute:
                continue
            day=windows[part]
            if b.get("v") is not None:
                day[label]=day.get(label,0)+float(b["v"])
        result={}
        for part,window in windows.items():
            previous=[v for day,v in window.items() if day<target]
            avg=mean(previous) if previous else None
            result[part+"Volume"]=window.get(target)
            result[part+"Sessions"]=len(previous)
            result[part+"RVOL"]=window[target]/avg if target in window and avg else None
        output[symbol]=result
    return output


def _latest_spreads(creds, symbols, coverage):
    try:
        rows=_get(creds,"/v2/stocks/quotes/latest",{"symbols":",".join(symbols),"feed":"iex"})["quotes"]
    except (KeyError, ValueError, OSError, URLError):
        coverage["errors"].append("quoted spreads unavailable")
        return {}
    result={}
    for symbol,row in rows.items():
        bid, ask = market._as_float(row.get("bp")), market._as_float(row.get("ap"))
        if bid and ask and 0 < bid <= ask:
            result[symbol]={"quoteTime":row.get("t"),"spreadBps":20000*(ask-bid)/(ask+bid)}
    return result


def _atr(rows):
    """Mean of the 14 true ranges before the measured bar."""
    changes=[]
    for prior,bar in zip(rows[-16:-2],rows[-15:-1]):
        high,low,reference=(market._as_float(v) for v in (bar.get('h'),bar.get('l'),prior.get('c')))
        if not high or not low or not reference or high<low:
            return None
        changes.append(max(high,reference)-min(low,reference))
    return mean(changes) if len(changes)==14 and any(changes) else None


def _technical_measures(rows, cutoff):
    """Daily/weekly context from the same completed bars, never newer observations."""
    ordered = sorted((row for row in rows if isinstance(row, dict)
                      and isinstance(row.get("t"), str) and row["t"][:10] <= cutoff),
                     key=lambda row: row["t"])
    closes, highs, lows, volumes, days = [], [], [], [], []
    for row in ordered:
        values = [market._as_float(row.get(key)) for key in ("o", "h", "l", "c", "v")]
        if any(value is None for value in values) or values[2] <= 0 or values[1] < values[2]:
            continue
        opening, high, low, close, volume = values
        highs.append(high); lows.append(low); closes.append(close); volumes.append(volume)
        try:
            days.append(date.fromisoformat(row["t"][:10]))
        except ValueError:
            return {}
    if len(closes) < 15:
        return {}
    result = {"lastPrice": closes[-1]}
    if len(closes) >= 20:
        result["sma20"] = mean(closes[-20:])
    if len(closes) >= 50:
        result["sma50"] = mean(closes[-50:])
    result["averageDailyRangePercent"] = 100 * mean((high-low) / close for high, low, close in
        zip(highs[-14:], lows[-14:], closes[-14:])) if closes[-1] else None
    if len(closes) >= 21:
        prior_high = max(highs[-21:-1])
        prior_low = min(lows[-21:-1])
        if prior_high > 0:
            result["breakoutDistance"] = closes[-1] / prior_high - 1
        if prior_low > 0:
            result["breakdownDistance"] = closes[-1] / prior_low - 1
    true_ranges = []
    for index in range(1, len(closes)):
        true_ranges.append(max(highs[index]-lows[index], abs(highs[index]-closes[index-1]),
                               abs(lows[index]-closes[index-1])))
    if len(true_ranges) >= 20:
        atr5, atr20 = mean(true_ranges[-5:]), mean(true_ranges[-20:])
        result.update(atr5=atr5, atr20=atr20)
        if atr20 > 0:
            result["atrContractionRatio"] = atr5 / atr20
    weeks = {}
    for day, close in zip(days, closes):
        weeks[day.isocalendar()[:2]] = close
    weekly = [weeks[key] for key in sorted(weeks)]
    if len(weekly) >= 10:
        weekly_sma = mean(weekly[-10:])
        result.update(weeklyClose=weekly[-1], weeklySma10=weekly_sma,
                      weeklySma10Prior=mean(weekly[-15:-5]) if len(weekly) >= 15 else None)
    return result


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
    atr=_atr([by_date[day] for day in dates])
    move=(close[-1]-close[-2])/atr if atr else None
    opening=market._as_float(by_date[dates[-1]].get("o"))
    vw=market._as_float(by_date[dates[-1]].get("vw"))
    index_move=benchmark.get("moveATR")
    metrics = {
        "volume":volume[-1], "dollarVolume":vw*volume[-1] if vw else None,
        "gapPercent":100*(opening/close[-2]-1) if opening else None,
        "atr14":atr, "atrPercent":100*atr/close[-2] if atr else None, "moveATR":move,
        "relativeATR":move-index_move if move is not None and index_move is not None else None,
        "history": [{"timestamp": by_date[day]["t"], "close": by_date[day]["c"]} for day in dates[-21:]],
        "return1": change[1], "return5": change[5], "return20": change[20],
        "relative5": change[5] - benchmark[5], "relative20": change[20] - benchmark[20],
        "relativeVolume": volume[-1] / base_volume,
        "averageDollarVolume": mean(c * v for c, v in zip(close[-20:], volume[-20:])),
        "breakoutDistance": close[-1] / max(close[-21:-1]) - 1,
        "realizedDailyVolatility": stdev(returns[-20:]),
        "dailyVolatilityChange": stdev(returns[-5:]) - stdev(returns[-25:-5]),
    }
    metrics["swingMetrics"] = _technical_measures(rows, dates[-1])
    return metrics


def discover_stocks(benchmark, now=None, *, watched=(), methodology='jev', swing=None, focus=None):
    if methodology not in {"jev", "swing", "combined"}:
        raise ApplicationToolError("methodology_invalid")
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
    for ticker in watched:
        if ticker!=benchmark:
            seeds.setdefault(ticker,[]).append("project")
    if focus is not None:
        seeds = {ticker: ["requested"] for ticker in focus if ticker != benchmark}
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
    base_atr=_atr(baseline)
    relative['moveATR']=(prices[-1]-prices[-2])/base_atr if base_atr else None
    candidates = []
    for symbol, discovered_by in seeds.items():
        metrics = _measure(bars.get(symbol, ()), days, relative)
        if metrics:
            swing_metrics = metrics.pop("swingMetrics", {})
            candidates.append({"symbol": symbol, "status": "complete", "cutoff": baseline[-1]["t"],
                               "discoveredBy": discovered_by, "marketData": {"feed": "iex"},
                               "history": metrics.pop("history"), "discovery": metrics,
                               "swingMetrics": swing_metrics})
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
    displayed = dict.fromkeys([*(row["symbol"] for row in [*candidates[:24], *company_candidates]), *watched])
    observed = [row["symbol"] for row in candidates if row["symbol"] in displayed]
    activity = _matched_activity(creds,observed,now,coverage) if observed else {}
    spreads = _latest_spreads(creds,observed,coverage) if observed else {}
    for row in candidates:
        row["discovery"].update(activity.get(row["symbol"],{}))
        row["discovery"].update(spreads.get(row["symbol"],{}))
    coverage['projectSymbols']=list(watched)
    coverage['unmeasuredProjectSymbols']=sorted(set(watched)-set(observed)-{benchmark})
    coverage['limitations']='IEX activity is venue-specific. Latest spread is timestamped research only. Float requires separate issuer evidence.'
    if methodology in {"swing", "combined"}:
        from app.python_models.swing_screener import (
            assess_swing, attach_company_metadata, normalize_swing_config, rank_swing,
        )
        from app.python_models.trading_market_evidence import option_chain

        config = normalize_swing_config(swing)
        assessed = assess_swing(candidates, config)
        passed = sorted((row for row in assessed if row["swing"]["eligible"]),
                        key=lambda row: (-row["swing"]["score"], row["symbol"]))
        pond = max(12, config["diversification"]["maxCandidates"] * 3)
        pool = passed[:pond]
        if pool:
            attach_company_metadata(pool, date.fromisoformat(days[-1]))

        def option_check(row):
            close = market._as_float((row.get("swingMetrics") or {}).get("lastPrice"))
            if close is None:
                return {"status": "unavailable", "reason": "close_unavailable"}
            chain = option_chain(row["symbol"], close, date.fromisoformat(days[-1]))
            contracts = chain.get("contracts") or []
            interest = sum(int(item["openInterest"]) for item in contracts
                           if isinstance(item, dict) and type(item.get("openInterest")) is int)
            return {"status": chain.get("status"), "expiry": chain.get("expiry"),
                    "contractCount": len(contracts), "totalOpenInterest": interest,
                    "reason": chain.get("reason")}

        ranked = rank_swing(pool, config, option_check) if pool else {
            "candidates": [], "shortlist": [], "methodology": {
                "name": methodology, "version": "swing-v1", "timeframe": config["timeframe"],
                "direction": config["direction"], "weights": dict(config["weights"]),
                "filters": dict(config["filters"]), "targets": dict(config["targets"]),
                "diversification": dict(config["diversification"]), "options": dict(config["options"]),
                "ranked": 0, "eligible": 0, "measured": len(assessed), "rejected": len(assessed),
            }}
        if methodology == "combined":
            rows = [row for row in ranked["candidates"] if row["swing"].get("rank") is not None]
            values = sorted(row["discovery"]["relative20"] for row in pool
                            if row.get("discovery", {}).get("relative20") is not None)
            for row in rows:
                value = row["discovery"].get("relative20")
                relative_rank = 100 * (values.index(value) + 1) / len(values) if values and value is not None else 0
                row["swing"]["combinedScore"] = round((row["swing"]["score"] + relative_rank) / 2, 2)
            rows.sort(key=lambda row: (-row["swing"]["combinedScore"], row["symbol"]))
            for index, row in enumerate(rows, start=1):
                row["swing"]["rank"] = index
            ranked.update(shortlist=[row["symbol"] for row in rows],
                          methodology={**ranked["methodology"], "name": "combined",
                                       "combine": "50% swing score + 50% percentile of existing 20-session relative return",
                                       "ranked": len(rows)})
        return {**result, "status": "available" if ranked["candidates"] else "no_screened_candidates",
                "cutoff": baseline[-1]["t"], "asOf": days[-1],
                "ranking": "Swing factors with eligible-first ranking" if methodology == "swing"
                    else "Swing score plus existing relative-return rank percentile",
                "methodology": ranked["methodology"], "shortlist": ranked["shortlist"],
                "candidates": ranked["candidates"], "fundamentalCandidates": [],
                "swing": {"weights": ranked["methodology"]["weights"], "version": "swing-v1",
                          "timeframe": config["timeframe"]}}
    return {**result, "status": "available" if candidates else "no_comparable_bars",
            "cutoff": baseline[-1]["t"], "asOf": days[-1],
            "ranking": "20-session excess return, then 5-session excess return vs " + benchmark,
            "fundamentalSelectionBasis": "Equal rank weight for 20-session excess return and average IEX dollar volume among mapped issuers.",
            "fundamentalCandidates": [row["symbol"] for row in company_candidates],
            "shortlist": list(displayed), "candidates": [row for row in candidates if row["symbol"] in displayed]}
