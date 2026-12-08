import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from customer import app as web_app, store
from customer.session_store import SessionStore


class FakeGraph:
    def __init__(self):
        self.calls = 0
        self.pending = False

    async def aget_state(self, config):
        return SimpleNamespace(next=("approval",) if self.pending else (), values={"question": "模拟申请"})

    async def astream(self, inputs, config, stream_mode):
        self.calls += 1
        yield {"respond": {"answer": "已验证商品查询", "status": "completed"}}

    async def ainvoke(self, command, config):
        self.calls += 1
        return {"answer": "已处理模拟审批"}


class EmptyCache:
    def get(self, *args):
        return None

    def put(self, *args):
        pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "1")
    monkeypatch.setenv("ALLOW_PAID_API", "1")  # Fake graph; explicitly enable the test provider.
    monkeypatch.setenv("DEMO_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("DEMO_SESSION_PATH", str(tmp_path / "sessions.sqlite"))
    monkeypatch.setenv("DEMO_QUOTA_PATH", str(tmp_path / "quota.sqlite"))
    monkeypatch.setenv("DEMO_ACCESS_CODE", "test-code")
    monkeypatch.setenv("MODEL_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("MODEL_API_KEY", "test-model-key")
    monkeypatch.setenv("MODEL_NAME", "test-model")
    path = tmp_path / "business.sqlite"
    store.init(path)
    monkeypatch.setattr(store, "DB", path)
    monkeypatch.setattr(web_app.app.state, "graph", FakeGraph(), raising=False)
    monkeypatch.setattr(web_app.app.state, "cache", EmptyCache(), raising=False)
    # Exercise HTTP routing/auth; existing graph tests cover real MCP/lifespan.
    result = TestClient(web_app.app)
    yield result
    result.close()


@pytest.mark.parametrize("transport", ["body", "custom_header", "legacy_header", "rewritten_header"])
def test_chat_auth_survives_proxy_header_changes(client, transport):
    token = client.post("/sessions").json()["session_token"]
    payload = {"question": "SKU-001多少钱？", "access_code": "test-code"}
    headers = {}
    if transport in ("body", "rewritten_header"):
        payload["session_token"] = token
    if transport == "rewritten_header":
        headers["Authorization"] = "Bearer unrelated-platform-token"
    if transport == "custom_header":
        headers["X-Session-Token"] = token
    if transport == "legacy_header":
        headers["Authorization"] = "Bearer " + token
    response = client.post("/chat", json=payload, headers=headers)
    assert response.status_code == 200
    assert "已验证商品查询" in response.text
    assert token not in response.text
    saved = SessionStore().load(token)
    assert len(saved["history"]) == 2
    assert "test-model-key" not in json.dumps(saved)


@pytest.mark.parametrize("payload,code", [({}, "session_missing"), ({"session_token": "forged-token"}, "session_expired")])
def test_bad_session_is_rejected_before_model_or_quota(client, payload, code, caplog):
    response = client.post("/chat", json={"question": "test", "access_code": "test-code", **payload})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == code
    assert web_app.app.state.graph.calls == 0
    assert web_app.demo_guard.Quota().status()["used"] == 0
    assert "forged-token" not in caplog.text


def test_conflicting_app_credentials_are_rejected(client):
    token = client.post("/sessions").json()["session_token"]
    other = client.post("/sessions").json()["session_token"]
    response = client.post("/chat", headers={"X-Session-Token": other},
                           json={"question": "test", "session_token": token})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "session_conflict"


def test_body_session_preserves_access_code_guard_and_approval(client):
    token = client.post("/sessions").json()["session_token"]
    rejected = client.post("/chat", json={"question": "test", "session_token": token, "access_code": "wrong"})
    assert rejected.status_code == 403
    assert web_app.app.state.graph.calls == 0
    web_app.app.state.graph.pending = True
    rejected = client.post("/approve", json={"approved": True, "session_token": token, "access_code": "wrong"})
    assert rejected.status_code == 403
    accepted = client.post("/approve", json={"approved": False, "session_token": token, "access_code": "test-code"})
    assert accepted.status_code == 200
    assert web_app.app.state.graph.calls == 1


def test_session_survives_new_process_and_history_is_bounded(client):
    response = client.post("/sessions")
    assert response.headers["cache-control"] == "no-store"
    token = response.json()["session_token"]
    session = SessionStore().load(token)
    for i in range(12):
        SessionStore().append_turn(session, f"question-{i}", f"answer-{i}")
    script = "from customer.session_store import SessionStore; import json, sys; print(json.dumps(SessionStore().load(sys.stdin.read())))"
    process = subprocess.run([sys.executable, "-c", script], input=token, text=True,
                             capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=20, check=True)
    restored = json.loads(process.stdout)
    assert restored["thread"] == session["thread"]
    assert len(restored["history"]) == 20
    assert restored["history"][-1]["content"] == "answer-11"
    with SessionStore().connect() as db:
        assert token not in json.dumps([tuple(row) for row in db.execute("SELECT * FROM demo_sessions")])


def test_expired_session_and_secret_serialization(tmp_path):
    path = tmp_path / "sessions.sqlite"
    before = SessionStore(path, clock=lambda: 0, ttl_seconds=10)
    token = before.create()
    assert before.load(token) is not None
    assert SessionStore(path, clock=lambda: 11).load(token) is None
    body = web_app.Chat(question="test", session_token=token, access_code="secret")
    assert "session_token" not in body.model_dump()
    assert token not in repr(body)
