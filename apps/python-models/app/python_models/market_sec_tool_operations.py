"""Market-data and SEC-read Python tool handlers and definitions."""
# Entity: Market Data
# Relationship: This file publishes the bounded read-only Alpaca snapshot, historical-bar, paper-readiness, and SEC filing operations used for market evidence.
# Entity: WorldSignals
# Relationship: This file exposes the explicit SEC filing signal operation that WorldSignals may use without adding scheduling, graph writes, or trading authority.
# Entity: Tool Catalog
# Relationship: This file defines the schemas, annotations, access mode, and handlers for the Market Data and SEC-read capabilities included in the canonical catalog.

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.application_tool_error import ApplicationToolError
from app.python_models.alpaca_market_data import (
    AlpacaInstrumentRef,
    get_historical_bars,
    get_market_snapshot,
    get_paper_account_readiness,
)
from app.python_models.operation_definition import OperationDefinition
from app.python_models.sec_filing_signals import (
    IssuerRef,
    SecFilingQuery,
    find_recent_sec_filing_signals,
)

async def find_recent_sec_filing_signals_tool(
    form_types: list[str],
    from_date: str,
    to_date: str,
    issuer_ticker: str | None = None,
    issuer_cik: str | None = None,
    issuer_company_name: str | None = None,
    limit: int = 10,
    source: str = "edgar",
    accession: str | None = None,
    concept: str | None = None,
) -> dict[str, Any]:
    query = SecFilingQuery(
        issuer=IssuerRef(
            ticker=(str(issuer_ticker).strip() or None) if issuer_ticker else None,
            cik=(str(issuer_cik).strip() or None) if issuer_cik else None,
            companyName=(
                (str(issuer_company_name).strip() or None)
                if issuer_company_name else None
            ),
        ),
        formTypes=[str(value).strip() for value in form_types or [] if str(value).strip()],
        fromDate=str(from_date or "").strip(),
        toDate=str(to_date or "").strip(),
        limit=limit if isinstance(limit, int) else 10,
    )
    if source == "commercial":
        if accession or concept:
            raise ValueError("edgar_source_required_for_document_or_company_facts")
        return (await asyncio.to_thread(find_recent_sec_filing_signals, query)).to_dict()
    if source != "edgar":
        raise ValueError("sec_filing_source_invalid")
    from app.python_models.edgar_filing_reads import read_edgar
    return await asyncio.to_thread(read_edgar, query, accession=accession, concept=concept)


async def get_market_snapshot_tool(
    symbol: str, feed: str = "iex",
) -> dict[str, Any]:
    instrument = AlpacaInstrumentRef(symbol=str(symbol or "").strip())
    return (await asyncio.to_thread(
        lambda: get_market_snapshot(instrument, feed=feed)
    )).to_dict()


def _daily_coverage(history, first: date, scored: date, stop: date) -> dict[str, Any]:
    """Compare received session labels with the Workbench's half-open NYSE calendar."""
    import pandas_market_calendars as calendars

    zone = ZoneInfo("America/New_York")
    expected = set(calendars.get_calendar("NYSE").valid_days(
        start_date=first, end_date=stop - timedelta(days=1)).date)
    dates = Counter(datetime.fromisoformat(bar.timestamp.replace("Z", "+00:00")).astimezone(zone).date()
                    for bar in history.bars)
    excluded = dates.pop(stop, 0)  # Alpaca may include the requested end.
    missing = sorted(expected - dates.keys())
    extra = sorted(dates.keys() - expected)
    repeated = sorted(day for day, count in dates.items() if count > 1)
    complete = bool(history.status == "available" and not history.truncated and not history.diagnostics
                    and not (missing or extra or repeated) and any(day >= scored for day in expected))
    return {
        "provider": history.provider, "feed": history.feed, "symbol": history.symbol,
        "timeframe": history.timeframe, "status": history.status, "fetchedAt": history.fetchedAt,
        "adjustment": "raw", "assetClass": history.assetClass, "truncated": history.truncated,
        "diagnostics": history.diagnostics, "barCount": len(history.bars), "excludedEndBars": excluded,
        "calendar": "NYSE", "zone": str(zone), "start": first.isoformat(), "scoredFrom": scored.isoformat(),
        "endExclusive": stop.isoformat(), "calendarCompletenessVerified": complete,
        "warmupSessions": sum(day < scored for day in dates.keys() & expected),
        "scoredSessions": sum(day >= scored for day in dates.keys() & expected),
        "expectedSessions": len(expected),
        "firstScoredSession": min((d.isoformat() for d in expected & dates.keys() if d >= scored), default=None),
        "lastScoredSession": max((d.isoformat() for d in expected & dates.keys() if d >= scored), default=None),
        "lastExpectedSession": max((d.isoformat() for d in expected if d >= scored), default=None),
        "gaps": {name: {"count": len(days), "first": [d.isoformat() for d in days[:8]]}
                 for name, days in (("missing", missing), ("unexpected", extra), ("duplicate", repeated))},
    }


async def get_historical_bars_tool(
    symbol: str,
    timeframe: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 100,
    feed: str = "iex",
    asset_class: str = "us_equity",
    coverage_from: str | None = None,
    compact: bool = False,
) -> dict[str, Any]:
    instrument = AlpacaInstrumentRef(symbol=str(symbol or "").strip(), assetClass=asset_class)
    if coverage_from is not None:
        try:
            zone = ZoneInfo("America/New_York")
            begin, finish = (datetime.fromisoformat(value.replace("Z", "+00:00")) for value in (start or "", end or ""))
            if not begin.tzinfo or not finish.tzinfo:
                raise ValueError
            begin, finish = begin.astimezone(zone), finish.astimezone(zone)
            first, scored, stop = begin.date(), date.fromisoformat(coverage_from), finish.date()
            if (asset_class != "us_equity" or timeframe != "1Day" or begin.time() != time() or finish.time() != time()
                    or not first <= scored < stop <= datetime.now(zone).date() or (stop - first).days > 1464):
                raise ValueError
        except (TypeError, ValueError) as error:
            raise ApplicationToolError(
                "Daily coverage needs US equities, 1Day, New York midnight bounds within four years, "
                "and start <= coverage_from (YYYY-MM-DD) < exclusive end <= today."
            ) from error
    try:
        result = await asyncio.to_thread(
            get_historical_bars, instrument, str(timeframe or "").strip(),
            start=start, end=end, limit=limit, feed=feed,
        )
    except ValueError as error:
        if str(error) in {"alpaca_start_invalid", "alpaca_end_invalid"}:
            raise ApplicationToolError(
                "Use ISO 8601 start and end timestamps with a UTC offset or Z, "
                "for example 2026-12-07T00:00:00-05:00. A date alone has no time zone."
            ) from error
        if str(error) == "alpaca_time_range_invalid":
            raise ApplicationToolError("The start timestamp must not be after the end timestamp.") from error
        raise
    if coverage_from is not None:
        return await asyncio.to_thread(_daily_coverage, result, first, scored, stop)
    payload = result.to_dict()
    if not compact:
        return payload
    bars = payload.pop("bars", [])
    if isinstance(bars, list) and bars:
        payload.update(firstBar=bars[0], lastBar=bars[-1], barsOmitted=len(bars))
    else:
        payload["barsOmitted"] = 0
    return payload


async def get_paper_account_readiness_tool() -> dict[str, Any]:
    return (await asyncio.to_thread(get_paper_account_readiness)).to_dict()
def _annotations(
    *, read_only: bool, destructive: bool, idempotent: bool, open_world: bool,
) -> dict[str, bool]:
    return {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }
def market_sec_tool_operation_definitions() -> list[OperationDefinition]:
    internal = frozenset({"internal-plugin"})
    read_open = _annotations(
        read_only=True, destructive=False, idempotent=True, open_world=True,
    )
    return [
        OperationDefinition(
            canonical_id="find_recent_sec_filing_signals",
            title="Find recent SEC filing signals",
            description=(
                "Find recent SEC filings for an EXPLICITLY supplied issuer, form types, and "
                "bounded time window via official public EDGAR (no API key). Read-only WorldSignals lane: "
                "returns typed filing-signal envelopes with provider status, issuer identity, "
                "form type, filing timestamp, the canonical SEC.gov filing URL, and a replay "
                "identity. Use it only when the selected task explicitly asks for an issuer's "
                "recent filings. Supply the exact accession for a bounded read of its primary document "
                "or a concept such as us-gaap:Assets for company facts. EDGAR uses the configured contact User-Agent. "
                "Use source=commercial to select optional sec-api.io. Use documents.ingest separately for RAG."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "form_types": {"type": "array", "items": {"type": "string"}},
                    "from_date": {"type": "string"},
                    "to_date": {"type": "string"},
                    "issuer_ticker": {"type": ["string", "null"]},
                    "issuer_cik": {"type": ["string", "null"]},
                    "issuer_company_name": {"type": ["string", "null"]},
                    "limit": {"type": "integer", "default": 10},
                    "source": {"type": "string", "enum": ["edgar", "commercial"], "default": "edgar"},
                    "accession": {"type": ["string", "null"]},
                    "concept": {"type": ["string", "null"]},
                },
                "required": ["form_types", "from_date", "to_date"],
            },
            output_schema={
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": [
                        "available", "provider_unconfigured", "provider_error",
                        "invalid_response",
                    ]},
                    "provider": {"type": "string"},
                    "fetchedAt": {"type": "string"},
                    "replay": {"type": "object"},
                    "envelopes": {"type": "array"},
                    "error": {"type": ["string", "null"]},
                    "document": {"type": "object"},
                    "companyFacts": {"type": "object"},
                },
            },
            handler=find_recent_sec_filing_signals_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_open,
        ),
        OperationDefinition(
            canonical_id="get_market_snapshot",
            title="Get a market snapshot",
            description=(
                "Read-only Alpaca latest market snapshot for an EXPLICITLY supplied symbol "
                "(paper data feed). Returns provider/feed identity, latest trade/quote, observed "
                "timestamp, freshness, and status. Use only when the selected task explicitly "
                "needs a symbol's latest market data. It places no order, mutates no position or "
                "account, and never calls a live trading endpoint. Returns provider_unconfigured "
                "when paper credentials are not configured; never fabricates a snapshot. "
                "Call example: get_market_snapshot {symbol:'SPY', feed:'iex'}. Read observedAt, "
                "fetchedAt, quoteObservedAt, quoteStatus and freshness before using a price. "
                "freshness is an age_seconds string calculated by the tool, not a guarantee of "
                "executability; a last trade can be hours old outside the session. Close auctions "
                "may return quoteStatus=market_closed/last_regular_session. Never substitute the "
                "last historical bar's timestamp for a current quote. If the provider is "
                "unavailable, report that state; do not repeat the same snapshot call in a loop."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "feed": {"type": "string", "default": "iex"},
                },
                "required": ["symbol"],
            },
            output_schema={
                "type": "object",
                "properties": {
                    "provider": {"type": "string"},
                    "feed": {"type": ["string", "null"]},
                    "symbol": {"type": "string"},
                    "status": {"type": "string"},
                    "observedAt": {"type": ["string", "null"]},
                    "latestTradePrice": {"type": ["number", "null"]},
                    "freshness": {"type": ["string", "null"]},
                },
            },
            handler=get_market_snapshot_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_open,
        ),
        OperationDefinition(
            canonical_id="get_historical_bars",
            title="Get historical market bars",
            description=(
                "Read-only Alpaca bounded historical bars for an EXPLICITLY supplied symbol and "
                "timeframe (paper data feed). Use 1Day for daily swing/trend work; the schema accepts "
                "Alpaca timeframe labels but that does not mean every interval has been verified in "
                "this installation. Supply an explicit ISO 8601 start and end with Z or a UTC offset; "
                "a date alone is rejected. Both bounds are sent to the provider as given. The request "
                "accepts start < end and returns no future/incomplete bars; verify the echoed start/end "
                "and actual first/last bar timestamp. Example full-year daily request: "
                "{symbol:'SPY', timeframe:'1Day', start:'2026-12-01T00:00:00Z', "
                "end:'2027-01-01T00:00:00Z', limit:1000, compact:true}. limit is 1..1000 and bounds the "
                "returned bar count; one year of daily bars needs about 252, not the default 100. "
                "A limit=10 sample stops early and sets truncated=true; it is NOT evidence of missing "
                "history. Do not pass page_token or next_page_token: the tool handles up to ten "
                "provider pages internally, reports truncated and barsOmitted, and never invents a "
                "continuation token. If truncated, make one narrower request whose start is just "
                "after lastBar.timestamp (for example one second after a 1Day bar label), keeping the "
                "same end, rather than repeating the identical call. compact=true returns barCount, "
                "firstBar, lastBar and barsOmitted without the full bars array; set compact=false or "
                "use a narrower window only when the raw bars are needed. fetchedAt is retrieval "
                "time, not observation freshness. Summary arithmetic covers only returned raw IEX "
                "bars, not dividends or guaranteed calendar completeness. For crypto supply "
                "asset_class=crypto and a pair such as BTC/USD; match completed bar-start labels "
                "against equities and treat weekend crypto separately. coverage_from returns compact "
                "NYSE session coverage for US 1Day. Read-only: no order, streaming, or live endpoint."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "timeframe": {"type": "string", "description":
                        "Alpaca interval label, for example 1Day for daily bars; see the tool description."},
                    "start": {"type": ["string", "null"], "description": "ISO 8601 timestamp including time and zone."},
                    "end": {"type": ["string", "null"], "description": "ISO 8601 timestamp including time and zone."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100,
                              "description": "Maximum returned bars, not a provider page-token parameter."},
                    "feed": {"type": "string", "default": "iex"},
                    "asset_class": {"type": "string", "enum": ["us_equity", "crypto"], "default": "us_equity"},
                    "coverage_from": {"type": ["string", "null"], "description":
                        "For US 1Day only, pass the first scored NY date YYYY-MM-DD to return compact NYSE "
                        "session coverage instead of bars. Supply zoned NY midnight start including warmup "
                        "and exclusive end. Raw session coverage alone does not establish total returns or eligibility."},
                    "compact": {"type": "boolean", "default": False, "description":
                        "Return the bounded summary, first and last bar, barCount and barsOmitted without the "
                        "full bars array. Use compact=false or a narrower start/end for explicit evidence retrieval."},
                },
                "required": ["symbol", "timeframe"],
            },
            output_schema={
                "type": "object",
                "properties": {
                    "provider": {"type": "string"},
                    "feed": {"type": ["string", "null"]},
                    "symbol": {"type": "string"},
                    "timeframe": {"type": "string"},
                    "status": {"type": "string"},
                    "barCount": {"type": "integer"},
                    "adjustment": {"const": "raw"},
                    "assetClass": {"enum": ["us_equity", "crypto"]},
                    "truncated": {"type": "boolean"},
                    "summary": {"type": "object"},
                    "bars": {"type": "array"},
                },
            },
            handler=get_historical_bars_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_open,
        ),
        OperationDefinition(
            canonical_id="get_paper_account_readiness",
            title="Check paper account readiness",
            description=(
                "Confirm Alpaca PAPER account availability and status only. Read-only: it returns "
                "no positions, no orders, no balances, and mutates nothing. Use only to verify the "
                "paper account is reachable. Returns provider_unconfigured when paper credentials "
                "are not configured; never fabricates account state."
            ),
            parameters_schema={
                "type": "object", "properties": {}, "required": [],
            },
            output_schema={
                "type": "object",
                "properties": {
                    "provider": {"type": "string"},
                    "status": {"type": "string"},
                    "mode": {"type": "string"},
                    "accountStatus": {"type": ["string", "null"]},
                },
            },
            handler=get_paper_account_readiness_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_open,
        ),
    ]
