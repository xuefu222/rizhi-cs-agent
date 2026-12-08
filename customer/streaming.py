"""Real SSE latency measurement using the same provider configuration as complete."""

import json
import time

import httpx

from .llm import build_request


async def stream_complete(system, prompt, max_tokens=1536, schema=None):
    endpoint, headers, body = build_request(system, prompt, max_tokens, schema)
    body.update(stream=True, stream_options={"include_usage": True})
    started = time.perf_counter()
    first = None
    parts = []
    usage = {}
    finished = False
    finish_reason = None
    async with httpx.AsyncClient(
        timeout=180, trust_env=False, follow_redirects=False
    ) as client:
        async with client.stream(
            "POST", endpoint, json=body, headers=headers
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].lstrip()
                if payload == "[DONE]":
                    finished = True
                    break
                item = json.loads(payload)
                if item.get("error"):
                    raise RuntimeError("Model provider returned a stream error")
                if item.get("usage"):
                    usage = item["usage"]
                for choice in item.get("choices", []):
                    finish_reason = choice.get("finish_reason") or finish_reason
                    token = choice.get("delta", {}).get("content") or ""
                    if token:
                        if first is None:
                            first = (time.perf_counter() - started) * 1000
                        parts.append(token)
    if not finished and not finish_reason:
        raise RuntimeError("Model stream disconnected before completion")
    if finish_reason in ("length", "content_filter"):
        raise RuntimeError(
            "Model stream ended without a complete answer: " + finish_reason
        )
    return {
        "text": "".join(parts),
        "ttft_ms": first,
        "latency_ms": (time.perf_counter() - started) * 1000,
        "usage": usage,
        "finish_reason": finish_reason,
        "metric": "first_nonempty_model_content_delta",
        "model": body["model"],
    }
