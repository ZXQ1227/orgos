import asyncio
import logging
import os
import socket
from uuid import uuid4

from sqlalchemy import String, cast, exists, select

from orgos_api.database import get_session_factory
from orgos_api.models import AgentRun, AgentRunEvent, AgentToolCall
from orgos_api.tool_runtime import (
    claim_tool_call,
    execute_tool_call_with_heartbeat,
    recover_interrupted_tool_calls,
    resume_parent_after_tool_call,
)

logger = logging.getLogger("orgos.tool-worker")


async def run_tool_worker() -> None:
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    factory = get_session_factory()
    logger.info("Tool worker started: %s", worker_id)
    while True:
        try:
            async with factory() as session:
                await recover_interrupted_tool_calls(session)
                linked_call = exists(select(AgentRunEvent.id).where(
                    AgentRunEvent.run_id == AgentToolCall.run_id,
                    AgentRunEvent.event_type == "tool.call_linked",
                    AgentRunEvent.payload["tool_call_id"].as_string()
                    == cast(AgentToolCall.id, String),
                ))
                delivered_result = exists(select(AgentRunEvent.id).where(
                    AgentRunEvent.run_id == AgentToolCall.run_id,
                    AgentRunEvent.event_type == "provider.tool_result",
                    AgentRunEvent.payload["tool_call_id"].as_string()
                    == cast(AgentToolCall.id, String),
                ))
                terminal = await session.scalars(
                    select(AgentToolCall)
                    .join(AgentRun, AgentRun.id == AgentToolCall.run_id)
                    .where(
                        AgentRun.status.in_({
                            "running", "awaiting_tool_approval", "awaiting_tool_result", "queued"
                        }),
                        AgentToolCall.status.in_({
                            "completed", "failed", "rejected", "cancelled", "unknown_outcome"
                        }),
                        linked_call,
                        ~delivered_result,
                    ).order_by(AgentToolCall.created_at).limit(50)
                )
                for pending in terminal.all():
                    await resume_parent_after_tool_call(session, pending.id)
                call = await claim_tool_call(session, worker_id)
            if call is None:
                await asyncio.sleep(0.5)
                continue
            completed = await execute_tool_call_with_heartbeat(
                factory, call.id, worker_id, call.lease_generation
            )
            if completed.status in {"completed", "failed", "cancelled", "unknown_outcome"}:
                async with factory() as session:
                    await resume_parent_after_tool_call(session, completed.id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Tool worker iteration failed")
            await asyncio.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    asyncio.run(run_tool_worker())
