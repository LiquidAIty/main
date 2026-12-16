"""Shared stack and public OAuth authentication with saved Project/profile grants."""

# Entity: Authentication
# Relationship: Verifies shared stack credentials and the established public Auth0 contract without issuing per-profile credentials.
# Entity: MCP Host
# Relationship: Supplies the MCP host's internal verifier, public OAuth resource contract, and saved request context.
# Entity: Projects
# Relationship: This file validates owner-scoped Project bindings from verified tokens and exposes their exact saved Card grants to MCP dispatch.
# Entity: Card Profiles
# Relationship: Resolves saved-profile grants and distinguishes an unreachable Card service from a rejected Project identity.
# Entity: Tool Catalog
# Relationship: This file validates the exact granted-tool set carried by authenticated external and graph-read principals.
# Entity: Public Project Operator
# Relationship: This file fixes the delegated public operator to Main's safe read ceiling and prevents caller-selected Card profiles, CodeGraph, trading, or mutations from crossing the OAuth boundary.

from __future__ import annotations

import asyncio
from contextvars import ContextVar, Token
import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request

from app import mcp_observability
from app.backend_operation_transport import (
    open_backend_request,
    validated_backend_origin,
)
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken


BACKEND = validated_backend_origin(
    os.environ.get("MAIN_BACKEND_URL", "http://127.0.0.1:4000")
)
HTTP_MCP_PATH = "/mcp"
PUBLIC_MCP_RESOURCE_URL = os.environ.get("MCP_PUBLIC_RESOURCE_URL", "").strip()
AUTH0_ISSUER_URL = os.environ.get("MCP_AUTH0_ISSUER_URL", "").strip()
AUTH0_AUDIENCE = os.environ.get("MCP_AUTH0_AUDIENCE", "").strip()
AUTH0_CLIENT_ID = os.environ.get("MCP_AUTH0_CLIENT_ID", "").strip()
AUTH0_REQUIRED_SCOPE = os.environ.get(
    "MCP_AUTH0_REQUIRED_SCOPE", "liquidaity.main"
).strip()
AUTH0_CLOCK_SKEW_SECONDS = 30
INTERNAL_MCP_SECRET = os.environ.get("LIQUIDAITY_INTERNAL_MCP_SECRET", "").strip()
INTERNAL_MCP_ISSUER = "liquidaity-runtime"
INTERNAL_MCP_AUDIENCE = "liquidaity-internal-mcp"
OAUTH_SCOPES = (
    "openid",
    "profile",
    "email",
    "offline_access",
    "liquidaity.main",
)
OAUTH_ENFORCED = os.environ.get("MCP_OAUTH_ENFORCED", "false").strip().lower() in {
    "1", "true", "yes", "on",
}
PUBLIC_OPERATOR_TOOL_CEILING = frozenset({
    "main.context",
    "project.retrieve",
    "canvas.inspect",
    "agentgraph.inspect",
    "agentgraph.read",
    "agentgraph.search",
    "documents.search",
    "documents.get_passage",
    "engraphis_recall_context",
    "engraphis_get_memory",
    "engraphis_read_entity",
    "graphiti.get_know",
    "graphiti.get_entity_knows",
    "graphiti.get_entity_edge",
    "graphiti.get_episode_entities",
    "graphiti.get_episodes",
    "graphiti.get_status",
    "graphiti.search_memory_facts",
    "graphiti.search_knows",
    "graphiti.search_nodes",
    "worldview.read",
})
_MAIN_CONTEXT_TIMEOUT_SECONDS = 30.0
PROJECT_CONTEXT_FIELDS = frozenset(
    {"projectId", "deckId", "conversationId", "callerCardId"}
)
# Additional restriction for the saved Builder's private ACP connection.
# It never authenticates a caller, grants a tool, or changes a public token.
TOOL_RESTRICTION = ContextVar("tool_restriction", default="")
RESEARCH_READS = frozenset({"engraphis_get_memory", "graphiti.get_know", "project.retrieve"})
PUBLICATION_TOOLS = RESEARCH_READS | {"creative_canvas.read", "creative_canvas.edit", "creative_canvas.write_content"}
PROJECT_CONTEXT_TOOLS_FIELD = "grantedTools"
PROJECT_CONTEXT_MAIN_ENTRY_FIELD = "mainEntryAuthorized"
_REQUESTED_HERMES_PROFILE: ContextVar[str] = ContextVar(
    "requested_card_profile", default="",
)
_REQUESTED_PROJECT_ID: ContextVar[str] = ContextVar(
    "requested_project_id", default="",
)
_REQUESTED_DECK_ID: ContextVar[str] = ContextVar(
    "requested_deck_id", default="",
)
_REQUESTED_CONVERSATION_ID: ContextVar[str] = ContextVar(
    "requested_conversation_id", default="",
)


def set_requested_card_profile(profile: str) -> Token[str]:
    return _REQUESTED_HERMES_PROFILE.set(str(profile or "").strip())


def reset_requested_card_profile(token: Token[str]) -> None:
    _REQUESTED_HERMES_PROFILE.reset(token)


def requested_card_profile() -> str:
    return _REQUESTED_HERMES_PROFILE.get()


def set_requested_project_id(project_id: str) -> Token[str]:
    return _REQUESTED_PROJECT_ID.set(str(project_id or "").strip())


def reset_requested_project_id(token: Token[str]) -> None:
    _REQUESTED_PROJECT_ID.reset(token)


def requested_project_id() -> str:
    return _REQUESTED_PROJECT_ID.get()


def set_requested_deck_id(deck_id: str) -> Token[str]:
    return _REQUESTED_DECK_ID.set(str(deck_id or "").strip())


def reset_requested_deck_id(token: Token[str]) -> None:
    _REQUESTED_DECK_ID.reset(token)


def requested_deck_id() -> str:
    return _REQUESTED_DECK_ID.get()


def set_requested_conversation_id(conversation_id: str) -> Token[str]:
    return _REQUESTED_CONVERSATION_ID.set(str(conversation_id or "").strip())


def reset_requested_conversation_id(token: Token[str]) -> None:
    _REQUESTED_CONVERSATION_ID.reset(token)


def requested_conversation_id() -> str:
    return _REQUESTED_CONVERSATION_ID.get()


def credential_trace_fields() -> dict[str, str]:
    access_token = get_access_token()
    if access_token is None:
        return {}
    subject = getattr(access_token, "subject", "")
    if not subject:
        claims = getattr(access_token, "claims", None)
        subject = claims.get("sub", "") if isinstance(claims, dict) else ""
    return {
        "subject_hash": mcp_observability.safe_hash(subject),
        "client_hash": mcp_observability.safe_hash(
            getattr(access_token, "client_id", ""),
        ),
    }


def access_token_available() -> bool:
    return get_access_token() is not None


def public_operator_tool_is_allowed(name: str, access: str | None) -> bool:
    """Return the immutable public OAuth ceiling; saved grants may only narrow it."""
    return access == "read" and name in PUBLIC_OPERATOR_TOOL_CEILING


@dataclass(frozen=True)
class OAuthConfig:
    resource_url: str
    issuer_url: str
    audience: str
    client_id: str
    required_scope: str


def oauth_config() -> OAuthConfig:
    issuer = AUTH0_ISSUER_URL.rstrip("/") + "/" if AUTH0_ISSUER_URL else ""
    config = OAuthConfig(
        resource_url=PUBLIC_MCP_RESOURCE_URL.rstrip("/"),
        issuer_url=issuer,
        audience=AUTH0_AUDIENCE.rstrip("/"),
        client_id=AUTH0_CLIENT_ID,
        required_scope=AUTH0_REQUIRED_SCOPE,
    )
    if not OAUTH_ENFORCED:
        if config.resource_url:
            raise RuntimeError("public_mcp_resource_requires_oauth")
        return config
    missing = [
        name
        for name, value in (
            ("MCP_PUBLIC_RESOURCE_URL", config.resource_url),
            ("MCP_AUTH0_ISSUER_URL", config.issuer_url),
            ("MCP_AUTH0_AUDIENCE", config.audience),
            ("MCP_AUTH0_CLIENT_ID", config.client_id),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"oauth_config_missing: {','.join(missing)}")
    if (
        not config.resource_url.startswith("https://")
        or not config.resource_url.endswith(HTTP_MCP_PATH)
    ):
        raise RuntimeError("oauth_resource_url_must_be_canonical_https_mcp")
    if config.audience != config.resource_url:
        raise RuntimeError("oauth_audience_must_equal_resource_url")
    if not config.issuer_url.startswith("https://"):
        raise RuntimeError("oauth_issuer_must_be_https")
    if config.required_scope not in OAUTH_SCOPES:
        raise RuntimeError("oauth_required_scope_not_supported")
    return config


def validated_principal_tool_names(value: Any) -> frozenset[str] | None:
    """Validate one exact normalized tool-name set from a signed principal."""
    if not isinstance(value, list):
        return None
    if any(
        not isinstance(item, str) or not item.strip() or item != item.strip()
        for item in value
    ):
        return None
    if len(value) != len(set(value)):
        return None
    return frozenset(value)


def _validated_project_context(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not PROJECT_CONTEXT_FIELDS.issubset(value):
        return None
    granted_tools = validated_principal_tool_names(
        value.get(PROJECT_CONTEXT_TOOLS_FIELD)
    )
    if granted_tools is None:
        return None
    return {
        **{field: str(value[field]) for field in PROJECT_CONTEXT_FIELDS},
        PROJECT_CONTEXT_TOOLS_FIELD: sorted(granted_tools),
        PROJECT_CONTEXT_MAIN_ENTRY_FIELD: (
            value.get(PROJECT_CONTEXT_MAIN_ENTRY_FIELD) is True
        ),
    }


def authenticated_project_context() -> dict[str, Any] | None:
    access_token = get_access_token()
    if access_token is None:
        return None
    claims = getattr(access_token, "claims", None)
    context = claims.get("project") if isinstance(claims, dict) else None
    verified = _validated_project_context(context)
    restriction = TOOL_RESTRICTION.get()
    if not restriction or verified is None:
        return verified
    principal = internal_mcp_principal() or {}
    if principal.get("kind") != "card-runtime":
        return None
    if restriction == "reads":
        allowed = RESEARCH_READS
    elif restriction == "publication" and principal.get("profile") == verified["callerCardId"] == "builder":
        allowed = PUBLICATION_TOOLS
    else:
        return None
    return {**verified, PROJECT_CONTEXT_MAIN_ENTRY_FIELD: False,
            PROJECT_CONTEXT_TOOLS_FIELD: sorted(allowed.intersection(verified[PROJECT_CONTEXT_TOOLS_FIELD]))}


def internal_mcp_principal() -> dict[str, Any] | None:
    access_token = get_access_token()
    claims = getattr(access_token, "claims", None) if access_token is not None else None
    principal = claims.get("internal") if isinstance(claims, dict) else None
    return dict(principal) if isinstance(principal, dict) else None


def _resolve_external_project_context_sync(
    issuer: str,
    subject: str,
) -> dict[str, Any] | None:
    try:
        headers = {"Content-Type": "application/json"}
        if INTERNAL_MCP_SECRET:
            headers["X-LiquidAIty-Internal-MCP-Secret"] = INTERNAL_MCP_SECRET
        request = Request(
            f"{BACKEND}/api/mcp/context",
            data=json.dumps({
                "issuer": issuer,
                "subject": subject,
                "projectId": requested_project_id(),
            }).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with open_backend_request(
            request,
            timeout_seconds=_MAIN_CONTEXT_TIMEOUT_SECONDS,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TypeError, ValueError):
        return None
    context = (
        payload.get("context")
        if isinstance(payload, dict) and payload.get("ok") is True
        else None
    )
    return _validated_project_context(context)


class CardContextUnavailable(RuntimeError):
    """The saved grants could not be checked. No request authority is available."""


def _resolve_internal_card_context_sync(principal: dict[str, Any]) -> dict[str, Any] | None:
    try:
        request = Request(
            f"{BACKEND}/api/mcp/card-context",
            data=json.dumps({
                "ownerUserId": principal["ownerUserId"],
                "projectId": principal["projectId"],
                "deckId": principal["deckId"],
                "profile": principal["profile"],
                "conversationId": requested_conversation_id(),
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-LiquidAIty-Internal-MCP-Secret": INTERNAL_MCP_SECRET,
            },
            method="POST",
        )
        with open_backend_request(
            request,
            timeout_seconds=_MAIN_CONTEXT_TIMEOUT_SECONDS,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code in (408, 429) or 500 <= error.code < 600:
            raise CardContextUnavailable() from error
        return None
    except (URLError, TimeoutError, ConnectionError) as error:
        raise CardContextUnavailable() from error
    except (TypeError, ValueError):
        return None
    context = (
        payload.get("context")
        if isinstance(payload, dict) and payload.get("ok") is True
        else None
    )
    return _validated_project_context(context)


def _decode_internal_claims(token: str) -> dict[str, Any]:
    import jwt

    if len(INTERNAL_MCP_SECRET) < 32:
        raise jwt.InvalidTokenError("Internal MCP secret unavailable")
    return jwt.decode(
        token, INTERNAL_MCP_SECRET, algorithms=["HS256"], audience=INTERNAL_MCP_AUDIENCE,
        issuer=INTERNAL_MCP_ISSUER, options={"require": ["iat", "sub", "principal"], "verify_exp": False},
    )


def _is_project_runtime_principal(principal: Any) -> bool:
    return (isinstance(principal, dict)
            and set(principal) == {"kind", "ownerUserId", "projectId", "deckId"}
            and principal["kind"] == "project-runtime"
            and all(isinstance(principal[field], str) and principal[field] and principal[field] == principal[field].strip()
                    for field in ("ownerUserId", "projectId", "deckId")))


def verify_project_runtime_bearer(authorization: str) -> dict[str, Any] | None:
    """Resolve the signed stack scope without a Card tool dispatch or backend request."""
    import jwt

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        claims = _decode_internal_claims(token)
    except jwt.InvalidTokenError:
        return None
    principal = claims.get("principal")
    if claims.get("sub") == "project-runtime" and _is_project_runtime_principal(principal):
        return principal
    return None


class McpTokenVerifier:
    """Verify one stack credential, then resolve the requesting saved Card's grants."""

    def __init__(self, config: OAuthConfig | None = None, jwk_client: Any | None = None):
        from jwt import PyJWKClient

        self.config = config or oauth_config()
        self.jwk_client = jwk_client or (PyJWKClient(
            f"{self.config.issuer_url}.well-known/jwks.json"
        ) if self.config.issuer_url else None)

    def _principal_context(self, subject: str) -> dict[str, Any] | None:
        return _resolve_external_project_context_sync(self.config.issuer_url, subject)

    def _verify_sync(self, token: str) -> AccessToken | None:
        import jwt

        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") == "HS256":
                claims = _decode_internal_claims(token)
                principal = claims.get("principal")
                if not isinstance(principal, dict) or principal.get("kind") not in {
                    "catalog-reader", "graph-read", "project-runtime",
                }:
                    return None
                if principal.get("kind") == "graph-read":
                    required = ("projectId", "deckId", "callerCardId")
                    if any(
                        not str(principal.get(field) or "").strip()
                        for field in required
                    ):
                        return None
                    if validated_principal_tool_names(
                        principal.get("grantedTools")
                    ) is None:
                        return None
                card_context = None
                request_principal = principal
                if principal.get("kind") == "project-runtime":
                    if not _is_project_runtime_principal(principal):
                        return None
                    profile = requested_card_profile()
                    if not profile or profile == "__invalid__":
                        return None
                    if (requested_project_id() and requested_project_id() != principal["projectId"]
                        or requested_deck_id() and requested_deck_id() != principal["deckId"]):
                        return None
                    # Profile is request context, never credential identity. The existing
                    # backend resolves it inside the signed Project and re-reads saved grants.
                    request_principal = {**principal, "kind": "card-runtime", "profile": profile}
                    card_context = _resolve_internal_card_context_sync(request_principal)
                    if card_context is None:
                        return None
                access_token = AccessToken(
                    token=token,
                    client_id="liquidaity-internal-runtime",
                    scopes=[],
                    expires_at=None,
                )
                object.__setattr__(access_token, "subject", str(claims["sub"]))
                object.__setattr__(
                    access_token,
                    "claims",
                    {
                        **claims,
                        "internal": request_principal,
                        **({"project": card_context} if card_context is not None else {}),
                    },
                )
                return access_token
            if not OAUTH_ENFORCED or self.jwk_client is None:
                return None
            if header.get("alg") != "RS256":
                return None
            signing_key = self.jwk_client.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=["RS256"],
                audience=self.config.audience,
                issuer=self.config.issuer_url,
                options={"require": ["exp", "iat", "sub"]},
                leeway=AUTH0_CLOCK_SKEW_SECONDS,
            )
            client_id = str(
                claims.get("azp") or claims.get("client_id") or ""
            ).strip()
            raw_scope = claims.get("scope") or ""
            scopes = (
                raw_scope.split()
                if isinstance(raw_scope, str)
                else [str(value) for value in raw_scope]
            )
            if client_id != self.config.client_id:
                return None
            if self.config.required_scope not in scopes:
                return None
            subject = str(claims.get("sub") or "").strip()
            if not subject:
                return None
            # Project context is optional enrichment after the OAuth/JWT
            # contract has already been verified. A transient backend lookup
            # failure must not turn a valid access token into an invalid one;
            # context-dependent tools fail closed when no binding is present.
            try:
                context = self._principal_context(subject)
            except Exception:
                context = None
            access_token = AccessToken(
                token=token,
                client_id=client_id,
                scopes=scopes,
                expires_at=int(claims["exp"]),
                resource=self.config.resource_url,
            )
            object.__setattr__(access_token, "subject", subject)
            # Only the server's own lookup can establish internal and Project authority.
            verified_claims = {k: v for k, v in claims.items() if k not in {"internal", "project"}}
            if context is not None:
                verified_claims["project"] = context
            object.__setattr__(access_token, "claims", verified_claims)
            return access_token
        except CardContextUnavailable:
            raise
        except Exception:
            return None

    async def verify_token(self, token: str) -> AccessToken | None:
        return await asyncio.to_thread(self._verify_sync, token)
