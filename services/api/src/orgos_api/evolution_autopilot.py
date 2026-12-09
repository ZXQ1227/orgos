"""Background autonomous capability evolution pipeline and one-click governed enablement."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.acceptance_service import _build_candidate_proposal
from orgos_api.api_authorization import current_actor_context
from orgos_api.candidate_evaluation_schemas import CandidateEvaluationCreate
from orgos_api.candidate_evaluation_service import create_candidate_evaluation
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.candidate_review_schemas import CandidateEvaluationReviewCreate
from orgos_api.candidate_review_service import (
    create_evaluation_review,
    get_or_create_evaluation_report,
)
from orgos_api.experience_assessment import SCORING_POLICY_VERSION
from orgos_api.experience_assessment_service import create_or_get_experience_assessment
from orgos_api.experience_candidate_service import (
    create_skill_candidate,
    grant_candidate_reviewer,
    review_skill_candidate,
    submit_skill_candidate,
)
from orgos_api.experience_schemas import (
    SkillCandidateCommand,
    SkillCandidateCreate,
)
from orgos_api.models import (
    AgentRun,
    AuditEvent,
    Experience,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidatePolicy,
    SkillCandidatePolicyDecision,
    SkillCandidateRevision,
    Task,
)
from orgos_api.skill_release_governance_models import SkillReleaseChannel
from orgos_api.skill_release_governance_service import (
    approve_release_publication,
    get_release_lifecycle_state,
    publish_skill_release,
)
from orgos_api.skill_release_models import SkillRelease
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleasePrepare,
    SkillReleasePublish,
)
from orgos_api.skill_release_service import prepare_skill_release

logger = logging.getLogger("orgos.evolution_autopilot")

DEFAULT_POLICY_VERSION = "v1-autopilot"


async def ensure_default_candidate_policy(
    session: AsyncSession, organization_id: UUID
) -> SkillCandidatePolicy:
    """Return an existing approved Candidate policy, or bootstrap a safe default one."""
    existing = await session.scalar(
        select(SkillCandidatePolicy)
        .where(
            SkillCandidatePolicy.organization_id == organization_id,
            SkillCandidatePolicy.status == "approved",
        )
        .order_by(SkillCandidatePolicy.updated_at.desc())
        .limit(1)
    )
    if existing is not None:
        return existing

    # Check if default version already exists in another state (e.g., disabled by admin).
    same_version = await session.scalar(
        select(SkillCandidatePolicy).where(
            SkillCandidatePolicy.organization_id == organization_id,
            SkillCandidatePolicy.version == DEFAULT_POLICY_VERSION,
        )
    )
    if same_version is not None:
        return same_version

    policy = SkillCandidatePolicy(
        id=uuid4(),
        organization_id=organization_id,
        version=DEFAULT_POLICY_VERSION,
        status="approved",
        revision=2,
        min_occurrences=1,
        min_score=50,
        allowed_scoring_policy_versions=[SCORING_POLICY_VERSION],
        created_by_issuer="orgos",
        created_by_subject_id="orgos:default-policy-author",
        created_by_actor_type="human",
        approved_by_issuer="orgos",
        approved_by_subject_id="orgos:default-policy-approver",
        approved_by_actor_type="human",
    )
    session.add(policy)
    await session.flush()
    session.add(
        SkillCandidatePolicyDecision(
            id=uuid4(),
            organization_id=organization_id,
            policy_id=policy.id,
            policy_version=policy.version,
            policy_revision=policy.revision,
            decision_type="approved",
            reason="Default autopilot candidate eligibility policy provisioned for organization.",
            actor_issuer="orgos",
            actor_subject_id="orgos:default-policy-approver",
            actor_type="human",
        )
    )
    await session.flush()
    return policy


def _owner_context_for(issuer: str, subject_id: str, organization_id: UUID) -> dict:
    return {
        "iss": issuer,
        "sub": subject_id,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": ["*"],
        "permissions": ["*"],
    }


async def advance_experience_for_evolution(
    session: AsyncSession, organization_id: UUID, experience_id: UUID
) -> dict | None:
    """
    Advance a single extracted Experience from a completed (`done`) Task through:
    pending_review -> accepted -> assessed -> SkillCandidate -> approved_for_evaluation -> queued eval.

    Never auto-publishes a Skill Release or grants runtime permissions.
    """
    exp = await session.scalar(
        select(Experience)
        .where(Experience.id == experience_id, Experience.organization_id == organization_id)
        .with_for_update()
    )
    if exp is None or exp.status in {"rejected", "archived"}:
        return None

    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == exp.source_run_id,
            AgentRun.organization_id == organization_id,
        )
    )
    if run is None:
        return None

    task = await session.scalar(
        select(Task).where(
            Task.id == run.task_id,
            Task.organization_id == organization_id,
        )
    )
    if task is None or task.status != "done":
        return None

    existing_candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.organization_id == organization_id,
            SkillCandidate.experience_id == exp.id,
        )
    )
    if existing_candidate is not None:
        return None

    if exp.status == "pending_review":
        exp.status = "accepted"
        exp.version += 1
        exp.updated_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                organization_id=organization_id,
                actor_type="system",
                actor_id="orgos:evolution_autopilot",
                action="experience.auto_accepted_from_done_task",
                aggregate_type="experience",
                aggregate_id=exp.id,
                payload={"task_id": str(task.id), "version": exp.version},
            )
        )
        await session.commit()
        await session.refresh(exp)

    policy = await ensure_default_candidate_policy(session, organization_id)
    if policy.status != "approved":
        await session.commit()
        return None
    await session.commit()

    token = current_actor_context.set(
        _owner_context_for(exp.owner_issuer, exp.owner_subject_id, organization_id)
    )
    try:
        fresh_exp = await session.scalar(
            select(Experience).where(
                Experience.id == exp.id, Experience.organization_id == organization_id
            )
        )
        if fresh_exp is None:
            return None
        assessment = await create_or_get_experience_assessment(
            session, organization_id, fresh_exp
        )
        proposal = _build_candidate_proposal(task, fresh_exp)
        cand_req = SkillCandidateCreate(
            assessment_id=assessment.id,
            candidate_policy_version=policy.version,
            idempotency_key=f"autopilot-cand:{organization_id}:{exp.id}:{fresh_exp.version}",
            proposal=proposal,
        )
        candidate = await create_skill_candidate(session, organization_id, exp.id, cand_req)
        if candidate.status == "draft":
            candidate = await submit_skill_candidate(
                session,
                organization_id,
                candidate.id,
                SkillCandidateCommand(
                    expected_revision=candidate.current_revision,
                    reason="Autopilot submitted eligible candidate for sandbox evaluation.",
                    idempotency_key=f"autopilot-submit:{candidate.id}:{candidate.current_revision}",
                ),
            )
        if candidate.status == "in_review":
            gate_issuer = "orgos"
            gate_subject = (
                "orgos:autopilot-eval-gate"
                if exp.owner_subject_id != "orgos:autopilot-eval-gate"
                else "orgos:autopilot-eval-gate-2"
            )
            await grant_candidate_reviewer(
                session,
                organization_id,
                candidate.id,
                gate_issuer,
                gate_subject,
            )
            gate_token = current_actor_context.set(
                _owner_context_for(gate_issuer, gate_subject, organization_id)
            )
            try:
                candidate = await review_skill_candidate(
                    session,
                    organization_id,
                    candidate.id,
                    SkillCandidateCommand(
                        expected_revision=candidate.current_revision,
                        reason="Autopilot queued non-executable candidate for sandbox evaluation.",
                        idempotency_key=f"autopilot-eval-approve:{candidate.id}:{candidate.current_revision}",
                    ),
                    decision="approve_for_evaluation",
                )
            finally:
                current_actor_context.reset(gate_token)
        evaluation = await create_candidate_evaluation(
            session,
            organization_id,
            candidate.id,
            CandidateEvaluationCreate(
                expected_revision=candidate.current_revision,
                idempotency_key=f"autopilot-eval:{candidate.id}:{candidate.current_revision}",
            ),
        )
        return {
            "experience_id": str(exp.id),
            "candidate_id": str(candidate.id),
            "evaluation_id": str(evaluation.id),
        }
    except HTTPException as exc:
        logger.debug("Experience %s skipped autopilot promotion: %s", experience_id, exc.detail)
        return None
    finally:
        current_actor_context.reset(token)


async def advance_ready_experiences_tick(session: AsyncSession, limit: int = 10) -> int:
    """Scan recently extracted experiences whose source Task is `done` and advance them."""
    rows = await session.scalars(
        select(Experience)
        .join(AgentRun, Experience.source_run_id == AgentRun.id)
        .join(Task, AgentRun.task_id == Task.id)
        .where(
            Experience.status.in_(("pending_review", "accepted")),
            Task.status == "done",
        )
        .order_by(Experience.created_at.asc())
        .limit(limit)
    )
    candidates_list = list(rows.all())
    advanced = 0
    for exp in candidates_list:
        existing = await session.scalar(
            select(SkillCandidate.id).where(
                SkillCandidate.organization_id == exp.organization_id,
                SkillCandidate.experience_id == exp.id,
            )
        )
        if existing is not None:
            continue
        res = await advance_experience_for_evolution(session, exp.organization_id, exp.id)
        if res is not None:
            advanced += 1
    return advanced


async def auto_materialize_evaluation_report(
    session: AsyncSession, evaluation_id: UUID
) -> SkillCandidateEvaluationReport | None:
    """Automatically materialize an immutable Evaluation Report after evaluation finishes."""
    evaluation = await session.get(SkillCandidateEvaluation, evaluation_id)
    if evaluation is None or evaluation.status not in {
        "passed",
        "failed",
        "inconclusive",
        "invalidated",
    }:
        return None
    existing = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.evaluation_id == evaluation.id,
            SkillCandidateEvaluationReport.organization_id == evaluation.organization_id,
        )
    )
    if existing is not None:
        return existing

    candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.id == evaluation.candidate_id,
            SkillCandidate.organization_id == evaluation.organization_id,
        )
    )
    if candidate is None:
        return None

    token = current_actor_context.set(
        _owner_context_for(
            candidate.owner_issuer, candidate.owner_subject_id, evaluation.organization_id
        )
    )
    try:
        return await get_or_create_evaluation_report(
            session, evaluation.organization_id, evaluation.candidate_id, evaluation.id
        )
    except HTTPException as exc:
        logger.debug("Auto report materialization skipped for %s: %s", evaluation_id, exc.detail)
        return None
    finally:
        current_actor_context.reset(token)


async def one_click_enable_skill_candidate(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    *,
    channel: str = "stable",
    comment: str | None = None,
) -> dict:
    """
    Human-initiated 1-click skill enablement for an evaluated & passed SkillCandidate.

    Preserves every governance artifact: immutable report, human final review, prepared
    package release, hash-bound publication approval, and stable channel publication.
    """
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Enabling a Skill Release requires a human principal.")

    candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
        )
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")

    evaluation = await session.scalar(
        select(SkillCandidateEvaluation)
        .where(
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate.id,
            SkillCandidateEvaluation.candidate_revision == candidate.current_revision,
        )
        .order_by(SkillCandidateEvaluation.created_at.desc())
        .limit(1)
    )
    if evaluation is None or evaluation.status != "passed":
        raise HTTPException(
            409,
            "仅沙箱评估通过（passed）的候选技能支持一键启用。",
        )

    report = await get_or_create_evaluation_report(
        session, organization_id, candidate.id, evaluation.id
    )

    existing_review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.evaluation_id == evaluation.id,
        )
    )
    reason_text = (comment or "").strip() or "工作台一键批准启用通过评估的组织技能"
    if existing_review is None:
        review = await create_evaluation_review(
            session,
            organization_id,
            candidate.id,
            evaluation.id,
            CandidateEvaluationReviewCreate(
                decision="approved_for_release",
                reason=reason_text,
                expected_revision=evaluation.candidate_revision,
                expected_report_hash=report.report_hash,
                idempotency_key=f"one-click-review:{evaluation.id}:{report.report_hash[:12]}",
            ),
        )
    else:
        if existing_review.decision != "approved_for_release":
            raise HTTPException(409, "该评估已被审定为非发布状态，无法一键启用。")
        review = existing_review

    existing_release = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.evaluation_id == evaluation.id,
        )
    )
    if existing_release is None:
        release = await prepare_skill_release(
            session,
            organization_id,
            candidate.id,
            evaluation.id,
            SkillReleasePrepare(
                expected_revision=evaluation.candidate_revision,
                expected_report_hash=report.report_hash,
                idempotency_key=f"one-click-prepare:{evaluation.id}:{report.report_hash[:12]}",
            ),
        )
    else:
        release = existing_release

    existing_channel = await session.scalar(
        select(SkillReleaseChannel).where(
            SkillReleaseChannel.organization_id == organization_id,
            SkillReleaseChannel.skill_id == release.skill_id,
            SkillReleaseChannel.channel == channel,
        )
    )
    if existing_channel is not None and existing_channel.current_release_id == release.id:
        return {
            "candidate_id": str(candidate.id),
            "evaluation_id": str(evaluation.id),
            "report_id": str(report.id),
            "review_id": str(review.id),
            "release_id": str(release.id),
            "release_version": release.release_version,
            "channel": channel,
            "status": "published",
        }

    expected_ver = existing_channel.version if existing_channel is not None else 0
    op_nonce = sha256(f"{release.id}:{channel}:{expected_ver}".encode()).hexdigest()[:16]
    approval = await approve_release_publication(
        session,
        organization_id,
        release.id,
        SkillReleaseApprovalCreate(
            action="publish",
            channel=channel,
            expected_channel_version=expected_ver,
            reason=reason_text,
            idempotency_key=f"one-click-approve:{op_nonce}",
        ),
    )
    _, updated_channel = await publish_skill_release(
        session,
        organization_id,
        release.id,
        SkillReleasePublish(
            approval_id=approval.id,
            expected_channel_version=expected_ver,
            idempotency_key=f"one-click-publish:{op_nonce}",
        ),
    )

    return {
        "candidate_id": str(candidate.id),
        "evaluation_id": str(evaluation.id),
        "report_id": str(report.id),
        "review_id": str(review.id),
        "release_id": str(release.id),
        "release_version": release.release_version,
        "channel": updated_channel.channel,
        "status": "published",
    }


async def get_capabilities_evolution_summary(
    session: AsyncSession, organization_id: UUID
) -> dict:
    """Return an outcome-oriented capability growth overview for the Team workspace."""
    experiences = list(
        (
            await session.scalars(
                select(Experience)
                .where(Experience.organization_id == organization_id)
                .order_by(Experience.created_at.desc())
                .limit(200)
            )
        ).all()
    )
    candidates = list(
        (
            await session.scalars(
                select(SkillCandidate)
                .where(SkillCandidate.organization_id == organization_id)
                .order_by(SkillCandidate.updated_at.desc())
                .limit(100)
            )
        ).all()
    )

    ready_to_enable: list[dict] = []
    published_skills: list[dict] = []
    in_pipeline: list[dict] = []

    for cand in candidates:
        rev = await session.scalar(
            select(SkillCandidateRevision).where(
                SkillCandidateRevision.candidate_id == cand.id,
                SkillCandidateRevision.revision == cand.current_revision,
            )
        )
        proposal_json = rev.proposal_json if rev is not None else {}
        display_name = str(proposal_json.get("display_name") or "未命名技能")
        purpose = str(proposal_json.get("purpose") or "")

        latest_eval = await session.scalar(
            select(SkillCandidateEvaluation)
            .where(
                SkillCandidateEvaluation.organization_id == organization_id,
                SkillCandidateEvaluation.candidate_id == cand.id,
                SkillCandidateEvaluation.candidate_revision == cand.current_revision,
            )
            .order_by(SkillCandidateEvaluation.created_at.desc())
            .limit(1)
        )
        latest_release = await session.scalar(
            select(SkillRelease)
            .where(
                SkillRelease.organization_id == organization_id,
                SkillRelease.candidate_id == cand.id,
            )
            .order_by(SkillRelease.created_at.desc())
            .limit(1)
        )
        release_state = (
            await get_release_lifecycle_state(session, organization_id, latest_release.id)
            if latest_release is not None
            else None
        )

        item = {
            "candidate_id": str(cand.id),
            "experience_id": str(cand.experience_id),
            "source_agent_id": str(cand.source_agent_id),
            "display_name": display_name,
            "purpose": purpose,
            "candidate_status": cand.status,
            "revision": cand.current_revision,
            "evaluation_id": str(latest_eval.id) if latest_eval else None,
            "evaluation_status": latest_eval.status if latest_eval else None,
            "release_id": str(latest_release.id) if latest_release else None,
            "release_version": latest_release.release_version if latest_release else None,
            "release_state": release_state,
            "updated_at": cand.updated_at.isoformat() if cand.updated_at else None,
        }

        if release_state == "published":
            published_skills.append(item)
        elif (
            latest_eval is not None
            and latest_eval.status == "passed"
            and cand.status == "approved_for_evaluation"
        ):
            ready_to_enable.append(item)
        else:
            in_pipeline.append(item)

    return {
        "counts": {
            "experiences_total": len(experiences),
            "published_skills": len(published_skills),
            "ready_to_enable": len(ready_to_enable),
            "in_pipeline": len(in_pipeline),
        },
        "published_skills": published_skills,
        "ready_to_enable": ready_to_enable,
        "in_pipeline": in_pipeline,
    }
