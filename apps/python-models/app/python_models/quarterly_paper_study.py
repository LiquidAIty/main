"""Mark the fixed December 2026 paper study from retained evidence. No market or broker requests."""
# Entity: Trading
# Relationship: Marks the scoped late-start quarterly paper research study using retained receipts, completed regular-session SIP candles and read-only paper account observations.

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[4]
HERE = ROOT / 'outputs/reports/late-start-quarterly-20261211'
STUDY_PROJECT='cc1deb71-d059-46b8-975d-e2473dacf132'
STUDY_DECK='deck_builder'
_REFRESH_LOCK=Lock()
UNIVERSE = ROOT / 'outputs/forecast-workbench/annual-research-queue/recent-2026-09-09_to_2026-12-09/universe.json'
ANNUAL = ROOT / 'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30/market'
RECENT = ROOT / 'outputs/reports/kronos-69-vs-7-2026-12-10/inputs'
ORIGIN = '2026-12-11T05:17:31+00:00'
END = '2026-12-18'
PRIMARY = {'SPY':'long', 'GLD':'long', 'USO':'bearish_only'}
NY = ZoneInfo('America/New_York')


def stamp(value):
    result = datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if result.tzinfo is None:
        raise ValueError('Every observation needs a timezone.')
    return result.astimezone(timezone.utc)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, value):
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as out:
        json.dump(value,out,ensure_ascii=False,allow_nan=False,indent=2,default=str)
        out.write('\n')
        temp=Path(out.name)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def registered_sessions():
    from pandas_market_calendars import get_calendar
    schedule=get_calendar('NYSE').schedule('2026-07-01',END)
    sessions=[dict(date=day.date().isoformat(),openUtc=row.market_open.isoformat(),closeUtc=row.market_close.isoformat())
              for day,row in schedule.iterrows()]
    warm=[s for s in sessions if stamp(s['closeUtc'])<=stamp(ORIGIN)][-64:]
    forward=[s for s in sessions if stamp(s['openUtc'])>=stamp(ORIGIN)]
    assert len(warm)==64 and forward[-1]['date']==END
    return warm,forward


def _registered(manifest):
    warm,forward=registered_sessions()
    return (manifest.get('studyId')=='late-start-quarterly-20261211' and manifest.get('projectId')==STUDY_PROJECT
        and manifest.get('deckId')==STUDY_DECK and manifest.get('targetDate')==END and manifest.get('originUtc')==ORIGIN
        and manifest.get('activeTickers')==list(PRIMARY) and manifest.get('warmupSessions')==warm
        and manifest.get('studySessions')==forward)


def create_manifest():
    source=read(UNIVERSE)
    warm,forward=registered_sessions()
    ranked=sorted(source['tickers'],key=lambda x:(x.get('averageDailyDollarVolume') is None,
                  -(x.get('averageDailyDollarVolume') or 0),x['symbol']))
    inventory=[]
    for i,row in enumerate(ranked,1):
        symbol=row['symbol']
        value=row.get('averageDailyDollarVolume')
        inventory.append(dict(symbol=symbol,name=row['name'],status=row['status'],
            studyRole='active' if symbol in PRIMARY else 'research_coverage' if row['status']=='eligible' else 'unsupported',
            direction=PRIMARY.get(symbol),dollarVolumeRank=i if value is not None else None,
            averageDailyDollarVolumeUsd=value,sourceClassification=row.get('classification'),
            reason=row.get('reason') or row.get('volumeUnavailable')))
    return dict(studyId='late-start-quarterly-20261211',originUtc=ORIGIN,timezone='America/New_York',
        projectId=STUDY_PROJECT,deckId=STUDY_DECK,paperOnly=True,
        activeTickers=list(PRIMARY),futuresStatus='deferred',targetDate=END,warmupSessions=warm,studySessions=forward,
        expirationSources=[dict(authority='Cboe',url='https://cdn.cboe.com/resources/options/Cboe2026OPTIONSCalendar.pdf'),
            dict(authority='CME Group',url='https://www.cmegroup.com/trading/equity-index/rolldates.html')],
        inventorySource=dict(path=UNIVERSE.relative_to(ROOT).as_posix(),sha256=sha256(UNIVERSE.read_bytes()).hexdigest(),
            asOf=source['asOf'],sessions=source['rankingSessions'],metric=source['rankingMetric']),inventory=inventory,
        accountRoles=['main','scalp'],accountFunding='Use each distinct observed paper account once. No per-ticker starting balance.',
        benchmarkBasis='One reference share marked from opening price on the first scheduled session. Raw SIP regular-session OHLC. USO uses the negative underlying move as a bearish reference. Gross before costs; no transaction or pooled allocation.',
        attribution='Existing ticker mandates in this Project/deck; only actual assignments created within the study window with matching broker fills enter attributed results. Account-wide results additionally require dated equity and external-flow observations.')


def valid_bar(row, close_time, as_of):
    if not row.get('availableAfter'):
        return False
    values=[row.get(k) for k in ('open','high','low','close')]
    if any(type(v) not in (int,float) or not isfinite(v) or v<=0 for v in values):
        return False
    available=stamp(row['availableAfter'])
    return (row.get('valid') is not False and row['low']<=min(row['open'],row['close'])
            and max(row['open'],row['close'])<=row['high'] and close_time<=available<=as_of)


def collect_market(manifest,as_of,db_rows,extra_root=None):
    calendar={s['date']:stamp(s['closeUtc']) for s in [*manifest['warmupSessions'],*manifest['studySessions']]}
    observations=defaultdict(dict)
    conflicts=defaultdict(set)

    def accept(symbol,source,rows):
        for row in rows:
            day=row.get('session') or (stamp(row['timestamp']).astimezone(NY).date().isoformat() if row.get('timestamp') else None)
            if day not in calendar or not valid_bar(row,calendar[day],as_of):
                continue
            value={key:row[key] for key in ('open','high','low','close','availableAfter')}
            prior=observations[symbol].get(day)
            if prior and any(abs(value[k]-prior[k])>1e-6 for k in ('open','high','low','close')):
                conflicts[symbol].add(day)
            elif not prior:
                observations[symbol][day]={**value,'source':source}

    for item in manifest['inventory']:
        symbol=item['symbol']
        if item['status']!='eligible' or not symbol.replace('.','').isalnum():
            continue
        paths=[UNIVERSE.parent/'market'/symbol/'market.json',RECENT/symbol/'market.json',
               ANNUAL/(symbol+'-daily.json'),ANNUAL/(symbol+'-daily-input.json')]
        paths.insert(0,HERE/'market'/symbol/'market.json')
        if extra_root and extra_root.resolve()!=(HERE/'market').resolve():
            paths.insert(0,extra_root/symbol/'market.json')
        for path in paths:
            if not path.is_file():
                continue
            stored=read(path)
            meta=stored.get('provenance',{})
            if (meta.get('symbol'),meta.get('feed'),meta.get('adjustment'),meta.get('timeframe'),meta.get('regularSession'))!= (
                    symbol,'sip','raw','1Day',True):
                continue
            source=path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)
            accept(symbol,source,stored['rows'])
    for row in db_rows:
        accept(row['symbol'],'trading_forecasts/'+row['forecast_id'],row['history'])
    for symbol, days in conflicts.items():
        for day in days:
            observations[symbol].pop(day,None)
    return observations,{symbol:sorted(days) for symbol,days in conflicts.items()}


def read_product(manifest,as_of):
    from app.python_models.postgres import connect_postgres
    from psycopg.rows import dict_row
    scope=(manifest['projectId'],manifest['deckId'])
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute("SELECT to_regclass('ag_catalog.trading_ticker_mandates') AS mandates")
        available=bool(cursor.fetchone()['mandates'])
        mandates=[]
        if available:
            cursor.execute('''SELECT ticker_id::text AS ticker_id,symbol,assignments,updated_at
                FROM ag_catalog.trading_ticker_mandates WHERE project_id=%s AND deck_id=%s AND symbol=ANY(%s)
                ORDER BY symbol''',(*scope,list(PRIMARY)))
            mandates=cursor.fetchall()
        cursor.execute('''SELECT DISTINCT ON (f.payload->'marketData'->>'symbol',f.payload->>'cutoff')
                f.forecast_id::text, f.payload->'marketData'->>'symbol' AS symbol, f.payload->'history' AS history
            FROM ag_catalog.trading_forecasts f WHERE f.project_id=%s AND f.deck_id=%s AND f.created_at<=%s
            AND f.payload->'marketData'->>'symbol'=ANY(%s) AND f.payload->'marketData'->>'feed'='sip'
            AND f.payload->'marketData'->>'timeframe'='1Day' AND f.payload->'marketData'->>'adjustment'='raw'
            AND f.payload->'marketData'->>'regularSession'='true' AND jsonb_typeof(f.payload->'history')='array'
            AND f.payload->>'cutoff'>=%s ORDER BY f.payload->'marketData'->>'symbol',f.payload->>'cutoff',f.created_at DESC''',
            (*scope,as_of,list(PRIMARY),manifest['warmupSessions'][0]['date']))
        return cursor.fetchall(),mandates,{'status':'available' if available else 'ticker_table_not_installed',
                                          'mode':'repeatable-read, read-only','receiptTablePresent':available}


def benchmark(symbol,bars,sessions,as_of):
    first=sessions[0]
    last=next((s for s in reversed(sessions) if s['date'] in bars and stamp(s['closeUtc'])<=as_of),None)
    result=dict(status='awaiting_first_session' if as_of<stamp(first['closeUtc']) else 'entry_session_observation_missing',
                firstSession=first['date'],lastMarkedSession=None,entryPriceUsd=None,markPriceUsd=None,
                ordinaryUnderlyingReturn=None,grossDirectionalPnlUsdPerReferenceShare=None,profitPerInvestedDollar=None,
                investedDollarDaysPerReferenceShare=None,grossPnlPerInvestedDollarDay=None,source=None)
    if first['date'] not in bars or not last:
        return result
    opened=bars[first['date']]['open']
    mark=bars[last['date']]['close']
    sign=-1 if PRIMARY.get(symbol)=='bearish_only' else 1
    gain=sign*(mark-opened)
    days=opened*(stamp(last['closeUtc'])-stamp(first['openUtc'])).total_seconds()/86400
    return {**result,'status':'marked','lastMarkedSession':last['date'],'entryPriceUsd':opened,'markPriceUsd':mark,
            'ordinaryUnderlyingReturn':(mark-opened)/opened,'grossDirectionalPnlUsdPerReferenceShare':gain,
            'profitPerInvestedDollar':gain/opened,'investedDollarDaysPerReferenceShare':days,
            'grossPnlPerInvestedDollarDay':gain/days,'source':{'entry':bars[first['date']]['source'],'mark':bars[last['date']]['source']}}


def attributed(mandate,start,end):
    from app.python_models.trading_ticker_lifecycle import _performance
    current=[]
    omitted=[]
    for a in mandate['assignments']:
        if not a.get('createdAt') or not start<=stamp(a['createdAt'])<=end:
            continue
        receipts=[r for r in [a.get('entryOrder'),*a.get('exitOrders',[]),*a.get('scalpOrders',[])] if r]
        dates=[stamp(r[k]) for r in receipts for k in ('filledAt','updatedAt','submittedAt') if r.get(k)]
        later_revision=mandate.get('updated_at') and stamp(mandate['updated_at'])>end
        uncertain_as_of=later_revision and (a['status']!='closed' or not dates or a.get('settlements') or a.get('retainedCoreHandoffQuantity'))
        if uncertain_as_of or any(at>end for at in dates) or any(stamp(e['date']+'T00:00:00-05:00')>end for e in a.get('settlements',[]) if e.get('date')):
            omitted.append(a['assignmentId'])
            continue
        current.append(a)
    performance=_performance(current)
    invested=0.
    known=True
    for a in current:
        if a['status']!='closed' or not a['filledQuantity']:
            continue
        entry=a.get('entryOrder') or {}
        if (a['sleeve'] not in ('options','scalp') and a.get('side','buy')=='buy' and entry.get('averageFillPrice')
                and not a.get('retainedCoreHandoffQuantity') and not a.get('deliveredQuantity')):
            invested+=float(entry['averageFillPrice'])*a['filledQuantity']
        else:
            known=False
    performance.update(investedEntryDollars=invested if known and invested>0 else None,
        profitPerInvestedDollar=performance['netProfit']/invested if known and invested>0 and performance['netProfit'] is not None else None)
    return dict(tickerId=mandate['ticker_id'],assignments=[dict(assignmentId=a['assignmentId'],strategy=a['strategy'],
                sleeve=a['sleeve'],accountEnding=str(a['accountId'])[-4:] if a.get('accountId') else None,status=a['status'],filledQuantity=a['filledQuantity'],
                openQuantity=a.get('openQuantity'),entryOrderId=(a.get('entryOrder') or {}).get('orderId')) for a in current],
                performance=performance,unavailableAtCutoff=omitted)


def account_marks(observations, manifest, end):
    """Use only account-identified, timestamped exported paper equity and known external transfers."""
    start=stamp(manifest['originUtc'])
    opening=stamp(manifest['studySessions'][0]['openUtc'])
    by_role=defaultdict(list)
    seen={}
    for row in observations:
        if (row.get('role') not in manifest['accountRoles'] or row.get('paperOnly') is not True or not row.get('accountId')
                or row.get('currency')!='USD' or not row.get('sourceReceiptId') or not row.get('observedAt')):
            raise ValueError('Account observations require paper mode, an account ID, role, USD, receipt ID and observed time.')
        t=stamp(row['observedAt'])
        if not start<=t<=end:
            continue
        if type(row.get('equityUsd')) not in (int,float) or not isfinite(row['equityUsd']) or row['equityUsd']<0:
            raise ValueError('Invalid observed equity.')
        flow=row.get('cumulativeExternalNetTransfersUsd')
        if flow is not None and (type(flow) not in (int,float) or not isfinite(flow)):
            raise ValueError('Invalid observed cumulative external transfers.')
        row={key:row.get(key) for key in ('role','paperOnly','accountId','currency','observedAt','sourceReceiptId',
                                          'equityUsd','cashUsd','buyingPowerUsd','cumulativeExternalNetTransfersUsd')}
        identity=(row['accountId'],row['sourceReceiptId'])
        if identity in seen and seen[identity]!=row:
            raise ValueError('Conflicting duplicate account receipt.')
        if identity not in seen:
            by_role[row['role']].append(row)
        seen[identity]=row
    results={}
    ids=set()
    for role in manifest['accountRoles']:
        series=sorted(by_role[role],key=lambda r:stamp(r['observedAt']))
        accounts={row['accountId'] for row in series}
        if len(accounts)>1 or ids.intersection(accounts):
            raise ValueError('Each study role must retain one distinct paper account identity.')
        ids.update(accounts)
        base=next((r for r in reversed(series) if stamp(r['observedAt'])<=opening),None)
        latest=series[-1] if series else None
        change=latest['equityUsd']-base['equityUsd'] if base and latest and latest!=base else None
        observed_flows=change is not None and all(r.get('cumulativeExternalNetTransfersUsd') is not None for r in (base,latest))
        net=change-(latest['cumulativeExternalNetTransfersUsd']-base['cumulativeExternalNetTransfersUsd']) if observed_flows else None
        account=next(iter(accounts),None)
        def public(row):
            return {k:v for k,v in row.items() if k!='accountId'} if row else None
        results[role]=dict(status='observed' if net is not None else 'awaiting_attributed_equity_observations',
            accountEnding=account[-4:] if account else None,baseline=public(base),latest=public(latest),equityChangeUsd=change,netPnlUsd=net,
            returnOnOpeningEquity=net/base['equityUsd'] if net is not None and base['equityUsd']>0 else None)
    return results


def report(manifest,as_of,db_rows,mandates,authority,observations=(),extra_root=None):
    end=min(as_of,stamp(manifest['studySessions'][-1]['closeUtc']))
    start=stamp(manifest['originUtc'])
    if end<start:
        raise ValueError('Requested cutoff precedes study admission.')
    market,conflicts=collect_market(manifest,as_of,db_rows,extra_root)
    prior=[s['date'] for s in manifest['warmupSessions']]
    sessions=manifest['studySessions']
    active={}
    for symbol in PRIMARY:
        bars=market[symbol]
        row=next((r for r in mandates if r['symbol']==symbol),None)
        active[symbol]=dict(direction=PRIMARY[symbol],currentTickerStatus='retained_mandate' if row else 'no_scoped_mandate' if authority.get('receiptTablePresent') else 'receipt_authority_unavailable',
            warmupObserved=sum(day in bars for day in prior),missingWarmupSessions=[day for day in prior if day not in bars],
            latestObservedBeforeStudy=next((dict(session=day,**bars[day]) for day in reversed(prior) if day in bars),None),
            historicalReference=benchmark(symbol,bars,manifest['warmupSessions'],min(start,end)),
            benchmark=benchmark(symbol,bars,sessions,end),paper=attributed(row,start,end) if row else None,
            sessions=[dict(date=s['date'],status='observed' if s['date'] in bars else 'future' if end<stamp(s['openUtc']) else
                           'awaiting_completed_close' if end<stamp(s['closeUtc']) else 'observation_unavailable') for s in sessions])
    additional=[dict(symbol=i['symbol'],dollarVolumeRank=i['dollarVolumeRank'],warmupObserved=sum(d in market[i['symbol']] for d in prior),
                     observedStudySessions=sum(s['date'] in market[i['symbol']] for s in sessions)) for i in manifest['inventory'] if i['studyRole']=='research_coverage']
    return dict(studyId=manifest['studyId'],reportedAtUtc=as_of.isoformat(),measurementCutoffUtc=end.isoformat(),
        phase='before_first_open' if end<stamp(sessions[0]['openUtc']) else 'window_ended' if end>=stamp(sessions[-1]['closeUtc']) else 'in_window',
        receiptSource=authority,active=active,additionalResearchCoverage=additional,conflictingMarketObservations=conflicts,
        observedPaperAccounts=account_marks(observations,manifest,end))


def aggregate_session(symbol, session, history):
    start,end=stamp(session['openUtc']),stamp(session['closeUtc'])
    count=int((end-start).total_seconds()//300)
    if (history.status!='available' or history.truncated or history.feed!='sip' or history.symbol!=symbol
            or history.timeframe!='5Min' or len(history.bars)!=count):
        raise ValueError(f'incomplete_sip_session:{history.status}:{len(history.bars)}/{count}')
    rows=[asdict(bar) for bar in history.bars]
    for i,row in enumerate(rows):
        expected=start+timedelta(minutes=5*i)
        close=expected+timedelta(minutes=5)
        if (stamp(row['timestamp'])!=expected or not valid_bar({**row,'availableAfter':close.isoformat()},close,end)
                or type(row['volume']) not in (int,float) or not isfinite(row['volume']) or row['volume']<0):
            raise ValueError('invalid_or_missing_regular_session_bar')
    day=session['date']
    daily=dict(session=day,timestamp=datetime.fromisoformat(day).replace(tzinfo=NY).isoformat(),availableAfter=end.isoformat(),
               open=rows[0]['open'],high=max(r['high'] for r in rows),low=min(r['low'] for r in rows),
               close=rows[-1]['close'],volume=sum(r['volume'] for r in rows),observedFiveMinuteBars=count,
               inputSha256=sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest())
    return rows,daily


def capture_session(session,now):
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
    opened,closed=stamp(session['openUtc']),stamp(session['closeUtc'])
    if closed>now:
        raise ValueError('Only a completed exchange session can be captured.')
    expected=int((closed-opened).total_seconds()//300)
    results={}
    for symbol in PRIMARY:
        folder=HERE/'market'/symbol
        folder.mkdir(parents=True,exist_ok=True)
        dataset=folder/'market.json'
        raw_path=folder/(session['date']+'.5Min.json')
        meta=dict(provider='alpaca',symbol=symbol,feed='sip',adjustment='raw',timeframe='1Day',
                  assetClass='equity',regularSession=True,sourceInterval='5Min')
        market=read(dataset) if dataset.exists() else dict(provenance=meta,rows=[])
        prior=next((r for r in market['rows'] if r['session']==session['date']),None)
        if prior and raw_path.is_file():
            raw=read(raw_path)
            raw_bars=raw.get('bars',[])
            fingerprint=sha256(json.dumps(raw_bars,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            if (raw.get('session')!=session or raw.get('symbol')!=symbol or raw.get('feed')!='sip'
                    or raw.get('sha256')!=fingerprint or prior.get('inputSha256')!=fingerprint or len(raw_bars)!=expected):
                results[symbol]={'status':'unavailable','reason':'retained_sip_source_conflict'}
            else:
                results[symbol]={'status':'retained','barCount':expected,'inputSha256':fingerprint}
            continue
        try:
            history=get_historical_bars(AlpacaInstrumentRef(symbol),'5Min',start=opened.isoformat(),
                     end=(closed-timedelta(seconds=1)).isoformat(),limit=expected+1,feed='sip',sort='asc')
            bars,row=aggregate_session(symbol,session,history)
            raw=dict(provider='alpaca',feed='sip',timeframe='5Min',adjustment='raw',symbol=symbol,
                     requestedStart=history.start,requestedEnd=history.end,fetchedAt=history.fetchedAt,
                     session=session,barCount=len(bars),bars=bars,sha256=row['inputSha256'])
            if raw_path.exists() and read(raw_path).get('sha256')!=raw['sha256']:
                raise ValueError('conflicting_retained_regular_session')
            write(raw_path,raw)
            market['rows']=[r for r in market['rows'] if r['session']!=session['date']]+[row]
            market['rows'].sort(key=lambda r:r['session'])
            write(dataset,market)
            results[symbol]={'status':'captured','barCount':len(bars),'inputSha256':raw['sha256']}
        except (ValueError,OSError) as error:
            results[symbol]={'status':'unavailable','reason':str(error) if isinstance(error,ValueError) else type(error).__name__}
    return results


def capture_accounts():
    from app.python_models.trading_broker_observation import _distinct_paper_account, _resolve_paper_observer
    from app.python_models.trading_contract import TradingBoundaryError
    path=HERE/'account-observations.json'
    history=read(path) if path.exists() else []
    statuses={role:{'status':'unavailable','reason':'primary_paper_account_unavailable'} for role in ('main','scalp')}
    observed={}
    try:
        primary,_=_resolve_paper_observer()
        if primary is not None and primary.broker.is_paper:
            observed['main']=primary.broker.api.get_account()
            try:
                _,observed['scalp']=_distinct_paper_account(primary,observed['main'])
            except TradingBoundaryError as error:
                statuses['scalp']['reason']=str(error)
            except Exception as error:
                statuses['scalp']['reason']=type(error).__name__
    except Exception as error:
        statuses['main']['reason']=type(error).__name__
    for role,account in observed.items():
        try:
            raw_id=str(account.id or '')
            if not raw_id or account.currency!='USD':
                raise ValueError('unverified_paper_account_identity_or_currency')
            # Durable pseudonym plus display ending. No raw account identifier or credential enters a research file.
            identity='paper/'+sha256(raw_id.encode()).hexdigest()[:24]+'/'+raw_id[-4:]
            values={key:float(getattr(account,source)) for key,source in (
                    ('equityUsd','equity'),('cashUsd','cash'),('buyingPowerUsd','buying_power'))}
            if not all(isfinite(v) for v in values.values()) or values['equityUsd']<0:
                raise ValueError('unavailable_paper_equity')
            now=datetime.now(timezone.utc).isoformat()
            verified=dict(role=role,paperOnly=True,accountId=identity,currency='USD',observedAt=now,**values,
                          cumulativeExternalNetTransfersUsd=None)
            verified['sourceReceiptId']='alpaca-paper-account-snapshot/'+sha256(json.dumps(verified,sort_keys=True).encode()).hexdigest()[:24]
            history.append(verified)
            statuses[role]=dict(status='observed',observedAt=now,accountEnding=raw_id[-4:])
        except (AttributeError,TypeError,ValueError) as error:
            statuses[role]['reason']=type(error).__name__
    write(path,history)
    return statuses


def quarterly_study_view(project,deck):
    if str(project)!=STUDY_PROJECT or str(deck)!=STUDY_DECK:
        return {'status':'unavailable','reason':'quarterly_study_outside_project_or_deck'}
    required=[HERE/'manifest.json',HERE/'admission.json',HERE/'report.json']
    if not all(path.is_file() for path in required):
        return {'status':'unavailable','reason':'quarterly_study_not_initialized'}
    try:
        manifest,admission,result=map(read,required)
    except (OSError,ValueError):
        return {'status':'unavailable','reason':'quarterly_study_snapshot_unreadable'}
    if not _registered(manifest) or any(x.get('studyId')!=manifest['studyId'] for x in (admission,result)):
        return {'status':'unavailable','reason':'quarterly_study_manifest_scope_mismatch'}
    return dict(status='available',studyId=manifest['studyId'],manifest=manifest,admission=admission,report=result)


def _next_capture(manifest,previous,now):
    if now<stamp(manifest['originUtc']):
        return None
    latest=next((s for s in reversed(manifest['studySessions']) if stamp(s['closeUtc'])<=now),None)
    slot=latest['date'] if latest else 'admission'
    state=previous.get('refresh') or {}
    if state.get('slot')==slot:
        if state.get('complete'):
            return None
        attempted=state.get('attemptedAtUtc')
        if attempted and now<stamp(attempted)+timedelta(minutes=15):
            return None
        if now>=stamp(manifest['studySessions'][-1]['closeUtc'])+timedelta(hours=2):
            return None
    return slot


def refresh_quarterly_paper_study(project):
    """One scheduler admission/read after each close. Date-keyed completed observations are reused."""
    if str(project)!=STUDY_PROJECT or not (HERE/'manifest.json').is_file():
        return {'status':'unavailable','reason':'quarterly_study_outside_project_or_not_initialized'}
    if not _REFRESH_LOCK.acquire(blocking=False):
        return {'status':'already_running'}
    try:
        now=datetime.now(timezone.utc)
        manifest=read(HERE/'manifest.json')
        if not _registered(manifest):
            return {'status':'unavailable','reason':'quarterly_study_manifest_scope_mismatch'}
        previous=read(HERE/'report.json') if (HERE/'report.json').is_file() else {}
        slot=_next_capture(manifest,previous,now)
        if slot is None:
            return {'status':'current','studyId':manifest['studyId']}
        from app.python_models.postgres import connect_postgres
        with connect_postgres(autocommit=False) as lock:
            lock.execute('SET TRANSACTION READ ONLY')
            if not lock.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))',
                                ('quarterly-paper-study/'+str(project),)).fetchone()[0]:
                return {'status':'already_running'}
            previous=read(HERE/'report.json') if (HERE/'report.json').is_file() else {}
            if _next_capture(manifest,previous,now) is None:
                return {'status':'current','studyId':manifest['studyId']}
            captures={}
            for session in [manifest['warmupSessions'][-1],*manifest['studySessions']]:
                if stamp(session['closeUtc'])<=now:
                    captures[session['date']]=capture_session(session,now)
            statuses=capture_accounts()
            observed=datetime.now(timezone.utc)
            bars,mandates,authority=read_product(manifest,observed)
            result=report(manifest,observed,bars,mandates,authority,read(HERE/'account-observations.json'))
            complete=all(v['status'] in ('retained','captured') for day in captures.values() for v in day.values())
            result['admissionSnapshot']='admission.json' if (HERE/'admission.json').exists() else None
            result['refresh']=dict(slot=slot,attemptedAtUtc=now.isoformat(),complete=complete,
                                   regularSessions=captures,paperAccounts=statuses)
            write(HERE/'report.json',result)
            return dict(status='refreshed',studyId=manifest['studyId'],phase=result['phase'],refresh=result['refresh'])
    finally:
        _REFRESH_LOCK.release()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialize',action='store_true',help='Create the immutable study manifest if absent.')
    parser.add_argument('--refresh',action='store_true',help='Run the same read-only evidence capture as the study scheduler.')
    parser.add_argument('--archive-only',action='store_true',help='Explicitly omit product database reads.')
    parser.add_argument('--as-of',help='Historical timezone-aware cutoff. Use a separate output for comparisons.')
    parser.add_argument('--account-receipts',type=Path,help='JSON list of actual exported paper-account observations.')
    parser.add_argument('--market-root',type=Path,help='Optional directory of existing per-symbol SIP market.json archives.')
    parser.add_argument('--output',type=Path,default=HERE/'report.json')
    args=parser.parse_args()
    path=HERE/'manifest.json'
    if args.initialize and not path.exists():
        write(path,create_manifest())
    manifest=read(path)
    if args.refresh:
        if args.as_of or args.archive_only or args.market_root or args.account_receipts:
            parser.error('Refresh uses the registered study, its current market clock and normal paper observers.')
        print(json.dumps(refresh_quarterly_paper_study(STUDY_PROJECT)))
        return
    clock=datetime.now(timezone.utc)
    now=stamp(args.as_of) if args.as_of else clock
    if now>clock or args.as_of and args.output.resolve()==(HERE/'report.json').resolve():
        parser.error('A historical cutoff must be in the past and use a separate output.')
    if args.archive_only:
        bars,mandates,authority=[],[],{'status':'explicit_archive_only','receiptTablePresent':None}
    else:
        bars,mandates,authority=read_product(manifest,now)
    receipts=args.account_receipts or HERE/'account-observations.json'
    marks=read(receipts) if receipts.exists() else []
    result=report(manifest,now,bars,mandates,authority,marks,args.market_root)
    admission=HERE/'admission.json'
    if not admission.exists() and not args.as_of and not args.archive_only and result['phase']=='before_first_open':
        write(admission,dict(studyId=manifest['studyId'],manifestOriginUtc=manifest['originUtc'],capturedAtUtc=now.isoformat(),
            receiptSource=authority,active={k:{field:value[field] for field in ('warmupObserved','missingWarmupSessions',
                'latestObservedBeforeStudy','historicalReference','currentTickerStatus')} for k,value in result['active'].items()}))
    result['admissionSnapshot']='admission.json' if admission.exists() else None
    if args.output.exists() and args.output==HERE/'report.json':
        previous=read(args.output)
        if previous.get('refresh'):
            result['refresh']=previous['refresh']
        if args.archive_only and previous.get('receiptSource',{}).get('receiptTablePresent'):
            parser.error('Select a separate output for an archive-only comparison with a database-backed report.')
        if not marks and any(r.get('latest') for r in previous.get('observedPaperAccounts',{}).values()):
            parser.error('Supply the saved account observation export to preserve the original equity baseline.')
    write(args.output,result)
    print(json.dumps({'studyId':manifest['studyId'],'phase':result['phase'],'receiptSource':authority['status'],
                      'roles':dict(Counter(r['studyRole'] for r in manifest['inventory'])),
                      'warmupObserved':{k:r['warmupObserved'] for k,r in result['active'].items()}}))


if __name__=='__main__':
    main()
