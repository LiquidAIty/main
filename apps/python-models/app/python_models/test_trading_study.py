"""Study bookkeeping checks; fixtures do not establish forecast performance."""
# Entity: Trading
# Relationship: Verifies frozen-study denominators, equal-window weighting, immutable identities and bounded event matching without invoking a model.

import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('trading_study',Path(__file__).resolve().parents[4]/'scripts/trading-forecast-study.py')
study=importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


def row(window,error=1,hit=True,available=True):
    return dict(symbol='SPY',window=window,outcome=dict(actualDirection=1),
        metrics=dict(quality=dict(status='available'),valid=dict(terminalDirectionCorrect=hit,
            terminalReturnError=error,normalizedMae=error)) if available else None)


def test_unavailable_forecast_stays_in_scheduled_denominator():
    rank=study.rank_trials([row('a'),row('b',available=False)])
    assert rank[:2]==(-.5,-.5)


def test_each_market_window_has_equal_error_weight():
    first=study.rank_trials([row('a',10),row('b',2)])
    replicated=study.rank_trials([row('a',10),*[row('b',2) for _ in range(5)]])
    assert first==replicated and first[2:]==(6.,6.)


def test_greedy_inactive_parameters_do_not_count_as_new_cases():
    base={**study.baseline('1Hour'),'top_k':1}
    assert study.canonical(base)==study.canonical({**base,'seed':447,'temperature':1.5,'top_p':.5})
    assert study.canonical(base)['top_p']==1.


def test_mixed_matrix_has_exact_unique_bounded_coverage():
    for tf in study.FRAMES:
        used=set()
        for symbol in ('RDW','SPY'):
            configs=study.configurations(tf,symbol,used)
            mixed=[c for factor,c in configs if factor=='mixed']
            assert len(mixed)==32
            assert all(c['horizon']==study.baseline(tf)['horizon'] for c in mixed)
            assert all(c['history_limit']<=256 or c['sample_count']<=8 for c in mixed)
            keys={study.digest(c) for c in mixed}
            assert not used&keys
            used|=keys
        assert len(used)==64


def test_flip_matching_is_direction_specific_one_to_one():
    actual=[dict(direction=d) for d in ('up','down','down','up','up')]
    predicted=[dict(direction=d) for d in ('down','down','up','up','down')]
    result=study.events('up',actual,predicted)
    assert result['matched']==2 and result['falseWarnings']==1
    assert result['missedFlips']==0 and result['signedLagBars']==[-1,-1]


def test_no_actual_reversal_is_not_reversal_skill():
    result=study.events('up',[dict(direction='up')]*5,[dict(direction='up')]*5)
    assert result['matched']==0 and result['recall'] is None and result['precision'] is None


def test_missing_expected_case_prevents_completed_coverage(tmp_path,monkeypatch):
    monkeypatch.setattr(study,'dataset',lambda *args:({'snapshotHash':'frozen'},None))
    with pytest.raises(RuntimeError,match='Incomplete scheduled coverage'):
        study.require_cases(tmp_path,[(tmp_path,'SPY','1Hour',dict(id='1Hour-00'),study.baseline('1Hour'),'fixed')])


def test_changed_cutoff_cannot_reuse_same_case(tmp_path,monkeypatch):
    monkeypatch.setattr(study,'dataset',lambda *args:({'snapshotHash':'frozen'},None))
    monkeypatch.setattr(study,'read',lambda *args:{'1Hour':[dict(id='1Hour-00',cutoff='changed')]})
    trial=dict(symbol='SPY',timeframe='1Hour',window='1Hour-00',snapshot='frozen',cutoff='original')
    with pytest.raises(AssertionError,match='cutoff drift'):
        study.verify_trial(tmp_path,trial)


def test_existing_manifest_does_not_hide_missing_inputs(tmp_path,monkeypatch):
    (tmp_path/'manifest.json').write_text('{}')
    def missing(*args): raise FileNotFoundError('frozen snapshot absent')
    monkeypatch.setattr(study,'preflight',missing)
    with pytest.raises(FileNotFoundError): study.prepare(tmp_path)
