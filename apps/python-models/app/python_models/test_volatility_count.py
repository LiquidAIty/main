# Entity: Trading
# Relationship: Verifies the neutral band, native risk direction, and normalized volatility vote bounds.

import pytest

from app.python_models.volatility_count import ACTIVE_VOLATILITY_MODELS, normalized_volatility_count, volatility_ensemble_count, volatility_vote


def test_volatility_changes_compare_same_completed_variance_window():
    history = [1.0]*20+[2.0]*20
    assert volatility_vote(history,.5)['vote']==1
    assert volatility_vote(history,2.5)['vote']==0
    observation = volatility_vote(history,4.0)
    assert observation['vote']==-1
    assert observation['referenceVariance']==2.0
    assert observation['nextRollingVariance']==pytest.approx(2.1)
    assert observation['stableVarianceChange']==pytest.approx(.05)


def test_volatility_votes_skip_missing_measurements_and_keep_neutral_weight():
    assert normalized_volatility_count([(1,.8),(-1,.4),(0,.8),(1,None)])==pytest.approx(.2)
    assert normalized_volatility_count([(-1,.5),(-1,1)])==-1
    assert normalized_volatility_count([(1,0),(-1,None)]) is None


def test_default_volatility_ensemble_uses_no_intraday_realized_variance():
    evidence = {mid:{'status':'complete','forecastVote':1,'fit':{'fitFactor':.5}}
                for mid in ACTIVE_VOLATILITY_MODELS}
    evidence['har_rv.variance'] = {'status':'complete','forecastVote':-1,'fit':{'fitFactor':.5}}
    assert ACTIVE_VOLATILITY_MODELS==('markov.variance','garch.variance','gjr.variance')
    assert volatility_ensemble_count(evidence)==1
    assert volatility_ensemble_count({'har_rv.variance':evidence['har_rv.variance']}) is None
    assert volatility_ensemble_count(evidence,model_ids=('garch.variance','har_rv.variance'))==0
    evidence[ACTIVE_VOLATILITY_MODELS[0]] = {'status':'unavailable'}
    assert volatility_ensemble_count(evidence) is None
