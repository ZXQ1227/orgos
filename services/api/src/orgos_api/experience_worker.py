"""Dedicated low-priority worker for deterministic Experience extraction."""
import asyncio
import logging
import os
import socket
from uuid import uuid4

from orgos_api.database import get_session_factory
from orgos_api.evolution_autopilot import advance_ready_experiences_tick
from orgos_api.experience_service import claim_extraction_job, process_extraction_job

logger = logging.getLogger("orgos.experience_worker")


async def run_worker() -> None:
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    factory = get_session_factory()
    logger.info("Experience worker started: %s", worker_id)
    while True:
        try:
            async with factory() as session:
                claim = await claim_extraction_job(session, worker_id)
            if claim is not None:
                job_id, lease_generation = claim
                async with factory() as session:
                    await process_extraction_job(
                        session, job_id, worker_id, lease_generation
                    )
                continue
            async with factory() as session:
                advanced = await advance_ready_experiences_tick(session, limit=5)
            if advanced > 0:
                continue
            await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Experience worker iteration failed")
            await asyncio.sleep(3)


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    asyncio.run(run_worker())
