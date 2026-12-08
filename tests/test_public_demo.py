import asyncio
from datetime import datetime, timezone
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from customer import app as web_app
from customer import demo_guard, llm


@pytest.fixture
def demo_env(monkeypatch, tmp_path):
    for key, value in {
        "PUBLIC_DEMO_MODE": "1",
        "ALLOW_PAID_API": "1",
        "DEMO_ACCESS_CODE": "rizhi-secret-code",
        "DEMO_DAILY_LIMIT": "3",
        "DEMO_MAX_CONCURRENT": "1",
        "DEMO_RUNTIME_DIR": str(tmp_path / "runtime"),
        "DEMO_QUOTA_PATH": str(tmp_path / "runtime/quota.sqlite"),
        "DEMO_ALLOWED_BASE_URLS": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "MODEL_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "MODEL_API_KEY": "server-test-key",
        "MODEL_NAME": "qwen-plus",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("8.8.8.8", 443))])
    return tmp_path


def test_access_code_and_quota_enforcement(demo_env):
    with pytest.raises(demo_guard.DemoDenied) as exc:
        demo_guard.authorize(access_code="wrong-code")
    assert exc.value.status == 403
    assert demo_guard.authorize(access_code="rizhi-secret-code") is None

    q = demo_guard.Quota()
    for _ in range(3):
        lease = q.reserve(charged=True)
        q.release(lease)
    with pytest.raises(demo_guard.DemoDenied) as exc2:
        q.reserve(charged=True)
    assert exc2.value.status == 429
    assert q.status()["remaining"] == 0


def test_quota_shanghai_midnight_reset(demo_env):
    before = datetime(2026, 12, 8, 15, 59, 59, tzinfo=timezone.utc).timestamp()
    q = demo_guard.Quota(clock=lambda: before)
    q.release(q.reserve())
    next_day = demo_guard.Quota(clock=lambda: before + 1)
    assert q.status()["used"] == 1
    assert next_day.status()["used"] == 0


def test_byok_rejects_private_ip_and_disallowed_urls(demo_env, monkeypatch):
    for bad in (
        {"base_url": "http://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "k", "model": "qwen-plus"},
        {"base_url": "https://evil.example.com/v1", "api_key": "k", "model": "qwen-plus"},
        {"base_url": "https://127.0.0.1/v1", "api_key": "k", "model": "qwen-plus"},
    ):
        with pytest.raises(demo_guard.DemoDenied):
            demo_guard.parse_provider(bad)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("169.254.169.254", 443))])
    with pytest.raises(demo_guard.DemoDenied):
        demo_guard.parse_provider({
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "api_key": "visitor-key",
            "model": "qwen-plus",
        })


def test_cloud_api_uses_response_format_not_xgrammar(demo_env, monkeypatch):
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}], "usage": {}}

    async def fake_post(self, url, headers=None, json=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return FakeResp()

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    out = asyncio.run(llm.complete("返回JSON", "测试", schema={"type": "object"}))
    assert out["text"] == '{"ok": true}'
    assert "guided_json" not in captured["json"]
    assert "guided_decoding_backend" not in captured["json"]
    assert captured["json"]["response_format"] == {"type": "json_object"}


def test_chat_endpoint_blocks_wrong_access_code_and_hides_secrets(demo_env):
    with TestClient(web_app.app) as client:
        st = client.get("/demo/status").json()
        assert st["public_mode"] is True and st["code_required"] is True and st["remaining"] == 3
        tok = client.post("/sessions").json()["session_token"]
        r = client.post(
            "/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"question": "SKU-001多少钱？", "access_code": "bad-code"},
        )
        assert r.status_code == 403
        assert demo_guard.Quota().status()["used"] == 0
        bad_val = client.post(
            "/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"question": 123, "provider": {"api_key": "super-secret-visitor-key"}},
        )
        assert bad_val.status_code == 422
        assert "super-secret-visitor-key" not in bad_val.text
