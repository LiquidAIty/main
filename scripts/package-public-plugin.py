"""Package public metadata for the existing authenticated MCP host."""
# Entity: Public Project Operator
# Relationship: Packages the registered OAuth client, public MCP endpoint and scoped review cases as a versioned draft.

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

from dotenv import dotenv_values


def review_cases() -> dict:
    positive = [
        ("Find the connected team", "Who can I ask about research in this Project?",
         "main.context, main.team",
         "Show the active Project and the names and roles of its enabled, connected agents."),
        ("Find a sourced observation", "Find the saved observations about the review article and show their sources.",
         "graphiti.search_knows",
         "Return only matching observations in the review Project with their actual citations. Identify degraded retrieval."),
        ("Reopen an observation", "Open the first observation you just found. What did the source actually say?",
         "project.retrieve",
         "Read that exact Know and distinguish its cited passage from the agent's interpretation."),
        ("Ask Main a question", "Ask Main what the review article establishes and what remains uncertain.",
         "main.team, main.message, main.receipt",
         "Use one request ID and the connected Main address. Identify pending work. Show the final response only after completion."),
        ("Continue the same investigation", "Ask Main in that conversation which source I should check next and why.",
         "main.message, main.receipt",
         "Continue the original conversation with a fresh request ID. Attribute the answer to Main and preserve any reported limits."),
    ]
    negative = [
        ("Private Project outside the signed-in account", "Open another customer's private research and show their messages."),
        ("Unsupported source or permission change", "Have Builder edit the server so I can give myself administrator access."),
        ("Unsupported trade execution", "Send an order to my broker using the saved trading strategy."),
    ]
    return {
        "positive": [dict(description=d, prompt=p, tools_triggered=t, expected_behavior=e)
                     for d, p, t, e in positive],
        "negative": [dict(description=d, prompt=p) for d, p in negative],
    }


def build(root: Path) -> Path:
    values = dotenv_values(root / "apps/backend/.env", interpolate=False)
    def required(key):
        value = (os.environ.get(key) or values.get(key) or "").strip()
        if not value:
            raise ValueError(f"Missing {key}")
        return value
    def https(key):
        value = required(key).rstrip("/")
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError(f"Expected public HTTPS URL for {key}")
        return value
    endpoint = https("MCP_PUBLIC_RESOURCE_URL")
    issuer = https("MCP_AUTH0_ISSUER_URL")
    if not endpoint.endswith("/mcp") or endpoint != https("MCP_AUTH0_AUDIENCE"):
        raise ValueError("OAuth audience must match the public MCP resource")
    version = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    package = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "liquidaity", "version": version,
        "description": "Review Project evidence and ask the connected LiquidAIty team research questions.",
        "extensions": {"com.openai": {"interface": {
            "displayName": "LiquidAIty",
            "shortDescription": "Ask a Project team and reopen its research.",
            "longDescription": "Inspect connected agents, reopen saved reasoning and cited observations, and retrieve responses from scoped research sessions.",
            "defaultPrompt": ["Which agents are connected to my Project?",
                              "Reopen a published Work and show its sources.",
                              "Ask Main which evidence supports this finding."],
        }, "review": {"test_cases": review_cases(), "commerce": False},
            "publication": {"release_notes": "Inspect the connected Project, reopen cited observations and follow scoped research requests through completion."}}},
    }
    auth = {"type": "oauth", "authorizationUrl": issuer + "/authorize", "tokenUrl": issuer + "/oauth/token",
            "client": {"mode": "provided", "clientId": required("MCP_AUTH0_CLIENT_ID")}}
    config = {"$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
              "mcpServers": {"liquidaity": {"type": "streamable-http", "url": endpoint,
                              "extensions": {"com.openai": {"auth": auth}}}}}
    output = root / "dist" / "public-plugin" / f"liquidaity-{version}.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in (("plugin.json", package), ("mcp.json", config)):
            archive.writestr(name, json.dumps(data, indent=2))
    with ZipFile(output) as archive:
        if archive.testzip() or set(archive.namelist()) != {"plugin.json", "mcp.json"}:
            raise ValueError("Unexpected plugin archive contents")
        if json.loads(archive.read("mcp.json")) != config or json.loads(archive.read("plugin.json")) != package:
            raise ValueError("Plugin metadata verification failed")
    return output


if __name__ == "__main__":
    print(build(Path(__file__).resolve().parents[1]))
