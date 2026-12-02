import hashlib
import hmac
import json
from datetime import UTC, datetime
from uuid import UUID

from orgos_api.config import settings


def canonical_evidence_payload(
    *,
    organization_id: UUID,
    case_id: UUID,
    episode: int,
    tool_call_id: UUID,
    tool_code: str,
    tool_version: str,
    idempotency_key: str,
    input_hash: str,
    receipt_id: str,
    outcome: str,
    evidence_type: str,
    source: str,
    reference: str | None,
    observed_at: datetime | None,
    summary: str,
    details: dict,
) -> bytes:
    """Serialize the complete, immutable identity of a recovery receipt."""
    normalized_observed = (
        observed_at.replace(tzinfo=UTC)
        if observed_at is not None and observed_at.tzinfo is None
        else observed_at.astimezone(UTC) if observed_at is not None else None
    )
    payload = {
        "organization_id": str(organization_id),
        "case_id": str(case_id),
        "episode": episode,
        "tool_call_id": str(tool_call_id),
        "tool_code": tool_code,
        "tool_version": tool_version,
        "idempotency_key": idempotency_key,
        "input_hash": input_hash,
        "receipt_id": receipt_id,
        "outcome": outcome,
        "evidence_type": evidence_type,
        "source": source,
        "reference": reference,
        "observed_at": normalized_observed.isoformat() if normalized_observed else None,
        "summary": summary,
        "details": details,
    }
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def verify_signed_evidence(
    *,
    organization_id: UUID,
    case_id: UUID,
    episode: int,
    tool_call_id: UUID,
    tool_code: str,
    tool_version: str,
    idempotency_key: str,
    input_hash: str,
    receipt_id: str | None,
    outcome: str | None,
    evidence_type: str,
    source: str,
    reference: str | None,
    observed_at: datetime | None,
    summary: str,
    details: dict,
    signature: str | None,
) -> dict:
    """Verify a source-specific HMAC receipt bound to one exact ToolCall episode."""
    if not signature:
        return {"verified": False, "method": "unsigned_operator_assertion", "key_id": None}
    if not receipt_id or outcome not in {"succeeded", "not_executed", "unknown"}:
        return {
            "verified": False,
            "method": "missing_receipt_identity_or_outcome",
            "key_id": f"{organization_id}:{source}",
        }
    try:
        configured = json.loads(settings.recovery_evidence_hmac_keys or "{}")
    except json.JSONDecodeError:
        return {
            "verified": False,
            "method": "invalid_server_key_configuration",
            "key_id": None,
        }
    key_id = f"{organization_id}:{source}"
    secret = configured.get(key_id) if isinstance(configured, dict) else None
    if not isinstance(secret, str) or len(secret) < 32:
        return {"verified": False, "method": "unknown_or_weak_source_key", "key_id": key_id}
    if observed_at is None:
        return {"verified": False, "method": "missing_observation_time", "key_id": key_id}
    observed = (
        observed_at.replace(tzinfo=UTC)
        if observed_at.tzinfo is None
        else observed_at.astimezone(UTC)
    )
    if abs((datetime.now(UTC) - observed).total_seconds()) > 900:
        return {"verified": False, "method": "stale_receipt", "key_id": key_id}
    body = canonical_evidence_payload(
        organization_id=organization_id,
        case_id=case_id,
        episode=episode,
        tool_call_id=tool_call_id,
        tool_code=tool_code,
        tool_version=tool_version,
        idempotency_key=idempotency_key,
        input_hash=input_hash,
        receipt_id=receipt_id,
        outcome=outcome,
        evidence_type=evidence_type,
        source=source,
        reference=reference,
        observed_at=observed_at,
        summary=summary,
        details=details,
    )
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return {"verified": False, "method": "signature_mismatch", "key_id": key_id}
    return {"verified": True, "method": "hmac-sha256", "key_id": key_id}
