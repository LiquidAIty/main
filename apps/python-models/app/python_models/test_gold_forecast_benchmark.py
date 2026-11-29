# Entity: Trading
# Relationship: Verifies that the historical COMEX benchmark remains readable and cannot issue current Count.

from importlib.util import module_from_spec,spec_from_file_location
from pathlib import Path

def test_frozen_gold_evidence_is_readable_and_marked_obsolete():
    path=Path(__file__).resolve().parents[4]/'scripts'/'benchmark-gold-forecasts.py'
    spec=spec_from_file_location('gold_forecast_archive',path)
    archive=module_from_spec(spec)
    spec.loader.exec_module(archive)
    fixture=archive.load_fixture()
    report=archive.archive_report(fixture)
    assert report['forecastIssues']==8 and report['modelSettings']==37
    assert report['originalDerivedCountStatus']=='obsolete_archive_only'
    assert report['referenceCount']==fixture['referenceCount']

