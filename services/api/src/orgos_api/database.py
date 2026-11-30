from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from orgos_api.config import settings


class DatabaseNotConfiguredError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _get_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_pre_ping=True)


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if not settings.database_url:
        raise DatabaseNotConfiguredError("DATABASE_URL is not configured")
    return async_sessionmaker(_get_engine(settings.database_url), expire_on_commit=False)


async def check_database() -> None:
    if not settings.database_url:
        raise DatabaseNotConfiguredError("DATABASE_URL is not configured")
    async with _get_engine(settings.database_url).connect() as connection:
        await connection.execute(text("SELECT 1"))


async def close_database() -> None:
    if settings.database_url and _get_engine.cache_info().currsize:
        await _get_engine(settings.database_url).dispose()
    _get_engine.cache_clear()
