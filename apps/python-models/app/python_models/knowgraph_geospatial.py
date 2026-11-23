# Entity: KnowGraph
# Relationship: Retains WGS-84 location metadata on cited Know observations and reads a site's scoped history.

from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Literal
from urllib.parse import urlsplit

from neo4j.spatial import WGS84Point
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.python_models.knowgraph_graphiti_read_support import (
    graphiti_project_scope_ids, knowgraph_driver, neo4j_rows,
)
from app.python_models.knowgraph_know_contract import know_from_properties, safe_source_url


class SiteObservation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False, str_strip_whitespace=True)
    siteType: Literal['solar', 'data-center', 'other']
    longitude: float | None = Field(default=None, ge=-180, le=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    precision: Literal['facility', 'parcel', 'city', 'unresolved']
    region: str | None = Field(default=None, min_length=1, max_length=200)
    locationMethod: str | None = Field(default=None, min_length=1, max_length=200)
    metric: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=350)
    unit: str | None = Field(default=None, max_length=40)
    eventAt: str = Field(min_length=10, max_length=40)
    retrievedAt: str = Field(min_length=20, max_length=40)
    availableAt: str | None = Field(default=None, min_length=20, max_length=40)
    quality: Literal['observed', 'reported', 'inferred', 'unknown']
    access: str = Field(min_length=1, max_length=200)

    @field_validator('eventAt', 'retrievedAt', 'availableAt')
    @classmethod
    def check_time(cls, value, info):
        if value is None:
            return value
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None and not (info.field_name == 'eventAt' and len(value) == 10):
            raise ValueError('Explicit time zone required.')
        return value

    @model_validator(mode='after')
    def check_location(self):
        if self.precision == 'unresolved':
            if self.longitude is not None or self.latitude is not None:
                raise ValueError('Unresolved sites cannot have a point.')
        elif self.longitude is None or self.latitude is None:
            raise ValueError('A point requires both coordinates.')
        return self

    @property
    def event_time(self):
        parsed = datetime.fromisoformat(self.eventAt.replace('Z', '+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def observation_identity(observation, source):
    if not safe_source_url(source):
        raise ValueError('geo_observation_requires_credential_free_source')
    fields = observation.model_dump(exclude={'retrievedAt', 'availableAt'})
    for field in ('region', 'locationMethod'):
        if fields[field] is None:
            del fields[field]
    return sha256(json.dumps([source, fields], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def existing_observation(group, *, entity_id, entity_name, key):
    driver, database = knowgraph_driver()
    with driver, driver.session(database=database) as session:
        return session.run("""MATCH (site:Entity {group_id:$group}), (k:Know {group_id:$group, geo_observation_id:$key})
            WHERE site.uuid=k.entity_uuid AND (($entityId <> '' AND site.uuid=$entityId)
              OR ($entityId = '' AND toLower(site.name)=toLower($entityName)))
            RETURN site.uuid AS entity_uuid, site.name AS entity_name, k.uuid AS know_uuid, k.content_hash AS content_hash
            LIMIT 1""", group=group, key=key, entityId=entity_id or '', entityName=entity_name or '').single()


def attach_site_observation(group, know_id, site_id, observation, key, passage_id=None):
    driver, database = knowgraph_driver()
    point = None if observation.precision == 'unresolved' else WGS84Point((observation.longitude, observation.latitude))
    with driver, driver.session(database=database) as session:
        row = session.run("""MATCH (k:Know {group_id:$group, uuid:$knowId, entity_uuid:$siteId})
            WHERE k.geo_observation_id IS NULL OR k.geo_observation_id=$key
            SET k.geo_point=$point, k.geo_observation_id=$key, k.geo_event_at=$eventAt,
                k.geo_metric=$metric, k.geo_observation=$observation, k.geo_passage_id=$passageId
            RETURN k.uuid AS knowId""", group=group, knowId=know_id, siteId=site_id, key=key,
            point=point, eventAt=observation.event_time, metric=observation.metric,
            observation=observation.model_dump_json(), passageId=passage_id).single()
        if row is None:
            raise ValueError('geo_observation_requires_distinct_cited_know')


def read_site_observations(project_id, *, site_id=None, query=None, longitude=None, latitude=None, radius_km=None):
    scope = graphiti_project_scope_ids(project_id)
    if not scope:
        raise ValueError('geo_project_scope_required')
    term = (query or '').strip().casefold()
    if len(term) > 150:
        raise ValueError('geo_site_query_invalid')
    center = None
    if any(item is not None for item in (longitude, latitude, radius_km)):
        if longitude is None or latitude is None or radius_km is None or not (
            -180 <= longitude <= 180 and -90 <= latitude <= 90 and 0 < radius_km <= 1000
        ):
            raise ValueError('geo_radius_requires_valid_wgs84_center_and_radius')
        center = WGS84Point((longitude, latitude))
    driver, database = knowgraph_driver()
    with driver, driver.session(database=database) as session:
        rows = neo4j_rows(session.run("""MATCH (k:Know), (site:Entity)
            WHERE k.group_id IN $groups AND site.group_id=k.group_id AND site.uuid=k.entity_uuid
              AND k.geo_observation_id IS NOT NULL AND ($siteId IS NULL OR site.uuid=$siteId)
              AND ($center IS NULL OR point.distance(k.geo_point,$center) <= $radius)
              AND ($term='' OR toLower(site.name) CONTAINS $term OR EXISTS {
                  MATCH (site)-[r:RELATES_TO]-(other:Entity)
                  WHERE r.group_id=site.group_id AND other.group_id=site.group_id
                    AND k.uuid IN coalesce(r.supporting_know_uuids, [])
                    AND toLower(other.name) CONTAINS $term
              })
            RETURN site.uuid AS siteId, site.name AS name, k.uuid AS knowId, properties(k) AS know,
                   k.geo_observation AS geo, k.geo_point.longitude AS longitude,
                   k.geo_point.latitude AS latitude, k.geo_passage_id AS passageId
            ORDER BY k.geo_event_at DESC,k.created_at DESC,k.uuid ASC LIMIT 150""", groups=scope,
            siteId=site_id, term=term, center=center, radius=(radius_km or 0)*1000))
    sites = {}
    for row in rows:
        know = know_from_properties(row['know'])
        if not know:
            continue
        geo = SiteObservation.model_validate_json(row['geo']).model_dump()
        site = sites.setdefault(row['siteId'], {'siteId': row['siteId'], 'name': row['name'], 'observations': []})
        if len(site['observations']) < 20:
            coordinates = [row['longitude'], row['latitude']]
            has_point = geo['precision'] != 'unresolved' and all(coordinate is not None for coordinate in coordinates)
            site['observations'].append({**geo, 'knowId': row['knowId'],
                'geometryId': row['knowId'] if has_point else None, 'crs': 'EPSG:4326' if has_point else None,
                'geometry': {'type': 'Point', 'coordinates': coordinates} if has_point else None,
                'sourcePassageId': row['passageId'], 'citation': know['citation'], 'observation': know['observation']})
    for site in sites.values():
        previous = {}
        for item in reversed(site['observations']):
            prior = previous.get(item['metric'])
            if prior:
                item['previousKnowId'] = prior['knowId']
                item['previousValue'] = prior['value']
            previous[item['metric']] = item
        site['latest'] = site['observations'][0]
    return {'status': 'available', 'sites': list(sites.values()), 'geometrySupport': 'WGS84Point'}


def check_site_sources(site):
    """Probe headers of already cited public pilot sources, without reinterpreting a record."""
    import httpx

    hosts = {'www.eia.gov', 'apps.ecology.wa.gov'}
    sources = dict.fromkeys(item['citation']['url'] for item in site['observations'])
    results = []
    for url in list(sources)[:4]:
        status, changed_at = 'not_configured', None
        if safe_source_url(url) and urlsplit(url).hostname in hosts:
            try:
                response = httpx.head(url, timeout=6, follow_redirects=False)
                response.raise_for_status()
                status, changed_at = 'reachable', response.headers.get('last-modified')
            except httpx.HTTPError:
                status = 'source_unavailable'
        results.append({'url': url, 'status': status, 'checkedAt': datetime.now(timezone.utc).isoformat(),
                        'providerLastModified': changed_at})
    return results
