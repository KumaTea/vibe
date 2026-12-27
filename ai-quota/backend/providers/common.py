import asyncio
import os
import signal
from contextlib import asynccontextmanager
from pathlib import Path


UNAVAILABLE = "Quota temporarily unavailable."
USAGE_UNAVAILABLE = "Usage temporarily unavailable."
SIGN_IN = "Sign-in required."
DISABLED = "Source disabled."
SAFE_ERRORS = frozenset({UNAVAILABLE, USAGE_UNAVAILABLE, SIGN_IN, DISABLED})


class SignInRequired(Exception):
    pass


MAX_JSON = 1024 * 1024


def read_json_bytes(path: Path, limit: int = MAX_JSON) -> bytes:
    with path.open("rb") as source:
        contents = source.read(limit + 1)
    if len(contents) > limit:
        raise ValueError("JSON file exceeds size limit")
    return contents


@asynccontextmanager
async def cli(*command: str):
    process = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=MAX_JSON,
        **({"start_new_session": True} if os.name == "posix" else {}),
    )
    try:
        yield process
    finally:
        process.stdin.close()
        await reap(process)


async def drain_and_wait(process) -> None:
    # Drain a possibly paused stdout transport so wait() can reap the CLI.
    while await process.stdout.read(65536):
        pass
    await process.wait()


async def reap(process) -> None:
    try:
        async with asyncio.timeout(0.5):
            await drain_and_wait(process)
        return
    except TimeoutError:
        pass
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        elif process.returncode is None:
            process.kill()
    except ProcessLookupError:
        pass
    await drain_and_wait(process)
