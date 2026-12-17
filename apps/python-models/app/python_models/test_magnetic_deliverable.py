"""Isolated native assignment, graph and readback fixtures. No model calls."""
# Entity: TaskGraphs
# Relationship: Exercises scoped discovery, terminal receipts, partial report readback and exact follow-up context.
# Entity: AgentGraph
# Relationship: Checks provenance, duplicate delivery keys and separate evidence-use and contribution links.

import asyncio
from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace

import pytest

from app.application_tool_error import ApplicationToolError
from app.saved_canvas_tools import canvas_inspect
from . import agentgraph_inspection, magnetic_deliverable as delivery, native_task_result as native
from .test_hermes_plugin_entity_context import _load_plugin


ROOT = "t_10000000"
CHILD = "t_20000000"
PROJECT = "11111111-2222-4333-8444-555555555555"
DECK = "deck_builder"


def create_board(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
          CREATE TABLE tasks(id TEXT PRIMARY KEY, assignee, status, current_run_id, title, body, result,
            session_id, tenant, project_id, workflow_template_id, allowed_assignees, created_at);
          CREATE TABLE task_runs(id INTEGER PRIMARY KEY, task_id, profile, outcome, summary, started_at, ended_at);
          CREATE TABLE task_events(task_id, kind, payload, run_id);
          CREATE TABLE task_comments(id INTEGER PRIMARY KEY, task_id, author, created_at, body);
          CREATE TABLE task_links(parent_id,child_id);
          INSERT INTO tasks VALUES
            ('t_10000000','card_magentic','blocked',NULL,'Inventory','Original mission',NULL,
             'chat',NULL,NULL,'liquidaity-magnetic-v1','["card_magentic","research"]',1),
            ('t_20000000','research','done',NULL,'Read','Original task',NULL,
             'chat',NULL,NULL,NULL,'["research"]',2),
            ('t_30000000','research','done',NULL,'Foreign','PRIVATE',NULL,
             'elsewhere',NULL,NULL,NULL,NULL,2),
            ('t_40000000','unwired','done',NULL,'Unwired','PRIVATE',NULL,
             'chat',NULL,NULL,NULL,NULL,2);
          INSERT INTO task_events VALUES ('t_10000000','created','{}',NULL),
            ('t_20000000','created','{"creator_task_id":"t_10000000"}',NULL),
            ('t_30000000','created','{"creator_task_id":"t_10000000"}',NULL),
            ('t_40000000','created','{"creator_task_id":"t_10000000"}',NULL);
          INSERT INTO task_runs VALUES
            (7,'t_20000000','research','completed','Result with limits',100,110),
            (8,'t_10000000','card_magentic','blocked','Missing evidence',110,120);
          INSERT INTO task_links VALUES ('t_20000000','t_10000000'),('t_30000000','t_10000000');
          INSERT INTO task_comments VALUES (2,'t_10000000','another',118,'PRIVATE');
        """)
        db.execute("INSERT INTO task_comments VALUES (1,?,'card_magentic',115,?)", (ROOT, "Partial report. "*400))
        for task, attempt, session in ((ROOT,8,"synthesis"),(CHILD,7,"worker")):
            request = "kanban:" + json.dumps(["default",task,attempt], separators=(",",":"))
            db.execute("INSERT INTO task_events VALUES (?,'owner_admitted',?,?)",
                (task,json.dumps({"request_id":request,"session_id":session}),attempt))
        db.commit()


@pytest.fixture
def board(tmp_path, monkeypatch):
    path = tmp_path / "kanban.db"
    create_board(path)
    monkeypatch.setattr(native, "_DB", path)
    monkeypatch.setattr(agentgraph_inspection, "read_card_mission_roots",
        lambda p,d,c,root_id="",history=False: [ROOT] if (p,d,c)==(PROJECT,DECK,"card_magentic")
        and (root_id==ROOT or history) else [])
    monkeypatch.setattr(delivery, "_references", lambda *args: (
        "t_00000001", {"research":"author","card_magentic":"card_magentic"}, [
            dict(session="worker",card="author",relation="USED",authority="thinkgraph",native="memory",kind=None),
            dict(session="worker",card="author",relation="PRODUCED_ARTIFACT",authority="codegraph",native="file",kind=None),
            dict(session="worker",card="author",relation="PRODUCED_ARTIFACT",artifact="v1",record="abc",
                 version=1,kind="worker_record"),
            dict(session="worker",card="other",relation="USED",authority="knowgraph",native="PRIVATE",kind=None)],
        [dict(artifact="v1",authority="thinkgraph",entity="subject")],
        [dict(session="worker",card_id="author",record_id="published",source_references=["source"],
              subject={"entityId":"other-subject","authority":"knowgraph"})]))
    return path


def inspect(task, project=PROJECT, **options):
    return asyncio.run(canvas_inspect(dict(projectId=project, deckId=DECK, taskResult=dict(taskId=task, **options))))


def test_discover_without_root_then_read_existing_works(board,monkeypatch):
    from . import saved_cards
    monkeypatch.setattr(saved_cards,"load_deck",lambda *_:{"deck":{"nodes":[
        {"id":"author","title":"Analyst","runtime":{"profile":"research"}}]}})
    before = board.read_bytes()
    def discover(project=PROJECT, **filters):
        return asyncio.run(canvas_inspect(dict(projectId=project,deckId=DECK,missions=filters)))
    result, = discover(query="original MISSION",agent="analyst",status="partial",date="1970-01-01")["missions"]
    assert result["rootTaskId"]==ROOT and result["reportCommentId"]==1
    assert result["status"]=="blocked" and not result["active"]
    assert next(t for t in result["tasks"] if t["taskId"]==ROOT)["attempts"][0]["reason"]=="Missing evidence"
    assert {t["taskId"] for t in result["tasks"]}=={ROOT,CHILD}
    assert next(t for t in result["tasks"] if t["taskId"]==ROOT)["dependsOn"]==[CHILD]
    assert not discover(project="foreign")["missions"]
    assert not discover(query="unrelated")["missions"]
    assert not discover(agent="other")["missions"]
    assert not discover(status="active")["missions"]
    assert not discover(date="2026-12-16")["missions"]
    learner=agentgraph_inspection.inspect_agentgraph(dict(projectId=PROJECT,deckId=DECK,missions={}))
    assert "objective" not in learner["missions"][0]
    original=agentgraph_inspection.inspect_agentgraph(dict(projectId=PROJECT,deckId=DECK,taskResult={"taskId":CHILD}))
    assert "assignment" not in original and original["result"]=="Result with limits"
    assert before==board.read_bytes()


def test_worker_handoff_uses_only_matching_session_and_pages_full_output(board):
    with closing(sqlite3.connect(board)) as db:
        db.execute("ALTER TABLE task_runs ADD COLUMN metadata")
        for session in ("different", "worker"):
            data = dict(worker_session_id=session, inventory=["detail"*800], artifacts=["private/path"])
            db.execute("UPDATE task_runs SET metadata=? WHERE id=7", (json.dumps(data),))
            db.commit()
            first = inspect(CHILD)
            if session != "worker":
                assert first["resultKind"] == "summary" and first["nextOffset"] is None
                continue
            assert first["resultKind"] == "result" and first["nextOffset"] == 3500
            rest = inspect(CHILD, offset=first["nextOffset"])
            summary, content = (first["result"] + rest["result"]).split("\n\n", 1)
            assert summary == "Result with limits"
            assert json.loads(content) == {"inventory":data["inventory"]}
            assert rest["nextOffset"] is None


def test_graph_links_exact_attempts_without_reexecution(board):
    before = board.read_bytes()
    report = inspect(ROOT)
    assert report["assignment"] == "Original mission" and report["status"] == "blocked"
    assert report["commentId"] == 1 and report["nextOffset"] == 3500
    rest = inspect(ROOT, commentId=1, offset=3500)
    assert report["result"] + rest["result"] == "Partial report. "*400
    assert rest["nextOffset"] is None and "graph" not in rest
    assert inspect(ROOT) == report
    assert "PRIVATE" not in json.dumps(report)
    child = inspect(CHILD)
    assert child["result"] == "Result with limits" and child["assignment"] == "Original task"
    assert child["graph"] == report["graph"]
    edges = {(e["source"],e["relation"],e["target"]) for e in report["graph"]["edges"]}
    work = delivery._work_id(PROJECT,DECK,CHILD,7)
    assert {(ROOT,"assigned",CHILD), (CHILD,"produced",work), (ROOT,"follows_up","t_00000001"),
            (work,"input_to",delivery._work_id(PROJECT,DECK,ROOT,8)),
            (work,"consulted","thinkgraph:memory"), (work,"produced","codegraph:file"),
            ("v1","about","entity:thinkgraph:subject"), ("published","about","entity:knowgraph:other-subject")} <= edges
    assert board.read_bytes() == before
    for options in ({"commentId":2},{"project":"other"}):
        with pytest.raises(ApplicationToolError):
            inspect(ROOT,**options)


def test_waiting_root_exposes_partial_work_without_fabricating_synthesis(board):
    with closing(sqlite3.connect(board)) as db:
        db.execute("UPDATE tasks SET status='todo' WHERE id=?", (ROOT,))
        db.execute("UPDATE tasks SET status='blocked' WHERE id=?", (CHILD,))
        db.execute("UPDATE task_runs SET outcome='blocked' WHERE id=7")
        db.execute("INSERT INTO task_comments VALUES (4,?,'research',109,'Partial observations')",(CHILD,))
        db.commit()
    report = inspect(ROOT)
    assert report['status'] == 'waiting' and not report['result'] and report['commentId'] is None
    assert not any(n['kind']=='report' for n in report['graph']['nodes'])
    work, = [n for n in report['graph']['nodes'] if n['kind']=='work']
    assert (work['taskId'],work['status'],work['commentId']) == (CHILD,'blocked',4)
    assert inspect(CHILD,commentId=4)['result']=='Partial observations'
    with pytest.raises(ApplicationToolError):
        inspect(ROOT,commentId=1)


def test_no_stale_or_foreign_work_projection(board,monkeypatch):
    params = dict(project=PROJECT,deck=DECK,session="worker",turn="turn",card="author")
    indexed = []
    def index(cur, query, values, columns):
        indexed.append(values["work"])
        assert "MERGE (a:Artifact" in query and "result" not in values
        return [{"id":values["work"]}]
    monkeypatch.setattr(delivery,"query",index)
    assert not delivery.index_outcome(None,dict(params,session="other"),"research",CHILD)
    assert not delivery.index_outcome(None,params,"other",CHILD)
    for _ in range(2):
        assert delivery.index_outcome(None,params,"research",CHILD)
    assert len(set(indexed)) == 1
    with closing(sqlite3.connect(board)) as db:
        db.execute("UPDATE task_events SET payload='{}' WHERE run_id=7")
        db.commit()
    assert not delivery.index_outcome(None,params,"research",CHILD)
    assert all(n.get("taskId") != CHILD or "workId" not in n for n in inspect(ROOT)["graph"]["nodes"])


def test_hook_forwards_identity_only_after_success(monkeypatch):
    plugin = _load_plugin()
    hooks, seen = {}, []
    ctx = SimpleNamespace(profile_name="research", get_config=lambda key,default: default,
                          register_hook=lambda key,handler: hooks.update({key:handler}))
    monkeypatch.setattr(plugin,"_observer_headers",lambda: {})
    monkeypatch.setattr(plugin,"_post_json",lambda origin,path,body,**kw: seen.append(body) or {})
    plugin._register_agentgraph(ctx)
    for name,status in (("kanban_complete","ok"),("kanban_complete","error"),("unrelated","ok")):
        hooks["post_tool_call"](tool_name=name,status=status,args={"task_id":CHILD,"body":"PRIVATE"},
            result='{"ok":true}',session_id="worker",turn_id="turn",tool_call_id="call")
    assert len(seen) == 1 and seen[0]["taskId"] == CHILD and "PRIVATE" not in json.dumps(seen)
