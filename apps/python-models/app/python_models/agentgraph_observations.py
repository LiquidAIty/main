# Entity: AgentGraph
# Relationship: Projects verified Hermes turns, mission lineage, Work references and separate evidence receipts into AgentGraph.
# Entity: Authentication
# Relationship: Verifies and holds the authenticated Project owner through the AgentGraph observation transaction.
# Entity: CodeGraph
# Relationship: Associates file receipts with paths inside the observed Project's own source checkout.
"""Passive, Project-scoped projection of Hermes execution metadata."""

from datetime import datetime, timezone
import re
from typing import Any

from psycopg.rows import dict_row

from app.python_models import agentgraph_query
from app.python_models.postgres import connect_postgres
from app.python_models.saved_card_contract import CardDomainError


_PROFILE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_REF = re.compile(r"[A-Za-z0-9_.:-]{1,180}")
# A Hermes connector batch appends the position of the individual tool call.
_CALL = re.compile(r"[A-Za-z0-9_.:-]{1,180}(?:#[0-9]{1,4})?")
_DECK = "deck_builder"
def _ref(value: Any, pattern: re.Pattern[str], name: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise CardDomainError(f"invalid_hermes_observation_{name}")
    return value


def observe_turn(payload: dict[str, Any], *, owner_id: str) -> dict[str, Any]:
    """Index an actual Hermes turn on the same native reference used for versioned outputs."""
    profile = _ref(payload.get("profile"), _PROFILE, "profile")
    session = _ref(payload.get("sessionId"), _REF, "session")
    turn = _ref(payload.get("turnId"), _REF, "turn")
    phase = payload.get("phase")
    files = payload.get("kind") == "files"
    knowledge = payload.get("kind") == "knowledge"
    admitted = payload.get("kind") == "turn" and phase == "admitted"
    task_output = payload.get("kind") == "turn" and phase == "task_output"
    if not files and not knowledge and not admitted and not task_output and phase not in ("started", "completed", "stopped"):
        raise CardDomainError("invalid_hermes_turn_phase")
    at = datetime.fromisoformat(payload["at"])
    if at.tzinfo is None:
        raise CardDomainError("invalid_hermes_turn_time")
    project = payload["projectId"]
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT c.card_id FROM ag_catalog.projects p
            JOIN ag_catalog.agent_cards c ON c.project_id=p.id JOIN ag_catalog.agent_card_revisions r
            ON r.revision_id=c.current_revision_id JOIN ag_catalog.deck_card_memberships m
            ON m.project_id=c.project_id AND m.deck_id=c.deck_id AND m.card_id=c.card_id
            WHERE p.id=%s AND p.owner_user_id=%s AND c.deck_id=%s
              AND r.runtime_profile=%s AND r.runtime_kind='hermes' FOR SHARE OF p""",
            (project, owner_id, _DECK, profile))
        cards = cur.fetchall()
        if len(cards) != 1:
            raise CardDomainError("hermes_observation_target_unavailable")
        card = cards[0]["card_id"]
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"worker-index:{project}:{_DECK}",))
        agentgraph_query.prepare_agentgraph(cur)
        params = {"project":project, "deck":_DECK, "card":card, "session":session, "turn":turn}
        if task_output:
            from .magnetic_deliverable import index_outcome
            from app.application_tool_error import ApplicationToolError
            task = _ref(payload.get("taskId"), re.compile(r"t_[a-f0-9]{8}"), "task")
            try:
                indexed = index_outcome(cur, params, profile, task)
            except ApplicationToolError as error:
                raise CardDomainError("hermes_work_not_verified") from error
            return {"ok": True, "turnId": turn, "state": phase, "indexed": indexed}
        if admitted:
            if (card, profile) not in {("card_magentic", "card_magentic"), ("card_team", "team")}:
                raise CardDomainError("hermes_observation_taskgraph_card_required")
            root = _ref(payload.get("rootTaskId"), re.compile(r"t_[a-z0-9]{8,64}"), "root")
            call = _ref(payload.get("callId"), _REF, "tool_call")
            agentgraph_query.execute_fixed_agentgraph_query(cur, """
                MERGE (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
                       cardId:$card,sessionId:$session,turnId:$turn})
                SET t.hermesRootId=coalesce(t.hermesRootId,$root), t.admissionCallId=coalesce(t.admissionCallId,$call),
                    t.acceptedAt=coalesce(t.acceptedAt,$at)
                RETURN t.hermesRootId""", {**params, "root":root, "call":call,
                    "at":at.astimezone(timezone.utc).isoformat(timespec="microseconds")}, "id agtype")
            prior = payload.get("previousRootTaskId")
            if card == "card_magentic" and prior and prior != root:
                # A model-supplied ID is never authority. Only an earlier admission in
                # this same Project and deck can be linked, never a foreign task.
                agentgraph_query.execute_fixed_agentgraph_query(cur, """
                    MATCH (m:NativeReference {projectId:$project,deckId:$deck,cardId:$card,
                        authority:'hermes',hermesRootId:$root,sessionId:$session,turnId:$turn}),
                          (p:NativeReference {projectId:$project,deckId:$deck,cardId:$card,
                        authority:'hermes',hermesRootId:$prior})
                    WHERE p.admissionCallId IS NOT NULL AND p.acceptedAt<m.acceptedAt
                      AND (m.previousRootId IS NULL OR m.previousRootId=$prior)
                    SET m.previousRootId=$prior
                    MERGE (m)-[:REFERENCES {role:'follow_up'}]->(p)
                    RETURN m.hermesRootId""", {**params,"root":root,"prior":prior}, "id agtype")
            return {"ok":True, "turnId":turn, "state":phase}
        if knowledge:
            role = payload.get("role")
            call = _ref(payload.get("callId"), _CALL, "tool_call")
            if role == "read":
                authority = payload.get("authority")
                records = payload.get("ids")
                if (card == "card_magentic" or authority not in ("thinkgraph", "knowgraph")
                        or not isinstance(records, list) or len(records) != 1):
                    raise CardDomainError("invalid_knowledge_read")
                record = _ref(records[0], _REF, "knowledge_record")
                rows = agentgraph_query.execute_fixed_agentgraph_query(cur, """
                    MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
                           cardId:$card,sessionId:$session,turnId:$turn})
                    WHERE t.startedAt IS NOT NULL AND t.finishedAt IS NULL
                    MERGE (r:NativeReference {projectId:$project,deckId:$deck,authority:$authority,
                           nativeId:$record,kind:'knowledge_record'})
                    MERGE (t)-[:USED {toolCallId:$call}]->(r) RETURN r.nativeId""",
                    {**params, "authority":authority, "record":record, "call":call}, "id agtype")
                if not rows:
                    raise CardDomainError("knowledge_read_turn_inactive")
                return {"ok":True, "turnId":turn}
            if (profile, role) not in {("thinkgraph","curated"), ("knowgraph","validated"), ("knowgraph","researched")}:
                raise CardDomainError("invalid_specialist_observation")
            ids = [_ref(record, _REF, "knowledge_record") for record in payload["ids"]]
            agentgraph_query.execute_fixed_agentgraph_query(cur, """
                MERGE (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',cardId:$card,sessionId:$session,turnId:$turn})
                WITH t UNWIND $records AS record
                MERGE (r:NativeReference {projectId:$project,deckId:$deck,authority:$authority,nativeId:record,kind:'knowledge_record'})
                MERGE (t)-[:PRODUCED_ARTIFACT {toolCallId:$call,role:$role}]->(r) RETURN r.nativeId""",
                {**params,"records":ids,"authority":profile,"role":role,"call":call}, "id agtype")
            return {"ok":True,"turnId":turn}
        if files:
            from pathlib import Path
            from . import codegraph_repository as repository
            from .codegraph_reference_reads import _REPO_ROOT, _valid_selected_file
            from .graph_read_contract import GraphReadError
            call = _ref(payload.get("callId"), _REF, "tool_call")
            try:
                root = repository.installed_checkout(project, _DECK)[1] if repository.managed() else _REPO_ROOT.resolve()
            except GraphReadError as error:
                raise CardDomainError("codegraph_checkout_unavailable") from error
            for raw in payload.get("paths", []):
                if not isinstance(raw, str) or not Path(raw).is_absolute():
                    continue
                try:
                    path = Path(raw) if repository.managed() else Path(raw).resolve()
                    file = _valid_selected_file(path.relative_to(root).as_posix())
                    if repository.managed():
                        with repository.open_source(root, file):
                            pass
                except (OSError, ValueError):
                    continue
                agentgraph_query.execute_fixed_agentgraph_query(cur, """
                    MERGE (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',cardId:$card,sessionId:$session,turnId:$turn})
                    MERGE (f:NativeReference {projectId:$project,deckId:$deck,authority:'codegraph',nativeId:$file})
                    MERGE (t)-[:PRODUCED_ARTIFACT {toolCallId:$call}]->(f) RETURN f.nativeId""",
                    {**params, "file":file, "call":call}, "id agtype")
            return {"ok":True, "turnId":turn}
        update = ("SET t.startedAt=coalesce(t.startedAt,$at)" if phase == "started" else
                  "SET t.finishedAt=coalesce(t.finishedAt,$at), t.outcome=coalesce(t.outcome,$phase)")
        agentgraph_query.execute_fixed_agentgraph_query(cur, """
            MERGE (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
                   cardId:$card,sessionId:$session,turnId:$turn})
            """ + update + " RETURN t.turnId", {**params, "phase":phase,
                "at":at.astimezone(timezone.utc).isoformat(timespec="microseconds")}, "id agtype")
    return {"ok":True,"turnId":turn,"state":phase}
