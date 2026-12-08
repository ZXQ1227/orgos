"""Governed Memory storage and authorization-first retrieval."""
import hashlib
import json
import re
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AuditEvent,
    Experience,
    ExperienceOwnerBinding,
    MemoryAccessGrant,
    MemoryEvidenceRef,
    MemoryRecord,
    Task,
)


def _actor() -> dict:
    actor = current_actor_context.get()
    if actor is None:
        raise HTTPException(403, "Authenticated principal required.")
    return actor


def _is_direct_human(actor: dict) -> bool:
    return actor.get("actor_type", "human") == "human" and actor.get("delegation") is None


def _is_agent_execution(actor: dict) -> bool:
    return actor.get("actor_type") == "agent" or actor.get("delegation") is not None


def _effective_actor_type(actor: dict) -> str:
    return "agent" if _is_agent_execution(actor) else actor.get("actor_type", "human")


def _is_human_memory_owner(item: MemoryRecord, actor: dict) -> bool:
    return (
        _is_direct_human(actor)
        and item.created_by_type == "human"
        and item.created_by_id == actor["sub"]
        and item.owner_issuer == actor.get("iss", "orgos")
        and item.owner_subject_id == actor["sub"]
    )


def _canonical_content(
    content: dict, *, title: str | None = None, summary: str | None = None
) -> tuple[dict, str]:
    allowed = {"facts", "preferences", "constraints", "tags"}
    if set(content) - allowed:
        raise HTTPException(422, "Memory content contains unsupported fields.")
    payload = {"content": content}
    if title is not None:
        payload["title"] = title.strip()
    if summary is not None:
        payload["summary"] = summary.strip()
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return content, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _active_user_binding(
    session: AsyncSession, organization_id: UUID, actor: dict, agent_id: UUID | None = None
) -> ExperienceOwnerBinding | None:
    query = select(ExperienceOwnerBinding).where(
        ExperienceOwnerBinding.organization_id == organization_id,
        ExperienceOwnerBinding.owner_issuer == actor.get("iss", "orgos"),
        ExperienceOwnerBinding.owner_subject_id == actor["sub"],
        ExperienceOwnerBinding.status == "active",
    )
    if agent_id is not None:
        query = query.where(ExperienceOwnerBinding.user_agent_id == agent_id)
    # Serialize Memory creation/grant with ownership revocation. Under PostgreSQL READ COMMITTED,
    # a waiter re-checks the active predicate after the competing transaction commits.
    return await session.scalar(query.with_for_update())


async def create_memory(
    session: AsyncSession, organization_id: UUID, data
) -> MemoryRecord:
    actor = _actor()
    if actor.get("actor_type", "human") == "agent":
        require_current_agent_scope(str(data.owner_agent_id))
    else:
        require_current_agent_scope(str(data.owner_agent_id))

    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == data.owner_agent_id,
        AgentInstance.organization_id == organization_id,
    ))
    if agent is None:
        raise HTTPException(404, "Agent not found.")

    if data.scope == "agent_private":
        is_agent_execution = (
            actor.get("actor_type") == "agent" or actor.get("delegation") is not None
        )
        if not is_agent_execution or str(data.owner_agent_id) not in actor.get("agent_ids", []):
            raise HTTPException(403, "Agent-private Memory can only be written by its owning Agent.")
    elif data.scope == "user_private":
        if not _is_direct_human(actor):
            raise HTTPException(403, "User-private Memory requires its verified human owner.")
        binding = await _active_user_binding(session, organization_id, actor, data.owner_agent_id)
        if binding is None:
            raise HTTPException(409, "An active user_agent ownership binding is required.")
    elif data.scope == "org_shared":
        if not _is_direct_human(actor):
            raise HTTPException(403, "Organization-shared Memory must be published by a human owner.")
    elif data.scope == "task_session":
        if actor.get("delegation") is None or str(data.owner_agent_id) not in actor.get("agent_ids", []):
            raise HTTPException(403, "Task-session Memory requires the executing Agent identity.")
        task = await session.scalar(select(Task).where(
            Task.id == data.task_id, Task.organization_id == organization_id
        ))
        if task is None:
            raise HTTPException(404, "Task not found.")
        if task.owner_agent_id is not None and task.owner_agent_id != data.owner_agent_id:
            raise HTTPException(404, "Task not found.")
        delegation = actor.get("delegation")
        try:
            current_run_id = UUID(delegation.get("run_id", ""))
        except (TypeError, ValueError):
            raise HTTPException(
                403, "A valid Agent Run delegation is required for task Memory."
            ) from None
        if delegation is not None:
            run = await session.scalar(select(AgentRun).where(
                AgentRun.id == current_run_id,
                AgentRun.organization_id == organization_id,
                AgentRun.task_id == data.task_id,
                AgentRun.agent_id == data.owner_agent_id,
                AgentRun.status == "running",
                AgentRun.delegation_revoked_at.is_(None),
            ))
            if run is None:
                raise HTTPException(404, "Task execution context not found.")
        if data.expires_at <= datetime.now(UTC):
            raise HTTPException(422, "Task-session Memory expiry must be in the future.")

    now = datetime.now(UTC)
    if data.expires_at is not None and data.expires_at <= now:
        raise HTTPException(422, "Memory expiry must be in the future.")
    if not data.title.strip() or not data.summary.strip():
        raise HTTPException(422, "Memory title and summary must be non-empty.")
    content, content_hash = _canonical_content(
        data.content.model_dump(mode="json"),
        title=data.title,
        summary=data.summary,
    )
    item = MemoryRecord(
        id=uuid4(),
        organization_id=organization_id,
        scope=data.scope,
        owner_agent_id=data.owner_agent_id,
        owner_issuer=actor.get("iss", "orgos") if data.scope in {"user_private", "org_shared"} else None,
        owner_subject_id=actor["sub"] if data.scope in {"user_private", "org_shared"} else None,
        task_id=data.task_id,
        memory_type=data.memory_type,
        title=data.title.strip(),
        summary=data.summary.strip(),
        content_json=content,
        content_hash=content_hash,
        status="active",
        version=1,
        expires_at=data.expires_at,
        created_by_type=_effective_actor_type(actor),
        created_by_id=actor["sub"],
        created_at=now,
        updated_at=now,
    )
    session.add(item)
    await session.flush()
    for evidence in data.evidence:
        await _validate_evidence_source(
            session, organization_id, data.owner_agent_id, actor, evidence
        )
        session.add(MemoryEvidenceRef(
            organization_id=organization_id,
            memory_id=item.id,
            source_type=evidence.source_type,
            source_id=evidence.source_id,
            source_hash=evidence.source_hash,
        ))
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=_effective_actor_type(actor),
        actor_id=actor["sub"],
        action="memory.created",
        aggregate_type="memory",
        aggregate_id=item.id,
        payload={"scope": data.scope, "memory_type": data.memory_type, "evidence_count": len(data.evidence)},
    ))
    await session.flush()
    return item


def _authorized_memory_statement(
    organization_id: UUID, actor: dict, *, agent_id: UUID | None, task_id: UUID | None
):
    now = datetime.now(UTC)
    active = and_(
        MemoryRecord.organization_id == organization_id,
        MemoryRecord.status == "active",
        or_(MemoryRecord.expires_at.is_(None), MemoryRecord.expires_at > now),
    )
    issuer, subject = actor.get("iss", "orgos"), actor["sub"]
    agent_ids = [UUID(value) for value in actor.get("agent_ids", []) if value != "*"]
    if agent_id is not None:
        if agent_id not in agent_ids:
            raise HTTPException(403, "Actor is outside the requested Agent scope.")
        agent_ids = [agent_id]

    predicates = []
    if actor.get("actor_type") == "human" and actor.get("delegation") is None:
        predicates.append(and_(
            MemoryRecord.scope == "user_private",
            MemoryRecord.owner_issuer == issuer,
            MemoryRecord.owner_subject_id == subject,
        ))
        predicates.append(and_(
            MemoryRecord.scope == "org_shared",
            MemoryRecord.owner_issuer == issuer,
            MemoryRecord.owner_subject_id == subject,
        ))
        predicates.append(and_(
            MemoryRecord.scope.in_(["user_private", "org_shared"]),
            exists(select(1).where(
                MemoryAccessGrant.organization_id == organization_id,
                MemoryAccessGrant.memory_id == MemoryRecord.id,
                MemoryAccessGrant.grantee_issuer == issuer,
                MemoryAccessGrant.grantee_subject_id == subject,
                MemoryAccessGrant.revoked_at.is_(None),
                or_(MemoryAccessGrant.expires_at.is_(None), MemoryAccessGrant.expires_at > now),
            )),
            or_(
                MemoryRecord.scope == "org_shared",
                exists(select(1).where(
                    ExperienceOwnerBinding.organization_id == organization_id,
                    ExperienceOwnerBinding.owner_issuer == MemoryRecord.owner_issuer,
                    ExperienceOwnerBinding.owner_subject_id == MemoryRecord.owner_subject_id,
                    ExperienceOwnerBinding.user_agent_id == MemoryRecord.owner_agent_id,
                    ExperienceOwnerBinding.status == "active",
                )),
            ),
        ))
    if (actor.get("actor_type") == "agent" or actor.get("delegation") is not None) and agent_ids:
        predicates.append(and_(
            MemoryRecord.scope == "agent_private",
            MemoryRecord.owner_agent_id.in_(agent_ids),
        ))
        predicates.append(and_(
            MemoryRecord.scope == "user_private",
            exists(select(1).where(
                ExperienceOwnerBinding.organization_id == organization_id,
                ExperienceOwnerBinding.owner_issuer == MemoryRecord.owner_issuer,
                ExperienceOwnerBinding.owner_subject_id == MemoryRecord.owner_subject_id,
                ExperienceOwnerBinding.user_agent_id == MemoryRecord.owner_agent_id,
                ExperienceOwnerBinding.status == "active",
            )),
            or_(
                MemoryRecord.owner_agent_id.in_(agent_ids),
                exists(select(1).where(
                    MemoryAccessGrant.organization_id == organization_id,
                    MemoryAccessGrant.memory_id == MemoryRecord.id,
                    MemoryAccessGrant.grantee_agent_id.in_(agent_ids),
                    MemoryAccessGrant.revoked_at.is_(None),
                    or_(MemoryAccessGrant.expires_at.is_(None), MemoryAccessGrant.expires_at > now),
                )),
            ),
        ))
        predicates.append(or_(
            and_(
                MemoryRecord.scope == "org_shared",
                MemoryRecord.owner_agent_id.in_(agent_ids),
            ),
            and_(
                MemoryRecord.scope == "org_shared",
                exists(select(1).where(
                    MemoryAccessGrant.organization_id == organization_id,
                    MemoryAccessGrant.memory_id == MemoryRecord.id,
                    MemoryAccessGrant.grantee_agent_id.in_(agent_ids),
                    MemoryAccessGrant.revoked_at.is_(None),
                    or_(MemoryAccessGrant.expires_at.is_(None), MemoryAccessGrant.expires_at > now),
                )),
            ),
        ))
        delegation = actor.get("delegation")
        if task_id is not None and delegation is not None:
            try:
                current_run_id = UUID(delegation.get("run_id", ""))
            except (TypeError, ValueError):
                raise HTTPException(
                    403, "A valid Agent Run delegation is required for task Memory."
                ) from None
            predicates.append(and_(
                MemoryRecord.scope == "task_session",
                MemoryRecord.task_id == task_id,
                MemoryRecord.owner_agent_id.in_(agent_ids),
                exists(select(1).where(
                    AgentRun.id == current_run_id,
                    AgentRun.organization_id == organization_id,
                    AgentRun.task_id == MemoryRecord.task_id,
                    AgentRun.agent_id == MemoryRecord.owner_agent_id,
                    AgentRun.status == "running",
                    AgentRun.delegation_revoked_at.is_(None),
                )),
            ))
    if not predicates:
        raise HTTPException(403, "No Memory scope is available to this principal.")
    return select(MemoryRecord).where(active, or_(*predicates))


def _rank(item: MemoryRecord, query: str) -> float:
    tokens = {token for token in re.findall(r"[\w-]+", query.lower()) if len(token) > 1}
    if not tokens:
        return 0.0
    haystack = " ".join([
        item.title, item.summary,
        " ".join(str(value) for values in item.content_json.values() for value in values),
    ]).lower()
    present = sum(1 for token in tokens if token in haystack)
    return round(present / len(tokens), 4)




async def expire_due_memories(session: AsyncSession, organization_id: UUID) -> int:
    now = datetime.now(UTC)
    expired_ids = await session.scalars(
        update(MemoryRecord)
        .where(
            MemoryRecord.organization_id == organization_id,
            MemoryRecord.status == "active",
            MemoryRecord.expires_at.is_not(None),
            MemoryRecord.expires_at <= now,
        )
        .values(
            status="expired",
            version=MemoryRecord.version + 1,
            updated_at=now,
        )
        .returning(MemoryRecord.id)
    )
    ids = list(expired_ids.all())
    for memory_id in ids:
        session.add(AuditEvent(
            organization_id=organization_id,
            actor_type="service",
            actor_id="memory-expiry-sweeper",
            action="memory.expired",
            aggregate_type="memory",
            aggregate_id=memory_id,
            payload={"expired_at": now.isoformat()},
        ))
    return len(ids)


async def search_memories(
    session: AsyncSession, organization_id: UUID, *, query: str,
    agent_id: UUID | None = None, task_id: UUID | None = None, limit: int = 20,
):
    actor = _actor()
    await expire_due_memories(session, organization_id)
    statement = _authorized_memory_statement(
        organization_id, actor, agent_id=agent_id, task_id=task_id
    )
    # Authorization and lifecycle predicates are in SQL before records are ranked.
    rows = await session.scalars(statement.order_by(MemoryRecord.updated_at.desc()).limit(2000))
    authorized = list(rows.all())
    for item in authorized:
        _, computed_hash = _canonical_content(
            item.content_json, title=item.title, summary=item.summary
        )
        if computed_hash != item.content_hash:
            raise HTTPException(409, "Memory content integrity check failed.")
    ranked = sorted(
        ((item, _rank(item, query)) for item in authorized),
        key=lambda pair: (pair[1], pair[0].updated_at),
        reverse=True,
    )
    return [(item, score) for item, score in ranked[:limit]], len(authorized)


async def mutate_memory(
    session: AsyncSession, organization_id: UUID, memory_id: UUID,
    expected_version: int, reason: str, target_status: str,
):
    actor = _actor()
    if target_status not in {"archived", "revoked", "deleted"}:
        raise HTTPException(422, "Unsupported Memory lifecycle transition.")
    if not reason.strip():
        raise HTTPException(422, "A lifecycle reason is required.")

    if target_status == "deleted":
        statement = select(MemoryRecord).where(
            MemoryRecord.organization_id == organization_id,
            MemoryRecord.id == memory_id,
        )
        if _is_direct_human(actor):
            statement = statement.where(
                MemoryRecord.created_by_type == "human",
                MemoryRecord.created_by_id == actor["sub"],
                MemoryRecord.owner_issuer == actor.get("iss", "orgos"),
                MemoryRecord.owner_subject_id == actor["sub"],
            )
        elif _is_agent_execution(actor):
            statement = statement.where(
                MemoryRecord.scope.in_(["agent_private", "task_session"]),
                MemoryRecord.owner_issuer.is_(None),
                MemoryRecord.owner_subject_id.is_(None),
                MemoryRecord.owner_agent_id.in_([
                    UUID(value) for value in actor.get("agent_ids", []) if value != "*"
                ]),
            )
        else:
            raise HTTPException(403, "A verified Memory owner is required.")
        item = await session.scalar(statement.with_for_update())
    else:
        statement = _authorized_memory_statement(
            organization_id, actor, agent_id=None, task_id=None
        ).where(MemoryRecord.id == memory_id).with_for_update()
        item = await session.scalar(statement)

    if item is None:
        raise HTTPException(404, "Memory not found.")
    if _is_agent_execution(actor):
        if (
            item.scope not in {"agent_private", "task_session"}
            or item.owner_issuer is not None
            or item.owner_subject_id is not None
            or str(item.owner_agent_id) not in actor.get("agent_ids", [])
        ):
            raise HTTPException(403, "Only the owning Agent can change this Memory lifecycle.")
    elif not _is_human_memory_owner(item, actor):
        raise HTTPException(403, "Only the human Memory owner can change this Memory lifecycle.")

    # A retry of the same delete is idempotent and does not create another audit event.
    if target_status == "deleted" and item.status == "deleted":
        return item
    if item.version != expected_version:
        raise HTTPException(409, "Memory version conflict.")
    if item.status != "active":
        raise HTTPException(409, "Only active Memory can be changed.")

    now = datetime.now(UTC)
    item.status = target_status
    item.version += 1
    item.updated_at = now
    payload = {"reason": reason.strip(), "version": item.version}
    effective_actor_type = _effective_actor_type(actor)
    if target_status == "deleted":
        item.deleted_at = now
        item.deleted_by_type = effective_actor_type
        item.deleted_by_id = actor["sub"]
        item.deletion_reason = reason.strip()
        revoked = await session.execute(
            update(MemoryAccessGrant)
            .where(
                MemoryAccessGrant.organization_id == organization_id,
                MemoryAccessGrant.memory_id == memory_id,
                MemoryAccessGrant.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        payload["revoked_grant_count"] = max(revoked.rowcount or 0, 0)

    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=effective_actor_type,
        actor_id=actor["sub"],
        action=f"memory.{target_status}",
        aggregate_type="memory",
        aggregate_id=item.id,
        payload=payload,
    ))
    await session.flush()
    return item


async def purge_deleted_memories(
    session: AsyncSession, organization_id: UUID, *,
    deleted_before: datetime, limit: int = 100,
) -> int:
    """Purge logically deleted Memory payloads after the caller's retention window."""
    if deleted_before.tzinfo is None or deleted_before.utcoffset() is None:
        raise ValueError("deleted_before must be timezone-aware")
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500")
    rows = await session.scalars(
        select(MemoryRecord)
        .where(
            MemoryRecord.organization_id == organization_id,
            MemoryRecord.status == "deleted",
            MemoryRecord.deleted_at.is_not(None),
            MemoryRecord.deleted_at <= deleted_before,
        )
        .order_by(MemoryRecord.deleted_at, MemoryRecord.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    items = list(rows.all())
    for item in items:
        session.add(AuditEvent(
            organization_id=organization_id,
            actor_type="service",
            actor_id="memory-retention-purger",
            action="memory.purged",
            aggregate_type="memory",
            aggregate_id=item.id,
            payload={
                "deleted_at": item.deleted_at.isoformat(),
                "deleted_version": item.version,
            },
        ))
        await session.delete(item)
    await session.flush()
    return len(items)


async def create_memory_grant(
    session: AsyncSession, organization_id: UUID, memory_id: UUID, data
):
    actor = _actor()
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Only a human owner can grant Memory access.")
    item = await session.scalar(select(MemoryRecord).where(
        MemoryRecord.id == memory_id,
        MemoryRecord.organization_id == organization_id,
        MemoryRecord.scope.in_(["org_shared", "user_private"]),
        MemoryRecord.created_by_id == actor["sub"],
        MemoryRecord.created_by_type == "human",
        MemoryRecord.owner_issuer == actor.get("iss", "orgos"),
        MemoryRecord.owner_subject_id == actor["sub"],
        MemoryRecord.status == "active",
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Memory not found.")
    if item.scope == "user_private":
        binding = await _active_user_binding(
            session, organization_id, actor, item.owner_agent_id
        )
        if binding is None:
            raise HTTPException(409, "An active user_agent binding is required for this grant.")
    if data.expires_at is not None and data.expires_at <= datetime.now(UTC):
        raise HTTPException(422, "Memory grant expiry must be in the future.")
    if data.grantee_agent_id is not None:
        agent = await session.scalar(select(AgentInstance).where(
            AgentInstance.id == data.grantee_agent_id,
            AgentInstance.organization_id == organization_id,
        ))
        if agent is None:
            raise HTTPException(404, "Agent not found.")
    grant = MemoryAccessGrant(
        organization_id=organization_id,
        memory_id=memory_id,
        grantee_agent_id=data.grantee_agent_id,
        grantee_issuer=data.grantee_issuer,
        grantee_subject_id=data.grantee_subject_id,
        granted_by_issuer=actor.get("iss", "orgos"),
        granted_by_subject_id=actor["sub"],
        expires_at=data.expires_at,
    )
    session.add(grant)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor["sub"],
        action="memory.access_granted",
        aggregate_type="memory",
        aggregate_id=memory_id,
        payload={
            "grantee_agent_id": str(data.grantee_agent_id) if data.grantee_agent_id else None,
            "grantee_issuer": data.grantee_issuer,
            "expires_at": data.expires_at.isoformat() if data.expires_at else None,
        },
    ))
    await session.flush()
    return grant


async def create_experience_owner_binding(session: AsyncSession, organization_id: UUID, user_agent_id: UUID):
    actor = _actor()
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Only the human principal can bind a user_agent.")
    require_current_agent_scope(str(user_agent_id))
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == user_agent_id,
        AgentInstance.organization_id == organization_id,
    ).with_for_update())
    if agent is None:
        raise HTTPException(404, "Agent not found.")
    issuer, subject = actor.get("iss", "orgos"), actor["sub"]
    other_active_binding = await session.scalar(select(ExperienceOwnerBinding).where(
        ExperienceOwnerBinding.organization_id == organization_id,
        ExperienceOwnerBinding.user_agent_id == user_agent_id,
        ExperienceOwnerBinding.status == "active",
        or_(
            ExperienceOwnerBinding.owner_issuer != issuer,
            ExperienceOwnerBinding.owner_subject_id != subject,
        ),
    ).with_for_update())
    if other_active_binding is not None:
        raise HTTPException(409, "This user_agent is already actively bound to another principal.")
    binding = await session.scalar(select(ExperienceOwnerBinding).where(
        ExperienceOwnerBinding.organization_id == organization_id,
        ExperienceOwnerBinding.owner_issuer == issuer,
        ExperienceOwnerBinding.owner_subject_id == subject,
    ).with_for_update())
    if binding is not None:
        if binding.user_agent_id != user_agent_id:
            raise HTTPException(409, "This principal is already bound to another user_agent.")
        if binding.status == "active":
            return binding
        binding.status = "active"
        binding.version += 1
        binding.updated_at = datetime.now(UTC)
    else:
        binding = ExperienceOwnerBinding(
            id=uuid4(),
            organization_id=organization_id,
            owner_issuer=issuer,
            owner_subject_id=subject,
            user_agent_id=user_agent_id,
            status="active",
            adopt_legacy_experiences=False,
            version=1,
            created_by=subject,
        )
        session.add(binding)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=subject,
        action="experience.owner_binding.activated",
        aggregate_type="experience_owner_binding",
        aggregate_id=binding.id if binding.id else uuid4(),
        payload={"user_agent_id": str(user_agent_id), "version": binding.version},
    ))
    await session.flush()
    return binding


async def revoke_experience_owner_binding(
    session: AsyncSession, organization_id: UUID, expected_version: int, reason: str
):
    actor = _actor()
    if not reason.strip():
        raise HTTPException(422, "A revocation reason is required.")
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Only the human principal can revoke a user_agent binding.")
    binding = await session.scalar(select(ExperienceOwnerBinding).where(
        ExperienceOwnerBinding.organization_id == organization_id,
        ExperienceOwnerBinding.owner_issuer == actor.get("iss", "orgos"),
        ExperienceOwnerBinding.owner_subject_id == actor["sub"],
    ).with_for_update())
    if binding is None:
        raise HTTPException(404, "Ownership binding not found.")
    if binding.version != expected_version:
        raise HTTPException(409, "Experience owner binding version conflict.")
    if binding.status != "revoked":
        binding.status = "revoked"
        binding.version += 1
        binding.updated_at = datetime.now(UTC)
        session.add(AuditEvent(
            organization_id=organization_id,
            actor_type="human",
            actor_id=actor["sub"],
            action="experience.owner_binding.revoked",
            aggregate_type="experience_owner_binding",
            aggregate_id=binding.id,
            payload={
                "user_agent_id": str(binding.user_agent_id),
                "version": binding.version,
                "reason": reason.strip(),
            },
        ))
    await session.flush()
    return binding


async def revoke_memory_grant(
    session: AsyncSession, organization_id: UUID, memory_id: UUID, grant_id: UUID, reason: str
):
    actor = _actor()
    if not reason.strip():
        raise HTTPException(422, "A grant revocation reason is required.")
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Only the human owner can revoke a Memory grant.")
    item = await session.scalar(select(MemoryRecord).where(
        MemoryRecord.id == memory_id,
        MemoryRecord.organization_id == organization_id,
        MemoryRecord.scope.in_(["org_shared", "user_private"]),
        MemoryRecord.created_by_type == "human",
        MemoryRecord.created_by_id == actor["sub"],
        MemoryRecord.owner_issuer == actor.get("iss", "orgos"),
        MemoryRecord.owner_subject_id == actor["sub"],
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Memory not found.")
    grant = await session.scalar(select(MemoryAccessGrant).where(
        MemoryAccessGrant.id == grant_id,
        MemoryAccessGrant.memory_id == memory_id,
        MemoryAccessGrant.organization_id == organization_id,
    ).with_for_update())
    if grant is None:
        raise HTTPException(404, "Memory grant not found.")
    if grant.revoked_at is None:
        grant.revoked_at = datetime.now(UTC)
        session.add(AuditEvent(
            organization_id=organization_id,
            actor_type=actor.get("actor_type", "human"),
            actor_id=actor["sub"],
            action="memory.access_revoked",
            aggregate_type="memory",
            aggregate_id=memory_id,
            payload={"grant_id": str(grant_id), "reason": reason.strip()},
        ))
    await session.flush()
    return grant


class MemoryEvidenceIntegrityError(HTTPException):
    """Stable, non-disclosing failure for Memory evidence verification."""

    def __init__(self, reason_code: str, status_code: int = 409):
        self.reason_code = reason_code
        super().__init__(status_code=status_code, detail="Memory evidence integrity verification failed.")


async def _resolve_agent_run_evidence(
    session: AsyncSession, organization_id: UUID, owner_agent_id: UUID,
    source_id: UUID, source_hash: str,
):
    source = await session.scalar(select(AgentRun).where(
        AgentRun.id == source_id,
        AgentRun.organization_id == organization_id,
        AgentRun.agent_id == owner_agent_id,
    ))
    if source is None:
        raise MemoryEvidenceIntegrityError("missing")
    if source.delegation_revoked_at is not None:
        raise MemoryEvidenceIntegrityError("revoked")
    if source.status != "completed":
        raise MemoryEvidenceIntegrityError("source_not_finalized")
    if source.action_hash != source_hash:
        raise MemoryEvidenceIntegrityError("mismatch")
    return source


async def _resolve_experience_evidence(
    session: AsyncSession, organization_id: UUID, owner_agent_id: UUID | None,
    owner_issuer: str | None, owner_subject_id: str | None,
    source_id: UUID, source_hash: str,
):
    source = await session.scalar(select(Experience).where(
        Experience.id == source_id,
        Experience.organization_id == organization_id,
    ))
    if source is None:
        raise MemoryEvidenceIntegrityError("missing")
    if source.status != "accepted":
        raise MemoryEvidenceIntegrityError("source_not_accepted")
    if source.content_hash != source_hash:
        raise MemoryEvidenceIntegrityError("mismatch")
    if owner_issuer is None and owner_agent_id is not None and source.source_agent_id != owner_agent_id:
        raise MemoryEvidenceIntegrityError("out_of_scope")
    if owner_issuer is not None and (
        source.owner_issuer != owner_issuer or source.owner_subject_id != owner_subject_id
    ):
        raise MemoryEvidenceIntegrityError("out_of_scope")
    return source


_MEMORY_EVIDENCE_RESOLVERS = {
    "agent_run": _resolve_agent_run_evidence,
    "experience": _resolve_experience_evidence,
}


def _parse_memory_evidence_reference(source_type: str, source_id: str, source_hash: str) -> UUID:
    if source_type not in _MEMORY_EVIDENCE_RESOLVERS:
        raise MemoryEvidenceIntegrityError("unsupported_type", status_code=422)
    if not isinstance(source_hash, str) or re.fullmatch(r"[0-9a-f]{64}", source_hash) is None:
        raise MemoryEvidenceIntegrityError("malformed_reference", status_code=422)
    try:
        return UUID(source_id)
    except (TypeError, ValueError, AttributeError):
        raise MemoryEvidenceIntegrityError("malformed_reference", status_code=422) from None


async def _validate_evidence_source(
    session: AsyncSession, organization_id: UUID, owner_agent_id: UUID,
    actor: dict, evidence,
) -> None:
    source_id = _parse_memory_evidence_reference(
        evidence.source_type, evidence.source_id, evidence.source_hash
    )
    resolver = _MEMORY_EVIDENCE_RESOLVERS[evidence.source_type]
    if evidence.source_type == "agent_run":
        await resolver(
            session, organization_id, owner_agent_id, source_id, evidence.source_hash
        )
        return
    is_human = _is_direct_human(actor)
    await resolver(
        session, organization_id, owner_agent_id,
        actor.get("iss", "orgos") if is_human else None,
        actor.get("sub") if is_human else None,
        source_id, evidence.source_hash,
    )
    source = await session.scalar(select(Experience).where(
        Experience.id == source_id,
        Experience.organization_id == organization_id,
    ))
    if is_human:
        if source.owner_issuer != actor.get("iss", "orgos") or source.owner_subject_id != actor["sub"]:
            raise MemoryEvidenceIntegrityError("out_of_scope")
    elif source.source_agent_id != owner_agent_id:
        raise MemoryEvidenceIntegrityError("out_of_scope")


async def verify_memory_evidence(
    session: AsyncSession, item: MemoryRecord
) -> list[MemoryEvidenceRef]:
    actor = _actor()
    owns_memory = (
        actor.get("delegation") is None
        and actor.get("actor_type", "human") == "human"
        and item.owner_issuer == actor.get("iss", "orgos")
        and item.owner_subject_id == actor["sub"]
    ) or (
        (actor.get("actor_type") == "agent" or actor.get("delegation") is not None)
        and str(item.owner_agent_id) in actor.get("agent_ids", [])
    )
    try:
        refs = await session.scalars(select(MemoryEvidenceRef).where(
            MemoryEvidenceRef.memory_id == item.id,
            MemoryEvidenceRef.organization_id == item.organization_id,
        ).order_by(MemoryEvidenceRef.created_at, MemoryEvidenceRef.id))
        rows = list(refs.all())
        for evidence in rows:
            source_id = _parse_memory_evidence_reference(
                evidence.source_type, evidence.source_id, evidence.source_hash
            )
            resolver = _MEMORY_EVIDENCE_RESOLVERS[evidence.source_type]
            if evidence.source_type == "agent_run":
                await resolver(
                    session, item.organization_id, item.owner_agent_id,
                    source_id, evidence.source_hash,
                )
            else:
                await resolver(
                    session, item.organization_id, item.owner_agent_id,
                    item.owner_issuer, item.owner_subject_id,
                    source_id, evidence.source_hash,
                )
        return rows if owns_memory else []
    except MemoryEvidenceIntegrityError:
        raise
    except Exception as exc:
        # Resolver/database surprises are never interpreted as a successful verification.
        raise MemoryEvidenceIntegrityError("resolver_error", status_code=503) from exc
