"""Batch loading and verification of Experience assessment evidence snapshots."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.experience_extractor import _canonical_hash
from orgos_api.models import (
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    ExperienceEvidenceRef,
    ExperienceOccurrence,
)

MAX_ASSESSMENT_OCCURRENCES = 500
MAX_ASSESSMENT_EVIDENCE_REFS = 2000

async def _verify_evidence_reference(
    session: AsyncSession, item, evidence: ExperienceEvidenceRef
) -> bool:
    """Verify evidence against the exact Run occurrence that owns the reference."""
    if evidence.source_type not in {
        "agent_run",
        "agent_run_event",
        "agent_run_deliverable",
    }:
        return False

    occurrence = await session.scalar(
        select(ExperienceOccurrence).where(
            ExperienceOccurrence.id == evidence.occurrence_id,
            ExperienceOccurrence.organization_id == item.organization_id,
            ExperienceOccurrence.experience_id == item.id,
        )
    )
    if (
        occurrence is None
        or occurrence.organization_id != item.organization_id
        or occurrence.experience_id != item.id
    ):
        return False

    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == occurrence.source_run_id,
            AgentRun.organization_id == occurrence.organization_id,
            AgentRun.agent_id == occurrence.source_agent_id,
        )
    )
    if run is None:
        return False

    if evidence.source_type == "agent_run":
        if evidence.source_id != run.id or evidence.source_event_type is not None:
            return False
        current_hash = _canonical_hash({
            "run_id": str(run.id),
            "status": run.status,
            "attempt_count": run.attempt_count,
            "action_hash": run.action_hash,
        })
        return current_hash == evidence.source_hash

    if evidence.source_type == "agent_run_event":
        source = await session.scalar(select(AgentRunEvent).where(
            AgentRunEvent.id == evidence.source_id,
            AgentRunEvent.organization_id == occurrence.organization_id,
            AgentRunEvent.run_id == occurrence.source_run_id,
            AgentRunEvent.event_type == evidence.source_event_type,
        ))
        if source is None:
            return False
        current_hash = _canonical_hash({
            "event_type": source.event_type,
            "occurred_at": source.occurred_at.isoformat() if source.occurred_at else None,
            "payload": source.payload or {},
        })
        return current_hash == evidence.source_hash

    if evidence.source_event_type != "deliverable.reference":
        return False
    source = await session.scalar(select(AgentRunDeliverable).where(
        AgentRunDeliverable.id == evidence.source_id,
        AgentRunDeliverable.organization_id == occurrence.organization_id,
        AgentRunDeliverable.run_id == occurrence.source_run_id,
    ))
    return source is not None and source.content_hash == evidence.source_hash


async def load_assessment_snapshot(session: AsyncSession, item) -> dict[str, Any]:
    """Load bounded rows scoped to an already-authorized Experience and verify sources."""
    occurrence_result = await session.scalars(
        select(ExperienceOccurrence).where(
            ExperienceOccurrence.experience_id == item.id,
            ExperienceOccurrence.organization_id == item.organization_id,
            ExperienceOccurrence.source_agent_id == item.source_agent_id,
        ).order_by(ExperienceOccurrence.id).limit(MAX_ASSESSMENT_OCCURRENCES + 1).with_for_update(read=True)
    )
    occurrence_rows = list(occurrence_result.all())
    if not occurrence_rows or len(occurrence_rows) > MAX_ASSESSMENT_OCCURRENCES:
        raise ValueError("Assessment occurrence count is empty or exceeds the supported bound.")

    evidence_result = await session.scalars(
        select(ExperienceEvidenceRef).where(
            ExperienceEvidenceRef.experience_id == item.id,
            ExperienceEvidenceRef.organization_id == item.organization_id,
        )
        .order_by(ExperienceEvidenceRef.id)
        .limit(MAX_ASSESSMENT_EVIDENCE_REFS + 1)
        .with_for_update(read=True)
    )
    evidence_rows = list(evidence_result.all())
    if len(evidence_rows) > MAX_ASSESSMENT_EVIDENCE_REFS:
        raise ValueError("Assessment evidence count exceeds the supported bound.")

    occurrence_by_id = {row.id: row for row in occurrence_rows}
    if len(occurrence_by_id) != len(occurrence_rows):
        raise ValueError("Assessment occurrence identifiers are not unique.")
    if any(
        row.organization_id != item.organization_id
        or row.experience_id != item.id
        or row.source_agent_id != item.source_agent_id
        for row in occurrence_rows
    ):
        raise ValueError("Assessment occurrence ownership boundary was violated.")

    run_ids = {row.source_run_id for row in occurrence_rows}
    run_result = await session.scalars(select(AgentRun).where(
        AgentRun.id.in_(run_ids),
        AgentRun.organization_id == item.organization_id,
        AgentRun.agent_id == item.source_agent_id,
    ).with_for_update(read=True))
    runs_by_id = {row.id: row for row in run_result.all()}

    event_refs = [row for row in evidence_rows if row.source_type == "agent_run_event"]
    deliverable_refs = [row for row in evidence_rows if row.source_type == "agent_run_deliverable"]
    event_ids = {row.source_id for row in event_refs}
    deliverable_ids = {row.source_id for row in deliverable_refs}
    events_by_id = {}
    if event_ids:
        event_result = await session.scalars(select(AgentRunEvent).where(
            AgentRunEvent.id.in_(event_ids),
            AgentRunEvent.organization_id == item.organization_id,
            AgentRunEvent.run_id.in_(run_ids),
        ).with_for_update(read=True))
        events_by_id = {row.id: row for row in event_result.all()}
    deliverables_by_id = {}
    if deliverable_ids:
        deliverable_result = await session.scalars(select(AgentRunDeliverable).where(
            AgentRunDeliverable.id.in_(deliverable_ids),
            AgentRunDeliverable.organization_id == item.organization_id,
            AgentRunDeliverable.run_id.in_(run_ids),
        ).with_for_update(read=True))
        deliverables_by_id = {row.id: row for row in deliverable_result.all()}

    verified_evidence = []
    supported_source_types = {
        "agent_run", "agent_run_event", "agent_run_deliverable"
    }
    for evidence in evidence_rows:
        verification_status = "mismatch"
        if (
            evidence.organization_id != item.organization_id
            or evidence.experience_id != item.id
        ):
            verification_status = "mismatch"
        elif evidence.source_type not in supported_source_types:
            # Tool Call references remain explicitly unsupported until a
            # provider-specific verifier is implemented.
            verification_status = "mismatch"
        else:
            occurrence = occurrence_by_id.get(evidence.occurrence_id)
            if occurrence is None:
                verification_status = "mismatch"
            else:
                run = runs_by_id.get(occurrence.source_run_id)
                if run is None:
                    verification_status = "missing"
                elif (
                    occurrence.organization_id != item.organization_id
                    or occurrence.experience_id != item.id
                    or occurrence.source_agent_id != item.source_agent_id
                    or run.organization_id != item.organization_id
                    or run.agent_id != item.source_agent_id
                ):
                    verification_status = "mismatch"
                elif evidence.source_type == "agent_run":
                    if evidence.source_id == run.id and evidence.source_event_type is None:
                        current_hash = _canonical_hash({
                            "run_id": str(run.id), "status": run.status,
                            "attempt_count": run.attempt_count, "action_hash": run.action_hash,
                        })
                        verification_status = (
                            "verified" if current_hash == evidence.source_hash else "mismatch"
                        )
                elif evidence.source_type == "agent_run_event":
                    source = events_by_id.get(evidence.source_id)
                    if source is None:
                        verification_status = "missing"
                    elif (
                        source.organization_id == item.organization_id
                        and source.run_id == occurrence.source_run_id
                        and source.event_type == evidence.source_event_type
                    ):
                        current_hash = _canonical_hash({
                            "event_type": source.event_type,
                            "occurred_at": source.occurred_at.isoformat() if source.occurred_at else None,
                            "payload": source.payload or {},
                        })
                        verification_status = (
                            "verified" if current_hash == evidence.source_hash else "mismatch"
                        )
                elif evidence.source_type == "agent_run_deliverable":
                    source = deliverables_by_id.get(evidence.source_id)
                    if source is None:
                        verification_status = "missing"
                    elif (
                        source.organization_id == item.organization_id
                        and evidence.source_event_type == "deliverable.reference"
                        and source.run_id == occurrence.source_run_id
                    ):
                        verification_status = (
                            "verified" if source.content_hash == evidence.source_hash else "mismatch"
                        )
        verified_evidence.append({
            "id": str(evidence.id), "occurrence_id": str(evidence.occurrence_id),
            "source_type": evidence.source_type, "source_id": str(evidence.source_id),
            "source_hash": evidence.source_hash,
            "verification_status": verification_status,
        })

    occurrences = []
    for occurrence in occurrence_rows:
        if occurrence.observation_schema_version < 1 or not occurrence.observation_hash:
            raise ValueError("Legacy occurrence has no verifiable observation hash.")
        occurrences.append({
            "id": str(occurrence.id), "source_run_id": str(occurrence.source_run_id),
            "fingerprint_version": occurrence.fingerprint_version,
            "observation_schema_version": occurrence.observation_schema_version,
            "observation_hash": occurrence.observation_hash,
            "observation": occurrence.observation_json,
        })
    expected_outcome = (item.details_json or {}).get("outcome")
    if not isinstance(expected_outcome, str) or expected_outcome not in {
        "completed", "failed", "cancelled", "rejected"
    }:
        raise ValueError("Experience has no supported canonical outcome.")
    return {
        "experience_version": item.version, "content_hash": item.content_hash,
        "expected_outcome": expected_outcome, "occurrences": occurrences,
        "evidence": verified_evidence,
    }
