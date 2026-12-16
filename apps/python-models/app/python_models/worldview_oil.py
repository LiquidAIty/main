# Entity: WorldView
# Relationship: Reads public US physical-economy observations, preserving source-specific clocks, coverage and uncertainty for the existing WorldView data tool.

from __future__ import annotations

import csv
import io
import json
import math
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

from app.application_tool_error import ApplicationToolError

PORT = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Ports_Data/FeatureServer/0/query"
EIA = "https://ir.eia.gov/wpsr/"
EARTH = "https://earth-search.aws.element84.com/v1/search"
OIL_REGION = "-95.22,29.69,-95.05,29.77"
OIL_SOURCES = {
    "tanker_calls": ("IMF PortWatch", "US tanker port calls and estimated trade, UTC days. No cargo identification."),
    "crude_stocks": ("EIA WPSR", "Weekly national commercial crude stocks excluding SPR in thousand barrels, latest published vintage."),
    "crude_flows": ("EIA WPSR", "Weekly US crude oil flows in thousand barrels/day from the published balance sheet."),
    "gulf_imagery": ("Copernicus Sentinel-2 / Earth Search", "Houston area optical scenes. Tile cloud is not site quality. No storage inference."),
}

def _utc():
    return datetime.now(timezone.utc).isoformat()


def _finite(value):
    if isinstance(value, bool) or value is None:
        return None
    n = float(value)
    return n if math.isfinite(n) else None


def _measurement(value):
    if value.get("suppression_flag") or value.get("Suppression_Flag"):
        return None
    number = value.get("value", value.get("Value"))
    return None if number in (None, "", "-", "NA", "W") else _finite(number)


def _daily_calls(payload, start, through):
    if "error" in payload or payload.get("exceededTransferLimit"):
        raise ValueError("Unusable PortWatch response")
    by_day = {}
    for feature in payload["features"]:
        raw = feature["attributes"]
        day = date.fromisoformat(raw["date"])
        if day in by_day or not start <= day <= through:
            raise ValueError("Unexpected grouping or dates")
        by_day[day] = {
            "tankerCalls": _finite(raw["total_portcalls_tanker"]),
            "estimatedInboundTonnes": _finite(raw["total_import_tanker"]),
            "estimatedOutboundTonnes": _finite(raw["total_export_tanker"]),
        }
    rows = []
    while start <= through:
        values = by_day.get(start)
        rows.append({"date": start.isoformat(), "missing": values is None or None in values.values(),
                     **(values or {})})
        start += timedelta(days=1)
    return rows


def _weekly_stocks(payload):
    reported = payload["data"]["U.S."]
    if reported["sourcekey"] != "WCESTUS1" or reported["units"].lower() != "thousand barrels":
        raise ValueError("EIA series or units changed")
    return [{"date": date.fromisoformat(r["date"]).isoformat(), "commercialExSPR": _measurement(r),
             "missing": _measurement(r) is None} for r in reported["time_series"]]


_FLOW = {"WCRFPUS2": "production", "WCRIMUS2": "imports", "WCREXUS2": "exports",
         "WCRNTUS2": "netImports", "W_EPC0_TVP_NUS_MBBLD": "transfers", "WCRAUUS2": "adjustment",
         "WCRRIUS2": "refineryInputs", "W_EPC0_SCG_NUS_MBBLD": "totalStockChange",
         "WCESCUS2": "commercialChange", "WCSSCUS2": "sprChange"}


def _weekly_flows(text):
    groups = {}
    for r in csv.DictReader(io.StringIO(text)):
        key = r["Sourcekey"]
        if r["Frequency"] != "Weekly" or key not in _FLOW:
            continue
        if r["Units"].lower() not in ("thousand barrels per day", "thousand barrels/day"):
            raise ValueError("Unknown flow units")
        week = groups.setdefault(r["Date"], {"date": r["Date"], "releaseDate": r["Release_Date"]})
        if _FLOW[key] in week or week["releaseDate"] != r["Release_Date"]:
            raise ValueError("Mixed or repeated EIA release")
        week[_FLOW[key]] = _measurement(r)
    for week in groups.values():
        week["missing"] = any(week.get(field) is None for field in _FLOW.values())
    return list(groups.values())


def _images(payload):
    result = []
    for feature in payload["features"]:
        props = feature["properties"]
        if feature["collection"] != "sentinel-2-l2a":
            raise ValueError("Unexpected collection")
        preview = feature["assets"]["thumbnail"]["href"]
        parsed = urlsplit(preview)
        if parsed.scheme != "https" or parsed.netloc != "sentinel-cogs.s3.us-west-2.amazonaws.com" or parsed.query:
            raise ValueError("Unrecognized imagery host")
        result.append({"scene": feature["id"], "acquiredAt": props["datetime"], "date": props["datetime"][:10],
                       "catalogCreatedAt": props.get("created"), "catalogUpdatedAt": props.get("updated"),
                       "tileCloudPercent": _finite(props.get("eo:cloud_cover")), "preview": preview,
                       "externalFloatingRoofMeasurement": None, "fillChange": None,
                       "quality": "Regional image. No verified roof geometry, contents or shadow calibration."})
    return result

async def _get(client, endpoint, params, *, signed=False):
    async with client.stream("GET", endpoint, params=params) as response:
        if response.is_redirect and endpoint.startswith(EIA) and not signed:
            destination = response.headers.get("location", "")
            url = urlsplit(destination)
            if (url.scheme != "https" or url.netloc != "ir.eia.gov"
                    or url.path != "/secure" + urlsplit(endpoint).path or not url.query):
                raise ValueError("Unexpected EIA release location")
            text, _, modified = await _get(client, destination, None, signed=True)
            return text, endpoint, modified
        response.raise_for_status()
        raw = bytearray()
        async for chunk in response.aiter_bytes():
            raw.extend(chunk)
            if len(raw) > 12 * 1024 * 1024:
                raise ValueError("Source response too large")
        return raw.decode("utf-8-sig"), str(response.url), response.headers.get("Last-Modified")


async def read_oil(source, *, through=None, limit=20, archive=False):
    """Filter observation dates only. A vintage retrieved today cannot be backdated."""
    ceiling = 1900 if archive else 50
    if source not in OIL_SOURCES or type(limit) is not int or not 1 <= limit <= ceiling:
        raise ApplicationToolError("worldview_oil_source_or_limit_invalid")
    today = datetime.now(timezone.utc).date()
    try:
        end = date.fromisoformat(through) if through is not None else today
        if not date(2019, 1, 1) <= end <= today:
            raise ValueError()
    except (TypeError, ValueError):
        raise ApplicationToolError("worldview_through_date_invalid") from None
    params = {}
    if source == "tanker_calls":
        start = end - timedelta(days=limit - 1)
        endpoint = PORT
        fields = ("portcalls_tanker", "import_tanker", "export_tanker")
        params = {"where": f"ISO3='USA' AND date >= DATE '{start}' AND date <= DATE '{end}'",
                  "groupByFieldsForStatistics": "date", "returnGeometry": "false", "f": "json",
                  "outStatistics": json.dumps([{"statisticType": "sum", "onStatisticField": field,
                                                 "outStatisticFieldName": "total_" + field} for field in fields])}
    elif source == "gulf_imagery":
        endpoint = EARTH
        params = {"collections": "sentinel-2-l2a", "bbox": OIL_REGION, "limit": min(limit, 50),
                  "datetime": f"../{end}T23:59:59Z"}
    else:
        endpoint = EIA + ("psw00.json" if source == "crude_stocks" else "psw01.2.csv")
    try:
        async with httpx.AsyncClient(timeout=55, trust_env=False, follow_redirects=False) as client:
            raw, url, modified = await _get(client, endpoint, params)
        stamp = _utc()
        release = None
        if source == "tanker_calls":
            records = _daily_calls(json.loads(raw), start, end)
        elif source == "gulf_imagery":
            records = _images(json.loads(raw))
        elif source == "crude_flows":
            records = _weekly_flows(raw)
            release = records[0]["releaseDate"]
        else:
            data = json.loads(raw)
            release = data["metadata"]["release_date"]
            records = _weekly_stocks(data)
        rows = sorted((r for r in records if date.fromisoformat(r["date"]) <= end),
                      key=lambda r: r.get("acquiredAt") or r["date"], reverse=True)[:limit]
        provider, scope = OIL_SOURCES[source]
        return {"source": source, "sourceUrl": url, "provider": provider,
                "stream": "physical_economic_observation", "retrievedAt": stamp,
                "vintageDate": release, "upstreamLastModified": modified, "availableToStudyAt": stamp,
                "sourceCount": len(records), "records": rows, "through": end.isoformat(),
                "missingDates": [r["date"] for r in rows if r.get("missing")],
                "limitations": [scope, "Through filters observation dates. This retrieval is a current vintage. "
                                "Do not use it for decisions before availableToStudyAt."]}
    except (ValueError, KeyError, IndexError, TypeError, httpx.HTTPError) as exc:
        raise ApplicationToolError(f"worldview_oil_source_unavailable:{source}:{type(exc).__name__}") from None
