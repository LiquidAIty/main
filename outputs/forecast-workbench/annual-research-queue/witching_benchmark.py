# Entity: Trading
# Relationship: Times the FSLR witching interval with pinned Quant receipts and a separate Historical Analogue comparison.
import argparse
from contextlib import ExitStack
import os, sys, json, time, math, uuid, logging, warnings
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from collections import Counter, defaultdict
for name in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS','TORCH_NUM_THREADS'):
    os.environ[name]='1'
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TORCH_DEVICE_BACKEND_AUTOLOAD']='0'
here=Path(__file__).resolve().parent/'recent-2025-12-15_to_2026-12-11/market/FSLR'
sys.path.insert(0,str(here.parents[5]/'apps/python-models'))
from app.python_models.quant_study_forecasts import retain_receipts, forecast_recipe, COMPONENTS, causal_evidence
from app.python_models.quant_study_archive import completed_archive, studied_profile
from app.python_models.quant_forecast_batch import connect_postgres, require_forecast_card, DATA
from app.python_models.forecast_workbench import PEERS
from app.python_models.frogtrader_agreement import resolved_answer, answer
from app.python_models.volatility_count import normalized_volatility_count
from app.python_models.trading_workbench_runs import _supercandle_payload
from psycopg.rows import dict_row
sys.path.insert(0,str(DATA))
from research_evidence import weighted_groups
scope=('cc1deb71-d059-46b8-975d-e2473dacf132','deck_builder','card_da2591b04e8e41e7')
extra='analogue.direction'
out=here/'witching-20260618-20260918'
def save(name,data):
    path=out/name
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,allow_nan=False,default=str),encoding='utf8')
    tmp.replace(path)
def load():
    import pandas_market_calendars as mc
    days=[str(d.date()) for d in mc.get_calendar('NYSE').valid_days('2021-01-01','2026-12-11')]
    slots={day:i for i,day in enumerate(days)}
    markets={}
    for symbol in ('FSLR',*PEERS):
        source=json.loads((here.parent/symbol/'market.json').read_bytes())
        p=source['provenance']
        assert (p['symbol'],p['feed'],p['adjustment'])==(symbol,'sip','raw')
        bars=source['rows']
        indexes=[slots[b['session']] for b in bars]
        assert indexes==sorted(set(indexes))
        markets[symbol]=dict(rows=bars,slot=indexes)
    return markets
def init(revision,study,profile,inputs):
    global db,markets,rev,sid,config
    import torch
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    logging.getLogger('pytorch_lightning').setLevel(logging.ERROR)
    warnings.filterwarnings('ignore',category=UserWarning)
    db=connect_postgres()
    markets=inputs
    rev,sid,config=revision,study,profile
def issue(job):
    model,target=job
    started=time.perf_counter()
    vol=model in config['volatility']
    sub=dict(config,directional=[] if vol else [model],volatility=[model] if vol else [])
    plan=dict(definition=dict(ticker='FSLR',first=target,last=target),marketFeed='sip',
              studiedProfile=sub,coverage=dict(newForecasts=1))
    progress={}
    def checkpoint(p):
        progress.update(p)
        return True
    from app.python_models.forecast_workbench import required_symbols
    inputs={key:markets[key] for key in required_symbols(COMPONENTS[model],'FSLR')}
    with db.cursor(row_factory=dict_row) as cur:
        result=retain_receipts(cur,scope,sid,rev,plan,inputs,checkpoint,retry_unavailable=True)
    row=next(iter(result.values()))[model]
    return model,row,dict(worker=os.getpid(),elapsed=time.perf_counter()-started,**progress)
def run(sessions,allow_partial):
    global out
    began=time.perf_counter()
    card=require_forecast_card(*scope)
    assert card['runtime_profile']=='quant-analyst' and card['can_backtest']
    config=studied_profile(completed_archive())
    config['recipes'][extra]=forecast_recipe(COMPONENTS[extra],'1Day')
    roster=config['directional']+config['volatility']
    assert len(roster)==18
    models=roster+[extra]
    blocked={}
    try:
        from coreforecast.grouped_array import GroupedArray
    except (ImportError,OSError) as error:
        if not allow_partial:
            raise
        blocked={m:str(error) for m in roster if COMPONENTS[m].dependency=='neuralforecast'}
    # Each one-process pool keeps its own fitted libraries and historical features.
    groups=[['mlp.direction',extra],['chronos2.sequence','bolt.sequence'],
            ['kronos-mini.ohlc','garch.variance','gjr.variance'],
            ['jev.direction_sequence','hmm.direction','arima.return','ets.return','localtrend.return',
             'locallevel.return','gaussiannb.direction','quantile.quantiles']]
    assigned={m for group in groups for m in group}
    neural=[m for m in models if m not in assigned and m not in blocked]
    if neural:
        groups.append(neural)
    if blocked:print('Blocked before inference:',blocked,flush=True)
    inputs=load()
    bars=inputs['FSLR']['rows']
    indexes=[i for i,r in enumerate(bars) if '2026-06-18'<=r['session']<'2026-09-18']
    assert len(indexes)==63 and bars[indexes[-1]+1]['session']=='2026-09-18'
    sid=str(uuid.uuid4())
    out=out.parent/(out.name+'-'+sid)
    out.mkdir()
    receipts={}
    history=defaultdict(list)
    grades=history[extra+'@1']
    runlog=[]
    def report():
        total=Counter()
        for d in runlog:
            for m,p in d['timing'].items():
                total['calls' if m!=extra else 'analogueCalls']+=p['computed']
                total['reused']+=p['reused']
                total['unavailable']+=p['unavailable']
        status=dict(study=sid,symbol='FSLR',completed=len(runlog),total=sessions,blocked=blocked,fullRoster=not blocked and not total['unavailable'],elapsed=time.perf_counter()-began,
                    **total)
        save('summary.json',dict(**status,days=runlog))
        print(json.dumps(status),flush=True)
    with ExitStack() as stack:
        pools=[stack.enter_context(ProcessPoolExecutor(max_workers=1,initializer=init,
                initargs=(str(card['current_revision_id']),sid,config,inputs))) for group in groups]
        for i in indexes[:sessions]:
            start=time.perf_counter()
            origin,target=bars[i],bars[i+1]
            at=origin['availableAfter']
            def fit(rows):
                w=weighted_groups([rows[-config['policy']['fit_window']:]],config['policy']['half_life'])
                return math.fsum(weight*r[1] for r,weight in w) if w else None
            weights={key:fit(rows) for key,rows in history.items()}
            rows={};timing={}
            jobs=[pool.submit(issue,(m,target['session'])) for pool,group in zip(pools,groups) for m in group]
            for job in jobs:
                model,row,p=job.result()
                rows[model]=row
                timing[model]=p
            failed={m:r.get('reason',r['status']) for m,r in rows.items() if r['status']!='complete'}
            if failed: print('unavailable',failed,flush=True)
            receipts[at]={m:rows[m] for m in roster if m in rows}
            votes={}
            for m in config['directional']+[extra]:
                if m in failed or m in blocked:continue
                pred=answer(rows[m])
                if pred is None:continue
                w=weights.get(m+'@1')
                votes[m]=dict(component=m,vote=pred[0],fitFactor=w,contribution=pred[0]*w if w is not None else None)
            active=[v for m,v in votes.items() if m!=extra and v['contribution'] is not None]
            count=math.fsum(v['contribution'] for v in active) if active else None
            aligned=[rows[m] for m in roster if m in rows and m not in failed]
            group=dict(cutoff=at,timeframe='1Day',horizon=1,votes=list(votes.values()),
                       candles=[dict(target=target['timestamp'],votes=active,directionalCount=count)])
            candle=_supercandle_payload([],aligned,aligned,[group],members=[dict(component=m,fitFactor=weights.get(m+'@change')) for m in config['volatility']])
            # Only after issuing do we expose the next observation for settlement.
            if extra not in failed:
                measured=resolved_answer(dict(rows[extra],actual=[target]))
                if measured:grades.append((target['availableAfter'],measured['prediction']==measured['actual'],at))
            # Only the prior six Kronos paths can still have outstanding leads.
            pending={k:{'kronos-mini.ohlc':receipts[k]['kronos-mini.ohlc']}
                     for k in list(receipts)[-7:-1]}
            pending[at]=receipts[at]
            settled=causal_evidence('FSLR',bars[i-40:i+2],pending,config,require_direction=False)
            from app.python_models.trading_forecast import _timestamp
            until=_timestamp(target['availableAfter']).isoformat()
            for key,values in settled['grades'].items():
                history[key].extend(v for v in values if v[0]==until)
            risk=settled['events'][_timestamp(at).isoformat()]['risk']
            volatility=normalized_volatility_count([(v['change'],weights.get(m+'@change')) for m,v in risk.items()])
            day=dict(origin=origin['session'],target=target['session'],cutoff=at,weights=weights,votes=votes,
                     count=count,supercandle=candle,volatility=volatility,risk=risk,failures=failed,
                     actualChange=target['close']-origin['close'],timing=timing,
                     ids={m:r['forecastId'] for m,r in rows.items()},seconds={m:r['seconds'] for m,r in rows.items()},
                     wall=time.perf_counter()-start)
            runlog.append(day)
            report()
    final=causal_evidence('FSLR',bars[:indexes[sessions-1]+2],receipts,config,require_direction=False)
    assert final['grades']=={k:v for k,v in history.items() if v and k!=extra+'@1'}
    save('resolved.json',dict(**final,analogue=grades))
    report()
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--sessions',type=int,choices=range(1,64),default=63)
    parser.add_argument('--allow-partial',action='store_true',help='Time available models if coreforecast cannot load')
    args=parser.parse_args()
    run(args.sessions,args.allow_partial)
