"""Task acceptance, rejection feedback loop, and capability calibration service."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from orgos_domain.tasks import TaskStatus
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import (
    current_actor_context,
    current_actor_identity,
    require_current_agent_scope,
)
from orgos_api.experience_assessment_service import create_or_get_experience_assessment
from orgos_api.experience_candidate_service import create_skill_candidate
from orgos_api.experience_schemas import (
    SkillCandidateCreate,
    SkillCandidateOutputSchema,
    SkillCandidateProposal,
    SkillCandidateProposalStep,
)
from orgos_api.experience_service import _experience_owner_filter
from orgos_api.models import (
    AgentCapability,
    AgentInstance,
    AgentRun,
    AgentRunDeliverable,
    AuditEvent,
    Experience,
    ExperienceAssessment,
    ExperienceOccurrence,
    SkillCandidate,
    SkillCandidatePolicy,
    Task,
)
from orgos_api.schemas import TaskAcceptRequest, TaskRead, TaskRejectRequest
from orgos_api.task_orchestrator import (
    _build_draft_skill,
    orchestrate_task_start,
    wake_dependent_tasks,
)


def _current_human_actor() -> dict | None:
    actor = current_actor_context.get()
    if (
        actor is None
        or actor.get("actor_type") != "human"
        or actor.get("delegation") is not None
    ):
        return None
    return actor


def _build_candidate_proposal(task: Task, experience: Experience) -> SkillCandidateProposal:
    """Build an inert, declarative SkillCandidateProposal from Task + Experience."""
    draft = task.draft_skill_json or {}
    raw_name = (
        draft.get("display_name")
        or experience.title
        or task.title
    )
    display_name = str(raw_name).strip()[:120] or "Reusable Task Skill"
    raw_purpose = (
        experience.summary
        or draft.get("purpose")
        or task.description
        or task.title
    )
    purpose = str(raw_purpose).strip()[:2000] or display_name

    triggers = [f"Task matching: {task.title[:160]}"]
    for req in task.required_capabilities or []:
        code = str(req.get("code", "")).strip()
        if code and len(triggers) < 10:
            triggers.append(f"Requires capability: {code}")

    steps: list[SkillCandidateProposalStep] = [
        SkillCandidateProposalStep(
            kind="instruction",
            description=f"Review task goal and constraints: {purpose[:400]}",
        ),
    ]
    for criterion in (task.acceptance_criteria or [])[:8]:
        text = str(criterion).strip()
        if text:
            steps.append(
                SkillCandidateProposalStep(
                    kind="condition",
                    description=f"Verify acceptance criterion: {text[:400]}",
                )
            )
    steps.append(
        SkillCandidateProposalStep(
            kind="human_review",
            description="Submit structured deliverable for human acceptance review.",
        )
    )
    steps.append(
        SkillCandidateProposalStep(
            kind="output",
            description="Produce final Markdown deliverable satisfying all acceptance criteria.",
        )
    )

    return SkillCandidateProposal(
        display_name=display_name,
        purpose=purpose,
        trigger_conditions=triggers,
        required_inputs=[],
        steps=steps,
        allowed_tool_codes=[],
        expected_output=SkillCandidateOutputSchema(format="markdown", fields=[]),
        failure_modes=["Incomplete evidence or unmet acceptance criteria."],
        stop_conditions=["Acceptance criteria verified and deliverable produced."],
        escalation_conditions=["High-risk action or missing authorization requires human approval."],
        limitations=[
            "Declarative skill proposal; requires evaluation and governed release "
            "before runtime binding."
        ],
        excluded_scenarios=["Unapproved privileged tool execution."],
    )


async def _task_owned_experiences(
    session: AsyncSession,
    organization_id: UUID,
    run_ids: list[UUID],
) -> list[Experience]:
    if not run_ids:
        return []
    actor = _current_human_actor()
    if actor is None:
        return []
    occ_exp_ids = list(
        (
            await session.scalars(
                select(ExperienceOccurrence.experience_id).where(
                    ExperienceOccurrence.organization_id == organization_id,
                    ExperienceOccurrence.source_run_id.in_(run_ids),
                )
            )
        ).all()
    )
    if not occ_exp_ids:
        rows = await session.scalars(
            select(Experience)
            .where(
                Experience.organization_id == organization_id,
                Experience.source_run_id.in_(run_ids),
                _experience_owner_filter(Experience, organization_id, actor),
            )
            .order_by(Experience.created_at.desc())
        )
        return list(rows.all())
    rows = await session.scalars(
        select(Experience)
        .where(
            Experience.organization_id == organization_id,
            Experience.id.in_(occ_exp_ids),
            _experience_owner_filter(Experience, organization_id, actor),
        )
        .order_by(Experience.created_at.desc())
    )
    return list(rows.all())


async def get_task_review_context(
    session: AsyncSession,
    organization_id: UUID,
    task_id: UUID,
) -> dict:
    """Return deliverables, experiences, assessments, candidates, and capabilities for review."""
    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.owner_agent_id is not None:
        require_current_agent_scope(str(task.owner_agent_id))

    runs = list(
        (
            await session.scalars(
                select(AgentRun)
                .where(
                    AgentRun.organization_id == organization_id,
                    AgentRun.task_id == task.id,
                )
                .order_by(AgentRun.created_at.desc())
            )
        ).all()
    )
    run_ids = [r.id for r in runs]
    latest_run = runs[0] if runs else None

    deliverables: list[dict] = []
    if run_ids:
        deliv_rows = (
            await session.scalars(
                select(AgentRunDeliverable)
                .where(
                    AgentRunDeliverable.organization_id == organization_id,
                    AgentRunDeliverable.run_id.in_(run_ids),
                )
                .order_by(AgentRunDeliverable.created_at.desc())
                .limit(10)
            )
        ).all()
        deliverables = [
            {
                "id": str(item.id),
                "run_id": str(item.run_id),
                "kind": item.kind,
                "title": item.title,
                "content_markdown": item.content,
                "content_hash": item.content_hash,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in deliv_rows
        ]

    experiences = await _task_owned_experiences(session, organization_id, run_ids)
    exp_items: list[dict] = []
    for exp in experiences:
        assessment = await session.scalar(
            select(ExperienceAssessment)
            .where(
                ExperienceAssessment.organization_id == organization_id,
                ExperienceAssessment.experience_id == exp.id,
            )
            .order_by(ExperienceAssessment.assessed_at.desc())
            .limit(1)
        )
        candidate = await session.scalar(
            select(SkillCandidate)
            .where(
                SkillCandidate.organization_id == organization_id,
                SkillCandidate.experience_id == exp.id,
            )
            .order_by(SkillCandidate.created_at.desc())
            .limit(1)
        )
        exp_items.append(
            {
                "id": str(exp.id),
                "experience_type": exp.experience_type,
                "title": exp.title,
                "summary": exp.summary,
                "status": exp.status,
                "confidence": exp.confidence,
                "version": exp.version,
                "latest_assessment": (
                    {
                        "id": str(assessment.id),
                        "score": assessment.score,
                        "integrity_status": assessment.integrity_status,
                        "scoring_policy_version": assessment.scoring_policy_version,
                    }
                    if assessment is not None
                    else None
                ),
                "linked_candidate": (
                    {
                        "id": str(candidate.id),
                        "status": candidate.status,
                        "current_revision": candidate.current_revision,
                    }
                    if candidate is not None
                    else None
                ),
            }
        )

    capabilities: list[dict] = []
    owner_agent = None
    if task.owner_agent_id is not None:
        owner_agent = await session.get(AgentInstance, task.owner_agent_id)
        cap_rows = (
            await session.scalars(
                select(AgentCapability)
                .where(
                    AgentCapability.organization_id == organization_id,
                    AgentCapability.agent_id == task.owner_agent_id,
                )
                .order_by(AgentCapability.code)
            )
        ).all()
        capabilities = [
            {
                "id": str(cap.id),
                "code": cap.code,
                "proficiency": cap.proficiency,
                "verified": cap.verified,
                "status": cap.status,
                "evidence": cap.evidence,
            }
            for cap in cap_rows
        ]

    approved_policies = list(
        (
            await session.scalars(
                select(SkillCandidatePolicy)
                .where(
                    SkillCandidatePolicy.organization_id == organization_id,
                    SkillCandidatePolicy.status == "approved",
                )
                .order_by(SkillCandidatePolicy.updated_at.desc())
                .limit(5)
            )
        ).all()
    )

    return {
        "task_id": str(task.id),
        "status": task.status,
        "attention_reason": task.attention_reason,
        "auto_provisioned_agent": task.auto_provisioned_agent,
        "draft_skill_json": task.draft_skill_json,
        "last_review_feedback": task.last_review_feedback,
        "acceptance_criteria": list(task.acceptance_criteria or []),
        "owner_agent": (
            {
                "id": str(owner_agent.id),
                "display_name": owner_agent.display_name,
                "status": owner_agent.status,
                "provider": owner_agent.provider,
                "model": owner_agent.model,
            }
            if owner_agent is not None
            else None
        ),
        "latest_run": (
            {
                "id": str(latest_run.id),
                "status": latest_run.status,
                "attempt_count": latest_run.attempt_count,
                "error_code": latest_run.error_code,
                "error_message": latest_run.error_message,
                "completed_at": latest_run.completed_at.isoformat() if latest_run.completed_at else None,
            }
            if latest_run is not None
            else None
        ),
        "deliverables": deliverables,
        "experiences": exp_items,
        "agent_capabilities": capabilities,
        "approved_candidate_policies": [
            {
                "version": p.version,
                "min_occurrences": p.min_occurrences,
                "min_score": p.min_score,
            }
            for p in approved_policies
        ],
    }


async def accept_task(
    session: AsyncSession,
    organization_id: UUID,
    task_id: UUID,
    data: TaskAcceptRequest,
) -> dict:
    """
    Accept a task in `review`:
    1. Transition `review -> done` and audit acceptance.
    2. Accept selected (or all pending) task-linked experiences.
    3. Verify & calibrate assigned Agent's capabilities with deliverable evidence.
    4. Optionally promote accepted experiences into draft SkillCandidates (governed, never auto-published).
    5. Wake dependent downstream tasks automatically.
    """
    task = await session.scalar(
        select(Task)
        .where(Task.id == task_id, Task.organization_id == organization_id)
        .with_for_update()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.owner_agent_id is not None:
        require_current_agent_scope(str(task.owner_agent_id))
    if task.status != TaskStatus.REVIEW.value:
        raise HTTPException(
            status_code=409,
            detail=f"Task cannot be accepted from status '{task.status}'; expected 'review'.",
        )
    if not task.acceptance_criteria:
        raise HTTPException(status_code=422, detail="Task requires non-empty acceptance criteria.")

    actor_type, actor_id = current_actor_identity()
    comment = (data.comment or "").strip() or None

    runs = list(
        (
            await session.scalars(
                select(AgentRun)
                .where(
                    AgentRun.organization_id == organization_id,
                    AgentRun.task_id == task.id,
                )
                .order_by(AgentRun.created_at.desc())
            )
        ).all()
    )
    run_ids = [r.id for r in runs]
    latest_deliverable = (
        await session.scalar(
            select(AgentRunDeliverable)
            .where(
                AgentRunDeliverable.organization_id == organization_id,
                AgentRunDeliverable.run_id.in_(run_ids),
            )
            .order_by(AgentRunDeliverable.created_at.desc())
            .limit(1)
        )
        if run_ids
        else None
    )

    # 1. Transition task to done
    task.status = TaskStatus.DONE.value
    task.attention_reason = None
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action="task.accepted",
            aggregate_type="task",
            aggregate_id=task.id,
            payload={
                "from": TaskStatus.REVIEW.value,
                "to": TaskStatus.DONE.value,
                "comment": comment,
                "deliverable_hash": latest_deliverable.content_hash if latest_deliverable else None,
            },
        )
    )

    # 2. Accept selected (or all pending_review) owned experiences
    owned_experiences = await _task_owned_experiences(session, organization_id, run_ids)
    selected_ids = set(data.accept_experience_ids)
    accepted_experiences: list[Experience] = []
    accepted_experience_ids: list[str] = []
    now = datetime.now(UTC)

    for exp in owned_experiences:
        if selected_ids and exp.id not in selected_ids:
            continue
        if exp.status == "pending_review":
            exp.status = "accepted"
            exp.version += 1
            exp.updated_at = now
            session.add(
                AuditEvent(
                    organization_id=organization_id,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    action="experience.accepted",
                    aggregate_type="experience",
                    aggregate_id=exp.id,
                    payload={
                        "task_id": str(task.id),
                        "reason": comment or "Accepted during task review.",
                        "version": exp.version,
                    },
                )
            )
            accepted_experiences.append(exp)
            accepted_experience_ids.append(str(exp.id))
        elif exp.status == "accepted":
            accepted_experiences.append(exp)

    # 3. Calibrate & verify assigned Agent capabilities with deliverable evidence
    calibrated_capabilities: list[dict] = []
    if data.verify_agent_capabilities and task.owner_agent_id is not None:
        evidence_ref = (
            f"deliverable:{latest_deliverable.content_hash[:16]}:task:{task.id}"
            if latest_deliverable is not None
            else f"task_acceptance:{task.id}"
        )
        target_codes = {
            str(item.get("code", "")).strip()
            for item in (task.required_capabilities or [])
            if item.get("code")
        }
        draft_code = (task.draft_skill_json or {}).get("code")
        if draft_code and isinstance(draft_code, str) and task.auto_provisioned_agent:
            target_codes.add(draft_code.strip())

        existing_caps = list(
            (
                await session.scalars(
                    select(AgentCapability).where(
                        AgentCapability.organization_id == organization_id,
                        AgentCapability.agent_id == task.owner_agent_id,
                    )
                )
            ).all()
        )
        cap_by_code = {cap.code: cap for cap in existing_caps}

        for code in sorted(target_codes):
            if not code:
                continue
            cap = cap_by_code.get(code)
            if cap is not None:
                prev_prof = cap.proficiency
                prev_verified = cap.verified
                cap.verified = True
                cap.status = "active"
                cap.evidence = evidence_ref
                if not prev_verified or cap.proficiency < 5:
                    cap.proficiency = min(5, cap.proficiency + 1)
                calibrated_capabilities.append(
                    {
                        "code": cap.code,
                        "previous_proficiency": prev_prof,
                        "proficiency": cap.proficiency,
                        "verified": cap.verified,
                    }
                )
            else:
                cap = AgentCapability(
                    organization_id=organization_id,
                    agent_id=task.owner_agent_id,
                    code=code,
                    proficiency=3,
                    verified=True,
                    status="active",
                    evidence=evidence_ref,
                )
                session.add(cap)
                calibrated_capabilities.append(
                    {
                        "code": cap.code,
                        "previous_proficiency": 0,
                        "proficiency": 3,
                        "verified": True,
                    }
                )

        if calibrated_capabilities:
            session.add(
                AuditEvent(
                    organization_id=organization_id,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    action="agent.capability_calibrated_on_acceptance",
                    aggregate_type="agent_instance",
                    aggregate_id=task.owner_agent_id,
                    payload={
                        "task_id": str(task.id),
                        "evidence": evidence_ref,
                        "calibrated": calibrated_capabilities,
                    },
                )
            )

    # 4. Wake downstream tasks waiting on this task & synthesize goal if complete
    woken_ids = await wake_dependent_tasks(session, organization_id, task.id)
    from orgos_api.goal_synthesis_service import maybe_synthesize_goal

    goal_completed = await maybe_synthesize_goal(session, organization_id, task.goal_id)

    await session.commit()
    await session.refresh(task)
    task_payload = TaskRead.model_validate(task).model_dump(mode="json")

    # Capture immutable promotion inputs before any sub-operation that might roll back.
    promotion_targets = [
        (exp.id, exp.title, exp.version, _build_candidate_proposal(task, exp))
        for exp in accepted_experiences
    ]

    # 5. Optional governed promotion to SkillCandidate draft (never auto-published)
    created_candidate_ids: list[str] = []
    promotion_notes: list[str] = []
    if data.promote_to_skill_candidate and promotion_targets:
        policy_version = data.candidate_policy_version
        if policy_version is None:
            approved_policy = await session.scalar(
                select(SkillCandidatePolicy)
                .where(
                    SkillCandidatePolicy.organization_id == organization_id,
                    SkillCandidatePolicy.status == "approved",
                )
                .order_by(SkillCandidatePolicy.updated_at.desc())
                .limit(1)
            )
            policy_version = approved_policy.version if approved_policy is not None else None

        if policy_version is None:
            promotion_notes.append(
                "任务已验收，经验已接纳；当前组织尚未审批通过 Candidate 策略，"
                "请在「AI 团队 → 能力成长」启用策略后再提升为技能提案。"
            )
        else:
            for exp_id, exp_title, exp_version, proposal in promotion_targets:
                try:
                    fresh_exp = await session.scalar(
                        select(Experience).where(
                            Experience.id == exp_id,
                            Experience.organization_id == organization_id,
                        )
                    )
                    if fresh_exp is None:
                        continue
                    assessment = await create_or_get_experience_assessment(
                        session, organization_id, fresh_exp
                    )
                    cand_req = SkillCandidateCreate(
                        assessment_id=assessment.id,
                        candidate_policy_version=policy_version,
                        idempotency_key=f"accept:{task_id}:{exp_id}:{exp_version}",
                        proposal=proposal,
                    )
                    candidate = await create_skill_candidate(
                        session, organization_id, exp_id, cand_req
                    )
                    created_candidate_ids.append(str(candidate.id))
                except HTTPException as exc:
                    detail = exc.detail
                    if isinstance(detail, dict):
                        codes = detail.get("reason_codes") or [detail.get("code", "ineligible")]
                        promotion_notes.append(
                            f"经验「{exp_title[:36]}」暂未满足候选策略"
                            f"（{', '.join(map(str, codes))}），已在经验池中保留。"
                        )
                    else:
                        promotion_notes.append(
                            f"经验「{exp_title[:36]}」未能自动生成候选提案：{detail}"
                        )
    elif data.promote_to_skill_candidate and not promotion_targets:
        promotion_notes.append(
            "当前任务暂无已完成提取的可复用经验（后台提取完成后可在「AI 团队」查看）。"
        )

    return {
        "task": task_payload,
        "accepted_experience_ids": accepted_experience_ids,
        "calibrated_capabilities": calibrated_capabilities,
        "created_candidate_ids": created_candidate_ids,
        "promotion_notes": promotion_notes,
        "woken_task_ids": [str(wid) for wid in woken_ids],
        "goal_completed": goal_completed,
    }


async def reject_task(
    session: AsyncSession,
    organization_id: UUID,
    task_id: UUID,
    data: TaskRejectRequest,
) -> dict:
    """
    Reject a task in `review`:
    1. Store human review feedback on the Task.
    2. Bump and revise declarative `draft_skill_json` with the feedback.
    3. Transition `review -> running` and immediately orchestrate a rerun.
    """
    task = await session.scalar(
        select(Task)
        .where(Task.id == task_id, Task.organization_id == organization_id)
        .with_for_update()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.owner_agent_id is not None:
        require_current_agent_scope(str(task.owner_agent_id))
    if task.status != TaskStatus.REVIEW.value:
        raise HTTPException(
            status_code=409,
            detail=f"Task cannot be rejected from status '{task.status}'; expected 'review'.",
        )

    feedback = data.feedback.strip()
    if len(feedback) < 3:
        raise HTTPException(status_code=422, detail="Review rejection feedback is required.")

    actor_type, actor_id = current_actor_identity()
    prev_revision = int((task.draft_skill_json or {}).get("revision", 0))
    next_revision = prev_revision + 1

    task.last_review_feedback = feedback
    task.draft_skill_json = _build_draft_skill(
        task, revision=next_revision, feedback=feedback
    )
    task.status = TaskStatus.RUNNING.value
    task.attention_reason = None
    task.auto_qa_attempts = 0

    # Supersede any stale non-running active runs on this task so the fresh rework can start cleanly.
    stale_runs = list(
        (
            await session.scalars(
                select(AgentRun)
                .where(
                    AgentRun.organization_id == organization_id,
                    AgentRun.task_id == task.id,
                    AgentRun.status.in_(("queued", "awaiting_approval", "retry_wait")),
                )
                .with_for_update()
            )
        ).all()
    )
    now_cancel = datetime.now(UTC)
    for stale in stale_runs:
        stale.status = "cancelled"
        stale.completed_at = now_cancel
        stale.cancel_requested_at = now_cancel
        stale.cancel_requested_by = actor_id
        stale.cancel_reason = "Superseded by review rejection rework."

    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action="task.review_rejected",
            aggregate_type="task",
            aggregate_id=task.id,
            payload={
                "from": TaskStatus.REVIEW.value,
                "to": TaskStatus.RUNNING.value,
                "feedback": feedback,
                "draft_skill_revision": next_revision,
            },
        )
    )
    await session.flush()

    rerun = await orchestrate_task_start(
        session,
        organization_id,
        task,
        idempotency_key=f"review-rerun:{task.id}:{next_revision}:{uuid4().hex[:8]}",
    )
    await session.commit()
    await session.refresh(task)

    return {
        "task": TaskRead.model_validate(task).model_dump(mode="json"),
        "draft_skill_revision": next_revision,
        "rerun_id": str(rerun.id) if rerun is not None else None,
        "rerun_status": rerun.status if rerun is not None else None,
    }
