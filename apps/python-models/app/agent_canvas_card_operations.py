"""AgentGraph, Canvas, and saved Card operation definitions."""
# Entity: Tool Catalog
# Relationship: This file publishes the explicit grantable operation definitions, schemas, access modes, annotations, and injected scope for Card and topology capabilities.
#
# Entity: AgentGraph
# Relationship: Composes bounded Project-scoped AgentGraph inspection and optional shared-record operations without exposing prompts or controlling execution.
#
# Entity: Saved Cards
# Relationship: This file defines explicit operations for inspecting, creating, and revision-checking configuration changes to saved Cards without running them.
#
# Entity: Card Topology
# Relationship: This file defines the single-connection update operation for persisted orange or blue topology without executing agents.
# Entity: TaskGraphs
# Relationship: Describes scoped mission discovery, task status and retained outcomes on existing inspection tools.
#
# Entity: Hermes
# Relationship: Defines the Main-only agentgraph.recover operation over native Hermes Kanban task, worker, run, integrity and recovery handlers.

from __future__ import annotations

# Entity: CodeGraph
# Relationship: Publishes the Builder-only operation for the same Project category selection used by the graph configuration UI.

from app.application_operation_handlers import (
    agentgraph_inspect,
    agentgraph_recover,
    canvas_inspect_operation,
    codegraph_configure,
    canvas_upsert_wire_operation,
    card_create_operation,
    card_update_configuration_operation,
)
from app.python_models.operation_definition import OperationDefinition
from app.saved_canvas_tools import saved_canvas_operation_schema
from app.saved_card_operation_schema import saved_card_operation_schema


_MISSION_HELP = (
    "Use missions={} to discover Magnetic roots without a task ID. Filter by query (title or objective), "
    "agent (Card title, ID or profile), date (UTC YYYY-MM-DD), status (active, completed, blocked, partial, failed "
    "or native state), or rootTaskId. Use offset and limit for history. Follow native task IDs with "
    "taskResult={taskId,statusOnly:true} for progress or taskResult={taskId,commentId,offset} for paged Works, "
    "report and graph references. Never resend or delegate for a status check. "
)


def agentgraph_operation_definitions(
    external: frozenset[str],
) -> list[OperationDefinition]:
    from app.python_models.agentgraph_record_operations import record_operation_definitions
    return [
        *record_operation_definitions(),
        OperationDefinition(
            canonical_id="agentgraph.inspect",
            title="Inspect AgentGraph",
            description=(
                _MISSION_HELP + "Read a bounded, authenticated Project-scoped view of current PostgreSQL/AGE "
                "Card relationships plus exact run, lineage, and artifact observations. "
                "runId selects one exact Run; otherwise the authenticated conversation is "
                "selected. cardId filters its direct Runs. projectWide reads across the "
                "authenticated Project, before limits. No prompt or model input is returned."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "runId": {"type": "string"},
                    "cardId": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                    **{k: v for k, v in saved_canvas_operation_schema("canvas.inspect")["properties"].items()
                       if k in ("missions", "taskResult")},
                    "projectWide": {"type": "boolean", "default": False},
                },
                "required": [],
            },
            handler=agentgraph_inspect,
            available=True,
            publishers=external,
            access="read",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "conversationId",
            }),
        ),
        OperationDefinition(
            canonical_id="agentgraph.recover",
            title="Inspect or recover Magnetic tasks",
            description=(
                "Use canvas.inspect with missions or taskResult for mission discovery, dependencies and retained reports. "
                "This Main-granted recovery operation reads active workers (action=workers, rootTaskId), one task's "
                "diagnostics and run history (action=task, taskId), one run's process inspection (action=run, runId), "
                "or read-only board integrity (action=integrity). Explicit recovery actions are reclaim, unblock, promote, "
                "reassign (assignee), nudge, terminate (runId), and repair. Recovery actions call the same native Hermes "
                "Kanban handlers as the dashboard and require confirm=true. Reassign stays within the Magnetic mission's "
                "authorized worker roster. This never sets running, resets profiles or chats, removes history, grants another "
                "agent access, or exposes filesystem/shell paths. Re-read task after a mutation for current state."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["task", "workers", "run", "integrity",
                                 "reclaim", "unblock", "promote", "reassign",
                                 "nudge", "terminate", "repair"],
                    },
                    "taskId": {"type": "string", "pattern": "^t_[a-f0-9]{8}$"},
                    "rootTaskId": {"type": "string", "pattern": "^t_[a-f0-9]{8}$"},
                    "runId": {"type": "integer", "minimum": 1},
                    "assignee": {"type": "string", "minLength": 1, "maxLength": 64},
                    "reason": {"type": "string", "maxLength": 500},
                    "confirm": {"type": "boolean", "default": False},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            handler=agentgraph_recover,
            available=True,
            publishers=external,
            access="write",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": False,
                "openWorldHint": False,
            },
            dispatcher_context_arguments=frozenset({"projectId", "deckId"}),
        ),
    ]


def canvas_card_operation_definitions(
    external: frozenset[str],
) -> list[OperationDefinition]:
    return [
        OperationDefinition(
            canonical_id='codegraph.configure',
            title='Configure visible Code categories',
            description=('Read available category IDs and the current selection in this Project’s open graph view. '
                         'Pass enable to add only those IDs or disable to remove only those IDs. '
                         'When Code is on, enabling a category puts its code into the shared view for Main and the user. '
                         'Omit changes to read the user’s current selection and selected file references. '
                         'For a category change, pass selectionId from that read; a cleared or changed selection must be read again. '
                         'Code off means no selection changes; never override the user’s master switch. Reading source never changes selection. '
                         'Does not edit source, graph records, Cards, or any other layer. '
                         'No matching active view means no change.'),
            parameters_schema={'type': 'object', 'properties': {
                'projectId': {'type': 'string', 'minLength': 1},
                'enable': {'type': 'array', 'items': {'type': 'string'}},
                'disable': {'type': 'array', 'items': {'type': 'string'}},
                'selectionId': {'type': 'string'},
            }, 'additionalProperties': False},
            handler=codegraph_configure, available=True, publishers=external,
            access='write', namespace='main', grant_eligible=True,
            grant_profiles=frozenset({'builder'}),
            server_injected_arguments=frozenset({'projectId'}),
            dispatcher_context_arguments=frozenset({'projectId'}),
            annotations={'readOnlyHint': False, 'destructiveHint': False,
                         'idempotentHint': True, 'openWorldHint': False},
        ),
        OperationDefinition(
            canonical_id="canvas.inspect",
            title="Inspect the saved Canvas",
            description=(
                _MISSION_HELP + "Read the saved deck; optionally inspect one exact Card with its editable "
                "configuration, revisions and current IDD/catalog choices. Use taskResult with an exact "
                "taskId to reopen its original assignment and report, optionally selecting commentId and offset. "
                "A blocked Magnetic report is partial. Follow nextOffset to read the remaining text. "
                "The first Magnetic page includes graph nodes and edges. Reopen a contributing Work by its taskId. "
                "Set taskResult.statusOnly=true for current native task and attempt state with verified dependencies. "
                "Status reads omit result text and do not accept commentId or offset."
            ),
            parameters_schema=saved_canvas_operation_schema("canvas.inspect"),
            handler=canvas_inspect_operation,
            available=True,
            publishers=external,
            access="read",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            server_injected_arguments=frozenset({"projectId", "deckId"}),
            dispatcher_context_arguments=frozenset({"projectId", "deckId"}),
        ),
        OperationDefinition(
            canonical_id="card.create",
            title="Create a saved Card",
            description=(
                "Create one saved Card with explicit configuration and expected deck revision. "
                "Honor its requested Card profile. Does not run the Card or create wires."
            ),
            parameters_schema=saved_card_operation_schema("card.create"),
            handler=card_create_operation,
            available=True,
            publishers=external,
            access="write",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": False,
                "openWorldHint": False,
            },
            server_injected_arguments=frozenset({"projectId", "deckId"}),
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "_callerCardId",
            }),
        ),
        OperationDefinition(
            canonical_id="card.update_configuration",
            title="Update saved Card configuration",
            description=(
                "Update one exact saved Card using current deck and Card revision IDs. "
                "Preserve unspecified fields. Does not run the Card."
            ),
            parameters_schema=saved_card_operation_schema("card.update_configuration"),
            handler=card_update_configuration_operation,
            available=True,
            publishers=external,
            access="write",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            server_injected_arguments=frozenset({"projectId", "deckId"}),
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "_callerCardId",
            }),
        ),
        OperationDefinition(
            canonical_id="canvas.upsert_wire",
            title="Change a saved Canvas wire",
            description=(
                "Create/update/remove ONE saved canvas wire. Supported wire types only: "
                "'flow' and 'magentic_option'. Blue means worker availability to Magnetic and "
                "endpoint order has no runtime meaning. A wire is persisted visible "
                "configuration — it never runs agents."
            ),
            parameters_schema=saved_canvas_operation_schema("canvas.upsert_wire"),
            handler=canvas_upsert_wire_operation,
            available=True,
            publishers=external,
            access="write",
            namespace="main",
            grant_eligible=True,
            annotations={
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            server_injected_arguments=frozenset({"projectId", "deckId"}),
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "_callerCardId",
            }),
        ),
    ]
