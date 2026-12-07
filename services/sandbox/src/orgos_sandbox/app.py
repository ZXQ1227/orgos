import asyncio
import json
import os
import secrets
import signal
import tempfile
from functools import partial

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from orgos_domain.candidate_evaluation import evaluate_candidate_payload

from orgos_sandbox.identity import (
    SandboxIdentityError,
    verify_and_consume_invocation,
    verify_and_consume_evaluation,
)

SOCKET_PATH = os.getenv("SANDBOX_SOCKET_PATH", "/run/orgos-sandbox/sandbox.sock")
MAX_CODE_BYTES = 20_000
MAX_EVALUATION_PAYLOAD_BYTES = 64_000
MAX_OUTPUT_BYTES = 32_000
EXECUTION_TIMEOUT_SECONDS = int(os.getenv("SANDBOX_EXECUTION_TIMEOUT_SECONDS", "5"))
if not 1 <= EXECUTION_TIMEOUT_SECONDS <= 30:
    raise RuntimeError("SANDBOX_EXECUTION_TIMEOUT_SECONDS must be between 1 and 30 seconds")
MEMORY_LIMIT_BYTES = 128 * 1024 * 1024
CPU_SECONDS = 3
PROCESS_LIMIT = 16
_UID_LOCK = asyncio.Lock()
_ACTIVE_UIDS: set[int] = set()

app = FastAPI(title="OrgOS Isolated Tool Sandbox", docs_url=None, redoc_url=None)


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=20_000)
    envelope: dict




class CandidateEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: dict
    envelope: dict


class OutputLimitExceeded(Exception):
    pass


async def _allocate_execution_uid() -> int:
    """Allocate a distinct unprivileged UID for every concurrent invocation."""
    async with _UID_LOCK:
        for _ in range(1000):
            candidate = 10_000 + secrets.randbelow(50_000)
            if candidate not in _ACTIVE_UIDS:
                _ACTIVE_UIDS.add(candidate)
                return candidate
    raise HTTPException(503, "No isolated Sandbox execution identity is available.")


async def _release_execution_uid(uid: int) -> None:
    async with _UID_LOCK:
        _ACTIVE_UIDS.discard(uid)


def _limits(execution_uid: int) -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (PROCESS_LIMIT, PROCESS_LIMIT))
    os.setsid()
    os.setgroups([])
    os.setgid(execution_uid)
    os.setuid(execution_uid)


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

    execution_uid = await _allocate_execution_uid()
    try:
        with tempfile.TemporaryDirectory(prefix="orgos-tool-", dir="/tmp") as workdir:
            # Tighten permissions while the supervisor still owns the directory;
            # then transfer ownership to the unprivileged execution identity.
            os.chmod(workdir, 0o700)
            os.chown(workdir, execution_uid, execution_uid)
            process = None
            stdout_task = None
            stderr_task = None
            wait_task = None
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
                    preexec_fn=partial(_limits, execution_uid),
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
                tasks = [task for task in (stdout_task, stderr_task, wait_task) if task is not None]
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                if process is not None:
                    _kill_process_group(process.pid)
                    await process.wait()
                # The supervisor needs to own the directory again so TemporaryDirectory
                # can clean it despite /tmp's sticky bit and the dropped execution UID.
                os.chown(workdir, 0, 0)
    finally:
        await _release_execution_uid(execution_uid)




@app.post("/evaluate")
async def evaluate_candidate(request: CandidateEvaluationRequest) -> dict:
    encoded_payload = json.dumps(
        request.payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    if len(encoded_payload) > MAX_EVALUATION_PAYLOAD_BYTES:
        raise HTTPException(413, "Candidate Evaluation payload exceeds 64 KB.")
    try:
        claims = verify_and_consume_evaluation(request.envelope, request.payload)
    except SandboxIdentityError as exc:
        raise HTTPException(401, str(exc)) from exc
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(evaluate_candidate_payload, request.payload),
            timeout=EXECUTION_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise HTTPException(408, "Candidate Evaluation exceeded the Sandbox time limit.") from exc
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(422, "Candidate Evaluation payload is invalid.") from exc
    return {
        "invocation_id": claims["invocation_id"],
        "input_hash": claims["input_hash"],
        "result": result,
    }


@app.on_event("startup")
async def prepare_socket() -> None:
    from pathlib import Path

    Path(SOCKET_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path("/var/lib/orgos-sandbox").mkdir(parents=True, exist_ok=True)
    Path("/var/lib/orgos-sandbox").chmod(0o700)
    if Path(SOCKET_PATH).exists():
        Path(SOCKET_PATH).chmod(0o600)


@app.on_event("shutdown")
async def remove_socket() -> None:
    from pathlib import Path

    Path(SOCKET_PATH).unlink(missing_ok=True)
