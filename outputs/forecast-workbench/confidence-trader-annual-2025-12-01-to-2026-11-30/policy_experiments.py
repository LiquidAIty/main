# Entity: Trading
# Relationship: Tests alternative use of saved Counts and economic calibration through the annual LumiBot replay.

import hashlib
import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import asdict, replace
from datetime import date, timedelta
from statistics import median

import annual_replay as annual
from annual_ablation import ROOT, SCOPE, load, save
from research_evidence import MarketEvidence, history_groups, iso, weighted_groups
from app.python_models import workbench_bots
from app.python_models.quant_study_policy import CountStudyPolicy


DONCHIAN_EXIT_MODES = ('donchian_close', 'count_donchian_close', 'count_chronos_donchian')
DONCHIAN_EXIT_LENGTH = 20
KRONOS_EXIT_MODES = ('kronos_future_count', 'kronos_terminal_break', 'kronos_path_agreement')
REVERSE_PYRAMID_MODES = ('two_negative', 'both_adverse')


class Policy(CountStudyPolicy):
    def active(self, *unused):
        return super().active(SCOPE['models'], SCOPE['volatilityModels'])

    @property
    def key(self):
        return stable_id(self.effective())


def stable_id(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:24]


def donchian_exit_context(bars):
    context={}
    for i in range(DONCHIAN_EXIT_LENGTH,len(bars)):
        bar=bars[i]
        preceding=bars[i-DONCHIAN_EXIT_LENGTH:i]
        context[iso(bar['availableAfter'])]=dict(close=bar['close'],
            lower=min(b['low'] for b in preceding),upper=max(b['high'] for b in preceding),
            referenceThrough=iso(preceding[-1]['availableAfter']))
    return context


def saved_chronos_medians(ticker, bars):
    targets={iso(bar['availableAfter']):next_bar for bar,next_bar in zip(bars,bars[1:])}
    medians={}
    with (ROOT/'forecasts'/f'{ticker}-chronos2.sequence.jsonl').open(encoding='utf-8') as stream:
        for row in map(json.loads,stream):
            at=iso(row['cutoff'])
            target=targets.get(at)
            if not target or row['status']!='complete' or row.get('horizon')!=1:
                continue
            issued=iso(row['issuedAt'])
            if (at in medians or issued!=at or iso(row['targets'][0])!=iso(target['timestamp'])
                    or iso(row['targetAvailability'][0])!=iso(target['availableAfter'])
                    or issued>=iso(target['timestamp'])):
                raise ValueError(f'Incompatible saved Chronos-2 evidence at {ticker}/{at}')
            native=row['native']['detail']['nativeOutput']
            q10,q50,q90=(native['quantiles'][level][0] for level in ('0.1','0.5','0.9'))
            if not all(math.isfinite(q) for q in (q10,q50,q90)) or not 0<q10<=q50<=q90:
                raise ValueError(f'Invalid saved Chronos-2 quantiles at {ticker}/{at}')
            medians[at]=dict(median=q50,issuedAt=issued,target=iso(target['timestamp']),
                             resolvesAt=iso(target['availableAfter']),revision=row['modelRecipe']['modelRevision'])
    return medians


def donchian_exit_decision(rule, at, side, channel, directional, forecast):
    immediate=side*directional if directional is not None else None
    predicted=rule=='count_chronos_donchian'
    price=forecast.get('median') if predicted else channel.get('close')
    boundary=channel.get('lower' if side>0 else 'upper')
    price_signal=side*(price-boundary)<0 if price is not None and boundary is not None else None
    votes={'price':price_signal}
    if rule!='donchian_close':
        votes['count']=immediate<0 if immediate is not None and math.isfinite(immediate) else None
    missing=[key for key,value in votes.items() if value is None]
    return dict(rule=rule,phase='evaluation',cutoff=at,position='long' if side>0 else 'short',
                immediateCount=immediate,lookback=DONCHIAN_EXIT_LENGTH,channel=channel,boundary=boundary,
                forecast=forecast if predicted else None,votes=votes,missing=missing,
                score=None if missing else sum(votes.values()),triggered=not missing and all(votes.values()))


def saved_kronos_exits(ticker,bars):
    from app.python_models.frogtrader_agreement import kronos_count_path, kronos_future_directions

    target_by_cutoff={iso(a['availableAfter']):b for a,b in zip(bars,bars[1:])}
    component='kronos-mini.ohlc'
    criterion=SCOPE['fitSettings'][component]
    horizon=criterion['countPathHorizon']
    decay=criterion['countPathDecay']
    contributions=defaultdict(dict)
    database=ROOT/'annual-research.sqlite'
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as source:
        source.row_factory=sqlite3.Row
        for row in source.execute('SELECT cutoff,lead,vote,fit,value FROM contribution '
                                  'WHERE ticker=? AND model=? AND lead BETWEEN 2 AND ?',(ticker,component,horizon)):
            contributions[iso(row['cutoff'])][row['lead']]=dict(row)
    forecasts={}
    with (ROOT/'forecasts'/f'{ticker}-{component}.jsonl').open(encoding='utf-8') as stream:
        for row in map(json.loads,stream):
            at=iso(row['cutoff'])
            target=target_by_cutoff.get(at)
            if not target or row['status']!='complete':
                continue
            path=kronos_count_path(row,horizon)
            if not path:
                continue
            issued=iso(row['issuedAt'])
            if at in forecasts or issued!=at or iso(path[0]['target'])!=iso(target['timestamp']):
                raise ValueError(f'Incompatible saved Kronos path at {ticker}/{at}')
            terms=[]
            for lead,_,step,vote in kronos_future_directions(path):
                term=contributions[at].get(lead)
                if term and term['fit'] is not None:
                    weight=decay**(lead-1)
                    assert term['vote']==vote and math.isclose(term['value'],weight*vote*term['fit'],abs_tol=1e-9)
                    terms.append(dict(lead=lead,vote=vote,fitness=term['fit'],distanceWeight=weight,
                                      contribution=term['value'],target=step['target']))
            forecasts[at]=dict(issuedAt=issued,terminal=path[-1]['close'],terminalTarget=path[-1]['target'],
                               futureTerms=terms,futureCount=math.fsum(x['contribution'] for x in terms) if terms else None)
    return forecasts


def kronos_exit_decision(rule,at,side,channel,forecast):
    future=forecast.get('futureCount')
    terminal=forecast.get('terminal')
    boundary=channel.get('lower' if side>0 else 'upper')
    relative=side*future if future is not None else None
    votes={}
    if rule!='kronos_terminal_break':
        votes['futureCount']=relative<0 if relative is not None else None
    if rule!='kronos_future_count':
        votes['terminal']=side*(terminal-boundary)<0 if terminal is not None and boundary is not None else None
    missing=[key for key,value in votes.items() if value is None]
    return dict(rule=rule,phase='evaluation',cutoff=at,position='long' if side>0 else 'short',
                relativeFutureCount=relative,channel=channel,boundary=boundary,forecast=forecast,
                votes=votes,missing=missing,score=None if missing else sum(votes.values()),
                triggered=not missing and all(votes.values()))


def economic_threshold(rows, action, history, weighting, ranking, target, cutoff, frozen, coverage=None,
                       *, window=30, half_life=15):
    at=min(cutoff,frozen) if frozen else cutoff
    unique={}
    for row in rows:
        if not row.get('resolvedAt') or row.get('count') is None: continue
        maturity,origin=iso(row['resolvedAt']),iso(row['cutoff'])
        if not origin<maturity<=at or (row['count']>=0 if action=='exit' else row['count']<=0): continue
        if not math.isfinite(row['count']) or not math.isfinite(row['benefit']): continue
        unique.setdefault((row['episode'],origin),(maturity,origin,row['episode'],row['count'],row['benefit']))
    groups=history_groups(sorted(unique.values()),history,target,at,coverage,window=window)
    weighted=weighted_groups(groups,half_life if weighting=='decay' else None)
    evidence=sorted((origin,episode,count,benefit,weight) for (_,origin,episode,count,benefit),weight in weighted)
    result=dict(value=None,status='unsupported',score=None,decisionSteps=len(evidence),eligible=len(evidence))
    best=0.; candidates=[]
    for candidate in sorted({r[2] for r in evidence},reverse=action!='exit'):
        first={}
        for _,episode,count,benefit,weight in evidence:
            if (count<=candidate if action=='exit' else count>=candidate):
                first.setdefault(episode,benefit*weight)
        if len(first)<2:
            candidates.append((candidate,len(first),None,None)); continue
        score=math.fsum(first.values())
        strongest=max(first,key=first.get)
        residual=math.fsum(value for episode,value in first.items() if episode!=strongest)
        candidates.append((candidate,len(first),score,residual))
        if score<=0 or (action=='exit' and ranking!='plain' and residual<=0): continue
        objective=residual if ranking=='robust' else score
        if objective>best:
            best=objective
            result.update(value=candidate,status='calibrated',score=score,positions=len(first),scoreWithoutBestPosition=residual)
    result['candidates']=candidates
    return result


def compact_readings(ticker, *, write_cache=True):
    cache=ROOT/'optimization'/'count-history'/f'{ticker}.json.gz'
    if cache.exists(): return load(cache)['rows']
    primary=annual.baseline.read(f'{ticker}-251-session-results.json')
    if primary.get('kronosConfiguration')!='K2': raise ValueError('Require the corrected unified reference.')
    risk=annual.baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows']
    result={}
    risk={iso(k):v for k,v in risk.items()}
    for origin,g in primary['counts'].items():
        at=iso(origin); r=risk[at]; measured=r['models']; den=0.; ratios=[]
        raw=None
        if r['volatilityCount'] is not None:
            den=math.fsum(measured[m]['fit']['fitFactor'] for m in SCOPE['volatilityModels'])
            raw=math.fsum(measured[m]['forecastVote']*measured[m]['fit']['fitFactor'] for m in SCOPE['volatilityModels'])
            ratios=[(measured[m]['forecastRisk']['referenceVariance']/measured[m]['forecast'])*measured[m]['fit']['fitFactor']
                    for m in SCOPE['volatilityModels'] if measured[m]['forecast']>0 and measured[m]['forecastRisk']['referenceVariance']>0]
        compact_vol={m:{'status':e['status'],'forecastVote':e.get('forecastVote'),'fit':{'fitFactor':(e.get('fit') or {}).get('fitFactor')},
                        'forecast':e.get('forecast'),'forecastRisk':{'referenceVariance':(e.get('forecastRisk') or {}).get('referenceVariance')}}
                     for m,e in measured.items()}
        result[at]=dict(d=g['directionalCount'],s=g['investmentCount'],n=g['participating'],raw=raw,norm=r['volatilityCount'],
            varRatio=math.fsum(ratios)/den if den and len(ratios)==len(SCOPE['volatilityModels']) else None,
            votes=[(v['component'],v['contribution']) for v in g['votes']],later=g['kronosFutureContribution'],vol=compact_vol)
    assert len(result)==len(SCOPE['scoredSessions'])
    if write_cache: save(cache,dict(ticker=ticker,source=f'{ticker}-251-session-results.json',projection='K2',rows=result))
    return result


def ticker_setup(ticker, *, write_cache=True, bot_only=False):
    global TICKER, BARS, BASES, VALUES, RAW, CAL, ECOVER, ARCHIVED, CANDLE_VOLATILITY
    TICKER=ticker
    BARS=annual.replay.data[ticker]['rows']
    BASES=annual.baseline.read(f'{ticker}-baseline.json')['bots']
    RAW={} if bot_only else compact_readings(ticker, write_cache=write_cache)
    VALUES={}; CAL=None; ARCHIVED=None
    CANDLE_VOLATILITY=None
    ECOVER=set(SCOPE['scoredSessions'])
    annual.baseline.enable_study_signals(BARS)


def bind_study_market(ticker,bars,sessions,evidence,volatility_models):
    global TICKER, BARS, BASES, VALUES, RAW, CAL, ECOVER, ARCHIVED, CANDLE_VOLATILITY
    TICKER=ticker; BARS=bars; BASES={}; RAW={}; VALUES={}; ARCHIVED=None; CANDLE_VOLATILITY=None
    ECOVER=set(sessions)
    CAL=MarketEvidence(ticker,source=evidence,first_session=evidence.get('fitFirstSession',sessions[0]),
                       volatility_models=volatility_models)
    annual.replay.data[ticker]=dict(rows=bars)
    annual.baseline.enable_study_signals(BARS)


def price_coverage(lo,hi,extra=()):
    days=[b['session'] for b in BARS if lo.isoformat()<=b['session']<hi.isoformat()]
    return bool(days) and all(day in ECOVER or day in extra for day in days)


def compatible_prior(config, policy, training):
    """Admit recorded older cash-flow observations only when the original position policy and eligibility match."""
    global ARCHIVED
    if (config['bot'] not in SCOPE['originalBotRoster'] or policy.entry!='original' or policy.omit
            or policy.kronos!='K2' or policy.directional_fit!='R30' or policy.directional_weight!='decay'
            or policy.fit_window!=30 or policy.half_life!=15
            or policy.fitness_decay_unit!='observations' or policy.fitness_latest_share!='normalized'):
        return training
    source=ROOT.parent/'anniversary-count-study'/f'{TICKER}-61-session-results.json'
    if ARCHIVED is None:
        old=load(source)
        ARCHIVED=dict(counts={iso(k):v for k,v in old['counts'].items()},training=old['thresholdTraining'],
                      initial=old['initialization'],settings={k:v['base']['settings'] for k,v in old['bots'].items()})
    name=config['bot']+'/long'
    if name not in ARCHIVED['training'] or ARCHIVED['settings'][name]!=config['settings'] or config.get('allocation') is not None: return training
    if not ARCHIVED['initial'].get(name,{}).get('priorMarketOrigins'): return training
    days=[(iso(a['availableAfter']),b['session']) for a,b in zip(BARS,BARS[1:]) if b['session'].startswith('2025-11')]
    if not days or any(at not in ARCHIVED['counts'] for at,_ in days): return training
    training=dict(training,coverage=dict(training.get('coverage',{})))
    for action in ('exit','pyramid'):
        if action=='pyramid' and policy.target!='direction': continue
        if action=='exit' and policy.authorization!='original': continue
        agrees=True
        for at,_ in days:
            group=ARCHIVED['counts'][at]
            current,unified=group.get('directionalCount'),group.get('investmentCount')
            if current is None or unified is None or ((current<0)!=(unified<0) if action=='exit' else (current>0)!=(unified>0)):
                agrees=False;break
        if not agrees: continue
        earlier=[]
        for r in ARCHIVED['training'][name][action]:
            at=iso(r['cutoff'])
            if r['resolvedAt'][:10]>='2025-12-01' or at not in ARCHIVED['counts']: continue
            group=ARCHIVED['counts'][at]; old=group.get('directionalCount' if action=='exit' else 'investmentCount')
            if old!=r['count'] or group.get('investmentCount') is None: continue
            earlier.append(dict(r,episode='archive/'+r['episode'],count=group['investmentCount']))
        training[action]=earlier+training[action]
        training['coverage'][action]=[day for _,day in days]
    return training


def scores(policy, freeze=None):
    global CAL
    key=(policy.kronos,policy.directional_fit,policy.volatility_fit,policy.directional_weight,policy.volatility_weight,
         policy.signal,tuple(sorted(policy.omit)),freeze,policy.fit_window,policy.half_life,
         policy.fitness_decay_unit,policy.fitness_latest_share)
    if key in VALUES: return VALUES[key]
    variation=(policy.fit_window!=30 or policy.half_life!=15 or policy.fitness_decay_unit!='observations'
               or policy.fitness_latest_share!='normalized')
    vary_d=variation or freeze is not None or policy.directional_fit!='R30' or policy.directional_weight!='decay'
    vary_v=variation or freeze is not None or policy.volatility_fit!='R30' or policy.volatility_weight!='decay' or policy.signal!='change'
    if vary_d or vary_v or (CAL is not None and CAL.generated):
        if CAL is None: CAL=MarketEvidence(TICKER)
        other=CAL.scores(policy.directional_fit,policy.volatility_fit,policy.directional_weight,policy.volatility_weight,
                         policy.signal,policy.omit,policy.kronos,freeze,policy.fit_window,policy.half_life,
                         unit=policy.fitness_decay_unit,latest_share=1/3 if policy.fitness_latest_share=='one_third' else None)
    else: other={}
    if CAL is not None and CAL.generated:
        VALUES[key]=other
        return other
    result={}
    for at,row in other.items():
        if at not in RAW and at[:10] < SCOPE['scoredSessions'][0]:
            result[at]=row
    omitted=set(policy.omit)
    for at,row in RAW.items():
        votes=[v for m,v in row['votes'] if m not in omitted]
        near=math.fsum(votes) if votes else None
        later=0. if policy.kronos=='K1' or 'kronos-mini.ohlc' in omitted else row['later']
        total=math.fsum((near or 0.,later)) if votes or later else None
        d=near if policy.kronos=='K3' else total
        v,n,ratio=row['raw'],row['norm'],row['varRatio']
        if omitted.intersection(SCOPE['volatilityModels']):
            selected=[row['vol'][m] for m in SCOPE['volatilityModels'] if m not in omitted]
            den=math.fsum(e['fit']['fitFactor'] for e in selected) if selected and all(
                e['status']=='complete' and e['fit'].get('fitFactor') is not None for e in selected) else 0.
            v=math.fsum(e['forecastVote']*e['fit']['fitFactor'] for e in selected) if den else None
            n=v/den if den else None
            ratio=math.fsum(e['forecastRisk']['referenceVariance']/e['forecast']*e['fit']['fitFactor'] for e in selected)/den if den and all(e['forecast']>0 for e in selected) else None
        alt=other.get(at,{})
        result[at]=dict(d=alt.get('d') if vary_d else d,s=alt.get('s') if vary_d else total,
                        n=alt.get('n',0) if vary_d else len(votes),raw=alt.get('raw') if vary_v else v,
                        norm=alt.get('norm') if vary_v else n,varRatio=alt.get('varRatio') if vary_v else ratio)
    if len(VALUES)>=20: VALUES.pop(next(iter(VALUES)))
    VALUES[key]=result
    return result


def end_after(day):
    return (date.fromisoformat(day)+timedelta(days=1)).isoformat()


def candle_volatility(bars):
    """Log-ratio of a trailing median to the current completed-candle ATR fraction."""
    ranges=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close']))
            for a,b in zip(bars,bars[1:])]
    fractions=[math.fsum(ranges[i-19:i+1])/20/bars[i+1]['close'] for i in range(19,len(ranges))]
    result={}
    for i in range(20,len(fractions)):
        reference=median(fractions[i-20:i])
        current=fractions[i]
        if min(reference,current)>0:
            result[iso(bars[i+20]['availableAfter'])]=max(-1.,min(1.,math.log2(reference/current)))
    return result


def portfolio_inputs(ticker,config,policy,weight,*,freeze=None,market=None):
    """Bind saved, symbol-local raw Count evidence before the shared account starts."""
    from candidates import signals
    from app.python_models.quant_study_policy import EXECUTED_OPENING, volatility_agreement
    from app.python_models.trade_count import COUNT_PROJECTION
    if (policy.entry!='original' or policy.exit!='original' or policy.authorization!='raw'
            or policy.target not in ('direction','agreement_double') or policy.volatility_opening
            or policy.volatility_exit_mode!='original' or policy.disable_native_additions):
        raise ValueError('Shared replay currently supports raw Count adds with original entries and exits.')
    if market:
        bind_study_market(ticker,**market)
    else:
        ticker_setup(ticker,write_cache=False)
    bars=BARS
    directions=scores(policy,freeze)
    volatility={cutoff:row.get('vol',{}) for cutoff,row in (directions if market else RAW).items()} if policy.target=='agreement_double' else {}
    original_indicator=annual.baseline.original_indicator
    readings=signals(bars)

    def read_indicator(frame,rule,catalog):
        line=readings.get(rule.indicator)
        if line is None:
            return original_indicator(frame,rule,catalog)
        aligned=line.reindex(frame.index)
        return aligned,rule.level,aligned,rule.indicator,False

    def read_count(cutoff,action):
        row=directions.get(iso(cutoff),{})
        return dict(directionalCount=row.get('d'),investmentCount=row.get('s'),participating=row.get('n',0),
                    countProjection=COUNT_PROJECTION,decisionScope='add' if action.startswith('ADD') else 'position',
                    volatilityRaw=row.get('raw'),volatilityNormalized=row.get('norm'))

    def read_agreement(cutoff):
        return policy.agreement_multiplier-1 if volatility_agreement(volatility.get(iso(cutoff),{}),1) else 0.

    allocation=config.get('allocation')
    if allocation is None and config['bot'] in SCOPE['cashSizingStudyBots']:
        allocation=SCOPE['cashSizingStudyAllocation']*100
    opts=dict(count_at=read_count,count_entries=False,count_exits=False,count_adds=True,
              count_thresholds={**SCOPE['thresholds'],'pyramid':{**SCOPE['thresholds']['pyramid'],'mode':'raw'}},
              base_allocation_percent=allocation,
              volatility_research=dict(executed_opening=policy.opening_basis==EXECUTED_OPENING,
                                       opening_allocation=policy.opening_allocation,
                                       pyramid_strength=policy.pyramid_strength),
              indicator_reader=read_indicator)
    if policy.target=='agreement_double':
        opts['volatility_pyramid_at']=read_agreement
    return dict(bot=config['engine'],settings=config['settings'],weight=weight,options=opts),bars


def run_account(bot, engine, settings, policy, first, last, training=None, allocation=None, freeze=None,
                starting_capital=None, *, bot_only=False, count_start=None):
    global CANDLE_VOLATILITY
    from app.python_models import trade_count
    from app.python_models.quant_study_policy import (
        EXECUTED_OPENING, EXIT_COUNT_RULES, EXIT_QUANTILE_MODELS, adverse_closing_quantile,
        exit_count_decision, position_reversal, volatility_agreement,
    )
    eligible_dates=(bar['session'] for bar in BARS) if bot_only else sorted(ECOVER)
    dates=[day for day in eligible_dates if first<=day<=last]
    if not dates: raise ValueError('No scored sessions in the requested interval.')
    bars=[bar for bar in BARS if bar['session']<=dates[-1]]
    series={} if bot_only or (count_start and policy.authorization=='original') else scores(policy,freeze)
    target_by_cutoff={iso(a['availableAfter']):b['session'] for a,b in zip(bars,bars[1:])}
    config=annual.replay.BotSettings.model_validate(settings)
    ctx={}
    training=training or {'exit':[],'pyramid':[],'entry':[]}
    lean_exit=policy.exit=='quantile_expansion'
    donchian_exit=policy.exit in DONCHIAN_EXIT_MODES
    kronos_exit=policy.exit in KRONOS_EXIT_MODES
    exit_count=policy.exit in EXIT_COUNT_RULES or lean_exit or donchian_exit or kronos_exit
    atr_trail=policy.exit in workbench_bots.ATR_TRAIL_EXITS
    immediate_exit=policy.exit=='negative_count'
    agreement_entry=policy.entry=='agreement_double'
    reverse_pyramid=policy.exit in REVERSE_PYRAMID_MODES
    if kronos_exit:
        channels=donchian_exit_context(bars)
        future=saved_kronos_exits(TICKER,bars)

        def exit_audit(at, side):
            return kronos_exit_decision(policy.exit,at,side,channels.get(at,{}),future.get(at,{}))
    elif donchian_exit:
        channels=donchian_exit_context(bars)
        medians=saved_chronos_medians(TICKER,bars) if policy.exit=='count_chronos_donchian' else {}

        def exit_audit(at, side):
            return donchian_exit_decision(policy.exit,at,side,channels.get(at,{}),
                                          series.get(at,{}).get('d'),medians.get(at,{}))
    elif lean_exit:
        path=ROOT/'volatility-sensitivity'/'raw-pyramid-followup'/'bot-relative-exits'/'evidence.json.gz'
        decisions=load(path)['markets'][TICKER]
        price_bands={iso(row['availableAfter']):(row['close'],config.stopN*workbench_bots.true_range_average(bars[:i+1],config.atrLength))
                     for i,row in enumerate(bars) if iso(row['availableAfter']) in decisions and i>=config.atrLength}

        def exit_audit(at, side):
            close,distance=price_bands.get(at,(None,None))
            tails=decisions.get(at,{}).get('quantiles',{})
            q=[adverse_closing_quantile(side,close,*tails.get(model,(None,None)),distance)
               for model in EXIT_QUANTILE_MODELS]
            expansion=volatility_agreement(RAW.get(at,{}).get('vol',{}),-1)
            votes=dict(Q=all(q) if None not in q else None,V=expansion)
            missing=[key for key,value in votes.items() if value is None]
            score=None if missing else sum(votes.values())
            return dict(rule=policy.exit,phase='evaluation',cutoff=at,position='long' if side>0 else 'short',
                        score=score,missing=missing,votes=votes,triggered=score==2,
                        quantiles=tails,close=close,riskDistance=distance)
    elif exit_count:
        from app.python_models.quant_count_studies import EXIT_COUNT_EVIDENCE
        frozen=load(EXIT_COUNT_EVIDENCE)
        decisions=frozen['markets'][TICKER]
        ready_at=iso(frozen['calibration']['knownAt'])
        reversal_cutoff=frozen['calibration']['probabilityCutoff']
        price_bands={iso(row['availableAfter']):(row['close'],config.stopN*workbench_bots.true_range_average(bars[:i+1],config.atrLength))
                     for i,row in enumerate(bars) if iso(row['availableAfter']) in decisions and i>=config.atrLength}

        def exit_audit(at, side):
            source=decisions.get(at,{}) if at>=ready_at else {}
            r=source.get('reversal',{})
            q=source.get('quantile',{})
            vol=source.get('volatility',[])
            risk_votes=[item['vote'] for item in vol]
            close,distance=price_bands.get(at,(None,None))
            values=dict(R=position_reversal(side,r.get('trend'),r.get('probability'),reversal_cutoff),
                       Q=adverse_closing_quantile(side,close,q.get('lower'),q.get('upper'),distance),
                       V=risk_votes==[-1,-1] if len(risk_votes)==2 and all(v in (-1,0,1) for v in risk_votes) else None)
            return dict(exit_count_decision(policy.exit,values),cutoff=at,position='long' if side>0 else 'short',
                        phase='evaluation' if at>=ready_at else 'calibration_prefix',
                        reversal=r,reversalCutoff=reversal_cutoff,quantile=q,volatility=vol,
                        close=close,riskDistance=distance)
    research=None
    if policy.volatility_opening or policy.volatility_exit_mode!='original' or policy.disable_native_additions:
        if CANDLE_VOLATILITY is None:
            CANDLE_VOLATILITY=candle_volatility(BARS)
        def read_volatility(cutoff,source):
            at=iso(cutoff)
            return CANDLE_VOLATILITY.get(at) if source=='candles' else RAW.get(at,{}).get('norm')
        research=policy.volatility_management()|{'read':read_volatility}
    if policy.opening_basis==EXECUTED_OPENING:
        research={**(research or {}),'executed_opening':True}
    if policy.opening_allocation!=1.:
        research={**(research or {}),'opening_allocation':policy.opening_allocation}
    if policy.authorization=='raw' and policy.pyramid_strength!=1.:
        research={**(research or {}),'pyramid_strength':policy.pyramid_strength}
    if count_start:
        research={**(research or {}),'count_start':count_start}
    if atr_trail:
        research={**(research or {}),'exit':policy.exit}
    if agreement_entry:
        research={**(research or {}),'opening_agreement':lambda cutoff:volatility_agreement(
            RAW.get(iso(cutoff),{}).get('vol',{}),1)}
    if reverse_pyramid:
        def reversal_counts(cutoff):
            at=iso(cutoff)
            return series.get(at,{}).get('d'),RAW.get(at,{}).get('later')
        research={**(research or {}),'reverse_pyramid':dict(mode=policy.exit,read=reversal_counts)}
    def reading(cutoff,action):
        at=iso(cutoff); r=series.get(at,{})
        ctx.update(at=at,action=action,reading=r)
        result=dict(directionalCount=r.get('d'),investmentCount=r.get('s'),participating=r.get('n',0),
                    countProjection=trade_count.COUNT_PROJECTION,decisionScope='add' if action.startswith('ADD') else 'position',
                    volatilityRaw=r.get('raw'),volatilityNormalized=r.get('norm'))
        if (atr_trail or immediate_exit) and action=='COVER' and result['directionalCount'] is not None:
            result['directionalCount']=-result['directionalCount']
        if exit_count and action in ('EXIT','COVER'):
            audit=exit_audit(at,1 if action=='EXIT' else -1)
            # The simulator's existing manual exit path receives the Boolean decision as a sentinel.
            result.update(directionalCount=-1. if audit['triggered'] else None,exitCountResearch=audit)
        return result

    def threshold(rows, action, evidence, target, at, history, weight, rank='reference', *, window=30, half_life=15):
        converted=[]
        for row in rows:
            score=evidence(row)
            if score is not None: converted.append(dict(row,count=score))
        prior=training.get('coverage',{}).get(action,())
        return economic_threshold(converted,action,history,weight,rank,target,at,freeze,
                                  lambda lo,hi: price_coverage(lo,hi,prior),window=window,half_life=half_life)

    def economic_settings(settings, ignored, cutoff):
        at=iso(cutoff); r=series.get(at,{}); target=target_by_cutoff.get(at,at[:10])
        def vol(row,kind,sign):
            value=series.get(iso(row['cutoff']),{}).get(kind)
            return sign*value if value is not None else None
        def exit_evidence(row):
            v=vol(row,policy.exit_vol,policy.exit_sign)
            return row['count']+v if v is not None else None
        def in_regime(row,kind):
            v=series.get(iso(row['cutoff']),{}).get(kind)
            current=r.get(kind)
            return v is not None and current is not None and (v>0)-(v<0)==(current>0)-(current<0)
        erows=training['exit']; prows=training['pyramid']
        if policy.exit=='conditional': erows=[row for row in erows if in_regime(row,policy.exit_vol)]
        if policy.authorization=='conditional': prows=[row for row in prows if in_regime(row,policy.add_vol)]
        if policy.exit in ('original','protect') or atr_trail or immediate_exit or reverse_pyramid:
            exit_rule=dict(value=None,status='off',eligible=0,decisionSteps=0)
        elif policy.exit=='fixed' or exit_count:
            exit_rule=dict(value=-1.,status='manual',eligible=0,decisionSteps=0)
        else:
            exit_rule=threshold(erows,'exit',exit_evidence if policy.exit=='add' else lambda x:x['count'],target,at,
                                policy.exit_history,policy.exit_weight,policy.rank,
                                window=policy.exit_window,half_life=policy.exit_half_life)
        if policy.authorization in ('original','raw','raw_gate'):
            pyramid=dict(value=0.,status='raw',eligible=0,decisionSteps=0)
        else:
            pyramid=threshold(prows,'pyramid',lambda x:x['count'],target,at,policy.add_history,policy.add_weight,
                              window=policy.add_window,half_life=policy.add_half_life)
        gates={}
        for enabled,label,action,rows,kind,sign in (
            (policy.authorization in ('joint','raw_gate'),'volatilityPyramid','pyramid',prows,policy.add_vol,policy.add_sign),
            (policy.exit=='joint','volatilityExit','exit',erows,policy.exit_vol,policy.exit_sign),
            (policy.entry=='authorize','volatilityEntry','pyramid',training.get('entry',[]),policy.entry_vol,policy.entry_sign)):
            if not enabled: continue
            # Economic scorer thresholds are negative for exits, positive for adds/entry.
            orientation=-sign if action=='exit' else sign
            gate=threshold(rows,action,lambda row:vol(row,kind,orientation),target,at,policy.vol_history,policy.vol_weight)
            value=r.get(kind); x=orientation*value if value is not None else None
            passed=gate['value'] is not None and x is not None and (x<=gate['value'] if action=='exit' else x>=gate['value'])
            gates[label]=dict(gate,reading=x,passes=passed)
            if not passed and label in ('volatilityExit','volatilityPyramid'):
                rule=exit_rule if action=='exit' else pyramid
                rule.update(directionalThreshold=rule['value'],value=None,status='volatility_gate_closed')
        output=dict(exit=exit_rule,pyramid=pyramid,**gates)
        if exit_rule['status']=='calibrated': exit_rule['value']*=policy.exit_sensitivity
        if pyramid['status']=='calibrated': pyramid['value']*=policy.pyramid_sensitivity
        if policy.exit=='add':
            v=r.get(policy.exit_vol); d=r.get('d')
            output['exitEvidence']=d+policy.exit_sign*v if d is not None and v is not None else None
        ctx['thresholds']=output
        return output

    def investment(base,invested,pending,directional,sizing):
        r=ctx.get('reading',{}); v=r.get(policy.add_vol)
        if policy.target in ('direction','agreement_double'): adjusted=sizing
        elif policy.target in ('inverse_vol','inverse_var'):
            ratio=r.get('varRatio')
            adjusted=(sizing * ratio**((.5 if policy.target=='inverse_vol' else 1.)*policy.add_sign)
                      if sizing is not None and ratio is not None and ratio>0 else None)
        elif v is None or sizing is None: adjusted=None
        elif policy.target=='add': adjusted=max(0.,sizing+policy.volatility_strength*policy.add_sign*v)
        else: adjusted=max(0.,sizing)*max(0.,1+policy.volatility_strength*policy.add_sign*v)
        return annual.ORIGINAL_INVESTMENT_ADDITION(base,invested,pending,directional,adjusted)

    original_quantity=trade_count.confidence_quantity
    def entry_quantity(base,maximum,count,participating,side,**terms):
        if ctx.get('action') not in ('ENTER','SHORT') or policy.entry in ('original','direction'):
            return original_quantity(base,maximum,count,participating,side,**terms)
        raw=ctx.get('reading',{}).get(policy.entry_vol)
        v=policy.entry_sign*raw if raw is not None else None
        factor=None
        if policy.entry=='authorize':
            factor=float(ctx.get('thresholds',{}).get('volatilityEntry',{}).get('passes',False))
        elif v is not None:
            if policy.entry=='vol': factor=max(0.,1+v)
            elif count is not None and policy.entry=='add': factor=max(0.,1+count+v)
            elif count is not None and policy.entry=='multiply': factor=max(0.,1+count)*max(0.,1+v)
        result=original_quantity(base,maximum,factor-1 if factor is not None else None,participating,side,**terms)
        result.update(directionalCount=count,volatilityCount=raw,evidenceAvailable=v is not None)
        return result

    def management(d,**conditions):
        if immediate_exit and conditions.get('held') and conditions.get('can_manage'):
            return 'EXIT' if d is not None and math.isfinite(d) and d<0 else 'HOLD'
        if policy.exit=='add':
            d=(conditions.get('thresholds') or {}).get('exitEvidence') if d is not None and d<0 else None
        if policy.exit=='protect' and ctx.get('priceProtection') and conditions.get('held') and conditions.get('can_manage'):
            return 'EXIT'
        return annual.ORIGINAL_CONFIDENCE_MANAGEMENT(d,**conditions)

    original_strategy=workbench_bots.strategy_for
    def protected_strategy(*args,**kwargs):
        cls=original_strategy(*args,**kwargs)
        observe=cls.observe_count_step
        def observe_price(self,row,signal_day,held,price,mandatory,eligible):
            old=self.invested_orders
            entry=next(iter(old),None) if held else None
            if ctx.get('position')!=entry:
                ctx.update(position=entry,high=price,low=price)
            ctx['high']=max(ctx.get('high',price),price); ctx['low']=min(ctx.get('low',price),price)
            v=series.get(iso(row['cutoff']),{}).get(policy.exit_vol)
            # A separate close-triggered trail. A wider band allows a larger adverse move.
            distance=(self.unit_n*self.settings_stop*max(0.,1+policy.exit_sign*v)
                      if v is not None and self.unit_n and held else None)
            ctx['priceProtection']=bool(distance is not None and ((held>0 and price<ctx['high']-distance)
                                                                   or (held<0 and price>ctx['low']+distance)))
            if distance is not None: row['experimentalTrailingDistance']=distance
            return observe(self,row,signal_day,held,price,mandatory,eligible)
        cls.settings_stop=float(settings.get('stopN',2))
        cls.observe_count_step=observe_price
        return cls

    policy_settings={**SCOPE['thresholds'],'pyramid':{**SCOPE['thresholds']['pyramid'],
                     'mode':'raw' if policy.authorization in ('original','raw','raw_gate') else 'adaptive'}}
    measure_start=annual.replay.manifest['scoredSessions']
    old_capital=annual.replay.manifest['startingCapital']
    if starting_capital is not None: annual.replay.manifest['startingCapital']=starting_capital
    old_stats={k:annual.replay.fill_data.get(k) for k in ('start','end','market')}
    annual.replay.manifest['scoredSessions']=dates
    annual.replay.fill_data.update(start=dates[0],end=end_after(dates[-1]),market=bars)
    try:
        trade_count.confidence_quantity=entry_quantity
        trade_count.investment_addition=investment
        trade_count.confidence_management=management
        trade_count.action_thresholds=economic_settings
        if policy.exit=='protect': workbench_bots.strategy_for=protected_strategy
        options=dict(settings=config)
        if policy.target=='agreement_double':
            options['volatility_pyramid_at']=lambda cutoff: (
                policy.agreement_multiplier-1 if volatility_agreement((series if CAL and CAL.generated else RAW).get(iso(cutoff),{}).get('vol',{}),1) else 0.)
        if allocation is not None: options['base_allocation_percent']=allocation
        elif bot in SCOPE['cashSizingStudyBots']: options['base_allocation_percent']=SCOPE['cashSizingStudyAllocation']*100
        result=annual.replay.simulate(engine,TICKER,dates[0],end_after(dates[-1]),count_at=None if bot_only else reading,
                count_thresholds=policy_settings,action_opportunities=training,
                count_entries=policy.entry!='original' and not agreement_entry,
                count_adds=policy.authorization!='original',
                count_exits=policy.exit!='original' and not (atr_trail or reverse_pyramid),
                continuous_bot_history=bot_only,volatility_research=research,**options)
        if result['brokerOrdersSubmitted'] or [r['session'] for r in result['decisions']]!=dates:
            raise ValueError('Simulation scope or order boundary mismatch')
        if exit_count:
            for row in result['decisions']:
                if row.get('positionDirection') not in ('long','short'):
                    continue
                observed=row.get('countExit',{}).get('exitCountResearch')
                audit=observed if observed is not None else exit_audit(iso(row['cutoff']),1 if row['positionDirection']=='long' else -1)
                native=bool(row.get('signal',{}).get('exit') or
                            row.get('action') in ('EXIT','COVER') and row.get('exitReason')!='count_requested_early_exit')
                row['exitCountResearch']=dict(audit,evaluated=observed is not None,
                    nativeExit=native,protectiveStop=row.get('stop'))
        arm=annual.replay.stats(result,bars,result['decisions'])
        if bot_only or exit_count or count_start: return arm,training
        ops=annual.native_action_opportunities(result,bars)
        by_order={row.get('orderId'):row for row in result['decisions'] if row.get('orderId')}
        by_day={row['session']:row for row in bars}
        entries=[]
        for trade in arm['completedTrades']:
            fill=trade['open']; step=by_order.get(fill['orderId'],{})
            amount=step.get('baseInvestment'); cutoff=step.get('cutoff')
            if amount and cutoff:
                entries.append(dict(episode=fill['orderId'],cutoff=cutoff,resolvedAt=by_day[trade['closes'][-1]['session']]['availableAfter'],
                                    count=0.,benefit=trade['pnl']/amount))
        ops['entry']=entries
        return arm,ops
    finally:
        trade_count.confidence_quantity=original_quantity
        trade_count.investment_addition=annual.ORIGINAL_INVESTMENT_ADDITION
        trade_count.confidence_management=annual.ORIGINAL_CONFIDENCE_MANAGEMENT
        trade_count.action_thresholds=annual.action_thresholds
        workbench_bots.strategy_for=original_strategy
        annual.replay.manifest['scoredSessions']=measure_start
        annual.replay.manifest['startingCapital']=old_capital
        annual.replay.fill_data.update(old_stats)
