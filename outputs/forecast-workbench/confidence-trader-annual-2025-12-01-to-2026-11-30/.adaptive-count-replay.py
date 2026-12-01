# Entity: Trading
# Relationship: Retains the 61-session forecast grading used by the November replay.

import ast,json,sys
from pathlib import Path
from runpy import run_path
from collections import Counter,defaultdict,deque
from contextlib import redirect_stdout
from io import StringIO
from math import floor, fsum
import pandas as pd

from app.python_models.frogtrader_agreement import SCORING_VERSION, answer
from app.python_models.trade_count import qualified_trade_evidence, timestamp
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.trading_backtest import _run
from app.python_models.workbench_bots import BotSettings

v=Path(__file__).resolve().parent
p=Path('outputs/forecast-workbench/adaptive-count-study')
raw=Path('outputs/forecast-workbench/latest-third-study/100-session-market')
manifest=json.loads((p/'scope.json').read_text())
assert manifest['scoringVersion']==SCORING_VERSION
manifest['kronosHorizon']=7
scope=json.loads((raw/'scope.json').read_text())
manifest.update(forecastOrigins={symbol:scope['origins'] for symbol in scope['symbols']},
                executionStart=scope['firstTrade'],executionEndExclusive=scope['endExclusive'],
                sizingBasis='initial executed dollars times continuous Count')
data=run_path(v/'.latest-third-extension100.py')['markets']()
metadata=json.loads((v/'spy-2025-frogtrader-baseline.json').read_text())
close_meta=json.loads(Path('outputs/trader-kronos-study-2026-11-15/count-rebuild/fresh-close-evidence.json').read_text())
quotes={**metadata['quotes'],**{k:g['quote'] for k,g in close_meta.items() if g.get('quote')}}
tapes={**metadata['tape'],**{k:g['trades'] for k,g in close_meta.items() if g.get('trades')}}
with (raw/'limits.jsonl').open(encoding='utf8') as capture:
    for line in capture:
        row=json.loads(line)
        q=row['value']
        if q.get('quote'):quotes[row['key']]=q['quote']
        if q.get('trades'):tapes[row['key']]=q['trades']
calibration_quotes=p/'calibration-limits.json'
if calibration_quotes.exists():
    for k,record in json.loads(calibration_quotes.read_text()).items():
        if record.get('quote'):quotes[k]=record['quote']
        if record.get('trades'):tapes[k]=record['trades']

def quote(inst,*,start,end):return quotes.get(f'{inst.symbol}/{start}/{end}')
def tape(inst,*,start,end,**kwargs):return {'trades':tapes.get(f'{inst.symbol}/{start}/{end}',{'status':'unavailable'})}
date_of=lambda s:pd.Timestamp(s).tz_convert('America/New_York').date()
legacy=ast.parse((v/'.clean-confidence-bot-check.py').read_text())
node=next(n for n in legacy.body if isinstance(n,ast.FunctionDef) and n.name=='metric')
fill_data=dict(deque=deque,label=date_of,start=manifest['executionStart'],end=manifest['executionEndExclusive'])
exec(compile(ast.Module(body=[node],type_ignores=[]),'<existing-fill-accounting>','exec'),fill_data)

def grade_by(o):
    return o['measurement']['prediction']==o['measurement']['actual']
def side_sign(x):return (x>0)-(x<0)
def signal_stats(symbol):
    market=data[symbol]['rows']
    market_indices={timestamp(b['availableAfter']):i for i,b in enumerate(market)}
    selected=[i for i,b in enumerate(market) if b['timestamp'][:10] in manifest['forecastOrigins'][symbol]]
    first_holdout=timestamp(market[selected[0]]['availableAfter'])
    selected=[i for i,b in enumerate(market) if b['timestamp'][:10] in manifest['calibrationOrigins']]+selected
    first=timestamp(market[selected[0]]['availableAfter'])
    end=timestamp(market[selected[-1]+1]['availableAfter'])
    plan=qualification_plan('Latest-third historical study','long','1Day',symbol=symbol)
    forecasts=defaultdict(list)
    ledger=defaultdict(list)
    configs={}
    metrics={}
    for model,spec in plan['models'].items():
        use,=spec['uses']; criterion=spec['criteria'][use]
        path=p/f'{symbol}-{model}.jsonl'
        with path.open(encoding='utf-8') as f:
            rows=[json.loads(line) for line in f if line.endswith('\n')]
        required={'seed':30+criterion.get('countPathHorizon',1)-1,'calibration':30,'forward':100}
        assert dict(Counter(row['studyPhase'] for row in rows))==required,(symbol,model)
        counts=Counter((o['studyPhase'],o['status'],o.get('reason','')) for o in rows)
        meta=dict(criterion=criterion,use=use,configuration=spec['recipe'])
        m=dict(scope=meta,available=[dict(phase=phase,status=status,reason=reason,observations=n)
               for (phase,status,reason),n in sorted(counts.items())], seedOpportunities=30,
               forwardOpportunities=len(manifest['forecastOrigins'][symbol]),voteCounts={},forecasts=[],byLead={})
        metrics[model]=m
        h=criterion.get('countPathHorizon',1)
        accepted=[row for row in rows if row['status']=='complete' and row['modelRecipe']==spec['recipe']
                  and (h==1 or len(row['native'].get('countPath',()))==h)]
        if not accepted: continue
        seedset=[]
        identity=next((row['native']['detail'].get('resolvedModel') for row in reversed(accepted) if row['studyPhase']=='seed'),None)
        vote_counts=Counter()
        for row in accepted:
            current=timestamp(row['studyIssue']); index=market_indices[current]
            phase=row['studyPhase']
            if identity and row['native']['detail'].get('resolvedModel')!=identity:
                m['modelRevisionMismatch']=m.get('modelRevisionMismatch',0)+1
                continue
            at=first if phase=='seed' else end
            actual=[b for b in market[index+1:index+1+h] if timestamp(b['availableAfter'])<=at]
            obs=dict(row,configurationId=model,forecastId=f'{symbol}/{model}/{current.isoformat()}')
            values=count_outcomes(obs,criterion,use,actual)
            if phase=='forward':
                a=answer(obs)
                if a is None:vote_counts['abstention']+=1
                else:
                    vote_counts[str(a[0])]+=1
                    if not any(o['measurement'].get('lead',1)==1 for o in values):vote_counts['unresolvedVoted']+=1
            receipt=dict(component=model,configurationId=model,symbol=symbol,modelRecipe=row['modelRecipe'],
                         forecastId=obs['forecastId'],cutoff=row['cutoff'],issuedAt=row['issuedAt'],
                         scoringVersion=SCORING_VERSION,studyPhase=phase,outcomes=values)
            if phase=='seed':seedset.append(receipt)
            else:
                ledger[model].append(receipt)
                forecasts[current].append(obs)
        config={k:accepted[0][k] for k in ('component','symbol','timeframe','horizon','marketData','modelRecipe')}
        configs[model]=dict(config,configurationId=model,initialFit=dict(criterion=criterion,modelRecipe=spec['recipe'],
                              use=use,fitnessReceipts=seedset))
        m['voteCounts']=dict(vote_counts)
        for lead in range(1,h+1):
            past=[o for r in seedset for o in r['outcomes'] if o['measurement'].get('lead',1)==lead][-30:]
            forward=[o for r in ledger[model] if r['studyPhase']=='forward' for o in r['outcomes'] if o['measurement'].get('lead',1)==lead]
            m['byLead'][lead]=dict(seedCorrect=sum(map(grade_by,past)),seedIncorrect=sum(not grade_by(o) for o in past),
                                   forwardCorrect=sum(map(grade_by,forward)),forwardIncorrect=sum(not grade_by(o) for o in forward),
                                   forwardNoGrade=max(0,len([r for r in accepted if r['studyPhase']=='forward'])-len(forward)))

    s={}; ablation=Counter(); proof=dict(longShortPairs=0,maturityChecks=0)
    for i in selected:
        now=timestamp(market[i]['availableAfter'])
        previous=[]
        for model,history in ledger.items():
            for receipt in history:
                if timestamp(receipt['issuedAt'])>=now:continue
                due=[o for o in receipt['outcomes'] if timestamp(o['measurement']['through'])<=now]
                if due:
                    previous.append(dict(receipt,outcomes=due))
                    proof['maturityChecks']+=len(due)
        groups=qualified_trade_evidence(configs.values(),forecasts[now],'long',validations=previous)
        inv=qualified_trade_evidence(configs.values(),forecasts[now],'short',validations=previous)
        if not groups or not groups[0]['votes']:continue
        long,=groups; short,=inv
        assert long['directionalCount']==-short['directionalCount']
        assert long['investmentCount']==-short['investmentCount']
        proof['longShortPairs']+=1
        assert len(long['votes'])==len(short['votes'])
        for a,b in zip(long['votes'],short['votes'],strict=True):
            assert a['component']==b['component'] and a['vote']==-b['vote'] and a['fitFactor']==b['fitFactor']
            assert a['contribution']==-b['contribution']
            metrics[a['component']]['forecasts'].append(dict(target=long['target'],issue=now.isoformat(),
                phase='forward' if now>=first_holdout else 'calibration',
                **{k:a[k] for k in ('vote','fitFactor','latestCorrectness','previousFitness','correctWeight','incorrectWeight',
                                     'correct','incorrect','resolved','contribution')},
                future=[{key:z[key] for key in ('lead','target','vote','distanceWeight','fitFactor','resolved',
                                               'correctWeight','incorrectWeight','contribution')} for z in a.get('futureVotes',())]))
        up=side_sign(market[i+1]['close']-market[i]['close'])
        total=long['directionalCount']
        s[now]=long
        if now<first_holdout:continue
        ablation['fullScored']+=1
        ablation['fullCorrect']+=side_sign(total)==up
        ablation['actualDeclines']+=up<0
        ablation['correctDeclines']+=up<0 and side_sign(total)==up
        ablation['actualRises']+=up>0
        ablation['correctRises']+=up>0 and side_sign(total)==up
        for a in long['votes']:
            others=fsum(b['contribution'] for b in long['votes'] if b['component']!=a['component'])
            ablation[a['component']+'/paired']+=1
            ablation[a['component']+'/fullCorrect']+=side_sign(total)==up
            ablation[a['component']+'/withoutCorrect']+=side_sign(others)==up
        s[now]=long
    return s,metrics,proof,dict(ablation)

bots=('supertrend_long','channel_20_10','frogtrader','buy_and_hold','ema_crossover','sma_crossover',
        'rsi_mean_reversion','macd_trend','bollinger_reversion','donchian_breakout','volume_trend')
modes=('base','exits','exits_and_adds')

def tranche_trade(t):
    opening=t['open']; side=-1 if 'short' in opening['side'] else 1
    lots=[opening,*t['adds']]; exits=deque((o,o['quantity']) for o in t['closes'])
    output=[]
    for idx,o in enumerate(lots):
        q=o['quantity']; remain=q
        realized=0.0
        while remain>1e-7 and exits:
            close,n=exits.popleft(); used=min(n,remain)
            realized+=used*((close['price']-o['price'])*side-(o.get('tradeCost') or 0)/q
                             -(close.get('tradeCost') or 0)/close['quantity'])
            remain-=used;n-=used
            if n>1e-7:exits.appendleft((close,n))
        output.append(dict(added=bool(idx),fill=o,closedQuantity=q-remain,unclosedQuantity=remain,realizedNet=realized))
    return output
def mark(summary, base=None):
    trades=summary['completedTrades']
    lots=[tranche for t in [*trades,*([summary['openTrade']] if summary['openTrade'] else [])] for tranche in tranche_trade(t)]
    additions=[x for x in lots if x['added']]
    gross=fsum(x['fill']['price']*x['fill']['quantity'] for x in lots)
    net=summary['realizedNet']+summary['unrealizedMark']
    completed_adds=[x for x in additions if x['unclosedQuantity']<=1e-7]
    key=lambda t:(t['open']['timestamp'],t['open']['side'],t['open']['price'],t['open']['quantity'])
    baseline={key(t):t for t in base['completedTrades']} if base else {}
    paired=[]
    for t in trades:
        b=baseline.get(key(t))
        if not b or not t['closes'] or not b['closes']:continue
        base_exit=b['closes'][-1]['timestamp']; actual_exit=t['closes'][-1]['timestamp']
        if timestamp(actual_exit)>=timestamp(base_exit):continue
        gain=tranche_trade(t)[0]['realizedNet']-tranche_trade(b)[0]['realizedNet']
        paired.append(dict(entry=t['open']['timestamp'],actualExit=actual_exit,baselineExit=base_exit,
                           sameOpeningTrancheDifference=gain))
    summary.update(wins=sum(t['pnl']>0 for t in trades),losses=sum(t['pnl']<0 for t in trades),
                   breakeven=sum(t['pnl']==0 for t in trades),additionalInvestedCapital=fsum(x['fill']['price']*x['fill']['quantity'] for x in additions),
                   profitableAdds=sum(x['realizedNet']>0 for x in completed_adds),
                   unprofitableAdds=sum(x['realizedNet']<0 for x in completed_adds),
                   openAddLots=len(additions)-len(completed_adds),totalEndingPnL=net,
                   grossInvestedCapital=gross,returnOnGrossInvestedCapital=net/gross if gross else None,
                   returnOnStartingCapital=net/summary['startingEquity'],
                   pairedEarlierExits=paired,avoidedLossOnMatchedOriginalTranche=fsum(max(0,x['sameOpeningTrancheDifference']) for x in paired),
                   prematureCostOnMatchedOriginalTranche=fsum(max(0,-x['sameOpeningTrancheDifference']) for x in paired))
    summary['countAddFills']=sum(1 for f in summary['addsFilled'] if any(
        row.get('orderId')==f['orderId'] and row.get('targetInvestment') for row in summary['managementDecisions']))
    return summary

base_only='--baseline-only' in sys.argv
just_symbols=set(sys.argv[1:])&{'SPY','GLD','USO'}
baseline_path=p/'100-session-baseline.json'
baseline=json.loads(baseline_path.read_text()) if not base_only and baseline_path.exists() else None
if baseline:
    assert baseline['study']==manifest
out=dict(study=manifest,brokerOrdersSubmitted=False,results={})
for symbol in ('SPY','GLD','USO'):
    if just_symbols and symbol not in just_symbols:continue
    signals,model,proof,ablation=({}, {}, {}, {}) if base_only else signal_stats(symbol)
    outcomes={}
    market=data[symbol]['rows']; fill_data['market']=market
    for bot,side in [*((b,'long') for b in bots),('frogtrader','short')]:
        arm={}
        def count_at(at,action):
            row=signals.get(timestamp(at))
            if not row:return {}
            sign=1 if side=='long' else -1
            return dict(directionalCount=sign*row['directionalCount'],investmentCount=sign*row['investmentCount'],
                        countProjection=row['countProjection'],
                        decisionScope='add' if action.startswith('ADD') else 'position')
        args={}
        if bot=='frogtrader':
            args.update(settings=BotSettings(**metadata['settings']),paper_limit={**metadata['limits'],'side':side},
                        quote_reader=quote,tape_reader=tape)
        count_policy=qualification_plan('Adaptive Count held-out study',side,'1Day',symbol=symbol)['thresholds']
        threshold_seed=[]
        if not base_only:
            if not calibration_quotes.exists():raise ValueError('Calibration execution data is missing')
            dates=[r['timestamp'][:10] for r in market]
            first_cal=dates.index(manifest['calibrationOrigins'][0])
            first_live=dates.index(manifest['forecastOrigins'][symbol][0])
            start,finish=dates[first_cal+1],dates[first_live+2]
            as_of=timestamp(market[first_live]['availableAfter'])
            with redirect_stdout(StringIO()):
                calibration=_run(bot,[symbol],start,finish,100000,manifest['feeBps'],0,
                    market_rows={symbol:market},unit_quantity=manifest['initialShares'],count_at=count_at,
                    count_exits=False,count_adds=False,count_thresholds=count_policy,**args)
            threshold_seed=[row['countResolvedStep'] for row in calibration['decisions']
                            if row.get('countResolvedStep')
                            and timestamp(row['countResolvedStep']['cutoff'])<as_of
                            and timestamp(row['countResolvedStep']['resolvedAt'])<=as_of]
        for m in (('base',) if base_only else modes):
            if not base_only and m=='base' and baseline and symbol in baseline['results']:
                arm[m]=baseline['results'][symbol]['bots'][f'{bot}/{side}']['base']
                continue
            with redirect_stdout(StringIO()):
                replay=_run(bot,[symbol],start=manifest['executionStart'],end=manifest['executionEndExclusive'],
                            capital=100000,fee_bps=manifest['feeBps'],slippage_per_share=0,
                            market_rows={symbol:market},unit_quantity=manifest['initialShares'],
                            count_at=None if m=='base' else count_at,count_exits=m!='base',count_adds=m=='exits_and_adds',
                            count_thresholds=None if m=='base' else count_policy,threshold_seed=threshold_seed,**args)
            assert replay['brokerOrdersSubmitted'] is False
            report=fill_data['metric'](replay)
            if m!='base':
                report['thresholdSeed']=threshold_seed
                report['thresholdDecisions']=[{k:row[k] for k in ('cutoff','countThresholds','countResolvedStep','countExit','countSizing') if k in row}
                                              for row in replay['decisions']]
            orders={x['orderId']:x for x in report['managementDecisions'] if x.get('orderId')}
            count_fills=[(fill,orders[fill['orderId']]) for fill in report['allFills'] if fill['orderId'] in orders]
            for fill,decision in count_fills:
                assert timestamp(fill['timestamp'])>timestamp(decision['cutoff']),(symbol,bot,side,m,fill,decision)
            report['countFillTimingChecks']=len(count_fills)
            first=lambda g:next(((r['session'],r['side'],r['quantity'],r['price']) for r in g['allFills']),None)
            if m!='base':assert first(arm['base'])==first(report),(symbol,bot,side,m)
            arm[m]=mark(report,arm.get('base'))
        outcomes[f'{bot}/{side}']=arm
    out['results'][symbol]=dict(verification=proof,ablation=ablation,models=model,bots=outcomes,
          counts={stamp.isoformat():g for stamp,g in signals.items()})
    result_path=(baseline_path if base_only else
                 p/f'{symbol}-100-session-result.json' if just_symbols else p/'100-session-results.json')
    result_path.write_text(json.dumps(out,default=str,allow_nan=False,indent=2)+'\n')
    print(symbol,len(signals),'Count decisions,',sum(len(arms) for arms in outcomes.values()),'simulations,',proof,flush=True)
