from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from orgos_api.config import settings
from orgos_api.database import close_database
from orgos_api.dispatch_routes import router as dispatch_router
from orgos_api.execution_routes import router as execution_router
from orgos_api.health import router as health_router
from orgos_api.planning_routes import router as planning_router
from orgos_api.recovery_routes import router as recovery_router
from orgos_api.routes import router as api_router
from orgos_api.runtime_routes import router as runtime_router
from orgos_api.tool_routes import router as tool_router


@asynccontextmanager
def assert_safe_deployment_mode() -> None:
    if settings.app_env.lower() not in {"local", "test"}:
        raise RuntimeError(
            "OrgOS deployment is restricted to APP_ENV=local or test until "
            "authentication and tenant/resource authorization cover every API route "
            "and background execution path."
        )


async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    assert_safe_deployment_mode()
    yield
    await close_database()


app = FastAPI(title="OrgOS API", version="0.5.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(api_router)
app.include_router(planning_router)
app.include_router(dispatch_router)
app.include_router(execution_router)
app.include_router(runtime_router)
app.include_router(tool_router)
app.include_router(recovery_router)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_: Request, __: IntegrityError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "Resource conflicts with existing data"})


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "OrgOS", "phase": "2.4"}
