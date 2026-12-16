"""WorldView tool schemas, bounded provider reads, and view-control admission."""
# Entity: WorldView
# Relationship: Tests provider provenance and strict scoped globe commands without claiming live source or browser acceptance.
import asyncio
import httpx
import pytest

from app import main_worldview_operations as operations
from app.application_tool_error import ApplicationToolError


def test_worldview_catalog_contract():
    definitions = operations.main_worldview_operation_definitions(frozenset({'external-mcp'}), frozenset({'internal-runtime'}))
    read = next(item for item in definitions if item.canonical_id == 'worldview.read')
    action = next(item for item in definitions if item.canonical_id == 'worldview.action')
    assert read.access == 'read' and not read.grant_profiles
    assert action.grant_profiles == frozenset({'worldview'})
    assert 'projectId' in read.parameters_schema['properties']
    current = asyncio.run(operations.worldview_read(projectId='p'))
    ids = [row['id'] for row in current['sources']]
    assert len(ids) == len(set(ids))
    assert set(ids) == set(read.parameters_schema['properties']['source']['enum']) - {'catalog'}
    assert {'sites', 'satellites', 'launches', 'weather_alerts', 'radar_scenes', 'tanker_calls',
            'earthquakes', 'volcanoes', 'gulf_imagery', 'crude_stocks', 'crude_flows'} <= set(ids)


def test_worldsignals_no_unrestricted_commands_or_bad_bounds(monkeypatch):
    from app.python_models import worldsignals_client as client
    monkeypatch.setattr(client.subprocess, 'run', lambda *a, **kw: pytest.fail('Unexpected launch'))
    for args in ({'source': 'get_report'}, {'source': 'shell'}, {'source': 'weather_alerts', 'latitude': 0},
                 {'source': 'radar_scenes', 'latitude': 20, 'longitude': -70, 'radiusKm': 501},
                 {'source': 'radar_scenes', 'latitude': float('nan'), 'longitude': 0, 'radiusKm': 10}):
        with pytest.raises(ApplicationToolError):
            asyncio.run(operations.worldview_read(projectId='p', **args))


def test_map_has_only_measured_coordinates_and_aggregate_rows():
    base = {'projectId': 'p', 'provider': 'test', 'retrievedAt': '2026-12-01T00:00:00Z',
            'sourceUrl': 'https://example.org', 'sourceCount': 1, 'limitations': ['scope']}
    mapped = operations.map_observations(dict(base, source='volcanoes', records=[
        {'name': 'geo', 'country': 'example', 'location': {'longitude': 24, 'latitude': -8}}]))
    assert mapped['features'][0]['id'].startswith('volcanoes-')
    assert mapped['features'] == [{'id': mapped['features'][0]['id'], 'point': [24, -8], 'label': 'geo · example'}]
    mapped = operations.map_observations(dict(base, source='weather_alerts', records=[
        {'headline': 'zone', 'bbox': [-90, 31, -85, 32]}]))
    assert mapped['features'][0]['id'].startswith('weather_alerts-')
    assert mapped['features'] == [{'id': mapped['features'][0]['id'], 'bounds': [-90, 31, -85, 32], 'label': 'zone'}]
    mapped = operations.map_observations(dict(base, source='tanker_calls', records=[
        {'date': '2026-11-30', 'tankerCalls': 0}, {'date': '2026-11-29', 'missing': True}]))
    assert mapped['features'] == [] and '0 tanker calls' in mapped['rows'][0] and 'unavailable' in mapped['rows'][1]


def test_eia_signed_download_stays_at_eia_and_keeps_canonical_citation():
    from app.python_models.worldview_oil import _get, EIA
    async def request(location):
        def reply(req):
            if req.url.path.startswith('/secure/'):
                return httpx.Response(200, text='published')
            return httpx.Response(302, headers={'location': location})
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply), follow_redirects=False) as client:
            return await _get(client, EIA + 'psw00.json', {})
    text, url, _ = asyncio.run(request('https://ir.eia.gov/secure/wpsr/psw00.json?temporary=1'))
    assert text == 'published' and url == EIA + 'psw00.json'
    with pytest.raises(ValueError):
        asyncio.run(request('https://example.org/secure/wpsr/psw00.json?temporary=1'))


def test_oil_reporting_gap_does_not_turn_into_a_zero():
    from datetime import date
    from app.python_models.worldview_oil import _daily_calls
    observations = _daily_calls({'features': [{'attributes': {'date': '2026-11-12', 'total_portcalls_tanker': 0,
        'total_import_tanker': 0, 'total_export_tanker': 0}}]}, date(2026, 11, 11), date(2026, 11, 12))
    assert observations[0] == {'date': '2026-11-11', 'missing': True}
    assert not observations[1]['missing'] and observations[1]['tankerCalls'] == 0


def test_globe_observation_route_requires_internal_authentication():
    from app.graph_routes import worldview_observations
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as denied:
        asyncio.run(worldview_observations('p', 'earthquakes', secret=''))
    assert denied.value.status_code == 403


def test_launch_read_preserves_stale_status_and_source_coordinates(monkeypatch):
    client_class = httpx.AsyncClient
    def respond(request):
        assert str(request.url) == 'http://127.0.0.1:4174/api/launches'
        return httpx.Response(200, headers={'X-GEV-Cache': 'STALE-ERROR'}, json={'results': [{
            'id': 'launch-one', 'name': 'Published launch', 'net': '2026-01-01T12:00:00Z',
            'status': {'name': 'Success'}, 'url': 'https://example.org/launch-one',
            'launch_service_provider': {'id': 1, 'name': 'Provider'},
            'pad': {'name': 'Pad', 'latitude': '-39.26', 'longitude': '177.86'},
        }]})
    monkeypatch.setattr(operations.httpx, 'AsyncClient', lambda **kwargs: client_class(
        **kwargs, transport=httpx.MockTransport(respond)))
    result = asyncio.run(operations.worldview_read(projectId='project', source='launches'))
    assert result['stale'] is True and result['sourceAsOf'] is None
    assert result['records'][0]['location']['latitude'] == '-39.26'
    assert result['records'][0]['eventTime'] == '2026-01-01T12:00:00Z'
    assert result['records'][0]['sourceReference'] == 'https://example.org/launch-one'


@pytest.mark.parametrize('action,args', [
    ('fly_to_location', {'latitude': None, 'longitude': 1}),
    ('fly_to_location', {'latitude': 91, 'longitude': 1}),
    ('fly_to_location', {'latitude': 1}),
    ('fly_to_location', {'latitude': 1, 'longitude': 2, 'query': 'another place'}),
    ('fly_to_location', {'latitude': float('nan'), 'longitude': 2}),
    ('focus_satellites', {'noradIds': [True]}),
    ('focus_satellites', {'noradIds': [1, 1]}),
    ('zoom_to_globe', {'enabled': True}),
    ('set_layer_visibility', {'enabled': True}),
])
def test_invalid_actions_never_reach_transport(monkeypatch, action, args):
    from app import mcp_auth, backend_operation_transport
    monkeypatch.setattr(mcp_auth, 'internal_mcp_principal', lambda: {'projectId': 'p', 'ownerUserId': 'o'})
    def unexpected(*args, **kwargs):
        pytest.fail('Invalid action reached transport')
    monkeypatch.setattr(backend_operation_transport, 'request_backend_json', unexpected)
    with pytest.raises(ApplicationToolError):
        asyncio.run(operations.worldview_action(projectId='p', deckId='d', _callerCardId='c', action=action, arguments=args))


def test_action_preserves_scope_and_unconfirmed_result(monkeypatch):
    from app import mcp_auth, backend_operation_transport
    monkeypatch.setattr(mcp_auth, 'internal_mcp_principal', lambda: {'projectId': 'p', 'ownerUserId': 'o'})
    def send(method, route, payload, **kwargs):
        assert payload == {'projectId': 'p', 'ownerUserId': 'o', 'deckId': 'd', 'cardId': 'c',
                           'action': 'fly_to_location', 'arguments': {'latitude': 1, 'longitude': 2}}
        assert kwargs['require_internal_secret'] is True
        return {'ok': False, 'confirmed': False, 'error': 'worldview_result_unconfirmed'}
    monkeypatch.setattr(backend_operation_transport, 'request_backend_json', send)
    result = asyncio.run(operations.worldview_action(projectId='p', deckId='d', _callerCardId='c',
        action='fly_to_location', arguments={'latitude': 1, 'longitude': 2}))
    assert result['confirmed'] is False
    with pytest.raises(ApplicationToolError, match='scope'):
        asyncio.run(operations.worldview_action(projectId='other', deckId='d', _callerCardId='c', action='zoom_to_globe'))
