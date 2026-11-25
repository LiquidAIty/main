# Entity: AgentGraph
# Relationship: Authorizes exact completed Hermes result reads from the Project's existing execution observations.
# Entity: TaskGraphs
# Relationship: Reads one confirmed native task attempt and a bounded range of its retained result.

from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from app.application_tool_error import ApplicationToolError


_BOARD = "default"
_DB = Path(__file__).resolve().parents[4] / "HermesLatest" / ".hermes" / "kanban.db"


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
    if not match or not match.get("hermesRunId") or not match.get("hermesRootId"):
        raise ApplicationToolError("Completed task not found in this Project.")
    try:
        with sqlite3.connect(_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4) as db:
            db.row_factory = sqlite3.Row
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
