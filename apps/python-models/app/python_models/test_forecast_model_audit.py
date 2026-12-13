# Entity: Trading
# Relationship: Checks the model review covers the live catalog and retains distinct native measurement and archive evidence contracts.

from contextlib import nullcontext
from unittest.mock import Mock
from uuid import UUID

from app.python_models import forecast_model_audit as audit
from app.python_models.forecast_components import COMPONENTS


def test_model_review_covers_catalog_and_keeps_exact_scoped_receipts(monkeypatch):
    forecast_id = UUID('1d34cbfa-1e9c-4105-8695-a4505d9fb7ef')
    cursor, connection = Mock(), Mock()
    connection.cursor.return_value = nullcontext(cursor)
    cursor.fetchall.return_value = [{'forecast_id': forecast_id, 'component': 'lightgbm.barrier',
                                     'phase': 'current', 'native_value': 2}]
    monkeypatch.setattr(audit, 'connect_postgres', lambda: nullcontext(connection))
    report = audit.read_forecast_model_audit('project', 'deck', 'quant')
    rows = {row['id']: row for row in report['models']}
    assert report['modelCount'] == len(COMPONENTS) == len(rows)
    assert set(rows) == set(COMPONENTS)
    assert cursor.execute.call_args.args[1] == ('project', 'deck', 'quant', list(COMPONENTS))
    assert rows['lightgbm.barrier']['savedReceipts'][0]['forecast_id'] == str(forecast_id)
    assert rows['lightgbm.barrier']['disposition'] == 'REFERENCE'
    assert rows['jev.direction_sequence']['disposition'] == 'CANDIDATE'
    assert rows['llm.direction_sequence']['disposition'] == 'CANDIDATE'
    for key in ('jev.direction_sequence', 'llm.direction_sequence'):
        assert rows[key]['implementation'] == 'forecast_jev.py'
        assert rows[key]['sourceSha256'] == audit._source_hash('forecast_jev.py')
    assert rows['analogue.direction']['supportedFrames'] == ['5Min', '15Min', '30Min', '1Hour']
    assert rows['analogue.direction']['recipe'] == audit.forecast_recipe(COMPONENTS['analogue.direction'], '5Min')
    assert rows['garch.variance']['disposition'] == 'VOLATILITY'
    assert rows['har_rv.variance']['supportedFrames'] == ['1Day']
    assert rows['lambdarank.ranking']['disposition'] == 'SELECTION'
    assert rows['lambdarank.ranking']['study']['sample']['prediction']
    assert rows['ridge.return']['units'] != rows['markov.variance']['units']
    assert 'marginal median' in rows['bolt.sequence']['nativeOutput']
    assert 'point head' in rows['timesfm.sequence']['nativeOutput']
    assert 'jev.relative' not in rows


def test_archive_distinguishes_retest_completion_from_original_failure():
    archive = audit._archive()
    assert archive['study']['receipts'] == 5966
    assert archive['study']['successfulOutputs'] == 5615
    assert archive['study']['notAttempted'] == 6034
    for component in ('dlinear.return', 'tcn.quantiles'):
        runs = archive['models'][component]['workbenchRuns']
        assert any(run['status'] == 'error' for run in runs)
        assert any(run['status'] == 'complete' for run in runs)
    sample = archive['models']['ridge.return']['study']['sample']
    assert sample['source'].endswith('.json') and sample['recipeHash']
