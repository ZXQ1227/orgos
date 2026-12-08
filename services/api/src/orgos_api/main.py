from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from orgos_api.api_authorization import authorize_api_request
from orgos_api.candidate_evaluation_routes import router as candidate_evaluation_router
from orgos_api.candidate_review_routes import router as candidate_review_router
from orgos_api.config import settings
from orgos_api.database import close_database
from orgos_api.dispatch_routes import router as dispatch_router
from orgos_api.execution_routes import router as execution_router
from orgos_api.experience_candidate_policy_routes import router as experience_candidate_policy_router
from orgos_api.experience_candidate_read_routes import router as experience_candidate_read_router
from orgos_api.experience_routes import router as experience_router
from orgos_api.health import router as health_router
from orgos_api.identity_revocation_routes import global_router as global_identity_revocation_router
from orgos_api.identity_revocation_routes import router as identity_revocation_router
from orgos_api.memory_routes import router as memory_router
from orgos_api.operations_routes import router as operations_router
from orgos_api.planning_routes import router as planning_router
from orgos_api.recovery_routes import router as recovery_router
from orgos_api.routes import router as api_router
from orgos_api.runtime_routes import router as runtime_router
from orgos_api.skill_release_routes import router as skill_release_router
from orgos_api.tool_routes import router as tool_router


def assert_safe_deployment_mode() -> None:
    if settings.app_env.lower() not in {"local", "test"}:
        raise RuntimeError(
            "OrgOS deployment is restricted to APP_ENV=local or test until "
            "authentication and tenant/resource authorization cover every API route "
            "and background execution path."
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    assert_safe_deployment_mode()
    yield
    await close_database()


app = FastAPI(title="OrgOS API", version="0.5.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(identity_revocation_router, dependencies=[Depends(authorize_api_request)])
app.include_router(global_identity_revocation_router, dependencies=[Depends(authorize_api_request)])
app.include_router(api_router, dependencies=[Depends(authorize_api_request)])
app.include_router(planning_router, dependencies=[Depends(authorize_api_request)])
app.include_router(operations_router, dependencies=[Depends(authorize_api_request)])
app.include_router(dispatch_router, dependencies=[Depends(authorize_api_request)])
app.include_router(execution_router, dependencies=[Depends(authorize_api_request)])
app.include_router(experience_router, dependencies=[Depends(authorize_api_request)])
app.include_router(candidate_evaluation_router, dependencies=[Depends(authorize_api_request)])
app.include_router(candidate_review_router, dependencies=[Depends(authorize_api_request)])
app.include_router(skill_release_router, dependencies=[Depends(authorize_api_request)])
app.include_router(memory_router, dependencies=[Depends(authorize_api_request)])
app.include_router(experience_candidate_read_router, dependencies=[Depends(authorize_api_request)])
app.include_router(
    experience_candidate_policy_router, dependencies=[Depends(authorize_api_request)]
)
app.include_router(runtime_router, dependencies=[Depends(authorize_api_request)])
app.include_router(tool_router, dependencies=[Depends(authorize_api_request)])
app.include_router(recovery_router, dependencies=[Depends(authorize_api_request)])


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_: Request, __: IntegrityError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "Resource conflicts with existing data"})


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "OrgOS", "phase": "2.4"}
