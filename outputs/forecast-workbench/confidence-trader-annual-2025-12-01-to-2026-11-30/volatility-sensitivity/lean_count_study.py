# Entity: Trading
# Relationship: Runs bounded Lean 15 experiments and packages their evidence with the matched annual profiles.

import argparse
import json
import sqlite3
from collections import defaultdict
from math import fsum, isclose, log
from statistics import quantiles

import top_pyramid_cases as lab
from app.python_models.quant_study_policy import (
    COUNT_PROFILE_NAMES, ENTRY_VOLATILITY_MODELS, EXECUTED_OPENING, EXIT_QUANTILE_MODELS,
    LEAN_DIRECTIONAL_MODELS, PLANNED_OPENING, compare_profit, count_profile_rosters, signed_count,
)
from app.python_models.quant_study_runner import receipt
from optimization_runs import Policy, baseline_config, engine, extended_result
from policy_experiments import stable_id
from annual_ablation import load, save

OUTPUT = lab.FOLLOWUP/'lean-profile-study'
CASES = (
    ('USO','trix_signal',('raw','doubler','quantile-volatility-exit')),
    ('SPY','rate_of_change',('raw','doubler')),
)


def policy(mode):
    return Policy(authorization='raw',kronos='K3',opening_basis=EXECUTED_OPENING,
        omit=tuple(m for m in engine.SCOPE['models'] if m not in LEAN_DIRECTIONAL_MODELS),
        target='agreement_double' if mode=='doubler' else 'direction',
        exit='quantile_expansion' if mode=='quantile-volatility-exit' else 'original')


def prepare():
    plan=[dict(ticker=t,bot=b,arms=[dict(mode=mode,policy=policy(mode).effective(
              engine.SCOPE['models'],engine.SCOPE['volatilityModels'])) for mode in modes]) for t,b,modes in CASES]
    assert sum(len(case['arms']) for case in plan)==5
    save(OUTPUT/'plan.json',dict(cases=plan,sessions=lab.SESSIONS,forecastJobs=0,simulations=5,
        reason='Executed-opening sizing needs fresh controls. Compare the GARCH-agreement doubler on two cases, and the three-quantile plus GARCH-expansion exit against the undoubled TRIX control.',
        measuredExpectation='Prior comparable offline replay work averaged six seconds per account. Startup and loading vary. All five accounts use saved candles, forecasts and fitness.'))


def run():
    prepare()
    for ticker,bot,modes in CASES:
        engine.ticker_setup(ticker,write_cache=False)
        config=baseline_config(bot)
        capital=engine.SCOPE['startingCapital']
        native=engine.BASES[bot+'/long']['base']
        native_pnl=native['endingEquity']-native['startingEquity']
        control=None
        for mode in modes:
            path=OUTPUT/f'{ticker}-{bot}-{mode}.json.gz'
            if path.is_file():
                saved=load(path)
                if mode=='raw':
                    control=saved.get('receipt')
                continue
            if native_pnl<=0 or (mode!='raw' and not compare_profit(
                    control,None,capital=capital,limits={},baseline_only=True)['baselineEligible']):
                save(path,dict(ticker=ticker,bot=bot,mode=mode,nativePnl=native_pnl,status='excluded',
                               reason='The matched native or raw control is not profitable.'))
                continue
            settings=policy(mode)
            record=extended_result(config,settings,lab.SESSIONS[0],lab.SESSIONS[-1],
                                   stage='lean-profile-research',starting_capital=capital,publish=False)
            assert record['brokerOrdersSubmitted'] is False
            event=dict(id=record['id'],status='completed',**receipt(record,engine.BARS))
            if mode=='raw':
                control=event
            comparison=compare_profit(control,event,capital=capital,limits={'minimum_cash':(0,None)},
                                      baseline_only=mode=='raw')
            result=dict(ticker=ticker,bot=bot,mode=mode,nativePnl=native_pnl,policy=settings.effective(
                engine.SCOPE['models'],engine.SCOPE['volatilityModels']),qualification=comparison,receipt=event)
            save(path,result)
            print(ticker,bot,mode,event['metrics'],flush=True)
    results=[]
    for ticker,bot,modes in CASES:
        for mode in modes:
            row=load(OUTPUT/f'{ticker}-{bot}-{mode}.json.gz')
            event=row.pop('receipt',None)
            if event:
                row.update(result=event['id'],status=event['status'],metrics=event['metrics'],
                           openingExample=next((v for v in event['decisions'] if v.get('openingBase')),None))
            results.append(row)
    save(OUTPUT/'results.json',results)


def closing_tail_scores(evidence):
    samples=defaultdict(list)
    sessions=set(lab.SESSIONS)
    for ticker,rows in evidence.items():
        bars=lab.annual.replay.data[ticker]['rows']
        for i in range(20,len(bars)-1):
            if bars[i+1]['session'] not in sessions:
                continue
            bar=bars[i]
            at=lab.annual.timestamp(bar['availableAfter']).isoformat()
            observed=log(bars[i+1]['close']/bar['close'])
            trailing=[log(bars[j]['close']/bars[j-1]['close']) for j in range(i-19,i+1)]
            marks=quantiles(trailing,n=10,method='inclusive')
            for model,endpoints in rows.get(at,{}).get('quantiles',{}).items():
                for alpha,price,baseline in zip((.1,.9),endpoints,(marks[0],marks[-1]),strict=True):
                    error=observed-log(price/bar['close'])
                    reference=observed-baseline
                    samples[(model,alpha)].append((
                        error<0 if alpha==.1 else error>0,
                        max(alpha*error,(alpha-1)*error),
                        max(alpha*reference,(alpha-1)*reference),
                    ))
    return [
        dict(model=model,quantile=alpha,samples=len(rows),outside=sum(row[0] for row in rows),
             pinball=fsum(row[1] for row in rows)/len(rows),trailing20Pinball=fsum(row[2] for row in rows)/len(rows))
        for (model,alpha),rows in sorted(samples.items())
    ]


def report():
    import bot_relative_exit_study as archived

    scope=engine.SCOPE
    roster=count_profile_rosters(scope['models'])
    history=load(archived.OUT/'results.json')
    lean=load(archived.OUT/'without-quantile-regression-tcn.json')
    replay=load(OUTPUT/'results.json')
    assert set(lean['roles']['pyramiding'])==set(roster['lean-15'])
    assert set(roster['profit-17'])==set(roster['full-25'])-set(archived.OMIT)
    assert all(archived.original(row['case']['ticker'],row['case']['bot'])['id']==row['control']
               for row in history['cases'])
    archived_runs={
        'lean-15': [(r['ticker'],r['bot'],r['newPnl'],r['drawdown']) for r in lean['cases']],
        **{key:[(r['case']['ticker'],r['case']['bot'],r['rows'][mode]['net'],r['rows'][mode]['drawdown'])
                for r in history['cases']] for key,mode in [('profit-17','trimmed_raw'),('full-25','control')]},
    }
    totals={key:fsum(row[2] for row in rows) for key,rows in archived_runs.items()}
    assert isclose(totals['lean-15'],lean['totals']['after'],abs_tol=.005)
    assert isclose(totals['profit-17'],lean['totals']['before'],abs_tol=.005)
    assert isclose(totals['full-25'],history['totals']['control']['pnl'],abs_tol=.005)
    audit=load(lab.STUDY/'volatility-sensitivity'/'model-audit.json')
    timing={r['model']:r for r in audit['rows'] if r['ticker']=='Pooled' and r['lead']==1}
    models={}
    for model in dict.fromkeys((*roster['full-25'],*ENTRY_VOLATILITY_MODELS,*EXIT_QUANTILE_MODELS)):
        ledger=lab.STUDY/'forecasts'/f'USO-{model}.jsonl'
        with ledger.open(encoding='utf-8') as records:
            forecast=next(r for r in map(json.loads,records) if r['status']=='complete')
        models[model]=dict(recipe=forecast['modelRecipe'],annualLeadOne=timing.get(model),
                           ledgers=[f'forecasts/{ticker}-{model}.jsonl' for ticker in scope['symbols']])

    profiles={}
    for key,directional in roster.items():
        identifier=dict(entry=ENTRY_VOLATILITY_MODELS,pyramiding=directional,exitResearch=EXIT_QUANTILE_MODELS)
        effective=Policy(authorization='raw',kronos='K3',
                         omit=tuple(m for m in scope['models'] if m not in directional)).effective()
        definition=dict(rosters=identifier,policy=effective,openingBasis=PLANNED_OPENING,
                        forecastRecipes={m:models[m]['recipe'] for m in set().union(*identifier.values())})
        profiles[key]=dict(name=COUNT_PROFILE_NAMES[key],id=stable_id(definition),
                           distinctModels=len(definition['forecastRecipes']),rosters=identifier,
                           openingBasis=PLANNED_OPENING,policy=effective,netPnl=totals[key],
                           cases=[dict(ticker=ticker,bot=bot,pnl=pnl,drawdown=drawdown)
                                  for ticker,bot,pnl,drawdown in archived_runs[key]])
    assert profiles['lean-15']['distinctModels']==18

    example=replay[0]['openingExample']
    ticker=replay[0]['ticker']
    cutoff=example['cutoff']
    db=lab.STUDY/'annual-research.sqlite'
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as source:
        source.row_factory=sqlite3.Row
        votes=[dict(row) for row in source.execute(
            'SELECT model,lead,vote,fit,value FROM contribution WHERE ticker=? AND cutoff=? ORDER BY model,lead',
            (ticker,cutoff)) if row['model'] in roster['lean-15']]
    direction=signed_count([(v['vote'],v['fit']) for v in votes if v['lead']==1])
    assert isclose(direction['raw'],example['countSizing']['directionalCount'],abs_tol=1e-9)
    volatility=load(lab.STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows'][cutoff]['models']
    pair={model:volatility[model] for model in ENTRY_VOLATILITY_MODELS}
    entry=signed_count([(r['forecastVote'],r['fit']['fitFactor']) for r in pair.values()])
    status=dict(entry='original',pyramiding='raw_weighted_count',exit='original',
                quantileRole='Research evidence using next-close q10/q90. No fitted action weight.',
                volatilityRole='Both valid contraction votes authorize the experimental 2x target.')
    references=dict(modelAudit=lab.STUDY/'volatility-sensitivity'/'model-audit.json',
                    quantileAudit=archived.OUT/'signal-audit.json',archivedReplays=archived.OUT/'results.json',
                    leanComparison=archived.OUT/'without-quantile-regression-tcn.json',currentReplays=OUTPUT/'results.json',
                    closedTradeVoteAudit=OUTPUT/'winner-loser-vote-audit.json')
    assert all(path.is_file() for path in references.values())
    save(OUTPUT/'research-profiles.json',dict(
        period=[lab.SESSIONS[0],lab.SESSIONS[-1]],portfolio=False,capitalPerAccount=scope['startingCapital'],
        references={key:path.relative_to(lab.STUDY).as_posix() for key,path in references.items()},
        profiles=profiles,models=models,fitSettings=scope['fitSettings'],actionStatus=status,
        allDateQuantileCalibration=dict(target='next close log return',benchmark='trailing 20 closed daily returns',
            rows=closing_tail_scores(load(archived.OUT/'evidence.json.gz')['markets'])),
        archiveNetDeltas=dict(leanMinusProfit=totals['lean-15']-totals['profit-17'],
                              leanMinusFull=totals['lean-15']-totals['full-25'],
                              entryDoubler=history['totals']['combined_native']['pnl']-totals['profit-17'],
                              oldQuantileExit=history['totals']['combined_exit']['pnl']-history['totals']['combined_native']['pnl']),
        verifiedExecutedOpening=[dict(ticker=row['ticker'],bot=row['bot'],mode=row['mode'],result=row['result'],
                                      metrics=row['metrics']) for row in replay],
        example=dict(ticker=ticker,cutoff=cutoff,volatility=dict(count=entry,models=pair),
                     directional=dict(count=direction,models=votes,sizingCount=example['countSizing']['investmentCount']),
                     openingBase=example['baseInvestment'],target=example['targetInvestment']),
        newForecastJobs=0,brokerOrders=0,quantPublished=False))
    print('Saved',OUTPUT/'research-profiles.json',totals)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','report'))
    args=parser.parse_args()
    {'prepare':prepare,'run':run,'report':report}[args.action]()

