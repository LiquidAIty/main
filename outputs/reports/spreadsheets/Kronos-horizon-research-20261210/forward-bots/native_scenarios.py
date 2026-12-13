# Entity: Trading
# Relationship: Runs selected native strategies on archived causal Kronos OHLCV paths and relates their forecast trades to independent historical native cycles.
import os
for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','BLIS_NUM_THREADS','NUMBA_NUM_THREADS'):
    os.environ[key]='1'
import csv,gzip,json,sys,datetime as dt,math,traceback,time
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor,as_completed
import psutil
psutil.Process().cpu_affinity([n for n in psutil.Process().cpu_affinity() if 4<=n<=7])
HERE=Path(__file__).resolve().parent
REPO=next(p for p in HERE.parents if (p/'apps/python-models').is_dir())
YEAR=REPO/'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path[:0]=[str(REPO/'apps/python-models'),str(YEAR)]
MODES=(('raw','latest'),('raw','median'),('raw','fitness'),('rebased','median'),('rebased','fitness'))
HORIZONS=(1,3,5,7)
def readcsv(path):
    with (gzip.open(path,'rt',encoding='utf-8-sig') if path.suffix=='.gz' else path.open(encoding='utf-8-sig')) as f:return list(csv.DictReader(f))
def writecsv(path,data):
    if not data:return
    cols=list(dict.fromkeys(k for r in data for k in r));tmp=path.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(data)
    tmp.replace(path)
def load_cases():
    six=readcsv(HERE/'six-selected-by-capital-day.csv')
    ex=json.load(gzip.open(YEAR/'winning-trade-fitness/original-extension-receipts.json.gz','rt'))
    case=[]
    for pick in six:
        s=pick['symbol'];b=pick['bot']; original=json.loads((YEAR/f'{s}-baseline.json').read_bytes())['bots'].get(b+'/long')
        if original:
            rec=original['base'];trades=rec['completedTrades'];opened=rec['openTrade'];setting=rec['settings'];engine=rec['engine'];equity=rec['equitySeries'];decisions=rec['sessionDecisions']
        else:
            rec=next(x for x in ex[s]['originals'] if x['genome']['strategy']['bot']==b)
            trades=rec['positions'];opened=rec['openPosition'];setting=rec['genome']['strategy']['settings'];engine=rec['genome']['strategy']['engine'];equity=rec['equity'];decisions=rec['decisions']
        for ord,t in enumerate(trades+([opened] if opened else []),1):
            ent=t['open'];day=ent['session'];dec=next(x for x in decisions if x.get('orderId')==ent['orderId'])
            cap=next((x['equity'] for x in reversed(equity) if x['session']<day),100000.)
            cutoff=dec['cutoff'];assert dt.datetime.fromisoformat(cutoff)<dt.datetime.fromisoformat(ent['timestamp'])
            case.append(dict(id=f'{s}/{b}/{ord}',symbol=s,bot=b,ordinal=ord,cutoff=cutoff,origin=cutoff[:10],entry=day,
                selected=ord==int(pick['ordinal']),nativeEntryPrice=ent['price'],nativeShares=ent['quantity'],nativeOrder=ent['orderId'],
                nativeLastExit=t['closes'][-1]['session'] if ord<=len(trades) else None,
                realized=t['pnl'] if ord<=len(trades) else None,capital=cap,engine=engine,settings=setting,
                source=pick['source']))
    return case
def prepare():
    global BARS,CASES,PATHS,CALENDAR
    import pandas_market_calendars as mcal
    schedule=mcal.get_calendar('NYSE').schedule('2025-11-01','2026-12-31')
    CALENDAR={d.date().isoformat():(d.tz_localize('America/New_York').tz_convert('UTC').isoformat(),r.market_close.isoformat()) for d,r in schedule.iterrows()}
    BARS={s:json.loads((YEAR/'market'/f'{s}-daily.json').read_bytes())['rows'] for s in ('SPY','GLD','USO')}
    CASES={c['id']:c for c in load_cases()}; wanted={(c['symbol'],c['origin']) for c in CASES.values()}
    PATHS=defaultdict(dict)
    for fn in [HERE.parent/'overlap/native-scenario-ohlcv.csv.gz',HERE/'six-causal-forecast-ohlcv.csv']:
        if not fn.exists():continue
        for r in readcsv(fn):
            if (r['mode'],r['method']) not in MODES or (r['symbol'],r['cutoff']) not in wanted or r['status']!='available':continue
            ts,cl=CALENDAR[r['target']];bar={k:float(r[k]) for k in ('open','high','low','close','volume')}
            assert 0<bar['low']<=min(bar['open'],bar['close'])<=max(bar['open'],bar['close'])<=bar['high'] and bar['volume']>=0
            bar.update(timestamp=ts,session=r['target'],availableAfter=cl)
            PATHS[r['symbol'],r['cutoff'],r['mode'],r['method']][int(r['horizon'])]=bar
def base_result(c,mode,method):
    return {k:c[k] for k in ('id','symbol','bot','ordinal','cutoff','entry','selected','nativeEntryPrice','nativeShares','nativeLastExit','realized')}|{'mode':mode,'method':method}
def scenario(args):
    ident,mode,method=args;c=CASES[ident];result=base_result(c,mode,method)
    path=PATHS[c['symbol'],c['origin'],mode,method];future=[]
    for h in range(1,8):
        if h not in path:break
        future.append(path[h])
    if not future:
        return [dict(result,horizon=h,gate='abstain_missing_ohlcv') for h in HORIZONS]
    prefix=[r for r in BARS[c['symbol']] if r['session']<=c['origin']]
    assert prefix[-1]['availableAfter']==c['cutoff'] and future[0]['session']==c['entry']
    market=prefix+future
    from app.python_models.trading_backtest import _run
    from app.python_models.workbench_bots import BotSettings
    import contextlib,io
    if c['engine']=='custom_indicator':
        import baseline
        baseline.enable_study_signals(market)
    start=(dt.date.fromisoformat(c['entry'])-dt.timedelta(days=1)).isoformat()
    end=(dt.date.fromisoformat(future[-1]['session'])+dt.timedelta(days=1)).isoformat()
    with contextlib.redirect_stdout(io.StringIO()):
        out=_run(c['engine'],[c['symbol']],start,end,c['capital'],5,0,settings=BotSettings.model_validate(c['settings']),market_rows={c['symbol']:market},market_feed='sip')
    assert not out['brokerOrdersSubmitted'] and out['engine']=='LumiBot'
    rows=out['decisions'];fills=out['fills']
    row=next((d for d in rows if d['session']==c['entry']),{})
    buy=next((f for f in fills if f['orderId']==row.get('orderId') and f['session']==c['entry'] and f['side']=='buy'),None)
    evt=dict(result,availableH=len(future),engine=out['engine'],version=out['version'],causalWarmup=len(prefix),startingCapital=c['capital'],
          usedCutoff=row.get('cutoff'),entryAction=row.get('action'),scenarioFills=fills,scenarioDecisions=[{k:d[k] for k in ('session','cutoff','action','orderId','orderStatus','exitReason','positionDirection') if k in d} for d in rows],predictedBars=future,simSeconds=out['computeSeconds'])
    folder=HERE/'simulation-receipts';folder.mkdir(exist_ok=True)
    name=f"{c['symbol']}-{c['bot']}-{c['ordinal']}-{mode}-{method}.json.gz"
    with gzip.open(folder/name,'wt',encoding='utf8') as f:json.dump(evt,f,separators=(',',':'),allow_nan=False)
    if buy is None:return [dict(result,horizon=h,gate='abstain_missing_ohlcv' if len(future)<h else 'abstain_native_entry_not_reproduced',receipt=name,firstDec=rows[0]['session'] if rows else None,entryAction=row.get('action')) for h in HORIZONS]
    assert row['cutoff']==c['cutoff'] and abs(buy['price']-future[0]['open'])<.0001, (row,buy,future[0])
    output=[]
    for h in HORIZONS:
        if h>len(future):
            output.append(dict(result,horizon=h,gate='abstain_missing_ohlcv',receipt=name));continue
        last=future[h-1];active=[f for f in fills if f['session']<=last['session'] and f['id']>=buy['id']]
        cash=0.;held=0.;fees=0.;exit_day=None;exit_price=None
        for f in active:
            qty=f['quantity']*(1 if f['side']=='buy' else -1)
            held+=qty;fees+=f['tradeCost'];cash-=qty*f['price']+f['tradeCost']
            if abs(held)<1e-8:
                exit_day=f['session'];exit_price=f['price'];break
        terminal_mark=held*last['close'];estimated_fee=abs(terminal_mark)*.0005
        profit=cash+terminal_mark-estimated_fee;basis=buy['price']*buy['quantity']
        output.append(dict(result,horizon=h,gate='accepted' if profit>0 else 'rejected',predictedNet=profit,predictedReturn=profit/basis,
            nativeScenarioStatus='closed_by_native_rule' if exit_day else 'open_marked_at_horizon',simEntryPrice=buy['price'],simShares=buy['quantity'],
            simExit=exit_day,simExitPrice=exit_price,terminalPrice=last['close'],executedFees=fees,hypotheticalClosingFee=estimated_fee,
            receipt=name))
    return output
def save_summary(results):
    vals=[]
    for mode,method in MODES:
        for h in HORIZONS:
            for sym in ['SPY','GLD','USO','Pooled']:
                rows=[r for r in results if (r['mode'],r['method'],r['horizon'])==(mode,method,h) and (sym=='Pooled' or r['symbol']==sym)]
                if not rows:continue
                complete=[r for r in rows if r['realized'] is not None]; covered=[r for r in complete if r['gate'] in ('accepted','rejected')]; rejected=[r for r in covered if r['gate']=='rejected']; accepted=[r for r in covered if r['gate']=='accepted']
                gains=sum(max(0,r['realized']) for r in covered);losses=sum(max(0,-r['realized']) for r in covered)
                avoided=sum(max(0,-r['realized']) for r in rejected);sac=sum(max(0,r['realized']) for r in rejected)
                vals.append(dict(mode=mode,method=method,horizon=h,symbol=sym,allClosed=len(complete),openActual=len(rows)-len(complete),covered=len(covered),abstained=len(complete)-len(covered),accepted=len(accepted),rejected=len(rejected),acceptedWinners=sum(r['realized']>0 for r in accepted),acceptedLosers=sum(r['realized']<0 for r in accepted),rejectedWinners=sum(r['realized']>0 for r in rejected),rejectedLosers=sum(r['realized']<0 for r in rejected),baselineCoveredProfit=gains,baselineCoveredGrossLoss=losses,grossLossAvoided=avoided,profitForgone=sac,grossProfitRetained=gains-sac,retainedPercent=(gains-sac)/gains if gains else None,netDifference=avoided-sac,forecastedNativeCompleted=sum(r.get('nativeScenarioStatus')=='closed_by_native_rule' for r in covered)))
    writecsv(HERE/'forward-native-summary.csv',vals)
def main():
    prepare();progress=HERE/'forward-native-progress.json'
    out=[];pending=[];errors=[]
    for ident in sorted(CASES,key=lambda k:(not CASES[k]['selected'],CASES[k]['entry'])):
        c=CASES[ident]
        for mode,method in MODES:
            if 1 in PATHS[c['symbol'],c['origin'],mode,method]:pending.append((ident,mode,method))
            else:out.extend([dict(base_result(c,mode,method),horizon=h,gate='abstain_missing_ohlcv') for h in HORIZONS])
    def report(phase,n):
        tmp=progress.with_suffix('.tmp');tmp.write_text(json.dumps(dict(phase=phase,pid=os.getpid(),totalTasks=len(pending),completedTasks=n,errors=errors,entries=len(CASES),accepted=sum(r['gate']=='accepted' for r in out),receipts=len(list((HERE/'simulation-receipts').glob('*.gz'))),lastUpdate=dt.datetime.now(dt.timezone.utc).isoformat())));tmp.replace(progress)
    writecsv(HERE/'forward-native-events.csv',out);report('running',0)
    with ProcessPoolExecutor(max_workers=3,initializer=prepare) as pool:
        jobs={pool.submit(scenario,x):x for x in pending}
        for n,f in enumerate(as_completed(jobs),1):
            try:out.extend(f.result())
            except Exception as e:
                ident,mode,method=jobs[f];c=CASES[ident];errors.append(dict(case=ident,method=method,mode=mode,exception=''.join(traceback.format_exception(e))))
                out.extend([dict(base_result(c,mode,method),horizon=h,gate='abstain_execution_error') for h in HORIZONS])
            if n==1 or n%5==0:
                writecsv(HERE/'forward-native-events.csv',out);save_summary(out);report('running',n)
    writecsv(HERE/'forward-native-events.csv',out);save_summary(out);report('finished',len(pending))
if __name__=='__main__':main()

