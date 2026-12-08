import asyncio
import json

import httpx
import pytest

from customer import llm, streaming, demo_guard


def mock_stream(monkeypatch, data):
    seen = []
    original = httpx.AsyncClient
    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=data.encode(), headers={"content-type": "text/event-stream"})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))
    return seen


def test_cloud_stream_uses_configured_key_and_cloud_schema(monkeypatch):
    monkeypatch.setenv("MODEL_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv("MODEL_API_KEY", "test-cloud-key")
    monkeypatch.setenv("MODEL_NAME", "test-model")
    monkeypatch.setenv("MODEL_BACKEND", "openai")
    monkeypatch.setenv("ALLOW_PAID_API", "1")
    data = 'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":null}]}\r\n\r\n'
    data += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"total_tokens":7}}\n\n'
    data += 'data: [DONE]\n\n'
    seen = mock_stream(monkeypatch, data)
    out = asyncio.run(streaming.stream_complete("JSON", "test", schema={"type": "object"}))
    assert seen[0].headers["Authorization"] == "Bearer test-cloud-key"
    body = json.loads(seen[0].content)
    assert body["response_format"] == {"type": "json_object"}
    assert "guided_json" not in body
    assert out["text"] == "ok" and out["ttft_ms"] is not None
    assert out["usage"]["total_tokens"] == 7


@pytest.mark.parametrize("tail", ["", 'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'])
def test_partial_stream_is_not_counted_as_success(monkeypatch, tail):
    monkeypatch.setenv("MODEL_BASE_URL", "http://127.0.0.1:8100/v1")
    mock_stream(monkeypatch, 'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n' + tail)
    with pytest.raises(RuntimeError, match="stream"):
        asyncio.run(streaming.stream_complete("test", "test"))


def test_public_mode_does_not_bypass_explicit_cloud_budget(monkeypatch):
    monkeypatch.setenv("MODEL_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "1")
    monkeypatch.setenv("ALLOW_PAID_API", "0")
    with pytest.raises(RuntimeError, match="disabled"):
        llm.build_request("test", "test")


def test_byok_does_not_inherit_local_vllm_settings(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "vllm")
    provider = demo_guard.Provider("https://model.example/v1", "visitor-test-key", "visitor-model")
    with demo_guard.use_provider(provider):
        endpoint, headers, body = llm.build_request("JSON", "test", schema={"type": "object"})
    assert endpoint == "https://model.example/v1/chat/completions"
    assert headers["Authorization"] == "Bearer visitor-test-key"
    assert body["model"] == "visitor-model"
    assert "guided_json" not in body
