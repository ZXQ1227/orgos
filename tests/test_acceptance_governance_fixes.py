"""Regression tests for P3.3–P3.5 acceptance audit fixes (B1–B3, H2–H6, M2–M3, M5, M7)."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api.api_authorization import current_actor_context
from orgos_api.candidate_evaluation_service import (
    _human_identity as evaluation_human_identity,
)
from orgos_api.candidate_evaluation_service import (
    _validate_sandbox_result,
)
from orgos_api.candidate_evaluation_suite import SUITE_DEFINITION, SUITE_VERSION
from orgos_api.candidate_review_models import SkillCandidateEvaluationReview
from orgos_api.candidate_review_schemas import CandidateEvaluationReviewCreate
from orgos_api.candidate_review_service import (
    _human_identity as review_human_identity,
)
from orgos_api.candidate_review_service import (
    create_evaluation_review,
    get_evaluation_report,
)
from orgos_api.experience_candidate_read_routes import _actor_identity as candidate_read_actor
from orgos_api.experience_candidate_service import _actor as candidate_write_actor
from orgos_api.memory_routes import (
    post_experience_owner_binding,
    post_experience_owner_binding_revoke,
    post_memory,
    post_memory_archive,
    post_memory_delete,
    post_memory_grant,
    post_memory_grant_revoke,
    post_memory_revoke,
)
from orgos_api.memory_schemas import (
    ExperienceOwnerBindingCreate,
    ExperienceOwnerBindingRevoke,
    MemoryContent,
    MemoryCreate,
    MemoryGrantCreate,
    MemoryGrantRevoke,
    MemoryLifecycleMutation,
)
from orgos_api.memory_service import (
    create_experience_owner_binding,
    create_memory,
    mutate_memory,
)
from orgos_api.models import ExperienceOwnerBinding
from orgos_api.skill_release_governance_models import SkillReleaseLifecycleEvent
from orgos_api.skill_release_governance_service import (
    _human as release_governance_human,
)
from orgos_api.skill_release_governance_service import (
    approve_release_publication,
    create_release_grant,
    get_release_lifecycle_state,
    list_release_grants,
    list_release_lifecycle_events,
    publish_skill_release,
)
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleaseGrantCreate,
    SkillReleasePublish,
)
from orgos_api.skill_release_service import _human_identity as release_prepare_human
from orgos_api.tool_runtime import claim_tool_call
from pydantic import ValidationError


class _ScalarRows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


@pytest.mark.asyncio
async def test_b1_publish_rejects_preparer_owner_and_reviewer_as_publisher(monkeypatch):
    """B1: Publisher must be distinct from preparer, skill owner, and candidate reviewer."""
    import orgos_api.skill_release_governance_service as service

    org_id = uuid4()
    release_id = uuid4()
    skill_id = uuid4()
    review_id = uuid4()
    approval_id = uuid4()
    release = SimpleNamespace(
        id=release_id,
        skill_id=skill_id,
        package_hash="a" * 64,
        prepared_by_issuer="orgos",
        prepared_by_subject_id="human:preparer",
        review_id=review_id,
    )
    approval = SimpleNamespace(
        id=approval_id,
        approver_issuer="orgos",
        approver_subject_id="human:independent-approver",
        consumed_at=None,
        invalidated_at=None,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
        release_hash=release.package_hash,
        channel="stable",
        expected_channel_version=0,
        reason="Approved",
    )
    skill = SimpleNamespace(id=skill_id, owner_issuer="orgos", owner_subject_id="human:owner")
    review = SimpleNamespace(id=review_id, reviewer_issuer="orgos", reviewer_subject_id="human:reviewer")

    for forbidden_subject in (
        "human:preparer",
        "human:owner",
        "human:reviewer",
        "human:independent-approver",
    ):
        session = SimpleNamespace(
            scalar=AsyncMock(side_effect=[None, approval, skill, review]),
            commit=AsyncMock(),
        )
        monkeypatch.setattr(service, "_human", lambda sub=forbidden_subject: ("orgos", sub))
        monkeypatch.setattr(service, "_require_release", AsyncMock(return_value=release))
        monkeypatch.setattr(service, "get_release_lifecycle_state", AsyncMock(return_value="prepared"))
        monkeypatch.setattr(service, "_require_grant", AsyncMock(return_value=SimpleNamespace(id=uuid4())))

        with pytest.raises(HTTPException) as exc:
            await publish_skill_release(
                session,
                org_id,
                release_id,
                SkillReleasePublish(
                    approval_id=approval_id,
                    expected_channel_version=0,
                    idempotency_key="publish-forbidden-0001",
                ),
            )
        assert exc.value.status_code == 403
        session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_b2_lifecycle_state_and_history_order_by_monotonic_sequence_no():
    """B2: Effective state and history queries order primarily by sequence_no."""
    assert "sequence_no" in SkillReleaseLifecycleEvent.__table__.columns
    assert not SkillReleaseLifecycleEvent.__table__.columns["sequence_no"].nullable

    captured = []

    class CaptureSession:
        async def scalars(self, statement):
            captured.append(str(statement))
            return _ScalarRows([SimpleNamespace(to_state="revoked")])

    state = await get_release_lifecycle_state(CaptureSession(), uuid4(), uuid4())
    assert state == "revoked"
    assert "skill_release_lifecycle_events.sequence_no DESC" in captured[0]


@pytest.mark.asyncio
async def test_b3_memory_write_routes_explicitly_commit_transactions(monkeypatch):
    """B3: Every Memory and ExperienceOwnerBinding write route commits the AsyncSession."""
    import orgos_api.memory_routes as routes

    org_id = uuid4()
    mem_id = uuid4()
    grant_id = uuid4()
    agent_id = uuid4()
    now = datetime.now(UTC)
    fake_memory = SimpleNamespace(
        id=mem_id, organization_id=org_id, scope="org_shared", owner_agent_id=agent_id,
        task_id=None, memory_type="fact", title="T", summary="S",
        content_json={"facts": [], "preferences": [], "constraints": [], "tags": []},
        content_hash="a" * 64, status="active", version=1, expires_at=None,
        created_by_type="human", created_by_id="u1", created_at=now, updated_at=now,
        deleted_at=None, deleted_by_type=None, deleted_by_id=None, deletion_reason=None,
    )
    fake_grant = SimpleNamespace(
        id=grant_id, memory_id=mem_id, grantee_agent_id=agent_id,
        grantee_issuer=None, grantee_subject_id=None, expires_at=None, revoked_at=now,
    )
    fake_binding = SimpleNamespace(
        id=uuid4(), organization_id=org_id, owner_issuer="orgos", owner_subject_id="u1",
        user_agent_id=agent_id, status="active", adopt_legacy_experiences=False, version=1,
    )

    monkeypatch.setattr(routes, "require_organization", AsyncMock())
    monkeypatch.setattr(routes, "create_memory", AsyncMock(return_value=fake_memory))
    monkeypatch.setattr(routes, "mutate_memory", AsyncMock(return_value=fake_memory))
    monkeypatch.setattr(routes, "create_memory_grant", AsyncMock(return_value=fake_grant))
    monkeypatch.setattr(routes, "revoke_memory_grant", AsyncMock(return_value=fake_grant))
    monkeypatch.setattr(routes, "create_experience_owner_binding", AsyncMock(return_value=fake_binding))
    monkeypatch.setattr(routes, "revoke_experience_owner_binding", AsyncMock(return_value=fake_binding))

    calls = [
        lambda s: post_memory(
            org_id,
            MemoryCreate(
                scope="org_shared", owner_agent_id=agent_id, memory_type="fact",
                title="T", summary="S", content=MemoryContent(),
            ),
            s,
        ),
        lambda s: post_memory_archive(
            org_id, mem_id, MemoryLifecycleMutation(expected_version=1, reason="archive"), s
        ),
        lambda s: post_memory_revoke(
            org_id, mem_id, MemoryLifecycleMutation(expected_version=1, reason="revoke"), s
        ),
        lambda s: post_memory_delete(
            org_id, mem_id, MemoryLifecycleMutation(expected_version=1, reason="delete"), s
        ),
        lambda s: post_memory_grant(
            org_id, mem_id, MemoryGrantCreate(grantee_agent_id=agent_id), s
        ),
        lambda s: post_memory_grant_revoke(
            org_id, mem_id, grant_id, MemoryGrantRevoke(reason="revoke grant"), s
        ),
        lambda s: post_experience_owner_binding(
            org_id, ExperienceOwnerBindingCreate(user_agent_id=agent_id, confirm_ownership=True), s
        ),
        lambda s: post_experience_owner_binding_revoke(
            org_id, ExperienceOwnerBindingRevoke(expected_version=1, reason="revoke"), s
        ),
    ]
    for invoke in calls:
        session = SimpleNamespace(commit=AsyncMock())
        await invoke(session)
        session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_h2_claim_tool_call_excludes_python_sandbox_when_worker_lacks_sandbox_capability(monkeypatch):
    """H2: Worker without SANDBOX_PYTHON_ENABLED or signing key must not steal python_sandbox calls."""
    from orgos_api.config import settings

    captured_sql = []

    class CaptureSession:
        async def scalar(self, statement):
            captured_sql.append(str(statement))
            return None

    monkeypatch.setattr(settings, "sandbox_python_enabled", False)
    monkeypatch.setattr(settings, "sandbox_signing_private_key", "")
    assert await claim_tool_call(CaptureSession(), "worker:general") is None
    assert "agent_tool_calls.tool_code !=" in captured_sql[0]

    monkeypatch.setattr(settings, "sandbox_python_enabled", True)
    monkeypatch.setattr(settings, "sandbox_signing_private_key", "")
    assert await claim_tool_call(CaptureSession(), "worker:no-key") is None
    assert "agent_tool_calls.tool_code !=" in captured_sql[1]

    monkeypatch.setattr(settings, "sandbox_python_enabled", True)
    monkeypatch.setattr(settings, "sandbox_signing_private_key", "fake-private-key")
    assert await claim_tool_call(CaptureSession(), "tool-worker:sandbox-ready") is None
    assert "agent_tool_calls.tool_code !=" not in captured_sql[2]


@pytest.mark.asyncio
async def test_h3_agent_cannot_mutate_or_delete_human_owned_user_private_or_org_shared_memory():
    """H3: Agents and delegated runs cannot archive, revoke, or delete human-owned memory."""
    org_id = uuid4()
    agent_id = uuid4()
    memory_id = uuid4()
    for scope in ("user_private", "org_shared"):
        human_memory = SimpleNamespace(
            id=memory_id,
            organization_id=org_id,
            scope=scope,
            owner_agent_id=agent_id,
            owner_issuer="orgos",
            owner_subject_id="human:alice",
            created_by_type="human",
            created_by_id="human:alice",
            status="active",
            version=1,
        )
        token = current_actor_context.set({
            "iss": "orgos",
            "sub": "human:alice",
            "actor_type": "human",
            "delegation": {"run_id": str(uuid4())},
            "agent_ids": [str(agent_id)],
        })
        try:
            for target_status in ("archived", "revoked", "deleted"):
                session = SimpleNamespace(scalar=AsyncMock(return_value=human_memory))
                with pytest.raises(HTTPException) as exc:
                    await mutate_memory(session, org_id, memory_id, 1, "cleanup", target_status)
                assert exc.value.status_code == 403
        finally:
            current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_h4_delegated_context_cannot_impersonate_human_in_memory_candidate_or_release():
    """H4: Delegated worker context with actor_type='human' must be rejected across human-only paths."""
    agent_id = uuid4()
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "human:alice",
        "actor_type": "human",
        "delegation": {"run_id": str(uuid4())},
        "agent_ids": [str(agent_id)],
    })
    try:
        for fn in (
            candidate_write_actor,
            candidate_read_actor,
            evaluation_human_identity,
            review_human_identity,
            release_prepare_human,
            release_governance_human,
        ):
            with pytest.raises(HTTPException) as exc:
                fn()
            assert exc.value.status_code == 403

        session = SimpleNamespace(scalar=AsyncMock(return_value=SimpleNamespace(id=agent_id)))
        with pytest.raises(HTTPException) as exc:
            await create_memory(
                session,
                uuid4(),
                MemoryCreate(
                    scope="user_private",
                    owner_agent_id=agent_id,
                    memory_type="fact",
                    title="Private",
                    summary="Human only",
                    content=MemoryContent(),
                ),
            )
        assert exc.value.status_code == 403
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_h5_second_evaluation_on_same_revision_cannot_receive_conflicting_final_review():
    """H5: Only one final human review is allowed per Candidate revision."""
    assert "uq_candidate_evaluation_reviews_candidate_revision" in {
        item.name for item in SkillCandidateEvaluationReview.__table__.constraints
    }

    org_id = uuid4()
    candidate_id = uuid4()
    evaluation_id = uuid4()
    revision_id = uuid4()
    agent_id = uuid4()
    evaluation = SimpleNamespace(
        id=evaluation_id,
        organization_id=org_id,
        candidate_id=candidate_id,
        revision_id=revision_id,
        candidate_revision=1,
        candidate_content_hash="a" * 64,
        status="passed",
        result_hash="b" * 64,
    )
    candidate = SimpleNamespace(
        id=candidate_id,
        organization_id=org_id,
        source_agent_id=agent_id,
        owner_issuer="orgos",
        owner_subject_id="human:owner",
        status="approved_for_evaluation",
        current_revision=1,
    )
    grant = SimpleNamespace(id=uuid4(), status="active")
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[evaluation, candidate, None, grant, uuid4()]),
        commit=AsyncMock(),
    )
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "human:reviewer",
        "actor_type": "human",
        "agent_ids": [str(agent_id)],
    })
    try:
        with pytest.raises(HTTPException) as exc:
            await create_evaluation_review(
                session,
                org_id,
                candidate_id,
                evaluation_id,
                CandidateEvaluationReviewCreate(
                    decision="approved_for_release",
                    expected_revision=1,
                    expected_report_hash="c" * 64,
                    idempotency_key="review-second-eval-0001",
                ),
            )
        assert exc.value.status_code == 409
        session.commit.assert_not_awaited()
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_h6_second_human_cannot_bind_already_actively_bound_user_agent():
    """H6: Active ExperienceOwnerBinding enforces 1:1 user_agent ownership per organization."""
    assert "uq_experience_owner_bindings_active_user_agent" in {
        idx.name for idx in ExperienceOwnerBinding.__table__.indexes
    }
    org_id = uuid4()
    agent_id = uuid4()
    other_binding = SimpleNamespace(
        id=uuid4(),
        organization_id=org_id,
        owner_issuer="orgos",
        owner_subject_id="human:alice",
        user_agent_id=agent_id,
        status="active",
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[SimpleNamespace(id=agent_id), other_binding]),
        flush=AsyncMock(),
    )
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "human:bob",
        "actor_type": "human",
        "agent_ids": [str(agent_id)],
    })
    try:
        with pytest.raises(HTTPException) as exc:
            await create_experience_owner_binding(session, org_id, agent_id)
        assert exc.value.status_code == 409
        session.flush.assert_not_awaited()
    finally:
        current_actor_context.reset(token)


@pytest.mark.asyncio
async def test_m2_read_only_release_endpoints_do_not_acquire_for_update_locks(monkeypatch):
    """M2: list_release_grants and list_release_lifecycle_events must not lock skill_releases FOR UPDATE."""
    import orgos_api.skill_release_governance_service as service

    captured_sql = []

    class CaptureSession:
        async def scalar(self, statement):
            captured_sql.append(str(statement))
            return SimpleNamespace(id=uuid4())

        async def scalars(self, statement):
            captured_sql.append(str(statement))
            return _ScalarRows([])

    monkeypatch.setattr(service, "verify_skill_release_integrity", lambda _r: None)
    await list_release_grants(CaptureSession(), uuid4(), uuid4())
    await list_release_lifecycle_events(CaptureSession(), uuid4(), uuid4())
    assert all("FOR UPDATE" not in sql for sql in captured_sql)
    assert any("skill_release_lifecycle_events.sequence_no ASC" in sql for sql in captured_sql)


@pytest.mark.asyncio
async def test_m3_published_release_can_be_granted_and_approved_for_second_channel(monkeypatch):
    """M3: A published Release can receive publish grant/approval for another Channel, never if deprecated."""
    import orgos_api.skill_release_governance_service as service

    org_id = uuid4()
    release = SimpleNamespace(
        id=uuid4(),
        skill_id=uuid4(),
        package_hash="a" * 64,
        prepared_by_issuer="orgos",
        prepared_by_subject_id="human:preparer",
        review_id=uuid4(),
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[None, None]),
        add=MagicMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(service, "_human", lambda: ("orgos", "human:manager"))
    monkeypatch.setattr(service, "_require_release", AsyncMock(return_value=release))
    monkeypatch.setattr(service, "get_release_lifecycle_state", AsyncMock(return_value="published"))

    grant = await create_release_grant(
        session,
        org_id,
        release.id,
        SkillReleaseGrantCreate(
            permission="publish_skill_release",
            grantee_subject_id="human:approver-2",
            idempotency_key="grant-second-channel-001",
        ),
    )
    assert grant.permission == "publish_skill_release"

    # Approving a second channel where current_release_id is None succeeds from "published".
    review = SimpleNamespace(reviewer_issuer="orgos", reviewer_subject_id="human:reviewer")
    skill = SimpleNamespace(owner_issuer="orgos", owner_subject_id="human:owner")
    stable_channel = SimpleNamespace(version=0, current_release_id=None)
    session2 = SimpleNamespace(
        scalar=AsyncMock(side_effect=[None, review, skill]),
        add=MagicMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(service, "_human", lambda: ("orgos", "human:approver-2"))
    monkeypatch.setattr(service, "_require_grant", AsyncMock(return_value=grant))
    monkeypatch.setattr(service, "_ensure_channel", AsyncMock(return_value=stable_channel))
    approval = await approve_release_publication(
        session2,
        org_id,
        release.id,
        SkillReleaseApprovalCreate(
            channel="stable",
            expected_channel_version=0,
            idempotency_key="approve-second-channel-001",
        ),
    )
    assert approval.channel == "stable"

    # Reserved channel "all" and blank idempotency keys are rejected by schema validation.
    with pytest.raises(ValidationError):
        SkillReleaseApprovalCreate(
            channel="all",
            expected_channel_version=0,
            idempotency_key="approve-all-channel-001",
        )
    with pytest.raises(ValidationError):
        SkillReleasePublish(
            approval_id=uuid4(),
            expected_channel_version=0,
            idempotency_key="        ",
        )


def test_m5_validate_sandbox_result_enforces_mandatory_checks_and_status_consistency():
    """M5: Malformed, duplicate, missing mandatory, or contradictory Sandbox checks are rejected."""
    evaluation = SimpleNamespace(
        suite_version=SUITE_VERSION,
        suite_hash="a" * 64,
        fixture_set_hash="b" * 64,
    )
    valid_checks = [
        {"check_key": key, "status": "passed", "diagnostic_code": "ok"}
        for key in SUITE_DEFINITION["mandatory_checks"]
    ]
    base = {
        "suite_version": SUITE_VERSION,
        "suite_hash": "a" * 64,
        "fixture_set_hash": "b" * 64,
        "status": "passed",
        "checks": valid_checks,
    }
    assert _validate_sandbox_result(evaluation, base) is True
    # Missing mandatory check
    assert _validate_sandbox_result(evaluation, {**base, "checks": valid_checks[:-1]}) is False
    # Duplicate check_key
    assert _validate_sandbox_result(evaluation, {**base, "checks": valid_checks + [valid_checks[0]]}) is False
    # Contradictory status ("passed" when a check failed)
    failed_checks = [{**valid_checks[0], "status": "failed"}, *valid_checks[1:]]
    contradictory = {**base, "status": "passed", "checks": failed_checks}
    assert _validate_sandbox_result(evaluation, contradictory) is False
    assert _validate_sandbox_result(evaluation, {**base, "status": "failed", "checks": failed_checks}) is True
    # Malformed check item
    assert _validate_sandbox_result(evaluation, {**base, "checks": [{"bad": "shape"}]}) is False


@pytest.mark.asyncio
async def test_m7_get_evaluation_report_is_strictly_read_only():
    """M7: GET .../report returns 404 when report is not materialized and never mutates DB."""
    org_id = uuid4()
    candidate_id = uuid4()
    evaluation_id = uuid4()
    agent_id = uuid4()
    candidate = SimpleNamespace(id=candidate_id, source_agent_id=agent_id)
    evaluation = SimpleNamespace(id=evaluation_id, status="passed")
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[candidate, evaluation, None]),
        add=MagicMock(),
        commit=AsyncMock(),
    )
    token = current_actor_context.set({
        "iss": "orgos",
        "sub": "human:owner",
        "actor_type": "human",
        "agent_ids": [str(agent_id)],
    })
    try:
        with pytest.raises(HTTPException) as exc:
            await get_evaluation_report(session, org_id, candidate_id, evaluation_id)
        assert exc.value.status_code == 404
        session.add.assert_not_called()
        session.commit.assert_not_awaited()
    finally:
        current_actor_context.reset(token)
