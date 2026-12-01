from datetime import UTC, datetime
from uuid import uuid4

import pytest

from orgos_api.recovery_adapters import (
    RecoveryEvidenceAdapterRegistry,
    RecoveryEvidenceQuery,
    RecoveryEvidenceReceipt,
    sign_recovery_receipt,
)
from orgos_api.recovery_evidence import canonical_evidence_payload


class StubAdapter:
    source_id = "ledger-api"

    async def inspect(self, query: RecoveryEvidenceQuery) -> RecoveryEvidenceReceipt:
        return RecoveryEvidenceReceipt(
            receipt_id="ledger-receipt-1",
            outcome="not_executed",
            evidence_type="downstream_lookup",
            source=self.source_id,
            reference=query.reference,
            observed_at=datetime.now(UTC),
            summary="The ledger has no record for the original operation.",
            details={"found": False},
        )


def test_adapter_registry_is_explicit_and_rejects_duplicate_sources() -> None:
    registry = RecoveryEvidenceAdapterRegistry()
    adapter = StubAdapter()

    registry.register(adapter)

    assert registry.get("ledger-api") is adapter
    assert registry.sources() == ("ledger-api",)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(StubAdapter())
    with pytest.raises(LookupError, match="No recovery evidence adapter"):
        registry.get("unconfigured-source")


def test_adapter_receipt_signature_covers_original_replay_identity() -> None:
    organization_id = uuid4()
    query = RecoveryEvidenceQuery(
        organization_id=organization_id,
        case_id=uuid4(),
        episode=3,
        tool_call_id=uuid4(),
        tool_code="create_invoice",
        tool_version="2.1.0",
        idempotency_key="original-invoice-operation-key",
        input_hash="a" * 64,
        source="ledger-api",
        reference="invoice-request-42",
    )
    receipt = StubAdapterReceipt = RecoveryEvidenceReceipt(
        receipt_id="ledger-receipt-1",
        outcome="not_executed",
        evidence_type="downstream_lookup",
        source="ledger-api",
        reference=query.reference,
        observed_at=datetime.now(UTC),
        summary="The ledger has no record for the original operation.",
        details={"found": False},
    )
    secret = "test-adapter-secret-with-at-least-32-characters"
    signature = sign_recovery_receipt(query, receipt, secret)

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
    import hashlib
    import hmac

    expected = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    assert signature == expected
    assert StubAdapterReceipt.receipt_id == "ledger-receipt-1"


def test_adapter_signing_rejects_wrong_source_and_weak_secret() -> None:
    query = RecoveryEvidenceQuery(
        organization_id=uuid4(),
        case_id=uuid4(),
        episode=1,
        tool_call_id=uuid4(),
        tool_code="send_payment",
        tool_version="1.0.0",
        idempotency_key="original-payment-key",
        input_hash="b" * 64,
        source="payments-api",
        reference="payment-7",
    )
    receipt = RecoveryEvidenceReceipt(
        receipt_id="payment-receipt-7",
        outcome="succeeded",
        evidence_type="transaction_receipt",
        source="other-api",
        reference="payment-7",
        observed_at=datetime.now(UTC),
        summary="Payment accepted.",
        details={"status": "accepted"},
    )
    with pytest.raises(ValueError, match="32 characters"):
        sign_recovery_receipt(query, receipt, "short")
    with pytest.raises(ValueError, match="source does not match"):
        sign_recovery_receipt(query, receipt, "long-enough-test-secret-with-32-characters")
