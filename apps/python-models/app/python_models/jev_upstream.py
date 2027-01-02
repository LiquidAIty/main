# Entity: Trading
# Relationship: Adapts bounded market, EDGAR, and cited Project Know inputs to the pinned Jev repositories and attributes the returned evidence.

import asyncio
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import URLError
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zipfile import ZipFile

from app.application_tool_error import ApplicationToolError
from app.python_models.edgar_filing_reads import (
    ARCHIVES, DATA, TICKERS, _ACCESSION, _CONTACT, _DOCUMENT, _fetch, _filing_rows, _read_json,
)
from app.python_models.knowgraph_jev import JEV_ENDPOINT, JEV_MODEL
from app.python_models.provider_config import sec_edgar_user_agent
from app.python_models.trading_contract import TradingBoundaryError


ROOT = Path(__file__).resolve().parents[4]
SCREENER_PIN = 'fcbb9a27ac380d0fb8fa7710d76a8c729a2fe6f6'
TRADER_PIN = '1f21aa3dcf89e641725a4b6dad998964e24c5f6c'
SCREENER_SHA = '9b168811faa06f6ac422e4d6b0e4cd293924e57bad0407f744bc1144d584efb1'
TRADER_SHA = 'd36220995f53951b8b1eaeaa0c8cc05d829f4e9af8d19caf421f7562f70f96e2'


def source_checkout(name, pin, digest):
    base = f'{name}-{pin}'
    archive = ROOT / 'agent-products' / name / f'{base}.zip'
    checkout = ROOT / 'tmp' / base
    try:
        if sha256(archive.read_bytes()).hexdigest() != digest:
            raise TradingBoundaryError('jev_upstream_archive_hash_mismatch')
        with ZipFile(archive) as bundle:
            for entry in bundle.namelist():
                if entry.endswith(('.py', '.ts', 'package.json', 'package-lock.json', 'LICENSE')):
                    installed = checkout / entry.removeprefix(base + '/')
                    if installed.read_bytes() != bundle.read(entry):
                        raise TradingBoundaryError('jev_upstream_checkout_hash_mismatch')
    except OSError as exc:
        raise TradingBoundaryError('jev_upstream_checkout_unavailable') from exc
    return checkout


def completed_equity_bars(symbol, cutoff, count=65):
    from pandas import Timedelta
    from app.python_models.trading_forecast import _prepare_history, _read_completed_pool, _timestamp

    cutoff = _timestamp(cutoff)
    bars = _read_completed_pool(symbol, '1Day', cutoff - Timedelta(days=count * 2 + 24), cutoff, count)
    return _prepare_history(bars, cutoff, count)[0]


def _issuer_evidence(symbol, cik, history, cutoff, agent):
    cik_token = str(cik).zfill(10)
    source = f'{DATA}/api/xbrl/companyfacts/CIK{cik_token}.json'
    facts = _read_json(_fetch, source, agent, 20 * 1024 * 1024)
    profile = _read_json(_fetch, f'{DATA}/submissions/CIK{cik_token}.json', agent)
    if facts.get('cik') != cik or str(profile.get('cik')).zfill(10) != cik_token or symbol not in profile.get('tickers', []):
        raise ValueError('SEC issuer identity differs from the current ticker mapping.')
    filings = []
    for accession, date, accepted, form, period, document in _filing_rows(profile['filings']['recent']):
        if not isinstance(accepted, str) or not _ACCESSION.fullmatch(str(accession)):
            continue
        received = datetime.fromisoformat(accepted.replace('Z', '+00:00'))
        if received.tzinfo is not None and received <= cutoff:
            filings.append((received, accession, date, form, document))
    item = dict(symbol=symbol, facts=facts, submissions=profile, history=history[-26:], sourceUrl=source,
                availableAccessions=[entry[1] for entry in filings], recentSince=str(cutoff.date().replace(year=cutoff.year-1, day=1)))
    item['filingDates'] = {
        urlsplit(f"{ARCHIVES}/{cik}/{accession.replace('-', '')}/{document}").path: str(filed_at)
        for _, accession, filed_at, _, document in filings if _DOCUMENT.fullmatch(str(document))
    }
    annual = next((entry for entry in sorted(filings, reverse=True) if
                   entry[3] == '10-K' and _DOCUMENT.fullmatch(str(entry[4]))), None)
    if annual:
        _, accession, date, form, document = annual
        url = f"{ARCHIVES}/{cik}/{accession.replace('-', '')}/{document}"
        item.update(filing=dict(accession=accession, filedAt=date, form=form, primaryDocument=document), filingUrl=url)
        try:
            item['html'] = _fetch(url, agent, 6 * 1024 * 1024).decode('utf-8', errors='replace')
        except (ValueError, URLError):
            pass
    return item


def _project_know_evidence(project_id: str, references: list[str], as_of: str, filing_dates: dict[str, str]) -> list[dict]:
    from app.python_models.graph_read_contract import GraphReadError
    from app.python_models.knowgraph_exact_reads import read_knowgraph_exact
    from app.python_models.knowgraph_know_contract import know_from_properties

    evidence = []
    cutoff_date = date.fromisoformat(as_of)
    for reference in dict.fromkeys(references):
        try:
            episode_id = str(UUID(reference.strip()))
        except ValueError:
            continue
        try:
            record = read_knowgraph_exact(project_id, 'graphitiEpisodeId', episode_id)
        except GraphReadError as error:
            raise TradingBoundaryError(f'jev_project_evidence_read_failed:{episode_id}:{error}') from error
        know = know_from_properties(record['properties']) if record else None
        if not know:
            continue
        citation = know['citation']
        published_at = citation.get('publishedAt')
        if not published_at:
            source = urlsplit(citation['url'])
            # The same issuer's SEC submissions already verified these filings against the cutoff.
            if source.scheme == 'https' and source.netloc.lower() in {'sec.gov', 'www.sec.gov'}:
                published_at = filing_dates.get(source.path)
        try:
            published_date = date.fromisoformat(str(published_at)[:10])
        except ValueError:
            continue
        # A publication date alone cannot establish availability before that day's close.
        if published_date >= cutoff_date:
            continue
        evidence.append(dict(id=episode_id, observation=know['observation'],
                             sourceUrl=citation['url'], publishedAt=published_at))
    return evidence


def fundamental_scan(symbols, benchmark, cutoff, *, project_id: str = '', evidence_refs: dict | None = None):
    from app.python_models.trading_forecast import TradingForecastError, _timestamp

    checkout = source_checkout('jev-screener', SCREENER_PIN, SCREENER_SHA)
    agent = sec_edgar_user_agent()
    if not agent.isascii() or not agent.isprintable() or not _CONTACT.search(agent):
        raise TradingBoundaryError('edgar_user_agent_contact_required')
    key = os.environ.get('OPENROUTER_API_KEY')
    if not key:
        raise TradingBoundaryError('jev_provider_credential_unavailable')
    benchmark_history = completed_equity_bars(benchmark, cutoff)
    anchor = _timestamp(benchmark_history[-1]['availableAfter'])
    # SEC filing dates are U.S. dates. A completed Friday bar can be Saturday in UTC.
    as_of = anchor.tz_convert('America/New_York').date().isoformat()
    issuer_rows = _read_json(_fetch, TICKERS, agent).values()
    candidates = []
    for symbol in symbols:
        ids = {row['cik_str'] for row in issuer_rows if row.get('ticker') == symbol
               and type(row.get('cik_str')) is int and row['cik_str'] > 0}
        history = []
        try:
            history = completed_equity_bars(symbol, anchor)
            if len(ids) != 1 or _timestamp(history[-1]['availableAfter']) != anchor:
                raise ValueError('Unique SEC issuer and common benchmark close are required.')
            candidates.append(_issuer_evidence(symbol, next(iter(ids)), history, anchor, agent))
        except (URLError, ValueError, TradingForecastError, KeyError) as error:
            candidates.append(dict(symbol=symbol, history=history[-26:], reason=f'Evidence unavailable ({type(error).__name__}).'))
    for candidate in candidates:
        filing_dates = candidate.pop('filingDates', {})
        if evidence_refs:
            candidate['projectEvidence'] = _project_know_evidence(
                project_id, evidence_refs.get(candidate['symbol'], []), as_of, filing_dates,
            )
    result = run_source(['node', '--disable-warning=ExperimentalWarning',
                         str(Path(__file__).with_name('jev_screener.mjs')), str(checkout)],
                        dict(asOf=as_of, candidates=candidates, endpoint=JEV_ENDPOINT, model=JEV_MODEL),
                        {'OPENROUTER_API_KEY': key}, timeout=200)
    return dict(**result, source=dict(repository='https://github.com/alexmarianetti100-debug/jev-screener',
                revision=SCREENER_PIN, license='MIT', modules=['edgar.ts', 'observation.ts', 'metrics.ts', 'peers.ts', 'screen.ts']),
                benchmark=benchmark, benchmarkHistory=benchmark_history[-26:],
                cutoff=anchor.isoformat(), asOf=as_of, timeframe='1Day',
                objective='fundamental research', forwardGrade='PENDING',
                status='available' if any(row['status'] == 'complete' for row in result['candidates']) else 'unavailable')


async def pick_stocks(benchmark, *, projectId, deckId, _callerCardId, candidates=None,
                      evidenceRefs=None, end=None, methodology='jev', swing=None):
    from app.python_models.stock_discovery import discover_stocks
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import (
        ANALYST_SCREEN, HEDGER_SCREEN, STOCK_PICKER_GRANT, require_forecast_card, save_forecast,
    )

    card = await asyncio.to_thread(require_forecast_card, projectId, deckId, _callerCardId,
                                   grant=STOCK_PICKER_GRANT)
    if card['runtime_profile'] not in {'bear', 'signal-analyst'}:
        raise ApplicationToolError('The saved Analyst or Hedger owns new fundamental screens.')
    screen_kind = ANALYST_SCREEN if card['runtime_profile'] == 'signal-analyst' else HEDGER_SCREEN
    peer = benchmark.strip().upper()
    names = [value.strip().upper() for value in candidates or []]
    if not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', value) for value in [peer, *names]):
        raise ApplicationToolError('Provide valid US equity symbols.')
    if methodology not in {'jev', 'swing', 'combined'}:
        raise ApplicationToolError('methodology_invalid')
    now = datetime.now(timezone.utc)
    if candidates is None:
        if end or evidenceRefs:
            if methodology == 'jev':
                raise ApplicationToolError('Stock discovery uses current market observations.')
            if evidenceRefs:
                raise ApplicationToolError('Swing discovery does not accept candidate evidence references.')
        cutoff = now if end is None else _timestamp(end)
        if cutoff > now:
            raise ApplicationToolError('The screen cutoff cannot be in the future.')
        return await asyncio.to_thread(
            discover_stocks, peer, cutoff, watched=await asyncio.to_thread(_research_symbols,projectId,deckId),
            methodology=methodology, swing=swing)
    if not 2 <= len(names) <= 8 or len(set(names)) != len(names) or peer in names:
        raise ApplicationToolError('Supply two to eight distinct operating companies and a separate benchmark.')
    refs = evidenceRefs or {}
    if set(refs) - set(names) or any(len(values) > 12 or any(
            not ref.strip() or len(ref) > 350 for ref in values) for values in refs.values()):
        raise ApplicationToolError('Candidate evidence references must be bounded and keyed by candidate symbol.')
    if refs and not card.get('can_read_knows'):
        raise ApplicationToolError('Project evidence requires the saved Know read grant.')
    cutoff = _timestamp(end or now.isoformat())
    if cutoff > now:
        raise ApplicationToolError('The stock picker cutoff cannot be in the future.')
    if methodology in {'swing', 'combined'}:
        identity = str(uuid4())
        swing_result = await asyncio.to_thread(
            discover_stocks, peer, cutoff, methodology=methodology, swing=swing, focus=names)
        if methodology == 'swing':
            return swing_result
        # Combined keeps the existing fundamental judgment and adds the swing
        # assessment for the same symbols; only names that pass both are ranked.
        fundamental = await asyncio.to_thread(fundamental_scan, names, peer, cutoff,
                                              project_id=projectId, evidence_refs=refs)
        swing_by = {row['symbol']: row for row in swing_result.get('candidates', [])}
        for row in fundamental.get('candidates', []):
            measured = swing_by.get(row.get('symbol'), {})
            assessment = measured.get('swing')
            score = ((row.get('native') or {}).get('attractiveness') or {}).get('score')
            if assessment and assessment.get('eligible') and row.get('status') == 'complete' \
                    and isinstance(score, (int, float)):
                row['swing'] = assessment
                row['swingMetadata'] = measured.get('swingMetadata')
                row['swing']['combinedScore'] = round((assessment['score'] + score * 25) / 2, 2)
            else:
                row['swing'] = {**assessment, 'eligible': False, 'rank': None} if assessment else {
                    'version': 'swing-v1', 'eligible': False, 'rank': None, 'rejections': ['swing_not_assessed']}
                row['swing']['combinedScore'] = None
        eligible = sorted((row for row in fundamental.get('candidates', [])
                           if row.get('swing', {}).get('eligible') and row['swing'].get('combinedScore') is not None),
                          key=lambda row: (-row['swing']['combinedScore'], row['symbol']))[:8]
        fundamental.update(kind=screen_kind, component='jev.fundamental+swing', forecastId=identity,
                           candidateBookId=identity, shortlist=[row['symbol'] for row in eligible],
                           candidates=[row for row in fundamental.get('candidates', []) if row.get('swing')],
                           methodology={'name': 'combined', 'version': 'swing-v1',
                                        'combine': '50% swing score + 25 x JEV attractiveness (0-4)',
                                        'weights': (swing_result.get('methodology') or {}).get('weights')})
        await asyncio.to_thread(save_forecast, projectId, deckId, _callerCardId, fundamental, str(card['current_revision_id']))
        return fundamental
    result = await asyncio.to_thread(fundamental_scan, names, peer, cutoff,
                                     project_id=projectId, evidence_refs=refs)
    identity = str(uuid4())
    result.update(kind=screen_kind, component='jev.fundamental', forecastId=identity, candidateBookId=identity,
                  requestedCutoff=cutoff.isoformat() if end else None)
    await asyncio.to_thread(save_forecast, projectId, deckId, _callerCardId, result, str(card['current_revision_id']))
    return result


def candidate_book_provenance(screen):
    candidates = screen['candidates']
    requested = screen.get('requestedCutoff')
    cutoff_mode = 'unrecorded'
    if 'requestedCutoff' in screen:
        cutoff_mode = 'requested' if requested is not None else 'latest_completed'
    return {
        'requestedCutoff': requested,
        'cutoffMode': cutoff_mode,
        'screenCoverage': {
            'complete': sum(candidate.get('status') == 'complete' for candidate in candidates),
            'total': len(candidates),
        },
    }


def _research_symbols(project,deck):
    from app.python_models.postgres import connect_postgres
    with connect_postgres() as db, db.cursor() as cur:
        cur.execute("""SELECT DISTINCT symbol FROM (
            SELECT data_provenance #>> '{definition,ticker}' AS symbol FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND status='completed'
              AND data_provenance #>> '{definition,periodMode}'='bot_only'
            UNION SELECT symbol FROM ag_catalog.trading_ticker_mandates
            WHERE project_id=%s AND deck_id=%s AND status='monitoring'
        ) p WHERE symbol ~ '^[A-Z][A-Z0-9.-]{0,11}$' ORDER BY symbol LIMIT 64""",(project,deck,project,deck))
        return [row[0] for row in cur.fetchall()]


async def discover_for_hedger(benchmark, project, deck, card, *, methodology='jev', swing=None):
    from app.python_models.stock_discovery import discover_stocks
    from app.python_models.trading_forecast_store import require_forecast_card

    authority = await asyncio.to_thread(require_forecast_card, project, deck, card, grant='trading.discover_stocks')
    if authority['runtime_profile'] not in {'bear', 'signal-analyst'}:
        raise ApplicationToolError('Fundamental stock discovery requires the saved Analyst or Hedger.')
    benchmark = benchmark.strip().upper()
    if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', benchmark):
        raise ApplicationToolError('Provide a valid US equity benchmark.')
    watched = await asyncio.to_thread(_research_symbols,project,deck)
    result = await asyncio.to_thread(discover_stocks, benchmark, watched=watched,
                                     methodology=methodology, swing=swing)
    if methodology in {'swing', 'combined'}:
        return result
    eligible = set(result.get('fundamentalCandidates', ()))
    fields = ('return20','relative20','relative5','relativeVolume','averageDollarVolume','volume','dollarVolume',
              'gapPercent','atr14','atrPercent','moveATR','relativeATR','premarketVolume','premarketSessions',
              'premarketRVOL','regularVolume','regularSessions','regularRVOL','spreadBps','quoteTime')
    result['candidates'] = [{'symbol': row['symbol'], 'discoveredBy':row['discoveredBy'],
                             **{key: row['discovery'].get(key) for key in fields}}
                            for index, row in enumerate(result['candidates']) if row['symbol'] in eligible or row['symbol'] in watched or index < 4]
    result.pop('shortlist', None)
    return result


def run_source(command, request, extra_env=None, *, timeout=45):
    env = {key: os.environ[key] for key in ('PATH', 'SystemRoot', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP')
           if key in os.environ}
    env.update(extra_env or {})
    try:
        completed = subprocess.run(command, input=json.dumps(request, allow_nan=False), text=True, encoding='utf-8',
                                   capture_output=True, cwd=ROOT, env=env, check=True, timeout=timeout)
        return json.loads(completed.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise TradingBoundaryError(f'jev_upstream_execution_unavailable:{type(exc).__name__}') from exc
