# Entity: KnowGraph
# Relationship: Tests geographic bounds, retry identity, and chronological projection under the existing Project scope.

from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.python_models import knowgraph_geospatial as geo


def observed(**overrides):
    return geo.SiteObservation.model_validate({
        'siteType': 'data-center', 'longitude': -119.878670, 'latitude': 47.237072,
        'precision': 'facility', 'metric': 'permit_status', 'value': 'coverage issued', 'quality': 'reported',
        'eventAt': '2026-01-01', 'retrievedAt': '2026-11-22T18:00:00Z', 'access': 'Public agency data', **overrides,
    })


def test_observation_identity_reuses_unchanged_retrieval_and_preserves_actual_changes():
    source = 'https://apps.ecology.wa.gov/paris/FacilityDetails.aspx?FacilityId=100002672'
    key = geo.observation_identity(observed(), source)
    assert geo.observation_identity(observed(retrievedAt='2026-11-23T18:00:00Z'), source) == key
    assert geo.observation_identity(observed(value='coverage ended'), source) != key
    with pytest.raises(ValidationError):
        observed(longitude=181)
    with pytest.raises(ValueError):
        geo.observation_identity(observed(), 'https://example.org/ref?token=secret&api_key=invalid')


def test_region_only_observation_cannot_supply_a_pin():
    region = observed(precision='unresolved', longitude=None, latitude=None, region='Milam County, Texas',
                      availableAt='2026-11-20T16:00:00Z')
    assert region.region == 'Milam County, Texas'
    assert region.availableAt != region.retrievedAt
    with pytest.raises(ValidationError, match='Unresolved sites cannot have a point'):
        observed(precision='unresolved')
    with pytest.raises(ValidationError, match='A point requires both coordinates'):
        observed(longitude=None)


def test_timeline_uses_existing_knows_longitude_first_and_scoped_distance(monkeypatch):
    older = observed(value='proposal', eventAt='2024-08-19')
    newer = observed()
    know = {'observation': 'Reported permit state.', 'interpretation': 'Construction evidence.',
            'citation_url': 'https://example.org/facility', 'citation_title': 'Registry',
            'citation_publisher': 'Agency', 'citation_evidence': 'Permit status: active.'}
    rows = [{'siteId': 'site-one', 'name': 'Registry facility', 'knowId': ident, 'know': know,
             'geo': content.model_dump_json(), 'longitude': content.longitude, 'latitude': content.latitude,
             'passageId': None} for ident, content in [('newer', newer), ('earlier', older)]]

    def run(query, **bindings):
        assert "point.distance" in query and bindings['groups'] == ['liquidaity-proj-a']
        assert bindings['center'].longitude == -119.88 and bindings['center'].latitude == 47.23
        return SimpleNamespace(data=lambda: rows)

    driver = SimpleNamespace(session=lambda **_: nullcontext(SimpleNamespace(run=run)))
    monkeypatch.setattr(geo, 'knowgraph_driver', lambda: (nullcontext_wrapper(driver), 'neo4j'))
    result = geo.read_site_observations('proj-a', longitude=-119.88, latitude=47.23, radius_km=10)
    site = result['sites'][0]
    assert site['latest']['previousKnowId'] == 'earlier'
    assert site['latest']['previousValue'] == 'proposal'
    assert site['latest']['geometry']['coordinates'] == [-119.878670, 47.237072]


class nullcontext_wrapper(nullcontext):
    def session(self, **kwargs):
        return self.enter_result.session(**kwargs)
