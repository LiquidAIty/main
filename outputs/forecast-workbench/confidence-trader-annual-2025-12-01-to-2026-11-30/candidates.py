# Entity: Trading
# Relationship: Supplies named daily research signals and their documented settings to the existing LumiBot replay rules.

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_ta_classic as ta
from pandas_market_calendars import get_calendar

ROOT=Path(__file__).resolve().parent
CS='https://chartschool.stockcharts.com/table-of-contents/'
TA=CS+'technical-indicators-and-overlays/technical-indicators/'
STRATEGIES=CS+'trading-strategies-and-models/trading-strategies/'
FID='https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/'
GIT='https://github.com/je-suis-tm/quant-trading/blob/master/'
GUIDE='https://ta-lib.github.io/ta-lib-python/func_groups/momentum_indicators.html'
BOOK='https://arxiv.org/abs/2306.12434'
CATALOG={
    'internal_bar_strength':('Internal Bar Strength',BOOK,'IBS below 0.20 opens. IBS above 0.80 closes.'),
    'connors_rsi2':('Connors RSI-2',STRATEGIES+'rsi-2','Above SMA 200 with RSI(2) below 5. Exit above SMA 5.'),
    'connors_rsi':('ConnorsRSI',TA+'connorsrsi','CRSI(3,2,100) crosses below 10 above SMA 200. Exit above 90.'),
    'keltner_breakout':('Keltner Breakout','https://www.tradingview.com/support/solutions/43000644929-keltner-channels-strategy/','Cross EMA(20) plus twice Wilder ATR(10). Exit on lower-channel cross.'),
    'adx_trend':('ADX Trend',FID+'overview','Wilder ADX(14) at least 25 and positive DMI dominant. Exit when negative DMI dominates.'),
    'aroon_trend':('Aroon Trend',FID+'aroon-indicator','25-period Aroon Up crosses Down. Exit on reverse cross.'),
    'ichimoku_cloud':('Ichimoku',CS+'technical-indicators-and-overlays/technical-overlays/ichimoku-cloud','9/26/52 with 26-bar cloud displacement. Close above cloud and conversion above base. Exit on a reverse conversion/base cross or close below cloud.'),
    'parabolic_sar':('Parabolic SAR',GIT+'Parabolic%20SAR%20backtest.py','Wilder acceleration 0.02, increment 0.02, maximum 0.20. Long on bullish reversal, exit on bearish reversal.'),
    'rate_of_change':('Rate of Change',GUIDE,'10-period ROC crosses above zero. Exit on crossing below zero.'),
    'williams_r':('Williams %R Reversion',FID+'williams-r','%R(14) crosses back above -80. Exit on crossing down through -20.'),
    'stochastic_reversion':('Stochastic Reversion',TA+'stochastic-oscillator-fast-slow-and-full','Slow stochastic 14/3/3. Cross above signal under 20 and reverse cross above 80.'),
    'cci_reversion':('CCI Reversion',TA+'commodity-channel-index-cci','CCI(20) crosses up through -100. Exit crossing down through +100.'),
    'zscore_reentry':('Z-Score Reentry',CS+'technical-indicators-and-overlays/technical-overlays/bollinger-bands','20-period population Z-score reenters above -2. Exit when it crosses above the mean.'),
    'bollinger_squeeze':('Bollinger Squeeze',TA+'ttm-squeeze','20/2 Bollinger and original 20/1.5 Keltner. Release with positive rising 20-bar momentum. Exit after two consecutive momentum declines.'),
    'chaikin_money_flow':('Chaikin Money Flow',TA+'chaikin-money-flow-cmf','20-period CMF crosses above +0.05. Exit on a cross below -0.05.'),
    'money_flow_index':('Money Flow Index',FID+'mfi','MFI(14) crosses out of oversold below 20. Exit on a down-cross of 80.'),
    'time_series_momentum':('Time-Series Momentum','https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Original-Paper-Data','Single-asset long/cash adaptation. Monthly signal from 12 completed month-end closes.'),
    'turn_of_month':('Turn-of-the-Month','https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1135217','Hold at the last session and first three sessions of the month, using the benchmark next-open fills.'),
    'heikin_ashi_reversal':('Heikin-Ashi Reversal',GIT+'Heikin-Ashi%20backtest.py','Published bearish-body long signal and bullish-body exit. Uses one position and the existing benchmark fill rules.'),
    'awesome_saucer':('Awesome Oscillator Saucer',GIT+'Awesome%20Oscillator%20backtest.py','5/34 median-price oscillator. Positive saucer opens and mirrored negative saucer closes.'),
    'awesome_zero':('Awesome Oscillator Centerline','https://www.tradingview.com/support/solutions/43000501826-awesome-oscillator-ao/','5/34 median-price oscillator crosses zero up/down.'),
    'vortex_trend':('Vortex Trend',TA+'vortex-indicator','14-period +VI/-VI crossover and reverse crossover.'),
    'tsi_centerline':('True Strength Index Centerline',TA+'true-strength-index','25 then 13 EMA smoothing of change and absolute change. Cross zero up/down.'),
    'trix_signal':('TRIX Signal',TA+'trix','15-period triple EMA percent change crosses 9-period EMA of TRIX.'),
    'ppo_signal':('PPO Signal',TA+'percentage-price-oscillator-ppo','12/26 percent EMA spread crosses its 9-period EMA.'),
    'sma200_trend':('200-Day SMA Trend',STRATEGIES+'rsi-2','Price crosses its 200-day simple moving average. Tests the documented trend filter on its own.'),
    'bollinger_breakout':('Bollinger Breakout',CS+'technical-indicators-and-overlays/technical-overlays/bollinger-bands','Close crosses above the 20/2 upper band. Exit on crossing below the lower band.'),
    'chande_reversion':('Chande Momentum Reversion','https://www.fidelity.com/webcontent/ap010098-etf-content/18.07.0/help/research/learn_er_glossary_1.shtml','20-period CMO crosses up through -50. Exit on down-cross of +50.'),
    'chaikin_oscillator':('Chaikin Oscillator',TA+'chaikin-oscillator','3/10 EMA difference of the accumulation/distribution line crosses zero.'),
    'percent_b_money_flow':('Percent B Money Flow',STRATEGIES+'percent-b-money-flow','20/2 Percent B above 0.80 and MFI(10) above 80. Close when Percent B below 0.20 and MFI below 20.'),
}


def up(a,b=0):
    gap=a-b
    return (gap>0)&(gap.shift(1)<=0)


def down(a,b=0):
    return up(-a,-b)


def encode(enter,exit):
    return pd.Series(np.select([exit.fillna(False),enter.fillna(False)],[-1,1],default=0),index=enter.index)


def streak(changes):
    current=0
    streaks=[]
    for value in changes:
        sign=1 if value>0 else -1 if value<0 else 0
        current=(current+sign if current*sign>0 else sign) if sign else 0
        streaks.append(current)
    return pd.Series(streaks,index=changes.index,dtype=float)


def calendar_signals(index,close):
    days=pd.Index(index.tz_convert('America/New_York').date)
    sessions=get_calendar('NYSE').schedule(str(days[0]),str(days[-1]+pd.Timedelta(days=40))).index
    date_index=pd.Index(sessions.date)
    months=pd.Series(sessions.to_period('M'),index=date_index)
    last=(months!=months.shift(-1)).to_numpy()
    month_ends=pd.Series(last,index=date_index).reindex(days).fillna(False).to_numpy(dtype=bool)
    last_closes=close[month_ends]
    change=last_closes.pct_change(12,fill_method=None).reindex(index)
    trend=encode(change>0,change<0)
    day_number=months.groupby(months).cumcount().add(1)
    enter_dates=set(date_index[p-1] for p in np.flatnonzero(last) if p>0)
    exit_dates=set(date_index[day_number.to_numpy()==3])
    turn=encode(pd.Series(days.isin(enter_dates),index=index),pd.Series(days.isin(exit_dates),index=index))
    return trend,turn


def signals(bars):
    df=pd.DataFrame(bars).set_index(pd.to_datetime([b['timestamp'] for b in bars],utc=True))
    o,h,l,c,v=(df[key].astype(float) for key in ('open','high','low','close','volume'))
    store={}
    def add(name,enter,exit):
        store['study_'+name]=encode(enter,exit)
    sma=lambda series,n:series.rolling(n,min_periods=n).mean()
    ema=lambda series,n:ta.ema(series,length=n,talib=False)
    rsi=lambda series,n:ta.rsi(series,length=n,talib=False)
    rolling_high=lambda n:h.rolling(n,min_periods=n).max()
    rolling_low=lambda n:l.rolling(n,min_periods=n).min()
    midrange=lambda n:(rolling_high(n)+rolling_low(n))/2
    floor=(h-l).replace(0,np.nan)
    ibs=(c-l)/floor
    add('internal_bar_strength',ibs<.2,ibs>.8)
    trend200=sma(c,200)
    add('connors_rsi2',(c>trend200)&(rsi(c,2)<5),c>sma(c,5))
    ranks=c.pct_change(fill_method=None).rolling(101).apply(lambda a:100*np.count_nonzero(a[:-1]<a[-1])/100,raw=True)
    crsi=(rsi(c,3)+rsi(streak(c.diff()),2)+ranks)/3
    add('connors_rsi',(c>trend200)&down(crsi,10),crsi>90)
    kc=ema(c,20)
    atr=ta.atr(h,l,c,length=10,mamode='rma',talib=False)
    add('keltner_breakout',up(c,kc+2*atr),down(c,kc-2*atr))
    adx=ta.adx(h,l,c,length=14,talib=False)
    strength,positive,negative=(adx.iloc[:,i] for i in range(3))
    add('adx_trend',(strength>=25)&(positive>negative),negative>positive)
    aroon=ta.aroon(h,l,length=25,talib=False)
    aroon_down,aroon_up=(aroon.iloc[:,i] for i in range(2))
    add('aroon_trend',up(aroon_up,aroon_down),down(aroon_up,aroon_down))
    conversion,base=midrange(9),midrange(26)
    cloud=pd.concat([((conversion+base)/2).shift(26),midrange(52).shift(26)],axis=1)
    add('ichimoku_cloud',(c>cloud.max(axis=1,skipna=False))&(conversion>base),
        down(conversion,base)|(c<cloud.min(axis=1,skipna=False)))
    sar=ta.psar(h,l,c,af0=.02,af=.02,max_af=.2,talib=False)
    sar_up=sar.iloc[:,0].notna()
    add('parabolic_sar',sar_up&~sar_up.shift(1,fill_value=False),~sar_up&sar_up.shift(1,fill_value=False))
    roc=c.pct_change(10,fill_method=None)
    add('rate_of_change',up(roc),down(roc))
    high14,low14=rolling_high(14),rolling_low(14)
    wr=-100*(high14-c)/(high14-low14).replace(0,np.nan)
    add('williams_r',up(wr,-80),down(wr,-20))
    slow_k=sma(wr+100,3)
    slow_d=sma(slow_k,3)
    add('stochastic_reversion',up(slow_k,slow_d)&(slow_d<20),down(slow_k,slow_d)&(slow_d>80))
    cci=ta.cci(h,l,c,length=20,talib=False)
    add('cci_reversion',up(cci,-100),down(cci,100))
    basis=sma(c,20)
    std=c.rolling(20,min_periods=20).std(ddof=0)
    upper,lower=basis+2*std,basis-2*std
    z=(c-basis)/std.replace(0,np.nan)
    add('zscore_reentry',up(z,-2),up(z))
    typical=(h+l+c)/3
    center=sma(typical,20)
    original_kc=sma(h-l,20)
    squeeze=(upper<center+1.5*original_kc)&(lower>center-1.5*original_kc)
    momentum=ta.linreg(c-(midrange(20)+basis)/2,length=20)
    fading=momentum.diff()<0
    add('bollinger_squeeze',squeeze.shift(1,fill_value=False)&~squeeze&(momentum>0)&(momentum.diff()>0),
        fading&fading.shift(1,fill_value=False))
    money=((2*c-h-l)/floor).fillna(0)*v
    cmf=money.rolling(20).sum()/v.rolling(20).sum().replace(0,np.nan)
    add('chaikin_money_flow',up(cmf,.05),down(cmf,-.05))
    mfi=ta.mfi(h,l,c,v,length=14,talib=False)
    add('money_flow_index',up(mfi,20),down(mfi,80))
    store['study_time_series_momentum'],store['study_turn_of_month']=calendar_signals(df.index,c)
    ha_close=(o+h+l+c)/4
    ha_open=pd.Series(index=df.index,dtype=float)
    ha_open.iloc[0]=(o.iloc[0]+c.iloc[0])/2
    for i in range(1,len(ha_open)):
        ha_open.iloc[i]=(ha_open.iloc[i-1]+ha_close.iloc[i-1])/2
    red=ha_open>ha_close
    green=ha_open<ha_close
    body=(ha_open-ha_close).abs()
    add('heikin_ashi_reversal',red&(ha_open>=h)&(body>body.shift(1))&red.shift(1,fill_value=False),
        green&(ha_open<=l)&green.shift(1,fill_value=False))
    median_price=(h+l)/2
    ao=sma(median_price,5)-sma(median_price,34)
    add('awesome_saucer',(ao>0)&(ao.shift(2)>ao.shift(1))&(ao>ao.shift(1))&(ao.shift(1)>0),
        (ao<0)&(ao.shift(2)<ao.shift(1))&(ao<ao.shift(1))&(ao.shift(1)<0))
    add('awesome_zero',up(ao),down(ao))
    vortex=ta.vortex(h,l,c,length=14)
    plus_v,minus_v=(vortex.iloc[:,i] for i in range(2))
    add('vortex_trend',up(plus_v,minus_v),down(plus_v,minus_v))
    change=c.diff()
    tsi=ema(ema(change,25),13)/ema(ema(change.abs(),25),13).replace(0,np.nan)
    add('tsi_centerline',up(tsi),down(tsi))
    trix=ema(ema(ema(c,15),15),15).pct_change(fill_method=None)
    trix_signal=ema(trix,9)
    add('trix_signal',up(trix,trix_signal),down(trix,trix_signal))
    slow=ema(c,26)
    ppo=(ema(c,12)-slow)/slow
    ppo_signal=ema(ppo,9)
    add('ppo_signal',up(ppo,ppo_signal),down(ppo,ppo_signal))
    add('sma200_trend',up(c,trend200),down(c,trend200))
    add('bollinger_breakout',up(c,upper),down(c,lower))
    cmo=100*change.rolling(20,min_periods=20).sum()/change.abs().rolling(20,min_periods=20).sum().replace(0,np.nan)
    add('chande_reversion',up(cmo,-50),down(cmo,50))
    adl=money.cumsum()
    chaikin=ema(adl,3)-ema(adl,10)
    add('chaikin_oscillator',up(chaikin),down(chaikin))
    pct_b=(c-lower)/(upper-lower).replace(0,np.nan)
    mfi10=ta.mfi(h,l,c,v,length=10,talib=False)
    add('percent_b_money_flow',(pct_b>.8)&(mfi10>80),(pct_b<.2)&(mfi10<20))
    assert set(store)=={'study_'+name for name in CATALOG}
    return store


def candidates():
    def rule(key,comparison):
        return dict(indicator='study_'+key,comparison=comparison,level=0.0)
    return dict(compatible=[
        dict(id=key,title=title,engine='custom_indicator',source=source,settingsNote=note,
             rules=dict(entry={'rules':[rule(key,'above')]},exit={'rules':[rule(key,'below')]}))
        for key,(title,source,note) in CATALOG.items()],
        alreadyCovered=[dict(request='On-Balance Volume',existing='volume_trend')],
        separate=[dict(request='Dual Thrust',reason='Referenced execution requires intraday opening prices and subsequent crossings.',
                       source=GIT+'Dual%20Thrust%20backtest.py'),
                  dict(request='Pairs, options, London Breakout, portfolio strategies',reason='Additional assets or intraday execution are required.')],
        interpretation='Single-asset long/cash implementations. Signals use completed daily bars and the existing next-session execution.')


if __name__=='__main__':
    (ROOT/'strategy-candidates.json').write_text(json.dumps(candidates(),indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

