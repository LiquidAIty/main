# Entity: Automated Trading Bots
# Relationship: Executes Automated Trading Bots daily and Workbench signals through PineWASM and reconciles fills, marks and result contracts.
# Entity: Trading
# Relationship: Runs Quant and Workbench daily signals through PineWASM and reconciles fills, forecast permissions and account marks with the existing result contracts.

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
from math import isfinite
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic
from zoneinfo import ZoneInfo

BRIDGE=Path(__file__).with_suffix('.mjs')
PACKAGE=BRIDGE.parents[4]/'node_modules'/'@aiedge'/'pinewasm'
ENGINE='pinewasm.daily.v1'
SESSION_ENGINE='pinewasm.session.v1'


def _signals(symbol,bars,start,config,*,workbench=False):
    from app.python_models.workbench_bots import BotSettings,_daily_ranges,base_signal
    from app.python_models.indicator_bot_rules import RuleGroup,_match_groups,indicator_reader_for,prepare_daily_rules
    from app.python_models.trading_chart_context import supertrend
    import pandas as pd
    settings=BotSettings.model_validate(config.get('settings',{}))
    rules=settings.strategy
    bot=config['engine']
    turtle=bot=='channel_20_10'
    if config.get('side','long')!='long' or config.get('slippagePerShare',0)!=0:
        raise ValueError('Compiled daily studies require long stock and zero configured share slippage.')
    if rules and (rules.pyramid or rules.atrStop or (rules.forecast and not workbench) or rules.short.rules):
        raise ValueError('Unsupported daily strategy extension for '+config['bot'])
    atr=_daily_ranges(symbol,tuple((b['timestamp'],b['high'],b['low'],b['close']) for b in bars),settings.atrLength)
    if not atr[start-1]:raise ValueError('Wilder warmup unavailable')
    from app.python_models.option_signals import UNDERLYING, readings
    if bot==UNDERLYING:
        bands=readings(bars)
    elif bot=='supertrend_long':
        trend={p['timestamp']:p for p in supertrend(bars,settings.trendLength,settings.trendMultiplier)['points']}
    elif rules and bot not in ('buy_and_hold','channel_20_10'):
        groups=(rules.entry,rules.short,rules.exit,RuleGroup(rules=rules.indicators))
        prepared=prepare_daily_rules(symbol,bars,groups)
        if not prepared:
            reader=indicator_reader_for(bars,settings.trendMultiplier)
            lines={}
            for group in groups:
                for rule in group.rules:
                    values=reader(rule)
                    def aligned(line):
                        if not isinstance(line,pd.Series):return line
                        # Series such as trend readings can omit warm-up bars.
                        if len(line)>len(bars):raise ValueError('Invalid indicator length')
                        return (None,)*(len(bars)-len(line))+tuple(line.to_numpy().tolist())
                    lines[id(rule)]=(*map(aligned,values[:3]),*values[3:])
            def prepared(end):
                def number(v,offset):
                    if isinstance(v,tuple):v=v[end+offset] if end+offset>=0 else None
                    return float(v) if v is not None and isfinite(v) else None
                return _match_groups(groups,lambda rule:lines[id(rule)],number)
    elif not turtle and bot not in ('buy_and_hold','frogtrader'):
        raise ValueError('No compiled input for '+bot)
    entry=[];leave=[];details=[]
    for i in range(start-1,len(bars)):
        bar=bars[i]
        readings={}
        if turtle:
            state=base_signal(bot,bars[max(0,i-120):i+1],settings,prepared_n=atr[i])
            buy,sell=state['entry'],state['exit']
            readings={'Turtle entry channel':dict(value=state['entryChannel'],onPrice=True),
                      'Turtle exit channel':dict(value=state['exitChannel'],onPrice=True)}
        elif bot=='frogtrader':
            entry_length,exit_length=settings.donchianEntryLength,settings.donchianExitLength
            if i<max(entry_length,exit_length):raise ValueError('FrogTrader channel warm-up unavailable.')
            upper=max(item['high'] for item in bars[i-entry_length:i])
            lower=min(item['low'] for item in bars[i-exit_length:i])
            buy,sell=bar['close']>upper,bar['close']<lower
            readings={'FrogTrader entry channel':dict(value=upper,onPrice=True),
                      'FrogTrader exit channel':dict(value=lower,onPrice=True)}
        elif bot=='supertrend_long':
            point=trend[bar['timestamp']]
            buy,sell=point['direction']=='up',point['direction']=='down'
            readings={'Bot Supertrend':dict(value=point['value'],onPrice=True)}
        elif bot==UNDERLYING:
            point=bands[i]
            if not point:raise ValueError('Insufficient Bollinger or RSI warmup')
            buy,sell=point['signal']==1,point['close']>=point['middle']
            readings={'RSI':dict(value=point['rsi'],onPrice=False),'BB middle':dict(value=point['middle'],onPrice=True),
                      'BB upper':dict(value=point['upper'],onPrice=True),'BB lower':dict(value=point['lower'],onPrice=True),
                      'Reversion setup':dict(value=point['signal'],onPrice=False)}
        elif bot=='buy_and_hold':
            buy,sell=True,False
        else:
            (buy,short,sell,_),readings=prepared(i+1)
            if short:raise ValueError('A short lane is not valid in this study')
        entry.append(int(bool(buy)));leave.append(int(bool(sell)));details.append(readings)
    allocation=config.get('allocation')
    if allocation is None:allocation=config.get('baseAllocationPercent')
    return dict(id=config['bot'],entry=entry,exit=leave,atr=list(atr[start-1:]),
                allocation=100. if allocation is None else allocation,
                risk=0 if bot in ('supertrend_long','buy_and_hold') else settings.unitRiskPercent,
                turtle=turtle,units=settings.maxUnits,addN=settings.addN,stopN=settings.stopN),details


def _host():
    node=shutil.which('node')
    if not node:raise RuntimeError('PineWASM host unavailable')
    env={key:os.environ[key] for key in ('SYSTEMROOT','WINDIR','TEMP','TMP') if key in os.environ}
    return [node,'--max-old-space-size=384',str(BRIDGE)],dict(env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


@contextmanager
def session_orders():
    """Keep one compiled PineWASM program for the lifetime of the historical account."""
    command,options=_host()
    with subprocess.Popen([*command,'--orders'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,text=True,bufsize=1,**options) as host:
        def read():
            line=host.stdout.readline()
            if not line:
                raise ValueError('PineWASM order program failed: '+host.stderr.read()[-480:])
            return json.loads(line)
        try:
            timing=read()
            timing.update(engine=SESSION_ENGINE,accounting='PineWASM',orderEvaluations=0,
                          version=json.loads((PACKAGE/'package.json').read_text())['version'])
            def execute(bar,stamp,cash,held,quantity,fee,*,stop_price=None,limit_price=None):
                if stop_price is not None and limit_price is not None:
                    raise ValueError('Choose one order type.')
                kind=1 if stop_price is not None else 2 if limit_price is not None else 0
                level=stop_price if kind==1 else limit_price if kind==2 else 0
                values=[float(bar[k]) for k in ('open','high','low','close','volume')]
                if (not quantity or not float(quantity).is_integer() or fee<0 or (kind and level<=0)
                        or min(values[:4])<=0 or values[2]>min(values[0],values[3]) or values[1]<max(values[0],values[3])
                        or stamp.tzinfo is None or datetime.fromisoformat(bar['timestamp'])!=stamp):
                    raise ValueError('Invalid order or historical candle.')
                host.stdin.write(json.dumps(dict(bar=[*values,int(stamp.timestamp()*1000)],
                    order=[float(v) for v in (cash,held,quantity,level,kind,fee)]),allow_nan=False)+'\n')
                price,delta,cost,balance,position=read()
                timing['orderEvaluations']+=1
                if (position!=held+delta or not float(delta).is_integer() or delta*quantity<0 or abs(delta)>abs(quantity)
                    or (delta and not values[2]<=price<=values[1]) or abs(cost-abs(delta)*price*fee)>.00001
                    or abs(balance-(cash-price*delta-cost))>.00001):
                    raise ValueError(f'PineWASM order reconciliation failed at {stamp}: '
                                     f'{quantity=} {delta=} {position=} {held=} {price=} {level=} {cost=} {cash=} {balance=} {values=}')
                return price,int(delta),cost,balance,int(position)
            yield execute,timing
        finally:
            host.stdin.close()
            try:host.wait(timeout=5)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait()
                raise


def _batch(bars,programs,capital,fee):
    command,options=_host()
    result=subprocess.run(command,
        input=json.dumps(dict(rows=bars,programs=programs,capital=capital,feeBps=fee),allow_nan=False),
        text=True,capture_output=True,timeout=150,**options)
    if result.returncode:raise ValueError('PineWASM rejected the batch: '+result.stderr[-380:])
    out=json.loads(result.stdout)
    if [v['id'] for v in out]!=[p['id'] for p in programs]:raise ValueError('Unmatched PineWASM output')
    return out


def _ledger(symbol,bars,capital,fee,program,readings,answer,permissions=None):
    position,equity,intents,stops,_=answer['lanes']
    fills=[];orders=[];decisions=[];cash=capital
    exits={}
    for trade in answer['trades']:
        if trade['sign']!=1:raise ValueError('Unexpected short position')
        key=(trade['exitBar'],trade['exitPrice'],trade.get('exitId'))
        exits[key]=exits.get(key,0)+trade['qty']
    adjustments={r['bar']:r for r in answer['adjustments']}
    marks=[]
    for i,b in enumerate(bars[1:],1):
        before=position[i-1];after=position[i]
        delta=after-before
        activation=intents[i-1]
        action=('ADD' if before else 'ENTER') if activation>0 else 'EXIT' if activation<0 else None
        row=dict(session=b['session'],cutoff=bars[i-1]['availableAfter'],barTimestamp=b['timestamp'],
                 indicatorTimestamp=bars[i-1]['timestamp'],positionDirection='long' if before else 'flat',
                 action=action,entryPermitted=True,forecasts={},consumed=[],missing=[],
                 signal=dict(entry=bool(program['entry'][i-1]),exit=bool(program['exit'][i-1]),n=program['atr'][i-1]),
                 indicators=readings[i-1],stop=(stops[i-1] or None) if program['turtle'] else None)
        if permissions and activation>0:
            context=permissions[i-1]
            allowed,missing=context.entry('BUY')
            row.update(eligibleAction=action,entryPermitted=allowed,missing=missing,
                       consumed=[key for key in context.required if key not in missing],
                       forecasts={key:v.get('normalized',{}) for key,v in context.results.items()})
            if not allowed:
                row['action']=None
        # A pending add can execute at the open and hit a protective stop later in the
        # same bar. Net position differences lose both the added shares and their fees.
        sales=[(-qty,price,'stop' if intent=='stop' else 'market')
               for (bar,price,intent),qty in exits.items() if bar==i]
        bought=delta-sum(q for q,_,_ in sales)
        if bought<0 or (bought and (activation<=0 or bought>activation or not row['entryPermitted'])):
            raise ValueError('PineWASM entry does not match a prior buy intent')
        if i in adjustments:
            row['fundingAdjustment']=adjustments[i]
            if bought!=adjustments[i]['executed']:
                raise ValueError('Opening fill disagrees with the available cash ceiling.')
            if not bought:row['orderStatus']='insufficient_cash_at_open'
        for delta,price,kind in ([(bought,b['open'],'market')] if bought else [])+sales:
            side='buy' if delta>0 else 'sell'
            qty=abs(delta)
            if not price or not b['low']-.00001<=price<=b['high']+.00001:
                raise ValueError('Fill outside bar for '+answer['id']+' '+b['session'])
            stamp=datetime.combine(date.fromisoformat(b['session']),datetime.min.time(),ZoneInfo('America/New_York')).isoformat()
            order=dict(id=len(orders),symbol=symbol,session=b['session'],timestamp=stamp,
                       orderId='bt_'+str(len(fills)+1),side=side,orderType=kind)
            orders.append(dict(order,status='new'))
            cost=price*qty*fee/10000
            fill=dict(order,id=len(orders),status='fill',price=price,quantity=qty,tradeCost=cost)
            orders.append(fill);fills.append(fill)
            cash-=price*delta+cost
            if kind=='market':row.update(orderId=order['orderId'],quantity=qty)
            if delta>0:row.update(eligibleAction=action,baseInvestment=qty*bars[i-1]['close'],baseQuantity=qty)
            if kind=='stop':
                row.update(exitReason='strategy_stop',protectiveFills=[dict(orderId=order['orderId'],price=price,reason='strategy_stop')])
        if after<0 or cash<-.005 or abs(cash+after*b['close']-equity[i])>.005:
            raise ValueError(f"Broker reconciliation failed for {answer['id']} {b['session']} {cash=} {delta=} {after=} {equity[i]=} mark={cash+after*b['close']}")
        decisions.append(row)
        marks.append(dict(session=b['session'],portfolio_value=equity[i],cash=cash))
    return dict(initialCapital=capital,endingPortfolioValue=equity[-1],fills=fills,orders=orders,
                sources=['PineWASM'],metrics={},decisions=decisions,equity=marks,brokerOrdersSubmitted=False)


def workbench_daily(symbol,bars,start,config,capital,fee,context_at=None):
    """Reuse the prepared broker. A forecast may veto a buy, never an exit or a stop."""
    import pandas as pd
    from lumibot.tools.indicators import stats_summary
    if not 0<start<len(bars):
        raise ValueError('Missing the preceding completed candle or requested session.')
    program,readings=_signals(symbol,bars,start,config,workbench=True)
    window=bars[start-1:]
    for prior,current in zip(window,window[1:]):
        if (prior['session']>=current['session'] or
                pd.Timestamp(prior['availableAfter'])>pd.Timestamp(current['timestamp'])):
            raise ValueError('Unsettled candle at the strategy decision cutoff.')
    permissions={}
    if context_at:
        program['permit']=[1]*len(window)
    # A rejected entry changes subsequent position-dependent intentions. Resolve
    # cutoffs in order, and discard the tentative suffix at the first veto.
    while True:
        answer=_batch(window,[program],capital,fee)[0]
        if not context_at:
            break
        for i,intent in enumerate(answer['lanes'][2][:-1]):
            if intent<=0 or i in permissions:
                continue
            context=context_at(window[i]['availableAfter'])
            permissions[i]=context
            if not context.entry('BUY')[0]:
                program['permit'][i]=0
                break
        else:
            break
    result=_ledger(symbol,window,capital,fee,program,readings,answer,permissions)
    marks=result['equity']
    days=pd.DatetimeIndex([b['session'] for b in window],tz='America/New_York')
    frame=pd.DataFrame({'portfolio_value':answer['lanes'][1]},index=days)
    frame['return']=frame.portfolio_value.pct_change()
    for mark,stamp,change in zip(marks,days[1:],frame['return'].iloc[1:],strict=True):
        mark.update(datetime=str(stamp))
        mark['return']=float(change)
    # The opening cash balance anchors the first return. Report the final close
    # on the actual final session, including its fees and open P&L.
    metrics=stats_summary(frame,0)
    version=json.loads((PACKAGE/'package.json').read_text())['version']
    result.update(engine='PineWASM',version=version,fundingAdjustments=answer['adjustments'],
                  metrics=json.loads(json.dumps(metrics,default=str),parse_constant=lambda _:None),
                  executionPath=dict(engine=ENGINE,accounting='PineWASM',version=version,
                                     signals='Workbench daily strategy',bars=len(marks),
                                     forecastChecks=len(permissions),runMs=answer['runMs'],
                                     compileMs=answer['compileMs'],setupMs=answer['setupMs']))
    return result


def run_batch(evaluator,configs,first,last,capital):
    from app.python_models.quant_count_studies import digest
    begin=monotonic()
    if not configs:return []
    source=evaluator.engine
    symbol=source.TICKER
    full=[b for b in source.BARS if b['session']<=last]
    start=next(i for i,b in enumerate(full) if b['session']==first)
    if start<1 or full[-1]['session']!=last:raise ValueError('Missing exact study dates or prior candle')
    bars=full[start-1:]
    fee=evaluator.SCOPE['feeBps']
    prepared=[]
    for cfg in configs:
        if cfg.get('allocation') is None and cfg['bot'] in evaluator.SCOPE['cashSizingStudyBots']:
            cfg=dict(cfg,allocation=evaluator.SCOPE['cashSizingStudyAllocation']*100)
        prepared.append(_signals(symbol,full,start,cfg))
    programs=[p for p,_ in prepared]
    broker=_batch(bars,programs,capital,fee)
    version=json.loads((PACKAGE/'package.json').read_text())['version']
    replay=source.annual.replay
    replay.manifest.update(startingCapital=capital,scoredSessions=[b['session'] for b in bars[1:]])
    replay.fill_data.update(start=first,end=(date.fromisoformat(last)+timedelta(days=1)).isoformat(),market=full)
    results=[]
    for config,(program,readings),answer in zip(configs,prepared,broker,strict=True):
        simulation=_ledger(symbol,bars,capital,fee,program,readings,answer)
        arm=replay.stats(simulation,full,simulation['decisions'])
        stats=evaluator.scoped_score(arm,first,last,capital)
        stats.update(realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],pyramidRealized=arm['pyramidRealizedNet'],
                     pyramidOpen=arm['pyramidUnrealizedMark'],pyramidFills=arm['pyramidFillCount'],countExits=0,
                     holdingSessions=arm['holdingSessions'])
        evidence=dict(engine=ENGINE,signals='Original rule series',accounting='PineWASM',version=version,
                      bars=len(bars)-1,runMs=answer['runMs'],batchSize=len(configs),adjustments=answer['adjustments'])
        results.append(dict(id=digest([ENGINE,config,first,last,capital,symbol,source.RESEARCH_CONTEXT]),
            ticker=symbol,config=config,first=first,last=last,startingCapital=capital,result=stats,executionPath=evidence,
            seconds=answer['runMs']/1000,brokerOrdersSubmitted=False,thresholdTraining={},
            decisions=arm['sessionDecisions'],fills=arm['allFills'],orders=arm['orderEvents'],dailyEquity=arm['equitySeries'],
            completedTrades=arm['completedTrades'],openTrade=arm['openTrade'],blocked=arm['orderStatuses']))
    for record in results:record['executionPath']['batchSeconds']=monotonic()-begin
    return results
