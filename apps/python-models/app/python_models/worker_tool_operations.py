# Entity: Worker Records
# Relationship: Publishes scoped record reads and revision writes through the existing application catalog.

import asyncio

from app.python_models.operation_definition import OperationDefinition
from app.application_tool_error import ApplicationToolError
from app.python_models.worker_records import read_worker_record, worker_work_page, write_worker_record


async def _read(recordId=None, ownerCardId=None, version=None, subject=None, offset=0, *, projectId, deckId, _callerCardId):
    if subject is not None:
        if recordId or ownerCardId or version is not None:
            raise ApplicationToolError("worker_read_select_subject_or_record")
        return await asyncio.to_thread(worker_work_page, projectId, deckId, subject=subject, offset=offset, reader=_callerCardId)
    if not recordId or offset:
        raise ApplicationToolError("worker_exact_record_required")
    return await asyncio.to_thread(read_worker_record, projectId, deckId, _callerCardId, recordId,
                                   owner_card=ownerCardId, version=version)


async def _write(workflowId, recordType, status, payload, recordId=None, previousVersion=None,
                 sourceCardId=None, sourceRecordId=None, sourceVersion=None,
                 subject=None, *, projectId, deckId, _callerCardId, _sourceExecution):
    return await asyncio.to_thread(write_worker_record, projectId, deckId, _callerCardId, _sourceExecution,
                                   workflowId, recordType, status, payload,
                                   record=recordId, previous_version=previousVersion, source_card=sourceCardId,
                                   source_record=sourceRecordId, source_version=sourceVersion, subject=subject)


def worker_record_operation_definitions():
    identifier = {"type": "string", "format": "uuid"}
    card = {"type": "string", "minLength": 1, "maxLength": 256}
    version = {"type": "integer", "minimum": 1}
    subject = {"type":"object", "additionalProperties":False, "required":["authority","id"],
               "properties":{"authority":{"type":"string","enum":["thinkgraph","knowgraph"]},
                             "id":{"type":"string","minLength":1,"maxLength":1024}}}
    schemas = [
        ("read", _read, "Read worker records", "Open an exact worker record version on your saved roster. Alternatively supply a resolved subject to find completed originals. Continue with nextOffset; reopen using the returned owner, record ID and version.",
         {"recordId": identifier, "ownerCardId": card, "version": version, "subject":subject, "offset":{"type":"integer","minimum":0}}, []),
        ("write", _write, "Save a worker contribution", "Save work under your own saved Card. Corrections append a version. An upstream link requires its exact Card, record and version.",
         {"subject":subject, "workflowId": identifier, "recordType": {"type": "string", "minLength": 1, "maxLength": 80},
          "status": {"type": "string", "enum": ["working", "completed", "failed"]}, "payload": {"type": "object"},
          "recordId": identifier, "previousVersion": version, "sourceCardId": card,
          "sourceRecordId": identifier, "sourceVersion": version},
         ["workflowId", "recordType", "status", "payload"]),
    ]
    return [OperationDefinition(canonical_id=f"worker.{name}", title=title, description=description,
        parameters_schema={"type": "object", "properties": fields, "required": required, "additionalProperties": False,
                           **({"oneOf": [{"required": ["recordId"]}, {"required": ["subject"]}]} if name == "read" else {})},
        output_schema={"type": "object"}, handler=handler, available=True, publishers=frozenset({"internal-plugin"}),
        namespace="worker", access=name, grant_eligible=True, external_source_id="python_runtime",
        annotations={"readOnlyHint": name == "read", "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}
            | ({"_sourceExecution"} if name == "write" else set())))
        for name, handler, title, description, fields, required in schemas]
