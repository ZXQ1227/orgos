"""Extension contract for trusted downstream recovery evidence sources.

Concrete adapters must authenticate to their own downstream system, query by the
original operation identity, and return a receipt describing one unambiguous
observation. They must not infer non-execution from a timeout or missing response.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from orgos_api.recovery_evidence import canonical_evidence_payload

RecoveryOutcome = Literal["succeeded", "not_executed", "unknown"]


@dataclass(frozen=True, slots=True)
class RecoveryEvidenceQuery:
    organization_id: UUID
    case_id: UUID
    episode: int
    tool_call_id: UUID
    tool_code: str
    tool_version: str
    idempotency_key: str
    input_hash: str
    source: str
    reference: str | None


@dataclass(frozen=True, slots=True)
class RecoveryEvidenceReceipt:
    receipt_id: str
    outcome: RecoveryOutcome
    evidence_type: str
    source: str
    reference: str | None
    observed_at: datetime
    summary: str
    details: dict


class RecoveryEvidenceAdapter(Protocol):
    """A source-specific adapter; implementations own downstream auth and querying."""

    source_id: str

    async def inspect(
        self, query: RecoveryEvidenceQuery
    ) -> RecoveryEvidenceReceipt:
        """Return a signed-ready receipt for the exact operation identity."""


class RecoveryEvidenceAdapterRegistry:
    """Explicit allow-list of adapters; duplicate source IDs fail closed."""

    def __init__(self) -> None:
        self._adapters: dict[str, RecoveryEvidenceAdapter] = {}

    def register(self, adapter: RecoveryEvidenceAdapter) -> None:
        source_id = getattr(adapter, "source_id", "")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("Recovery evidence adapter must declare a source_id.")
        if source_id in self._adapters:
            raise ValueError(f"Recovery evidence adapter already registered: {source_id}")
        self._adapters[source_id] = adapter

    def get(self, source_id: str) -> RecoveryEvidenceAdapter:
        try:
            return self._adapters[source_id]
        except KeyError as exc:
            raise LookupError(f"No recovery evidence adapter registered for {source_id}.") from exc

    def sources(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))


def sign_recovery_receipt(
    query: RecoveryEvidenceQuery,
    receipt: RecoveryEvidenceReceipt,
    secret: str,
) -> str:
    """Create the wire-format signature expected by the Recovery evidence API."""
    import hashlib
    import hmac

    if len(secret) < 32:
        raise ValueError("Recovery evidence signing secrets must contain at least 32 characters.")
    if receipt.source != query.source:
        raise ValueError("Receipt source does not match the requested adapter.")
    payload = canonical_evidence_payload(
        organization_id=query.organization_id,
        case_id=query.case_id,
        episode=query.episode,
        tool_call_id=query.tool_call_id,
        tool_code=query.tool_code,
        tool_version=query.tool_version,
        idempotency_key=query.idempotency_key,
        input_hash=query.input_hash,
        receipt_id=receipt.receipt_id,
        outcome=receipt.outcome,
        evidence_type=receipt.evidence_type,
        source=receipt.source,
        reference=receipt.reference,
        observed_at=receipt.observed_at,
        summary=receipt.summary,
        details=receipt.details,
    )
    return "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
