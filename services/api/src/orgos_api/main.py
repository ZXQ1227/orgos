from fastapi import FastAPI
from orgos_api.health import router as health_router

app = FastAPI(title="OrgOS API", version="0.1.0")
app.include_router(health_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "OrgOS", "phase": "0"}
