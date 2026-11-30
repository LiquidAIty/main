# Entity: Trading
# Relationship: Selects the volatility roster, grades and normalizes its variance votes, and converts the total into an investment multiplier.

from math import fsum, isfinite
from statistics import median


CLOSE_BASED_VOLATILITY_MODELS = (
    'markov.variance',
    'garch.variance',
    'egarch.variance',
    'gjr.variance',
    'ewma.variance',
)
ACTIVE_VOLATILITY_MODELS = tuple(model for model in CLOSE_BASED_VOLATILITY_MODELS
                                 if model not in ('egarch.variance','ewma.variance'))


def volatility_vote(completed_variances, next_variance, *, window=20):
    """Compare the next rolling variance to the current one in the model's native units."""
    if type(window) is not int or window<1:
        raise ValueError('Volatility Count requires a positive whole-session window.')
    past = completed_variances[-2*window:]
    if (len(past)!=2*window or not isfinite(next_variance) or next_variance<0
            or any(not isfinite(value) or value<0 for value in past)):
        raise ValueError('Volatility Count requires complete nonnegative native variance observations.')
    earlier, current = past[:window], past[window:]
    reference = fsum(current)/window
    stable_change = median(abs(new-old)/window for old,new in zip(earlier,current,strict=True))
    change = (next_variance-current[0])/window
    vote = 1 if change < -stable_change else -1 if change > stable_change else 0
    return dict(vote=vote,referenceVariance=reference,nextRollingVariance=reference+change,
                stableVarianceChange=stable_change)


def normalized_volatility_count(votes):
    """Keep neutral votes in the denominator and skip models without measured fitness."""
    measured = [(vote,fit) for vote,fit in votes if fit is not None]
    if any(type(vote) is not int or vote not in (-1,0,1) or not isfinite(fit) or not 0<=fit<=1
           for vote,fit in measured):
        raise ValueError('Invalid measured volatility vote.')
    total = fsum(fit for _,fit in measured)
    return fsum(vote*fit for vote,fit in measured)/total if total else None


def volatility_ensemble_count(evidence, *, model_ids=ACTIVE_VOLATILITY_MODELS):
    """Score a fixed roster once every selected model has a forecast and measured fitness."""
    votes = []
    for model_id in model_ids:
        record = evidence.get(model_id)
        if not record or record['status']!='complete':
            return None
        fitness = record['fit']['fitFactor']
        if fitness is None:
            return None
        votes.append((record['forecastVote'],fitness))
    return normalized_volatility_count(votes)


def volatility_multiplier(count):
    if count is None:
        return 1.0
    if type(count) not in (int, float) or not isfinite(count) or not -1 <= count <= 1:
        raise ValueError('Volatility Count must be a finite number between -1 and 1.')
    return 1.0 + count
