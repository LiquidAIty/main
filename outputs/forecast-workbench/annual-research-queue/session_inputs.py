# Entity: Trading
# Relationship: Pins exchange-timed SIP observations and records gaps for matched native session studies.
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime,timedelta,timezone
from functools import lru_cache
import gzip
import json
import math
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from research_inputs import HERE, read, write
from app.python_models import alpaca_market_data as alpaca

FIRST, LAST = '2025-12-15', '2026-12-11'
HOLDOUT = '2026-09-22'
ROOT = HERE/f'recent-{FIRST}_to_{LAST}'/'market'
NY = ZoneInfo('America/New_York')
FIVE = timedelta(minutes=5)


def symbols():
    with (HERE/'original-104-matrix.csv').open(encoding='utf-8-sig') as stream:
        return sorted({row['ticker'] for row in csv.DictReader(stream)})


@lru_cache(maxsize=1)
def calendar():
    from pandas_market_calendars import get_calendar
    schedule=get_calendar('NYSE').schedule('2025-09-22',LAST)
    return {str(day.date()):(r.market_open.to_pydatetime(),r.market_close.to_pydatetime())
            for day,r in schedule.iterrows()}


def write_gzip(path,record):
    raw=json.dumps(record,separators=(',',':'),allow_nan=False).encode()
    tmp=path.with_name(f'{path.name}.{os.getpid()}.partial')
    tmp.write_bytes(gzip.compress(raw,compresslevel=2))
    tmp.replace(path)


def read_gzip(path):
    with gzip.open(path,'rt',encoding='utf8') as f:
        return json.load(f)


def intraday_file(ticker):
    return ROOT/ticker/'sessions-5min-sip.json.gz'


def observed(ticker):
    source=read_gzip(intraday_file(ticker))
    if (source['ticker'],source['feed'],source['adjustment'],source['period'])!=(ticker,'sip','raw',[FIRST,LAST]):
        raise ValueError('Mismatched intraday source')
    return source


def fetch(ticker):
    path=intraday_file(ticker)
    if path.is_file():
        return observed(ticker)['coverage']
    creds,reason=alpaca._resolve_paper_creds(None,None)
    if reason:
        raise RuntimeError(reason)
    schedule=calendar()
    by_day=defaultdict(dict)
    origins=[]
    old=HERE.parent/'CountTrader-ORB-20261210'/f'{ticker}-evidence.json.gz'
    if old.exists() and ticker in ('SPY','GLD','USO'):
        archived=read_gzip(old)
        if archived['symbol']!=ticker:
            raise ValueError('Mismatched archived ticker')
        for day,obs in archived['days'].items():
            if day in schedule:
                for bar in obs['bars']:
                    at=datetime.fromisoformat(bar['timestamp'])
                    by_day[day][at]=bar
        origins.append(dict(source=str(old),sessions=len(by_day)))
    need=[day for day in schedule if day not in by_day]
    if need:
        params=dict(feed='sip',adjustment='raw',sort='asc',timeframe='5Min',limit=8000,
                    start=schedule[need[0]][0].isoformat(),end=schedule[need[-1]][1].isoformat())
        response=alpaca._read_evidence_pages(alpaca._default_get,creds.data_url+'/v2/stocks/'+ticker+'/bars',
                                             alpaca._auth_headers(creds),params,'bars',60)
        if response['status']!='available':
            raise RuntimeError(response.get('reason',response['status']))
        for raw in response['rows']:
            at=datetime.fromisoformat(raw['t']).astimezone(timezone.utc)
            day=at.date().isoformat()
            if day not in schedule or not schedule[day][0]<=at<schedule[day][1]:
                continue
            if at in by_day[day]:
                raise ValueError('Duplicate SIP bar')
            by_day[day][at]=dict(timestamp=at.isoformat(),availableAfter=(at+FIVE).isoformat(),
                                 open=raw['o'],high=raw['h'],low=raw['l'],close=raw['c'],volume=raw['v'])
        origins.append(dict(source='Alpaca historical bars',fetchedAt=response['fetchedAt'],**params))
    days={}
    gaps={}
    for day,(opening,closing) in schedule.items():
        stamps=[opening+i*FIVE for i in range((closing-opening)//FIVE)]
        missing=[t for t in stamps if t not in by_day[day]]
        if missing:
            gaps[day]=[stamp.isoformat() for stamp in missing]
        bars=[]
        for t in stamps:
            bar=by_day[day].get(t)
            if not bar:continue
            if not (all(math.isfinite(bar[k]) for k in ('open','high','low','close','volume')) and
                    0<bar['low']<=min(bar['open'],bar['close'])<=max(bar['open'],bar['close'])<=bar['high']
                    and bar['volume']>=0 and datetime.fromisoformat(bar['availableAfter'])==t+FIVE):
                raise ValueError('Invalid candle at '+str(t))
            bars.append(bar)
        days[day]=dict(bars=bars,cutoff=(opening+FIVE).isoformat(),complete=not missing)
    score=[day for day in schedule if day>=FIRST]
    coverage=dict(ticker=ticker,sessions=len(score),complete=sum(day not in gaps for day in score),
                  missing=sum(len(gaps.get(day,[])) for day in score),bars=sum(len(days[d]['bars']) for d in score),
                  priorGaps=sum(d<FIRST for d in gaps))
    write_gzip(path,dict(ticker=ticker,feed='sip',adjustment='raw',period=[FIRST,LAST],
                         sources=origins,coverage=coverage,gaps=gaps,days=days))
    return coverage


if __name__=='__main__':
    from app.python_models.provider_config import ensure_env_loaded
    ensure_env_loaded()
    calendar()
    def check(symbol):
        try:
            result=fetch(symbol)
        except Exception as exc:
            result=dict(ticker=symbol,error=str(exc))
        print(result,flush=True)
        return result
    with ThreadPoolExecutor(max_workers=3) as pool:
        report=list(pool.map(check,symbols()))
    write(ROOT.parent/'session-coverage.json',report)
