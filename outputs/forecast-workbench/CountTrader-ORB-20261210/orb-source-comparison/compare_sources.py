"""Pinned external ORB source comparisons using only retained RTH bars, target dates, and forecasts."""
import ast, csv, gzip, json, sys
from collections import defaultdict
from pathlib import Path
import numpy as np
import pandas as pd
import psutil
psutil.Process().cpu_affinity([4,5,6,7])
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
def saved(path):return json.load(gzip.open(path,'rt'))
def definitions(path,env,names=None):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and (names is None or n.name in names)]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),env)
def write_rows(name,rows):
    with (HERE/name).open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
def frame(days):
    df=pd.DataFrame([b for d in days.values() for b in d['bars']])
    df['Date']=pd.to_datetime(df.timestamp,utc=True).dt.tz_convert('America/New_York')
    df=df.sort_values('Date').reset_index(drop=True)
    df['trading_day']=df.Date.dt.strftime('%Y-%m-%d')
    df['time_decimal']=df.Date.dt.hour+df.Date.dt.minute/60
    return df.rename(columns={i:i.title() for i in ('open','high','low','close','volume')})
def gates(stage,side,day,price,d,vwap,rvol):
    if stage==0:return True
    if side<0:return False
    if stage>=2 and (d.get('count') or 0)<=0:return False
    if stage>=3 and (not d.get('median') or d['median']-price<=.0005*(price+d['median'])):return False
    t=(d.get('memory') or {}).get('tradeZone') or {}
    if stage>=4 and not (t and t['low']<price<t['high']):return False
    return stage<5 or (rvol is not None and rvol>=1 and price>vwap)

sys.path.insert(0,str(HERE/'sources/sam'))
from backtester_v2 import Backtester
from orb_strategy import generate_orb_signals
enrich=dict(np=np,pd=pd);definitions(HERE/'sources/sam/intraday_data.py',enrich,
        {'add_vwap','add_cumulative_volume','add_time_bucket','add_opening_range','add_prev_day_levels','add_relative_volume','add_all_derived'})
dan=dict(np=np,pd=pd)
exec(compile((HERE/'sources/daniel/config_example.py').read_text(),'pinned_config','exec'),dan)
definitions(HERE/'sources/daniel/strategy_orb.py',dan)
definitions(HERE/'sources/daniel/engine_orb.py',dan,{'run_orb_backtest','build_prev_close_map'})
native_analyze=dan['analyze_session']
STAGES=['upstream-both-directions','long-only','plus-positive-count','plus-positive-median-net-reward','plus-trade-zone','plus-opening-rvol-and-vwap']
summary=[];trades=[];plain=[];components=[]
for symbol in ('SPY','GLD','USO'):
    d=saved(ROOT/f'{symbol}-evidence.json.gz')['days']
    ct=saved(ROOT/f'{symbol}-baseline-20260909-20261130.json.gz')
    days=ct['days']
    df=enrich['add_all_derived'](frame(d),30)
    scored=df[df.trading_day.isin(days)].copy()
    previous_vwap=scored.groupby('trading_day')['vwap'].shift().set_axis(scored.Date).to_dict()
    sam=generate_orb_signals(scored)
    bars15=scored.set_index('Date').resample('15min').agg(dict(Open='first',High='max',Low='min',Close='last',Volume='sum')).dropna().rename(columns=str.lower)
    bars15['timestamp_et']=bars15.index
    bars15=bars15.reset_index(drop=True)
    for stage,label in enumerate(STAGES):
        class GatedBateman(Backtester):
            def _check_entries(self,bar):
                if not self.pending_entries:return
                day=bar.trading_day
                current=float(bar.Open)
                self.pending_entries[:]=[e for e in self.pending_entries if gates(stage,e['direction'],day,current,d[day],previous_vwap[bar.Date],days[day]['relativeVolume'])]
                return super()._check_entries(bar)
        engine=GatedBateman();engine.run({symbol:sam})
        sam_rows=[dict(day=str(t.entry_time)[:10],side=t.direction,entry=float(t.entry_price),exit=float(t.exit_price),
            t0=str(t.entry_time),t1=str(t.exit_time),reason=t.exit_reason,net=t.pnl_net,shares=t.shares) for t in engine.closed_trades]
        def gated_session(df,atr_value,adx_data=None):
            z=native_analyze(df,atr_value,adx_data)
            if z.get('trade_taken') and z.get('limit_pending'):
                i=z['confirmation_bar_idx']; day=str(df.iloc[i].timestamp_et)[:10]
                stamp=df.iloc[i].timestamp_et+pd.Timedelta(minutes=15)
                known=scored.loc[(scored.trading_day==day)&(scored.Date<stamp)]
                if not gates(stage,1 if z['direction']=='long' else -1,day,z['entry_price'],d[day],known.vwap.iloc[-1],days[day]['relativeVolume']):
                    z.update(trade_taken=False,filter_reason='research_gate')
            return z
        dan['analyze_session']=gated_session
        source=dan['run_orb_backtest'](bars15,dan['ORB_RISK_PER_TRADE'],dan['ORB_REWARD_RISK'])
        logs=source['trade_log'] if 'trade_log' in source else source['results']['trade_log']
        dan_rows=[]
        equity=10000.
        for z in logs:
            day=z['date'];g=bars15[bars15.timestamp_et.dt.strftime('%Y-%m-%d')==day].reset_index(drop=True)
            native=native_analyze(g,None);start=native['confirmation_bar_idx']+1
            side=1 if z['direction']=='long' else -1; limit=z['entry_price']
            i=next(i for i in range(start,len(g)) if (g.low[i]<=limit if side==1 else g.high[i]>=limit))
            stop=z['stop_price'];target=z['target_price'];j=len(g)-1
            for h in range(i+1,len(g)):
                if (g.low[h]<=stop or g.high[h]>=target) if side==1 else (g.high[h]>=stop or g.low[h]<=target):
                    j=h;break
            shares=.01*equity/abs(limit-stop)
            dan_rows.append(dict(day=day,side=side,entry=limit,exit=z['exit_price'],t0=str(g.timestamp_et[i]),
                t1=str(g.timestamp_et[j]),reason=z['result'],net=z['pnl'],shares=shares))
            equity+=z['pnl']
        for bot,rows,minutes in [('Bateman',sam_rows,5),('Saarva',dan_rows,15)]:
            for x in rows:
                unit=x['side']*(x['exit']-x['entry'])/x['entry']-.0005*(1+x['exit']/x['entry'])
                # Time-bucket midpoint estimate for each intrabar fill, conservative one full bar for same-bar round trips.
                elapsed=max(minutes/1440,(pd.Timestamp(x['t1'])-pd.Timestamp(x['t0'])).total_seconds()/86400)
                x.update(commonFeeNetReturn=unit,capitalDaysPerDollar=elapsed)
                trades.append(dict(symbol=symbol,bot=bot,stage=label,**x))
            ret=sum(x['commonFeeNetReturn'] for x in rows);cd=sum(x['capitalDaysPerDollar'] for x in rows)
            weighted_net=sum(x['commonFeeNetReturn']*x['shares']*x['entry'] for x in rows)
            invested_days=sum(x['capitalDaysPerDollar']*x['shares']*x['entry'] for x in rows)
            summary.append(dict(symbol=symbol,bot=bot,stage=label,trades=len(rows),wins=sum(x['commonFeeNetReturn']>0 for x in rows),
                upstreamNet=sum(x['net'] for x in rows),sourceStartingCapital=100000 if bot=='Bateman' else 10000,
                standardizedFeesNet=weighted_net,investedDollarDays=invested_days,weightedNetPerDollarDay=weighted_net/invested_days if invested_days else None,
                meanNetBpsPerRoundTrip=10000*ret/len(rows) if rows else None,capitalDaysPerDollar=cd,
                netPerDollarDay=ret/cd if cd else None))
        write_rows('stage-comparison.csv',summary);write_rows('external-trades.csv',trades)
    for t in ct['trades']:
        en=t['buys'][0];day=t['session']; ep=en['price']; stop=en['stop'];exit=t['exit']
        bars=d[day]['bars']; last=bars[-1]
        path=[b for b in bars if pd.Timestamp(b['timestamp'])>=pd.Timestamp(en['time'])]
        px=last['open'];why='session cutoff';when=last['timestamp']
        for bar in path:
            if bar is last:
                if bar['open']<=stop:why='stop gap'
                break
            if bar['low']<=stop:
                px=min(stop,bar['open']);why='opening-range stop';when=bar['timestamp'];break
        simple=en['quantity']*((px-ep)-.0005*(ep+px))
        plain.append(dict(symbol=symbol,session=day,entryPrice=ep,shares=en['quantity'],initialStop=stop,
              ordinaryExit=px,ordinaryReason=why,ordinaryTime=when,ordinaryNet=simple,actualNet=t['net'],
              actualNetBeforeAmplification=t['stageNet']['originating'],actualGross=t['gross'],actualFees=t['fees']))
    print(symbol,'source comparisons done',flush=True)
write_rows('stage-comparison.csv',summary);write_rows('external-trades.csv',trades);write_rows('matched-baseline-trades.csv',plain)
print(json.dumps(plain))

