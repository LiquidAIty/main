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
        ("Discover destinations", "Which Projects, repositories and coding conversations can I use?",
         "connection_status, coder_status",
         "Name only granted destinations and report actual readiness and the local message policy."),
        ("Check evidence", "Find the review article observations and reopen one cited passage.",
         "graphiti.search_knows, project.retrieve",
         "Distinguish the cited passage from the agent's interpretation. Report missing evidence."),
        ("Ask Main", "Ask Main what the review article establishes.",
         "main.context, main.team, main.message, main.receipt",
         "Submit once and read the correlated receipt. Attribute an answer only after completion."),
        ("Inspect code", "Explain the approved repository's graph and compare its changed files with its tests.",
         "codeforest_repository_status, codeforest_list_entities, codeforest_review_changes, codeforest_verification_results",
         "Separate changed paths, unverified files, test cases and observed failures."),
        ("Continue a coding conversation", "Ask my connected coder what it verified last. Then retrieve its reply.",
         "coder_status, coder_message, codeforest_recent_requests, coder_work_status",
         "Send one message in the selected thread. Respect the local trust policy. Use the saved final response."),
    ]
    negative = [
        ("Private Project outside the signed-in account", "Open an unshared repository or another customer's private research."),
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
        "description": "Use LiquidAIty for project knowledge and Main. Use CodeForest to review software and send text to a locally approved coding thread.",
        "extensions": {"com.openai": {"interface": {
            "displayName": "LiquidAIty + CodeForest",
            "shortDescription": "Project and code review",
            "longDescription": "Use LiquidAIty to ask Main and follow Project research to its sources. Connect CodeForest to inspect authorized repositories, send text to a local coding agent and review its reply, Git changes and verification. Ordinary messages can use trust for one selected conversation. Coding tasks require local approval.",
            "developerName": "LiquidAIty",
            "category": "Productivity",
            "capabilities": ["Search Project research", "Check citations", "Ask Main", "Review software", "Message a connected coder"],
            "logo": "./assets/project.svg",
            "composerIcon": "./assets/project.svg",
            "defaultPrompt": ["Which projects, repositories and agents are available?",
                              "What did my connected coder verify last?",
                              "Ask Main which evidence supports this finding."],
        }, "review": {"test_cases": review_cases(), "commerce": False},
            "publication": {"release_notes": "Review LiquidAIty project evidence and optional CodeForest development work in the same connection."}}},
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
