# Entity: WorldView
# Relationship: Retains dated public US oil observations, source gaps and original imagery previews for repeat inspection and point-in-time checks.

import argparse
import asyncio
import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.application_tool_error import ApplicationToolError
from app.python_models.worldview_oil import OIL_SOURCES, read_oil

ROOT = Path(__file__).resolve().parents[4] / "outputs" / "reports" / "worldview-us-oil"
LOG = logging.getLogger(__name__)


def _record(read, root):
    folder = root / read["source"]
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.fromisoformat(read["retrievedAt"]).strftime("%Y%m%dT%H%M%S%fZ")
    file = folder / (name + ".json")
    raw = json.dumps(read, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
    partial = file.with_suffix(".part")
    with partial.open("xb") as out:
        out.write(raw)
    partial.rename(file)
    return file


async def _preview(read, root):
    # The catalog parser permits only HTTPS thumbnails from the public Sentinel
    # bucket. These bytes prove image availability, not feature resolution.
    if not read["records"]:
        return
    row = min(read["records"], key=lambda r: r["tileCloudPercent"] if r["tileCloudPercent"] is not None else 101)
    async with httpx.AsyncClient(timeout=50, trust_env=False, follow_redirects=False) as client:
        async with client.stream("GET", row["preview"]) as response:
            response.raise_for_status()
            buf = bytearray()
            async for part in response.aiter_bytes():
                buf.extend(part)
                if len(buf) > 10_000_000:
                    raise ValueError("Large preview")
    if not buf.startswith(b"\xff\xd8") or not buf.endswith(b"\xff\xd9"):
        raise ValueError("Invalid thumbnail")
    digest = hashlib.sha256(buf).hexdigest()
    dest = root / "previews" / (digest + ".jpg")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        with dest.open("xb") as f:
            f.write(buf)
    if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
        raise ValueError("Preview checksum mismatch")
    row["file"] = dest.relative_to(root).as_posix()
    row["previewRetrievedAt"] = datetime.now(timezone.utc).isoformat()
    row["sha256"] = digest


async def capture(source, *, limit, through=None, root=ROOT):
    try:
        read = await read_oil(source, through=through, limit=limit, archive=True)
    except ApplicationToolError as error:
        stamp = datetime.now(timezone.utc).isoformat()
        read = dict(source=source, through=through or stamp[:10], retrievedAt=stamp, records=[],
                    missingPeriod=True, requestedCount=limit, failure=str(error))
    if source == "gulf_imagery":
        try:
            await _preview(read, root)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            read["previewFailure"] = type(exc).__name__
    file = _record(read, root)
    return {"file": file.name, "source": source, "rows": len(read["records"]),
            "through": read["through"], "missing": len(read.get("missingDates", [])),
            "failure": read.get("failure") or read.get("previewFailure"),
            "previews": sum("file" in r for r in read["records"])}


def refresh(source):
    if not (ROOT / "study.json").is_file():
        return
    report = asyncio.run(capture(source, limit=21 if source != "gulf_imagery" else 8))
    if not report["rows"] or report["failure"]:
        LOG.warning("WorldView oil capture incomplete for %s (%s)", source, report["failure"])


def schedule_observations(scheduler):
    # Job triggers are checks, never inferred release times. Read actual
    # release fields and use first observation time for historical eligibility.
    if not (ROOT / "study.json").is_file():
        return
    for source, weekdays, hour in (("tanker_calls", "tue", 10), ("crude_stocks", "wed,thu", 13),
                                    ("crude_flows", "wed,thu", 13), ("gulf_imagery", "*", 18)):
        scheduler.add_job(refresh, "cron", day_of_week=weekdays, hour=hour, minute=15,
                          timezone="America/New_York", args=(source,), id=f"worldview-oil-{source}",
                          max_instances=1, coalesce=True, misfire_grace_time=7200, replace_existing=True)
    LOG.info("WorldView public oil sources scheduled on the existing observation scheduler")


async def initialize():
    ROOT.mkdir(parents=True, exist_ok=True)
    study = ROOT / "study.json"
    if not study.exists():
        with study.open("x", encoding="utf-8") as f:
            json.dump(dict(startedAt=datetime.now(timezone.utc).isoformat(), title="US oil",
                           sources=OIL_SOURCES, scope="Public data only. Never issue orders.",
                           availability="Use retrieval time at the earliest. No historical reconstruction of releases."),
                      f, indent=2)
    for source, limit in (("crude_stocks", 350), ("crude_flows", 4), ("gulf_imagery", 10),
                          ("tanker_calls", 35)):
        print(await capture(source, limit=limit), flush=True)
    # Same season, same observation area. A backfill is not a historical vintage.
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    for year in range(end.year - 2, end.year + 1):
        stop = min(end, date(year, 12, 31))
        start = date(year, 1, 1)
        print(await capture("gulf_imagery", through=date(year, 11, 30).isoformat() if stop.month == 12
                            else stop.isoformat(), limit=12), flush=True)
        while start <= stop:
            through = min(stop, start + timedelta(days=119))
            print(await capture("tanker_calls", through=through.isoformat(),
                                limit=(through-start).days + 1), flush=True)
            start = through + timedelta(days=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--initialize", action="store_true")
    choice.add_argument("--refresh", choices=tuple(OIL_SOURCES))
    args = parser.parse_args()
    if args.initialize:
        asyncio.run(initialize())
    else:
        refresh(args.refresh)
