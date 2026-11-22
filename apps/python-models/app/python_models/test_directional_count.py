# Entity: Trading
# Relationship: Verifies signed votes, evidence exclusions and the optional strategy rule without model execution.

import pytest

from app.python_models.directional_count import DirectionalCountSetup, directional_count
from app.python_models.forecast_components import COMPONENTS, directional_adapter, forecast_recipe
from app.python_models.indicator_bot_rules import SignedCountCondition
from app.python_models.trading_forecast_qualification import QUALIFICATION_RULE
from app.python_models.workbench_bots import ForecastContext


ORIGIN = '2026-10-01T20:00:00-04:00'
SCOPE = dict(symbol='RDW', timeframe='1Day', horizon=1, cutoff=ORIGIN)


def forecast(key, value, receipt, *, mode='reconstructed', issued='2026-11-21T01:00:00Z'):
    result = dict(**SCOPE, component=key, forecastId=receipt, evidenceMode=mode, issuedAt=issued,
                  targets=['2026-10-02T04:00:00Z'], targetAvailability=['2026-10-03T00:00:00Z'],
                  origin={'close':100.0}, status='complete', modelRecipe=forecast_recipe(COMPONENTS[key],'1Day'),
                  marketData=dict(symbol='RDW', timeframe='1Day', feed='iex', adjustment='raw'))
    result['native'] = dict(value=value)
    if key.startswith('kronos-'):
        result['native']['candles'] = {'chart':{'steps':[{'timestamp':result['targets'][0]}]}}
    return result


def score(results, **options):
    qualifications = options.pop('qualifications',None)
    live_at = options.pop('live_at',None)
    if qualifications is None:
        qualifications = {key:qualify(key,row) for key,row in results.items()}
    setup = DirectionalCountSetup(enabled=True, fixedLogReturnBand=.002,
                                  models=options.pop('models', [{'component':key} for key in results]), **options)
    return directional_count(setup, results, **SCOPE, qualifications=qualifications, live_at=live_at)


def qualify(key, row, **updates):
    return dict({'rule':QUALIFICATION_RULE,'status':'PASS','availableAt':ORIGIN,'latestLabelAt':ORIGIN,
                 'interpretation':directional_adapter(COMPONENTS[key]),'fixedLogReturnBand':.002,
                 **{field:row[field] for field in ('symbol','timeframe','horizon','marketData','modelRecipe')}},**updates)


def test_kronos_distinct_votes_are_counted_once_and_share_a_family():
    k = ['kronos-small.ohlc', 'kronos-mini.ohlc']
    results = {key: forecast(key, -.04, key) for key in k}
    full = score(results, familyPolicy='all', models=[dict(component=k[0],weight=2.0),dict(component=k[1])])
    assert (full['signedCount'], full['distinctFamilies'], full['weightedCount']) == (-2, 1, -3)
    assert score(results,familyPolicy='one-per-family',representatives={'kronos':k[1]})['signedCount'] == -1
    results[k[1]]['nativeExecutionId'] = k[0]
    assert score(results, familyPolicy='all')['signedCount'] == -1
    assert score(results, qualification='show', qualifications={})['signedCount'] is None


def test_best_qualified_family_member_waits_and_never_borrows_a_vote():
    bolt = forecast('bolt.sequence', .05, 'bolt')
    chronos = forecast('chronos2.sequence', -.08, 'chronos')
    q = {'bolt.sequence':qualify('bolt.sequence',bolt,skill=.1),
         'chronos2.sequence':qualify('chronos2.sequence',chronos,skill=.2)}
    absent = score({'bolt.sequence':bolt}, qualifications=q)
    assert absent['signedCount'] is None and absent['qualifiedModels'] == 2
    assert absent['representatives'] == {'chronos':'chronos2.sequence'}
    assert score({'bolt.sequence':bolt,'chronos2.sequence':chronos},qualifications=q)['signedCount'] == -1


def test_live_update_excludes_future_acceptance_and_expired_forecast():
    key = 'ridge.return'
    r = forecast(key,.06,'a',mode='issued',issued='2026-10-02T01:00:00Z')
    assert score({key:r},live_at='2026-10-02T01:10:00Z')['signedCount'] == 1
    assert score({key:r},live_at='2026-10-03T00:00:00Z')['signedCount'] is None
    q = qualify(key,r,availableAt='2026-10-02T02:00:00Z')
    assert score({key:r},qualifications={key:q},live_at='2026-10-02T01:10:00Z')['signedCount'] is None
    assert score({key:r},qualifications={key:q},live_at='2026-10-02T02:10:00Z')['signedCount'] == 1
    assert score({key:r},qualifications={key:dict(q,status='FAIL')},live_at='2026-10-02T02:10:00Z')['signedCount'] is None


@pytest.mark.parametrize(('value', 'wanted'), [(.002,0),(-.002,0),(-.00201,-1),(.00201,1)])
def test_terminal_band_uses_log_returns(value, wanted):
    assert score({'ridge.return':forecast('ridge.return',value,'a')})['signedCount'] == wanted


def test_balanced_neutral_and_unavailable_remain_distinct():
    r = forecast('ridge.return', -.1, 'a')
    d = forecast('gaussiannb.direction', 2, 'b')
    assert score({'ridge.return':r,'gaussiannb.direction':d})['zeroKind'] == 'balanced'
    d['native']['value'] = [0.1, 0.8, 0.1]
    assert score({'gaussiannb.direction':d})['zeroKind'] == 'neutral'
    d['native']['value'] = [0.45, 0.45, 0.1]
    assert score({'gaussiannb.direction':d})['signedCount'] is None
    r['evidenceMode'] = 'issued'
    assert score({'ridge.return':r})['signedCount'] is None


@pytest.mark.parametrize(('policy', 'allowed'), [('block',False),('bypass',True)])
def test_zero_equals_rule_does_not_match_missing(policy, allowed):
    rule = SignedCountCondition(kind='signed_count',setup=DirectionalCountSetup(enabled=True),
                                comparison='eq',threshold=0,onUnavailable=policy)
    result = {'count': {'normalized':{'signedCount':None}}}
    assert ForecastContext(result,('count',),rule).entry() == (allowed,['count'])
    result['count']['normalized'].update(signedCount=0,admittedVotes=1,qualifiedVotes=0)
    assert ForecastContext(result,('count',),rule).entry() == (True,[])
