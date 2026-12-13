"""Build the OpenAI research plugin ZIP for the existing authenticated MCP host."""
# Entity: Public Project Operator
# Relationship: Packages the research skill, Project mark, public listing, scoped review cases and registered OAuth connection into a verified, repeatable ZIP.

from __future__ import annotations

from argparse import ArgumentParser
from ipaddress import ip_address
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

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


def public_url(key: str, value: str) -> str:
    parsed = urlsplit(value)
    hostname = (parsed.hostname or "").rstrip(".").lower()
    if (parsed.scheme != "https" or not hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment or "\\" in value
            or any(ch.isspace() for ch in value) or hostname == "localhost" or hostname.endswith(".localhost")):
        raise ValueError(f"Expected a public HTTPS URL without credentials or parameters for {key}")
    try:
        address = ip_address(hostname)
    except ValueError:
        if "." not in hostname:
            raise ValueError(f"Expected a public hostname for {key}") from None
    else:
        if not address.is_global:
            raise ValueError(f"Expected a public address for {key}")
    return value


def build(root: Path, listing: dict | None = None) -> Path:
    values = dotenv_values(root / "apps/backend/.env", interpolate=False)
    def required(key):
        value = (os.environ.get(key) or values.get(key) or "").strip()
        if not value:
            raise ValueError(f"Missing {key}")
        return value
    def https(key):
        return public_url(key, required(key).rstrip("/"))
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
            "shortDescription": "Ask your Project team",
            "longDescription": "Ask Main or a connected specialist about your Project. Reopen research, check original citations and follow a research request to its recorded answer. Only evidence available to the connected account and agent can be used.",
            "developerName": "LiquidAIty",
            "category": "Productivity",
            "capabilities": ["Search Project research", "Check citations", "Ask a connected agent", "Retrieve replies"],
            "logo": "./assets/project.svg",
            "composerIcon": "./assets/project.svg",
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
    extension = package["extensions"]["com.openai"]
    if listing is not None:
        fields = {"websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"}
        if not isinstance(listing, dict) or set(listing) != fields | {"developerName", "demo_recording_url"}:
            raise ValueError("Listing requires the publisher, four listing URLs and demo recording URL only")
        for key, value in listing.items():
            limit = 80 if key == "developerName" else 1024
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"Invalid public listing field {key}")
            if key == "developerName":
                extension["interface"][key] = value.strip()
            elif key == "demo_recording_url":
                extension["review"][key] = public_url(key, value)
            else:
                extension["interface"][key] = public_url(key, value)

    # Reuse the Joomla login mark at a listing-size viewport. Keep the
    # original viewBox and artwork, and never edit the installed asset.
    icon = (root / "client/public/project-home-active.svg").read_text(encoding="utf-8")
    if 'width="32" height="32" viewBox="0 0 32 32"' not in icon:
        raise ValueError("Review the Project mark dimensions before packaging")
    icon = icon.replace('width="32" height="32"', 'width="128" height="128"', 1)
    skill = "skills/project-research/SKILL.md"
    files = {
        "plugin.json": json.dumps(package, indent=2),
        "mcp.json": json.dumps(config, indent=2),
        "assets/project.svg": icon,
        skill: (root / "deploy/oci" / skill).read_text(encoding="utf-8"),
    }
    output = root / "dist" / "public-plugin" / f"liquidaity-{version}.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        draft = Path(folder) / output.name
        with ZipFile(draft, "w") as archive:
            for name, content in files.items():
                archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
        with ZipFile(draft) as archive:
            if (archive.testzip() or archive.namelist() != list(files)
                    or any(archive.read(name) != content.encode() for name, content in files.items())):
                raise ValueError("Plugin archive verification failed")
        draft.replace(output)
    return output


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--listing", type=Path, help="Approved public publisher name, listing URLs and demo URL as JSON")
    args = parser.parse_args()
    listing = json.loads(args.listing.read_text(encoding="utf-8")) if args.listing else None
    if args.listing and not isinstance(listing, dict):
        parser.error("Expected an object for the public listing")
    print(build(Path(__file__).resolve().parents[1], listing))
