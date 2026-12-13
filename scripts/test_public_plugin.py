"""Public plugin distribution contract using disposable release inputs."""
# Entity: Public Project Operator
# Relationship: Verifies the packaged research skill, listing, review scenarios, OAuth binding and exclusion of private release inputs.

from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = spec_from_file_location("public_package", ROOT / "scripts/package-public-plugin.py")
packager = module_from_spec(SPEC)
SPEC.loader.exec_module(packager)


@pytest.fixture
def release(tmp_path):
    (tmp_path / "package.json").write_text('{"version":"1.2.3"}', encoding="utf-8")
    for name in ("client/public/project-home-active.svg", "deploy/oci/skills/project-research/SKILL.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    env = {
        "MCP_PUBLIC_RESOURCE_URL": "https://project.example/mcp",
        "MCP_AUTH0_AUDIENCE": "https://project.example/mcp",
        "MCP_AUTH0_ISSUER_URL": "https://identity.example/",
        "MCP_AUTH0_CLIENT_ID": "review-client",
        "MCP_AUTH0_CLIENT_SECRET": "private-sentinel",
        "LIQUIDAITY_INTERNAL_MCP_SECRET": "private-sentinel",
    }
    with patch.dict("os.environ", env, clear=True):
        yield tmp_path


def test_openai_package_is_self_contained_and_repeatable(release):
    output = packager.build(release)
    original = output.read_bytes()
    with ZipFile(output) as archive:
        skill = "skills/project-research/SKILL.md"
        assert sorted(archive.namelist()) == ["assets/project.svg", "mcp.json", "plugin.json", skill]
        assert all(b"private-sentinel" not in archive.read(k) for k in archive.namelist())
        plugin = json.loads(archive.read("plugin.json"))
        assert plugin["version"] == "1.2.3"
        ext = plugin["extensions"]["com.openai"]
        info = ext["interface"]
        for field, limit in (("shortDescription", 30), ("displayName", 30), ("developerName", 80), ("longDescription", 4000)):
            assert 0 < len(info[field]) <= limit
        assert info["category"] and len(set(info["defaultPrompt"])) == 3
        assert all(len(prompt) <= 128 for prompt in info["defaultPrompt"])
        assert info["logo"] == info["composerIcon"] == "./assets/project.svg"
        icon = ElementTree.fromstring(archive.read("assets/project.svg"))
        assert int(icon.get("width")) == int(icon.get("height")) >= 48
        guide = archive.read(skill).decode("utf-8")
        assert guide.startswith("---\nname: project-research\n")
        assert all(name in guide for name in ("main.context", "main.team", "main.message", "main.receipt"))
        review = ext["review"]
        assert [len(review["test_cases"][key]) for key in ("positive","negative")] == [5, 3]
        assert review["commerce"] is False
        assert "test_credentials" not in review and "reviewer_instructions" not in review
        assert "demo_recording_url" not in review
        config = json.loads(archive.read("mcp.json"))
        server, = config["mcpServers"].values()
        assert server["type"] == "streamable-http" and "headers" not in server
        assert server["url"] == "https://project.example/mcp"
        assert server["extensions"]["com.openai"]["auth"] == {
            "type": "oauth", "client": {"mode": "provided", "clientId": "review-client"},
            "tokenUrl": "https://identity.example/oauth/token",
            "authorizationUrl": "https://identity.example/authorize",
        }
    assert packager.build(release).read_bytes() == original


def test_only_public_listing_fields_can_enter_the_zip(release):
    listing = {key: "https://project.example/" + key.lower() for key in (
        "websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL", "demo_recording_url")}
    listing["developerName"] = "Example Review Publisher"
    with ZipFile(packager.build(release, listing)) as archive:
        ext = json.loads(archive.read("plugin.json"))["extensions"]["com.openai"]
        assert ext["review"]["demo_recording_url"] == listing["demo_recording_url"]
        assert "demo_recording_url" not in ext["interface"]
        assert ext["interface"]["developerName"] == listing["developerName"]
        assert ext["interface"]["supportURL"] == listing["supportURL"]
    for invalid in ({"test_credentials": "private-sentinel"}, {"websiteURL": "http://project.example"},
                    {"privacyPolicyURL": "https://name:password@project.example"},
                    {"supportURL": "https://project.example/?token=private-sentinel"},
                    {"developerName": " "}, {"termsOfServiceURL": "https://127.0.0.1/terms"}):
        with pytest.raises(ValueError):
            packager.build(release, {**listing, **invalid})


@pytest.mark.parametrize("key, value", [
    ("MCP_PUBLIC_RESOURCE_URL", "https://name:password@project.example/mcp"),
    ("MCP_PUBLIC_RESOURCE_URL", "http://project.example/mcp"),
    ("MCP_AUTH0_ISSUER_URL", "https://project.example?secret=private-sentinel"),
    ("MCP_AUTH0_AUDIENCE", "https://other.example/mcp"),
    ("MCP_AUTH0_CLIENT_ID", ""),
])
def test_rejected_inputs_leave_last_good_draft_untouched(release, monkeypatch, key, value):
    archive = packager.build(release)
    saved = archive.read_bytes()
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        packager.build(release)
    assert archive.read_bytes() == saved
