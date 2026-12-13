"""Use the installed Hermes client for an already-running profile owner."""
# Entity: Agent Messaging
# Relationship: Rebinds the restricted research tools to the caller's exact Hermes session before submission and reads the original admission receipt.
# Entity: Creative Canvas
# Relationship: Locks the Builder publication session to the editor's frozen, restricted MCP inventory before submission.

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sys


async def _session_info(client, sid: str, profile: str) -> dict:
    info = await client.rpc("session.info", session_id=sid, profile=profile)
    if info.get("profile_name") != profile:
        raise ValueError("conversation_changed")
    return info


async def _verify_inventory(client, sid: str, server: dict, publication: bool) -> None:
    """Require a single frozen editor toolset and inspect its actual server with the same headers."""
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    headers = {item["name"]: item["value"] for item in server["headers"]}
    info = await _session_info(client, sid, headers["X-LiquidAIty-Hermes-Profile"])
    enabled = info.get("enabled_toolsets", [])
    if len(enabled) != 1 or not re.fullmatch(r"mcp-editor_project_[0-9a-f]{8}", enabled[0]):
        raise ValueError("publication_inventory_unverified")
    async with httpx.AsyncClient(headers=headers, trust_env=False, follow_redirects=False) as transport:
        async with streamable_http_client(server["url"], http_client=transport) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
    reads = {"engraphis_get_memory", "graphiti.get_know", "project.retrieve"}
    edits = {"creative_canvas.read", "creative_canvas.edit", "creative_canvas.write_content"}
    if not tools or not tools <= (reads | edits if publication else reads) or (publication and not edits <= tools):
        raise ValueError("publication_inventory_unverified")
    # Hermes resolves editor schemas inside its session scope only during the turn.
    # Reject any additional ambient tool that is visible outside that scope.
    visible = await client.rpc("tools.show", session_id=sid)
    prefix = "mcp__" + enabled[0].removeprefix("mcp-") + "__"
    allowed = {prefix + name.replace(".", "_") for name in tools | {"list_resources", "read_resource"}}
    if any(tool["name"] not in allowed for group in visible["sections"] for tool in group["tools"]):
        raise ValueError("publication_inventory_unverified")


async def _restricted_session(client, request: dict) -> str:
    publication = request["purpose"] == "publication"
    if publication and request["profile"] != "builder":
        raise ValueError("publication_inventory_unverified")
    # A private editor binding stays in Hermes memory. Only its fingerprint is persisted.
    editor = {"edit_approval_policy": "ask", "mcp_servers": [{
        "type": "http", "name": "project", "url": "http://127.0.0.1:8765/mcp",
        "headers": [
            {"name": "Authorization", "value": "Bearer " + request["credential"]},
            {"name": "X-LiquidAIty-Hermes-Profile", "value": request["profile"]},
            {"name": "X-Tool-Restriction", "value": "publication" if publication else "reads"},
        ],
    }]}
    # Hermes resolves a title before the request ID. A shared title would bypass
    # the caller-specific research binding on a profile used by multiple people.
    opened = await client.rpc("session.create", source="acp", hidden=True, toolsets=[],
                              editor=editor, request_id=request["bindingId"],
                              **({"title": "Home publications"} if publication else {}))
    sid = opened["session_id"]
    if request.get("sessionId") and request["sessionId"] != sid:
        raise ValueError("conversation_changed")
    if not publication:
        # After owner restart a create retry resolves the durable session, but
        # only resume can reattach its original, fingerprint-checked editor.
        resumed = await client.rpc("session.resume", session_id=sid, editor=editor, omit_messages=True)
        if resumed["session_id"] != sid:
            raise ValueError("conversation_changed")
    await _verify_inventory(client, sid, editor["mcp_servers"][0], publication)
    return sid


async def exchange(request: dict) -> dict:
    from hermes_cli.gateway_client import connect_gateway
    from hermes_cli.gateway_runtime import discover_gateway_endpoint

    profile = request["profile"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", profile):
        raise ValueError("invalid_saved_profile")
    home = Path(os.environ["HERMES_HOME"]) / "profiles" / profile
    discovery = discover_gateway_endpoint(home)
    if discovery.state != "ready" or not discovery.endpoint:
        raise ValueError("profile_owner_unavailable")
    async with connect_gateway(endpoint=discovery.endpoint) as client:
        if request.get("admissionId"):
            sid = request["sessionId"]
            admission = request["admissionId"]
            await _session_info(client, sid, profile)
        else:
            sid = await _restricted_session(client, request)
            status = await client.rpc("prompt.submit", session_id=sid, profile=profile,
                                      submission_id=request["submissionId"], text=request["text"], queued=True)
            if status["ref"]["session_id"] != sid:
                raise ValueError("conversation_changed")
            admission = status["admission_id"]
            if status["status"] != "terminal":
                return {"sessionId": sid, "admissionId": admission, "status": status["status"]}
        receipt = await client.rpc("prompt.receipt", profile=profile, session_id=sid, admission_id=admission, include_result=True)
        if receipt["ref"]["session_id"] != sid or receipt["admission_id"] != admission:
            raise ValueError("receipt_mismatch")
        result = receipt.get("result") or {}
        reply = {"sessionId": sid, "admissionId": admission, "status": receipt["status"],
                 "outcome": receipt.get("outcome")}
        if receipt["status"] == "terminal":
            reply["answer"] = result.get("final_response") or None
            reply["modelCalls"] = result.get("api_calls")
        return reply


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "HermesLatest"))
    import hermes_bootstrap  # Use the same installed dependencies as the Hermes CLI.
    try:
        result = asyncio.run(exchange(json.load(sys.stdin)))
    except ValueError as exc:
        known = {"conversation_changed", "publication_inventory_unverified", "unique_bot_chat_required",
                 "invalid_saved_profile", "profile_owner_unavailable", "receipt_mismatch"}
        result = {"error": str(exc) if str(exc) in known else "hermes_request_failed"}
    except Exception as exc:
        result = {"error": "hermes_request_failed", "reason": type(exc).__name__}
    print(json.dumps(result, ensure_ascii=True))
