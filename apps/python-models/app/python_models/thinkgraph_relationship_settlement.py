"""Accepted Jev-decision settlement into the Engraphis ThinkGraph."""

# Graph + less = more: less code that does the same work as more code is more useful.
# Entity names the feature; Relationship explains why this file belongs and what it contributes.
# Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
# Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
# Entity: ThinkGraph
# Relationship: This file applies one accepted relationship decision to canonical Engraphis Entities and supersedes only the prior edge for that exact directed pair.
# Entity: Jev Decisions
# Relationship: This file persists the exact winning distribution, confidence, vocabulary state, natural phrase, and source event as ThinkGraph edge provenance.

from __future__ import annotations

import json
from typing import Any

from engraphis.core.interfaces import Edge, Node

from .engraphis import canonical_entity_id, existing_entity_for_name
from .thinkgraph_relationship_classification import (
    classify_relationship,
    classify_relationships,
    current_jev_pair_edges,
    jev_provenance,
    winner_probability,
)
from .thinkgraph_relationship_vocabulary import (
    ThinkGraphIntakeError,
    _promote_project_relationship_label,
    project_relationship_vocabulary,
    relationship_vocabulary_hash,
)


def relationship_semantics(closeness: Any, winner_probability: float) -> dict[str, Any]:
    if type(closeness) not in (int, float) or not 0 <= closeness <= 1:
        return {}
    total = closeness + winner_probability
    return {
        "llm_closeness": closeness,
        "combined_relationship_weight": 2 * closeness * winner_probability / total if total else 0.0,
        "relationship_weight_version": "harmonic.v1",
    }


def prepare_think_writes(store, project, workspace_id, texts, proposals, source_reference):
    """Prepare Jev outside the transaction; return source metadata and its edge writer."""
    from .conversations import read_pair
    from .thinkgraph_completed_pair_preparation import source_pair

    origin = {}
    if source_reference and source_reference.startswith("work:"):
        from .agentgraph_records import read_think_review_work
        work = read_think_review_work(project, source_reference)
        origin = {"work_reference": source_reference, "work_id": work["record_id"],
                  "producing_card_id": work["card_id"], "work_subject": work["details"]["subjectRef"]}
        payload = {"eventType": "reviewed_subject_work", "projectId": project, "userMessage": "",
                   "mainResponse": work["content"], "sourceReferences": work["source_references"]}
    elif source_reference and source_reference.startswith("worker_"):
        from .thinkgraph_automatic import _worker_source

        completion = _worker_source(store, workspace_id, source_reference)
        if completion is None:
            raise ValueError("think_worker_completion_not_found")
        evidence = completion["evidence"]
        payload = {**completion["source"], "userMessage": evidence["assignment"],
                   "mainResponse": evidence["result"], "eventType": "worker_completion"}
        origin = {"worker_completion_reference": source_reference, "worker_completion": completion["source"],
                  "worker_artifacts": evidence["artifacts"],
                  "worker_record_ids": [item["id"] for item in evidence["records"]]}
    elif source_reference:
        row = store.conn.execute(
            "SELECT content FROM events WHERE workspace_id=? AND kind='conversation_pair' "
            "AND json_extract(content,'$.pairReference')=?",
            (workspace_id, source_reference),
        ).fetchone()
        if row is None:
            raise ValueError("think_source_pair_not_found")
        reference = json.loads(row["content"])
        payload = read_pair(project, reference["conversationId"],
                            reference["userMessageIds"], reference["assistantMessageId"])
        origin = {"completed_pair_reference": source_reference,
                  "source_pair": source_pair(payload)}
        if worker := payload.get("workerOrigin"):
            origin.update(worker_completion=worker["source"], worker_artifacts=worker["artifacts"],
                          worker_record_ids=worker["recordIds"])
    else:
        payload = {"eventType": "explicit_memory", "projectId": project,
                   "toolName": "engraphis_add_thinks", "userMessage": "",
                   "mainResponse": "\n\n".join(texts), "content": "\n\n".join(texts)}
    vocabulary = project_relationship_vocabulary(store, workspace_id)
    decisions = [classify_relationships(
        store, workspace_id=workspace_id, payload=payload, summary=text,
        relationships=relationships, classifier=classify_relationship,
        relationship_vocabulary=vocabulary,
    ) if relationships else [] for text, relationships in zip(texts, proposals, strict=True)]

    def write(results):
        written = []
        for result, relationships, choices in zip(results, proposals, decisions, strict=True):
            for relationship, decision in zip(relationships, choices, strict=True):
                edge = apply_accepted_decision(
                    store, workspace_id=workspace_id, payload=payload,
                    memory_id=result["id"], relationship=relationship, decision=decision,
                )
                written.append({"id": edge["edge_id"], "source": edge["source"],
                                "target": edge["target"], "relation": edge["relation"],
                                "weight": edge["label_confidence"]})
        return written

    return origin, write


def upsert_canonical_entity(
    store: Any,
    *,
    workspace_id: str,
    name: str,
) -> tuple[str, bool]:
    existing = existing_entity_for_name(
        store,
        workspace_id=workspace_id,
        name=name,
    )
    if existing is not None:
        return str(existing["id"]), False
    written_id = store.upsert_entity(
        Node(
            id="",
            name=name,
            ntype="person_or_concept",
            workspace_id=workspace_id,
            repo_id=None,
        ),
        commit=False,
        _derive_text_incidence=False,
    )
    canonical_id = canonical_entity_id(store, written_id) or written_id
    return canonical_id, canonical_id == written_id


def apply_accepted_decision(
    store: Any,
    *,
    workspace_id: str,
    payload: dict[str, Any],
    memory_id: str,
    relationship: dict[str, Any],
    decision: dict[str, Any],
) -> dict[str, Any]:
    """Write a fresh Jev decision, retiring the pair's prior edges unchanged."""
    winner = str(decision.get("winner") or "")
    vocabulary = project_relationship_vocabulary(store, workspace_id)
    candidate = str(decision.get("novel_relationship_candidate") or "")
    if winner not in vocabulary:
        if not candidate or winner != candidate:
            raise ThinkGraphIntakeError(
                "thinkgraph_relationship_winner_not_canonical"
            )
        vocabulary, promoted = _promote_project_relationship_label(
            store,
            workspace_id=workspace_id,
            label=winner,
        )
        promotion = "promoted" if promoted else "reused_concurrent"
    else:
        promotion = (
            "reused_concurrent"
            if candidate and winner == candidate
            else "not_promoted"
        )
    decision = {
        **decision,
        "vocabulary_promotion": promotion,
        "vocabulary_after_hash": relationship_vocabulary_hash(vocabulary),
        "vocabulary_after_count": len(vocabulary),
    }
    source_id, source_created = upsert_canonical_entity(
        store,
        workspace_id=workspace_id,
        name=relationship["source"],
    )
    target_id, target_created = upsert_canonical_entity(
        store,
        workspace_id=workspace_id,
        name=relationship["target"],
    )
    if not source_id or not target_id or source_id == target_id:
        raise ThinkGraphIntakeError("thinkgraph_relationship_endpoints_invalid")
    current = current_jev_pair_edges(
        store,
        workspace_id=workspace_id,
        source_id=source_id,
        target_id=target_id,
    )
    provenance = jev_provenance(
        decision,
        payload,
        memory_id=memory_id,
        natural_relationship=relationship["relation"],
    )
    replaced_ids: list[str] = []
    edge_weight = winner_probability(decision)
    semantics = relationship_semantics(relationship.get("closeness"), edge_weight)
    provenance.update(semantics)
    for edge in current:
        store.invalidate_edge(edge.id, commit=False)
        replaced_ids.append(edge.id)
    edge_id = store.upsert_edge(
        Edge(
            id="",
            src=source_id,
            dst=target_id,
            relation=winner,
            weight=edge_weight,
            workspace_id=workspace_id,
            repo_id=None,
            provenance=provenance,
        ),
        commit=False,
    )
    status = "superseded" if replaced_ids else "written"
    return {
        **decision,
        "status": status,
        "edge_id": edge_id,
        "replaced_edge_ids": replaced_ids,
        "source": source_id,
        "target": target_id,
        "new_entities": [
            {"canonicalName": name, "engraphisEntityId": entity_id}
            for name, entity_id, created in (
                (relationship["source"], source_id, source_created),
                (relationship["target"], target_id, target_created),
            )
            if created
        ],
        "relation": winner,
        "label_confidence": edge_weight,
        "relationship_strength": edge_weight,
        **semantics,
    }
