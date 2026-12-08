import sys, json, os, asyncio
import time
from contextvars import ContextVar
from contextlib import contextmanager
from contextlib import asynccontextmanager
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_calls = ContextVar("tool_calls", default=None)


@contextmanager
def capture_calls():
    rows = []
    token = _calls.set(rows)
    try:
        yield rows
    finally:
        _calls.reset(token)


@asynccontextmanager
async def tools_session(module):
    allowed = (
        "RIZHI_DB_PATH",
        "PATH",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
    )
    p = StdioServerParameters(
        command=sys.executable,
        args=["-m", module],
        cwd=str(Path(__file__).resolve().parents[1]),
        env={k: os.environ[k] for k in allowed if k in os.environ},
    )
    async with stdio_client(p) as streams, ClientSession(*streams) as session:
        await asyncio.wait_for(session.initialize(), timeout=15)
        yield session


async def call_tool(session, name, args):
    started = time.perf_counter()
    try:
        r = await asyncio.wait_for(session.call_tool(name, args), timeout=15)
        if r.isError:
            raise ValueError(r.content[0].text[:300])
    except Exception as exc:
        if _calls.get() is not None:
            _calls.get().append(
                {
                    "name": name,
                    "args": args,
                    "error": type(exc).__name__,
                    "latency_ms": (time.perf_counter() - started) * 1000,
                }
            )
        raise
    result = (
        r.structuredContent
        if r.structuredContent is not None
        else json.loads(r.content[0].text)
    )
    if _calls.get() is not None:
        _calls.get().append(
            {
                "name": name,
                "args": args,
                "result": result,
                "latency_ms": (time.perf_counter() - started) * 1000,
            }
        )
    return result
