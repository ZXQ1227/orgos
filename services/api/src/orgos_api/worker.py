import asyncio
import logging
import os
import socket
from uuid import uuid4

from orgos_api.auto_qa_service import claim_next_auto_qa_task, process_task_auto_qa
from orgos_api.database import get_session_factory
from orgos_api.execution_service import claim_next_run, execute_run
from orgos_api.tool_runtime import (
    claim_tool_call,
    execute_tool_call_with_heartbeat,
    resume_parent_after_tool_call,
)

logger = logging.getLogger("orgos.worker")


async def run_worker() -> None:
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    factory = get_session_factory()
    logger.info("Execution worker started: %s", worker_id)
    while True:
        try:
            async with factory() as session:
                tool_call = await claim_tool_call(session, worker_id)
            if tool_call is not None:
                completed_tool_call = await execute_tool_call_with_heartbeat(
                    factory, tool_call.id, worker_id, tool_call.lease_generation
                )
                if completed_tool_call.status in {"completed", "failed", "cancelled"}:
                    async with factory() as session:
                        await resume_parent_after_tool_call(session, completed_tool_call.id)
                continue
            async with factory() as session:
                run = await claim_next_run(session, worker_id)
            if run is not None:
                async with factory() as session:
                    await execute_run(session, run.id, worker_id)
                continue
            async with factory() as session:
                qa_target = await claim_next_auto_qa_task(session)
            if qa_target is not None:
                org_id, task_id = qa_target
                async with factory() as session:
                    await process_task_auto_qa(session, org_id, task_id)
                continue
            await asyncio.sleep(1.5)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Execution worker iteration failed")
            await asyncio.sleep(3)


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    asyncio.run(run_worker())
