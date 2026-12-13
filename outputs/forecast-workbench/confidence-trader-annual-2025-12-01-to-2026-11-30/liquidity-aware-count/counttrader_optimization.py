# Entity: Trading
# Relationship: Runs common CountTrader configurations through LumiBot and compares them using Quant's evolutionary and Pareto selectors.
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
import traceback
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SYMBOLS=('SPY','GLD','USO')
SPACE=dict(opening_minutes=[5,15,30],trail_distance_factor=[1.,.75,1.5,2.],
    relative_volume=[1.,.75,1.25,1.5],risk_fraction=[.02,.01,.005],assessment_minutes=[30,15,60],
    exceptional_pyramid=[True,False],require_squeeze=[True,False],exit_minutes_before_close=[5,15,30],
    pressure_mode=['full','intensity-direction','direction','off'],volatility_mode=['contraction','expansion','off'])
OBJECTIVES={'netProfit':'max','capitalDays':'min'}
ADAPTIVE_SPACE=SPACE | dict(weighting=['accuracy64','boost64'],witching_context=[True,False],
    minimum_opening_sources=[2,3,4],initial_risk_share=[.25,.125,.5],pyramid_reward_risk=[1.,1.25,1.5],
    harvest_pressure=[.10,.15,.20],four_hour_reduce_fraction=[.5,.25,.75],
    pressure_mode=['full'],exceptional_pyramid=[False],require_squeeze=[False],exit_minutes_before_close=[30])
ADAPTIVE_OBJECTIVES={'lossAdjustedUtility':'max','netPerCapitalDay':'max','capitalDays':'min'}
# Fix comparison families and budget before inspecting any out-of-period results.
SEEDS=[{}, {'opening_minutes':15},{'opening_minutes':30},{'trail_distance_factor':.75},
       {'trail_distance_factor':1.5},{'trail_distance_factor':2.},
       {'pressure_mode':'intensity-direction'},{'pressure_mode':'direction'},{'pressure_mode':'off'},
       {'volatility_mode':'expansion'},{'volatility_mode':'off'},{'exceptional_pyramid':False},
       {'relative_volume':1.25},{'risk_fraction':.01},{'assessment_minutes':15},{'exit_minutes_before_close':30},
       {'require_squeeze':False}]
_worker={}


def pin():
    import psutil
    psutil.Process().cpu_affinity([4,5,6,7])
    for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[key]='1'


def read(path):
    with (gzip.open(path,'rt',encoding='utf8') if path.suffix=='.gz' else path.open(encoding='utf8')) as f:
        return json.load(f)


def write(path,obj):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding='utf8')
    temp.replace(path)


def write_csv(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def measures(d,first,last):
    trades=[t for t in d['trades'] if first<=t['session']<=last]
    curve=[v['equity'] for v in d['equity'] if first<=v['time'][:10]<=last]
    peak=curve[0];dd=0.
    for v in curve:
        peak=max(peak,v);dd=max(dd,1-v/peak)
    pnls=[t['net'] for t in trades]
    net=sum(pnls);wins=[p for p in pnls if p>0];losses=[p for p in pnls if p<0]
    stage={}; exits={};capdays=0.;fees=0.;daily={};peak_basis=0.;exit_outcomes=[]
    for t in trades:
        exit=t['exit'];when=datetime.fromisoformat(exit['time'])
        for buy in t['buys']:
            elapsed=(when-datetime.fromisoformat(buy['time'])).total_seconds()
            capdays+=buy['price']*buy['quantity']*elapsed/86400
        peak_basis=max(peak_basis,sum(b['price']*b['quantity'] for b in t['buys']))
        fees+=t['fees'];daily[t['session']]=daily.get(t['session'],0)+t['net']
        for k,p in t['stageNet'].items():stage[k]=stage.get(k,0)+p
        reason=exit['stage'];exits[reason]=exits.get(reason,0)+1
        # Descriptive endpoint comparison assuming unchanged shares until regular close.
        ref=d['days'][t['session']]['actualClose']
        diff=t.get('direction',1)*(exit['price']-ref)*exit['quantity']*(1-d['settings']['fee_rate'])
        exit_outcomes.append(dict(day=t['session'],reason=reason,netBenefitVsClosingMark=diff))
    sessions=sum(first<=s<=last for s in d['sessions'])
    elapsed_days=(datetime.fromisoformat(last)-datetime.fromisoformat(first)).days+1
    return dict(netProfit=net,lossAdjustedUtility=sum(wins)+2*sum(losses),
        capitalDays=capdays,netPerCapitalDay=net/capdays if capdays else None,
        averageCommitted=capdays/elapsed_days,peakCommitted=peak_basis,drawdown=dd,
        grossProfits=sum(wins),grossLosses=sum(losses),fees=fees,trades=len(trades),
        winRate=len(wins)/len(trades) if trades else None,expectedProfitPerTrade=fmean(pnls) if trades else None,
        profitFactor=-sum(wins)/sum(losses) if losses else None,averageWinner=fmean(wins) if wins else None,
        averageLoser=fmean(losses) if losses else None,worstTrade=min([0.,*pnls]),worstDay=min([0.,*daily.values()]),
        meanRealizedR=fmean(t['realizedR'] for t in trades) if trades else None,
        tradesPerSession=len(trades)/sessions if sessions else None,stages=stage,exitCounts=exits,exitComparisons=exit_outcomes)


def inputs(symbol,data,period,out):
    from counttrader_replay import TZ
    from annual_winners_replay import build_intraday_momentum_inputs
    from datetime import datetime
    source=data/f'{symbol}-evidence.json.gz'
    archive=read(source)['days']
    # A common history before first scored decision supports the opening-volume and window references.
    sessions=sorted(d for d in archive if d<=period[1])
    days={d:archive[d] for d in sessions}
    market=read(ROOT/f'market/{symbol}-daily.json')['rows']
    keep={d for d in sessions if d>=period[0]}|set([d for d in sessions if d<period[0]][-45:])
    retained={d:(None,None,None,[(b,datetime.fromisoformat(b['timestamp']),datetime.fromisoformat(b['availableAfter']))
                                    for b in days[d]['bars']]) for d in keep}
    memories={days[d]['cutoff']:days[d]['memory'] for d in keep}
    measures_=build_intraday_momentum_inputs(market,retained,memories,assessment_minutes=15)
    for day,v in measures_.items():
        additional={e['completedThrough']:e['regionPressure'] for e in v.get('decisions',()) if e.get('status')=='complete'}
        for at,pressure in additional.items():
            days[day]['pressure'].setdefault(at,pressure)
    if not set([period[0],period[1]]).issubset(days):raise ValueError(f'{symbol}: exact period inputs unavailable')
    return days


def evaluate(symbol,genes,config_id,data,out,period,split):
    from counttrader_replay import observations, run
    from app.python_models.counttrader import CountTraderSettings
    cfg=CountTraderSettings(**genes)
    tag='q-'+config_id
    path=out/f'{symbol}-{tag}.json.gz'
    if not path.exists():
        if 'days' not in _worker:_worker['days']=inputs(symbol,data,period,out)
        days=_worker['days'];key=(cfg.opening_minutes,cfg.weighting,cfg.witching_context,cfg.minimum_opening_sources)
        if key not in _worker:
            adaptive = None
            if cfg.weighting != 'original':
                from counttrader_adaptive import prepare_adaptive
                calibration = key[1:]
                if calibration not in _worker:
                    _worker[calibration] = prepare_adaptive(symbol, days, cfg)
                adaptive = _worker[calibration]
            _worker[key]=observations(days,cfg,symbol=symbol,adaptive=adaptive)
        run(symbol,out,tag,cfg,prepared=(days,*_worker[key]),period=period)
    d=read(path)
    train=[s for s in d['sessions'] if s<=split];later=[s for s in d['sessions'] if s>split]
    months=sorted(set(s[:7] for s in d['sessions']))
    return dict(symbol=symbol,settings=d['settings'],receipt=path.name,seconds=d['seconds'],
        training=measures(d,train[0],train[-1]),later=measures(d,later[0],later[-1]),
        full=measures(d,*period),months={m:measures(d,*[fn(s for s in d['sessions'] if s.startswith(m)) for fn in (min,max)]) for m in months})


def combined_metrics(rows):
    net = sum(v['netProfit'] for v in rows)
    capital_days = sum(v['capitalDays'] for v in rows)
    return dict(netProfit=net,capitalDays=capital_days,
        lossAdjustedUtility=sum(v['lossAdjustedUtility'] for v in rows),
        netPerCapitalDay=net/capital_days if capital_days else 0.)


def comparison(records, objectives=OBJECTIVES):
    from app.python_models.quant_optimization import frontier
    def choose(keys,markets):
        table=[]
        for k in keys:
            training=[records[k]['markets'][s]['training'] for s in markets]
            if not any(v['trades'] for v in training):continue
            table.append(dict(id=k,**combined_metrics(training),profitableTickers=sum(v['netProfit']>0 for v in training)))
        pareto=frontier(table,objectives)
        pool=[v for v in table if v['id'] in pareto and v['netProfit']>0]
        if not pool:return dict(pareto=pareto,choice=None)
        if objectives == ADAPTIVE_OBJECTIVES:
            best = min(pool,key=lambda v:(-v['lossAdjustedUtility'],-v['netPerCapitalDay'],v['capitalDays'],v['id']))
            return dict(pareto=pareto,choice=best['id'])
        # Equal-weight distance to the ideal point, after preferring breadth of positive training results.
        profit=[v['netProfit'] for v in pool];capital=[v['capitalDays'] for v in pool]
        def rank(v):
            distance=((max(profit)-v['netProfit'])/(max(profit)-min(profit) or 1))**2+(
                (v['capitalDays']-min(capital))/(max(capital)-min(capital) or 1))**2
            return -v['profitableTickers'],distance,v['id']
        return dict(pareto=pareto,choice=min(pool,key=rank)['id'])
    if not records:return {}
    global_pick=choose(records,SYMBOLS); comparisons={}
    for s in SYMBOLS:
        local=choose(records,[s]);others=choose(records,[x for x in SYMBOLS if x!=s])
        comparisons[s]={label:dict(selection=p,heldOut=records[p['choice']]['markets'][s]['later'] if p['choice'] else None)
                        for label,p in [('common',global_pick),('tickerSpecific',local),('trainedOnOtherTwo',others)]}
    original={k:v[0] for k,v in (ADAPTIVE_SPACE if objectives==ADAPTIVE_OBJECTIVES else SPACE).items()}
    families={field:choose([k for k,r in records.items() if all(r['genes'][f]==v for f,v in original.items() if f!=field)],SYMBOLS)
              for field in ('opening_minutes','trail_distance_factor','pressure_mode','volatility_mode')}
    return dict(common=global_pick,transfer=comparisons,controlledFamilies=families,
        selectionRule=('Training Pareto with twice-weighted realized losses, profit per dollar-day and capital-days.'
                       if objectives==ADAPTIVE_OBJECTIVES else
                       'Training Pareto only; positive aggregate net, broadest positive ticker count, then nearest normalized ideal. Later observations never enter breeding or selection.'))


def native_reference(out,period):
    from app.python_models.quant_study_runner import commitment
    from datetime import time
    from zoneinfo import ZoneInfo
    zone=ZoneInfo('America/New_York')
    ext=read(ROOT/'winning-trade-fitness/original-extension-receipts.json.gz')
    bench=[]
    for s in SYMBOLS:
        saved=read(ROOT/f'{s}-baseline.json')['bots']
        rows=[(k.split('/')[0],v['base']['equitySeries'],v['base']['completedTrades'],v['base']['allFills']) for k,v in saved.items()]
        rows.extend((v['genome']['genes']['baseBot'],v['equity'],v['positions'],v['fills'])
                    for v in ext[s]['originals'] if v['genome']['genes']['baseBot'] not in
                    {'november_may_seasonal','radge_pullback_open','vcp_closing_breakout'})
        for bot,eq,trades,fills in rows:
            points=[x for x in eq if period[0]<=x['session']<=period[1]]
            before=[x for x in eq if x['session']<period[0]]
            if not points:continue
            opening=before[-1]['equity'] if before else 100000
            net=points[-1]['equity']-opening;peak=opening;dd=0.
            for x in points:peak=max(peak,x['equity']);dd=max(dd,1-x['equity']/peak)
            start=datetime.fromisoformat(period[0]).replace(tzinfo=zone)
            end=datetime.combine(datetime.fromisoformat(points[-1]['session']).date(),time(16),zone)
            incl=[f for f in fills if period[0]<=f['session']<=points[-1]['session']]
            earlier=[f for f in fills if f['session']<period[0]]
            avg,*_=commitment(incl,start,end,opening_fills=earlier)
            cap=avg*(end-start).total_seconds()/86400
            losses=[float(t['pnl']) for t in trades if t.get('closes') and period[0]<=t['closes'][-1]['session']<=points[-1]['session']]
            bench.append(dict(symbol=s,bot=bot,first=points[0]['session'],last=points[-1]['session'],sessions=len(points),
                openingEquity=opening,netProfit=net,drawdown=dd,capitalDays=cap,netPerCapitalDay=net/cap if cap else None,
                completedTradeGrossLoss=sum(min(x,0.) for x in losses),comparison='slice of previously funded annual account; includes carried positions'))
    write_csv(out/'native-reference.csv',bench)


def main():
    import psutil
    pin()
    from evolve_frogtrader import breed_population
    parser=argparse.ArgumentParser()
    parser.add_argument('data',type=Path);parser.add_argument('out',type=Path)
    parser.add_argument('first');parser.add_argument('last');parser.add_argument('split')
    parser.add_argument('--adaptive',action='store_true')
    a=parser.parse_args();data=a.data.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    period=[a.first,a.last]
    # Published chart rows use the same verified saved Count packet as their replay.
    for s in SYMBOLS:
        src=data/f'{s}-forecast.json.gz'
        if not src.exists():src=ROOT.parent/f'tmp/USO_TRIX_FinalMedianReward_20261209/inputs/{s}-shared-count-cutoffs.json.gz'
        link=out/f'{s}-forecast.json.gz'
        if not link.exists():os.link(src,link)
    space, objectives = (ADAPTIVE_SPACE, ADAPTIVE_OBJECTIVES) if a.adaptive else (SPACE, OBJECTIVES)
    seeds = SEEDS if not a.adaptive else [{}, {'weighting':'boost64'}, {'weighting':'boost64','witching_context':False}]
    base={k:v[0] for k,v in space.items()}
    def build(genes,parents):
        key=hashlib.sha256(json.dumps([period,genes],sort_keys=True).encode()).hexdigest()[:12]
        return dict(id=key,genes=genes,parents=parents)
    definition=dict(ticker='SPY+GLD+USO',objectives=objectives,limits={},
        evolution=dict(seed=443,population=10,tournament=3,crossover=.65,mutation=.25))
    status=dict(pid=os.getpid(),cores=psutil.Process().cpu_affinity(),period=period,trainingThrough=a.split,
        status='running',space=space,objectives=objectives,definition=definition,completed=0,expected=126,failed={},
        controls=[build(base|s,[]) for s in seeds],results={})
    checkpoint=out/'progress.json'
    write(checkpoint,status)
    workers={s:ProcessPoolExecutor(1,initializer=pin) for s in SYMBOLS}
    records={}; breeding=[]
    try:
        for generation,size in enumerate((18,12,12)):
            children=breed_population(definition,space,[base|s for s in seeds],generation,breeding,size,build)
            status['generation']=generation+1
            status['planned']={c['id']:c for c in children}
            write(checkpoint,status)
            results={c['id']:dict(**c,markets={}) for c in children}
            jobs={workers[s].submit(evaluate,s,c['genes'],c['id'],data,out,period,a.split):(s,c['id']) for c in children for s in SYMBOLS}
            for job in as_completed(jobs):
                symbol,k=jobs[job]
                try:
                    result=job.result()
                    results[k]['markets'][symbol]=result
                    status['completed']+=1
                    status['results'][f'{symbol}/{k}']=dict(seconds=result['seconds'],receipt=result['receipt'],net=result['full']['netProfit'])
                except Exception:
                    status['failed'][f'{symbol}/{k}']=traceback.format_exc()
                write(checkpoint,status)
            for k,r in results.items():
                if len(r['markets'])!=3:continue
                records[k]=r
                training=combined_metrics([v['training'] for v in r['markets'].values()])
                metrics={metric:training[metric] for metric in objectives}
                breeding.append(dict(status='completed',metrics=metrics,genome={i:r[i] for i in ('id','genes','parents')}))
            write(out/'comparison.json',dict(period=period,split=a.split,results=records,selection=comparison(records,objectives)))
            if not records:break
        write_csv(out/'comparison.csv',[dict(symbol=s,id=k,**r['genes'],**{x:y for x,y in v['full'].items() if not isinstance(y,(list,dict))})
            for k,r in records.items() for s,v in r['markets'].items()])
        native_reference(out,period)
        status['status']='complete' if status['completed']==status['expected'] and not status['failed'] else 'partial'
    except BaseException:
        status.update(status='failed',error=traceback.format_exc())
        raise
    finally:
        for w in workers.values():w.shutdown()
        write(checkpoint,status)
        dest=Path.home()/'Downloads'/f'{out.name}-{status["status"]}.zip'
        tmp=dest.with_suffix('.zip.partial')
        with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as bundle:
            for f in out.iterdir():
                if f.is_file() and not f.name.endswith(('.tmp','.partial')):bundle.write(f,f.name)
        tmp.replace(dest)
        print(status['status'],status['completed'],'receipts',dest,flush=True)


if __name__=='__main__':
    main()

