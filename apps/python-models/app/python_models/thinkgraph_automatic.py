"""Completed Card pair intake through the existing Hermes and Engraphis owners."""

# Graph + less = more: less code that does the same work as more code is more useful.
# Entity names the feature; Relationship explains why this file belongs and what it contributes.
# Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
# Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
# Entity: ThinkGraph
# Relationship: Delivers eligible completed Card and worker pairs to the saved ThinkGraph writer while retaining Magnetic reports without extracting Thinks.

from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from typing import Any


_LOGGER = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[4]
_HERMES_ROOT = _REPO_ROOT / "HermesLatest"
_HERMES_PROFILES = _HERMES_ROOT / ".hermes" / "profiles"
_HERMES_PYTHON = _HERMES_ROOT / ".venv" / (
    "Scripts/python.exe" if os.name == "nt" else "bin/python"
)
_DECK_ID = "deck_builder"
_THINKGRAPH_CARD_ID = "card_thinkgraph"
_PROFILE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_DELIVERY_TIMEOUT_SECONDS = 1_800.0


class AutomaticThinkGraphError(RuntimeError):
    """One specific automatic-intake contract failed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _required_text(value: Any, code: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise AutomaticThinkGraphError(code)
    return text


def _profile_home(profile: str) -> Path:
    profile = _required_text(profile, "thinkgraph_profile_missing").lower()
    if not _PROFILE.fullmatch(profile):
        raise AutomaticThinkGraphError("thinkgraph_profile_invalid")
    home = (_HERMES_PROFILES / profile).resolve()
    if home.parent != _HERMES_PROFILES.resolve() or not (home / "state.db").is_file():
        raise AutomaticThinkGraphError("thinkgraph_profile_state_unavailable")
    return home


def _bridge_request(payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    """Run only the installed Hermes state/relay contracts in Hermes's own environment."""
    if not _HERMES_PYTHON.is_file():
        raise AutomaticThinkGraphError("hermes_runtime_unavailable")
    env = {
        **os.environ,
        "PYTHONPATH": str(_HERMES_ROOT),
        "PYTHONUTF8": "1",
        "HERMES_HOME": str(_HERMES_ROOT / ".hermes"),
    }
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        # Hermes owns interpreter/dependency selection. The bootstrap executable
        # alone does not contain the managed runtime's packages.
        entry = f"runpy.run_path({str(Path(__file__).resolve())!r}, run_name='__main__')"
        resolver = (
            "import json; from pathlib import Path; "
            "from hermes_cli._launchers import runtime_command; "
            "print(json.dumps(runtime_command(Path.cwd(), ['--hermes-bridge'], "
            f"code={entry!r}, "
            f"home={str(_HERMES_ROOT / '.hermes')!r})))"
        )
        resolved = subprocess.run(
            [str(_HERMES_PYTHON), "-X", "utf8", "-c", resolver],
            capture_output=True, text=True, encoding="utf-8", cwd=str(_HERMES_ROOT),
            env=env, timeout=30, check=True, creationflags=creationflags,
        )
        command = json.loads(resolved.stdout)
        completed = subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(_HERMES_ROOT),
            env=env,
            timeout=timeout,
            check=False,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as error:
        raise AutomaticThinkGraphError("hermes_completion_timeout") from error
    if completed.returncode != 0:
        _LOGGER.error("[automatic-thinkgraph] Hermes bridge failed: %s", completed.stderr[-2_000:])
        raise AutomaticThinkGraphError("hermes_bridge_failed")
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        _LOGGER.error("[automatic-thinkgraph] Hermes bridge returned invalid JSON: %s", completed.stdout[-2_000:])
        raise AutomaticThinkGraphError("hermes_bridge_response_invalid") from error
    if not isinstance(result, dict) or result.get("ok") is not True:
        code = str(result.get("error") or "hermes_bridge_failed") if isinstance(result, dict) else "hermes_bridge_failed"
        raise AutomaticThinkGraphError(code)
    return result


def _speaker(message: dict[str, Any], kind: str) -> dict[str, Any] | None:
    field = "speaker" if kind == "conversation_speaker" else "target"
    if isinstance(message.get(field), dict):
        return message[field]
    return next(
        (
            activity for activity in message.get("visibleActivities", [])
            if isinstance(activity, dict) and activity.get("kind") == kind
        ),
        None,
    )


def _saved_authority(project: str, saved: list[dict[str, Any]], *, require_target: bool = True) -> dict[str, Any] | None:
    """Resolve the exact saved Main and its enabled wired ThinkGraph Card."""
    assistants = [item for item in saved if item.get("role") == "assistant"]
    users = [item for item in saved if item.get("role") == "user"]
    if len(assistants) != 1 or not users:
        return None
    assistant = assistants[0]
    assistant_speaker = _speaker(assistant, "conversation_speaker")
    first_target = _speaker(users[0], "conversation_target")
    if not assistant_speaker or not first_target:
        return None

    from .saved_cards import load_deck

    loaded = load_deck(project, _DECK_ID)
    nodes = loaded.get("deck", {}).get("nodes", [])
    edges = loaded.get("deck", {}).get("edges", [])
    cards = {
        str(card.get("id") or ""): card
        for card in nodes
        if isinstance(card, dict) and card.get("enabled") is not False
    }
    mains = [
        card for card in cards.values()
        if isinstance(card.get("runtime"), dict)
        and card["runtime"].get("kind") == "hermes"
        and card["runtime"].get("mode") == "main"
    ]
    if len(mains) != 1:
        raise AutomaticThinkGraphError("saved_main_identity_invalid")
    main = mains[0]
    main_runtime = main["runtime"]
    main_id = _required_text(main.get("id"), "saved_main_identity_invalid")
    main_profile = _required_text(main_runtime.get("profile"), "saved_main_identity_invalid")
    if (
        assistant_speaker.get("cardId") != main_id
        or assistant_speaker.get("profile") != main_profile
        or first_target.get("cardId") != main_id
        or first_target.get("profile") != main_profile
    ):
        return None  # Builder and every other Card keep the existing conversation-only path.

    if not require_target:
        return {"mainCardId": main_id, "mainProfile": main_profile,
                "assistant": assistant, "users": users}

    target = _writer_target(cards, edges, main_id)
    return {
        "mainCardId": main_id,
        "mainProfile": main_profile,
        "thinkGraphCardId": target["cardId"],
        "thinkGraphProfile": target["profile"],
        "thinkGraphRevisionId": _required_text(
            target.get("cardRevisionId"), "saved_thinkgraph_revision_unavailable"
        ),
        "assistant": assistant,
        "users": users,
    }


def _writer_target(cards, edges, main_id):
    from .agentgraph_topology import direct_orchestrator_targets

    matches = [target for target in direct_orchestrator_targets(main_id, cards, edges)
               if target.get("cardId") == _THINKGRAPH_CARD_ID and target.get("profile") == "thinkgraph"]
    if len(matches) != 1:
        raise AutomaticThinkGraphError("saved_thinkgraph_connection_unavailable")
    return matches[0]


def _delivery_message(chunks: list[dict[str, Any]], reference: str, *, worker: bool = False) -> str:
    request_label, answer_label = ("ASSIGNMENT", "WORKER") if worker else ("USER", "MAIN")
    exchange = "\n\n".join(
        f"{request_label if chunk['role'] == 'user' else answer_label} [{chunk['id']}]:\n{chunk['content']}"
        for chunk in chunks
    )
    return (
        f"Completed {'worker' if worker else 'Main'} exchange. Source reference: {reference}\n\n"
        "Retain only substantive Project reasoning. If the exchange only requests, reports, or tests "
        "agent coordination, tools, or execution, write nothing. Agent names, Card identities, and "
        "handoff or execution status belong to operational provenance. For a mixed exchange retain "
        "only the independently useful reasoning. Reuse a canonical Entity when it exists. Otherwise "
        "use a short subject name and keep dates, IDs, run details, and long descriptions in the Think.\n\n"
        "For every evidence-supported relationship you write, include its numeric closeness in the same tool call. "
        "Use 0 for incidental context, 0.5 for a meaningful direct connection, and 1 for defining or tightly coupled. "
        "Judge the connection from the exchange and omit the value if the evidence is insufficient.\n\n"
        f"{exchange}"
    )


def _automatic_run(project: str, arguments: dict[str, Any], saved: list[dict[str, Any]]) -> dict[str, Any]:
    authority = _saved_authority(project, saved)
    if authority is None:
        return {"status": "skipped", "reason": "not_main", "changed": False}
    return _run_completed_pair(project, arguments["conversationId"],
                               [item["messageId"] for item in authority["users"]],
                               authority["assistant"]["messageId"], authority["thinkGraphProfile"])


def _run_completed_pair(project: str, conversation: str, request_ids: list[str], response_id: str,
                        writer_profile: str) -> dict[str, Any]:
    """Run the same chunk-first extraction for either trusted completed-pair source."""
    from .conversations import read_pair, register_source_pair, source_chunks
    from .thinkgraph_completed_pair_preparation import pair_reference, existing_source_pair_thinks
    from .engraphis import get_service, SERVICE_LOCK

    source = read_pair(project, conversation, request_ids, response_id)
    reference = pair_reference(source)
    register_source_pair(project, reference, source["sourceReferences"][0])
    chunks = source_chunks(project, source["sourceReferences"], prepare=True)
    if {chunk['role'] for chunk in chunks} != {'user', 'assistant'}:
        raise AutomaticThinkGraphError("thinkgraph_source_chunks_incomplete")
    _LOGGER.info("[automatic-thinkgraph] delivering project=%s pair=%s", project, reference)
    delivery_id = reference.removeprefix("pair_")
    delivered = _bridge_request(
        {
            "operation": "deliver",
            "profileHome": str(_profile_home(writer_profile)),
            "profile": writer_profile,
            "deliveryId": delivery_id,
            "message": _delivery_message(chunks, reference, worker=bool(source.get("workerOrigin"))),
            "timeoutSeconds": _DELIVERY_TIMEOUT_SECONDS,
        },
        timeout=_DELIVERY_TIMEOUT_SECONDS + 30.0,
    )
    with SERVICE_LOCK:
        service = get_service(project)
        workspace = service.store.get_or_create_workspace(project)
        memories = existing_source_pair_thinks(service.store, workspace_id=workspace,
                                               pair_reference=reference)
        memory_ids = [memory.id for memory in memories]
    if memory_ids:
        from app.backend_operation_transport import notify_graph_changed
        from .engraphis import project_principal
        notify_graph_changed(project, project_principal(project)["id"], "thinkgraph")
    _LOGGER.info("[automatic-thinkgraph] completed project=%s admission=%s thinks=%s",
                 project, delivered["admissionId"], memory_ids)
    return {
        "status": "completed",
        "operation": "tool_write" if memory_ids else "no_write",
        "changed": bool(memory_ids),
        "pairReference": reference,
        "admissionId": delivered["admissionId"],
        "thinkMemoryIds": memory_ids,
    }


def process_completed_turn(
    project: str, profile: str, session_id: str, turn_id: str,
    user_message: str, assistant_response: str, completed_at: str,
) -> dict[str, Any]:
    """Process the exact pair from a qualified direct user turn in this Project."""
    from .conversations import record_hook_pair

    if profile != "main":
        from .saved_cards import load_deck

        if profile == "thinkgraph":
            raise AutomaticThinkGraphError("thinkgraph_producer_ineligible")
        deck = load_deck(project, _DECK_ID)["deck"]
        cards = {card["id"]: card for card in deck["nodes"] if card.get("enabled") is not False
                 and (card.get("runtime") or {}).get("kind") == "hermes"}
        producers = [card for card in cards.values() if card["runtime"].get("profile") == profile]
        mains = [card for card in cards.values() if card["runtime"].get("mode") == "main"]
        if len(producers) != 1 or len(mains) != 1:
            raise AutomaticThinkGraphError("thinkgraph_producer_identity_unavailable")
        producer = producers[0]
        if producer["id"] == "card_magentic":
            return {"ok": True, "status": "skipped", "reason": "thinkgraph_producer_ineligible", "thinkMemoryIds": []}
        target = _writer_target(cards, deck["edges"], mains[0]["id"])
        source = {"projectId": project, "deckId": _DECK_ID, "cardId": producer["id"],
                  "profile": profile, "sessionId": session_id, "turnId": turn_id, "completedAt": completed_at}
        request, response = record_hook_pair(project, profile=profile, session_id=session_id,
            turn_id=turn_id, user_message=user_message, assistant_response=assistant_response, completed_at=completed_at,
            producer={"kind": "card", "label": producer["title"], "cardId": producer["id"], "profile": profile},
            worker_origin={"source": source, "recordIds": [], "artifacts": []})
        return {"ok": True, **_run_completed_pair(project, session_id, [request["messageId"]],
                                                   response["messageId"], target["profile"])}
    saved = record_hook_pair(
        project, profile=profile, session_id=session_id, turn_id=turn_id,
        user_message=user_message, assistant_response=assistant_response,
        completed_at=completed_at,
    )
    result = _automatic_run(project, {"conversationId": session_id}, saved)
    return {"ok": result["status"] == "completed", **result}


def capture_worker_completion(observation: dict[str, Any], run_id: str) -> None:
    """Run after the observation response, using the accepted Run and the exact Hermes result."""
    from psycopg.rows import dict_row
    from .engraphis import SERVICE_LOCK, get_service
    from .postgres import connect_postgres

    project = observation["projectId"]
    task = observation["lineage"][-1] if observation.get("kind") == "kanban" else None
    if not task and observation.get("rootTaskId"):
        return  # This delivery admitted a taskgraph. Its completion has its own event.
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""SELECT r.hermes_session_ref,r.provider_turn_ref,r.finished_at,c.card_id,c.title,
                c.runtime_profile,c.revision_id FROM ag_catalog.agent_runs r
                JOIN ag_catalog.agent_card_revisions c ON c.revision_id=r.target_card_revision_id
                WHERE r.project_id=%s AND r.deck_id=%s AND r.run_id=%s AND r.state='completed'""",
                           (project, _DECK_ID, run_id))
            owner = cursor.fetchone()
            if not owner or owner["runtime_profile"] in {"main", "thinkgraph"}:
                return
            coordinator = owner["card_id"] == "card_magentic"
            if coordinator and not task:
                return
            completion = str(observation["attemptId"] if task else observation["admissionId"])
            if owner["provider_turn_ref"] != completion:
                return  # A second delivery cannot replace the accepted completion.
            profile = owner["runtime_profile"]
            session = owner["hermes_session_ref"]
            scope = {"projectId": project, "deckId": _DECK_ID, "cardId": owner["card_id"],
                     "cardRevisionId": str(owner["revision_id"]), "profile": profile, "runId": run_id,
                     "completionId": completion, "sessionId": session,
                     "completedAt": owner["finished_at"].isoformat()}
            if task:
                scope.update(taskId=task["taskId"], rootTaskId=observation["lineage"][0]["taskId"],
                             board=observation["board"])
                # A Kanban attempt ID and a Hermes model turn ID are different identities.
                if session != observation.get("workerSessionId"):
                    scope["sessionId"] = session = None
            record_ids = []
            if not coordinator:
                cursor.execute("""SELECT record_id
                    FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND card_id=%s
                    AND source_execution->>'sessionId'=%s AND (%s OR source_execution->>'turnId'=%s)
                    ORDER BY event_at,record_id LIMIT 6""",
                               (project, _DECK_ID, owner["card_id"], session, bool(task), completion))
                record_ids = [str(row["record_id"]) for row in cursor.fetchall()]

        if not coordinator:
            reference = "worker_" + sha256(f"{project}\0{run_id}\0{completion}".encode()).hexdigest()
            service = get_service(project)
            with SERVICE_LOCK:
                workspace = service.store.get_or_create_workspace(project)
                prior = _worker_source(service.store, workspace, reference)
                if prior and (prior.get("settled") or worker_completion_thinks(service.store, workspace, reference)):
                    return
        evidence = _bridge_request({"operation": "read_completed_work", **scope,
                                    **({"profileHome": str(_profile_home(profile))} if not task else {})},
                                   timeout=35)
        if task and evidence.get("result"):
            from .agentgraph_observations import retain_native_report
            try:
                retain_native_report(scope, evidence["result"], evidence.get("usage") or {})
            except Exception:
                _LOGGER.exception("AgentGraph could not retain the Hermes report for Run %s", run_id)
        if coordinator:
            return
        if task and evidence.get("sourceSessionId"):
            session = evidence["sourceSessionId"]
            scope["sessionId"] = session
        if not session or not evidence.get("assignment") or not evidence.get("result"):
            _LOGGER.warning("ThinkGraph worker pair is incomplete for Run %s", run_id)
            return

        from .saved_cards import load_deck

        deck = load_deck(project, _DECK_ID)["deck"]
        cards = {card["id"]: card for card in deck["nodes"] if card.get("enabled") is not False}
        main = next(card for card in cards.values() if (card.get("runtime") or {}).get("mode") == "main")
        target = _writer_target(cards, deck["edges"], main["id"])
        from .conversations import record_hook_pair

        request, response = record_hook_pair(project, profile=profile, session_id=session,
            turn_id=f"worker:{run_id}:{completion}", user_message=_redact_trade_tokens(evidence["assignment"]),
            assistant_response=_redact_trade_tokens(evidence["result"]), completed_at=scope["completedAt"],
            producer={"kind": "card", "label": owner["title"], "cardId": owner["card_id"], "profile": profile},
            worker_origin={"source": scope, "recordIds": record_ids, "artifacts": evidence.get("artifacts", [])[:8]})
        _run_completed_pair(project, session, [request["messageId"]], response["messageId"], target["profile"])
    except Exception:
        _LOGGER.exception("ThinkGraph worker capture failed for Project %s Run %s", project, run_id)


def _redact_trade_tokens(text: str) -> str:
    return re.sub(r"\bt[ps]1\.[A-Za-z0-9_=-]+\.[a-f0-9]{64}\b", "[signed trade reference]", text)


def _worker_source(store: Any, workspace: str, reference: str) -> dict | None:
    rows = store.conn.execute(
        "SELECT kind,content FROM events WHERE workspace_id=? AND kind IN "
        "('worker_completion_source','worker_completion_settled') AND json_extract(content,'$.reference')=?",
        (workspace, reference),
    ).fetchall()
    source = next((json.loads(row["content"]) for row in rows if row["kind"] == "worker_completion_source"), None)
    if source is not None:
        source["settled"] = any(row["kind"] == "worker_completion_settled" for row in rows)
    return source


def worker_completion_thinks(store: Any, workspace: str, reference: str) -> list[str]:
    return [str(row["id"]) for row in store.conn.execute(
        "SELECT id FROM memories WHERE workspace_id=? AND claim_kind='think' "
        "AND json_extract(metadata,'$.thinkgraph_origin.worker_completion_reference')=? ORDER BY id",
        (workspace, reference),
    )]


def _native_worker_usage(profile: str, session_id: str | None, metadata: dict[str, Any]) -> dict[str, Any]:
    if not session_id or session_id != metadata.get("worker_session_id"):
        return {}
    try:
        from persistence_assembly import open_persistence_reader

        with open_persistence_reader(_profile_home(profile)) as store:
            session = store.sessions.get(session_id)
            if session is None or not session.api_call_count:
                return {}
            if session.profile_name and session.profile_name != profile:
                return {}
            actual = session.actual_cost_usd
            estimated = session.estimated_cost_usd
            return {"provider": session.billing_provider, "model": session.model,
                    "input_tokens": session.input_tokens, "output_tokens": session.output_tokens,
                    "cache_read_tokens": session.cache_read_tokens, "cache_write_tokens": session.cache_write_tokens,
                    "reasoning_tokens": session.reasoning_tokens, "cost": actual if actual is not None else estimated,
                    "cost_status": "actual" if actual is not None else "estimated" if estimated is not None else None,
                    "provider_cost_status": session.cost_status, "cost_source": session.cost_source}
    except Exception:
        _LOGGER.debug("Hermes usage unavailable for %s", profile, exc_info=True)
        return {}


def _bridge_read_completed_work(payload: dict[str, Any]) -> dict[str, Any]:
    """Read the already-settled Hermes attempt, using the runtime's own storage interfaces."""
    if task_id := payload.get("taskId"):
        from hermes_cli import kanban_db

        board = payload["board"]
        path = kanban_db.kanban_db_path(board)
        if not path.is_file():
            raise AutomaticThinkGraphError("thinkgraph_worker_board_unavailable")
        # These are observation reads. Hermes initializes and migrates its own board.
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as conn:
            conn.row_factory = sqlite3.Row
            task = kanban_db.get_task(conn, task_id)
            attempt = kanban_db.get_run(conn, int(payload["completionId"]))
            if (not task or not attempt or task.status not in {"done", "archived"} or attempt.task_id != task.id
                    or attempt.profile != payload["profile"] or attempt.outcome != "completed"):
                raise AutomaticThinkGraphError("thinkgraph_worker_attempt_not_completed")
            latest = kanban_db.latest_run(conn, task_id)
            metadata = attempt.metadata if isinstance(attempt.metadata, dict) else {}
            result = task.result if latest and latest.id == attempt.id else None
            if not result:
                comment_id = metadata.get("report_comment_id") or metadata.get("handoff_comment_id")
                if type(comment_id) is int and comment_id > 0:
                    report = next((comment for comment in kanban_db.list_comments(conn, task_id)
                                   if comment.id == comment_id), None)
                    result = report.body if report else None
            artifacts = metadata.get("artifacts")
            markers = conn.execute("SELECT payload FROM task_events WHERE task_id=? AND run_id=? AND kind='owner_admitted'",
                                   (task_id, int(payload["completionId"]))).fetchall()
        assignment = None
        source_session = None
        if len(markers) == 1:
            from persistence_assembly import open_persistence_reader

            marker = json.loads(markers[0]["payload"])
            attempt_id = int(payload["completionId"])
            request_id = 'kanban:' + json.dumps([board, task_id, attempt_id], separators=(',', ':'))
            discovered = marker.get("session_id")
            if marker.get("request_id") == request_id and discovered and payload.get("sessionId") in (None, discovered):
                with open_persistence_reader(_profile_home(payload["profile"])) as store:
                    receipt = store.bindings.receipt(discovered)
                    policy = json.loads(receipt.policy.get("kanban_json") or '{}') if receipt else {}
                if (policy.get("board") == board and policy.get("task_id") == task_id
                        and policy.get("run_id") == attempt_id and policy.get("profile") == payload["profile"]):
                    assignment = policy.get("goal_text")
                    source_session = discovered
        return {"ok": True, "assignment": assignment, "sourceSessionId": source_session,
                "result": result or attempt.summary, "artifacts": artifacts[:8] if isinstance(artifacts, list) else [],
                "usage": _native_worker_usage(payload["profile"], source_session, metadata)}

    from persistence_assembly import open_persistence_reader
    from agent.message_content import flatten_message_text

    with open_persistence_reader(Path(payload["profileHome"])) as store:
        retained = store.admissions.settled_result(admission_id=payload["completionId"])
        raw = (retained.result or {}).get("result", {}) if retained is not None else {}
        if (retained is None or retained.record.target_session_id != payload["sessionId"]
                or raw.get("completed") is not True or any(raw.get(key) for key in ("failed", "interrupted", "partial"))):
            raise AutomaticThinkGraphError("thinkgraph_worker_admission_not_completed")
        source = retained.record.payload.get("text")
    artifacts = []
    keys = ("recordId", "runId", "forecastId", "backtestId", "executionId")
    for row in raw.get("messages", []):
        if row.get("role") != "tool":
            continue
        try:
            value = json.loads(row.get("content") or "null")
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            refs = {key: value[key] for key in keys if isinstance(value.get(key), str) and len(value[key]) <= 160}
            if refs:
                artifacts.append(refs)
    return {"ok": True, "assignment": flatten_message_text(source),
            "result": raw.get("final_response") or "", "artifacts": artifacts[:8]}


def _bridge_deliver(payload: dict[str, Any]) -> dict[str, Any]:
    from gateway.session_results import admission_result
    from persistence_assembly import open_persistence_reader
    from tools.bot_live_delivery import authority_delivery, await_delivery

    home = Path(_required_text(payload.get("profileHome"), "thinkgraph_profile_home_missing")).resolve()
    profile = _required_text(payload.get("profile"), "thinkgraph_profile_missing")
    delivery_id = _required_text(payload.get("deliveryId"), "thinkgraph_delivery_id_missing")
    message = _required_text(payload.get("message"), "thinkgraph_delivery_message_missing")
    timeout = float(payload.get("timeoutSeconds") or _DELIVERY_TIMEOUT_SECONDS)
    receipt = authority_delivery(home, {
        "id": delivery_id,
        "profile": profile,
        "message": message,
    })
    if receipt.get("status") in {"queued", "claimed", "canonical"}:
        receipt = await_delivery(home, delivery_id, timeout)
    if not isinstance(receipt, dict) or receipt.get("status") != "settled":
        raise AutomaticThinkGraphError("thinkgraph_delivery_not_completed")
    admission_id = str(receipt.get("retry_admission_id") or receipt.get("admission_id") or "")
    session_id = _required_text(receipt.get("session_id"), "thinkgraph_session_unavailable")
    if not admission_id:
        raise AutomaticThinkGraphError("thinkgraph_admission_unavailable")
    with open_persistence_reader(home) as store:
        saved = admission_result(store, admission_id)
    result = saved.get("result") if isinstance(saved, dict) else None
    if not isinstance(result, dict):
        raise AutomaticThinkGraphError("thinkgraph_execution_result_unavailable")
    if (
        result.get("completed") is not True
        or result.get("failed") is True
        or result.get("interrupted") is True
        or result.get("partial") is True
    ):
        raise AutomaticThinkGraphError("thinkgraph_execution_not_completed")
    final = _required_text(result.get("final_response"), "thinkgraph_final_response_missing")
    return {
        "ok": True,
        "deliveryId": delivery_id,
        "admissionId": admission_id,
        "sessionId": session_id,
        "finalResponse": final,
        "provider": _required_text(result.get("provider"), "thinkgraph_provider_missing"),
        "model": _required_text(result.get("model"), "thinkgraph_model_missing"),
    }


def _bridge_main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
        if not isinstance(payload, dict):
            raise AutomaticThinkGraphError("hermes_bridge_input_invalid")
        operation = payload.get("operation")
        if operation == "deliver":
            result = _bridge_deliver(payload)
        elif operation == "read_completed_work":
            result = _bridge_read_completed_work(payload)
        else:
            raise AutomaticThinkGraphError("hermes_bridge_operation_invalid")
        sys.stdout.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except AutomaticThinkGraphError as error:
        sys.stdout.write(json.dumps({"ok": False, "error": error.code}, separators=(",", ":")))
        return 0
    except Exception as error:
        sys.stderr.write(f"{type(error).__name__}: {error}\n")
        return 1


if __name__ == "__main__" and "--hermes-bridge" in sys.argv:
    raise SystemExit(_bridge_main())
