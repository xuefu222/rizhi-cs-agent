import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field, SecretStr

from . import demo_guard, store
from .agent import make_graph
from .cache import SemanticCache
from .llm import append_jsonl
from .mcp_client import tools_session
from .retrieval import Retriever, rewrite
from .session_store import SessionStore

ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger(__name__)


def _checkpoint_path() -> Path:
    if demo_guard.public_mode():
        return demo_guard.runtime_dir() / "checkpoints.sqlite"
    return ROOT / "data/checkpoints.sqlite"


def _trace_path() -> Path:
    if demo_guard.public_mode():
        return demo_guard.runtime_dir() / "web_traces.jsonl"
    return ROOT / "logs/web_traces.jsonl"


@asynccontextmanager
async def lifespan(app):
    store.init()
    ckpt = _checkpoint_path()
    ckpt.parent.mkdir(parents=True, exist_ok=True)
    async with (
        tools_session("customer.mcp_server") as session,
        AsyncSqliteSaver.from_conn_string(str(ckpt)) as saver,
    ):
        app.state.retriever = Retriever()
        app.state.cache = SemanticCache(
            app.state.retriever, os.getenv("CACHE_MODE", "semantic")
        )
        app.state.graph = make_graph(session, app.state.retriever, saver)
        yield


app = FastAPI(title="日智客服 · 多 Agent 服务工作台", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request, exc):
    return JSONResponse(
        status_code=422,
        content={"detail": "请求参数格式不正确，请检查输入内容与接口配置。"},
    )


@app.get("/")
def home():
    return FileResponse(ROOT / "web/index.html", headers={"Cache-Control": "no-store"})


@app.get("/health")
def health():
    return {
        "ok": True,
        "scope": "synthetic demonstration",
        "public_mode": demo_guard.public_mode(),
    }


@app.get("/demo/status")
def demo_status():
    quota = (
        demo_guard.Quota().status()
        if demo_guard.public_mode()
        else {
            "day": None,
            "timezone": "Asia/Shanghai",
            "used": 0,
            "limit": 0,
            "remaining": 0,
        }
    )
    return {
        **quota,
        "public_mode": demo_guard.public_mode(),
        "code_required": bool(os.getenv("DEMO_ACCESS_CODE", "").strip()),
        "server_available": demo_guard.server_ready(),
        "allowed_base_urls": demo_guard.allowed_base_urls(),
        "model_name": os.getenv("MODEL_NAME", "qwen-plus"),
        "retrieval_mode": "hybrid_rerank"
        if (os.getenv("EMBED_MODEL") and os.getenv("RERANK_MODEL"))
        else ("hybrid_dense" if os.getenv("EMBED_MODEL") else "bm25_light"),
    }


@app.post("/sessions")
def create_session(response: Response):
    token = SessionStore().create()
    response.headers["Cache-Control"] = "no-store"
    return {
        "session_token": token,
        "user_id": "u-01",
        "scope": "模拟用户；不含真实客户信息",
    }


def user(
    authorization: str | None,
    session_token: str = "",
    x_session_token: str | None = None,
) -> dict:
    def denied(code, message):
        # Do not log credential values, headers, request bodies or URL tokens.
        logger.warning("session_auth_failed reason=%s pid=%s", code, os.getpid())
        raise HTTPException(401, {"code": code, "message": message})

    body_token = session_token.strip()
    header_token = (x_session_token or "").strip()
    if body_token and header_token and body_token != header_token:
        denied("session_conflict", "会话凭证不一致，请重新打开页面")
    # Application credentials are independent of the hosting platform's auth.
    token = body_token or header_token
    if not token:
        scheme, _, credential = (authorization or "").partition(" ")
        token = credential.strip() if scheme.lower() == "bearer" else ""
    if not token:
        denied("session_missing", "未收到会话凭证，请重新打开页面")
    session = SessionStore().load(token)
    if session is None:
        denied("session_expired", "会话已失效或当前实例无法读取，请重新建立会话")
    return session


class Chat(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_token: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    access_code: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    provider: dict | None = Field(default=None, exclude=True, repr=False)


class Approval(BaseModel):
    approved: bool
    session_token: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    access_code: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    provider: dict | None = Field(default=None, exclude=True, repr=False)


class Policy(BaseModel):
    changes: dict[str, int]
    expected_version: int
    access_code: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    provider: dict | None = Field(default=None, exclude=True, repr=False)


@app.get("/policy")
def policy():
    return store.policy()


@app.post("/policy")
def change_policy(
    body: Policy,
    x_admin_token: str | None = Header(None),
    x_access_code: str | None = Header(None),
):
    code = body.access_code.get_secret_value() or (x_access_code or "")
    try:
        demo_guard.verify_action_auth(
            admin_token=x_admin_token or "", access_code=code, provider=body.provider
        )
    except demo_guard.DemoDenied as exc:
        raise HTTPException(exc.status, exc.message) from None
    try:
        return store.update_policy(body.changes, body.expected_version)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/chat")
async def chat(
    body: Chat,
    authorization: str | None = Header(None),
    x_access_code: str | None = Header(None),
    x_session_token: str | None = Header(None),
):
    session = user(
        authorization, body.session_token.get_secret_value(), x_session_token
    )
    existing = await app.state.graph.aget_state(
        {"configurable": {"thread_id": session["thread"]}}
    )
    if existing.next:
        raise HTTPException(409, "请先批准或驳回待审批申请，再提交新问题")

    visitor = None
    quota = None
    lease = None
    if demo_guard.public_mode():
        code = body.access_code.get_secret_value() or (x_access_code or "")
        try:
            visitor = demo_guard.authorize(access_code=code, provider=body.provider)
            quota = demo_guard.Quota()
            lease = quota.reserve(charged=visitor is None)
        except demo_guard.DemoDenied as exc:
            raise HTTPException(exc.status, exc.message) from None

    async def events():
        start = time.perf_counter()
        yield "data: " + json.dumps({"stage": "accepted"}, ensure_ascii=False) + "\n\n"
        try:
            with demo_guard.use_provider(visitor):
                query = rewrite(body.question, session["history"])
                version = store.policy()["version"]
                private_context = any(
                    re.search(r"O-\d{5}", m["content"])
                    for m in session["history"][-10:]
                )
                hit = None if private_context else app.state.cache.get(query, version)
                if hit:
                    SessionStore().append_turn(session, body.question, hit["answer"])
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "stage": "answer",
                                "answer": hit["answer"],
                                "cache_hit": True,
                                "cache_score": hit["score"],
                                "latency_ms": (time.perf_counter() - start) * 1000,
                            },
                            ensure_ascii=False,
                        )
                        + "\n\n"
                    )
                    return
                inputs = {
                    "question": body.question,
                    "history": session["history"][-10:],
                    "user_id": session["user_id"],
                    "task_id": uuid4().hex,
                }
                config = {
                    "configurable": {"thread_id": session["thread"]},
                    "recursion_limit": 20,
                }
                async for update in app.state.graph.astream(
                    inputs, config, stream_mode="updates"
                ):
                    if "__interrupt__" in update:
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    "stage": "approval",
                                    "payload": update["__interrupt__"][0].value,
                                },
                                ensure_ascii=False,
                            )
                            + "\n\n"
                        )
                    else:
                        for node, value in update.items():
                            yield (
                                "data: "
                                + json.dumps(
                                    {
                                        "stage": node,
                                        "trace": value.get("trace", [])[-1:],
                                    },
                                    ensure_ascii=False,
                                )
                                + "\n\n"
                            )
                            if "answer" in value:
                                answer = value["answer"]
                                if (
                                    value.get("status") == "completed"
                                    and not private_context
                                ):
                                    app.state.cache.put(query, version, answer)
                                SessionStore().append_turn(
                                    session, body.question, answer
                                )
                                yield (
                                    "data: "
                                    + json.dumps(
                                        {
                                            "stage": "answer",
                                            "answer": answer,
                                            "cache_hit": False,
                                            "latency_ms": (time.perf_counter() - start)
                                            * 1000,
                                        },
                                        ensure_ascii=False,
                                    )
                                    + "\n\n"
                                )
                snapshot = await app.state.graph.aget_state(config)
                append_jsonl(
                    _trace_path(),
                    {
                        "thread": session["thread"],
                        "state": snapshot.values,
                        "latency_ms": (time.perf_counter() - start) * 1000,
                    },
                )
        except Exception as exc:
            yield (
                "data: "
                + json.dumps(
                    {"stage": "error", "message": "执行未完成：" + type(exc).__name__},
                    ensure_ascii=False,
                )
                + "\n\n"
            )
        finally:
            if quota is not None and lease is not None:
                quota.release(lease)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@app.post("/approve")
async def approve(
    body: Approval,
    authorization: str | None = Header(None),
    x_admin_token: str | None = Header(None),
    x_access_code: str | None = Header(None),
    x_session_token: str | None = Header(None),
):
    session = user(
        authorization, body.session_token.get_secret_value(), x_session_token
    )
    code = body.access_code.get_secret_value() or (x_access_code or "")
    try:
        demo_guard.verify_action_auth(
            admin_token=x_admin_token or "", access_code=code, provider=body.provider
        )
    except demo_guard.DemoDenied as exc:
        raise HTTPException(exc.status, exc.message) from None
    config = {"configurable": {"thread_id": session["thread"]}, "recursion_limit": 20}
    snapshot = await app.state.graph.aget_state(config)
    if not snapshot.next:
        raise HTTPException(409, "没有待审批任务")

    visitor = None
    if demo_guard.public_mode() and body.provider is not None:
        try:
            visitor = demo_guard.parse_provider(body.provider)
        except demo_guard.DemoDenied as exc:
            raise HTTPException(exc.status, exc.message) from None

    with demo_guard.use_provider(visitor):
        output = await app.state.graph.ainvoke(
            Command(resume={"approved": body.approved}), config
        )
    if output.get("answer"):
        SessionStore().append_turn(
            session, snapshot.values.get("question", ""), output["answer"]
        )
    return output
