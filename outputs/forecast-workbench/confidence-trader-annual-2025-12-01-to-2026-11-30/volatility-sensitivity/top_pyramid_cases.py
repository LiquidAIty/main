# Entity: Trading
# Relationship: Compares saved raw-pyramiding variants across the annual archive's largest profitable positions.

import argparse
import json
import math
import sys
from pathlib import Path

STUDY=Path(__file__).resolve().parent.parent
FOLLOWUP=Path(__file__).resolve().parent/'raw-pyramid-followup'
OUT=FOLLOWUP/'top-cases'
sys.path.insert(0,str(STUDY))

import annual_ablation as ablation
import annual_replay as annual


SIZE_MODES={'raw_adds':annual.MODES['raw_adds'],
            'volatility_adds':annual.MODES['volatility_adds'],
            'additive_raw':annual.ADDITIVE_MODES['additive_raw']}
RISK_MODES={**{name:definition for name,definition in SIZE_MODES.items() if name!='raw_adds'},
            'normalized_volatility_entry_only':annual.ADDITIVE_MODES['normalized_volatility_entry_only']}
EXIT_MODE={'raw_adds_exits':annual.MODES['raw_adds_exits']}
PRECOMPUTED_USO='awesome_zero'
SESSIONS=ablation.SCOPE['scoredSessions']


def data(ticker, suffix='results'):
    return ablation.load(STUDY/f'{ticker}-{len(SESSIONS)}-session-{suffix}.json')


def net(arm):
    return arm['endingEquity']-arm['startingEquity']


def plans():
    path=OUT/'plan.json'
    if path.exists():
        return ablation.load(path)
    candidates=[]
    for ticker in ablation.SCOPE['symbols']:
        report=data(ticker)
        for key,variants in report['bots'].items():
            original, raw=variants['base'],variants['raw_adds']
            if net(original)<=0 or net(raw)<=net(original):
                continue
            for trade in raw['completedTrades']:
                if trade['pnl']>0:
                    candidates.append(dict(ticker=ticker,bot=key.removesuffix('/long'),entry=trade['open']['session'],
                        exit=trade['closes'][-1]['session'],pnl=trade['pnl'],accountNet=net(raw),originalNet=net(original)))
    selected=[]
    for row in sorted(candidates,key=lambda p:(-p['pnl'],p['ticker'],p['bot'],p['entry'])):
        occupied=any(p['ticker']==row['ticker'] and (p['bot']==row['bot'] or p['entry']==row['entry']) for p in selected)
        market_covered=any(p['ticker']==row['ticker'] for p in selected)
        if not occupied and (len(selected)<3 or not market_covered):
            selected.append(row)
    weak=next(c for c in ablation.load(FOLLOWUP/'plan.json')['cases'] if c['id']=='lowest-four')
    result=dict(period=[SESSIONS[0],SESSIONS[-1]],cases=selected,weakDirectional=weak['removed'],
                basis='Three largest distinct positions by saved raw Count P&L, plus the largest position from any missing market. The original bot had to earn a positive after-fee profit and the raw variant had to improve it.',
                comparisons='Full-year replays. Drop four weakest binary models across three pyramid sizing policies. Separately drop Markov across volatility sizing and entry policies. Separately test fixed exit thresholds of -1 and -3 with all 25 models and plain raw sizing.')
    assert len(selected)>=3 and len({r['ticker'] for r in selected})==len(ablation.SCOPE['symbols'])
    ablation.save(path,result)
    return result


def stats(arm, chosen):
    assert [e['session'] for e in arm['equitySeries']]==SESSIONS
    assert arm.get('brokerOrdersSubmitted',False) is False
    trades=arm['completedTrades']
    same=next((p for p in trades if p['open']['session']==chosen['entry']),None)
    def position(p):
        return dict(entry=p['open']['session'],exit=p['closes'][-1]['session'],net=p['pnl'],
                    added=math.fsum(q['quantity']*q['price'] for q in p['adds']))
    return dict(net=net(arm),drawdown=arm['maxDrawdown'],adds=arm['pyramidFillCount'],countExits=arm['filledCountExitOrders'],
        position=position(same) if same else None,closures=len(trades),losses=sum(p['pnl']<0 for p in trades),
        losingPnl=math.fsum(p['pnl'] for p in trades if p['pnl']<0),
        worstClosed=min((p['pnl'] for p in trades),default=None))


def simulate(ticker, bot, base, bars, counts, risk, modes, threshold=None):
    scope=ablation.SCOPE
    if threshold is not None:
        setting=dict(scope['thresholds'])
        setting['exit']=dict(setting['exit'],mode='manual',manual=threshold)
        scope=dict(scope,thresholds=setting)
    # The raw pyramid and fixed exit modes use zero adaptive economic training observations.
    blank={'exit':[],'pyramid':[]}
    annual.prepared=(ticker,scope,bars,counts,risk)
    _,arms=annual.compare_bot(bot,base,set(),dict(base=blank,raw_adds=blank),modes)
    return arms


def execute(ticker):
    plan=plans()
    primary=data(ticker)
    expanded=data(ticker,'additive-volatility-results')
    counts={annual.timestamp(k):v for k,v in primary['counts'].items()}
    risk={annual.timestamp(k):v for k,v in ablation.load(STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
    ablation.prepare(ticker,counts,risk)
    bars=annual.replay.data[ticker]['rows']
    risk_variant={'matched':False,'removed':['markov.variance']}
    weak_variant={'matched':False,'removed':plan['weakDirectional']}
    full_count,full_risk,_=ablation.readings(counts,risk,{'matched':False,'removed':[]},ablation.SCOPE)
    weak_count,weak_risk,_=ablation.readings(counts,risk,weak_variant,ablation.SCOPE)
    garch_count,garch_risk,_=ablation.readings(counts,risk,risk_variant,ablation.SCOPE)
    assert all(math.isclose(full_count[t]['directionalCount'],garch_count[t]['directionalCount'],abs_tol=1e-10)
               for t in full_count if full_count[t]['directionalCount'] is not None)
    for case in (r for r in plan['cases'] if r['ticker']==ticker):
        bot=case['bot']
        case_path=OUT/f'{ticker}-{bot}.json.gz'
        if case_path.exists():
            continue
        key=bot+'/long'
        ref={**primary['bots'][key],**expanded['bots'][key]}
        base=primary['bots'][key]['base']
        default={mode:ref[mode] for mode in {*SIZE_MODES,*RISK_MODES}}
        reuse=ticker=='USO' and bot==PRECOMPUTED_USO
        if reuse:
            weak=ablation.load(FOLLOWUP/'lowest-four'/f'{ticker}-{bot}.json.gz')['arms']
            pair=ablation.load(FOLLOWUP/'without-markov-receipts.json.gz')['arms']
        else:
            weak=simulate(ticker,bot,base,bars,weak_count,weak_risk,SIZE_MODES)
            pair=simulate(ticker,bot,base,bars,garch_count,garch_risk,RISK_MODES)
        fixed={}
        for level in (-1,-3):
            prior=FOLLOWUP/'bot-exit-sensitivity.json.gz'
            if reuse and prior.exists():
                arm=ablation.load(prior)['arms'][f'{bot}/{float(level)}']
            else:
                arm=simulate(ticker,bot,base,bars,full_count,full_risk,EXIT_MODE,level)['raw_adds_exits']
            fixed[str(level)]=arm
        metrics=dict(original=stats(base,case),
            full={m:stats(a,case) for m,a in default.items()},
            weak={m:stats(a,case) for m,a in weak.items()},
            pair={m:stats(a,case) for m,a in pair.items()},
            exits={m:stats(a,case) for m,a in fixed.items()})
        ablation.save(case_path,dict(case=case,stats=metrics,
                      receipts=dict(weak=weak,pair=pair,exits=fixed)))
        print(ticker,bot,'base selected winner',round(case['pnl'],2),'full-year totals',
              json.dumps({name:{m:round(s['net'],2) for m,s in modes.items()}
                          for name,modes in metrics.items() if name!='original'}),flush=True)


def summarize():
    plan=plans()
    selected=[ablation.load(OUT/f'{row["ticker"]}-{row["bot"]}.json.gz') for row in plan['cases']]
    result=dict(plan=plan,cases=[dict(case=row['case'],stats=row['stats']) for row in selected])
    ablation.save(OUT/'summary.json',result)
    for study,keys in (('full',[*SIZE_MODES,'normalized_volatility_entry_only']),
                       ('weak',SIZE_MODES),('pair',RISK_MODES),('exits',('-1','-3'))):
        for mode in keys:
            item=[row['stats'][study][mode] for row in selected]
            ref_key='raw_adds' if study=='exits' else mode
            reference=[row['stats']['full'][ref_key] for row in selected]
            changes=[a['net']-b['net'] for a,b in zip(item,reference,strict=True)]
            winner=[a['position']['net'] for a in item if a['position'] is not None]
            print(study,mode,'net',round(math.fsum(a['net'] for a in item),2),'change',round(math.fsum(changes),2),
                  'wins',sum(x>.005 for x in changes),'ties',sum(abs(x)<=.005 for x in changes),
                  'selected matches',len(winner),'selected P&L',round(math.fsum(winner),2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('plan','run','summary'))
    parser.add_argument('ticker',nargs='?',choices=ablation.SCOPE['symbols'])
    args=parser.parse_args()
    if args.action=='plan':
        print(json.dumps(plans(),indent=2))
    elif args.action=='run':
        if args.ticker is None:
            parser.error('A ticker is required for a replay.')
        execute(args.ticker)
    else:
        summarize()
