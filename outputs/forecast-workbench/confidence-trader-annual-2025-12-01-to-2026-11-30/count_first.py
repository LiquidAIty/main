# Entity: Trading
# Relationship: Completes the focused entry, pyramid and exit matrix using the prior annual study's saved forecasts and accounts.

import argparse
import os
for thread_setting in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[thread_setting]='1'
import time
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from statistics import median

import psutil
import annual_replay as annual
from annual_ablation import ROOT, SCOPE, load, save
from optimization_runs import scoped_score


OUTPUT=ROOT/'count-first'
ADDS={'strategy':('base','directional_exits_only'),
      'raw':('raw_adds','raw_adds_exits'),
      'raw_with_volatility':('volatility_adds','volatility_adds_exits'),
      'adaptive':('adaptive_adds','adaptive_adds_exits'),
      'adaptive_with_volatility':('adaptive_volatility_adds','adaptive_volatility_adds_exits')}


def matrix():
    cells=[]
    for add,(normal,exiting) in ADDS.items():
        for adaptive_exit,base_mode in ((False,normal),(True,exiting)):
            for entry in ('original','volatility'):
                if entry=='original':
                    mode=base_mode; source='primary' if mode!='base' else 'saved-baseline'
                elif base_mode=='base':
                    mode='normalized_volatility_entry_only';source='additive-volatility'
                else:
                    mode='vol_entry__'+base_mode;source='count-first'
                cells.append(dict(id=mode,entry=entry,pyramiding=add,adaptiveExit=adaptive_exit,
                                  originalMode=base_mode,source=source))
    return cells


def prepare(ticker, counts, risk):
    global TICKER,RISK,BASES
    TICKER=ticker;RISK=risk;BASES=annual.baseline.read(f'{ticker}-baseline.json')['bots']
    annual.prepare_ticker(ticker,SCOPE,counts,risk)


def run_bot(bot):
    path=OUTPUT/TICKER/f'{bot}.json.gz'
    result=load(path) if path.exists() else dict(ticker=TICKER,bot=bot,arms={},training=None)
    old=BASES[bot+'/long']['base']
    original_simulate=annual.replay.simulate
    def with_entry(*args,**kwargs):
        kwargs['volatility_entry_at']=lambda cutoff:RISK.get(annual.timestamp(cutoff),{}).get('normalized')
        return original_simulate(*args,**kwargs)
    # Use the same entry adjustment for the economic reference and all its trading comparisons.
    # The independent pyramid target continues to use the original unscaled base.
    annual.replay.simulate=with_entry
    try:
        for cell in matrix():
            mode=cell['id']
            if cell['source']!='count-first' or mode in result['arms']: continue
            pyramid,exits,vol,ref=annual.MODES[cell['originalMode']]
            reference='vol_entry__'+ref if ref!='base' else 'base'
            training,arms=annual.compare_bot(bot,old,set(),result['training'],{mode:(pyramid,exits,vol,reference)})
            arms[mode]['countConfiguration'].update(entry=False,volatilityEntry='normalized',entryReference='original unmultiplied base')
            result['training']=training; result['arms'].update(arms)
            save(path,result)
    finally:
        annual.replay.simulate=original_simulate
    return bot


def available(ticker):
    p=ROOT/f'{ticker}-251-session-results.json'
    risk=ROOT/f'{ticker}-volatility-count-active-ledger.json'
    return p.exists() and risk.exists()


def sources(ticker):
    data=annual.baseline.read(f'{ticker}-251-session-results.json')
    if data.get('kronosConfiguration')!='K2': raise ValueError('The focused matrix requires the unified directional reference.')
    counts={annual.timestamp(at):{key:v[key] for key in ('countProjection','directionalCount','investmentCount','participating')}
            for at,v in data['counts'].items()}
    risk={annual.timestamp(at):dict(normalized=row['volatilityCount']) for at,row in
          annual.baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
    assert len(counts)==251 and set(counts)==set(risk) and all(r['directionalCount']==r['investmentCount'] for r in counts.values())
    return counts,risk


def refresh_workbook():
    # A long-running simulation may have an earlier Policy type loaded in memory.
    # The publication process must read the current receipt schema, and can retry independently.
    result=subprocess.run([sys.executable,'-B','-u',str(ROOT/'run_optimization.py'),'--publish-only'],cwd=ROOT)
    if result.returncode:
        save(OUTPUT/'publication-error.json',dict(returncode=result.returncode,
             recordedAt=time.time(),command='run_optimization.py --publish-only'))
    return result.returncode


def snapshot():
    cells=matrix()
    rows=[]; split_scores=[]
    for ticker in SCOPE['symbols']:
        primary=annual.baseline.read(f'{ticker}-251-session-results.json') if available(ticker) else {}
        base=annual.baseline.read(f'{ticker}-baseline.json')
        extra_path=ROOT/f'{ticker}-251-session-additive-volatility-results.json'
        extra=load(extra_path) if extra_path.exists() else {}
        for bot in SCOPE['botRoster']:
            key=bot+'/long'
            path=OUTPUT/ticker/f'{bot}.json.gz'
            focused=load(path) if path.exists() else {}
            for cell in cells:
                mode=cell['id']; kind=cell['source']
                src={'primary':primary,'saved-baseline':base,'additive-volatility':extra}.get(kind)
                arm=(focused.get('arms',{}).get(mode) if src is None else src.get('bots',{}).get(key,{}).get(mode))
                if arm is None: continue
                source=(str(path.relative_to(ROOT)) if src is None else f'{ticker}-baseline.json' if kind=='saved-baseline'
                        else f'{ticker}-251-session-additive-volatility-results.json' if kind=='additive-volatility' else f'{ticker}-251-session-results.json')
                performance=annual.summary(bot,mode,arm)
                rows.append(dict(ticker=ticker,bot=bot,mode=mode,source=source,**{k:v for k,v in performance.items() if k not in ('bot','mode')}))
                for train_end,test_start,test_end in [('2026-05-29','2026-06-01','2026-08-31'),('2026-08-31','2026-09-01','2026-11-30')]:
                    split_scores.append(dict(ticker=ticker,bot=bot,mode=mode,through=train_end,kind='training',result=scoped_score(arm,SCOPE['scoredSessions'][0],train_end)))
                    split_scores.append(dict(ticker=ticker,bot=bot,mode=mode,through=train_end,kind='subsequent',result=scoped_score(arm,test_start,test_end)))
    save(OUTPUT/'results.json',dict(rows=rows,expected=2400,completed=len(rows),accounting='Independent $100,000 accounts',cells=cells))
    save(OUTPUT/'period-metrics.json.gz',split_scores)
    if len(rows)==2400:
        shortlist(split_scores)
    return len(rows)


def shortlist(records):
    reports=[]
    for through in sorted({r['through'] for r in records}):
        train=[r for r in records if r['through']==through and r['kind']=='training']
        base={(r['ticker'],r['bot']):r['result'] for r in train if r['mode']=='base'}
        ranked=[]
        for cell in matrix():
            block=[r for r in train if r['mode']==cell['id']]
            if len(block)!=len(base) or len(base)!=120: raise ValueError('Shortlist requires matched complete training coverage.')
            delta=[r['result']['accountReturn']-base[r['ticker'],r['bot']]['accountReturn'] for r in block]
            capital=[r['result']['returnOnGrossCommitted']-base[r['ticker'],r['bot']]['returnOnGrossCommitted'] for r in block
                     if r['result']['returnOnGrossCommitted'] is not None and base[r['ticker'],r['bot']]['returnOnGrossCommitted'] is not None]
            drawdown=[r['result']['drawdown']-base[r['ticker'],r['bot']]['drawdown'] for r in block]
            ranked.append(dict(**cell,medianReturnDifference=median(delta),improved=sum(d>0 for d in delta),tied=sum(d==0 for d in delta),
                               medianCapitalEfficiencyDifference=median(capital) if capital else None,
                               medianDrawdownDifference=median(drawdown),pairs=len(block),capitalPairs=len(capital)))
        chosen=['base']
        for family in ('raw','adaptive'):
            candidates=[r for r in ranked if r['pyramiding'].startswith(family)]
            best=max(candidates,key=lambda r:(r['medianReturnDifference'],r['improved'],
                     r['medianCapitalEfficiencyDifference'] if r['medianCapitalEfficiencyDifference'] is not None else -1e30,
                     -r['medianDrawdownDifference'],r['id']))
            chosen.append(best['id'])
        save(OUTPUT/f'frozen-{through}.json',dict(trainingThrough=through,settings=chosen,training=ranked))
        validation=[r for r in records if r['through']==through and r['kind']=='subsequent' and r['mode'] in chosen]
        reports.append(dict(trainingThrough=through,selected=chosen,training=ranked,subsequentShadowResults=validation))
    save(OUTPUT/'shortlist-review.json',dict(folds=reports,
        meaning='The common raw and adaptive finalists are chosen only on earlier sessions, then inspected across every bot. These continuing shadow accounts can include positions opened before selection. A fresh pinned executable paper candidate requires separate flat-start validation.'))


def run(workers):
    import msvcrt
    process=psutil.Process()
    cpus=process.cpu_affinity()
    replay_done=load(ROOT/'replay-progress.json').get('stage')=='complete'
    reserved=4 if replay_done else 6
    workers=min(workers,max(1,(len(cpus)//2)-reserved),2)
    process.cpu_affinity(cpus[-workers:])
    if os.name=='nt': process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    OUTPUT.mkdir(exist_ok=True)
    with (OUTPUT/'study.lock').open('a+b') as lock:
        lock.seek(0); msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        save(OUTPUT/'matrix.json',dict(cells=matrix(),openingRule='B or B * (1 + normalized Volatility Count). V below zero reduces size, V above zero increases size.',
             sizing='B * max(0,C) with optional normalized volatility multiplier. B is fixed at its original unmultiplied value.',
             exits='Original rules and stops throughout; the optional economic exit uses the same unified Directional Count.',
             reusablePerBot=11,newPerBot=9,totalRows=2400,markets=SCOPE['symbols'],botRoster=SCOPE['botRoster'],ablation='suspended'))
        completed=0
        required={c['id'] for c in matrix() if c['source']=='count-first'}
        try:
            for ticker in SCOPE['symbols']:
                remaining=[]
                for bot in SCOPE['botRoster']:
                    path=OUTPUT/ticker/f'{bot}.json.gz'
                    receipt=load(path) if path.exists() else {}
                    if receipt and receipt['ticker']==ticker and receipt['bot']==bot and required==set(receipt['arms']):
                        completed+=len(required)
                    else:
                        remaining.append(bot)
                if not remaining:
                    continue
                if not available(ticker):
                    save(OUTPUT/'progress.json',dict(stage='waiting_for_saved_Count',ticker=ticker,pid=os.getpid(),newCompleted=completed))
                    while not available(ticker):
                        time.sleep(60)
                        if not (ROOT/'replay-progress.json').exists(): raise RuntimeError('Annual evidence producer progress unavailable.')
                counts,risk=sources(ticker)
                save(OUTPUT/'progress.json',dict(stage='entry_comparisons',ticker=ticker,pid=os.getpid(),
                    newCompleted=completed,newExpected=1080,workers=workers))
                with ProcessPoolExecutor(max_workers=workers,initializer=prepare,initargs=(ticker,counts,risk)) as pool:
                    pending={pool.submit(run_bot,bot):bot for bot in remaining}
                    for future in as_completed(pending):
                        bot=future.result(); completed+=9
                        save(OUTPUT/'progress.json',dict(stage='entry_comparisons',ticker=ticker,bot=bot,pid=os.getpid(),
                            newCompleted=completed,newExpected=1080,workers=workers))
                snapshot()
                refresh_workbook()
            # The normalized entry-only reference already belongs to the originally launched study.
            # Its producer is the sole writer for that arm.
            n=snapshot()
            while n<2400:
                save(OUTPUT/'progress.json',dict(stage='awaiting_existing_reference_arms',pid=os.getpid(),completed=n,expected=2400))
                time.sleep(60)
                ranking=ROOT/'additive-volatility-rankings.json'
                if ranking.exists() and set(load(ranking).get('markets',{}))==set(SCOPE['symbols']): n=snapshot()
            publication=refresh_workbook()
            save(OUTPUT/'progress.json',dict(stage='complete',pid=os.getpid(),completed=n,expected=2400,newCompleted=completed,
                publicationExitCode=publication))
        except BaseException as exc:
            save(OUTPUT/'progress.json',dict(stage='failed',pid=os.getpid(),newCompleted=completed,error=repr(exc)))
            raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--workers',type=int,default=2); parser.add_argument('--snapshot',action='store_true')
    args=parser.parse_args()
    if args.snapshot: print(snapshot())
    elif (OUTPUT.parent/'optimization'/'exhaustive-stop.json').exists():
        raise SystemExit('The exhaustive entry comparison was checkpointed and stopped.')
    else: run(max(1,min(args.workers,4)))
