# Entity: Trading
# Relationship: Selects trend and momentum hosts using only development records and preserves the chosen account's original dated observations.
from swing_alignment import records,ROOT,read_gzip,export,HOLDOUT,aligned
from collections import Counter,defaultdict
from datetime import datetime
from math import isclose
from statistics import median
# Reviewed trend, breakout, trend-following and momentum rules from the strategy inventory.
TREND=frozenset("""adx_trend alvarez_low_hv_trend aroon_trend black_swingline bollinger_breakout
calhoun_vwma_cross chandelier_close_flip channel_20_10 compressed_channel_break daily_weekly_rsi_agreement
darvas_closing_box displaced_ma_ribbon donchian_breakout dual_thrust_close ehlers_correlation_trend
ehlers_instantaneous_trendline ehlers_mama_fama ehlers_reverse_ema ehlers_trendflex_cross elder_impulse
ema_crossover full_gap_persistence ichimoku_cloud kaufman_gap_momentum kaufman_wide_range keltner_breakout
leavitt_convolution_acceleration macd_trend parabolic_sar pendergast_high_low_channel ppo_signal
rate_of_change rich_simple_trend_channel sma200_trend sma_crossover sma_percent_band supertrend_long
ta4j_macdv_momentum ta4j_moving_momentum time_series_momentum trix_signal tsi_centerline
vcp_closing_breakout volume_trend vortex_trend weinstein_weekly_breakout""".split())

def hosts():
    performance={r['annual_receipt_id']:r for r in records('baseline-annual-results.csv')}
    qualified=defaultdict(list)
    for r in records('swing-direction.csv'):
        if r['bot'] not in TREND:continue
        p=performance[r['receipt']]
        if (int(r['development_five_day_samples'])<30 or float(r['development_lift'] or 0)<=0 or
            float(p['development_pnl'] or 0)<=0 or int(p['development_closed_trades'] or 0)<1):continue
        qualified[r['ticker']].append(dict(ticker=r['ticker'],bot=r['bot'],receipt=r['receipt'],
            study=p['annual_study_id'],cadence=p['cadence'],days=int(r['development_five_day_samples']),
            lift=float(r['development_lift']),development_net=float(p['development_pnl']),
            peak=float(p['development_peak_committed'])))
    return {t:sorted(rows,key=lambda x:(-x['lift'],-x['days'],x['bot'])) for t,rows in qualified.items()}
def select_hosts(project,deck,card):
    from app.python_models.postgres import connect_postgres
    from session_inputs import write_gzip
    qualified=hosts()
    options=[dict(r,selected=i==0) for rows in qualified.values() for i,r in enumerate(rows)]
    export('swing-host-candidates.csv',options)
    chosen=[]
    with connect_postgres() as db:
        for ticker,candidates in sorted(qualified.items()):
            r=candidates[0]
            row=db.execute("""select e->'fills',e->'equity',e->'metrics'->>'pnl',data_provenance#>>'{strategy,startingCapital}',e->'decisions'
                from ag_catalog.trading_lifecycle_runs cross join lateral jsonb_array_elements(lifecycle_events) e
                where project_id=%s and deck_id=%s and card_id=%s and lifecycle_run_id=%s and e->>'id'=%s
                and e#>>'{genome,genes,baseBot}'=%s and data_provenance#>>'{definition,ticker}'=%s
                and status='completed' and e->>'status'='completed' and data_provenance#>>'{definition,periodMode}'='bot_only'""",
                (project,deck,card,r['study'],r['receipt'],r['bot'],ticker)).fetchone()
            assert row and len(row[1])==250
            fills,equity,pnl,capital,decisions=row
            assert isclose(float(capital)+float(pnl),equity[-1]['equity'],abs_tol=.005)
            assert all(not d.get('consumed') for d in decisions)
            evidence=read_gzip(ROOT/ticker/'swing-observations.json.gz')[r['receipt']]
            support=aligned(evidence)
            assert len(decisions)==len(support)
            summary=dict(**r,validation_long=sum(support[d] for d in support if d>=HOLDOUT))
            chosen.append(summary)
            write_gzip(ROOT/ticker/'host-evidence.json.gz',dict(**summary,initial=float(capital),fills=fills,
                equity=equity,support=support,decisions=[{k:d.get(k) for k in ('session','cutoff','action','positionDirection','stop')} for d in decisions]))
            print(ticker,r['bot'],summary['validation_long'],flush=True)
    export('swing-hosts.csv',chosen)

if __name__=='__main__':
    import sys
    select_hosts(*sys.argv[1:])
