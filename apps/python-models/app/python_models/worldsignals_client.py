"""Bounded WorldSignals source reads for the original WorldView Card."""
# Entity: WorldView
# Relationship: Runs the installed Shadowbroker public Earth readers on demand and projects their records for the existing globe and CLI.

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone

from app.application_tool_error import ApplicationToolError

IMAGE = "ghcr.io/bigbodycobain/shadowbroker-backend@sha256:3ba124e59463fed4296fbd872d65dd3cce432911264950fb3fc8a3d144e608b5"
SOURCES = {
    "earthquakes": ("USGS", "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson",
                    "Up to 50 recent magnitude 2.5+ reports. Source event time is omitted by this reader."),
    "weather_alerts": ("NWS", "https://api.weather.gov/alerts/active?status=actual",
                       "Active US alerts with polygons. An extent is not an affected-site assessment."),
    "volcanoes": ("Smithsonian GVP", "https://webservices.volcano.si.edu/geoserver/GVP-VOTW/wfs",
                  "Holocene reference catalog. Inclusion does not imply recent activity."),
    "radar_scenes": ("ASF / Sentinel-1", "https://api.daac.asf.alaska.edu/services/search/param",
                     "Up to 30 radar scene metadata records for the supplied area in 30 days. No imagery or fill measurements."),
}

# Only this constant reaches the Python interpreter. A fixed command and validated
# numbers travel independently as JSON on stdin. Never launch the vendor web stack.
_READER = """
import json, sys
request = json.load(sys.stdin)
name = request['source']
if name == 'radar_scenes':
    from services.sar.sar_aoi import SarAoi
    from services.sar.sar_catalog_client import search_scenes_for_aoi
    area = SarAoi('region', 'Observation', '', request['latitude'], request['longitude'], request['radiusKm'])
    rows = [scene.to_dict() for scene in search_scenes_for_aoi(area, lookback_hours=720, max_results=30)]
    stamp = None
else:
    from services.fetchers import earth_observation as earth
    from services.fetchers._store import latest_data, source_timestamps
    read = {'earthquakes': earth.fetch_earthquakes, 'weather_alerts': earth.fetch_weather_alerts,
            'volcanoes': earth.fetch_volcanoes}[name]
    read()
    rows = latest_data.get(name) or []
    stamp = source_timestamps.get(name)
print(json.dumps({'records': rows, 'sourceRead': stamp}, allow_nan=False))
"""


def _record(source, item):
    if source == "weather_alerts":
        # A compact extent lets the existing fly_to_location action frame the
        # returned polygon. Preserve the alert ID rather than invent a point.
        geom = item["geometry"]
        rings = geom["coordinates"]
        if geom["type"] == "MultiPolygon":
            rings = [ring for polygon in rings for ring in polygon]
        elif geom["type"] != "Polygon":
            raise ValueError("Unknown alert geometry")
        points = [p for ring in rings for p in ring]
        lons, lats = [p[0] for p in points], [p[1] for p in points]
        return {**{k: item.get(k) for k in ("id", "event", "severity", "certainty", "headline", "expires")},
                "bbox": [min(lons), min(lats), max(lons), max(lats)]}
    if source == "radar_scenes":
        return {k: item.get(k) for k in ("scene_id", "platform", "time", "mode", "level", "bbox", "provider")}
    lat, lon = float(item["lat"]), float(item["lng"])
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Invalid coordinates")
    fields = ("id", "place", "mag") if source == "earthquakes" else (
        "name", "type", "country", "region", "elevation", "last_eruption_year")
    return {**{key: item.get(key) for key in fields}, "location": {"latitude": lat, "longitude": lon}}


def worldsignals_command(source, *, query="", limit=20, longitude=None, latitude=None, radiusKm=None):
    if source not in SOURCES or type(limit) is not int or not 1 <= limit <= 50 or len(query) > 200:
        raise ApplicationToolError("worldview_filter_invalid")
    request = {"source": source}
    if source == "radar_scenes":
        if (not all(type(n) in (int, float) and math.isfinite(n) for n in (longitude, latitude, radiusKm))
                or not -180 <= longitude <= 180 or not -90 <= latitude <= 90 or not 1 <= radiusKm <= 500):
            raise ApplicationToolError("worldview_radar_requires_center_and_radius_km_1_to_500")
        request.update(longitude=longitude, latitude=latitude, radiusKm=radiusKm)
    elif any(value is not None for value in (longitude, latitude, radiusKm)):
        raise ApplicationToolError("worldview_coordinates_unsupported_for_source")
    docker = shutil.which("docker")
    if not docker:
        raise ApplicationToolError("worldview_shadowbroker_docker_unavailable")
    args = [docker, "run", "--rm", "-i", "--pull=never", "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--tmpfs", "/app/data:rw,noexec,nosuid,size=32m,uid=1001",
            "--user", "1001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "64", "--memory=512m", "--cpus=1", "--entrypoint", "python", IMAGE, "-B", "-c", _READER]
    try:
        run = subprocess.run(args, input=json.dumps(request).encode(), stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=90, check=True)
        if len(run.stdout) > 12 * 1024 * 1024:
            raise ValueError("Source response too large")
        data = json.loads(run.stdout.splitlines()[-1])
        if not data["records"]:
            # These vendor functions also return [] on upstream failure.
            raise ApplicationToolError("worldview_shadowbroker_no_confirmed_observations:" + source)
        rows = [_record(source, row) for row in data["records"]]
        stamp = data.get("sourceRead")
        if stamp:
            stamp = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).isoformat()
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ApplicationToolError(f"worldview_shadowbroker_unavailable:{source}:{type(exc).__name__}") from None
    needle = query.strip().casefold()
    matches = [r for r in rows if not needle or any(needle in str(v).casefold() for v in r.values())]
    provider, url, scope = SOURCES[source]
    return {"source": source, "provider": provider, "adapter": "Shadowbroker", "image": IMAGE,
            "sourceUrl": url, "retrievedAt": datetime.now(timezone.utc).isoformat(),
            "sourceReadAt": stamp, "sourceAsOf": None, "sourceCount": len(rows),
            "matchedCount": len(matches), "truncated": len(matches) > limit, "records": matches[:limit],
            "limitations": [scope, "The fetch time does not establish the time of an event or its first publication."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=tuple(SOURCES))
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--query", default="")
    parser.add_argument("--latitude", type=float)
    parser.add_argument("--longitude", type=float)
    parser.add_argument("--radius-km", type=float, dest="radiusKm")
    print(json.dumps(worldsignals_command(**vars(parser.parse_args())), ensure_ascii=False, allow_nan=False))
