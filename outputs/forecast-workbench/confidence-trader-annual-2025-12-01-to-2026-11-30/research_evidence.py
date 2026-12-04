# Entity: Trading
# Relationship: Reuses dated annual and compatible seasonal receipts for causal calendar-window fitness and volatility comparisons.

import json
import math
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import quantiles

import annual_replay as annual
from annual_ablation import ROOT, SCOPE, load, save
from app.python_models.frogtrader_agreement import answer, kronos_count_path, kronos_future_directions
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan


def month_start(day, offset=0):
    index=day.year*12+day.month-1+offset
    return date(index//12,index%12+1,1)


def period_intervals(target, method):
    day=month_start(date.fromisoformat(target[:10]))
    recent=(month_start(day,-1),day)
    seasonal=(month_start(day,-12),month_start(day,-11))
    annual_period=(month_start(day,-12),day)
    if method=='T6':
        d=date.fromisoformat(target[:10])
        try: anniversary=d.replace(year=d.year-1)
        except ValueError: return [recent]
        return [recent,(anniversary,anniversary+timedelta(days=1))]
    return {'T1':[recent],'T2':[seasonal],'T3':[annual_period],
            'T4':[recent,seasonal],'T5':[recent,seasonal,annual_period]}[method]


def history_groups(rows, method, target, cutoff, coverage=None, window=30):
    """Each unique resolved observation enters at most one stratum. Cutoffs are UTC ISO strings."""
    mature=[r for r in rows if r[0] <= cutoff]
    if method=='R30':
        return [mature[-window:]]
    intervals=period_intervals(target,method)
    if method=='T6':
        if coverage is not None and not coverage(*intervals[0]): return []
        included=[r for r in mature if any(lo<=date.fromisoformat(r[0][:10])<hi for lo,hi in intervals)]
        return [included] if included else []
    if coverage is not None and any(not coverage(lo,hi) for lo,hi in intervals):
        return []
    groups=[[] for _ in intervals]
    for r in mature:
        day=date.fromisoformat(r[0][:10])
        for index,(lo,hi) in enumerate(intervals):
            if lo<=day<hi:
                groups[index].append(r)
                break
    # Mixed policies intentionally assign equal mass to disjoint calendar strata.
    # An unsupported stratum never transfers its allocation to a different period.
    return groups if all(groups) else []


def weighted_groups(groups, half_life, *, unit='observations', latest_share=None):
    if not groups or any(not group for group in groups):
        return []
    if latest_share is not None:
        # Ties keep the latest row in the existing chronological order.
        group,index=max(((g,i) for g,rows in enumerate(groups) for i in range(len(rows))),
                        key=lambda pair:(groups[pair[0]][pair[1]][0],pair))
        latest=groups[group][index]
        remainder=[list(rows) for rows in groups]
        del remainder[group][index]
        rest=weighted_groups([rows for rows in remainder if rows],half_life,unit=unit)
        if not rest:
            return [(latest,1.)]
        return [(row,weight*(1-latest_share)) for row,weight in rest]+[(latest,latest_share)]
    result=[]
    for group in groups:
        if unit=='minutes' and half_life is not None:
            latest=max(datetime.fromisoformat(row[0]) for row in group)
            ages=[(latest-datetime.fromisoformat(row[0])).total_seconds()/60 for row in group]
        else:
            ages=range(len(group)-1,-1,-1)
        weights=[1. if half_life is None else 2**(-age/half_life) for age in ages]
        total=math.fsum(weights)*len(groups)
        result.extend((row,weight/total) for row,weight in zip(group,weights,strict=True))
    return result


def iso(value):
    from datetime import timezone
    return annual.timestamp(value).astimezone(timezone.utc).isoformat()


def prepare_evidence(ticker):
    path=ROOT/'research-evidence'/f'{ticker}.json.gz'
    if path.exists():
        return load(path)
    from annual_forecasts import compatible, lines, procedure, forecast_recipe, COMPONENTS
    procedure.load_market()
    bars=procedure.DATA[ticker]
    positions={iso(r['availableAfter']):i for i,r in enumerate(bars[:-1])}
    archive=ROOT.parent/'anniversary-count-study'
    plan=qualification_plan('Annual calendar calibration','long','1Day',symbol=ticker,model_ids=SCOPE['models'])
    events=defaultdict(lambda:dict(votes={},risk={}))
    grades=defaultdict(dict)
    coverage=defaultdict(set)
    identities={}
    for model, option in plan['models'].items():
        rows={}
        recipe=forecast_recipe(COMPONENTS[model],'1Day')
        for source in (archive,ROOT):
            for row in lines(source/'forecasts'/f'{ticker}-{model}.jsonl'):
                at=iso(row['studyIssue'])
                if at not in positions:
                    continue
                if source==archive and row['status']=='complete' and not compatible(row,ticker,model,positions[at],recipe):
                    continue
                rows[at]=row
        use,=option['uses']; criterion=option['criteria'][use]
        annual_id=next((r['native']['detail']['resolvedModel'] for at,r in sorted(rows.items())
                        if bars[positions[at]+1]['session'] in SCOPE['scoredSessions'] and r['status']=='complete'
                        and r['native']['detail'].get('resolvedModel')),None)
        identities[model]=annual_id or recipe.get('modelRef')
        for at,row in sorted(rows.items()):
            i=positions[at]; target=bars[i+1]['session']
            coverage[model].add(target)
            if row['status']!='complete' or row['modelRecipe']!=recipe:
                continue
            if annual_id and row['native']['detail'].get('resolvedModel')!=annual_id:
                continue
            first=answer(row)
            votes={1:first[0]} if first is not None else {}
            h=criterion.get('countPathHorizon',1)
            path_points=kronos_count_path(row,criterion.get('countPathHorizon'))
            for lead,_,_,direction in kronos_future_directions(path_points):
                votes[lead]=direction
            events[at]['votes'][model]=votes
            for settled in count_outcomes(row,criterion,use,bars[i+1:i+1+h]):
                measure=settled['measurement']; lead=measure.get('lead',1); resolved=iso(measure['through'])
                grades[f'{model}@{lead}'][resolved]=(resolved,measure['prediction']==measure['actual'],at)
    risk_rows={}
    for source in (archive,ROOT):
        risk_file=source/f'{ticker}-volatility-count-active-ledger.json'
        if not risk_file.exists():
            if source==ROOT:
                raise FileNotFoundError(risk_file)
            continue
        for cutoff,row in load(risk_file)['rows'].items():
            at=iso(cutoff)
            if at in positions:
                risk_rows[at]=row
    past_var=defaultdict(list)
    for at,row in sorted(risk_rows.items()):
        i=positions[at]; target=bars[i+1]['session']; resolved=iso(bars[i+1]['availableAfter'])
        for model in SCOPE['volatilityModels']:
            item=row['models'].get(model, {})
            if item:
                coverage[model].add(target)
            if item.get('status')!='complete' or iso(item['plannedResolution'])!=resolved:
                continue
            pred,obs=item['forecast'],item.get('realized'); level=None
            previous=past_var[model][-30:]
            # Predeclared empirical tertiles of resolved variance in this model's own units.
            if len(previous)>=2:
                lower,upper=quantiles(previous,n=3,method='inclusive')
                if lower<upper:
                    def regime(v): return 1 if v<lower else -1 if v>upper else 0
                    level=regime(pred)
                    if obs is not None:
                        grades[model+'@level'][resolved]=(resolved,level==regime(obs),at)
            events[at]['risk'][model]=dict(change=item['forecastVote'],level=level,forecast=pred,
                reference=item['forecastRisk']['referenceVariance'])
            if item.get('realizedVote') is not None:
                grades[model+'@change'][resolved]=(resolved,item['forecastVote']==item['realizedVote'],at)
            if obs is not None:
                past_var[model].append(obs)
    result=dict(events=events,grades={key:sorted(observations.values()) for key,observations in grades.items()},
        coverage={key:sorted(days) for key,days in coverage.items()},identities=identities,
        targets={at:bars[i+1]['session'] for at,i in positions.items()},
        days=[b['session'] for b in bars],asOf=iso(bars[-1]['availableAfter']))
    save(path,result)
    return result


class MarketEvidence:
    def __init__(self, ticker, *, source=None, first_session=None, volatility_models=None):
        self.ticker=ticker
        self.source=prepare_evidence(ticker) if source is None else source
        self.generated=source is not None
        self.volatility_models=SCOPE['volatilityModels'] if volatility_models is None else volatility_models
        self.coverage={k:set(days) for k,days in self.source['coverage'].items()}
        self.days=self.source['days']
        self.fit_cache={}
        self.calendar_cache={}
        self.date_lookup=self.source['targets']
        first=first_session or SCOPE['scoredSessions'][0]
        self.first_annual_origin=next(at for at,day in self.date_lookup.items() if day==first)

    def covered(self, model, lo, hi):
        key=(model,lo,hi)
        if key not in self.calendar_cache:
            first=bisect_left(self.days,lo.isoformat()); last=bisect_left(self.days,hi.isoformat())
            self.calendar_cache[key]=first<last and all(d in self.coverage.get(model,set()) for d in self.days[first:last])
        return self.calendar_cache[key]

    def sample(self,model,lead,at,method,freeze=None,window=30):
        source=self.source['grades'].get(f'{model}@{lead}',[])
        if method=='R30' and at>=self.first_annual_origin:
            source=[r for r in source if r[2]>=self.first_annual_origin]
        return history_groups(source,method,self.date_lookup[at],min(at,freeze) if freeze else at,
                              lambda lo,hi:self.covered(model,lo,hi),window=window)

    def fit(self, model, lead, at, method, weighting, freeze=None,window=30,half_life=15,*,unit='observations',latest_share=None):
        period=self.date_lookup[at] if method=='T6' else self.date_lookup[at][:7]
        key=(model,str(lead),at if not freeze else min(at,freeze),period,method,weighting,window,half_life,unit,latest_share)
        if key not in self.fit_cache:
            groups=self.sample(model,lead,at,method,freeze,window)
            weighted=weighted_groups(groups,half_life if weighting=='decay' else None,unit=unit,latest_share=latest_share)
            self.fit_cache[key]=math.fsum(w*r[1] for r,w in weighted) if len(weighted)>=2 else None
        return self.fit_cache[key]

    def scores(self, dfit='R30',vfit='R30',dw='decay',vw='decay',kind='change',excluded=(),kronos='K2',freeze=None,window=30,half_life=15,
               *,unit='observations',latest_share=None):
        removed=set(excluded); result={}
        for at,event in sorted(self.source['events'].items()):
            votes=[]; future=[]
            for model,leads in event['votes'].items():
                if model in removed: continue
                for lead_text,vote in leads.items():
                    lead=int(lead_text)
                    if kronos=='K1' and lead>1: continue
                    fitness=self.fit(model,lead,at,dfit,dw,freeze,window,half_life,unit=unit,latest_share=latest_share)
                    # The locked annual R30 starts cold at December 1. Reuse the annual fitted
                    # values from the published Count when an exact reference comparison is requested.
                    value=vote*(fitness if fitness is not None else 0.)*2**(1-lead)
                    (votes if lead==1 else future).append(value)
            near=math.fsum(votes) if votes else None
            score=math.fsum([*votes,*future]) if votes or future else None
            measured=[]; ratios=[]; volatility={}
            for model in self.volatility_models:
                if model in removed: continue
                item=event['risk'].get(model)
                if not item or item[kind] is None: break
                fit=self.fit(model,kind,at,vfit,vw,freeze,window,half_life,unit=unit,latest_share=latest_share)
                if fit is None: break
                measured.append((item[kind],fit))
                volatility[model]=dict(status='complete',forecastVote=item[kind],fit={'fitFactor':fit})
                if item['forecast']>0 and item['reference']>0: ratios.append((item['reference']/item['forecast'],fit))
            required=len(set(self.volatility_models)-removed)
            weight=math.fsum(f for _,f in measured) if len(measured)==required else 0.
            raw=math.fsum(v*f for v,f in measured) if weight else None
            ratio=math.fsum(v*f for v,f in ratios)/weight if weight and len(ratios)==required else None
            result[at]=dict(d=near if kronos=='K3' else score,s=score,n=len(votes),raw=raw,
                            norm=raw/weight if weight else None,varRatio=ratio)
            if self.generated:
                result[at]['vol']=volatility
        return result
