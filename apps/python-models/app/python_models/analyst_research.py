"""Evidence reads for the Analyst workspace."""
# Entity: Trading
# Relationship: Retrieves source-linked research and calculates volume and true range from completed Analyst market bars.

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from math import isfinite
import re
from threading import Lock
from time import monotonic, sleep, time
from urllib.parse import urlsplit
from urllib.error import URLError

import httpx

from .alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from .edgar_filing_reads import DATA, TICKERS, _CONTACT, _fetch, _read_json, read_edgar
from .provider_config import sec_edgar_user_agent
from .sec_filing_signals import IssuerRef, SecFilingQuery


_NEWS_LOCK = Lock()
_next_request = 0.0


@lru_cache(maxsize=128)
def _news_read(query: str, mode: str, cache_window: int):
    global _next_request
    params = {"query": f'"{query}"', "mode": mode, "format": "json", "timespan": "30d"}
    if mode == "ArtList":
        params.update(maxrecords=12, sort="DateDesc")
    try:
        for attempt in range(2):
            with _NEWS_LOCK:
                delay = _next_request - monotonic()
                if delay > 0:
                    sleep(delay)
                _next_request = monotonic() + 5.2
            response = httpx.get("https://api.gdeltproject.org/api/v2/doc/doc", params=params,
                                 timeout=httpx.Timeout(25, connect=10), follow_redirects=False)
            if response.status_code == 429:
                cooldown = response.headers.get("Retry-After", "")
                seconds = max(15, min(120, int(cooldown))) if cooldown.isdecimal() else 15
                with _NEWS_LOCK:
                    _next_request = max(_next_request, monotonic() + seconds)
                if attempt == 0:
                    continue
                return {"status":"rate_limited", "data":{}}
            if response.status_code in (401,403):
                return {"status":"access_denied", "data":{}}
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict):
                return {"status":"available", "data":data}
    except httpx.TimeoutException:
        return {"status":"provider_timeout", "data":{}}
    except (httpx.HTTPError, ValueError):
        pass
    return {"status":"provider_unavailable", "data":{}}


def market_series(symbol: str):
    symbol = symbol.upper().strip()
    if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,11}", symbol):
        raise ValueError("Enter an exact listed equity or ETF symbol.")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=120)
    data = get_historical_bars(AlpacaInstrumentRef(symbol), "1Day", start=start.isoformat(),
                               end=end.isoformat(), sort="asc", limit=100).to_dict()
    from zoneinfo import ZoneInfo
    now = end.astimezone(ZoneInfo("America/New_York"))
    cutoff = (now.date() + timedelta(days=int(now.hour >= 20))).isoformat()
    bars = [b for b in data['bars'] if b['timestamp'][:10] < cutoff]
    data.update(sessionVolume=bars[-1]['volume'] if bars else None, through=bars[-1]['timestamp'] if bars else None,
                atr14=None, atrPercent=None)
    if len(bars) >= 15 and bars[-1]['close'] > 0:
        ranges = [max(b['high'], p['close']) - min(b['low'], p['close'])
                  for p,b in zip(bars[-15:-1], bars[-14:])]
        if all(isfinite(x) and x >= 0 for x in ranges):
            data['atr14'] = sum(ranges) / 14
            data['atrPercent'] = 100 * data['atr14'] / bars[-1]['close']
    return data


def _issuer_name(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", name.casefold()).split()
    while words and words[-1] in {"inc", "incorporated", "corporation", "corp", "ltd", "limited", "plc", "co"}:
        words.pop()
    return " ".join(words)


@lru_cache(maxsize=2)
def _issuer_directory(_day: str):
    agent = sec_edgar_user_agent()
    if not _CONTACT.search(agent):
        raise ValueError("edgar_user_agent_contact_required")
    return _read_json(_fetch, TICKERS, agent).values()


def instruments_for_subjects(names: list[str]):
    """Match exact normalized issuer names and reject ambiguous listings."""
    try:
        directory = _issuer_directory(datetime.now(timezone.utc).date().isoformat())
    except (URLError, ValueError, OSError):
        return {"status":"provider_unavailable", "instruments":[]}
    keys = {_issuer_name(name):name for name in names if _issuer_name(name)}
    matches = {name:set() for name in keys.values()}
    for row in directory:
        if not isinstance(row, dict) or not isinstance(row.get("title"), str):
            continue
        subject = keys.get(_issuer_name(row["title"]))
        if subject and type(row.get("cik_str")) is int and isinstance(row.get("ticker"),str):
            matches[subject].add((row["cik_str"],row["ticker"]))
    def sector(cik: int):
        agent = sec_edgar_user_agent()
        if not _CONTACT.search(agent):
            return None
        try:
            payload = _read_json(_fetch, f"{DATA}/submissions/CIK{cik:010d}.json", agent)
            description = payload.get("sicDescription")
            return description.strip() if isinstance(description, str) and description.strip() else None
        except (URLError, ValueError, OSError):
            return None

    return {"status":"available","source":"SEC EDGAR","instruments":[
        {"subject":name,"cik":str(next(iter(values))[0]),"symbol":next(iter(values))[1],
         "sector":sector(next(iter(values))[0])}
        for name,values in matches.items() if len(values)==1]}


def issuer_filings(symbol: str):
    today = datetime.now(timezone.utc).date()
    return read_edgar(SecFilingQuery(issuer=IssuerRef(ticker=symbol), fromDate=str(today-timedelta(days=120)),
        toDate=str(today), formTypes=["8-K","8-K/A","10-Q","10-Q/A","10-K","10-K/A","6-K","20-F","4","4/A","425","S-1","S-1/A","DEFA14A"], limit=20))


def news_evidence(subject: str, section: str):
    # Search provider coverage only. Keep article bodies at the publisher.
    query = subject.replace('"', ' ').replace('\\', ' ').strip()
    if len(query) < 3:
        raise ValueError("Enter a research phrase of at least three characters.")
    modes = ("TimelineVol", "TimelineTone") if section == "sentiment" else ("ArtList",)
    window = int(time()) // 300
    if len(modes) == 1:
        records = {modes[0]:_news_read(query,modes[0],window)}
    else:
        with ThreadPoolExecutor(max_workers=2) as executor:
            records = dict(zip(modes, executor.map(lambda mode: _news_read(query,mode,window), modes), strict=True))
    result = {"provider":"GDELT DOC", "coverageDays":30}
    if section == "news":
        read = records["ArtList"]
        articles = []
        for row in read["data"].get("articles") or []:
            if not isinstance(row, dict) or not isinstance(row.get("url"), str):
                continue
            try:
                url = urlsplit(row["url"])
                if url.scheme not in {"http","https"} or not url.hostname or url.username:
                    continue
            except ValueError:
                continue
            articles.append({key:row.get(key) for key in ("url","title","domain","seendate","sourcecountry")})
        return {**result,"articles":articles,"status":read["status"]}
    series = []
    for mode, read in records.items():
        for timeline in read["data"].get("timeline") or []:
            # Ignore the denominator when the provider includes it.
            if not isinstance(timeline, dict) or "norm" in str(timeline.get("series", "")).lower():
                continue
            points = []
            for row in timeline.get("data") or []:
                try:
                    value = float(row["value"])
                    timestamp = datetime.strptime(row["date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                    if isfinite(value):
                        points.append({"timestamp":timestamp.isoformat(),"value":value})
                except (KeyError, TypeError, ValueError):
                    continue
            if points:
                series.append({"label":"Share of monitored news (%)" if mode == "TimelineVol" else "Average news tone",
                               "points":points})
    return {**result,"series":series,"sources":{mode:read["status"] for mode,read in records.items()}}
