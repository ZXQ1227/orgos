import asyncio
import os
import signal
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

SOCKET_PATH = os.getenv("SANDBOX_SOCKET_PATH", "/run/orgos-sandbox/sandbox.sock")
MAX_CODE_BYTES = 20_000
MAX_OUTPUT_BYTES = 32_000
EXECUTION_TIMEOUT_SECONDS = 5
MEMORY_LIMIT_BYTES = 128 * 1024 * 1024
CPU_SECONDS = 3
PROCESS_LIMIT = 16

app = FastAPI(title="OrgOS Isolated Tool Sandbox", docs_url=None, redoc_url=None)


class ExecuteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=20_000)


def _limits() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (PROCESS_LIMIT, PROCESS_LIMIT))
    os.setsid()


@app.post("/execute")
async def execute(request: ExecuteRequest) -> dict:
    if len(request.code.encode()) > MAX_CODE_BYTES:
        raise HTTPException(413, "Code payload exceeds 20 KB.")
    with tempfile.TemporaryDirectory(prefix="orgos-tool-") as workdir:
        try:
            process = await asyncio.create_subprocess_exec(
                "python",
                "-I",
                "-S",
                "-c",
                "import sys; exec(compile(sys.stdin.read(), '<agent-tool>', 'exec'))",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=workdir,
                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONIOENCODING": "utf-8"},
                preexec_fn=_limits,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(request.code.encode()), timeout=EXECUTION_TIMEOUT_SECONDS
                )
            except TimeoutError:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
                raise HTTPException(408, "Sandbox execution timed out after 5 seconds.")
            if len(stdout) > MAX_OUTPUT_BYTES or len(stderr) > MAX_OUTPUT_BYTES:
                raise HTTPException(413, "Sandbox output exceeds 32 KB.")
            return {
                "exit_code": process.returncode,
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": stderr.decode("utf-8", errors="replace"),
                "timed_out": False,
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(500, "Sandbox execution failed.") from exc


@app.on_event("startup")
async def prepare_socket() -> None:
    Path(SOCKET_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(SOCKET_PATH).unlink(missing_ok=True)


@app.on_event("shutdown")
async def remove_socket() -> None:
    Path(SOCKET_PATH).unlink(missing_ok=True)
