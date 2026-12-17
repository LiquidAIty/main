# Entity: AgentGraph
# Relationship: Reads scoped task status, attempt history and results from the configured Hermes board using Project admissions and native receipts.
# Entity: TaskGraphs
# Relationship: Reopens scoped reports and the attributed worker's structured Hermes completion on the original attempt.

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from app.application_tool_error import ApplicationToolError


_BOARD = "default"
_HOME = Path(os.getenv("HERMES_KANBAN_HOME") or os.getenv("HERMES_HOME")
             or Path(__file__).resolve().parents[4] / "HermesLatest" / ".hermes")
_DB = Path(os.getenv("HERMES_KANBAN_DB") or _HOME / "kanban.db").expanduser()


def _attempts(db, task_id, assignee):
    """Only for a verified family member. Exclude worker credentials and session metadata."""
    attempts = []
    for row in db.execute("SELECT * FROM task_runs WHERE task_id=? AND profile=? ORDER BY id",
                          (task_id, assignee)):
        run = dict(row)
        reason = run.get("error") or (run.get("summary") if run["outcome"] in
                  ("blocked", "failed", "crashed", "timed_out", "reclaimed", "error") else None)
        attempts.append(dict(attemptId=str(run["id"]), status=run.get("status"), outcome=run["outcome"],
                             startedAt=run.get("started_at"), endedAt=run.get("ended_at"),
                             reason=reason[:600] if reason else None))
    return attempts


def _team_completion(db, project_id, deck_id, task_id):
    """Join a finished native worker to the same Project's observed execution session."""
    from psycopg.rows import dict_row
    from app.python_models.agentgraph_query import execute_fixed_agentgraph_query, prepare_agentgraph
    from app.python_models.postgres import connect_postgres

    # Workflow, attempt and session all come from Hermes, never from request fields.
    row = db.execute("""
        SELECT r.id, r.ended_at, t.current_step_key, e.payload,
               json_extract(c.payload,'$.from_decompose_of') AS parent
          FROM tasks t JOIN task_runs r ON r.task_id=t.id AND r.profile=t.assignee
          JOIN task_events e ON e.task_id=t.id AND e.run_id=r.id AND e.kind='owner_admitted'
          JOIN task_events c ON c.task_id=t.id AND c.kind='created'
         WHERE t.id=? AND t.workflow_template_id='auto-team-v1' AND t.assignee='team'
           AND t.status IN ('done','archived') AND r.outcome='completed'
           AND r.id=(SELECT max(id) FROM task_runs WHERE task_id=t.id)
    """, (task_id,)).fetchone()
    if not row or not row["ended_at"]:
        return None
    receipt = json.loads(row["payload"])
    session = receipt.get("session_id")
    request = "kanban:" + json.dumps([_BOARD, task_id, row["id"]], separators=(",", ":"))
    if not session or receipt.get("request_id") != request:
        return None
    if row["current_step_key"] == "synthesis" and not row["parent"]:
        root = task_id
    elif row["current_step_key"] == "worker" and row["parent"]:
        root = row["parent"]
        if not db.execute("""
            SELECT 1 FROM tasks root JOIN tasks worker ON worker.session_id=root.session_id
            JOIN task_events event ON event.task_id=root.id AND event.kind='decomposed'
            JOIN json_each(event.payload,'$.child_ids') AS child ON child.value=worker.id
            WHERE root.id=? AND worker.id=? AND root.workflow_template_id='auto-team-v1'
              AND root.assignee='team' AND root.current_step_key='synthesis'
        """, (root, task_id)).fetchone():
            return None
    else:
        return None
    with connect_postgres(autocommit=False) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        prepare_agentgraph(cur)
        refs = execute_fixed_agentgraph_query(cur, """
            MATCH (t:NativeReference {authority:'hermes',sessionId:$session})
            WHERE t.outcome='completed' AND t.startedAt IS NOT NULL AND t.finishedAt IS NOT NULL
            RETURN DISTINCT t.projectId, t.deckId, t.cardId LIMIT 2
        """, {"session": session}, "project agtype, deck agtype, card agtype")
    if refs != [{"project": project_id, "deck": deck_id, "card": "card_team"}]:
        return None
    return {"hermesRootId": root, "hermesRunId": str(row["id"]),
            "finishedAt": datetime.fromtimestamp(row["ended_at"], timezone.utc).isoformat()}


def _status_root(db, project_id, deck_id, task_id):
    """Require native creator ancestry and an actual Project admission, never just a dependency."""
    from app.python_models.agentgraph_inspection import read_card_mission_roots

    seen = set()
    current = task_id
    while current and current not in seen and len(seen) < 32:
        seen.add(current)
        rows = db.execute("""
            SELECT t.id,t.assignee,t.workflow_template_id,
                   coalesce(json_extract(e.payload,'$.creator_task_id'),
                            json_extract(e.payload,'$.from_decompose_of')) AS creator
            FROM tasks t JOIN tasks target ON target.id=? AND
                 (target.id=t.id OR (target.session_id=t.session_id AND target.tenant IS t.tenant
                  AND target.project_id IS t.project_id AND t.session_id<>''))
            JOIN task_events e ON e.task_id=t.id AND e.kind='created'
            WHERE t.id=? LIMIT 2
        """, (task_id, current)).fetchall()
        if len(rows) != 1:
            break
        row = rows[0]
        if row["creator"]:
            current = row["creator"]
            if not isinstance(current, str) or not re.fullmatch(r"t_[a-f0-9]{8}", current):
                break
            continue
        card = {("card_magentic", "liquidaity-magnetic-v1"): "card_magentic",
                ("team", "auto-team-v1"): "card_team"}.get((row["assignee"], row["workflow_template_id"]))
        if card and current in read_card_mission_roots(project_id, deck_id, card, root_id=current):
            return current
        if card == "card_team":
            # Some historical Team missions only have an exact owner-session receipt.
            confirmed = _team_completion(db, project_id, deck_id, task_id)
            if confirmed and confirmed["hermesRootId"] == current:
                return current
        break
    raise ApplicationToolError("Task not found in this Project.")


def read_task_status(project_id, deck_id, *, task_id):
    """Return status metadata only. Hermes owns the board, current attempt and dependency gates."""
    if not isinstance(task_id, str) or not re.fullmatch(r"t_[a-f0-9]{8}", task_id):
        raise ApplicationToolError("Invalid Hermes task ID.")
    try:
        with closing(sqlite3.connect(_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            root = _status_root(db, project_id, deck_id, task_id)
            row = db.execute("""
                SELECT t.status,t.assignee,t.current_run_id,t.claim_expires>unixepoch() AS leased,
                       r.id,r.status AS attempt_status,r.profile,r.outcome,r.ended_at,
                       EXISTS (SELECT 1 FROM task_links l JOIN tasks p ON p.id=l.parent_id
                               WHERE l.child_id=t.id AND p.status NOT IN ('done','archived')) AS waiting
                FROM tasks t LEFT JOIN task_runs r
                  ON r.id=(SELECT max(id) FROM task_runs WHERE task_id=t.id) AND r.task_id=t.id
                WHERE t.id=?
            """, (task_id,)).fetchone()
            # Never reveal a linked task merely because it gates a known mission.
            attempts = _attempts(db, task_id, row["assignee"])
            dependencies = db.execute("""
                SELECT DISTINCT p.id,p.assignee,p.status FROM tasks t
                JOIN task_links l ON t.id=l.child_id JOIN tasks p ON p.id=l.parent_id
                JOIN task_events e ON e.task_id=p.id AND e.kind='created'
                WHERE t.id=? AND p.status NOT IN ('done','archived')
                  AND p.session_id=t.session_id AND t.session_id<>''
                  AND p.tenant IS t.tenant AND p.project_id IS t.project_id
                  AND json_extract(e.payload,'$.creator_task_id')=t.id
                ORDER BY p.id LIMIT 33
            """, (task_id,)).fetchall()
    except (ValueError, sqlite3.Error) as error:
        raise ApplicationToolError("Hermes task status unavailable.") from error

    status = row["status"]
    same_agent = row["profile"] == row["assignee"]
    if status == "todo" and row["waiting"]:
        status = "waiting"
    elif status == "running" and not (
        same_agent and row["current_run_id"] == row["id"] and row["attempt_status"] == "running"
        and row["ended_at"] is None and not row["outcome"] and row["leased"]
    ):
        status = "unverified"
    elif status == "done":
        status = "completed" if same_agent and row["outcome"] == "completed" and row["ended_at"] else "unverified"
    return dict(taskId=task_id, rootTaskId=root, projectId=project_id, deckId=deck_id,
                status=status, nativeStatus=row["status"], assignee=row["assignee"],
                attemptId=str(row["id"]) if same_agent and row["id"] is not None else None,
                attemptOutcome=row["outcome"] if same_agent else None, attempts=attempts,
                waitingOn=[dict(taskId=p["id"], assignee=p["assignee"], nativeStatus=p["status"])
                           for p in dependencies[:32]], truncated=len(dependencies) > 32)


def read_inspector_task(project_id, deck_id, *, task_id, comment_id=None, offset=0, full=False):
    """Expose an admitted Magnetic attempt's input and retained output under the Canvas read grant."""
    if not isinstance(task_id, str) or not re.fullmatch(r"t_[a-f0-9]{8}", task_id):
        raise ApplicationToolError("Invalid Hermes task ID.")
    if type(offset) is not int or offset < 0 or (comment_id is not None and
            (type(comment_id) is not int or comment_id < 1)):
        raise ApplicationToolError("Invalid Hermes report selection.")
    try:
        with closing(sqlite3.connect(_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            row = db.execute("""
                SELECT t.title, t.body, t.result, t.status, t.assignee, e.payload, r.*
                FROM tasks t JOIN task_runs r ON r.task_id=t.id AND r.profile=t.assignee
                JOIN task_events e ON e.task_id=t.id AND e.run_id=r.id AND e.kind='owner_admitted'
                WHERE t.id=? AND t.current_run_id IS NULL AND r.ended_at IS NOT NULL
                  AND r.id=(SELECT max(id) FROM task_runs WHERE task_id=t.id)
                  AND ((t.status='blocked' AND r.outcome='blocked') OR
                       (t.status='todo' AND t.assignee='card_magentic' AND r.outcome='blocked') OR
                       (t.status IN ('done','archived') AND r.outcome='completed'))
                  AND t.assignee!='team'
            """, (task_id,)).fetchone()
            if row:
                root = _status_root(db, project_id, deck_id, task_id)
                magnetic = db.execute("""SELECT 1 FROM tasks WHERE id=? AND assignee='card_magentic'
                    AND workflow_template_id='liquidaity-magnetic-v1'""", (root,)).fetchone()
                receipt = json.loads(row["payload"])
                request = "kanban:" + json.dumps([_BOARD, task_id, row["id"]], separators=(",", ":"))
                if magnetic and receipt.get("request_id") == request and receipt.get("session_id"):
                    if row["status"] == "todo":
                        waiting = db.execute("""SELECT 1 FROM task_links l JOIN tasks p ON p.id=l.parent_id
                            JOIN tasks t ON t.id=l.child_id JOIN task_events e ON e.task_id=p.id AND e.kind='created'
                            WHERE t.id=? AND p.status NOT IN ('done','archived') AND p.session_id=t.session_id
                              AND p.tenant IS t.tenant AND p.project_id IS t.project_id
                              AND json_extract(e.payload,'$.creator_task_id')=t.id LIMIT 1""", (root,)).fetchone()
                        if task_id != root or not waiting or comment_id is not None or offset:
                            raise ApplicationToolError("No synthesis is available on this waiting attempt.")
                        return dict(projectId=project_id, deckId=deck_id, taskId=root, rootTaskId=root,
                                    status="waiting", nativeStatus="todo", attemptId=str(row["id"]),
                                    author=row["assignee"], assignee=row["assignee"], title=row["title"],
                                    assignment=row["body"], summary=row["summary"], result="", resultKind="pending",
                                    commentId=None, offset=0, nextOffset=None, finishedAt=None)
                    comment = db.execute("""SELECT id,body FROM task_comments WHERE task_id=? AND author=?
                        AND created_at BETWEEN ? AND ? AND (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1""",
                        (task_id, row["assignee"], row["started_at"], row["ended_at"], comment_id, comment_id)).fetchone()
                    if comment_id is not None and not comment:
                        raise ApplicationToolError("Report not found on this attempt.")
                    text = comment["body"] if comment else (row["result"] if row["outcome"] == "completed" else None)
                    kind = "report" if comment else "result" if text else "summary"
                    text = text or row["summary"] or ""
                    # kanban_complete stores the worker's redacted structured handoff on
                    # the run, even when the separate result field is empty.
                    if root != task_id and row["outcome"] == "completed" and "metadata" in row.keys():
                        data = json.loads(row["metadata"] or "{}")
                        if isinstance(data, dict) and data.pop("worker_session_id", None) == receipt["session_id"]:
                            for key in ("artifacts", "report_comment_id", "handoff_comment_id"):
                                data.pop(key, None)
                            if data:
                                text = (text + "\n\n" if text else "") + json.dumps(data, ensure_ascii=False, indent=2)
                                if kind == "summary":
                                    kind = "result"
                    end = len(text) if full else min(len(text), offset + 3500)
                    return dict(projectId=project_id, deckId=deck_id, taskId=task_id, rootTaskId=root,
                                status=row["outcome"], nativeStatus=row["status"], attemptId=str(row["id"]),
                                author=row["assignee"], assignee=row["assignee"], title=row["title"],
                                assignment=row["body"], summary=row["summary"], result=text[offset:end],
                                resultKind=kind, commentId=comment["id"] if comment else None, offset=offset,
                                nextOffset=end if end < len(text) else None,
                                finishedAt=datetime.fromtimestamp(row["ended_at"], timezone.utc).isoformat())
    except (ValueError, sqlite3.Error) as error:
        raise ApplicationToolError("The recorded Hermes report is unavailable.") from error
    return read_completed_task(project_id, deck_id, task_id=task_id, comment_id=comment_id, offset=offset, full=full)


def read_completed_task(project_id, deck_id, *, task_id, comment_id=None, offset=0, full=False):
    from app.python_models.agentgraph_inspection import inspect_agentgraph
    from app.python_models.saved_card_contract import CardDomainError

    if not isinstance(task_id, str) or not re.fullmatch(r"t_[a-f0-9]{8}", task_id):
        raise ApplicationToolError("Invalid Hermes task ID.")
    if type(offset) is not int or offset < 0:
        raise ApplicationToolError("Invalid result offset.")
    run_id = "hermes-task:" + sha256("\0".join((project_id, deck_id, _BOARD, task_id)).encode()).hexdigest()
    try:
        observed = inspect_agentgraph({"projectId": project_id, "deckId": deck_id, "runId": run_id, "limit": 1})
    except CardDomainError as error:
        raise ApplicationToolError("Completed task not found in this Project.") from error
    match = next((run for run in observed["runs"] if run.get("state") == "completed"
                  and run.get("hermesTaskId") == task_id and run.get("runId") == run_id), None)
    try:
        with closing(sqlite3.connect(_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if not observed["runs"]:
                match = _team_completion(db, project_id, deck_id, task_id)
            if not match or not match.get("hermesRunId") or not match.get("hermesRootId"):
                raise ApplicationToolError("Completed task not found in this Project.")
            found = db.execute("""SELECT task.status, task.assignee, task.title, task.body, task.result, run.summary, run.metadata, run.profile,
                run.id = (SELECT newer.id FROM task_runs AS newer WHERE newer.task_id=task.id
                    ORDER BY newer.started_at DESC, newer.id DESC LIMIT 1) AS latest
                FROM tasks AS task JOIN task_runs AS run ON run.task_id=task.id
                WHERE task.id=? AND run.id=? AND run.outcome='completed'""",
                (task_id, int(match["hermesRunId"]))).fetchone()
            if not found or found["status"] not in {"done", "archived"} or found["profile"] != found["assignee"]:
                raise ApplicationToolError("The recorded Hermes completion is unavailable.")
            metadata = json.loads(found["metadata"] or "{}")
            explicit_comment = comment_id is not None
            text = (found["result"] if found["latest"] else None) or found["summary"] or ""
            result_kind = "result" if found["latest"] and found["result"] else "summary"
            author = found["profile"]
            if not explicit_comment and not (found["latest"] and found["result"]):
                reference = metadata.get("report_comment_id") or metadata.get("handoff_comment_id")
                comment_id = reference if type(reference) is int and reference > 0 else None
            if comment_id is not None:
                if type(comment_id) is not int or comment_id < 1:
                    raise ApplicationToolError("Invalid Hermes comment ID.")
                comment = db.execute("SELECT body, author FROM task_comments WHERE task_id=? AND id=?",
                                     (task_id, comment_id)).fetchone()
                if comment:
                    text, author = comment["body"], comment["author"]
                    result_kind = "report"
                elif explicit_comment:
                    raise ApplicationToolError("Comment not found on this completed task.")
                else:
                    comment_id = None
    except (ValueError, sqlite3.Error) as error:
        raise ApplicationToolError("The recorded Hermes completion is unavailable.") from error
    end = len(text) if full else min(len(text), offset + 3500)
    return dict(taskId=task_id, rootTaskId=match["hermesRootId"], attemptId=match["hermesRunId"],
                projectId=project_id, deckId=deck_id, status="completed", assignee=found["assignee"],
                finishedAt=match.get("finishedAt"), commentId=comment_id, author=author,
                title=found["title"], assignment=found["body"],
                summary=found["summary"], result=text[offset:end], offset=offset, resultKind=result_kind,
                nextOffset=end if end < len(text) else None)
