"""Main request-context and WorldView application operations."""
# Entity: WorldView
# Relationship: Publishes native, WorldSignals and physical-economy reads plus view-only globe actions alongside Main's Project capability control.

from __future__ import annotations

import asyncio
import json
import math
import os
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from typing import Any
import httpx
from app.application_tool_error import ApplicationToolError
from app.backend_operation_transport import validated_backend_origin
from app.python_models.operation_definition import OperationDefinition
from app.python_models.worldsignals_client import SOURCES as WORLD_SIGNALS, worldsignals_command
from app.python_models.worldview_oil import OIL_REGION, OIL_SOURCES, read_oil
from mcp.types import TextContent
from jsonschema import validate, ValidationError

_SATELLITE_GROUPS = ("stations", "visual", "gps-ops", "glo-ops", "galileo", "geo", "starlink", "active")
_READ_SOURCES = ("catalog", "satellites", "launches", "sites", *WORLD_SIGNALS, *OIL_SOURCES)
_ACTION_FIELDS = {
    "source": {"type": "string", "enum": ["sites", *WORLD_SIGNALS, *OIL_SOURCES]},
    "siteId": {"type": "string", "pattern": "^[0-9a-fA-F-]{36}$"},
    "latitude": {"type": "number", "minimum": -90, "maximum": 90},
    "longitude": {"type": "number", "minimum": -180, "maximum": 180},
    "query": {"type": "string", "minLength": 1, "maxLength": 200},
    "rangeM": {"type": "number", "minimum": 100, "maximum": 20000000},
    "viewMode": {"type": "string", "enum": ["overview", "close"]},
    "noradIds": {"type": "array", "maxItems": 50, "uniqueItems": True,
                 "items": {"type": "integer", "minimum": 1, "maximum": 9007199254740991}},
    "direction": {"type": "string", "enum": ["in", "out"]},
    "amount": {"type": "string", "enum": ["little", "medium", "lot"]},
    "scope": {"type": "string", "enum": ["selected", "auto", "in_view"]},
    "limit": {"type": "integer", "minimum": 1, "maximum": 12},
}
_ACTION_ARGUMENTS = {
    "show_observations": (["source", "siteId", "query"], ["source"]),
    "get_current_view_state": ([], []), "zoom_to_globe": ([], []),
    "get_entity_context": (["scope", "limit"], ["scope"]),
    "adjust_camera_zoom": (["direction", "amount"], ["direction"]),
    "fly_to_location": (["latitude", "longitude", "query", "rangeM", "viewMode"], []),
    "focus_satellites": (["noradIds"], ["noradIds"]),
}


async def worldview_action(*, projectId: str, deckId: str, _callerCardId: str,
                           action: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """One bounded request to the already-mounted Project globe, never agent delivery."""
    from app import mcp_auth
    from app.backend_operation_transport import request_backend_json

    principal = mcp_auth.internal_mcp_principal() or {}
    if principal.get("projectId") != projectId or not principal.get("ownerUserId"):
        raise ApplicationToolError("worldview_project_scope_required")
    if action not in _ACTION_ARGUMENTS:
        raise ApplicationToolError("worldview_action_unsupported")
    args = {} if arguments is None else arguments
    fields, required = _ACTION_ARGUMENTS[action]
    try:
        validate(args, {"type": "object", "properties": {key: _ACTION_FIELDS[key] for key in fields},
                        "required": required, "additionalProperties": False})
        if any(isinstance(value, float) and not math.isfinite(value) for value in args.values()):
            raise ValueError()
        if action == "fly_to_location":
            coordinates = "latitude" in args and "longitude" in args
            if ("latitude" in args) != ("longitude" in args) or coordinates == ("query" in args):
                raise ValueError()
    except (ValidationError, ValueError):
        raise ApplicationToolError("worldview_action_arguments_invalid") from None
    if action == "show_observations":
        if args["source"] != "sites" and any(k in args for k in ("siteId", "query")):
            raise ApplicationToolError("worldview_site_filter_requires_sites")
        if args["source"] == "sites" and not (args.get("siteId") or args.get("query", "").strip()):
            raise ApplicationToolError("worldview_study_site_or_query_required")
        args = {"observations": await read_worldview_observations(projectId, args["source"],
                  site_id=args.get("siteId"), query=args.get("query", ""))}
    return await asyncio.to_thread(request_backend_json, "POST", "/api/mcp/worldview/action", {
        "projectId": projectId, "deckId": deckId, "cardId": _callerCardId,
        "ownerUserId": principal["ownerUserId"], "action": action, "arguments": args,
    }, require_internal_secret=True)


def _satellite_records(text: str) -> tuple[list[dict[str, Any]], int]:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    records, rejected = [], 0
    for index, line in enumerate(lines):
        if not line.startswith("1 "):
            continue
        try:
            second = lines[index + 1]
            if not second.startswith("2 ") or second[2:7] != line[2:7]:
                raise ValueError()
            norad = int(line[2:7])
            year, day = int(line[18:20]), float(line[20:32])
            if not 1 <= day < 367:
                raise ValueError()
            epoch = datetime(2000 + year if year < 57 else 1900 + year, 1, 1, tzinfo=timezone.utc) + timedelta(days=day - 1)
            label = lines[index - 1].removeprefix("0 ") if index and not lines[index - 1].startswith("2 ") else str(norad)
            records.append({"noradId": norad, "name": label, "orbitalElementsEpoch": epoch.isoformat(),
                            "tleLine1": line, "tleLine2": second})
        except (ValueError, IndexError, OverflowError):
            rejected += 1
    return records, rejected


async def worldview_read(*, projectId: str, source: str = "catalog", group: str = "stations",
                         query: str = "", noradIds: list[int] | None = None, limit: int = 20,
                         siteId: str | None = None, longitude: float | None = None,
                         latitude: float | None = None, radiusKm: float | None = None,
                         through: str | None = None) -> dict[str, Any]:
    """Read a bounded source without changing a layer, graph, or camera."""
    if not projectId or source not in _READ_SOURCES:
        raise ApplicationToolError("worldview_source_required: " + ", ".join(_READ_SOURCES))
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ApplicationToolError("worldview_limit_must_be_1_to_50")
    if not isinstance(query, str) or len(query) > 200 or group not in _SATELLITE_GROUPS:
        raise ApplicationToolError("worldview_filter_invalid")
    if noradIds is not None and (not isinstance(noradIds, list) or len(noradIds) > 50
            or any(type(value) is not int or value <= 0 for value in noradIds)):
        raise ApplicationToolError("worldview_norad_ids_invalid")
    if through is not None and source not in OIL_SOURCES:
        raise ApplicationToolError("worldview_through_unsupported_for_source")
    if source in WORLD_SIGNALS or source in OIL_SOURCES:
        if noradIds or siteId or group != "stations":
            raise ApplicationToolError("worldview_filter_invalid_for_source")
        if source in WORLD_SIGNALS:
            data = await asyncio.to_thread(worldsignals_command, source, query=query, limit=limit,
                                           latitude=latitude, longitude=longitude, radiusKm=radiusKm)
        else:
            if query or any(value is not None for value in (latitude, longitude, radiusKm)):
                raise ApplicationToolError("worldview_oil_fixed_geography")
            data = await read_oil(source, through=through, limit=limit)
        return {"projectId": projectId, **data}
    if source == "catalog":
        return {"projectId": projectId, "sources": [
            {"id": "satellites", "provider": "CelesTrak", "groups": list(_SATELLITE_GROUPS),
             "scope": "Catalog identities and orbital elements, not live measured positions or verified ownership."},
            {"id": "launches", "provider": "The Space Devs / Launch Library 2",
             "scope": "Provider's recent-launch window (up to 100 source records); cached data can be older."},
            {"id": "sites", "provider": "Project KnowGraph",
             "scope": "Cited site observations with stable Entity and Know IDs and optional WGS-84 radius search."},
            *({"id": key, "adapter": "Shadowbroker", "provider": provider, "scope": scope}
              for key, (provider, _, scope) in WORLD_SIGNALS.items()),
            *({"id": key, "provider": provider, "scope": scope, "stream": "physical_economic_observation"}
              for key, (provider, scope) in OIL_SOURCES.items()),
        ], "availability": "Read an exact source to check its current availability."}
    if source == "sites":
        from app.python_models.knowgraph_geospatial import read_site_observations
        result = await asyncio.to_thread(read_site_observations, projectId, site_id=siteId, query=query,
                                         longitude=longitude, latitude=latitude, radius_km=radiusKm)
        return {"projectId": projectId, **result, "sites": result['sites'][:limit]}
    origin = validated_backend_origin(os.getenv("WORLDVIEW_GLOBE_URL", "http://127.0.0.1:4174"))
    route = f"/api/celestrak/{group}" if source == "satellites" else "/api/launches"
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", origin + route) as response:
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 12 * 1024 * 1024:
                        raise ApplicationToolError("worldview_source_response_too_large")
                cache = response.headers.get("x-tle-cache" if source == "satellites" else "x-gev-cache", "UNKNOWN")
        text = raw.decode("utf-8")
        rejected = 0
        if source == "satellites":
            records, rejected = _satellite_records(text)
            source_url = f"https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle"
            limitations = ["Orbital-element epoch is not a live observation time; positions require propagation.",
                          "TLE format does not cover every newer catalog identifier. No ownership or financial inference is established."]
        else:
            payload = json.loads(text)
            if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                raise ValueError()
            records = []
            for item in payload["results"]:
                pad, provider = item.get("pad") or {}, item.get("launch_service_provider") or {}
                records.append({"id": item.get("id"), "name": item.get("name"), "eventTime": item.get("net"),
                    "status": (item.get("status") or {}).get("name"), "sourceReference": item.get("url"),
                    "provider": {"id": provider.get("id"), "name": provider.get("name")},
                    "location": {"name": pad.get("name"), "latitude": pad.get("latitude"), "longitude": pad.get("longitude")}})
            source_url = "https://ll.thespacedevs.com/2.3.0/launches/"
            limitations = ["Bounded recent-launch feed, not a complete launch history or live ascent telemetry.",
                          "A planned launch time is not proof of launch; use each record's status."]
        needle = query.casefold().strip()
        matches = [record for record in records
                   if (not needle or needle in str(record.get("name") or "").casefold()
                       or needle in str((record.get("provider") or {}).get("name") or "").casefold())
                   and (not noradIds or record.get("noradId") in noradIds)]
        return {"projectId": projectId, "source": source, "sourceUrl": source_url,
                "retrievedAt": datetime.now(timezone.utc).isoformat(), "sourceAsOf": None,
                "cacheStatus": cache, "stale": cache.startswith("STALE"), "sourceCount": len(records),
                "matchedCount": len(matches), "truncated": len(matches) > limit, "rejectedRecords": rejected,
                "records": matches[:limit], "limitations": [*limitations,
                    "Retrieval time is this read's time, not the provider cache's original fetch time."]}
    except (httpx.HTTPError, UnicodeError, ValueError, TypeError, AttributeError) as error:
        raise ApplicationToolError(f"worldview_source_unavailable:{source}:{type(error).__name__}") from None



def map_observations(data):
    """Project exact public features and display text without inventing coordinates for aggregates."""
    source, records = data["source"], data["records"]
    features, rows = [], []
    for item in records:
        if source in ("earthquakes", "volcanoes"):
            location = item["location"]
            label = (f"M{item['mag']} · {item['place']}" if source == "earthquakes"
                     else f"{item['name']} · {item['country']}")
            identity = item.get("id") or json.dumps([item.get("name"), location], sort_keys=True)
            features.append({"id": source + "-" + sha256(str(identity).encode()).hexdigest(),
                             "label": label, "point": [location["longitude"], location["latitude"]]})
        elif source in ("weather_alerts", "radar_scenes"):
            box = item.get("bbox")
            label = (item.get("headline") or item.get("event") or item.get("time") or item.get("scene_id"))
            if (box and len(box) == 4 and all(type(v) in (float, int) and math.isfinite(v) for v in box)
                    and -180 <= box[0] < box[2] <= 180 and -90 <= box[1] < box[3] <= 90):
                identity = item.get("id") or item.get("scene_id") or json.dumps([label, box])
                features.append({"id": source + "-" + sha256(str(identity).encode()).hexdigest(), "label": label, "bounds": box})
            else:
                rows.append(f"{label} · extent unavailable")
        elif source == "gulf_imagery":
            if not features:
                features.append({"id": "us-oil-houston", "label": "Houston study area", "bounds": [float(v) for v in OIL_REGION.split(",")]})
            cloud = item.get("tileCloudPercent")
            quality = f"{cloud:.1f}% cloud" if cloud is not None else "cloud unknown"
            rows.append(f"{item['scene']} · {quality}")
        elif item.get("missing"):
            rows.append(f"{item['date']} · unavailable")
        elif source == "crude_stocks":
            rows.append(f"{item['date']} · {item['commercialExSPR']:,.0f} thousand barrels")
        elif source == "crude_flows":
            rows.append(f"{item['date']} · imports {item['imports']:,.0f} · exports {item['exports']:,.0f} thousand b/d")
        elif source == "tanker_calls":
            rows.append(f"{item['date']} · {item['tankerCalls']:,.0f} tanker calls")
    scope = data["limitations"][0]
    if source in ("weather_alerts", "radar_scenes"):
        scope += " Outlines show bounding boxes."
    if source == "volcanoes":
        scope += f" Showing {len(features)} of {data['sourceCount']}."
    if not rows and not features:
        rows.append("No observations in this interval.")
    return {**{key: data[key] for key in ("source", "provider", "projectId", "sourceUrl", "retrievedAt", "sourceCount")},
            "scope": scope, "rows": rows, "features": features}


async def read_worldview_observations(project_id, source, *, site_id=None, query=""):
    if source == "sites":
        data = await worldview_read(projectId=project_id, source="sites", siteId=site_id, query=query, limit=50)
        points, unavailable = [], []
        for site in data["sites"]:
            observation = site["latest"]
            if not observation.get("geometryId") or not observation.get("geometry"):
                unavailable.append(site["name"] + " · no verified location")
                continue
            points.append({"id": observation["geometryId"], "siteId": site["siteId"],
                           "knowId": observation["knowId"], "point": observation["geometry"]["coordinates"],
                           "label": site["name"] + " · " + observation["eventAt"][:10]})
        return dict(projectId=project_id, source=source, provider="KnowGraph",
                    retrievedAt=datetime.now(timezone.utc).isoformat(), sourceCount=len(data["sites"]),
                    scope="Latest cited location per site. History and citations are in Selection.",
                    features=points, rows=unavailable or ([] if points else ["No cited sites found."]))
    if source not in WORLD_SIGNALS and source not in OIL_SOURCES:
        raise ApplicationToolError("worldview_observation_source_invalid")
    filters = {}
    if source == "radar_scenes":
        filters = {"latitude": 29.73, "longitude": -95.13, "radiusKm": 45}
    data = await worldview_read(projectId=project_id, source=source, limit=50 if source in WORLD_SIGNALS else 14, **filters)
    return map_observations(data)


async def main_context(
    *,
    _mainContext: dict[str, Any] | None = None,
    _catalogDiagnostics: dict[str, Any] | None = None,
) -> list[TextContent]:
    if _mainContext is None:
        return [TextContent(type="text", text=json.dumps({
            "ok": False, "error": "main_context_unavailable",
        }))]
    return [TextContent(type="text", text=json.dumps({
        "ok": True,
        "context": _mainContext,
        "diagnostics": _catalogDiagnostics or {},
    }))]


async def worldview_set_capability(
    *, projectId: str, capabilityId: str, enabled: Any, reason: str,
) -> list[TextContent]:
    from app.python_models.project_worldview import (
        ProjectWorldviewError,
        set_main_project_worldview_capability,
    )

    try:
        result = await asyncio.to_thread(
            set_main_project_worldview_capability,
            projectId,
            capabilityId,
            enabled,
            reason,
        )
    except ProjectWorldviewError as error:
        result = {"ok": False, "error": str(error)}
    return [TextContent(type="text", text=json.dumps(result))]


def main_worldview_operation_definitions(
    external: frozenset[str],
    internal: frozenset[str],
) -> list[OperationDefinition]:
    return [
        OperationDefinition(
            canonical_id="worldview.action", title="Control WorldView globe",
            description="Control the one already-open Project globe or read its displayed view. Does not open a view or enable layers. "
                        "show_observations shows a WorldSignals source or Project sites filtered by siteId or query. "
                        "Use the returned geometry references with worldview.read sites. "
                        "fly_to_location requires either exact latitude/longitude or a fully qualified place query. "
                        "Use source-backed coordinates or an explicit user place; preserve returned place, scope and confirmation. "
                        "Unavailable, ambiguous and unconfirmed actions are not success; do not automatically resend.",
            parameters_schema={"type": "object", "properties": {
                "projectId": {"type": "string", "minLength": 1},
                "action": {"type": "string", "enum": list(_ACTION_ARGUMENTS)},
                "arguments": {"type": "object", "properties": _ACTION_FIELDS, "additionalProperties": False},
            }, "required": ["action"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=worldview_action, available=True, publishers=external,
            access="write", namespace="worldview", grant_eligible=True, grant_profiles=frozenset({"worldview"}),
            annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
            server_injected_arguments=frozenset({"projectId"}),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="worldview.read", title="Read WorldView data",
            description="Read WorldView sources. Start with catalog. For sites use siteId, query or center and radiusKm. "
                        "For Shadowbroker radar_scenes supply latitude, longitude and radiusKm (1–500). "
                        "For tanker_calls, crude_stocks, crude_flows and gulf_imagery, through selects the observation date, "
                        "not a historical publication vintage. Report gaps, source and time. Never infer cargo or tank fill. "
                        "This tool leaves the globe and trade plans unchanged.",
            parameters_schema={"type": "object", "properties": {
                "projectId": {"type": "string", "minLength": 1},
                "source": {"type": "string", "enum": list(_READ_SOURCES), "default": "catalog"},
                "through": {"type": "string", "format": "date", "description": "Inclusive observation date, YYYY-MM-DD, oil study sources only."},
                "group": {"type": "string", "enum": list(_SATELLITE_GROUPS), "default": "stations"},
                "query": {"type": "string", "maxLength": 200, "description": "Literal name/provider filter, not inferred ownership."},
                "noradIds": {"type": "array", "maxItems": 50, "items": {"type": "integer", "minimum": 1}},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "siteId": {"type": "string", "format": "uuid"},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "radiusKm": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000},
            }, "additionalProperties": False},
            output_schema={"type": "object"}, handler=worldview_read, available=True, publishers=external,
            access="read", namespace="worldview", grant_eligible=True,
            annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
            server_injected_arguments=frozenset({"projectId"}), dispatcher_context_arguments=frozenset({"projectId"}),
        ),
        OperationDefinition(
            canonical_id="main.context",
            title="Read Main request context",
            description=(
                "Read the compact server-owned Main entry context for this authenticated "
                "Main request: project, deck, conversation, parent run, and saved "
                "Main-card identities, plus the canonical frozen host catalog and "
                "process/source identity. Request authorization may expose a smaller tool list. "
                "Accepts no caller-supplied identity or context payload."
            ),
            parameters_schema={"type": "object", "properties": {}, "required": []},
            handler=main_context,
            available=True,
            publishers=external,
            access="read",
            namespace="main",
            annotations={
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            grant_eligible=False,
            external_entry=True,
            dispatcher_context_arguments=frozenset({
                "_mainContext", "_catalogDiagnostics",
            }),
        ),
        OperationDefinition(
            canonical_id="worldview.set_capability",
            title="Set a WorldView capability",
            description=(
                "Main only: set Main's ON/OFF choice for one exact capability in the "
                "current authenticated Project WorldView. The server supplies Project "
                "identity. Call only when the current user turn explicitly asks to "
                "change that shared spatial layer. An explicit user choice remains "
                "authoritative over this value."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "projectId": {"type": "string", "minLength": 1},
                    "capabilityId": {
                        "type": "string",
                        "pattern": r"^[a-z0-9][a-z0-9._:-]{0,127}$",
                    },
                    "enabled": {"type": "boolean"},
                    "reason": {"type": "string", "minLength": 1, "maxLength": 1000},
                },
                "required": ["capabilityId", "enabled", "reason"],
                "additionalProperties": False,
            },
            handler=worldview_set_capability,
            available=True,
            publishers=external,
            access="write",
            namespace="main",
            grant_eligible=True,
            grant_profiles=frozenset({"main"}),
            annotations={
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            server_injected_arguments=frozenset({"projectId"}),
            dispatcher_context_arguments=frozenset({"projectId"}),
        ),
    ]
