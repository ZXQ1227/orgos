from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from orgos_api.api_authorization import current_actor_context
from orgos_api.skill_release_models import SkillRelease
from orgos_api.skill_release_schemas import SkillReleaseCreate
from orgos_api.skill_release_service import _skill_code, create_skill_release


def test_skill_release_request_requires_exact_report_hash_and_canonical_key():
    payload = {
        "evaluation_id": str(uuid4()),
        "expected_report_hash": "a" * 64,
        "idempotency_key": "release-request-0001",
        "release_notes": "Reviewed and approved",
    }
    parsed = SkillReleaseCreate.model_validate(payload)
    assert parsed.expected_report_hash == "a" * 64

    with pytest.raises(ValidationError):
        SkillReleaseCreate.model_validate({
            **payload,
            "expected_report_hash": "not-a-hash",
        })
    with pytest.raises(ValidationError):
        SkillReleaseCreate.model_validate({
            **payload,
            "idempotency_key": " release-request-0001 ",
        })


def test_skill_release_schema_enforces_immutable_provenance_and_idempotency():
    checks = {
        item.name: str(item.sqltext)
        for item in SkillRelease.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "length(request_hash) = 64" in checks["ck_skill_releases_idempotency"]
    assert "length(release_hash) = 64" in checks["ck_skill_releases_version_hashes"]

    foreign_keys = [
        item for item in SkillRelease.__table__.constraints
        if isinstance(item, ForeignKeyConstraint)
    ]
    assert any(item.name == "fk_skill_releases_review" for item in foreign_keys)
    assert any(item.name == "fk_skill_releases_report" for item in foreign_keys)

    unique_constraints = {
        item.name for item in SkillRelease.__table__.constraints
        if isinstance(item, UniqueConstraint)
    }
    assert "uq_skill_releases_evaluation" in unique_constraints
    assert "uq_skill_releases_org_idempotency" in unique_constraints


def test_skill_code_is_stable_and_collision_resistant():
    candidate_id = uuid4()
    code = _skill_code("Evidence Synthesis", candidate_id)
    assert code == f"evidence-synthesis-{candidate_id.hex[:10]}"
    assert _skill_code("证据整理", candidate_id) == f"skill-{candidate_id.hex[:10]}"


@pytest.mark.asyncio
async def test_release_creation_is_restricted_to_candidate_owner(monkeypatch):
    organization_id = uuid4()
    candidate_id = uuid4()
    evaluation = SimpleNamespace(status="passed")
    candidate = SimpleNamespace(
        id=candidate_id,
        organization_id=organization_id,
        source_agent_id=uuid4(),
        owner_issuer="orgos",
        owner_subject_id="candidate-owner",
        status="approved_for_evaluation",
        current_revision=1,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[evaluation, candidate]),
    )
    monkeypatch.setattr(
        "orgos_api.skill_release_service.require_current_agent_scope",
        lambda _: None,
    )
    token = current_actor_context.set({
        "actor_type": "human",
        "iss": "orgos",
        "sub": "different-human",
    })
    try:
        with pytest.raises(HTTPException) as error:
            await create_skill_release(
                session,
                organization_id,
                candidate_id,
                SkillReleaseCreate(
                    evaluation_id=uuid4(),
                    expected_report_hash="b" * 64,
                    idempotency_key="release-owner-check-01",
                ),
            )
    finally:
        current_actor_context.reset(token)

    assert error.value.status_code == 403
    assert session.scalar.await_count == 2


@pytest.mark.asyncio
async def test_release_creation_rejects_non_passed_evaluation(monkeypatch):
    organization_id = uuid4()
    candidate_id = uuid4()
    evaluation = SimpleNamespace(status="failed", candidate_revision=1)
    candidate = SimpleNamespace(
        id=candidate_id,
        organization_id=organization_id,
        source_agent_id=uuid4(),
        owner_issuer="orgos",
        owner_subject_id="candidate-owner",
        status="approved_for_evaluation",
        current_revision=1,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[evaluation, candidate]),
    )
    monkeypatch.setattr(
        "orgos_api.skill_release_service.require_current_agent_scope",
        lambda _: None,
    )
    token = current_actor_context.set({
        "actor_type": "human",
        "iss": "orgos",
        "sub": "candidate-owner",
    })
    try:
        with pytest.raises(HTTPException) as error:
            await create_skill_release(
                session,
                organization_id,
                candidate_id,
                SkillReleaseCreate(
                    evaluation_id=uuid4(),
                    expected_report_hash="c" * 64,
                    idempotency_key="release-passed-check-01",
                ),
            )
    finally:
        current_actor_context.reset(token)

    assert error.value.status_code == 409
    assert "passed" in error.value.detail
