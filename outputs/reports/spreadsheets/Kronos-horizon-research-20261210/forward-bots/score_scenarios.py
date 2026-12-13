# Entity: Trading
# Relationship: Scores saved native-on-forecast simulations against actual closed trades and matched-horizon marks without feeding outcomes back into simulated decisions.
import csv,json,math,statistics,gzip,datetime as dt,os
from collections import defaultdict,Counter
from pathlib import Path
import psutil
psutil.Process().cpu_affinity([i for i in psutil.Process().cpu_affinity() if i in (4,5,6,7)][:1])
HERE=Path(__file__).resolve().parent
REPO=next(p for p in HERE.parents if (p/'apps/python-models').is_dir())
YEAR=next((REPO/'outputs/forecast-workbench').glob('confidence-trader-annual-*/'))
DATE=lambda r:r['session']
def csvread(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def save(p,rows):
    if not rows:return
    cols=list(dict.fromkeys(k for r in rows for k in r))
    tmp=p.with_suffix('.csv.part')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(rows)
    tmp.replace(p)
def summarize(rs):
    covered=[v for v in rs if v['gate'] in ('accepted','rejected') and v['realized']!='']
    vals=[float(r['realized']) for r in covered]
    accepted=[r for r in covered if r['gate']=='accepted'];rejected=[r for r in covered if r['gate']=='rejected']
    sums=lambda rows,func:sum(func(float(r['realized'])) for r in rows)
    losses=sums(covered,lambda x:max(-x,0));gains=sums(covered,lambda x:max(x,0))
    sacrificed=sums(rejected,lambda x:max(x,0));avoided=sums(rejected,lambda x:max(-x,0))
    horizon=[r for r in covered if r.get('actualHorizonPct') is not None]
    mae=statistics.mean(abs(float(r['predictedReturn'])*100-r['actualHorizonPct']) for r in horizon) if horizon else None
    return dict(closedCovered=len(covered),actualWins=sum(v>0 for v in vals),actualLosses=sum(v<0 for v in vals),
     accepted=len(accepted),rejected=len(rejected),rejectedWins=sum(float(r['realized'])>0 for r in rejected),rejectedLosses=sum(float(r['realized'])<0 for r in rejected),
     grossLossAvailable=losses,grossLossAvoided=avoided,grossProfitAvailable=gains,realizedProfitForgone=sacrificed,netChange=avoided-sacrificed,
     retainedGrossProfitPct=100*(gains-sacrificed)/gains if gains else None,lossEliminatedPct=100*avoided/losses if losses else None,
     nativeForecastExit=sum(r.get('nativeScenarioStatus')=='closed_by_native_rule' for r in covered),
     openMarkedAtHorizon=sum(r.get('nativeScenarioStatus')=='open_marked_at_horizon' for r in covered),
     trueProfitSignMatches=sum((float(r['predictedReturn'])>0)==(r['actualHorizonPct']>0) for r in horizon),
     horizonOutcomePairs=len(horizon),horizonReturnMeanAbsoluteErrorPct=mae)
def main():
    phase=json.loads((HERE/'forward-native-progress.json').read_bytes())
    rows=csvread(HERE/'forward-native-events.csv')
    markets={s:json.loads((YEAR/'market'/f'{s}-daily.json').read_bytes())['rows'] for s in ('SPY','GLD','USO')}
    idx={s:{r['session']:i for i,r in enumerate(b)} for s,b in markets.items()}
    modes=sorted({(r['mode'],r['method']) for r in rows})
    for r in rows:
        s=r['symbol'];bars=markets[s];h=int(r['horizon']);r['horizon']=h
        i=idx[s][r['entry']]+h-1
        if r['gate'] not in ('accepted','rejected'):continue
        basis=float(r['nativeEntryPrice'])*float(r['nativeShares']);r['actualLifetimePct']=float(r['realized'])/basis*100 if r['realized'] else None
        if i>=len(bars):r['actualHorizonPct']=None;continue
        day=bars[i]['session']
        if r['realized'] and r['nativeLastExit']<=day:
            amt=float(r['realized']);status='historical_native_exit'
        else:
            qty=float(r['nativeShares']);p0=float(r['nativeEntryPrice']);p1=bars[i]['close']
            amt=qty*(p1-p0)-.0005*qty*(p1+p0);status='historical_mark_net_of_modelled_sell_fee'
        r.update(actualHorizonPct=100*amt/basis,actualHorizonStatus=status)
    covered={(r['id'],r['mode'],r['method'],r['horizon']) for r in rows if r['gate'] in ('accepted','rejected')}
    ids={r['id'] for r in rows if r['realized']}
    common={k for k in ids if all((k,mode,method,h) in covered for mode,method in modes for h in (1,3,5,7))}
    summary=[]
    for h in (1,3,5,7):
        commonh={k for k in ids if all((k,mode,method,h) in covered for mode,method in modes)}
        for mode,method in modes:
            for name,sel in [('all_covered',ids),('matched_methods_at_h',commonh),('matched_all_horizons_methods',common)]:
                for sym in ('SPY','GLD','USO','Pooled'):
                    group=[r for r in rows if (r['mode'],r['method'],r['horizon'])==(mode,method,h) and r['id'] in sel and (sym=='Pooled' or r['symbol']==sym)]
                    summary.append(dict(scope=name,symbol=sym,horizon=h,mode=mode,method=method,**summarize(group)))
    save(HERE/'matched-outcomes.csv',rows);save(HERE/'matched-scopes.csv',summary)
    note=dict(generatedAt=dt.datetime.now(dt.timezone.utc).isoformat(),progress=phase,commonClosed=len(common),methods=modes,preselection='Six bot/ticker pairs were selected on realized P&L after fees per calendar capital-day using full-year outcomes; all of their dated annual native entries were then tested. Retrospective and selected.',inputBoundary='Simulation market=observed full history only through native pre-entry cutoff, followed exclusively by saved forecast OHLCV; future target timestamps derive from the exchange calendar. Inputs missing an integral candle are abstentions. Realized future bars used only by this separate scoring step.',model='Actual LumiBot with original registered strategies and settings, simulated independently 100% native. Start from native flat-account equity on the completed origin. Simulated entry and exit quantities/prices are generated by LumiBot on the predicted market. Re-entries are ignored following closure of the first trade.',gate='At H=1,3,5,7 admit a native opportunity if simulated native trade net P&L through H > 0. If bot is still holding, mark at predicted close net of a hypothetical sell fee; this is distinct from a bot-triggered exit. Rejected losses avoided / rejected gains forgone are actual full-trade after-fee cash flows; neither metric models reinvestment, sidelined capital or discretionary risk limits.',risk='Annual trade fees 5bp per side, modeled slippage zero. Daily simulator timestamps are session labels. Metrics conditional on genuine OHLCV availability; no filling from observed outcomes or projected close-only paths. Correlated overlapping strategies and periods do not represent independent out-of-sample observations.',measurement='Actual horizon comparator uses original native exit when closed by H, otherwise historical H-close mark less modeled liquidation costs. Lifetime marked and realized comparisons are distinct.',horizons=[1,3,5,7],unresolvedExplicit=True)
    (HERE/'scenario-methodology.json').write_text(json.dumps(note,indent=2)+'\n')
    for r in summary:
        if r['scope']=='matched_all_horizons_methods' and r['symbol']=='Pooled' and r['horizon'] in (3,7):
            print(r['mode'],r['method'],r['horizon'],r['closedCovered'],r['accepted'],r['grossLossAvoided'],r['realizedProfitForgone'],r['nativeForecastExit'])
if __name__=='__main__':main()

