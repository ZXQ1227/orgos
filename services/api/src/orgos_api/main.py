from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from orgos_api.database import close_database
from orgos_api.health import router as health_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_database()


app = FastAPI(title="OrgOS API", version="0.1.1", lifespan=lifespan)
app.include_router(health_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "OrgOS", "phase": "0.1"}
