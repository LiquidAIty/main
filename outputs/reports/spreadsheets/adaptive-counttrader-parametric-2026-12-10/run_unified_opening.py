# Entity: Trading
# Relationship: Measures the unified market-only opening engine and its subsequent Count validation against the saved annual Quant archive.
import argparse
import csv
import gzip
import json
import sys
from collections import Counter, defaultdict, deque
from statistics import fmean, median

from study_inputs import ANNUAL, FEE, NATIVE, OPENING, OUT, PERIOD, ROOT, SPLIT, SYMBOLS, divide, inputs, iso, read, sign, stamp, write_csv, write_json
from unified_opening import Direction, MarketSession, POLICIES, SUB_FIVE_MINUTE_SOURCES, decision_stream, observed_at, validate_count

sys.path.insert(0,str(ROOT/'apps/python-models'))
ELAPSED=(5,15,30,60,120,180,240)
FIXED=('13:30','14:30','15:30')
PRIMARY='Opening continuation 30m occupancy'
CONTROL_NAMES={*NATIVE,'Opening Session Momentum early return'}
NATIVE_CLOCKS=(
    ('Gap Continuation','previous session + opening quote','opening hypothesis','Positive gap above yesterday high',5,'long'),
    ('Gap Fade','prior daily range + opening gap','reversal hypothesis','Prior range >= 1%, gap >= 0.5%, prior SMA200',5,'both signals; long fills'),
    ('Opening Gap Reversal','early quote + daily ATR14/SMA100','reversal hypothesis','Gap down >= 1.2 daily ATR; above $10 and SMA100',5,'long'),
    ('Brusco Opening Bias','5m','opening hypothesis','First completed candle direction; optional NQ filter off',5,'both signals; long fills'),
    ('Stocks in Play','5m + prior 14 openings','relative opening volume and breakout','RVOL >= 1; first opening range break in candle direction',5,'long archive; bidirectional participation metric'),
    ('Pderer ORB','5m range, later price trigger','range breakout','Opening direction, prior $0.50 ATR and 1M volume, price >= $5; stop trigger at the range level',5,'both arms; long fills'),
    ('Ascendro Break and Retest','5m breakout, retest, ignition','continuation and retest','60% body, 1.2x volume, quiet retest, stronger follow-through; scan first 90m',20,'both'),
    ('VWAP Trend','5m independently updated','trend relationship','Completed HLC3 VWAP side',5,'both signals; long fills'),
    ('VWAP Reclaim','15m wait plus 5m','retest and reclaim','Flush below VWAP, close above, <= 1 crossing, low volume',20,'long'),
    ('Saarva ORB','15m range and later 15m close','larger breakout','Close outside first 15m range; pinned midpoint limit is a separate execution rule',30,'both'),
    ('Noise Area Momentum','30m checkpoints','noise clearance','Past 14 same-clock mean absolute movement; exceeds envelope and VWAP',30,'both signals; long fills'),
    ('Bateman ORB','30m range then 5m close','larger breakout and volume','Pinned 30m opening range and 1.2x relative volume',35,'both'),
    ('Opening Session Momentum','30m first return; final 30m order','late trading comparator','First half-hour return relative to prior close',180,'both signals; long fills'),
    ('Existing CountTrader','5m archived breakout before gates','forecast-assisted comparator','Raw stored opening breakout flag; combined native orders retain forecast gates',10,'both pre-gate observations; long fills'),
)


def archived_signals():
    paths=defaultdict(set)
    with (OUT/'opening-signal-paths.csv').open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            if row['family'] in NATIVE:
                paths[row['symbol'],row['session']].add((int(row['time']),row['family'],int(row['side'])))
    return {key:tuple(sorted(s)) for key,s in paths.items()}


def make_market_sessions(markets, signals):
    for symbol,market in markets.items():
        prior=deque(maxlen=14)
        saved=read(OPENING/f'{symbol}-evidence.json.gz')['days']
        for date,day in sorted(saved.items()):
            if date in market['days']:
                raw=market['days'][date]
                first=raw['first']
                rvol=divide(raw['bars'][first]['volume'],fmean(prior)) if len(prior)==14 else None
                yield symbol,date,raw,MarketSession(first,raw['close'],raw['bars'],raw['memory'],
                    raw['previous']['close'],rvol,signals.get((symbol,date),()))
            prior.append(day['bars'][0]['volume'])


def source_controls(session):
    out={}
    initial=session.bars[session.start]
    for t,family,side in session.source_events:
        if family in out or not session.start<=t<session.close:
            continue
        q=observed_at(session,t)
        if q is None:
            continue
        # Pderer's archived signal arms a stop. The state machine reconstructs the actual trigger separately.
        if family=='Pderer ORB':
            family='Pderer setup only'
            if family in out:
                continue
        boundary=initial['high'] if side>0 else initial['low']
        out[family]=Direction(t,side,q,boundary,(family,))
    time=session.start+1800
    side=sign(session.bars[time-300]['close']-session.previous_close)
    if side:
        out['Opening Session Momentum early return']=Direction(time,side,observed_at(session,time),
                                                               session.previous_close,('first half-hour',))
    return out


def score(session, direction):
    t=direction.time
    targets={f'{n}m':t+n*60 for n in ELAPSED} | {'official close':session.close,'timed exit':session.close-1800}
    for text in FIXED:
        h,m=map(int,text.split(':'))
        targets[text]=session.start+(h*60+m-570)*60
    bars=session.bars
    for target,end in targets.items():
        if end<=t or end>session.close:
            continue
        price=observed_at(session,end)
        if price is None:
            continue
        signed=direction.side*(price-direction.price)
        known=[bars[b] for b in range(t,end,300)]
        front=max(b['high'] for b in known) if direction.side>0 else min(b['low'] for b in known)
        back=min(b['low'] for b in known) if direction.side>0 else max(b['high'] for b in known)
        return_bps=10000/direction.price
        yield dict(target=target,exitPrice=price,correct=signed>0,alwaysLongCorrect=price>direction.price,
                   alwaysShortCorrect=price<direction.price,netBps=(signed-FEE*(price+direction.price))*return_bps,
                   favorableBps=max(0.,direction.side*(front-direction.price))*return_bps,
                   adverseBps=max(0.,direction.side*(direction.price-back))*return_bps)


def add_scores(aggregate,key,outcomes,side):
    for r in outcomes:
        counter=aggregate[*key,r['target']]
        counter.update(observations=1,hits=r['correct'],long=side==1,short=side==-1,
            longHits=r['correct'] and side==1,shortHits=r['correct'] and side==-1,
            alwaysLong=r['alwaysLongCorrect'],alwaysShort=r['alwaysShortCorrect'],
            netBps=r['netBps'],adverseBps=r['adverseBps'],favorableBps=r['favorableBps'])


def summarize(aggregate):
    for (ticker,method,target),row in sorted(aggregate.items()):
        n=row['observations']; longs=int(row['long']); shorts=int(row['short'])
        long_acc=divide(row['longHits'],longs); short_acc=divide(row['shortHits'],shorts)
        yield dict(ticker=ticker,method=method,target=target,observations=n,correct=row['hits'],accuracy=divide(row['hits'],n),
                   longs=longs,longAccuracy=long_acc,shorts=shorts,shortAccuracy=short_acc,
                   balancedAccuracy=(long_acc+short_acc)/2 if longs and shorts else None,
                   alwaysLongAccuracy=divide(row['alwaysLong'],n),alwaysShortAccuracy=divide(row['alwaysShort'],n),
                   netBps=divide(row['netBps'],n),favorableBps=divide(row['favorableBps'],n),adverseBps=divide(row['adverseBps'],n))


def count_group(value,side):
    return 'unavailable' if value is None else 'neutral' if value==0 else 'agrees' if sign(value)==side else 'opposes'


def forecast_tests(symbol,date,market,raw,method,decision,eligible,aggregates,matches):
    value=raw.get('count') if raw.get('cutoff') and stamp(raw['cutoff'])<market.start else None
    outcome=score(market,decision)
    for result in outcome:
        price=result['exitPrice']; origin=market.previous_close
        target=result['target']
        group=count_group(value,decision.side)
        for ticker in (symbol,'ALL',f"ALL {'Jul-Nov' if date>=SPLIT else 'Dec-Jun'}"):
            row=aggregates[ticker,method,group,target]
            row.update(n=1,marketCorrect=result['correct'],entryAlignedCount=(value is not None and value*(price-decision.price)>0),
                       priorCloseAlignedCount=(value is not None and value*(price-origin)>0),
                       marketAfterFeesBps=result['netBps'],
                       inverseAfterFeesBps=-result['netBps']-20000*FEE*(price+decision.price)/decision.price)
        if target in ('60m','timed exit','official close'):
            matches.append(dict(ticker=symbol,session=date,method=method,time=iso(decision.time),
                target=target,side=decision.side,count=value,countState=group,quote=decision.price,marketCorrect=result['correct'],
                previousClose=origin,medianForecast=raw.get('median'),targetPrice=price,strict=eligible,
                forecastCutoff=raw.get('cutoff'),**({'modelPrices':json.dumps(raw.get('models',{}),sort_keys=True),
                    'modelVotes':json.dumps({k:v.get('vote') for k,v in raw.get('votes',{}).items()},sort_keys=True)}
                    if target=='official close' and method==PRIMARY else {})))


def ensure_inventory():
    with (OUT/'01-opening-bot-coverage.csv').open(encoding='utf-8-sig',newline='') as stream:
        retained=[x for x in csv.DictReader(stream) if x.get('nativeReceiptsAvailable')=='True']
    detail={name:(clock,role,confirmation,first,sides) for name,clock,role,confirmation,first,sides in NATIVE_CLOCKS}
    rows=[]
    for r in retained:
        if r['family'] not in detail:
            continue
        timeframe,role,formula,first,sides=detail[r['family']]
        rows.append(dict(**r,sourceClock=timeframe,role=role,confirmation=formula,earliestMinutes=first,directionalCoverage=sides,
                         data='completed market bars, previous session or volume history where applicable',
                         expiration='source window or final 30m cutoff; breakout invalidated on close inside source range'))
    for name,(timeframe,enabled) in SUB_FIVE_MINUTE_SOURCES.items():
        rows.append(dict(family=name,sourceClock=timeframe,directionalCoverage='disabled and untested',
                         data='genuine observations only',enabled=enabled))
    write_csv('unified-opening-source-inventory.csv',rows)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--sessions',type=int,help='Short verification sample per ticker; leaves annual output separate.')
    options=parser.parse_args()
    scope,markets=inputs()
    signals=archived_signals()
    seen=Counter(); coverage=Counter(); outcome=defaultdict(Counter); by_count=defaultdict(Counter)
    forecasts=[]; summary=[]; decision_rows=[]; readiness=[]
    selected=POLICIES
    if options.sessions:
        selected=tuple(p for p in POLICIES if p.name in (PRIMARY,'Opening continuation 15m occupancy'))
    prefix='unified-opening-sample-' if options.sessions else 'unified-opening-'
    output_path=OUT/(prefix+'state.jsonl.gz')
    with gzip.open(output_path.with_suffix('.partial'),'wt',encoding='utf8',compresslevel=4) as ledger_file:
        for ticker,date,raw,market in make_market_sessions(markets,signals):
            if options.sessions and seen[ticker]>=options.sessions:
                continue
            seen[ticker]+=1
            confirmed,ledger,ready=decision_stream(market,selected)
            controls=source_controls(market)
            if 'C Brusco + Pderer' in confirmed:
                controls['Pderer ORB']=confirmed['C Brusco + Pderer']
            if not confirmed:
                ledger.append(dict(time=market.close-1800,state='NO_TRADE',source='no market confirmation'))
            for tf in (15,30,60,240):
                for visits in (1,3):
                    first=ready.get((tf,visits))
                    readiness.append(dict(ticker=ticker,session=date,minutes=tf,minOccupancy=visits,ready=first is not None,
                                          available=iso(first) if first else None,elapsed=(first-market.start)/60 if first else None))
            for method in (*[p.name for p in selected],*sorted(CONTROL_NAMES|{'Pderer setup only'})):
                candidate=confirmed.get(method) or controls.get(method)
                validation,net_reward=validate_count(candidate,(raw.get('cutoff'),raw.get('count'),raw.get('median')),market.start)
                active=validation=='validated'
                decision_rows.append(dict(ticker=ticker,session=date,method=method,confirmed=candidate is not None,
                    time=iso(candidate.time) if candidate else None,side=candidate.side if candidate else None,
                    price=candidate.price if candidate else None,reference=candidate.reference if candidate else None,
                    evidence='|'.join(candidate.checks) if candidate else '',strict=validation,forecastReward=net_reward,
                    elapsed=(candidate.time-market.start)/60 if candidate else None))
                pools=(ticker,'ALL',f"ALL {'Dec-Jun' if date<SPLIT else 'Jul-Nov'}")
                for pool in pools:
                    coverage[pool,method,'all']+=1
                    coverage[pool,method,validation]+=1
                if not candidate:
                    continue
                targets=list(score(market,candidate))
                for pool in pools:
                    add_scores(outcome,(pool,method),targets,candidate.side)
                    if active:
                        add_scores(outcome,(pool,method+' / strict Count validation'),targets,candidate.side)
                    elif validation=='Count invalidated by opening':
                        add_scores(outcome,(pool,method+' / disagreement override diagnostic'),targets,candidate.side)
                # The pre-gate CountTrader raw signal is useful as a benchmark, but stays out of independent override validation.
                if method in {p.name for p in selected}:
                    forecast_tests(ticker,date,market,raw,method,candidate,active,by_count,forecasts)
            if PRIMARY in confirmed:
                result=confirmed[PRIMARY]
                status,_=validate_count(result,(raw.get('cutoff'),raw.get('count'),raw.get('median')),market.start)
                ledger.append(dict(time=result.time,state='COUNT_VALIDATED' if status=='validated' else 'NO_TRADE',
                                   side=result.side,source=status,reference=result.price))
                if status=='validated':
                    ledger.append(dict(time=result.time,state='TRADE_ELIGIBLE',side=result.side,source='strict policy',reference=result.price))
                for tf in (60,240):
                    for time in range(market.start+tf*60,market.close,tf*60):
                        if time>result.time:
                            ledger.append(dict(time=time,state='FOUR_HOUR_REVIEW' if tf==240 else 'HOURLY_MANAGEMENT',
                                               source=f'completed {tf}m candle',reference=market.bars[time-300]['close']))
            ledger.sort(key=lambda row:row['time'])
            ledger_file.write(json.dumps(dict(ticker=ticker,session=date,observations=ledger),separators=(',',':'))+'\n')
            if seen[ticker] in (1,50,100,150,200,251):
                print(ticker,seen[ticker],date,flush=True)
    output_path.with_suffix('.partial').replace(output_path)
    if not options.sessions and seen!=Counter({s:len(scope['scoredSessions']) for s in SYMBOLS}):
        raise ValueError(f'Unexpected annual coverage {seen}')
    for (ticker,method,group,target),row in sorted(by_count.items()):
        n=row['n']
        summary.append(dict(ticker=ticker,method=method,countGroup=group,target=target,observations=n,
            marketCorrect=row['marketCorrect'],marketAccuracy=row['marketCorrect']/n,
            countAccuracyFromEntry=row['entryAlignedCount']/n if group in ('agrees','opposes') else None,
            countAccuracyFromPriorClose=row['priorCloseAlignedCount']/n if group in ('agrees','opposes') and target=='official close' else None,
            marketAfterFeesBps=row['marketAfterFeesBps']/n,
            oppositeAfterFeesBps=row['inverseAfterFeesBps']/n if group=='opposes' else None))
    write_csv(prefix+'decisions.csv',decision_rows)
    write_csv(prefix+'scored.csv',summarize(outcome))
    write_csv(prefix+'coverage.csv',(dict(ticker=t,method=m,reason=r,sessions=n) for (t,m,r),n in sorted(coverage.items())))
    write_csv(prefix+'count-validation.csv',summary)
    write_csv(prefix+'conditional-rows.csv',forecasts)
    write_csv(prefix+'zone-readiness.csv',readiness)
    if not options.sessions:
        ensure_inventory()
        write_json(prefix+'configuration.json',dict(period=PERIOD,capitalBenchmark=100000,feesPerSide=FEE,
            proposed=PRIMARY,paperOnly=True,lowerTimeframes=SUB_FIVE_MINUTE_SOURCES,
            trials=[vars(p) for p in POLICIES],
            reviewParameters=dict(zoneMinutes=[15,30],occupiedBars=[1,3],openingVolumeRatio=[1.0,1.2],
                persistence=['completed hold','Ascendro','VWAP reclaim'],largerConfirmation=['Saarva','Noise Area','Bateman'],
                requireVWAP=[False,True],reversalBranch=[False,True],countPolicy=['strict','disagreement diagnostic']),
            limits=['No new forecast calls', 'OHLCV directional volume is estimated',
                    'Forecast disagreement is graded without changing the market-only receipt',
                    'Comparison periods were previously inspected']))


if __name__=='__main__':
    main()
