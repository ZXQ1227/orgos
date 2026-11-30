import logging

from fastapi import APIRouter, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from orgos_api.database import DatabaseNotConfiguredError, check_database

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness() -> dict[str, object]:
    try:
        await check_database()
    except DatabaseNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "checks": {"database": "not_configured"}},
        ) from None
    except SQLAlchemyError:
        logger.exception("Database readiness check failed")
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "checks": {"database": "unavailable"}},
        ) from None

    return {"status": "ready", "checks": {"database": "ok"}}
