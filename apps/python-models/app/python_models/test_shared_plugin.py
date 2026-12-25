"""Authenticated public tool projection and the independent, optional local provider."""
# Entity: Public Project Operator
# Relationship: Tests that public research cannot select private records, privileged configuration or alternate targets.
# Entity: MCP Host
# Relationship: Checks disabled, missing, read-only, revoked and Builder-managed CodeForest capabilities on the shared endpoint.
import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4
import pytest
from app import mcp_auth, mcp_codeforest as gate, mcp_public, mcp_request_dispatch as dispatch


@pytest.fixture
def access(tmp_path, monkeypatch):
    token = SimpleNamespace(subject="fixture", claims={"iss":"https://issuer.example/", "sub":"fixture"},
                            client_id="client", resource="https://example.org/mcp", scopes=["liquidaity.main"])
    for k, v in {"OAUTH_ENFORCED":True, "AUTH0_CLIENT_ID":token.client_id, "AUTH0_ISSUER_URL":token.claims["iss"],
                 "AUTH0_REQUIRED_SCOPE":"liquidaity.main","PUBLIC_MCP_RESOURCE_URL":token.resource}.items():
        monkeypatch.setattr(mcp_auth,k,v)
    monkeypatch.setattr(mcp_auth,"get_access_token",lambda: token)
    monkeypatch.setattr(mcp_auth,"authenticated_project_context",lambda: {"projectId":"project","mainEntryAuthorized":True})
    monkeypatch.setattr(gate,"DIRECTORY",tmp_path)
    rid = str(uuid4())
    row = dict(enabled=True,repositoryId=rid,permissions=["metadata.read"],management="independent",projectId="project")
    def enable():
        (tmp_path/"access.json").write_text(json.dumps({"version":1,"enabled":True,"accounts":{gate.actor():[row]}}))
    return row,enable


def test_external_visibility_and_revocation(access, monkeypatch):
    row,enable = access
    async def discovered(rid):
        return set(gate.CONTRACT)
    calls=[]
    async def invoke(rid,op,args,timeout):
        calls.append((rid,op))
        return {"repositoryId":rid}
    monkeypatch.setattr(gate,"discover",discovered)
    monkeypatch.setattr(gate,"_invoke",invoke)
    args={"repositoryId":row["repositoryId"]}
    async def check():
        async def names():
            return {t.name for t in await gate.tools()}
        assert await names()=={"connection_status"}
        assert (await dispatch.dispatch_tool("codeforest_repository_status",args)).is_error
        enable()
        assert await names()=={"connection_status","codeforest_repository_status"}
        assert (await dispatch.dispatch_tool("codeforest_read_source",args)).is_error
        assert (await dispatch.dispatch_tool("codeforest_repository_status",{**args,"url":"http://elsewhere"})).is_error
        assert (await dispatch.dispatch_tool("codeforest_repository_status",{"repositoryId":str(uuid4())})).is_error
        assert not calls
        assert not (await dispatch.dispatch_tool("codeforest_repository_status",args)).is_error
        row["permissions"] += ["coding.read","coding.submit","graph.focus","proposal.write","verification.run","verification.read"]
        enable()
        assert "coder_message" in await names()
        assert not {"codeforest_run_verification","coder_cancel_work","codeforest_propose","codeforest_show_files"} & await names()
        for name in ["codeforest_run_verification","coder_cancel_work","codeforest_propose","codeforest_show_files"]:
            assert (await dispatch.dispatch_tool(name,args)).is_error
        row["management"]="builder"
        enable()
        assert "coder_message" not in await names()
        row["projectId"]="other"
        enable()
        assert await names()=={"connection_status"}
        row.update(enabled=False,projectId="project")
        enable()
        assert (await dispatch.dispatch_tool("codeforest_repository_status",args)).is_error
        assert calls==[(args["repositoryId"],"repository_status")]
    asyncio.run(check())


def test_partial_installation(access,monkeypatch):
    row,enable=access
    enable()
    async def run():
        assert [t.name for t in await gate.tools()]==["connection_status"]
        result=await gate.dispatch("connection_status",{})
        assert result.structured_content["liquidaity"]["available"]
        assert not result.structured_content["codeforest"]["repositories"][0]["available"]
        monkeypatch.setattr(mcp_auth,"authenticated_project_context",lambda:None)
        assert (await gate.dispatch("connection_status",{})).is_error
        row.pop("projectId")
        enable()
        assert not (await gate.dispatch("connection_status",{})).structured_content["liquidaity"]["available"]
        monkeypatch.setattr(mcp_auth,"internal_mcp_principal",lambda:{"kind":"card-runtime"})
        assert not await gate.tools()
    asyncio.run(run())


def test_external_data_and_selectors():
    assert not mcp_public.accepts("canvas.inspect", {"includeCatalog":True})
    assert not mcp_public.accepts("agentgraph.inspect", {"taskResult":{"taskId":"t","offset":20}})
    for t in ["CODE","SOURCE","WORK","PASSAGE","ENTITY_WORKS"]:
        assert not mcp_public.accepts("project.retrieve", {"reference":{"type":t,"id":"file"}})
    assert mcp_public.accepts("project.retrieve", {"reference":{"type":"KNOW","id":"valid"}})
    data=mcp_public.project("canvas.inspect",{"cards":[{"title":"Main","runtime":{"secret":"private"}}],
        "wires":[],"selectedCard":{"prompt":"private"},"projectCodeFolder":"private"})
    assert "private" not in json.dumps(data)
    data=mcp_public.project("project.retrieve",{"results":[{"type":"PASSAGE","content":"private"},{"type":"KNOW","file":"private","id":"1"}]})
    assert data["results"]==[{"type":"KNOW","id":"1"}]
    assert not mcp_auth.PUBLIC_OPERATOR_TOOL_CEILING.intersection({"codegraph.configure","worker.read","cbm.search_code","documents.get_passage","card.create","engraphis_execute_read"})


def test_coding_identity_is_bound_to_the_authenticated_connector(access, monkeypatch):
    import hashlib
    import hmac
    row, enable = access
    row.update(validAfter=1, permissions=["metadata.read", "coding.read", "coding.submit"])
    mcp_auth.get_access_token().claims["iat"] = 2
    enable()
    rid = row["repositoryId"]
    key = b"test-secret-" * 4
    (gate.DIRECTORY / "control.key").write_bytes(key)
    body = b'{"method":"tools/call"}'
    headers = gate._caller_headers(rid, body)
    scope = headers["X-CodeForest-Scope"]
    assert scope.startswith(gate.actor() + ":") and scope.endswith(":1")
    assert headers["X-CodeForest-Proof"] == hmac.new(key, (rid+"\n"+scope+"\n").encode()+body, hashlib.sha256).hexdigest()
    assert gate._caller_headers(rid,b"other")["X-CodeForest-Proof"] != headers["X-CodeForest-Proof"]
    with pytest.raises(ValueError):
        gate._caller_headers(str(uuid4()), body)
    args = dict(repositoryId=rid, coderId="codex", threadId=str(uuid4()), requestId=str(uuid4()),
                expectedHead="a"*40, expectedBranch="main", prompt="What changed?", approved=True, mode="message")
    for invalid in ({"trusted":True}, {"account":"fake"}, {"mode":"unknown"}, {"files":["test.ts"]}, {"approved":False}):
        result = asyncio.run(gate.dispatch("coder_message", {**args, **invalid}))
        assert result.is_error
    assert "trust" not in gate.NAMES
    assert gate.NAMES["coder_goal"] == "author_goal"
    assert set(gate.CONTRACT["submit_prompt"]["inputSchema"]["properties"]["coderId"]["enum"]) == {"codex", "deepseek"}
    assert gate.CONTRACT["author_goal"]["inputSchema"]["properties"]["coderId"]["const"] == "deepseek"
    assert len(gate.NAMES) == 16
    row.update(enabled=False)
    enable()
    with pytest.raises(ValueError):
        gate._caller_headers(rid, body)
