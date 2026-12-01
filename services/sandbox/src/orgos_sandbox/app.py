import asyncio
import os
import signal
import tempfile

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from orgos_sandbox.identity import (
    SandboxIdentityError,
    verify_and_consume_invocation,
)

SOCKET_PATH = os.getenv("SANDBOX_SOCKET_PATH", "/run/orgos-sandbox/sandbox.sock")
MAX_CODE_BYTES = 20_000
MAX_OUTPUT_BYTES = 32_000
EXECUTION_TIMEOUT_SECONDS = 5
MEMORY_LIMIT_BYTES = 128 * 1024 * 1024
CPU_SECONDS = 3
PROCESS_LIMIT = 16

app = FastAPI(title="OrgOS Isolated Tool Sandbox", docs_url=None, redoc_url=None)


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=20_000)
    envelope: dict


class OutputLimitExceeded(Exception):
    pass


def _limits() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (PROCESS_LIMIT, PROCESS_LIMIT))
    os.setsid()
    os.setgroups([])
    os.setgid(65533)
    os.setuid(65533)


async def _read_limited(stream: asyncio.StreamReader, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > limit:
            raise OutputLimitExceeded
        chunks.append(chunk)


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


@app.post("/execute")
async def execute(request: ExecuteRequest) -> dict:
    if len(request.code.encode()) > MAX_CODE_BYTES:
        raise HTTPException(413, "Code payload exceeds 20 KB.")
    try:
        identity = verify_and_consume_invocation(request.envelope, request.code)
    except SandboxIdentityError as exc:
        raise HTTPException(401, str(exc)) from exc
    with tempfile.TemporaryDirectory(prefix="orgos-tool-", dir="/tmp") as workdir:
        os.chmod(workdir, 0o733)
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
        stdout_task = asyncio.create_task(_read_limited(process.stdout, MAX_OUTPUT_BYTES))
        stderr_task = asyncio.create_task(_read_limited(process.stderr, MAX_OUTPUT_BYTES))
        wait_task = asyncio.create_task(process.wait())
        try:
            if process.stdin is None:
                raise RuntimeError("Sandbox stdin is unavailable.")
            process.stdin.write(request.code.encode())
            await process.stdin.drain()
            process.stdin.close()
            stdout, stderr, exit_code = await asyncio.wait_for(
                asyncio.gather(stdout_task, stderr_task, wait_task),
                timeout=EXECUTION_TIMEOUT_SECONDS,
            )
            return {
                "invocation_id": identity["invocation_id"],
                "input_hash": identity["input_hash"],
                "result": {
                    "exit_code": exit_code,
                    "stdout": stdout.decode("utf-8", errors="replace"),
                    "stderr": stderr.decode("utf-8", errors="replace"),
                    "timed_out": False,
                },
            }
        except TimeoutError as exc:
            _kill_process_group(process.pid)
            await process.wait()
            raise HTTPException(408, "Sandbox execution timed out after 5 seconds.") from exc
        except OutputLimitExceeded as exc:
            _kill_process_group(process.pid)
            await process.wait()
            raise HTTPException(413, "Sandbox output exceeds 32 KB per stream.") from exc
        finally:
            for task in (stdout_task, stderr_task, wait_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(stdout_task, stderr_task, wait_task, return_exceptions=True)
            _kill_process_group(process.pid)


@app.on_event("startup")
async def prepare_socket() -> None:
    from pathlib import Path

    Path(SOCKET_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(SOCKET_PATH).unlink(missing_ok=True)
    Path("/var/lib/orgos-sandbox").mkdir(parents=True, exist_ok=True)
    Path("/var/lib/orgos-sandbox").chmod(0o700)
    if Path(SOCKET_PATH).exists():
        Path(SOCKET_PATH).chmod(0o600)


@app.on_event("shutdown")
async def remove_socket() -> None:
    from pathlib import Path

    Path(SOCKET_PATH).unlink(missing_ok=True)
