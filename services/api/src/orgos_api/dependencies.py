from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.database import get_session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session
