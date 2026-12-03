# Entity: Trading
# Relationship: Runs bounded Quant variations in an isolated historical evaluator and records each outcome in its owning study.

import sys
from datetime import datetime
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.python_models.postgres import connect_postgres
from app.python_models.quant_count_studies import DATA, FORMAT, cached, digest, evidence_version


def evolutionary_run(db,cur,study_id,plan,scope,evaluator):
    import evolve_frogtrader as evo
    import psutil
    import sqlite3
    d=plan['definition']; opts=d['evolution']; ticker=d['ticker']
    process=psutil.Process(); process.cpu_affinity(process.cpu_affinity()[:opts['cores']])
    evaluator.engine.ticker_setup(ticker,write_cache=False)
    evaluator.engine.RESEARCH_CONTEXT=plan['reference']
    days=evaluator.SCOPE['scoredSessions']
    train_end=days[days.index(opts['validationStart'])-1]
    freeze=next(evaluator.iso(b['availableAfter']) for b in evaluator.engine.BARS if b['session']==train_end)
    directory=DATA/'evolution'/'project-studies'/str(study_id)
    directory.mkdir(exist_ok=True,parents=True)
    evo.save(directory/'definition.json',plan['definition'])
    if d['first']==evaluator.FIRST and opts.get('baseBots'):
        # An annual baseline is comparable here because both accounts start flat on its first session.
        seeds=[]
        for bot in dict.fromkeys([d['bot'],*opts['baseBots']]):
            arm=evaluator.engine.BASES[bot+'/long']['base']
            s=evaluator.scoped_score(arm,d['first'],train_end)
            bars={b['session']:b for b in evaluator.engine.BARS}
            fills=[f for f in arm['allFills'] if d['first']<=f['session']<=train_end]
            average,funding,principal=commitment(fills,datetime.fromisoformat(bars[d['first']]['timestamp']),
                                                  datetime.fromisoformat(freeze),include_peak=True)
            metrics=dict(pnl=s['netPnl'],drawdown=s['drawdown'],peak_commitment=principal,avg_commitment=average,
                         peak_funding=funding,net_return=s['accountReturn'],capital_return=s['returnOnGrossCommitted'],
                         exposure=s['peakExposure'],fees=s['fees'],trades=s['closedTrades'])
            seeds.append(dict(genome=dict(id=bot),status='completed',metrics=metrics))
        eligible=evo.selectable(seeds,d['objectives'],d['limits'])
        ordered=[r['genome']['id'] for r in evo.select_parents(eligible,len(seeds),include_zero_fills=True)]
        d=dict(d,trainingSeedOrder=list(dict.fromkeys([*ordered,d['bot'],*opts['baseBots']])))
        evo.save(directory/'seed-evidence.json',dict(first=d['first'],through=train_end,baselines=seeds,order=d['trainingSeedOrder']))
    cur.execute('SELECT lifecycle_events,data_provenance FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s',(study_id,))
    current=cur.fetchone()
    events=current['lifecycle_events']; history=current['data_provenance'].get('search',{}).get('generations',[])
    start=monotonic(); base_seconds=current['data_provenance'].get('search',{}).get('seconds',0.)
    def checkpoint(extra=None):
        search=dict(generations=history,seconds=base_seconds+monotonic()-start,**(extra or {}))
        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{search}',%s) WHERE lifecycle_run_id=%s RETURNING data_provenance->>'control' AS control",(Jsonb(search),study_id))
        if cur.fetchone()['control']=='stopping':
            cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(study_id,))
            return False
        return True
    def assess(g,generation,phase):
        first,last=(d['first'],train_end) if phase=='training' else (opts['validationStart'],d['last'])
        limit=None if phase=='training' else freeze
        key=digest([plan['reference'],ticker,g['id'],first,last,limit,plan['strategy']['startingCapital']])
        if any(r['id']==key for r in events): return
        with db.transaction():
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(scope)+key,))
            hit=cached(cur,scope,key)
            event=dict(id=key,genome=g,effective=evo.recipe(g['policy']).effective(),phase=phase,generation=generation)
            if hit:
                event={**hit['event'],**event,'reused':True,'sourceStudy':str(hit['lifecycle_run_id'])}
            else:
                try:
                    rec=evaluator.extended_result(g['strategy'],evo.recipe(g['policy']),first,last,
                        freeze=limit,stage='quant-evolution-'+phase,starting_capital=plan['strategy']['startingCapital'])
                    event.update(receipt(rec,evaluator.engine.BARS),sourceReceipt=rec['id'],reused=bool(rec.get('replayedFromCache')),status='completed')
                except Exception as exc:
                    event.update(status='failed',reason=f'{type(exc).__name__}: {exc}'[:500])
            cur.execute('UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s',
                        (Jsonb([event]),study_id))
        events.append(event)
    # Hold out one budget slot per possible comparison family, without looking at holdout returns.
    can_compose=any(opts.get(k) for k in ('entrySources','exitSources','entryLengths','exitLengths','allocations','stopMultiples'))
    reserve=min((2 if can_compose else 1)*2,max(1,d['budget']-opts['population']))
    training_budget=d['budget']-reserve
    for gen in range(len(history),opts['generations']):
        if history and opts['patience'] and history[-1]['stagnant']>=opts['patience']: break
        prior=[e for e in events if e['phase']=='training' and e['generation']<gen]
        n=min(opts['population'],training_budget-len(prior))
        if n<=0: break
        children=evo.next_population(d,gen,prior,n)
        if not children: break
        for child in children:
            if not checkpoint(dict(currentGeneration=gen+1,phase='training')): return False
            assess(child,gen,'training')
        trained=[e for e in events if e['phase']=='training']
        active=evo.selectable(trained,d['objectives'],d['limits'])
        front=next(evo.fronts(active),[])
        vectors=sorted(set(tuple(e['objectives']) for e in front))
        previous=history[-1] if history else {}
        fingerprint=digest(vectors)
        stagnant=previous.get('stagnant',0)+1 if previous.get('frontierFingerprint')==fingerprint else 0
        summary=dict(generation=gen+1,evaluated=len(trained),population=[c['id'] for c in children],
                     parents=[r['genome']['id'] for r in evo.select_parents(active,opts['population'],include_zero_fills=True)],
                     pareto=len(front),frontier=[r['genome']['id'] for r in front],frontierFingerprint=fingerprint,
                     frontierChanged=not history or previous.get('frontierFingerprint')!=fingerprint,
                     stagnant=stagnant,train_end=train_end,bestPnl=max((r['metrics']['pnl'] for r in active),default=None))
        history.append(summary)
        evo.save(directory/f'generation-{gen+1:03}.json',dict(**summary,solutions=[dict(id=r['id'],genome=r['genome'],
            status=r['status'],metrics=r.get('metrics'),reason=r.get('reason'),sourceReceipt=r.get('sourceReceipt')) for r in trained]))
        if not checkpoint(): return False
        if opts['patience'] and stagnant>=opts['patience']: break
    training=evo.selectable([e for e in events if e['phase']=='training'],d['objectives'],d['limits'])
    frozen=[]
    for category in evo.CLASSES:
        family=[r for r in training if r['genome']['category']==category]
        frozen.extend(evo.select_parents(family,1,include_zero_fills=True))
    if len(frozen)>reserve: frozen=evo.select_parents(frozen,reserve,include_zero_fills=True)
    evo.save(directory/'frozen-selection.json',dict(trainingThrough=train_end,validation=[opts['validationStart'],d['last']],
                                        objectives=d['objectives'],constraints=d['limits'],genomes=[e['genome'] for e in frozen]))
    for row in frozen:
        if not checkpoint(dict(phase='validation')): return False
        assess(row['genome'],len(history),'validation')
    final=[dict(id=e['id'],genome=e['genome'],metrics=e.get('metrics'),status=e['status'],
                sourceReceipt=e.get('sourceReceipt'),reason=e.get('reason')) for e in events if e['phase']=='validation']
    evo.save(directory/'validation.json',dict(ticker=ticker,trainingThrough=train_end,validation=final,
                         evidence='Internal chronological holdout on previously examined annual history.'))
    with sqlite3.connect(DATA/'annual-research.sqlite',timeout=60) as master:
        master.execute('CREATE TABLE IF NOT EXISTS quant_evolution_study (study_id TEXT PRIMARY KEY,ticker TEXT,definition TEXT,generations TEXT,validation TEXT)')
        import json
        master.execute('INSERT OR REPLACE INTO quant_evolution_study VALUES(?,?,?,?,?)',
                       (str(study_id),ticker,json.dumps(d),json.dumps(history),json.dumps(final)))
    checkpoint(dict(phase='finished',frozen=[e['genome']['id'] for e in frozen]))
    if not training: raise ValueError('No feasible training candidate; inspect the retained evaluations.')
    return True


def commitment(fills, start, end, *, include_peak=False):
    """Integrate FIFO open principal over elapsed simulator time, including overnight holds."""
    from app.python_models.quant_study_policy import principal_balances
    previous=start
    invested=peak=peak_principal=area=0.
    for f,next_principal,cash_used in principal_balances(fills):
        at=datetime.fromisoformat(f['timestamp'])
        if not previous<=at<=end: raise ValueError('Fill outside the recorded evaluation clock.')
        area+=invested*(at-previous).total_seconds()
        previous=at
        invested=next_principal
        peak=max(peak,cash_used)
        peak_principal=max(peak_principal,invested)
    area+=invested*(end-previous).total_seconds()
    result=area/(end-start).total_seconds(),peak
    return (*result,peak_principal) if include_peak else result


def receipt(record, bars):
    s=record['result']
    days={b['session']:b for b in bars}
    start=datetime.fromisoformat(days[record['first']]['timestamp'])
    end=datetime.fromisoformat(days[record['last']]['availableAfter'])
    fills=record['fills']
    average,funding,principal=commitment(fills,start,end,include_peak=True)
    capital=record['startingCapital']
    if not isclose(record['dailyEquity'][-1]['equity']-capital,s['netPnl'],abs_tol=.005):
        raise ValueError('Final equity and reported net profit disagree.')
    metrics=dict(pnl=s['netPnl'],net_return=s['netPnl']/capital,drawdown=s['drawdown'],
                 avg_commitment=average,commitment_return=s['netPnl']/average if average>0 else None,
                 peak_commitment=principal,peak_funding=funding,capital_return=s['returnOnGrossCommitted'],exposure=s['peakExposure'],
                 turnover=s['grossCommitted']/capital,positive_months=s['positiveMonths']/len(s['monthlyPnl']),
                 median_trade=s['medianTradePnl'],compute_seconds=record.get('seconds'),
                 fees=s['fees'],trades=s['closedTrades'],pyramid_fills=s['pyramidFills'],count_exits=s['countExits'])
    return dict(metrics=metrics,fills=fills,equity=record['dailyEquity'],months=s['monthlyPnl'],
                orders=record['orders'],decisions=record['decisions'],training=record['thresholdTraining'],
                clock=dict(start=start.isoformat(),end=end.isoformat(),principal='FIFO at recorded fill prices; elapsed seconds'),
                realized=s['realizedPnl'],unrealized=s['openPnl'])


def execute(study_id):
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT project_id,deck_id,card_id,data_provenance AS plan FROM ag_catalog.trading_lifecycle_runs
            WHERE lifecycle_run_id=%s AND data_provenance->>'format'=%s AND status='running'""",(study_id,FORMAT))
        row=cur.fetchone()
        if not row: return
        cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,1))',(str(study_id),))
        cur.execute('SELECT status,data_provenance,lifecycle_events FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s',(study_id,))
        state=cur.fetchone()
        if state['status']!='running' or state['data_provenance'].get('control')=='paused': return
        plan=state['data_provenance']; definition=plan['definition']; ticker=definition['ticker']
        scope=(row['project_id'],row['deck_id'],row['card_id'])
        bot_only=definition.get('periodMode')=='bot_only'
        try:
            if digest(evidence_version(ticker,bot_only=bot_only))!=plan['reference']:
                raise ValueError('Saved input or evaluator versions changed since submission.')
            sys.path.insert(0,str(DATA))
            import optimization_runs as evaluator
            if plan.get('methodology')=='evolution':
                if not evolutionary_run(db,cur,study_id,plan,scope,evaluator): return
                cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s,
                    data_provenance=data_provenance-'control' WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
                return
            with TemporaryDirectory(prefix='quant-count-') as directory:
                evaluator.STORE=Path(directory)
                initialized=False
                resolved={event['id'] for event in state['lifecycle_events']}
                failures=sum(event['status']=='failed' for event in state['lifecycle_events'])
                for c in plan['candidates']:
                    if c['id'] in resolved: continue
                    cur.execute("SELECT data_provenance->>'control' AS control FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s",(study_id,))
                    if cur.fetchone()['control']=='stopping':
                        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(study_id,))
                        return
                    with db.transaction():
                        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(scope)+c['id'],))
                        match=cached(cur,scope,c['id'])
                        if match:
                            event=match['event']|dict(reused=True,sourceStudy=str(match['lifecycle_run_id']))
                        else:
                            try:
                                if not initialized:
                                    evaluator.engine.ticker_setup(ticker,write_cache=False,bot_only=bot_only)
                                    initialized=True
                                policy=evaluator.Policy(**c['policy'])
                                cfg=evaluator.baseline_config(definition['bot'])
                                if cfg['settings']!=plan['strategy']['settings'] or cfg['engine']!=plan['strategy']['engine']:
                                    raise ValueError('Locked strategy changed.')
                                record=evaluator.extended_result(cfg,policy,definition['first'],definition['last'],
                                            stage='quant-study',starting_capital=plan['strategy']['startingCapital'],
                                            publish=False,bot_only=bot_only)
                                event=dict(id=c['id'],status='completed',reused=False,**receipt(record,evaluator.engine.BARS))
                            except Exception as error:
                                failures+=1
                                event=dict(id=c['id'],status='failed',reason=f'{type(error).__name__}: {error}'[:500])
                        cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s
                            WHERE lifecycle_run_id=%s""",(Jsonb([event]),study_id))
                if failures: raise ValueError(f'{failures} candidate evaluation(s) failed.')
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s,data_provenance=data_provenance-'control'
                WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
        except Exception as error:
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',finished_at=now(),error_code=%s
                WHERE lifecycle_run_id=%s""",(f'{type(error).__name__}: {error}'[:500],study_id))


if __name__=='__main__':
    execute(UUID(sys.argv[1]))
