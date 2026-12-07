"""Build a small, provenance-aware Memory context for one authorized Agent Run."""
import json

from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.memory_service import search_memories, verify_memory_evidence
from orgos_api.models import AgentRun, AuditEvent

MAX_CONTEXT_CHARS = 6000
MAX_MEMORIES = 8


async def build_memory_context(
    session: AsyncSession, run: AgentRun, task_data: dict
) -> list[dict]:
    criteria = task_data.get("acceptance_criteria") or []
    query = " ".join([
        str(task_data.get("title", "")),
        str(task_data.get("description", "")),
        " ".join(str(item) for item in criteria),
    ])[:1200]
    matches, _ = await search_memories(
        session,
        run.organization_id,
        query=query,
        agent_id=run.agent_id,
        task_id=run.task_id,
        limit=MAX_MEMORIES,
    )
    selected: list[dict] = []
    used = 0
    for memory, score in matches:
        if score <= 0:
            continue
        evidence = await verify_memory_evidence(session, memory)
        content = memory.content_json
        item = {
            "memory_id": str(memory.id),
            "scope": memory.scope,
            "type": memory.memory_type,
            "title": memory.title[:160],
            "summary": memory.summary[:800],
            "facts": [str(value)[:180] for value in content.get("facts", [])[:5]],
            "preferences": [str(value)[:180] for value in content.get("preferences", [])[:4]],
            "constraints": [str(value)[:180] for value in content.get("constraints", [])[:4]],
            "tags": [str(value)[:80] for value in content.get("tags", [])[:8]],
            "content_hash": memory.content_hash,
            "version": memory.version,
            "evidence": [
                {
                    "source_type": ref.source_type,
                    "source_id": ref.source_id,
                    "source_hash": ref.source_hash,
                }
                for ref in evidence[:3]
            ],
            "relevance_score": score,
        }
        encoded = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        if used + len(encoded) > MAX_CONTEXT_CHARS:
            continue
        selected.append(item)
        used += len(encoded)
        session.add(AuditEvent(
            organization_id=run.organization_id,
            actor_type="agent",
            actor_id=str(run.agent_id),
            action="memory.context_retrieved",
            aggregate_type="memory",
            aggregate_id=memory.id,
            payload={
                "run_id": str(run.id),
                "memory_version": memory.version,
                "content_hash": memory.content_hash,
                "relevance_score": score,
            },
        ))
    return selected
