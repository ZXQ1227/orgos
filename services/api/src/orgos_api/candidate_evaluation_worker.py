"""Dedicated worker for isolated Skill Candidate Evaluations."""

import asyncio
import logging
import os
import socket
from uuid import uuid4

from orgos_api.candidate_evaluation_service import (
    claim_candidate_evaluation,
    run_candidate_evaluation,
)
from orgos_api.database import get_session_factory
from orgos_api.evolution_autopilot import auto_materialize_evaluation_report

logger = logging.getLogger("orgos.candidate-evaluation-worker")


async def run_worker() -> None:
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    factory = get_session_factory()
    logger.info("Candidate Evaluation worker started: %s", worker_id)
    while True:
        try:
            async with factory() as session:
                claimed = await claim_candidate_evaluation(session, worker_id)
            if claimed is None:
                await asyncio.sleep(0.5)
                continue
            evaluation_id, generation = claimed
            await run_candidate_evaluation(factory, evaluation_id, worker_id, generation)
            async with factory() as session:
                await auto_materialize_evaluation_report(session, evaluation_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Candidate Evaluation worker iteration failed")
            await asyncio.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    asyncio.run(run_worker())
