"""Two views of the same AgentGraph backtest Works."""
# Entity: AgentGraph
# Relationship: Reads published evaluation records through either subject and maintains one research selection edge per ticker and bot.
# Entity: Trading
# Relationship: Ranks comparable completed evaluations without overweighting repeated runs or treating research selection as trading approval.
# Entity: CodeGraph
# Relationship: Projects the current implementation and test paths of an exact bot or a ticker's selected bots for the existing source reader.

from __future__ import annotations

from collections import defaultdict
import json
import math

from psycopg.rows import dict_row
from app.application_tool_error import ApplicationToolError
from .agentgraph_query import execute_fixed_agentgraph_query, prepare_agentgraph
from .agentgraph_records import _id
from .postgres import connect_postgres
from .quant_works import CATEGORY, ORIGIN, _source

METRICS = {
    "realized": "Net realized profit", "pnl": "Net P&L", "pnl_per_1000": "Profit per $1,000",
    "gross_losses": "Gross losses", "drawdown": "Drawdown", "worst_loss": "Worst loss",
    "peak_commitment": "Peak principal", "avg_active_capital": "Average active capital",
    "capital_return": "Capital return", "loss_adjusted_efficiency": "Loss-adjusted efficiency",
    "fitness": "Fitness", "out_of_sample": "Out-of-sample profit", "win_rate": "Win rate",
}
LOWER = {"gross_losses", "drawdown", "worst_loss", "peak_commitment", "avg_active_capital"}


def ranked(rows, *, by_bot, metric="realized", top="10"):
    if metric not in METRICS or top not in {"winner", "5", "10", "25", "all", "custom"}:
        raise ApplicationToolError("invalid_backtest_ranking")
    groups = defaultdict(list)
    for row in rows:
        groups[row["ticker"] if by_bot else row["bot"]].append(row)
    # Retain every execution. Newest submitted study wins, never the most profitable repeat.
    representatives = []
    for key, group in groups.items():
        group.sort(key=lambda w: (bool(w.get("selectedInStudy")), w["submitted"], w["study"], w["solution"]), reverse=True)
        item = group[0]
        value = item["metrics"].get(metric)
        if value is not None or top in ("all", "custom"):
            representatives.append((key, value, group))
    sign = 1 if metric in LOWER else -1
    representatives.sort(key=lambda e: (e[1] is None, sign * (e[1] or 0), e[0]))
    measured = sum(v is not None for _, v, _ in representatives)
    count = len(representatives) if top in ("all", "custom") else (
        min(measured, 1) if top == "winner" else math.ceil(measured * int(top) / 100))
    return dict(population=len(groups), measured=measured, count=count,
                profitable=sum((g[0]["metrics"].get("pnl") or 0) > 0 for g in groups.values()),
                eligible=sum(g[0]["eligible"] for g in groups.values()),
                groups=[dict(key=k, value=v, works=g) for k, v, g in representatives[:count]])


def _member(ref):
    return {"authority": ref["authority"], "id": ref["entityId"]}


def _selections(cursor, project, deck):
    prepare_agentgraph(cursor)
    result = execute_fixed_agentgraph_query(cursor, """
        MATCH (a:NativeReference {projectId:$p,deckId:$d})-[s:REFERENCES {role:'research_selection',active:true}]->
              (b:NativeReference {projectId:$p,deckId:$d})
        RETURN a.nativeId,b.nativeId,s.workId""", {"p":project,"d":deck},
        "ticker agtype, bot agtype, work agtype")
    return {(r["ticker"],r["bot"]):r["work"] for r in result}


def select_work(project, deck, work_id, enabled):
    if type(enabled) is not bool:
        raise ApplicationToolError("invalid_selection")
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT details FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND record_id=%s AND record_kind='subject_work'
            AND details->>'origin'=%s""", (project,deck,_id(work_id),ORIGIN))
        row = cur.fetchone()
        if not row:
            raise ApplicationToolError("quant_work_not_in_project")
        a, b = row["details"]["subjectRef"], row["details"]["botRef"]
        args = dict(p=project,d=deck,id=work_id,a=a["entityId"],aa=a["authority"],
                    b=b["entityId"],ba=b["authority"],enabled=enabled)
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (json.dumps([project,deck,args["a"],args["b"]]),))
        prepare_agentgraph(cur)
        changed = execute_fixed_agentgraph_query(cur, """
            MATCH (a:NativeReference {projectId:$p,deckId:$d,authority:$aa,nativeId:$a})
                  <-[:REFERENCES {role:'subject'}]-(r:Record {projectId:$p,deckId:$d,recordId:$id})
                  -[:REFERENCES {role:'subject'}]->(b:NativeReference {projectId:$p,deckId:$d,authority:$ba,nativeId:$b})
            MERGE (a)-[s:REFERENCES {role:'research_selection'}]->(b)
            SET s.active=$enabled,s.workId=$id RETURN s.active""", args, "selected agtype")
        if changed != [{"selected":enabled}]:
            raise ApplicationToolError("selection_not_confirmed")
    return {"projectId":project,"workId":work_id,"selected":enabled}


def backtest_view(project, deck, subject, *, cohort="", study="", family="", metric="realized", top="10", through=None):
    ref = {"authority": subject["authority"], "entityId": subject["id"]}
    if ref["authority"] not in ("thinkgraph","knowgraph") or not ref["entityId"]:
        raise ApplicationToolError("exact_project_subject_required")
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("""SELECT record_id::text AS id,card_id,card_revision_id::text AS revision,details
            FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND record_kind='subject_work'
            AND details->>'origin'=%s AND details->'subjectMembers' @> %s::jsonb
            AND (%s::timestamptz IS NULL OR event_at<=%s::timestamptz)
            ORDER BY event_at DESC,record_id""", (project,deck,ORIGIN,json.dumps([ref]),through,through))
        works = cur.fetchall()
        if not works:
            return {"total":0}
        selections = _selections(cur, project, deck)
    items, selected, codes, studies, cohorts = [], {}, {}, {}, {}
    by_bot = None
    for work in works:
        meta = work["details"]
        r = meta["result"]
        a, b = meta["subjectRef"], meta["botRef"]
        reverse = ref == b
        if by_bot is not None and by_bot != reverse:
            raise ApplicationToolError("ambiguous_quant_subject")
        by_bot = reverse
        chosen = selections.get((a["entityId"],b["entityId"]))
        key = r["ticker"] if reverse else r["bot"]
        files, tests = _source(r["bot"], r["rule"], r["engine"])
        if chosen == work["id"]:
            selected[key] = {"workId":chosen,"name":r["ticker"] if reverse else r["botName"],"subject":_member(a if reverse else b)}
        if reverse or chosen == work["id"]:
            for path in files + tests:
                codes.setdefault(path, set()).add(r["botName"])
        items.append({**r,"id":work["id"],"author":work["card_id"],"revision":work["revision"],
                      "other":_member(a if reverse else b),"selected":bool(chosen),"files":files,"tests":tests})
        cfg = r["configuration"]
        cohorts.setdefault(r["comparable"],dict(first=r["first"],last=r["last"],frame=r["timeframe"],
            engine=r["engine"],phase=r["phase"],capital=cfg.get("startingCapital"),fee=cfg.get("feeBps"),
            feed=r["feed"],sessions=r["sessions"],category=r["category"]))
    if not cohort:
        sizes = defaultdict(set)
        for item in items:
            sizes[item["comparable"]].add(item["ticker"] if by_bot else item["bot"])
        cohort = max(cohorts, key=lambda k: (len(sizes[k]), cohorts[k]["last"], k))
    population = [r for r in items if r["comparable"] == cohort]
    for r in population:
        studies.setdefault(r["study"], r["submitted"])
    families = sorted({r["family"] for r in population if r.get("family")})
    filtered = [r for r in population if (not study or study == r["study"]) and (not family or family == r["family"])]
    metrics = {key:label for key,label in METRICS.items() if any(r["metrics"].get(key) is not None for r in filtered)}
    if metric not in metrics and metrics:
        metric = next(iter(metrics))
    return dict(total=len(items),byBot=by_bot,cohort=cohort,cohorts=cohorts,studies=studies,
                families=families,metrics=metrics,metric=metric,selected=selected,category=CATEGORY,
                codes=[dict(path=path,bots=sorted(bots)) for path,bots in sorted(codes.items())],
                **ranked(filtered,by_bot=by_bot,metric=metric,top=top))
