"""Render actual saved forecast comparisons, including every development failure."""
# Entity: Trading
# Relationship: Produces research figures from immutable Kronos and Chronos outputs with actual candles and existing Supertrend computations, without modifying Trader UI or predictions.

import importlib.util
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np

spec=importlib.util.spec_from_file_location('study',Path(__file__).with_name('trading-forecast-study.py'))
study=importlib.util.module_from_spec(spec);spec.loader.exec_module(study)
from app.python_models.trading_chart_context import supertrend

OUT=study.ROOT/'outputs/trader-kronos-study-2026-11-15'
plt.rcParams.update({'figure.facecolor':'#07161b','axes.facecolor':'#07161b','axes.edgecolor':'#36515b',
    'axes.labelcolor':'#c7d8df','xtick.color':'#a9bec7','ytick.color':'#a9bec7','text.color':'#e6eff2',
    'grid.color':'#23404a','font.size':9,'savefig.facecolor':'#07161b'})


def candles(ax,rows,positions,predicted=False):
    for x,b in zip(positions,rows):
        color=('#6ec5cc' if b['close']>=b['open'] else '#e5ad36') if predicted else ('#26a65b' if b['close']>=b['open'] else '#ef5350')
        width=.52
        ax.vlines(x,b['low'],b['high'],color=color,lw=.7,alpha=.65 if predicted else .9)
        ax.add_patch(Rectangle((x-width/2,min(b['open'],b['close'])),width,max(abs(b['close']-b['open']),1e-6),
            facecolor=color,edgecolor=color,lw=.7,alpha=.22 if predicted else .75))


def draw(ax,trial):
    record=trial['record']; history=trial['indicatorHistory']; actual=trial['actual']; h=len(actual); shown=history[-8:]
    xhist=np.arange(-len(shown)+1,1); future=np.arange(1,h+1)
    candles(ax,shown,xhist);candles(ax,actual,future)
    chart=record.get('chart',{}); predicted=chart.get('candles',[])
    if predicted:
        candles(ax,predicted,future,True)
        ax.plot(np.r_[0,future],[history[-1]['close'],*[s['mean'] for s in chart['steps']]],color='white',lw=1.65,label='Kronos mean')
    bp=OUT/'bolt'/f'{trial["symbol"]}-{trial["window"]}.json'
    if bp.exists():
        bolt=study.read(bp)
        if bolt['status']=='available': ax.plot(np.r_[0,future],[history[-1]['close'],*bolt['median']],color='#8ad9ec',ls=':',lw=1.7,label='Chronos median')
    actual_st=supertrend(history,forecast_rows=actual); pred_st=supertrend(history,forecast_rows=predicted)
    for points,xs,dashed in [(actual_st['points'][-len(shown):]+actual_st['projection'],np.r_[xhist,future],False),
                             (pred_st.get('projection',[]),future,True)]:
        for i in range(1,len(points)):
            if points[i]['direction']!=points[i-1]['direction']: continue
            color='#6ec5cc' if points[i]['direction']=='up' else '#e5ad36'
            ax.plot(xs[i-1:i+1],[points[i-1]['value'],points[i]['value']],color=color,lw=.85,ls='--' if dashed else '-',alpha=.8)
    ax.axvline(.5,color='#b8c7cd',lw=.8,ls='--');ax.grid(alpha=.45)
    labels=shown+actual;positions=list(xhist)+list(future)
    step=max(1,len(labels)//5); indices=list(range(0,len(labels),step))
    ax.set_xticks([positions[i] for i in indices],[labels[i]['timestamp'][:10] for i in indices],fontsize=7)
    m=trial['metrics']; v=m.get('valid') or {};q=m['quality']
    expected='n/a' if not v else f"{v['terminalReturnPercent']:+.2f}%"
    realized='n/a' if not v else f"{v['actualReturnPercent']:+.2f}%"
    ax.set_title(f"{trial['window']}   actual {realized} / Kronos {expected}\n{q['validPaths']}/{q['requestedPaths']} valid paths · {'fit passes' if m['strictAccepted'] else 'fit fails'}",loc='left',fontsize=9)
    ax.set_xlim(xhist[0]-1,h+1)


def main():
    rows=[study.read(p) for p in (OUT/'trials').glob('*.json')]
    fixed=[r for r in rows if r['arm']=='fixed' and r['split']=='development' and r['configuration']['model_variant']=='small' and r.get('actual')]
    directory=OUT/'figures';directory.mkdir(exist_ok=True)
    index=['# Saved model comparisons','',
        'All ten fixed-setting development windows per market/timeframe. Actual green/red OHLC; faint blue/amber Kronos OHLC; white Kronos valid-cohort mean; dotted pale-blue Chronos median. Supertrend actual is solid blue/amber, Kronos projection dashed. No forecast is shifted to fit.','']
    for tf in study.FRAMES:
        for symbol in study.SYMBOLS:
            cases=sorted([r for r in fixed if r['symbol']==symbol and r['timeframe']==tf],key=lambda r:r['window'])
            fig,axes=plt.subplots(5,2,figsize=(16,17),layout='constrained')
            for ax,r in zip(axes.flat,cases):draw(ax,r)
            for ax in list(axes.flat)[len(cases):]:ax.set_visible(False)
            fig.suptitle(f'{symbol} {tf} — Kronos + Chronos-Bolt + Supertrend\nHistorical evaluation, not live predictions. Every fixed development window included.',fontsize=15)
            file=directory/f'{symbol}-{tf}.png';fig.savefig(file,dpi=115);plt.close(fig)
            index.extend([f'## {symbol} {tf}','',f'![{symbol} {tf}]({file.as_posix()})',''])
            print(f'Figure {symbol} {tf}',flush=True)
    examples=['6a558d3c011cd6680b2fad0e390a305364003d986e160de93197af3149bac695','79b729669d692a73a861092441f3f1bc70de7b2a724318ce918ae5d8efb9c81c']
    fig,axes=plt.subplots(1,2,figsize=(16,5.5),layout='constrained')
    for ax,key in zip(axes,examples):draw(ax,next(r for r in fixed if r['case']==key))
    fig.suptitle('JPM 1H — same settings, adjacent windows: failure and useful directional fit\nWhite: Kronos mean · Dotted pale blue: Chronos median · Solid/dashed blue–amber: actual/projected Supertrend',fontsize=13)
    fig.savefig(directory/'JPM-adjacent-comparison.png',dpi=130);plt.close(fig)
    (OUT/'VisualComparisons.md').write_text('\n'.join(index),encoding='utf-8')


if __name__=='__main__':main()
