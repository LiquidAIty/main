# Entity: TaskGraphs
# Relationship: Discovers admitted Magnetic missions and reads their original assignments, dependencies and attributed outcomes from Hermes.
# Entity: AgentGraph
# Relationship: Indexes attributed Work references in AGE and projects the existing evidence links without copying reports or creating knowledge.
"""A Magnetic deliverable is a view over native receipts and Project records."""

from contextlib import closing
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import sqlite3

from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from . import native_task_result as native
from .agentgraph_query import execute_fixed_agentgraph_query as query, prepare_agentgraph
from .postgres import connect_postgres


def _work_id(project, deck, task, attempt):
    key = "\0".join((project, deck, native._BOARD, task, str(attempt)))
    return "hermes-task:" + sha256(key.encode()).hexdigest()


def _open():
    db = sqlite3.connect(native._DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    return db


def _snapshot(db, project, deck, root):
    """Creator lineage establishes membership. A dependency alone never does."""
    mission = db.execute("""SELECT * FROM tasks WHERE id=? AND assignee='card_magentic'
        AND workflow_template_id='liquidaity-magnetic-v1' AND session_id<>''""", (root,)).fetchone()
    if not mission:
        return None
    allowed = json.loads(mission["allowed_assignees"] or "[]")
    if not isinstance(allowed, list) or not all(isinstance(name, str) for name in allowed):
        raise ApplicationToolError("Invalid Magnetic assignment scope.")
    rows = db.execute("""
        WITH RECURSIVE family(id) AS (
            SELECT ? UNION
            SELECT child.id FROM family f JOIN tasks parent ON parent.id=f.id
              JOIN task_events c ON c.kind='created' AND json_extract(c.payload,'$.creator_task_id')=f.id
              JOIN tasks child ON child.id=c.task_id
             WHERE child.session_id=parent.session_id AND child.tenant IS parent.tenant
               AND child.project_id IS parent.project_id AND child.assignee IN (SELECT value FROM json_each(?))
               AND child.assignee NOT IN ('team','card_magentic')
               AND (f.id=? OR child.assignee=parent.assignee)
               AND (SELECT count(*) FROM task_events WHERE task_id=child.id AND kind='created')=1
        )
        SELECT t.id,t.title,t.assignee,t.status,t.current_run_id,
               json_extract(c.payload,'$.creator_task_id') creator,
               r.id attempt,r.profile,r.started_at,r.ended_at,r.outcome,r.summary,t.result,
               (SELECT payload FROM task_events WHERE task_id=t.id AND run_id=r.id AND kind='owner_admitted'
                  LIMIT 1) receipt,
               (SELECT id FROM task_comments WHERE task_id=t.id AND author=t.assignee
                  AND created_at BETWEEN r.started_at AND r.ended_at AND length(trim(body))>0
                  ORDER BY id DESC LIMIT 1) comment_id
          FROM family JOIN tasks t ON t.id=family.id
          JOIN task_events c ON c.task_id=t.id AND c.kind='created'
          LEFT JOIN task_runs r ON r.id=(SELECT max(id) FROM task_runs WHERE task_id=t.id)
         ORDER BY t.created_at,t.id""", (root, json.dumps(allowed), root)).fetchall()
    tasks = {}
    for row in rows:
        task = row["id"]
        item = dict(taskId=task, title=row["title"], assignee=row["assignee"], status=row["status"],
                    creatorTaskId=row["creator"], attemptId=row["attempt"], attemptOutcome=row["outcome"])
        tasks[task] = item
        receipt = json.loads(row["receipt"] or "{}")
        request = "kanban:" + json.dumps([native._BOARD, task, row["attempt"]], separators=(",", ":"))
        if (not row["ended_at"] or row["current_run_id"] is not None or row["profile"] != row["assignee"]
                or receipt.get("request_id") != request or not receipt.get("session_id")):
            continue
        completed = row["outcome"] == "completed" and row["status"] in ("done", "archived")
        # An attributed partial handoff belongs to its worker even when a required
        # dependency prevents synthesis. Never promote it to a completed result.
        partial = row["outcome"] == row["status"] == "blocked" and row["comment_id"]
        if not completed and not partial:
            continue
        if not row["comment_id"] and not (row["result"] or row["summary"] or "").strip():
            continue
        item.update(workId=_work_id(project, deck, task, row["attempt"]), session=receipt["session_id"],
                    commentId=row["comment_id"], outcome=row["outcome"],
                    finishedAt=datetime.fromtimestamp(row["ended_at"], timezone.utc).isoformat())
    linked = [(a, b) for a, b in db.execute("""SELECT parent_id,child_id FROM task_links
        WHERE child_id IN (SELECT value FROM json_each(?))""", (json.dumps(list(tasks)),))
        if a in tasks and b in tasks]
    return tasks, linked, mission["session_id"]


def _scope(project, deck, root, session):
    return dict(project=project, deck=deck, root=root, chat=session)


_ADMISSION = """
    MATCH (m:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
        cardId:'card_magentic',hermesRootId:$root,sessionId:$chat})
    WHERE m.admissionCallId IS NOT NULL
"""


def index_outcome(cursor, params, profile, task_id):
    """The callback supplies only a lookup key. Re-read the committed attempt and author."""
    project, deck = params["project"], params["deck"]
    with closing(_open()) as db:
        root = native._status_root(db, project, deck, task_id)
        snapshot = _snapshot(db, project, deck, root)
        if not snapshot:
            return False
        tasks, _, session = snapshot
        item = tasks.get(task_id)
        if (not item or item.get("session") != params["session"] or item["assignee"] != profile
                or not item.get("workId")):
            return False
    values = {**params, **_scope(project, deck, root, session), "task": task_id, "work": item["workId"],
              "attempt": str(item["attemptId"]), "date": item["finishedAt"], "state": item["outcome"],
              "kind": "magnetic_report" if root == task_id else "magnetic_work"}
    records = query(cursor, _ADMISSION + """
        MATCH (c:Card {projectId:$project,deckId:$deck,cardId:$card})
        MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
              cardId:$card,sessionId:$session,turnId:$turn})
        WHERE t.startedAt IS NOT NULL
        MERGE (a:Artifact {projectId:$project,deckId:$deck,artifactId:$work})
        SET a.artifactKind=$kind,a.ownerCardId=$card,a.hermesRootId=$root,a.hermesTaskId=$task,
            a.hermesRunId=$attempt,a.hermesSessionId=$session,a.recordedAt=$date,a.status=$state
        MERGE (c)-[:AUTHORED]->(a)
        MERGE (t)-[:PRODUCED_ARTIFACT]->(a)
        MERGE (a)-[:REFERENCES {role:'mission'}]->(m)
        RETURN a.artifactId""", values, "id agtype")
    return bool(records)


def _references(project, deck, root, chat, sessions):
    scope = {**_scope(project, deck, root, chat), "sessions": sessions}
    with connect_postgres(autocommit=False) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        prepare_agentgraph(cur)
        admissions = query(cur, _ADMISSION + " RETURN m.hermesRootId,m.previousRootId LIMIT 2",
                           scope, "root agtype, previous agtype")
        if len(admissions) != 1:
            raise ApplicationToolError("Mission admission unavailable for this Project.")
        rows = query(cur, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
                  -[e]->(a {projectId:$project,deckId:$deck})
            WHERE t.sessionId IN $sessions AND type(e) IN ['USED','PRODUCED_ARTIFACT']
            RETURN DISTINCT t.sessionId,t.cardId,type(e),a.authority,a.nativeId,a.artifactId,
              a.recordId,a.version,a.artifactKind""", scope,
            "session agtype, card agtype, relation agtype, authority agtype, native agtype, artifact agtype,"
            " record agtype, version agtype, kind agtype")
        subjects = query(cur, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
              -[:PRODUCED_ARTIFACT]->(a:Artifact {projectId:$project,deckId:$deck})
              -[:REFERENCES {role:'subject'}]->(s:NativeReference {projectId:$project,deckId:$deck})
            WHERE t.sessionId IN $sessions AND a.ownerCardId=t.cardId
            RETURN DISTINCT a.artifactId,s.authority,s.nativeId""", scope,
            "artifact agtype, authority agtype, entity agtype")
        cur.execute("""SELECT record_id::text, card_id, source_execution->>'sessionId' AS session,
                         source_references, details->'subjectRef' AS subject
            FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND source_execution->>'sessionId'=ANY(%s)
              AND record_kind NOT IN ('capability_request','knowgraph_finding','knowgraph_validation')""",
            (project, deck, sessions))
        publications = cur.fetchall()
        cur.execute("""SELECT r.runtime_profile,c.card_id FROM ag_catalog.agent_cards c
            JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
            WHERE c.project_id=%s AND c.deck_id=%s AND r.runtime_kind='hermes'""", (project, deck))
        cards = {r["runtime_profile"]:r["card_id"] for r in cur.fetchall()}
    return admissions[0]["previous"], cards, rows, subjects, publications


def mission_graph(project, deck, root, selected, attempt):
    """Return typed identities only. Bodies remain with the original Work and report readers."""
    try:
        with closing(_open()) as db:
            snapshot = _snapshot(db, project, deck, root)
        if not snapshot:
            return None
        tasks, dependencies, chat = snapshot
        if selected not in tasks or str(tasks[selected]["attemptId"]) != str(attempt):
            raise ApplicationToolError("Mission attempt changed. Reopen the original task.")
        owners = {item["session"]:item for item in tasks.values() if item.get("session")}
        prior, cards, records, subjects, publications = _references(project, deck, root, chat, list(owners))
    except (sqlite3.Error, ValueError) as error:
        raise ApplicationToolError("Mission graph unavailable.") from error
    nodes, edges = {}, set()
    for tid, item in tasks.items():
        nodes[tid] = dict(id=tid, kind="mission" if tid == root else "task",
                          **{k:v for k,v in item.items() if k != "session"})
        if item["creatorTaskId"] in tasks:
            edges.add((item["creatorTaskId"], "assigned", tid))
        if item.get("workId"):
            work = item["workId"]
            nodes[work] = dict(id=work, kind="report" if tid == root else "work", taskId=tid,
                               author=item["assignee"], status=item["outcome"], commentId=item["commentId"])
            edges.add((tid, "produced", work))
    for source, target in dependencies:
        edges.add((target, "depends_on", source))
        if tasks[source].get("workId") and tasks[target].get("workId"):
            edges.add((tasks[source]["workId"], "input_to", tasks[target]["workId"]))
    for publication in publications:
        item = owners.get(publication["session"])
        if not item or cards.get(item["assignee"]) != publication["card_id"]:
            continue
        key = publication["record_id"]
        nodes[key] = dict(id=key, kind="publication", cardId=publication["card_id"],
                          sourceReferences=publication["source_references"])
        edges.add((item["workId"], "produced", key))
        ref = publication["subject"]
        if isinstance(ref, dict) and ref.get("entityId") and ref.get("authority") in ("thinkgraph", "knowgraph"):
            subjects.append(dict(artifact=key, entity=ref["entityId"], authority=ref["authority"]))
    if prior:
        nodes[prior] = dict(id=prior, kind="mission")
        edges.add((root, "follows_up", prior))
    for ref in records:
        item = owners.get(ref["session"])
        if not item or cards.get(item["assignee"]) != ref["card"]:
            continue
        if ref["kind"] == "worker_record" and ref["artifact"]:
            key = ref["artifact"]
            nodes[key] = dict(id=key, kind="worker_record", cardId=ref["card"],
                              recordId=ref["record"], version=ref["version"])
        elif ref["authority"] in ("thinkgraph","knowgraph","codegraph") and ref["native"]:
            key = ref["authority"] + ":" + ref["native"]
            nodes[key] = dict(id=key, kind=ref["authority"], nativeId=ref["native"])
        else:
            continue
        edges.add((item["workId"], "consulted" if ref["relation"] == "USED" else "produced", key))
    for ref in subjects:
        if ref["artifact"] in nodes and ref["entity"] and ref["authority"] in ("thinkgraph","knowgraph"):
            key = "entity:" + ref["authority"] + ":" + ref["entity"]
            nodes[key] = dict(id=key, kind="entity", authority=ref["authority"], nativeId=ref["entity"])
            edges.add((ref["artifact"], "about", key))
    return dict(rootTaskId=root, nodes=list(nodes.values()),
                edges=[dict(source=a, relation=b, target=c) for a,b,c in sorted(edges)])


def inspect_missions(project, deck, args, *, outcomes_only=False):
    """Both MCP readers use the authenticated deck. No mission ID comes from chat."""
    if ("missions" in args) == ("taskResult" in args) or args.get("runId") or args.get("cardId"):
        raise ApplicationToolError("Select missions or taskResult separately from Card and Run inspection.")
    if "missions" in args:
        return _discover(project, deck, args["missions"], outcomes_only)
    task = args["taskResult"]
    if not isinstance(task, dict) or type(task.get("statusOnly", False)) is not bool:
        raise ApplicationToolError("Invalid Hermes task selection.")
    if task.get("statusOnly"):
        if "commentId" in task or "offset" in task:
            raise ApplicationToolError("Status reads cannot select commentId or offset.")
        return native.read_task_status(project, deck, task_id=task.get("taskId"))
    result = read_deliverable(project, deck, task_id=task.get("taskId"),
                              comment_id=task.get("commentId"), offset=task.get("offset", 0))
    if outcomes_only:
        if result.get("status") not in ("completed", "blocked") or result.get("assignee") == "team":
            raise ApplicationToolError("Only retained Magnetic outcomes are available.")
        result.pop("assignment", None)
    return result


def _discover(project, deck, filters, outcomes_only):
    from .agentgraph_inspection import read_card_mission_roots
    from .saved_cards import load_deck

    fields = {"query", "agent", "status", "date", "rootTaskId", "limit", "offset"}
    if not isinstance(filters, dict) or set(filters) - fields:
        raise ApplicationToolError("Invalid mission filters.")
    limit, offset = filters.get("limit", 5), filters.get("offset", 0)
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= 20 or offset < 0:
        raise ApplicationToolError("Invalid mission page.")
    try:
        day = date.fromisoformat(filters["date"]) if "date" in filters else None
        query, agent, state = (filters.get(k, "").strip().casefold() for k in ("query","agent","status"))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ApplicationToolError("Use text filters and a UTC date in YYYY-MM-DD form.") from exc
    names = {}
    if agent:
        for card in load_deck(project, deck)["deck"]["nodes"]:
            profile = card.get("runtime", {}).get("profile")
            if profile:
                names[profile] = {profile.casefold(), card["id"].casefold(), card["title"].casefold()}
    ids = read_card_mission_roots(project, deck, "card_magentic", history=True)
    matches, skipped = [], 0
    with closing(_open()) as db:
        roots = db.execute("""SELECT id,title,body,created_at FROM tasks
            WHERE id IN (SELECT value FROM json_each(?)) AND assignee='card_magentic'
              AND workflow_template_id='liquidaity-magnetic-v1' AND session_id<>''
            ORDER BY created_at DESC,id DESC""", (json.dumps(ids),)).fetchall()
        for row in roots:
            root = row["id"]
            if filters.get("rootTaskId",root) != root:
                continue
            created = datetime.fromtimestamp(row["created_at"], timezone.utc)
            if day and created.date() != day:
                continue
            if query and query not in (row["title"] or "").casefold() and query not in (row["body"] or "").casefold():
                continue
            snapshot = _snapshot(db, project, deck, root)
            if not snapshot:
                continue
            tasks, links, _ = snapshot
            if root not in tasks or tasks[root]["creatorTaskId"]:
                continue
            items = []
            for task_id, item in tasks.items():
                entry = {k:v for k,v in item.items() if k != "session"}
                entry["attempts"] = native._attempts(db, task_id, item["assignee"])
                entry["dependsOn"] = [parent for parent,child in links if child == task_id]
                if item["status"] == "running":
                    entry["status"] = native.read_task_status(project,deck,task_id=task_id)["status"]
                items.append(entry)
            if agent and not any(agent in names.get(t["assignee"], {str(t["assignee"]).casefold()}) for t in items):
                continue
            current = tasks[root]
            status = current["status"]
            if status == "running":
                status = next(t["status"] for t in items if t["taskId"] == root)
            elif status == "todo" and any(b == root and tasks[a]["status"] not in ("done","archived") for a,b in links):
                status = "waiting"
            elif status == "done":
                status = "completed" if current.get("outcome") == "completed" else "unverified"
            active = any(t["status"] == "running" for t in items)
            partial = any(t.get("outcome") == "blocked" and t.get("commentId") for t in items)
            if state and state not in {status,current["status"]} and not (
                    (state == "active" and active) or (state == "partial" and partial)
                    or (state == "failed" and any(a["outcome"] in ("failed","crashed","timed_out","error")
                                                  for t in items for a in t["attempts"]))):
                continue
            if skipped < offset:
                skipped += 1
                continue
            if len(matches) == limit:
                break
            result = dict(rootTaskId=root, title=row["title"], createdAt=created.isoformat(), status=status,
                          nativeStatus=current["status"], active=active, partial=partial,
                          reportCommentId=current.get("commentId"), tasks=items)
            if not outcomes_only:
                result["objective"] = (row["body"] or "")[:600]
            matches.append(result)
        else:
            return dict(projectId=project, deckId=deck, missions=matches, nextOffset=None)
    return dict(projectId=project, deckId=deck, missions=matches, nextOffset=offset+limit)


def read_deliverable(project, deck, *, task_id, comment_id=None, offset=0):
    result = native.read_inspector_task(project, deck, task_id=task_id, comment_id=comment_id, offset=offset)
    if offset or result.get("assignee") == "team":
        return result
    graph = mission_graph(project, deck, result["rootTaskId"], task_id, result["attemptId"])
    if graph is not None:
        result["graph"] = graph
    return result


def indexed_work(cursor, project, deck, *, card="", work="", page=0):
    prepare_agentgraph(cursor)
    return query(cursor, """
        MATCH (c:Card {projectId:$project,deckId:$deck})-[:AUTHORED]->
            (a:Artifact {projectId:$project,deckId:$deck,artifactKind:'magnetic_work',status:'completed'})
            -[:REFERENCES {role:'mission'}]->(m:NativeReference {projectId:$project,deckId:$deck,
            authority:'hermes', cardId:'card_magentic'})
        WHERE a.ownerCardId=c.cardId AND a.hermesRootId=m.hermesRootId AND m.admissionCallId IS NOT NULL
          AND ($card='' OR c.cardId=$card) AND ($work='' OR a.artifactId=$work)
        RETURN DISTINCT a.artifactId,c.cardId,a.hermesTaskId,a.hermesRootId,a.hermesRunId,a.recordedAt
        ORDER BY a.recordedAt DESC,a.artifactId""" + f" SKIP {int(page) * 100} LIMIT 101",
        {"project":project, "deck":deck, "card":card, "work":work},
        "id agtype, card agtype, task agtype, root agtype, attempt agtype, recorded agtype")


def open_indexed_work(project, deck, identifier, *, owner_card=None):
    with connect_postgres(autocommit=False) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        rows = indexed_work(cur, project, deck, work=identifier)
    if not rows:
        return None
    ref = rows[0]
    if len(rows) != 1 or (owner_card is not None and owner_card != ref["card"]):
        raise ApplicationToolError("agentgraph_owned_work_not_found")
    task = native.read_inspector_task(project, deck, task_id=ref["task"], full=True)
    if (task["status"] != "completed" or task["rootTaskId"] != ref["root"]
            or task["attemptId"] != ref["attempt"] or not task["result"].strip()
            or _work_id(project, deck, ref["task"], ref["attempt"]) != identifier):
        raise ApplicationToolError("agentgraph_work_original_unavailable")
    return dict(runId=identifier, cardId=ref["card"], taskId=ref["task"], rootTaskId=ref["root"],
                assignment=task["assignment"], title=task["title"], content=task["result"],
                resultKind="report" if task["commentId"] else "result", finishedAt=task["finishedAt"])


def attach_reports(cursor, project, deck, works):
    """Link only a publication's exact author/session to one reported mission."""
    by_session = {}
    for work in works:
        source = work.get("source_execution")
        if isinstance(source, dict) and source.get("sessionId"):
            by_session.setdefault((work["card_id"],source["sessionId"]), []).append(work)
    if not by_session:
        return
    prepare_agentgraph(cursor)
    records = query(cursor, """
        MATCH (a:Artifact {projectId:$project,deckId:$deck,artifactKind:'magnetic_work',status:'completed'})
          -[:REFERENCES {role:'mission'}]->(m:NativeReference {projectId:$project,deckId:$deck,
            authority:'hermes',cardId:'card_magentic'})<-[:REFERENCES {role:'mission'}]-
          (report:Artifact {projectId:$project,deckId:$deck,artifactKind:'magnetic_report'})
        WHERE a.hermesSessionId IN $sessions AND m.admissionCallId IS NOT NULL
        RETURN DISTINCT a.ownerCardId,a.hermesSessionId,a.hermesTaskId,m.hermesRootId""",
        {"project":project,"deck":deck,"sessions":list({s for _,s in by_session})},
        "card agtype, session agtype, task agtype, root agtype")
    matches = {}
    for row in records:
        matches.setdefault((row["card"],row["session"]), []).append(row)
    for key, items in by_session.items():
        if len(matches.get(key, ())) == 1:
            row = matches[key][0]
            for item in items:
                item["team_report"] = {"root_id":row["root"], "task_id":row["task"]}
