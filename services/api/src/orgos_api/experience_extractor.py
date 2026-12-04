"""Deterministic, privacy-preserving extraction from allowlisted Run metadata."""
import hashlib
import json
import math
from typing import Any

from sqlalchemy import select

from orgos_api.experience_fingerprint import (
    FINGERPRINT_VERSION,
    canonical_sha256,
    fingerprint_v2,
    normalize_pattern_v2,
)
from orgos_api.models import AgentRun, AgentRunDeliverable, AgentRunEvent

EXTRACTOR_VERSION = "ce1-deterministic-v2"
ALLOWED_EVENTS = {
    # Run lifecycle and governance events emitted by the execution service.
    "run.created",
    "run.approved",
    "run.rejected",
    "run.cancelled",
    "run.cancel_requested",
    "run.delegation_revoked",
    "run.claimed",
    "run.retry_scheduled",
    "run.governance_deferred",
    "run.capacity_deferred",
    "run.waiting_for_tool",
    "run.resumed_after_tool",
    "run.completed",
    "run.failed",
    # Tool lifecycle events emitted by the Tool Runtime.
    "tool.call_created",
    "tool.call_linked",
    "tool.call_approved",
    "tool.call_rejected",
    "tool.call_cancelled",
    "tool.call_completed",
    "tool.call_failed",
    "tool.call_unknown_outcome",
    "tool.call_requeued",
}
TERMINAL_RUN_OUTCOMES = {"completed", "failed", "cancelled", "rejected"}
SAFE_EVENT_FIELDS = {
    "status", "attempt", "code", "retryable", "delay_seconds",
    "tool_code", "tool_version", "input_hash", "output_hash",
    "error_code", "risk_level", "requires_approval", "approval_required",
    "tool_call_id", "tool_status",
}


def _canonical_hash(value: Any) -> str:
    raw = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def sanitize_event_payload(payload: dict) -> dict:
    """Keep only explicitly allowlisted scalar metadata, never arbitrary nested values."""
    if not isinstance(payload, dict):
        return {}
    clean = {}
    for key in SAFE_EVENT_FIELDS:
        value = payload.get(key)
        is_scalar = isinstance(value, (int, float, bool)) and not isinstance(value, str)
        is_short_string = isinstance(value, str) and len(value) <= 200
        if is_scalar and (not isinstance(value, float) or math.isfinite(value)):
            clean[key] = value
        elif is_short_string:
            clean[key] = value
    return clean


async def extract_experiences(session, run: AgentRun, job) -> list[dict]:
    events = await session.scalars(
        select(AgentRunEvent).where(
            AgentRunEvent.run_id == run.id,
            AgentRunEvent.organization_id == run.organization_id,
            AgentRunEvent.event_type.in_(ALLOWED_EVENTS),
        ).order_by(AgentRunEvent.occurred_at, AgentRunEvent.id)
    )
    safe_events = list(events.all())
    sanitized = [(event, sanitize_event_payload(event.payload or {})) for event in safe_events]
    tool_codes = sorted({
        item["tool_code"] for _, item in sanitized
        if isinstance(item.get("tool_code"), str)
    })
    retry_count = sum(1 for event, _ in sanitized if event.event_type == "run.retry_scheduled")
    failed_tools = sum(
        1 for event, item in sanitized
        if event.event_type in {"tool.call_failed", "tool.call_unknown_outcome"}
        or item.get("status") in {"failed", "unknown_outcome"}
    )
    outcome = run.status
    if outcome not in TERMINAL_RUN_OUTCOMES:
        raise ValueError("Experience extraction requires a terminal Run outcome.")
    details = {
        "outcome": outcome,
        "attempt_count": int(run.attempt_count or 0),
        "retry_event_count": retry_count,
        "tool_codes": tool_codes,
        "failed_tool_event_count": failed_tools,
        "event_types": [event.event_type for event, _ in sanitized],
    }
    evidence = [{
        "source_type": "agent_run",
        "source_id": run.id,
        "source_event_type": None,
        "source_hash": _canonical_hash({
            "run_id": str(run.id), "status": run.status,
            "attempt_count": run.attempt_count, "action_hash": run.action_hash,
        }),
    }]
    for event, _payload in sanitized:
        evidence.append({
            "source_type": "agent_run_event",
            "source_id": event.id,
            "source_event_type": event.event_type,
            "source_hash": _canonical_hash({
                "event_type": event.event_type,
                "occurred_at": event.occurred_at.isoformat() if event.occurred_at else None,
                "payload": event.payload or {},
            }),
        })
    deliverables = await session.scalars(
        select(AgentRunDeliverable).where(
            AgentRunDeliverable.run_id == run.id,
            AgentRunDeliverable.organization_id == run.organization_id,
        )
    )
    for deliverable in deliverables.all():
        evidence.append({
            "source_type": "agent_run_deliverable",
            "source_id": deliverable.id,
            "source_event_type": "deliverable.reference",
            "source_hash": deliverable.content_hash,
        })
    records = [{
        "experience_type": "execution_pattern",
        "title": f"Execution pattern: {outcome}",
        "summary": (
            f"Run {outcome} after {int(run.attempt_count or 0)} attempt(s); "
            f"{len(tool_codes)} distinct tool(s) were used and {retry_count} retry event(s) occurred."
        ),
        "details_json": details,
        "confidence": 0.8,
    }]
    if outcome == "failed" or failed_tools:
        records.append({
            "experience_type": "failure_pattern",
            "title": "Failure pattern: execution or tool failure",
            "summary": (
                f"Run outcome was {outcome}; {failed_tools} failed tool event(s) "
                f"and {retry_count} retry event(s) were observed."
            ),
            "details_json": details,
            "confidence": 0.8,
        })
    for record in records:
        pattern = normalize_pattern_v2(
            experience_type=record["experience_type"],
            outcome=outcome,
            tool_codes=tool_codes,
        )
        record["pattern_json"] = pattern
        record["fingerprint"] = fingerprint_v2(pattern)
        record["fingerprint_version"] = FINGERPRINT_VERSION
        record["content_hash"] = canonical_sha256({
            "fingerprint_version": FINGERPRINT_VERSION,
            "pattern": pattern,
        })
        # Presentation is pattern-derived, never Run-counter-derived. The
        # variable per-Run counters and event sequence remain in the Occurrence.
        record["title"] = f"{record['experience_type'].replace('_', ' ').capitalize()}: {outcome}"
        record["summary"] = (
            f"Observed {outcome} with {len(pattern['tool_codes'])} distinct allowlisted tool(s)."
        )
        record["evidence"] = evidence
    return records
