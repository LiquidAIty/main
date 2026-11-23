# Entity: Worker Records
# Relationship: Publishes scoped record reads and revision writes through the existing application catalog.

import asyncio

from app.python_models.operation_definition import OperationDefinition
from app.python_models.worker_records import read_worker_record, write_worker_record


async def _read(recordId, ownerCardId=None, version=None, *, projectId, deckId, _callerCardId):
    return await asyncio.to_thread(read_worker_record, projectId, deckId, _callerCardId, recordId,
                                   owner_card=ownerCardId, version=version)


async def _write(workflowId, recordType, status, payload, recordId=None, previousVersion=None,
                 sourceCardId=None, sourceRecordId=None, sourceVersion=None,
                 *, projectId, deckId, _callerCardId, _sourceExecution):
    return await asyncio.to_thread(write_worker_record, projectId, deckId, _callerCardId, _sourceExecution,
                                   workflowId, recordType, status, payload,
                                   record=recordId, previous_version=previousVersion, source_card=sourceCardId,
                                   source_record=sourceRecordId, source_version=sourceVersion)


def worker_record_operation_definitions():
    identifier = {"type": "string", "format": "uuid"}
    card = {"type": "string", "minLength": 1, "maxLength": 256}
    version = {"type": "integer", "minimum": 1}
    schemas = [
        ("read", _read, "Read an exact worker record", "Read a scoped record version owned by a saved worker on the same blue roster.",
         {"recordId": identifier, "ownerCardId": card, "version": version}, ["recordId"]),
        ("write", _write, "Save a worker contribution", "Save work under your own saved Card. Corrections append a version. An upstream link requires its exact Card, record and version.",
         {"workflowId": identifier, "recordType": {"type": "string", "minLength": 1, "maxLength": 80},
          "status": {"type": "string", "enum": ["working", "completed", "failed"]}, "payload": {"type": "object"},
          "recordId": identifier, "previousVersion": version, "sourceCardId": card,
          "sourceRecordId": identifier, "sourceVersion": version},
         ["workflowId", "recordType", "status", "payload"]),
    ]
    return [OperationDefinition(canonical_id=f"worker.{name}", title=title, description=description,
        parameters_schema={"type": "object", "properties": fields, "required": required, "additionalProperties": False},
        output_schema={"type": "object"}, handler=handler, available=True, publishers=frozenset({"internal-plugin"}),
        namespace="worker", access=name, grant_eligible=True, external_source_id="python_runtime",
        annotations={"readOnlyHint": name == "read", "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}
            | ({"_sourceExecution"} if name == "write" else set())))
        for name, handler, title, description, fields, required in schemas]
