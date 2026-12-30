# Entity: Trading
# Relationship: Defines executable Count policies and evaluates matched study receipts for research eligibility.

from dataclasses import dataclass, asdict
from json import dumps
from math import fsum, isclose, isfinite
from statistics import median


PROFIT_GATE = 'matched-positive-profit.v1'
PLANNED_OPENING = 'planned-opening.v1'
EXECUTED_OPENING = 'executed-opening.v1'
ENTRY_VOLATILITY_MODELS = ('garch.variance','gjr.variance')
EXIT_QUANTILE_MODELS = ('chronos2.sequence','bolt.sequence','timesfm.sequence')
LEAN_DIRECTIONAL_MODELS = (
    'chronos2.sequence','bolt.sequence','kronos-mini.ohlc','jev.direction_sequence','hmm.direction',
    'mlp.direction','ets.return','localtrend.return','gaussiannb.direction','nbeats.return',
    'locallevel.return','nlinear.return','analogue.direction','arima.return','nhits.return',
)
COUNT_PROFILE_NAMES = {'lean-15':'Lean 15','profit-17':'Profit 17','full-25':'Full 25'}
EXIT_COUNT_RULES = {
    'count_two': ('R', 'Q', 'V'),
    'count_rq': ('R', 'Q'),
    'count_rv': ('R', 'V'),
    'count_qv': ('Q', 'V'),
    'count_quantile': ('Q',),
}


@dataclass(frozen=True)
class LiquidityHarvestStudy:
    location: str | None = None
    require_pressure: bool = False
    fallback: str | None = None
    minimum_visits: int = 3
    minimum_history: int = 20
    pressure_threshold: float = .10


LIQUIDITY_HARVEST_ARMS = {
    'B': LiquidityHarvestStudy(),
    'C': LiquidityHarvestStudy('early'),
    'D': LiquidityHarvestStudy('early', True, 'harvest'),
    'E': LiquidityHarvestStudy('harvest'),
    'F': LiquidityHarvestStudy('harvest', True),
    'G': LiquidityHarvestStudy('liquidity'),
    'H': LiquidityHarvestStudy('liquidity', True),
    'I': LiquidityHarvestStudy('breakout'),
    'J': LiquidityHarvestStudy('breakout', True),
}


def liquidity_pressure(zone, side, minimum_visits):
    if zone is None or side not in (-1, 1):
        return None
    low, high, visits, up, down = (zone.get(k) for k in ('low','high','occupiedIntervals','upVolume','downVolume'))
    if not all(type(value) in (int, float) and isfinite(value) for value in (low, high, visits, up, down)):
        return None
    if high <= low or visits < minimum_visits or up < 0 or down < 0 or not (up + down):
        return None
    return side * (down - up) / (visits * (high - low))


def liquidity_harvest_decision(policy, zones, side, extreme, profitable, *,
                               count_exit=False, critical=()):
    reasons = list(critical)
    if count_exit:
        reasons.append('immediate-count-exit')
    level = policy.location
    zone, boundary, prior = zones.get(level, (None, None, ()))
    raw = liquidity_pressure(zone, side, policy.minimum_visits)
    scale = median(prior) if len(prior) >= policy.minimum_history else None
    normalized = raw / scale if raw is not None and scale and scale > 0 else None

    def reached(price):
        return (profitable and side in (-1, 1) and valid_number(price)
                and valid_number(extreme) and side * (extreme - price) >= 0)

    fallback = zones.get(policy.fallback, (None, None, ()))[1]
    if reached(fallback):
        reasons.append('structural-harvest')
        level, boundary = policy.fallback, fallback
        zone, _, prior = zones[level]
        raw, normalized, scale = None, None, None
    elif reached(boundary):
        if not policy.require_pressure:
            reasons.append('structural-harvest')
        elif normalized is not None and normalized >= policy.pressure_threshold:
            reasons.append('opposing-liquidity-pressure')
    return dict(triggered=bool(reasons), reasons=list(dict.fromkeys(reasons)), boundary=boundary,
                location=level, zone=zone, pressure=raw, normalizedPressure=normalized,
                priorIntensityCount=len(prior), referenceIntensity=scale, profitableAtDecision=profitable)


def exit_count_decision(rule, votes):
    selected = EXIT_COUNT_RULES[rule]
    required = ('Q',) if rule == 'count_quantile' else ('R', 'Q', 'V')
    missing = [key for key in required if type(votes.get(key)) is not bool]
    count = None if missing else sum(votes[key] for key in required)
    triggered = not missing and sum(votes[key] for key in selected) >= min(2, len(selected))
    return dict(rule=rule, score=count, triggered=triggered, missing=missing, votes=votes)


def position_reversal(side, trend, probability, cutoff):
    if side not in (-1, 1) or trend not in (-1, 0, 1) or not all(
            valid_number(p) and 0<=p<=1 for p in (probability,cutoff)):
        return None
    return side == trend and probability >= cutoff


def adverse_closing_quantile(side, close, lower, upper, distance):
    if side not in (-1, 1) or not all(valid_number(p) and p>0 for p in (close,lower,upper,distance)) or lower>upper:
        return None
    return close-lower>=distance if side>0 else upper-close>=distance


def original_policy(policy):
    return bool(policy) and all(policy.get(key) == 'original' for key in ('entry', 'authorization', 'exit'))


def valid_number(value):
    return type(value) in (int, float) and isfinite(value)


def count_profile_rosters(directional):
    return dict(zip(COUNT_PROFILE_NAMES,(
        LEAN_DIRECTIONAL_MODELS,LEAN_DIRECTIONAL_MODELS+('quantile.quantiles','tcn.quantiles'),tuple(directional),
    ),strict=True))


def signed_count(terms):
    measured=[(vote,weight) for vote,weight in terms if type(vote) is int and vote in (-1,0,1)
              and valid_number(weight) and 0<=weight<=1]
    weight=fsum(weight for _,weight in measured)
    raw=fsum(vote*weight for vote,weight in measured) if weight else None
    return dict(raw=raw,normalized=raw/weight if weight else None,weight=weight,
                measured=len(measured),unknown=len(terms)-len(measured))


def volatility_agreement(models, direction):
    records=[models.get(model,{}) for model in ENTRY_VOLATILITY_MODELS]
    if any(r.get('status')!='complete' or not valid_number((r.get('fit') or {}).get('fitFactor'))
           or type(r.get('forecastVote')) is not int or r['forecastVote'] not in (-1,0,1) for r in records):
        return None
    return all(r['forecastVote']==direction for r in records)


def baseline_profit(event, capital):
    """Use the existing half-cent accounting reconciliation, then retain unrounded profit."""
    if not event or event.get('status') != 'completed' or not valid_number(capital) or capital <= 0:
        return None
    metrics = event.get('metrics') or {}
    equity, fills = event.get('equity'), event.get('fills')
    if (not equity or not isinstance(fills, list) or not event.get('clock')
            or any(not valid_number(metrics.get(k)) for k in ('pnl', 'drawdown', 'peak_commitment', 'fees'))
            or not valid_number(equity[-1].get('equity'))
            or any(not valid_number(fill.get('tradeCost')) for fill in fills)):
        return None
    opening_equity=(event.get('startingState') or {}).get('equity',capital)
    if (not valid_number(opening_equity) or opening_equity<=0
            or not isclose(equity[-1]['equity']-opening_equity, metrics['pnl'], rel_tol=0, abs_tol=.005)
            or not isclose(fsum(fill['tradeCost'] for fill in fills), metrics['fees'], rel_tol=0, abs_tol=.005)):
        return None
    return metrics['pnl']


def constraint_failures(metrics, limits):
    return [key for key,(lo,hi) in limits.items() if not valid_number(metrics.get(key))
            or (lo is not None and metrics[key] < lo) or (hi is not None and metrics[key] > hi)]


def compare_profit(original, candidate, *, capital, limits, compatible=True, baseline_only=False):
    base = baseline_profit(original, capital)
    pnl = baseline_profit(candidate, capital)
    result = dict(rule=PROFIT_GATE, baselineId=(original or {}).get('id'),
                  originalNetProfit=base, countNetProfit=pnl, incrementalNetProfit=None,
                  baselineEligible=False, profitImproves=False, feasible=None,
                  eligibleForValidation=False, qualified=False, constraintFailures=[])
    if not original:
        return result | dict(status='baseline_missing', reason='The matched original has no receipt.')
    if original.get('status')=='failed':
        return result | dict(status='baseline_evaluation_failed', reason=original.get('reason') or 'The original simulation failed.')
    if original.get('status')!='completed':
        return result | dict(status='baseline_incomplete', reason='The original evaluation has not completed.')
    if base is None:
        return result | dict(status='baseline_invalid', reason=original.get('reason') or
                             'The matched original needs a completed, reconcilable account receipt.')
    if base <= 0:
        return result | dict(status='baseline_failed', reason='The matched original earned zero or less after costs.')
    result['baselineEligible'] = True
    if baseline_only:
        return result | dict(status='baseline_eligible', reason='The original earned positive net profit after costs.')
    if pnl is None:
        return result | dict(status='count_unavailable', reason=(candidate or {}).get('reason') or
                             'The Count evaluation needs a completed, reconcilable account receipt.')
    if not compatible:
        return result | dict(status='incomparable', reason='Original and Count receipts have different comparison scopes.')
    result['incrementalNetProfit'] = pnl - base
    if pnl <= base:
        return result | dict(status='no_improvement', reason='Count did not exceed the original net profit.')
    result['profitImproves'] = True
    metrics = candidate['metrics']
    failures = constraint_failures(metrics,limits)
    result.update(feasible=not failures,constraintFailures=failures)
    if failures:
        return result | dict(status='constraint_failed', reason='Count improved profit and missed a declared constraint.')
    return result | dict(status='eligible_for_validation',eligibleForValidation=True,
                         reason='Count improved positive original profit and satisfied the declared constraints.')


def study_comparisons(design, events):
    """Match within the pinned market/evaluator plan, phase and exact underlying strategy."""
    variants = {c['id']: c for c in design['candidates']}
    capital = design['strategy']['startingCapital']
    limits = design['definition']['limits']
    if design.get('portfolio'):
        result={}
        for event in events:
            pnl=baseline_profit(event,capital)
            failures=constraint_failures(event.get('metrics',{}),limits)
            filled=bool(event.get('fills'))
            eligible=pnl is not None and pnl>0 and filled and not failures
            inactive=event.get('phase')=='validation' and pnl is not None and not filled
            result[event['id']]=dict(rule='shared-account-profit.v1',baselineId=None,baselineEligible=False,
                originalNetProfit=None,countNetProfit=pnl,incrementalNetProfit=None,profitImproves=False,
                feasible=not failures,eligibleForValidation=eligible,qualified=False,constraintFailures=failures,
                status='eligible_for_validation' if eligible else 'validation_no_fills' if inactive else 'portfolio_ineligible',
                reason=('The shared portfolio earned positive profit after costs.' if eligible else
                        'The portfolio started flat and recorded no fills in this validation window.' if inactive else
                        event.get('reason') or 'The shared account needs fills, positive profit and satisfied constraints.'))
        return result
    originals = {}
    grouped = []
    for event in events:
        genome = event.get('genome') or {}
        variant = variants.get(event['id'],{})
        policy = genome.get('policy') or variant.get('policy')
        key = (event.get('phase'), variant.get('comparisonKey'),event.get('comparisonOpeningAllocation'),
               dumps(genome.get('strategy', variant.get('strategy',design['strategy'])),sort_keys=True))
        baseline = (event['id']==design.get('baselineId') if design.get('exitCountStudy') else original_policy(policy))
        grouped.append((event, key, baseline))
        if baseline:
            originals.setdefault(key, event)
    result = {}
    for event, key, baseline in grouped:
        original = originals.get(key)
        original_clock=(original or {}).get('clock') or {}
        clock=event.get('clock') or {}
        compatible = bool(original and original_clock and clock and
            original.get('startingState')==event.get('startingState') and
            {k:v for k,v in original_clock.items() if k!='principal'}=={k:v for k,v in clock.items() if k!='principal'} and
            [row.get('session') for row in original.get('equity', [])] ==
            [row.get('session') for row in event.get('equity', [])])
        result[event['id']] = compare_profit(original, None if baseline else event, capital=capital,
                                              limits=limits, compatible=compatible, baseline_only=baseline)
        if event.get('phase')=='validation' and not event.get('fills') and baseline_profit(event,capital) is not None:
            result[event['id']].update(status='validation_no_fills',eligibleForValidation=False,
                                       reason='The account started flat and recorded no fills in this validation window.')
        if not baseline and compatible and design['definition'].get('evaluateLosingOriginals') and result[event['id']]['status']=='baseline_failed':
            base=baseline_profit(original,capital)
            net=baseline_profit(event,capital)
            if net is not None:
                result[event['id']].update(incrementalNetProfit=net-base,profitImproves=net>base,
                    reason='Measured against a nonprofitable original strategy.')
        if design.get('exitCountStudy') and result[event['id']]['eligibleForValidation']:
            summary=event.get('exitCountSummary',{})
            if not summary.get('valid') or not event['metrics'].get('count_exits'):
                result[event['id']].update(status='exit_evidence_insufficient',eligibleForValidation=False,
                                           reason='An improvement needs a supported, filled Exit Count exit.')
    return result


def opportunity_impact(design, events, reviews, *, baseline_id=None):
    """Inspect archived decision evidence without creating forecast answers or changing a replay."""
    from collections import Counter

    by_id = {row['id']:row for row in events}
    limits = design['definition']['limits']
    impact = {}
    eligible = {review['baselineId'] for review in reviews.values() if review['baselineEligible']}
    for baseline_id in eligible if baseline_id is None else eligible.intersection({baseline_id}):
        if baseline_id not in by_id:
            continue
        original=by_id[baseline_id]
        p0=reviews[baseline_id]['originalNetProfit']
        matches=[(by_id[key],review) for key,review in reviews.items() if review['baselineId']==baseline_id
                 and review['incrementalNetProfit'] is not None]
        incumbents=[(original,p0)] if not constraint_failures(original['metrics'],limits) else []
        incumbents.extend((event,review['countNetProfit']) for event,review in matches
                           if not constraint_failures(event['metrics'],limits))
        best,p_l=max(incumbents,key=lambda pair:pair[1]) if incumbents else (None,None)
        retained=[r['countResolvedStep'] for r in original.get('decisions',[]) if r.get('countResolvedStep')]
        held=[r for r in retained if r.get('held')]
        priced=[r for r in held if r.get('pricedAdd') or r.get('earlyExitCash') is not None]
        positions=0
        qty=0.
        for fill in original['fills']:
            if fill['side']=='buy':
                if abs(qty)<1e-9: positions+=1
                qty+=fill['quantity']
            elif fill['side']=='sell':
                qty-=fill['quantity']
        blocks=Counter('mandatory_exit' if row.get('mandatoryExit') else 'no_priced_action_retained' for row in held
                       if not row.get('pricedAdd') and row.get('earlyExitCash') is None)
        impact[baseline_id]=dict(P0=p0,actualCount=[dict(id=row['id'],PA=review['countNetProfit'],
            incrementalProfit=review['incrementalNetProfit'],addFills=row['metrics'].get('pyramid_fills'),
            countExits=row['metrics'].get('count_exits'),addedLotProfit=row.get('pyramidProfit')) for row,review in matches],
            PT=None,PTReason='This study has no separate all-correct-target account replay.',
            PL=p_l,PLReceipt=best['id'] if best else None,PU=None,
            PLBasis='Best feasible improvement found among complete saved account replays. No upper bound established.',
            bestImprovement=p_l-p0 if p_l is not None else None,originalFeasible=any(row is original for row,_ in incumbents),
            observed=dict(distinctPositions=positions,heldDecisionBars=len(held),pricedActionBars=len(priced),
                pricedAddBars=sum(bool(r.get('pricedAdd')) for r in priced),
                pricedExitBars=sum(r.get('earlyExitCash') is not None for r in priced),blockingEvidence=dict(blocks),
                evidence='Resolved controller decisions from the original replay. A priced action is an opportunity, not a simulated fill.'))
    return impact


@dataclass(frozen=True)
class CountStudyPolicy:
    entry: str = 'original'
    entry_vol: str = 'norm'
    entry_sign: int = 1
    authorization: str = 'original'
    target: str = 'direction'
    add_vol: str = 'norm'
    add_sign: int = 1
    exit: str = 'original'
    exit_vol: str = 'norm'
    exit_sign: int = 1
    signal: str = 'change'
    kronos: str = 'K2'
    directional_fit: str = 'R30'
    volatility_fit: str = 'R30'
    add_history: str = 'R30'
    exit_history: str = 'R30'
    vol_history: str = 'R30'
    directional_weight: str = 'decay'
    volatility_weight: str = 'decay'
    add_weight: str = 'decay'
    exit_weight: str = 'decay'
    vol_weight: str = 'decay'
    rank: str = 'reference'
    omit: tuple = ()
    fit_window: int = 30
    half_life: float = 15.
    fitness_decay_unit: str = 'observations'
    fitness_latest_share: str = 'normalized'
    pyramid_sensitivity: float = 1.
    exit_sensitivity: float = 1.
    volatility_strength: float = 1.
    exit_window: int = 30
    add_window: int = 30
    exit_half_life: float = 15.
    add_half_life: float = 15.
    volatility_opening: bool = False
    volatility_exit_mode: str = 'original'
    volatility_exit_source: str = 'candles'
    volatility_exit_weight: float = 0.
    disable_native_additions: bool = False
    opening_basis: str = PLANNED_OPENING
    opening_allocation: float = 1.
    agreement_multiplier: float = 2.
    pyramid_strength: float = 1.

    def volatility_management(self):
        return dict(opening=self.volatility_opening, exit=self.volatility_exit_mode,
                    source=self.volatility_exit_source if self.volatility_exit_mode!='original' else 'candles',
                    weight=self.volatility_exit_weight if self.volatility_exit_mode!='original' else 0.,
                    disable_native_additions=self.disable_native_additions)

    def active(self, directional_models=(), volatility_models=()):
        spec=asdict(self)
        if self.opening_allocation==1.: spec.pop('opening_allocation')
        if self.pyramid_strength==1. or self.authorization!='raw': spec.pop('pyramid_strength')
        if self.agreement_multiplier==2. or self.authorization=='original' or self.target!='agreement_double':
            spec.pop('agreement_multiplier')
        if self.opening_basis==PLANNED_OPENING or self.authorization=='original': spec.pop('opening_basis')
        for field,base in (('fit_window',30),('half_life',15.),('pyramid_sensitivity',1.),('exit_sensitivity',1.),('volatility_strength',1.)):
            if spec[field]==base: spec.pop(field)
        entry_uses_v=self.entry not in ('original','direction')
        add_uses_v=self.authorization!='original' and (self.target!='direction' or self.authorization in ('joint','raw_gate','conditional'))
        exit_uses_v=self.exit in ('add','joint','conditional','protect')
        uses_d=self.entry in ('direction','add','multiply') or self.authorization!='original' or self.exit!='original'
        uses_v=entry_uses_v or add_uses_v or exit_uses_v
        if not entry_uses_v: spec.pop('entry_vol'); spec.pop('entry_sign')
        if not add_uses_v: spec.pop('add_vol'); spec.pop('add_sign')
        elif self.target in ('inverse_vol','inverse_var') and self.authorization in ('raw','adaptive'): spec.pop('add_vol')
        if not exit_uses_v or self.exit=='conditional':
            spec.pop('exit_vol'); spec.pop('exit_sign')
        if self.authorization=='conditional' and self.target=='direction':
            spec.pop('add_vol',None);spec.pop('add_sign',None)
        if self.authorization=='original': spec.pop('target')
        if self.authorization not in ('adaptive','joint','conditional'):
            spec.pop('add_history'); spec.pop('add_weight')
        if self.exit in ('original','fixed','protect','quantile_expansion') or self.exit in EXIT_COUNT_RULES:
            spec.pop('exit_history'); spec.pop('exit_weight'); spec.pop('rank')
        if not (self.entry=='authorize' or self.authorization in ('joint','raw_gate','conditional') or self.exit in ('joint','conditional')):
            spec.pop('vol_history'); spec.pop('vol_weight')
        if not uses_d:
            for field in ('kronos','directional_fit','directional_weight'): spec.pop(field)
        if not uses_v:
            for field in ('volatility_fit','volatility_weight','signal'): spec.pop(field)
        if self.fitness_decay_unit=='observations' or not any(
                spec.get(f'{key}_weight')=='decay' for key in ('directional','volatility')):
            spec.pop('fitness_decay_unit')
        if self.fitness_latest_share=='normalized' or not (uses_d or uses_v):
            spec.pop('fitness_latest_share')
        if not self.volatility_opening: spec.pop('volatility_opening')
        if self.volatility_exit_mode=='original':
            for field in ('volatility_exit_mode','volatility_exit_source','volatility_exit_weight'):
                spec.pop(field)
        if not self.disable_native_additions: spec.pop('disable_native_additions')
        # Preserve the identity of existing research receipts at their original settings.
        for role in ('exit', 'add'):
            if f'{role}_history' not in spec or spec[f'{role}_window'] == 30:
                spec.pop(f'{role}_window')
            if f'{role}_history' not in spec or spec[f'{role}_half_life'] == 15.:
                spec.pop(f'{role}_half_life')
        spec['omit']=sorted(m for m in self.omit if (uses_d and m in directional_models) or (uses_v and m in volatility_models))
        return spec

    def effective(self, directional_models=(), volatility_models=()):
        """Canonical behavior for new evaluations; historical receipt identities stay readable."""
        spec = self.active(directional_models, volatility_models)
        if not any(spec.get(f'{kind}_fit') == 'R30' for kind in ('directional', 'volatility')):
            spec.pop('fit_window', None)
        if not any(spec.get(f'{kind}_weight') == 'decay' for kind in ('directional', 'volatility')):
            spec.pop('half_life', None)
        for role in ('exit', 'add'):
            if spec.get(f'{role}_history') != 'R30':
                spec.pop(f'{role}_window', None)
            if spec.get(f'{role}_weight') != 'decay':
                spec.pop(f'{role}_half_life', None)
        if self.authorization not in ('adaptive', 'joint', 'conditional'):
            spec.pop('pyramid_sensitivity', None)
        if self.exit not in ('adaptive', 'add', 'conditional', 'joint'):
            spec.pop('exit_sensitivity', None)
        if self.authorization == 'original' or self.target not in ('add', 'multiply'):
            spec.pop('volatility_strength', None)
        return spec


def principal_balances(fills, *, count_add_orders=(), reduction_orders=()):
    from collections import deque
    lots_by_symbol={}
    invested=cash_used=0.
    for f in fills:
        lots=lots_by_symbol.setdefault((f.get('symbol'),f.get('constituentId')),deque())
        qty=float(f['quantity'])
        amount=qty*f['price']
        if qty<=0 or f['price']<=0: raise ValueError('Invalid simulated fill.')
        if f['side']=='buy':
            lots.append([qty,f['price'],bool(count_add_orders) and f['orderId'] in count_add_orders])
            invested+=amount
            cash_used+=amount
        elif f['side']=='sell':
            cash_used-=amount
            while qty>1e-9:
                if not lots: raise ValueError('Sell exceeds the recorded long inventory.')
                index=next((i for i,lot in enumerate(lots) if lot[2]),None) if reduction_orders and f['orderId'] in reduction_orders else 0
                if index is None: raise ValueError('Count reduction exceeds the recorded added inventory.')
                units,price,_=lots[index]
                sold=min(units,qty)
                invested-=sold*price
                qty-=sold
                lots[index][0]-=sold
                if lots[index][0]<=1e-9: del lots[index]
        else: raise ValueError('Unsupported simulated fill side.')
        cash_used+=f['tradeCost']
        yield f,invested,cash_used
