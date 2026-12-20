"""Index saved Quant receipts as AgentGraph Works without re-running a strategy."""
# Entity: AgentGraph
# Relationship: Links each completed Quant receipt to its original author and both exact ticker and bot subjects through one idempotent Work.
# Entity: Trading
# Relationship: Reconciles saved single-instrument evaluations and projects comparable historical results with the recorded eligibility checks.
# Entity: Automated Trading Bots
# Relationship: Maps receipt strategy and engine identities to their shared implementation, registered parameters and supporting tests.

from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
import logging
import math
import re
from uuid import UUID, uuid5

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.application_tool_error import ApplicationToolError
from . import agentgraph_records as records
from .agentgraph_query import execute_fixed_agentgraph_query, prepare_agentgraph
from .canonical_entity_directory import build_canonical_entity_directory
from .postgres import connect_postgres
from .project_subjects import lock_subjects

ORIGIN = "quant.backtest.v1"
CATEGORY = "Automated Trading Bots"
ROOT = "apps/python-models/app/python_models/"
METRICS = ("pnl", "pnl_per_1000", "drawdown", "gross_losses", "gross_wins", "worst_loss", "peak_commitment",
           "avg_commitment", "avg_active_capital", "fees", "trades", "win_rate", "fitness", "net_return",
           "winning_trades", "losing_trades", "capital_return", "peak_efficiency", "loss_adjusted_efficiency",
           "sharpe", "sortino", "out_of_sample")
SUBJECTS = (("thinkgraph", "engraphisEntityId"), ("knowgraph", "graphitiEntityId"))


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


@lru_cache(maxsize=1)
def _registry():
    from .trading_backtest import strategy_registry
    return strategy_registry()


def _bot_name(bot):
    if bot == "channel_20_10":
        return "Turtle · Donchian 20/10"
    label = _registry().get(bot, {}).get("name") or bot.replace("_", " ").title()
    return label if label.lower().endswith(" bot") else label + " bot"


def _source(bot, engine, execution):
    from .indicator_bot_rules import DAILY_RULES, TEMPLATES
    from .quant_pine import ENGINE
    from .option_signals import UNDERLYING
    files, tests = [], []
    if execution == ENGINE or engine == "buy_and_hold":
        files.append("quant_pine")
        tests.append("test_quant_pine")
    if engine == "channel_20_10":
        files.append("workbench_bots")
        tests.append("test_workbench_bots")
    elif engine == "supertrend_long":
        files.append("trading_chart_context")
    elif engine == UNDERLYING:
        files.append("option_signals")
        tests.append("test_option_signals")
    elif engine in TEMPLATES:
        files.append("indicator_bot_rules")
        if engine == "custom_indicator":
            files.append("quant_count_studies")
            tests.append("test_quant_count_studies")
        if engine in DAILY_RULES:
            files.append("daily_strategy_rules")
            tests.append("test_daily_strategy_rules")
    elif engine != "buy_and_hold":
        return [], []
    paths = [ROOT + name + ".py" for name in files]
    if engine == "custom_indicator":
        from .quant_study_archive import DATA
        paths.append(f"outputs/forecast-workbench/{DATA.name}/candidates.py")
    return paths, [ROOT + name + ".py" for name in tests]


def _result(study, event):
    definition = study["definition"]
    ticker = definition.get("ticker")
    if (not isinstance(ticker, str) or not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,11}", ticker)
            or study["symbols"] != [ticker] or not all(definition.get(k) for k in ("first", "last", "timeframe"))):
        return None
    if event.get("status") != "completed" or not isinstance(event.get("metrics"), dict):
        return None
    solution = event.get("id")
    if not isinstance(solution, str) or not solution or len(solution) > 256:
        return None
    genome = event.get("genome") or {}
    genes = genome.get("genes") or {}
    strategy = genome.get("strategy") or study["configurations"].get(solution) or study["strategy"] or {}
    bot = genes.get("baseBot") or strategy.get("bot") or definition.get("bot")
    if not isinstance(bot, str) or not bot or len(bot) > 140:
        return None
    path = event.get("executionPath") or {}
    engine = path.get("engine") if isinstance(path, dict) else None
    engine = engine or study["engine"]
    rule = strategy.get("engine") or bot
    metrics = {k: _number(event["metrics"][k]) for k in METRICS if k in event["metrics"]}
    metrics["realized"] = _number(event.get("realized"))
    metrics["unrealized"] = _number(event.get("unrealized"))
    metrics["fitness"] = _number(event.get("fitness", metrics.get("fitness")))
    review = event.get("eligibility") or {}
    phase = event.get("phase") or "evaluation"
    family = genome.get("category") or definition.get("periodMode")
    from .daily_strategy_rules import DAILY_RULES
    group = DAILY_RULES[bot][1] if bot in DAILY_RULES else family
    configuration = {k: strategy.get(k) for k in ("engine", "side", "startingCapital", "feeBps",
                     "slippagePerShare", "baseAllocationPercent") if strategy.get(k) is not None}
    settings = strategy.get("settings") or {}
    configuration["rules"] = settings.get("strategy") or {
        k: settings[k] for k in ("system", "atrLength", "trendLength", "trendMultiplier") if k in settings}
    configuration["genes"] = genes
    comparable = [definition["first"], definition["last"], definition["timeframe"], study["feed"],
                  study["sessions"], engine, phase, family, strategy.get("startingCapital"),
                  strategy.get("feeBps"), strategy.get("slippagePerShare"), definition.get("periodMode")]
    return dict(ticker=ticker, bot=bot, botName=_bot_name(bot), rule=rule, family=group, category=family, phase=phase, engine=engine,
                study=study["study"], solution=solution, parent=definition.get("parentStudyId"),
                first=definition["first"], last=definition["last"], timeframe=definition["timeframe"],
                sessions=study["sessions"], feed=study["feed"], receipt=event.get("sourceReceipt"),
                version=path.get("version") if isinstance(path, dict) else None,
                completed=study["finished"].isoformat(), submitted=study["submitted"].isoformat(),
                selectedInStudy=solution in (study["saved"] or {}), status="completed", configuration=configuration,
                configurationId=sha256(_json(configuration).encode()).hexdigest(),
                metrics=metrics, comparable=sha256(_json(comparable).encode()).hexdigest(),
                eligible=review.get("baselineEligible") is True if family == "original"
                else review.get("eligibleForValidation") is True or review.get("qualified") is True,
                eligibility=review.get("status"), reason=review.get("reason"), reused=bool(event.get("reused")))


def _studies(cur, project, deck, study_id, annual):
    from .quant_optimization import _comparison_member
    cur.execute("""SELECT r.lifecycle_run_id::text AS study,r.card_id,r.card_revision_id::text AS revision,
        r.source_execution,r.finished_at AS finished,r.created_at AS submitted,r.symbols,
        r.data_provenance->'savedSolutions' AS saved,r.data_provenance->'definition' AS definition,
        r.data_provenance->>'executionEngine' AS engine,r.data_provenance->>'marketFeed' AS feed,
        r.data_provenance->'coverage'->'evaluationSessions' AS sessions,
        r.data_provenance->'strategy' AS strategy
        FROM ag_catalog.trading_lifecycle_runs r
        JOIN ag_catalog.agent_card_revisions a ON a.revision_id=r.card_revision_id AND a.card_id=r.card_id
        WHERE r.project_id=%s AND r.deck_id=%s AND a.runtime_profile='quant-analyst'
          AND r.status='completed' AND r.finished_at IS NOT NULL AND r.mode='workbench'
          AND r.data_provenance->>'format'='quant.count-study.v1'
          AND coalesce(r.data_provenance->>'control','completed')='completed'
          AND (%s::uuid IS NULL OR r.lifecycle_run_id=%s::uuid) ORDER BY r.created_at DESC,r.lifecycle_run_id DESC""",
        (project, deck, study_id, study_id))
    for study in cur.fetchall():
        d = study["definition"] or {}
        if annual and (not _comparison_member(d) or d["timeframe"] != "1Day" or (d["first"], d["last"]) != annual):
            continue
        cur.execute("""SELECT
            (SELECT jsonb_object_agg(c->>'id',c->'strategy') FROM jsonb_array_elements(data_provenance->'candidates') c
             WHERE c->>'id' IS NOT NULL AND c ? 'strategy') AS configurations,
            (SELECT jsonb_agg(jsonb_build_object('id',e->'id','status',e->'status','phase',e->'phase',
                'genome',e->'genome','eligibility',e->'eligibility','executionPath',e->'executionPath',
                'sourceReceipt',e->'sourceReceipt','reused',e->'reused','fitness',e->'fitness',
                'realized',e->'realized','unrealized',e->'unrealized',
                'metrics',(e->'metrics') - ARRAY['account_history','purchase_history','realized_sessions']))
             FROM jsonb_array_elements(lifecycle_events) e) AS events
            FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND lifecycle_run_id=%s""",
            (project, deck, study["study"]))
        data = cur.fetchone()
        study["configurations"] = data["configurations"] or {}
        yield study, data["events"] or []


def _subject(entry):
    return [{"authority": authority, "entityId": entry[field]} for authority, field in SUBJECTS if entry.get(field)]


def _create_missing(project, names):
    from .engraphis import SERVICE_LOCK, get_service
    from .thinkgraph_relationship_settlement import upsert_canonical_entity
    store = get_service(project).store
    with SERVICE_LOCK, store.write_transaction():
        workspace = store.get_or_create_workspace(project)
        for name in sorted(names):
            upsert_canonical_entity(store, workspace_id=workspace, name=name)
            # Engraphis may have grouped a newly upserted name with a different
            # strategy by token overlap. Only an exact, unique registry subject
            # can override this automatic alias. Never change a deliberate merge.
            matches = store.conn.execute(
                "SELECT id,canonical_id,canonical_method FROM entities WHERE workspace_id=? "
                "AND repo_id IS NULL AND name=? AND etype='person_or_concept'", (workspace,name),
            ).fetchall()
            if len(matches) != 1:
                raise ApplicationToolError("quant_subject_name_ambiguous")
            row = matches[0]
            if row["canonical_id"] != row["id"]:
                if row["canonical_method"] != "token_overlap":
                    raise ApplicationToolError("quant_subject_explicit_alias")
                store.conn.execute(
                    "UPDATE entities SET canonical_id=id,canonical_method='provided',canonical_confidence=1.0 "
                    "WHERE workspace_id=? AND id=? AND name=? AND canonical_method='token_overlap'",
                    (workspace,row["id"],name))


def _persist(cur, project, deck, card, members, batch, bots):
    """Create only missing records and their AGE links in the same PostgreSQL transaction."""
    owner = members[-1]
    rows = []
    for study, result, key in batch:
        title = f"{result['ticker']} · {result['botName']} · {result['first']} – {result['last']} · {result['timeframe']}"
        metrics = result["metrics"]
        content = title + "\n\n" + " · ".join(f"{name} {metrics[field]:,.2f}" for name, field in (
            ("Net P&L", "pnl"), ("Realized", "realized"), ("Trades", "trades")) if metrics.get(field) is not None)
        bot_members = bots[result["bot"]]
        details = {"origin": ORIGIN, "title": title, "subjectRef": owner,
                   "botRef": bot_members[-1], "subjectMembers": members + bot_members, "result": result}
        sources = ["study:" + result["study"], "solution:" + result["solution"]]
        uid = str(uuid5(UUID(project), _json([deck, card, key])))
        rows.append(dict(id=uid, revision=study["revision"], title=title, content=content, details=details,
                         sources=sources, execution=study["source_execution"], occurred=result["completed"], key=key,
                         digest=sha256(_json([content, details, sources]).encode()).hexdigest()))
    cur.execute("""INSERT INTO ag_catalog.agent_records
        (record_id,project_id,deck_id,card_id,card_revision_id,record_kind,content,details,source_references,
         source_execution,event_at,idempotency_key,payload_sha256)
        SELECT x.id,%s,%s,%s,x.revision,'subject_work',x.content,x.details,x.sources,x.execution,x.occurred,x.key,x.digest
        FROM jsonb_to_recordset(%s) AS x(id uuid,revision uuid,content text,details jsonb,sources jsonb,execution jsonb,
             occurred timestamptz,key text,digest text)
        ON CONFLICT (project_id,deck_id,card_id,idempotency_key) DO NOTHING
        RETURNING record_id::text AS id,created_at""", (project, deck, card, Jsonb(rows)))
    saved = [{"id": row["id"], "created": row["created_at"].isoformat()} for row in cur.fetchall()]
    if len(saved) != len(rows):
        raise ApplicationToolError("quant_work_concurrent_write")
    prepare_agentgraph(cur)
    args = dict(project=project, deck=deck, card=card, works=saved)
    linked = execute_fixed_agentgraph_query(cur, """
        MATCH (c:Card {projectId:$project,deckId:$deck,cardId:$card})
        UNWIND $works AS w
        CREATE (c)-[:AUTHORED]->(r:Record {projectId:$project,deckId:$deck,recordId:w.id,kind:'subject_work',createdAt:w.created})
        RETURN r.recordId""", args, "id agtype")
    if {item["id"] for item in linked} != {r["id"] for r in saved}:
        raise ApplicationToolError("quant_work_authorship_mismatch")
    return len(saved)


def _link(cur, project, deck, member, ids):
    links = execute_fixed_agentgraph_query(cur, """
        MERGE (n:NativeReference {projectId:$project,deckId:$deck,authority:$authority,nativeId:$subject})
        WITH n MATCH (r:Record {projectId:$project,deckId:$deck})
        WHERE r.recordId IN $ids MERGE (r)-[:REFERENCES {role:'subject'}]->(n) RETURN r.recordId""",
        dict(project=project, deck=deck, authority=member["authority"], subject=member["entityId"], ids=ids),
        "id agtype")
    if sorted(row["id"] for row in links) != sorted(ids):
        raise ApplicationToolError("quant_work_subject_mismatch")


def _check_links(cur, project, deck):
    prepare_agentgraph(cur)
    links = execute_fixed_agentgraph_query(cur, """
        MATCH (c:Card {projectId:$project,deckId:$deck})-[:AUTHORED]->(r:Record {projectId:$project,deckId:$deck,kind:'subject_work'})
        MATCH (r)-[:REFERENCES {role:'subject'}]->(n:NativeReference {projectId:$project,deckId:$deck})
        RETURN c.cardId,r.recordId,n.authority,n.nativeId""", dict(project=project, deck=deck),
        "card agtype, work agtype, authority agtype, subject agtype")
    return Counter((r["card"],r["work"],r["authority"],r["subject"]) for r in links)


def reconcile(project, deck, *, study_id=None, annual=None, apply=False):
    """Read-only unless apply is explicit. Only signed-in Project services supply the scope."""
    project = str(UUID(str(project)))
    if not study_id and not annual:
        raise ValueError("Select a completed study or an annual comparison period.")
    directory = build_canonical_entity_directory(project)
    names = {e["canonicalName"]: e for e in directory["entities"]}
    bot_names = {}
    by_ticker = defaultdict(list)
    counts, pairs, missing_code = Counter(), set(), set()
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        if not apply:
            cur.execute("SET TRANSACTION READ ONLY")
        else:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("quant-works:" + project + ":" + deck,))
            for authority, _ in SUBJECTS:
                lock_subjects(db, project, authority)
        cur.execute("""SELECT idempotency_key,card_id,record_id::text AS id,details FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND record_kind='subject_work'
            AND details->>'origin'=%s AND (%s::text IS NULL OR details->'result'->>'study'=%s)""",
            (project, deck, ORIGIN, study_id, study_id))
        existing = {(r["card_id"],r["idempotency_key"]): r for r in cur.fetchall()}
        linked = _check_links(cur, project, deck)
        required = defaultdict(list)
        authors = set()
        for study, events in _studies(cur, project, deck, study_id, annual):
            card = study["card_id"]
            if card not in authors:
                for grant in ("trading.get_backtest", "agentgraph.submit_work"):
                    if records._scope(cur, project, deck, card, grant)["runtime_profile"] != "quant-analyst":
                        raise ApplicationToolError("quant_work_author_invalid")
                authors.add(card)
            seen = set()
            for event in events:
                item = _result(study, event)
                if not item:
                    counts["unresolved"] += 1
                    continue
                ticker, bot = item["ticker"], item["bot"]
                bot_names[bot] = item["botName"]
                key = "quant:" + study["study"] + ":" + sha256(item["solution"].encode()).hexdigest()
                if key in seen:
                    raise ApplicationToolError("quant_work_solution_identity_ambiguous")
                seen.add(key)
                counts["eligible"] += 1
                pairs.add((ticker, bot))
                if not _source(bot, item["rule"], item["engine"])[0]:
                    missing_code.add(bot)
                if (card, key) in existing:
                    row = existing[card, key]
                    prior = row["details"]
                    if (prior["result"]["study"] != item["study"] or prior["result"]["solution"] != item["solution"]
                            or prior["result"]["bot"] != bot or prior["result"]["ticker"] != ticker
                            or prior["result"]["metrics"] != item["metrics"]
                            or prior["subjectRef"] not in _subject(names.get(ticker, {}))
                            or prior["botRef"] not in _subject(names.get(item["botName"], {}))):
                        raise ApplicationToolError("quant_work_existing_reference_conflict")
                    for field in ("subjectRef","botRef"):
                        member = prior[field]
                        count = linked[card,row["id"],member["authority"],member["entityId"]]
                        if count > 1:
                            raise ApplicationToolError("quant_work_duplicate_relationship")
                        if not count:
                            required[member["authority"],member["entityId"]].append(row["id"])
                            counts["missingTickerLinks" if field=="subjectRef" else "missingBotLinks"] += 1
                    counts["existing"] += 1
                    continue
                by_ticker[ticker].append((study, item, key))
        absent = set(by_ticker) - names.keys()
        missing_bots = set(bot_names.values()) - names.keys()
        if len({n.casefold() for n in bot_names.values()}) != len(bot_names):
            raise ApplicationToolError("quant_work_ambiguous_bot")
        collisions = {n for n in absent | missing_bots if any(k.strip().casefold() == n.casefold() for k in names)}
        if collisions:
            raise ApplicationToolError("quant_work_ambiguous_ticker")
        if apply and by_ticker:
            _create_missing(project, absent | missing_bots | ({CATEGORY, "Swing Trading Bots"} - names.keys()))
            names = {e["canonicalName"]: e for e in build_canonical_entity_directory(project)["entities"]}
            bots = {bot:_subject(names[name]) for bot,name in bot_names.items()}
            pointers = {(m["authority"], m["entityId"]) for members in bots.values() for m in members}
            if len(pointers) != sum(map(len,bots.values())):
                raise ApplicationToolError("quant_work_ambiguous_bot")
            for ticker, group in by_ticker.items():
                members = _subject(names[ticker])
                for study,item,key in group:
                    identity = str(uuid5(UUID(project), _json([deck, study["card_id"], key])))
                    for member in (members[-1],bots[item["bot"]][-1]):
                        required[member["authority"],member["entityId"]].append(identity)
                for card in authors:
                    batch = [r for r in group if r[0]["card_id"] == card]
                    for offset in range(0, len(batch), 100):
                        counts["created"] += _persist(cur, project, deck, card, members, batch[offset:offset+100], bots)
        if apply:
            for (authority,identifier),ids in required.items():
                _link(cur,project,deck,{"authority":authority,"entityId":identifier},ids)
                counts["linked"] += len(ids)
    return dict(counts, pairs=len(pairs), bots=len(bot_names), missingBots=len(missing_bots),
                missing=sum(map(len, by_ticker.values())),
                missingSubjects=sorted(absent), missingImplementations=sorted(missing_code),
                proposed={ticker:len(batch) for ticker,batch in sorted(by_ticker.items())})


def completed_study(project, deck, study_id):
    """Index only durable completion. A projection failure must not change a simulation's outcome."""
    try:
        return reconcile(project, deck, study_id=str(study_id), apply=True)
    except Exception as exc:
        logging.getLogger(__name__).warning("Quant Work association pending for %s (%s)", study_id, type(exc).__name__)
        return None
