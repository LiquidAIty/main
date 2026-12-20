"""Existing OAuth Main operator, restricted to the signed installation's Project."""
# Entity: Public Project Operator
# Relationship: Exposes the owner's connected roster, Main-only text submissions and authenticated native result lookup through the existing MCP catalog.
# Entity: Agent Messaging
# Relationship: Resolves exact saved addresses and binds one Hermes admission receipt to its Project, actor, Card and conversation.
# Entity: Authentication
# Relationship: Resolves the existing signed installation for private agent requests and provides its verified scope to the deck reader.

from __future__ import annotations

import asyncio
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re

from dotenv import dotenv_values

from app import mcp_auth
from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition
from app.python_models.saved_cards import load_deck

ROOT = Path(__file__).resolve().parents[3]
HERMES = ROOT / "HermesLatest"


def _managed_runtime():
    home = Path(os.environ.get("HERMES_HOME") or HERMES / ".hermes").resolve()
    managed = Path(os.environ.get("HERMES_MANAGED_DIR") or home / "managed")
    try:
        credential = dotenv_values(managed / ".env", interpolate=False).get("MCP_LIQUIDAITY_API_KEY") or ""
    except (OSError, UnicodeError):
        credential = ""
    return mcp_auth.verify_project_runtime_bearer("Bearer " + credential), credential, home


def installed_project_scope():
    """Server use only. Missing or invalid installation data cannot authorize a profile."""
    principal, _, _ = _managed_runtime()
    return principal or {}


def require_operator():
    """Verify the OAuth issuer, subject, audience, scope and active Project before any team read."""
    token = mcp_auth.get_access_token()
    project = mcp_auth.authenticated_project_context()
    if (not token or mcp_auth.internal_mcp_principal() is not None or not project
            or project["mainEntryAuthorized"] is not True or not getattr(token, "subject", None)):
        raise ApplicationToolError("verified_main_operator_required")
    if project["conversationId"] != project["projectId"]:
        raise ApplicationToolError("active_project_binding_required")
    config = mcp_auth.oauth_config()
    if (not config.issuer_url or token.claims.get("iss") != config.issuer_url
            or token.client_id != config.client_id or token.resource != config.resource_url
            or token.claims.get("sub") != token.subject or config.required_scope not in token.scopes):
        raise ApplicationToolError("verified_main_operator_required")
    principal, credential, home = _managed_runtime()
    if not principal or any(principal[key] != project[key] for key in ("projectId", "deckId")):
        raise ApplicationToolError("active_project_binding_required")
    actor = [mcp_auth.AUTH0_ISSUER_URL, token.subject, project["projectId"], project["deckId"]]
    return project, actor, principal, credential, home


def _reachable(deck, caller):
    cards = {c["id"]: c for c in deck["nodes"]
             if c.get("enabled") is not False and c["runtime"]["kind"] == "hermes"}
    mains = [c["id"] for c in cards.values() if c["runtime"]["mode"] == "main"]
    if mains != [caller]:
        raise ApplicationToolError("main_identity_changed")
    wired = {caller}
    for wire in deck["edges"]:
        if (wire.get("enabled") is not False and wire.get("edgeType") in ("flow", "magentic_option")
                and wire["source"] in cards and wire["target"] in cards):
            wired.update((wire["source"], wire["target"]))
    return [card for key, card in cards.items() if key in wired]


def _scope(target=None):
    project, actor, principal, credential, home = require_operator()
    loaded = load_deck(project["projectId"], project["deckId"])
    cards = _reachable(loaded["deck"], project["callerCardId"])
    if target is None:
        return {"projectId": project["projectId"], "name": loaded["meta"]["projectName"],
                "agents": [{"cardId": c["id"], "name": c["title"], "role": c.get("role") or c.get("subtitle"),
                            "address": "@" + c["title"], "main": c["id"] == project["callerCardId"]}
                           for c in cards]}
    if not isinstance(target, str) or not re.fullmatch(r"@?[\w -]{1,80}", target):
        raise ApplicationToolError("exact_agent_address_required")
    matches = [c for c in cards if c["title"].casefold() == target.removeprefix("@").casefold()]
    if len(matches) != 1:
        raise ApplicationToolError("unique_connected_agent_required")
    card = matches[0]
    if card["id"] != project["callerCardId"] or card["runtime"]["mode"] != "main":
        raise ApplicationToolError("public_messages_require_main")
    profile = card["runtime"]["profile"]
    binding = mcp_auth._resolve_internal_card_context_sync({**principal, "profile": profile})
    if (not binding or binding["callerCardId"] != card["id"]
            or any(binding[key] != project[key] for key in ("projectId", "deckId"))):
        raise ApplicationToolError("agent_binding_changed")
    return actor + [card["id"], profile], card, credential, home


def _seal(fields):
    payload = json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode()
    return hmac.new(mcp_auth.INTERNAL_MCP_SECRET.encode(), payload, sha256).hexdigest()


async def _exchange(home, request):
    python = HERMES / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise ApplicationToolError("hermes_client_unavailable")
    process = await asyncio.create_subprocess_exec(
        str(python), "-X", "utf8", str(Path(__file__).with_name("hermes_team_client.py")),
        cwd=HERMES, env={**os.environ, "HERMES_HOME": str(home)},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(json.dumps(request).encode()), 24)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode or not output:
        raise ApplicationToolError("hermes_client_unavailable")
    try:
        response = json.loads(output)
    except ValueError:
        raise ApplicationToolError("hermes_response_invalid") from None
    if response.get("error"):
        raise ApplicationToolError(response["error"])
    return response


async def project_team():
    return await asyncio.to_thread(_scope)


async def _deliver(target, request_id, *, text=None, conversation=None, admission=None, proof=None):
    if not isinstance(target, str) or not target.strip():
        raise ApplicationToolError("exact_agent_address_required")
    identity, card, credential, home = await asyncio.to_thread(_scope, target)
    if not isinstance(request_id, str) or not re.fullmatch(r"[\w-]{8,100}", request_id):
        raise ApplicationToolError("stable_request_id_required")
    key = _seal(["submission", *identity, request_id])
    request = {"profile": identity[-1], "sessionId": conversation}
    if text is None:
        if (not conversation or not admission or not isinstance(proof, str) or not proof.isascii()
                or not hmac.compare_digest(proof, _seal(["receipt", key, conversation, admission]))):
            raise ApplicationToolError("invalid_receipt")
        request["admissionId"] = admission
    else:
        if not isinstance(text, str) or not text.strip() or len(text) > 8000:
            raise ApplicationToolError("message_length_invalid")
        request.update(text=text, submissionId=key)
        # The public caller can only ask questions in the read-only research session.
        # No title, profile, editor config, credentials, or tool selection comes from the caller.
        request.update(credential=credential, bindingId=_seal(["research", *identity]), purpose="reads")
    response = await _exchange(home, request)
    sid, task = response["sessionId"], response["admissionId"]
    return {"projectId": identity[2], "cardId": card["id"], "agent": card["title"],
            "requestId": request_id, "conversation": sid, "admission": task,
            "proof": _seal(["receipt", key, sid, task]), "status": response["status"],
            "outcome": response.get("outcome"), "answer": response.get("answer") if response["status"] == "terminal" else None,
            "modelCalls": response.get("modelCalls")}


async def send_message(*, target, requestId, text, conversation=None):
    if not isinstance(text, str):
        raise ApplicationToolError("message_length_invalid")
    return await _deliver(target, requestId, text=text, conversation=conversation)


async def read_receipt(*, target, requestId, conversation, admission, proof):
    return await _deliver(target, requestId, conversation=conversation, admission=admission, proof=proof)


def team_operations():
    address = {"type": "string", "minLength": 1, "maxLength": 81}
    common = {"target": address, "requestId": {"type": "string", "pattern": r"^[\w-]{8,100}$"},
              "conversation": {"type": "string", "minLength": 1, "maxLength": 256}}
    def operation(name, title, description, handler, fields, required, write=False):
        return OperationDefinition(
            canonical_id=name, title=title, description=description, handler=handler, available=True,
            publishers=frozenset({"external-mcp"}), access="write" if write else "read", namespace="main",
            grant_eligible=False, external_entry=True,
            parameters_schema={"type": "object", "properties": fields, "required": required, "additionalProperties": False},
            output_schema={"type": "object"},
            annotations={"readOnlyHint": not write, "destructiveHint": False,
                         "idempotentHint": True, "openWorldHint": write},
        )
    return [
        operation("main.team", "Read the connected team",
                  "Return the OAuth owner's active Project and its enabled, connected agent addresses and roles.",
                  project_team, {}, []),
        operation("main.message", "Ask Main",
                  "Send approved text to the exact Main address returned by main.team. Connected specialists are informational. "
                  "Reuse requestId for retries. Supply conversation on follow-up. "
                  "Queued and started are pending. Read main.receipt for the agent's answer.",
                  send_message, {**common, "text": {"type":"string", "minLength":1, "maxLength":8000}},
                  ["target", "requestId", "text"], True),
        operation("main.receipt", "Read Main's response",
                  "Read the recorded status and final research answer for your main.message request. Use the same target, requestId, conversation, admission and proof.",
                  read_receipt, {**common, "admission": {"type":"string","maxLength":256},
                                 "proof":{"type":"string","pattern":"^[0-9a-f]{64}$"}},
                  [*common, "admission", "proof"]),
    ]
