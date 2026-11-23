# Entity: Market Data
# Relationship: Reads official public EDGAR filing history, exact filing text and bounded company facts through the existing filing-signal tool.

from __future__ import annotations

import json
import re
from dataclasses import replace
from html.parser import HTMLParser
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request

from .provider_config import sec_edgar_user_agent
from .sec_filing_signals import (
    ReplayRef,
    SecFilingQuery,
    SecFilingSignalResult,
    _map_filing_to_envelope,
    _now_iso,
    _query_identity,
    _SEC_OPENER,
    _validate_query,
)

PROVIDER = "sec_edgar"
DATA = "https://data.sec.gov"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
_DOCUMENT = re.compile(r"[A-Za-z0-9_.-]+\.(?:htm|html|txt|xml)", re.I)
_HISTORY = re.compile(r"CIK\d{10}-submissions-\d+\.json")
_CONCEPT = re.compile(r"(us-gaap|ifrs-full|dei|srt):([A-Za-z][A-Za-z0-9]{0,120})")
_CONTACT = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
_REQUEST_LOCK = Lock()
_next_request_at = 0.0


def _fetch(url: str, agent: str, maximum_bytes: int) -> bytes:
    global _next_request_at
    # At most one request/second in each configured rails/MCP process. All
    # official endpoints share this limiter, including issuer lookup and archives.
    with _REQUEST_LOCK:
        sleep(max(0.0, _next_request_at - monotonic()))
        _next_request_at = monotonic() + 1.0
    request = Request(url, headers={"User-Agent": agent, "Accept-Encoding": "identity"})
    with _SEC_OPENER.open(request, timeout=12) as response:
        body = response.read(maximum_bytes + 1)
    if len(body) > maximum_bytes:
        raise ValueError("edgar_response_too_large")
    return body


def _read_json(fetch, url, agent, maximum_bytes=4 * 1024 * 1024):
    payload = json.loads(fetch(url, agent, maximum_bytes))
    if not isinstance(payload, dict):
        raise ValueError("edgar_json_shape_invalid")
    return payload


def _issuer_cik(query: SecFilingQuery, fetch, agent: str) -> int | None:
    issuer = query.issuer
    if issuer.cik:
        return int(issuer.cik) or None
    issuers = _read_json(fetch, TICKERS, agent)
    ticker = (issuer.ticker or "").strip().upper()
    company = (issuer.companyName or "").strip().casefold()
    matches = {
        row["cik_str"] for row in issuers.values()
        if isinstance(row, dict) and type(row.get("cik_str")) is int and row["cik_str"] > 0
        and (str(row.get("ticker") or "").upper() == ticker if ticker
             else str(row.get("title") or "").strip().casefold() == company)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def _filing_rows(payload):
    names = ("accessionNumber", "filingDate", "acceptanceDateTime", "form", "reportDate", "primaryDocument")
    columns = [payload.get(name) for name in names] if isinstance(payload, dict) else []
    if not columns or not all(isinstance(column, list) and len(column) == len(columns[0]) for column in columns):
        raise ValueError("edgar_submission_columns_invalid")
    return zip(*columns, strict=True)


class _FilingText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "ix:hidden"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "ix:hidden"}:
            self.hidden_depth = max(0, self.hidden_depth - 1)

    def handle_data(self, data):
        if not self.hidden_depth and data.strip():
            self.parts.append(" ".join(data.split()))


def _company_facts(fetch, agent, cik, concept, query):
    tax, tag = _CONCEPT.fullmatch(concept).groups()
    url = f"{DATA}/api/xbrl/companyfacts/CIK{cik:010d}.json"
    payload = _read_json(fetch, url, agent, 20 * 1024 * 1024)
    if payload.get("cik") != cik or not isinstance(payload.get("facts"), dict):
        raise ValueError("edgar_company_facts_identity_invalid")
    item = payload["facts"].get(tax, {}).get(tag)
    observations = []
    for unit, values in (item or {}).get("units", {}).items():
        for value in values:
            filed = value.get("filed")
            if isinstance(filed, str) and query.fromDate <= filed <= query.toDate and isinstance(value.get("val"), (float, int)):
                observations.append({"unit": unit, **{
                    key: value.get(key) for key in ("start", "end", "val", "accn", "filed", "form")
                }})
    observations.sort(key=lambda entry: entry["filed"], reverse=True)
    return {"concept": concept, "sourceUrl": url, "observations": observations[:10],
            "truncated": len(observations) > 10}


def read_edgar(query: SecFilingQuery, *, accession: str | None = None, concept: str | None = None,
               user_agent: str | None = None, fetch=_fetch) -> dict:
    """Read one unambiguous issuer and optionally its exact document or one XBRL concept."""
    _validate_query(query)
    if accession and not _ACCESSION.fullmatch(accession) or concept and not _CONCEPT.fullmatch(concept):
        raise ValueError("edgar_exact_accession_or_concept_invalid")
    now = _now_iso()
    replay = ReplayRef(_query_identity(query, PROVIDER))
    result = SecFilingSignalResult("available", PROVIDER, now, replay)
    agent = sec_edgar_user_agent() if user_agent is None else user_agent.strip()
    if not agent or not agent.isascii() or not agent.isprintable() or not _CONTACT.search(agent):
        return result.to_dict() | {"status": "provider_unconfigured", "error": "edgar_user_agent_contact_required"}
    try:
        cik = _issuer_cik(query, fetch, agent)
        if not cik:
            return result.to_dict() | {"status": "provider_error", "error": "edgar_issuer_unresolved_use_exact_cik"}
        source = f"{DATA}/submissions/CIK{cik:010d}.json"
        submissions = _read_json(fetch, source, agent)
        issuer = query.issuer
        if (str(submissions.get("cik", "")).zfill(10) != f"{cik:010d}"
                or not submissions.get("name")
                or (issuer.ticker and issuer.ticker.upper().strip() not in submissions.get("tickers", []))
                or (issuer.cik and issuer.companyName and submissions["name"].strip().casefold()
                    != issuer.companyName.strip().casefold())):
            raise ValueError("edgar_submission_issuer_mismatch")
        filing_data = submissions["filings"]
        history = [
            item["name"] for item in filing_data["files"]
            if isinstance(item, dict) and _HISTORY.fullmatch(str(item.get("name"))) and
            query.fromDate <= item.get("filingTo", "") and item.get("filingFrom", "") <= query.toDate
            and item["name"].startswith(f"CIK{cik:010d}-")
        ]
        filings = list(_filing_rows(filing_data["recent"]))
        for filename in history[:2]:
            filings.extend(_filing_rows(_read_json(fetch, f"{DATA}/submissions/{filename}", agent)))
        eligible = {item.strip().upper() for item in query.formTypes}
        seen = set()
        envelopes = []
        omitted = 0
        truncated = len(history) > 2
        for ident, date, accepted, form, period, filename in sorted(
            filings, key=lambda row: (str(row[1]), str(row[2])), reverse=True
        ):
            if not isinstance(date, str) or not query.fromDate <= date <= query.toDate or form not in eligible:
                continue
            if accession and ident != accession or ident in seen:
                continue
            if not _ACCESSION.fullmatch(str(ident)) or not _DOCUMENT.fullmatch(str(filename)):
                omitted += 1
                continue
            seen.add(ident)
            folder = f"{ARCHIVES}/{cik}/{ident.replace('-', '')}"
            filing = _map_filing_to_envelope({
                "accessionNo": ident, "formType": form, "filedAt": accepted,
                "periodOfReport": period, "filingUrl": f"{folder}/{ident}-index.htm",
                "primaryDocumentUrl": f"{folder}/{filename}", "ticker": issuer.ticker,
                "cik": str(cik), "companyName": submissions["name"],
            }, fetched_at=now, replay=replay, provider=PROVIDER, provider_ref=source)
            if filing is None:
                omitted += 1
                continue
            if len(envelopes) >= query.limit:
                truncated = True
                break
            envelopes.append(filing)
        result = replace(result, envelopes=envelopes, omittedRecords=omitted, truncated=truncated)
        output = result.to_dict()
        if not result.envelopes and (result.omittedRecords or accession):
            return output | {"status": "invalid_response" if result.omittedRecords else "provider_error",
                             "error": "edgar_filing_record_invalid" if result.omittedRecords else "edgar_accession_not_in_query"}
        if accession:
            filing = result.envelopes[0].filing
            body = fetch(filing.primaryDocumentUrl, agent, 8 * 1024 * 1024)
            parser = _FilingText()
            parser.feed(body.decode("utf-8", errors="replace"))
            content = "\n".join(parser.parts)
            output["document"] = {"sourceUrl": filing.primaryDocumentUrl, "accession": accession,
                                  "text": content[:16000], "truncated": len(content) > 16000}
        if concept:
            output["companyFacts"] = _company_facts(fetch, agent, cik, concept, query)
        return output
    except HTTPError as error:
        return result.to_dict() | {"status": "provider_error", "error": f"edgar_http_{error.code}"}
    except (TimeoutError, OSError) as error:
        return result.to_dict() | {"status": "provider_error", "error": f"edgar_transport_{type(error).__name__}"}
    except (ValueError, KeyError, TypeError, AttributeError):
        return result.to_dict() | {"status": "invalid_response", "error": "edgar_invalid_response"}
