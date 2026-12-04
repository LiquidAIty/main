# Entity: AgentGraph
# Relationship: Projects supported Hermes turn and artifact observations into AgentGraph.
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
_DECK = "deck_builder"
def _ref(value: Any, pattern: re.Pattern[str], name: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise CardDomainError(f"invalid_hermes_observation_{name}")
    return value


def observe_turn(payload: dict[str, Any]) -> dict[str, Any]:
    """Index an actual Hermes turn on the same native reference used for versioned outputs."""
    profile = _ref(payload.get("profile"), _PROFILE, "profile")
    session = _ref(payload.get("sessionId"), _REF, "session")
    turn = _ref(payload.get("turnId"), _REF, "turn")
    phase = payload.get("phase")
    files = payload.get("kind") == "files"
    knowledge = payload.get("kind") == "knowledge"
    if not files and not knowledge and phase not in ("started", "completed", "stopped"):
        raise CardDomainError("invalid_hermes_turn_phase")
    at = datetime.fromisoformat(payload["at"])
    if at.tzinfo is None:
        raise CardDomainError("invalid_hermes_turn_time")
    project = payload["projectId"]
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT c.card_id FROM ag_catalog.agent_cards c JOIN ag_catalog.agent_card_revisions r
            ON r.revision_id=c.current_revision_id JOIN ag_catalog.deck_card_memberships m
            ON m.project_id=c.project_id AND m.deck_id=c.deck_id AND m.card_id=c.card_id
            WHERE c.project_id=%s AND c.deck_id=%s AND r.runtime_profile=%s AND r.runtime_kind='hermes'""",
            (project, _DECK, profile))
        cards = cur.fetchall()
        if len(cards) != 1:
            raise CardDomainError("hermes_observation_target_unavailable")
        card = cards[0]["card_id"]
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"worker-index:{project}:{_DECK}",))
        cur.execute("LOAD 'age'")
        cur.execute("SET LOCAL search_path=ag_catalog,public")
        params = {"project":project, "deck":_DECK, "card":card, "session":session, "turn":turn}
        if knowledge:
            role = payload.get("role")
            if (profile, role) not in {("thinkgraph","curated"), ("knowgraph","validated"), ("knowgraph","researched")}:
                raise CardDomainError("invalid_specialist_observation")
            call = _ref(payload.get("callId"), _REF, "tool_call")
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
            from .codegraph_reference_reads import _REPO_ROOT, _valid_selected_file
            call = _ref(payload.get("callId"), _REF, "tool_call")
            for raw in payload.get("paths", []):
                if not isinstance(raw, str) or not Path(raw).is_absolute():
                    continue
                try:
                    file = _valid_selected_file(Path(raw).resolve().relative_to(_REPO_ROOT.resolve()).as_posix())
                except ValueError:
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
