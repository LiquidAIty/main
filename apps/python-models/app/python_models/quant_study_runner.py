# Entity: Trading
# Relationship: Records Quant simulations with capital and exposure-time metrics and validates frozen selections on later candles.
# Entity: AgentGraph
# Relationship: Requests idempotent Work association after a Quant study commits completed results.

import sys
from contextlib import nullcontext
from datetime import datetime
from dataclasses import replace
from math import fsum, isclose, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.python_models.postgres import connect_postgres
from app.python_models.quant_count_studies import (
    ALGORITHM_ID, DATA, FORMAT, cached, digest, evidence_version,
)
from app.python_models.quant_study_archive import archive_hash, archive_receipt
from app.python_models.quant_study_policy import compare_profit, original_policy, study_comparisons
from app.python_models.quant_pine import run_batch


def load_screen_inputs(evaluator,plan,ticker):
    bars=plan['screenBars']
    evaluator.engine.TICKER=ticker
    evaluator.engine.BARS=bars
    evaluator.engine.RAW={}
    evaluator.engine.BASES={c['strategy']['bot']+'/long':{'base':c['strategy']} for c in plan['candidates']}
    evaluator.engine.annual.replay.data[ticker]=dict(rows=bars)
    evaluator.engine.annual.baseline.enable_study_signals(bars)


def load_forecast_market(cur,study_id,plan,scope,revision):
    from app.python_models.quant_study_forecasts import forecast_dataset, retain_receipts, saved_study_market

    def progress(values):
        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{forecastProgress}',%s) WHERE lifecycle_run_id=%s RETURNING data_provenance->>'control' AS control",
                    (Jsonb(values),study_id))
        if cur.fetchone()['control']!='stopping':
            return True
        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(study_id,))
        return False

    if not plan.get('forecastReceiptIds'):
        definition=plan['definition']
        if not progress(dict(phase='loading_market',completed=0,total=plan['coverage']['newForecasts'])):
            return None
        if not plan.get('forecastMarket'):
            profile=plan['studiedProfile']
            plan['forecastMarket']=forecast_dataset(definition['ticker'],plan['forecastBars'],plan.get('forecastFirst',definition['first']),definition['last'],
                                                    plan['marketFeed'],[*profile['directional'],*profile['volatility']])
            cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{forecastMarket}',%s) WHERE lifecycle_run_id=%s",
                        (Jsonb(plan['forecastMarket']),study_id))
        receipts=retain_receipts(cur,scope,study_id,revision,plan,plan['forecastMarket'],progress)
        if receipts is None:
            return None
        plan['forecastReceiptIds']={at:{model:row['forecastId'] for model,row in forecasts.items()} for at,forecasts in receipts.items()}
        plan['forecastInputReference']=digest([plan['reference'],plan['forecastMarket'],plan['forecastReceiptIds']])
        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=data_provenance||%s WHERE lifecycle_run_id=%s",
                    (Jsonb(dict(forecastReceiptIds=plan['forecastReceiptIds'],forecastInputReference=plan['forecastInputReference'])),study_id))
    return saved_study_market(cur,scope,plan)


def portfolio_markets(cur,scope,portfolio):
    from app.python_models.quant_study_forecasts import saved_study_market

    markets={}
    for source,reference in portfolio.get('forecastReferences',{}).items():
        cur.execute("""SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs
            WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s AND status='completed'""", (source,*scope))
        row=cur.fetchone()
        if not row or row['data_provenance'].get('forecastInputReference')!=reference:
            raise ValueError('A pinned portfolio forecast study is unavailable or has changed.')
        markets[source]=saved_study_market(cur,scope,row['data_provenance'])
    return markets


def evolutionary_run(db,cur,study_id,plan,scope,evaluator):
    import evolve_frogtrader as evo
    import psutil
    import sqlite3
    d=plan['definition']; opts=d['evolution']; portfolio=plan.get('portfolio')
    if plan.get('strategyTemplates'):
        d={**d,'strategyTemplates':plan['strategyTemplates'],'strategyVersions':plan.get('strategyVersions',{})}
    ticker=plan['coverage']['markets'][0] if portfolio else d['ticker']
    if plan.get('studiedProfile'):
        d=dict(d,seedPolicy=plan['studiedProfile']['policy'])
    if plan.get('screenSurvivors'):
        d=dict(d,screenSurvivors=plan['screenSurvivors'])
    process=psutil.Process()
    available=process.cpu_affinity()
    # Distribute independent ticker studies instead of pinning every new ticker to CPU 0.
    slot=(evaluator.SCOPE['symbols'].index(ticker) if ticker in evaluator.SCOPE['symbols']
          else int(digest(ticker)[:8],16))
    offset=slot*opts['cores']
    if d.get('replayFrom'):
        offset+=len(evaluator.SCOPE['symbols'])*opts['cores']
    process.cpu_affinity([available[(offset+i)%len(available)] for i in range(opts['cores'])])
    screen='screenBars' in plan
    generated=plan.get('forecastBars') is not None
    inputs=portfolio_markets(cur,scope,portfolio) if portfolio else {}
    if generated:
        cur.execute('SELECT card_revision_id FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s',(study_id,))
        market=load_forecast_market(cur,study_id,plan,scope,cur.fetchone()['card_revision_id'])
        if market is None:
            return False
        evaluator.engine.bind_study_market(ticker,**market)
    elif portfolio and inputs:
        representative=next(row for row in portfolio['pinned'] if row['ticker']==ticker)
        if representative['sourceStudy'] in inputs:
            evaluator.engine.bind_study_market(ticker,**inputs[representative['sourceStudy']])
        else:
            evaluator.engine.ticker_setup(ticker,write_cache=False)
    elif screen:load_screen_inputs(evaluator,plan,ticker)
    else:evaluator.engine.ticker_setup(ticker,write_cache=False)
    reference=plan.get('forecastInputReference',plan['reference'])
    evaluator.engine.RESEARCH_CONTEXT=reference
    days=(market['sessions'] if generated else [bar['session'] for bar in evaluator.engine.BARS]
          if screen or portfolio else evaluator.SCOPE['scoredSessions'])
    validation_start=opts.get('validationStart')
    train_end=days[days.index(validation_start)-1] if validation_start else d['last']
    freeze=next(evaluator.iso(b['availableAfter']) for b in evaluator.engine.BARS if b['session']==train_end)
    if validation_start:
        validation_clock=next(b['timestamp'] for b in evaluator.engine.BARS if b['session']==validation_start)
        if datetime.fromisoformat(evaluator.iso(validation_clock))<=datetime.fromisoformat(freeze):
            raise ValueError('Validation must start after the final training candle became available.')
    directory=DATA/'evolution'/'project-studies'/str(study_id)
    directory.mkdir(exist_ok=True,parents=True)
    evo.save(directory/'definition.json',plan['definition'])
    if not screen and d['first']==evaluator.FIRST and opts.get('baseBots'):
        # An annual baseline is comparable here because both accounts start flat on its first session.
        seeds=[]
        for bot in dict.fromkeys([d['bot'],*opts['baseBots']]):
            if bot+'/long' not in evaluator.engine.BASES:
                cfg=evaluator.baseline_config(bot)
                record=evaluator.extended_result(cfg,evaluator.Policy(),d['first'],train_end,stage='quant-original-seed',
                    starting_capital=plan['strategy']['startingCapital'],publish=False,bot_only=True)
                seeds.append(dict(genome=dict(id=bot),status='completed',metrics=receipt(record,evaluator.engine.BARS)['metrics']))
                continue
            arm=evaluator.engine.BASES[bot+'/long']['base']
            s=evaluator.scoped_score(arm,d['first'],train_end)
            bars={b['session']:b for b in evaluator.engine.BARS}
            fills=[f for f in arm['allFills'] if d['first']<=f['session']<=train_end]
            average,funding,principal=commitment(fills,datetime.fromisoformat(bars[d['first']]['timestamp']),
                                                  datetime.fromisoformat(freeze),include_peak=True)
            high=plan['strategy']['startingCapital']
            loss=0.
            for day in arm['equitySeries']:
                if d['first']<=day['session']<=train_end:
                    high=max(high,day['equity'])
                    loss=max(loss,high-day['equity'])
            metrics=dict(pnl=s['netPnl'],drawdown=s['drawdown'],dollar_drawdown=loss,peak_commitment=principal,avg_commitment=average,
                         peak_funding=funding,net_return=s['accountReturn'],capital_return=s['returnOnGrossCommitted'],
                         exposure=s['peakExposure'],fees=s['fees'],trades=s['closedTrades'])
            seeds.append(dict(genome=dict(id=bot),status='completed',metrics=metrics))
        eligible=evo.selectable([row for row in seeds if row['metrics']['pnl']>0],d['objectives'],d['limits'])
        ordered=[r['genome']['id'] for r in evo.select_parents(eligible,len(seeds),include_zero_fills=True)]
        d=dict(d,trainingSeedOrder=ordered)
        if not ordered: raise ValueError('No positive original bot satisfies the study objectives and constraints.')
        if not validation_start:
            d=dict(d,bot=ordered[0],evolution={**opts,'baseBots':ordered[1:]})
        evo.save(directory/'seed-evidence.json',dict(first=d['first'],through=train_end,baselines=seeds,order=d['trainingSeedOrder']))
    cur.execute('SELECT lifecycle_events,data_provenance FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s',(study_id,))
    current=cur.fetchone()
    saved_search=current['data_provenance'].get('search',{})
    events=current['lifecycle_events']; history=saved_search.get('generations',[])
    start=monotonic(); base_seconds=saved_search.get('seconds',0.)
    recorded_holdout=saved_search.get('holdout')
    training_stop_reason=saved_search.get('trainingStopReason') if recorded_holdout else None
    def checkpoint(extra=None):
        search=dict(generations=history,seconds=base_seconds+monotonic()-start,
                    algorithmId='optuna.tpe' if opts.get('searchMethod')=='tpe' else ALGORITHM_ID,
                    algorithmVersion=opts.get('algorithmVersion') or 1,
                    **({'trainingStopReason':training_stop_reason} if training_stop_reason else {}),
                    **(extra or {}))
        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{search}',%s) WHERE lifecycle_run_id=%s RETURNING data_provenance->>'control' AS control",(Jsonb(search),study_id))
        if cur.fetchone()['control']=='stopping':
            cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(study_id,))
            return False
        return True
    # A fixed campaign has a scoped, deterministic admission ID and a study-wide advisory
    # lock. Its new batch is already priced. A per-pair scan of unrelated historical JSON
    # would do no useful work. Resume still checks the exact event IDs above each append.
    from app.python_models.quant_count_studies import fixed_bot_selection
    roster=[c['strategy']['bot'] for c in plan['candidates']]
    bulk=screen and fixed_bot_selection(d,roster)
    compiled={}
    def assess(g,generation,phase,maximum,*,control=False):
        first,last=(d['first'],train_end) if phase=='training' else (opts['validationStart'],d['last'])
        limit=None if phase=='training' else freeze
        capital=plan['strategy']['startingCapital']
        def key_for(genome):
            parts=[reference,ticker,genome['id'],first,last,limit,capital]
            if d.get('replayFrom'):
                parts.append(d['replayFrom'])
            return digest(parts)
        key=key_for(g)
        existing=next((event for event in events if event['id']==key),None)
        if existing: return existing
        def room(): return sum(row['phase']==phase for row in events)<maximum
        if not room(): return None
        baseline = None
        policy = None if portfolio else evo.recipe(g['policy'])
        is_count = policy is not None and not original_policy(g['policy'])
        if is_count:
            base=evaluator.Policy()
            if plan.get('screenSurvivors'):
                base=replace(base,opening_allocation=policy.opening_allocation)
            original=evo.genome(g['strategy'],base,[],composed=g['category'].startswith('composed'))
            original['genes']=g['genes']
            baseline=assess(original,generation,phase,maximum,control=True)
            if not room(): return None
        with nullcontext() if bulk else db.transaction():
            if not bulk:cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(scope)+key,))
            hit=None
            event=dict(id=key,genome=g,effective=policy.effective() if policy else {},phase=phase,generation=generation,controlBaseline=control)
            if phase=='validation':
                event['validationMode']='fresh_account'
            if plan.get('screenSurvivors'):
                event['comparisonOpeningAllocation']=policy.opening_allocation
            gate=compare_profit(baseline,None,capital=capital,limits={},baseline_only=True)
            if is_count and not gate['baselineEligible'] and not (d.get('evaluateLosingOriginals') and gate['status']=='baseline_failed'):
                event.update(status='excluded',reason=gate['reason'],reused=False)
            elif not bulk:
                hit=cached(cur,scope,key)
            if hit:
                event={**hit['event'],**event,'reused':True,'sourceStudy':str(hit['lifecycle_run_id'])}
            elif (control and not screen and not validation_start and not d.get('replayFrom') and first==evaluator.FIRST and last==days[-1] and g['strategy']['bot']+'/long' in evaluator.engine.BASES
                  and capital==evaluator.SCOPE['startingCapital'] and g['strategy']==evaluator.baseline_config(g['strategy']['bot'])):
                arm=evaluator.engine.BASES[g['strategy']['bot']+'/long']['base']
                score=evaluator.scoped_score(arm,first,last,capital)
                score.update(realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],pyramidRealized=arm.get('pyramidRealizedNet',0.),
                             pyramidOpen=arm.get('pyramidUnrealizedMark',0.),pyramidFills=arm.get('pyramidFillCount',0),countExits=0)
                rec=dict(first=first,last=last,startingCapital=capital,result=score,fills=arm['allFills'],orders=arm.get('orderEvents',[]),
                         decisions=arm['sessionDecisions'],dailyEquity=arm['equitySeries'],completedTrades=arm['completedTrades'],openTrade=arm['openTrade'],thresholdTraining={})
                event.update(receipt(rec,evaluator.engine.BARS),status='completed',reused=True,sourceReceipt=f"{ticker}/{g['strategy']['bot']}/long/base")
            elif event.get('status')!='excluded':
                try:
                    if portfolio:
                        replay=evaluator.run_portfolio(g['members'],first,last,freeze=limit,markets=inputs)
                        event.update(portfolio_receipt(replay,first,last),status='completed',reused=False)
                    else:
                        if screen:
                            if is_count or d.get('replayFrom'):
                                raise ValueError('Count and carried positions are not fixed daily Originals.')
                            rec=compiled[g['id']] if g['id'] in compiled else run_batch(
                                evaluator,[g['strategy']],first,last,capital)[0]
                        else:
                            rec=evaluator.extended_result(g['strategy'],policy,first,last,freeze=limit,
                                stage='quant-evolution-'+phase,starting_capital=capital,publish=True,replay_from=d.get('replayFrom'))
                        event.update(receipt(rec,evaluator.engine.BARS),sourceReceipt=rec['id'],reused=bool(rec.get('replayedFromCache')),status='completed')
                except Exception as exc:
                    event.update(status='failed',reason=f'{type(exc).__name__}: {exc}'[:500])
            if phase=='validation' and event['status']=='completed':
                if datetime.fromisoformat(event['clock']['start'])<=datetime.fromisoformat(freeze):
                    raise ValueError('The validation receipt starts within the training information window.')
            if not bulk:
                event['eligibility']=study_comparisons(plan,[*events,event])[key]
                cur.execute('UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s',
                            (Jsonb([event]),study_id))
        events.append(event)
        return event
    # Candle-only runs evaluate every selected original before breeding.
    first_population=(len(set([d['bot'],*opts['baseBots']])) if screen and not opts.get('parameterAlternatives') else
                      len(d.get('screenSurvivors',{})) or opts['population'])
    # A Count finalist uses a matched control on the holdout. A candle-only finalist uses one slot.
    can_compose=any(opts.get(k) for k in ('entrySources','exitSources','entryLengths','exitLengths','allocations','stopMultiples'))
    holdout_limit=2 if screen else (2 if can_compose else 1)*2
    reserve=min(holdout_limit,d['budget']-first_population) if validation_start else 0
    if portfolio:
        reserve=portfolio['selection']['validationBudget']
    training_budget=d['budget']-reserve
    for gen in range(len(history),len(history) if recorded_holdout else opts['generations']):
        if (history and opts['patience'] and gen>plan.get('continueThrough',-1)
                and history[-1]['stagnant']>=opts['patience']):
            training_stop_reason='frontier_patience'
            break
        prior=[e for e in events if e['phase']=='training' and e['generation']<gen]
        n=min((opts.get('offspring') or opts['population']) if gen else first_population,training_budget-len(prior))
        if n<=0:
            training_stop_reason='training_budget_exhausted'
            break
        children=(evo.tpe_population(d,gen,prior,n) if opts.get('searchMethod')=='tpe' else
                  evo.next_portfolio_population(dict(d,weightPercents=portfolio['selection']['weightPercents']),
                   portfolio['pinned'],gen,prior,n) if portfolio else evo.next_population(d,gen,prior,n))
        if not children:
            training_stop_reason='population_exhausted'
            break
        if screen:
            if not checkpoint(dict(currentGeneration=gen+1,phase='training')):return False
            if any(not original_policy(child['policy']) for child in children):
                raise ValueError('Fixed daily batches cannot carry a Count policy.')
            compiled.clear()
            settled={e['genome']['id'] for e in events if e['phase']=='training'}
            missing=[g for g in children if g['id'] not in settled]
            for offset in range(0,len(missing),128):
                group=missing[offset:offset+128]
                runs=run_batch(evaluator,[child['strategy'] for child in group],d['first'],train_end,plan['strategy']['startingCapital'])
                compiled.update((child['id'],run) for child,run in zip(group,runs,strict=True))
        chunk=25 if bulk else 1
        for index in range(0,len(children),chunk):
            if not checkpoint(dict(currentGeneration=gen+1,phase='training')):return False
            saved=len(events)
            for child in children[index:index+chunk]:
                assess(child,gen,'training',training_budget)
            if bulk and len(events)>saved:
                pending=events[saved:]
                reviews=study_comparisons(plan,events)
                for item in pending:item['eligibility']=reviews[item['id']]
                cur.execute('UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s',
                            (Jsonb(pending),study_id))
        trained=[e for e in events if e['phase']=='training']
        active=evo.selectable(trained,d['objectives'],d['limits'])
        front=next(evo.fronts(active),[])
        vectors=sorted(set(tuple(e['objectives']) for e in front))
        previous=history[-1] if history else {}
        fingerprint=digest(vectors)
        stagnant=previous.get('stagnant',0)+1 if previous.get('frontierFingerprint')==fingerprint else 0
        summary=dict(generation=gen+1,evaluated=len(trained),population=[c['id'] for c in children if any(e['genome']['id']==c['id'] for e in trained)],
                     parents=[r['genome']['id'] for r in evo.select_parents(active,opts['population'],include_zero_fills=True)],
                     pareto=len(front),frontier=[r['genome']['id'] for r in front],frontierFingerprint=fingerprint,
                     frontierChanged=not history or previous.get('frontierFingerprint')!=fingerprint,
                     stagnant=stagnant,train_end=train_end,bestPnl=max((r['metrics']['pnl'] for r in active),default=None))
        history.append(summary)
        evo.save(directory/f'generation-{gen+1:03}.json',dict(**summary,solutions=[dict(id=r['id'],genome=r['genome'],
            status=r['status'],metrics=r.get('metrics'),reason=r.get('reason'),sourceReceipt=r.get('sourceReceipt')) for r in trained]))
        if not checkpoint(): return False
        if opts['patience'] and stagnant>=opts['patience']:
            training_stop_reason='frontier_patience'
            break
    training_events=[event for event in events if event['phase']=='training']
    if training_stop_reason is None:
        training_stop_reason=('training_budget_exhausted' if len(training_events)>=training_budget else 'generation_limit')
    training=evo.selectable(training_events,d['objectives'],d['limits'])
    training_counts=dict(budget=training_budget,attempted=len(training_events),eligible=len(training),
                         completed=sum(event['status']=='completed' for event in training_events),
                         controls=sum(bool(event.get('controlBaseline')) for event in training_events),
                         reused=sum(bool(event.get('reused')) for event in training_events))
    if not validation_start:
        survivors=evo.select_parents(training,opts['population'],include_zero_fills=True)
        evo.save(directory/'research-selection.json',dict(through=train_end,qualification='in_sample',objectives=d['objectives'],
                 genomes=[r['genome'] for r in survivors],evaluated=len(events)))
        return checkpoint(dict(phase='finished',qualification='in_sample',survivors=[r['id'] for r in survivors],
                               stopReason=training_stop_reason,trainingCounts=training_counts))
    if recorded_holdout is not None:
        eligible_by_id={row['id']:row for row in training}
        frozen=[eligible_by_id[receipt_id] for receipt_id in recorded_holdout['trainingReceipts']]
    elif portfolio:
        ranked=evo.select_parents(training,len(training),include_zero_fills=True)
        # Give distinct constituent sets a chance to validate before another weighting of the same set.
        by_members={}
        for row in ranked:
            members=tuple(sorted(p['receiptId'] for p in row['genome']['members']))
            by_members.setdefault(members,row)
        distinct=list(by_members.values())[:reserve]
        chosen={row['id'] for row in distinct}
        frozen=(distinct+[row for row in ranked if row['id'] not in chosen])[:reserve]
    elif screen:
        frozen=evo.select_parents(training,reserve,include_zero_fills=True)
    else:
        frozen=[]
        for category in ('original_count','composed_count'):
            family=[r for r in training if r['genome']['category']==category and r['eligibility']['eligibleForValidation']]
            frozen.extend(evo.select_parents(family,1,include_zero_fills=True))
        if len(frozen)>reserve//2: frozen=evo.select_parents(frozen,reserve//2,include_zero_fills=True)
    holdout=dict(trainingThrough=train_end,evidenceCutoff=freeze,first=validation_start,last=d['last'],
                 trainingReceipts=[e['id'] for e in frozen])
    if recorded_holdout is not None and holdout!=recorded_holdout:
        raise ValueError('The saved holdout selection or cutoff changed.')
    if not checkpoint(dict(phase='validation',holdout=holdout)):return False
    evo.save(directory/'frozen-selection.json',dict(trainingThrough=train_end,evidenceCutoff=freeze,validation=[opts['validationStart'],d['last']],
                                        objectives=d['objectives'],constraints=d['limits'],genomes=[e['genome'] for e in frozen],
                                        evidenceReference=reference,models=plan['models'],execution=plan['strategy'],validationMode='fresh_account',
                                        qualification='insufficient_independent_evidence'))
    if screen:
        compiled.clear()
        validated={e['genome']['id'] for e in events if e['phase']=='validation'}
        pending=[row['genome'] for row in frozen if row['genome']['id'] not in validated]
        if pending:
            if not checkpoint(dict(phase='validation',holdout=holdout)):return False
            runs=run_batch(evaluator,[g['strategy'] for g in pending],validation_start,d['last'],plan['strategy']['startingCapital'])
            compiled.update((g['id'],run) for g,run in zip(pending,runs,strict=True))
    for row in frozen:
        if not checkpoint(dict(phase='validation',holdout=holdout)): return False
        saved=len(events)
        event=assess(row['genome'],len(history),'validation',reserve)
        if bulk and len(events)>saved:
            event['eligibility']=study_comparisons(plan,events)[event['id']]
            cur.execute('UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s',
                        (Jsonb([event]),study_id))
    final=[dict(id=e['id'],genome=e['genome'],metrics=e.get('metrics'),status=e['status'],
                sourceReceipt=e.get('sourceReceipt'),reason=e.get('reason'),eligibility=e.get('eligibility'),
                controlBaseline=bool(e.get('controlBaseline')))
           for e in events if e['phase']=='validation']
    evo.save(directory/'validation.json',dict(ticker=ticker,trainingThrough=train_end,validation=final,
                         evidence='Internal chronological holdout on previously examined annual history.'))
    with sqlite3.connect(DATA/'annual-research.sqlite',timeout=60) as master:
        master.execute('CREATE TABLE IF NOT EXISTS quant_evolution_study (study_id TEXT PRIMARY KEY,ticker TEXT,definition TEXT,generations TEXT,validation TEXT)')
        import json
        master.execute('INSERT OR REPLACE INTO quant_evolution_study VALUES(?,?,?,?,?)',
                       (str(study_id),ticker,json.dumps(d),json.dumps(history),json.dumps(final)))
    validation_counts=dict(budget=reserve,attempted=len(final),completed=sum(
        row['status']=='completed' and not row['controlBaseline'] for row in final))
    return checkpoint(dict(phase='finished',holdout=holdout,frozen=[e['genome']['id'] for e in frozen],
                           trainingCounts=training_counts,validationCounts=validation_counts,
                           stopReason='validation_complete' if validation_counts['completed'] else
                           'validation_incomplete' if frozen else 'no_validation_candidates'))


def commitment(fills, start, end, *, include_peak=False, count_add_orders=(), reduction_orders=(), opening_fills=()):
    """Integrate FIFO open principal over elapsed simulator time, including overnight holds."""
    from app.python_models.quant_study_policy import principal_balances
    previous=start
    invested=peak=peak_principal=area=0.
    for f,next_principal,cash_used in principal_balances(
            [*opening_fills,*fills] if opening_fills else fills,
            count_add_orders=count_add_orders,reduction_orders=reduction_orders):
        at=datetime.fromisoformat(f['timestamp'])
        if opening_fills and at<start:
            invested=peak_principal=next_principal
            peak=cash_used
            continue
        if not previous<=at<=end: raise ValueError('Fill outside the recorded evaluation clock.')
        area+=invested*(at-previous).total_seconds()
        previous=at
        invested=next_principal
        peak=max(peak,cash_used)
        peak_principal=max(peak_principal,invested)
    area+=invested*(end-previous).total_seconds()
    result=area/(end-start).total_seconds(),peak
    return (*result,peak_principal) if include_peak else result


def purchase_history(fills):
    """Gross principal deployed through each fill session, including adds and redeployments."""
    total=0.
    by_session={}
    for fill in fills:
        if fill['side']=='buy':
            total+=float(fill['quantity'])*float(fill['price'])
        by_session[fill['session']]=total
    return [by_session[s] for s in sorted(by_session)]


def account_history(fills,positions):
    """Sparse cumulative checkpoints for each independent, flat-start research account."""
    from app.python_models.quant_study_policy import principal_balances
    changes={}
    peak=fees=0.
    for fill,principal,_ in principal_balances(fills):
        session=fill['session']
        peak=max(peak,principal)
        fees+=fill['tradeCost']
        changes[session]=[session,peak,fees,0.,0.,0]
    for trade in positions:
        if not trade.get('closes'):continue
        row=changes[trade['closes'][-1]['session']]
        row[3]+=trade['pnl']
        row[4]+=max(0.,-trade['pnl'])
        row[5]+=1
    rows=[]
    for day in sorted(changes):
        row=changes[day]
        if rows:
            for col in (3,4,5):row[col]+=rows[-1][col]
        rows.append(row)
    return rows


def realized_sessions(positions):
    """Aggregate completed positions by their final exchange session, in chronological order."""
    grouped={}
    for trade in positions:
        closes=trade.get('closes')
        if not closes or not trade.get('open'):
            continue
        day=closes[-1].get('session')
        if not day or not isfinite(trade['pnl']):
            continue
        entry=trade['open']
        principal=entry['price']*entry['quantity']
        for add in trade.get('adds',()):
            principal+=add['price']*add['quantity']
        row=grouped.setdefault(day,dict(session=day,profit=0.,capital=0.,trades=0))
        row['profit']+=trade['pnl']
        row['capital']=max(row['capital'],principal)
        row['trades']+=1
    return [grouped[day] for day in sorted(grouped)]


def investment_metrics(metrics, fills, start, end, *, opening_fills=()):
    """Elapsed 24-hour days with any open position, at the recorded simulator resolution."""
    peak, pnl = metrics.get('peak_commitment'), metrics.get('pnl')
    result = dict(invested_days=None, avg_active_capital=None, pnl_per_1000=None)
    if peak is not None and isfinite(peak) and peak > 0 and pnl is not None and isfinite(pnl):
        result['pnl_per_1000'] = pnl / peak * 1000
    if fills is None or not start or not end or not start.tzinfo or not end.tzinfo or end <= start:
        return result
    # Process events once across all symbols and lots. Adds and partial closes
    # never start a second clock. Inherited inventory starts at the study boundary.
    balances = {}
    since = previous = None
    seconds = 0.
    for f in (*opening_fills, *fills):
        at = datetime.fromisoformat(f['timestamp'])
        if not at.tzinfo or at > end or (previous is not None and at < previous):
            return result
        previous = at
        key = (f.get('symbol'), f.get('constituentId'))
        qty = float(f['quantity'])
        if not isfinite(qty) or qty <= 0 or f['side'] not in ('buy','sell'):
            return result
        if not balances:
            since = at
        remaining = balances.get(key, 0.) + (qty if f['side']=='buy' else -qty)
        if remaining < -1e-9:
            return result
        if remaining > 1e-9:
            balances[key] = remaining
        else:
            balances.pop(key, None)
        if not balances and at >= start:
            if at == since:
                return result  # The clock cannot resolve a same-bar round trip.
            seconds += at.timestamp() - max(start, since).timestamp()
    if balances:
        seconds += end.timestamp() - max(start, since).timestamp()
    if seconds > 0 or peak == 0:
        result['invested_days'] = seconds / 86400
        area = metrics.get('invested_dollar_days')
        if seconds > 0 and area is not None and isfinite(area) and area >= 0:
            result['avg_active_capital'] = area / result['invested_days']
    return result


def receipt(record, bars):
    s=record['result']
    days={b['session']:b for b in bars}
    start=datetime.fromisoformat(days[record['first']]['timestamp'])
    end=datetime.fromisoformat(days[record['last']]['availableAfter'])
    fills=record['fills']
    reductions={row['orderId'] for row in record['decisions']
                if row.get('action') in ('REDUCE','REDUCE_SHORT') and row.get('orderId')}
    count_adds={row['orderId'] for row in record['decisions'] if row.get('addPath')=='count_target' and row.get('orderId')}
    average,funding,principal=commitment(fills,start,end,include_peak=True,
        count_add_orders=count_adds,reduction_orders=reductions,opening_fills=record.get('openingFills',()))
    capital=record['startingCapital']
    opening_equity=(record.get('startingState') or {}).get('equity',capital)
    if not isclose(record['dailyEquity'][-1]['equity']-opening_equity,s['netPnl'],rel_tol=0,abs_tol=.005):
        raise ValueError('Final equity and reported net profit disagree.')
    peak_equity = opening_equity
    dollar_drawdown = 0.
    for day in record['dailyEquity']:
        peak_equity = max(peak_equity,day['equity'])
        dollar_drawdown = max(dollar_drawdown,peak_equity-day['equity'])
    metrics=dict(pnl=s['netPnl'],net_return=s['netPnl']/opening_equity,drawdown=s['drawdown'],
                 dollar_drawdown=dollar_drawdown,
                 avg_commitment=average,commitment_return=s['netPnl']/average if average>0 else None,
                 peak_commitment=principal,peak_funding=funding,minimum_cash=capital-funding,
                 peak_efficiency=s['netPnl']/principal if principal else None,
                 capital_return=s['returnOnGrossCommitted'],exposure=s['peakExposure'],
                 turnover=s['grossCommitted']/capital,positive_months=s['positiveMonths']/len(s['monthlyPnl']),
                 mean_trade=fsum(trade['pnl'] for trade in record['completedTrades'])/s['closedTrades'] if s['closedTrades'] else None,
                 median_trade=s['medianTradePnl'],compute_seconds=record.get('seconds'),
                 fees=s['fees'],trades=s['closedTrades'],pyramid_fills=s['pyramidFills'],count_exits=s['countExits'])
    from statistics import median
    closes=[trade['pnl'] for trade in record['completedTrades']]
    gains=fsum(max(x,0) for x in closes)
    losses=fsum(max(-x,0) for x in closes)
    dollar_days=average*(end-start).total_seconds()/86400
    held_sessions=s.get('holdingSessions') or []
    metrics.update(gross_wins=gains,gross_losses=losses,worst_loss=max([0.,*(-x for x in closes)]),
                   invested_dollar_days=dollar_days,loss_adjusted_efficiency=(gains-2*losses)/dollar_days if dollar_days else None,
                   median_holding_sessions=median(held_sessions) if held_sessions else None)
    metrics.update(investment_metrics(metrics,fills,start,end,opening_fills=record.get('openingFills',())))
    metrics['realized_sessions']=realized_sessions(record['completedTrades'])
    if not record.get('openingFills') and all(f.get('session') for f in fills):
        metrics['account_history']=account_history(fills,record['completedTrades'])
        metrics['purchase_history']=purchase_history(fills)
    event=dict(metrics=metrics,holdingSessions=held_sessions,fills=fills,equity=record['dailyEquity'],months=s['monthlyPnl'],
                orders=record['orders'],decisions=record['decisions'],training=record['thresholdTraining'],
                positions=record['completedTrades'],openPosition=record['openTrade'],turnoverUsd=s['grossCommitted'],
                clock=dict(start=start.isoformat(),end=end.isoformat(),principal=(
                    'FIFO within Count-added lots for reductions; otherwise FIFO at recorded fill prices; elapsed seconds'
                    if reductions else 'FIFO at recorded fill prices; elapsed seconds')),
                realized=s['realizedPnl'],unrealized=s['openPnl'],
                pyramidProfit=s['pyramidRealized']+s['pyramidOpen'],
                largestClosedTradeProfit=max((row['pnl'] for row in record['completedTrades']), default=None))
    if 'executionPath' in record:
        event['executionPath']=record['executionPath']
    if 'startingState' in record:
        event['startingState']=record['startingState']
    held=[row for row in event['decisions'] if row.get('exitCountResearch')]
    if held:
        index={}
        for fill in fills:
            index.setdefault(fill['orderId'],[]).append(fill)
        for row in held:
            audit=row['exitCountResearch']
            actual=index.get(row.get('orderId'),[]) if row.get('exitReason')=='count_requested_early_exit' else []
            audit.update(orderId=row.get('orderId'),fillIds=[item['id'] for item in actual],fills=actual)
        observations=[row['exitCountResearch'] for row in held]
        event['exitCountSummary']=dict(held=len(observations),
            valid=sum(row['score'] is not None for row in observations),
            evaluated=sum(row['evaluated'] for row in observations),
            signals=sum(row['triggered'] and row['evaluated'] for row in observations),
            fills=sum(bool(row['fillIds']) for row in observations))
    return event


def portfolio_receipt(replay,first,last):
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    zone=ZoneInfo('America/New_York')
    values={}
    for row in replay['equity']:
        stamp=row['datetime']
        at=(datetime.fromtimestamp(stamp/1000,tz=zone) if isinstance(stamp,(float,int)) else datetime.fromisoformat(stamp))
        if at.tzinfo: at=at.astimezone(zone)
        day=at.date().isoformat()
        if first<=day<=last: values[day]=float(row['portfolio_value'])
    capital=replay['initialCapital']; metrics=dict(replay['portfolioMetrics'])
    if not values or sorted(values)[-1]!=last or not isclose(values[last]-capital,metrics['pnl'],rel_tol=0,abs_tol=.005):
        raise ValueError('The shared account close does not reconcile to its ending equity.')
    start=datetime.fromisoformat(first).replace(tzinfo=zone)
    end=datetime.fromisoformat(last).replace(tzinfo=zone)+timedelta(hours=23,minutes=59)
    fills=replay['fills']
    average,funding,peak=commitment(fills,start,end,include_peak=True)
    metrics.update(avg_commitment=average,peak_funding=funding,peak_commitment=peak,
                   compute_seconds=replay.get('computeSeconds'),minimum_cash=min(float(row['cash']) for row in replay['equity']))
    metrics.update(investment_metrics(metrics,fills,start,end))
    monthly={}
    for day,value in sorted(values.items()): monthly[day[:7]]=value
    prior=capital
    for month,value in monthly.items(): monthly[month],prior=value-prior,value
    return dict(metrics=metrics,equity=[dict(session=day,equity=value) for day,value in sorted(values.items())],
                orders=replay['orders'],fills=fills,decisions=replay['decisions'],months=monthly,
                clock=dict(start=start.isoformat(),end=end.isoformat(),principal='FIFO per constituent; elapsed seconds'),
                constituentWeights=replay['constituentWeights'],underlyingReturnCorrelation=replay['underlyingReturnCorrelation'])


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
        def mark_clock(key):
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs
                SET data_provenance=jsonb_set(data_provenance,'{timing}',
                jsonb_build_object(%s::text,clock_timestamp()) || COALESCE(data_provenance->'timing','{}'::jsonb))
                WHERE lifecycle_run_id=%s""",(key,study_id))
        mark_clock('workerStartedAt')
        scope=(row['project_id'],row['deck_id'],row['card_id'])
        bot_only=definition.get('periodMode')=='bot_only'
        from app.python_models.quant_works import completed_study
        try:
            if plan.get('methodology')=='session controls':
                from app.python_models.quant_count_studies import StudyDefinition, session_plan
                expected=session_plan(StudyDefinition.model_validate(definition))
                if expected['reference']!=plan['reference'] or digest(expected['candidates'])!=digest(plan['candidates']):
                    raise ValueError('Session study inputs changed since submission.')
                sys.path.insert(0,str(DATA.parent/'annual-research-queue'))
                from session_controls import session_results
                done={event['id'] for event in state['lifecycle_events']}
                for event in session_results(plan,done):
                    cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s RETURNING data_provenance->>'control' AS control",
                                (Jsonb([event]),study_id))
                    if cur.fetchone()['control'] in ('stopping','paused'):
                        cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','"paused"') WHERE lifecycle_run_id=%s""",(study_id,))
                        return
                cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s,
                    data_provenance=data_provenance-'control' WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
                completed_study(*scope[:2], study_id)
                return
            evidence_ticker=plan.get('screenSource',ticker)
            evidence=({symbol:evidence_version(symbol) for symbol in plan['evidence']} if plan.get('portfolio') else
                      evidence_version(evidence_ticker,exit_count=bool(plan.get('exitCountStudy')),bot_only=bot_only or 'forecastBars' in plan))
            if plan.get('portfolio'):
                version=(digest([evidence,plan['portfolio']['forecastReferences']])
                         if 'forecastReferences' in plan['portfolio'] else digest(evidence))
            elif 'forecastBars' in plan:
                initialization=[plan['forecastFirst'],plan['fitnessFirst']] if 'fitnessFirst' in plan else []
                version=digest([evidence,ticker,plan['forecastBars'],plan['studiedProfile']['recipes'],*initialization])
            else:
                version=digest([evidence,ticker,plan['screenBars']]) if 'screenBars' in plan else digest(evidence)
            if version!=plan['reference']:
                raise ValueError('Saved input or evaluator versions changed since submission.')
            if plan.get('archiveHash') and archive_hash()!=plan['archiveHash']:
                raise ValueError('The completed receipt archive changed since submission.')
            sys.path.insert(0,str(DATA))
            import optimization_runs as evaluator
            if plan.get('methodology')=='evolution':
                if not evolutionary_run(db,cur,study_id,plan,scope,evaluator): return
                cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s,
                    data_provenance=data_provenance-'control' WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
                if definition.get('countWindow'):
                    from app.python_models.quant_count_studies import continue_ticker_into_count
                    continue_ticker_into_count(cur,study_id,scope,plan)
                elif plan.get('remainingOriginals'):
                    from app.python_models.quant_count_studies import continue_originals
                    continue_originals(cur,study_id,scope,plan)
                completed_study(*scope[:2], study_id)
                return
            with TemporaryDirectory(prefix='quant-count-') as directory:
                evaluator.STORE=Path(directory)
                initialized=False
                resolved={event['id']:event for event in state['lifecycle_events']}
                failures=sum(event['status']=='failed' for event in state['lifecycle_events'])
                for c in plan['candidates']:
                    if c['id'] in resolved: continue
                    cur.execute("SELECT data_provenance->>'control' AS control FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s",(study_id,))
                    if cur.fetchone()['control']=='stopping':
                        cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(study_id,))
                        return
                    with db.transaction():
                        baseline_id=c.get('baselineId',plan.get('baselineId'))
                        blocked=None
                        blocked_review=None
                        if plan.get('exitCountStudy') and not plan['nativeGate']['eligible']:
                            blocked='The saved baseline did not reconcile to positive profit.'
                        elif baseline_id and c['id']!=baseline_id:
                            baseline=compare_profit(resolved.get(baseline_id),None,
                                capital=plan['strategy']['startingCapital'],limits={},baseline_only=True)
                            if not baseline['baselineEligible'] and not (definition.get('evaluateLosingOriginals') and baseline['status']=='baseline_failed'):
                                blocked=baseline['reason']
                                blocked_review=baseline
                        if blocked:
                            event=dict(id=c['id'],status='excluded',reason=blocked,reused=False)
                            event['eligibility']=blocked_review or study_comparisons(plan,[*resolved.values(),event])[c['id']]
                            cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s WHERE lifecycle_run_id=%s",
                                        (Jsonb([event]),study_id))
                            resolved[c['id']]=event
                            continue
                        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(scope)+c['id'],))
                        match=cached(cur,scope,c['id'])
                        if match:
                            event=match['event']|dict(reused=True,sourceStudy=str(match['lifecycle_run_id']))
                        elif c.get('archiveReceipt'):
                            saved=archive_receipt(c['archiveReceipt'])
                            if not saved:
                                raise ValueError('The pinned completed receipt is unavailable.')
                            event=saved|dict(id=c['id'],reused=True,sourceReceipt=c['archiveReceipt'])
                        else:
                            try:
                                if not initialized:
                                    if 'screenBars' in plan:
                                        load_screen_inputs(evaluator,plan,ticker)
                                        evaluator.engine.RESEARCH_CONTEXT=plan['reference']
                                    else:
                                        evaluator.engine.ticker_setup(ticker,write_cache=False,bot_only=bot_only)
                                    initialized=True
                                    mark_clock('firstReplayReadyAt')
                                policy=evaluator.Policy(**c['policy'])
                                execution=c.get('strategy',plan['strategy'])
                                cfg=(dict(bot=execution['bot'],engine=execution['engine'],settings=execution['settings'],
                                          allocation=execution.get('baseAllocationPercent')) if 'screenBars' in plan else
                                     evaluator.baseline_config(execution['bot']))
                                if cfg['settings']!=execution['settings'] or cfg['engine']!=execution['engine']:
                                    raise ValueError('Locked strategy changed.')
                                record=run_batch(evaluator,[cfg],definition['first'],definition['last'],execution['startingCapital'])[0] if 'screenBars' in plan else evaluator.extended_result(cfg,policy,definition['first'],definition['last'],
                                            stage='quant-study',starting_capital=plan['strategy']['startingCapital'],
                                            publish=False,bot_only=bot_only)
                                event=dict(id=c['id'],status='completed',reused=False,**receipt(record,evaluator.engine.BARS))
                            except Exception as error:
                                unavailable=str(error).startswith('saved_volatility_unavailable:')
                                failures+=not unavailable
                                event=dict(id=c['id'],status='unavailable' if unavailable else 'failed',
                                           reason=f'{type(error).__name__}: {error}'[:500])
                        event['eligibility']=study_comparisons(plan,[*resolved.values(),event])[c['id']]
                        cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s
                            WHERE lifecycle_run_id=%s""",(Jsonb([event]),study_id))
                        resolved[c['id']]=event
                if failures: raise ValueError(f'{failures} candidate evaluation(s) failed.')
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s,data_provenance=data_provenance-'control'
                WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
            completed_study(*scope[:2], study_id)
        except Exception as error:
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',finished_at=now(),error_code=%s
                WHERE lifecycle_run_id=%s AND status='running'""",(f'{type(error).__name__}: {error}'[:500],study_id))


if __name__=='__main__':
    execute(UUID(sys.argv[1]))
