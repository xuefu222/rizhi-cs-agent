"""Real OpenAI-compatible model calls. Supports both local vLLM (xgrammar) and cloud APIs."""

import hashlib
import json
import os
import time
from urllib.parse import urlsplit
import httpx
from .decoder_schema import decoder_schema
from .demo_guard import current_provider


def parse_json(text):
    value = text.strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        start, end = value.find("{"), value.rfind("}")
        if start != -1 and end > start:
            return json.loads(value[start : end + 1])
        raise


def _use_vllm_guided(url: str) -> bool:
    backend = os.getenv("MODEL_BACKEND", "").strip().lower()
    if backend == "vllm":
        return True
    if backend in ("openai", "cloud"):
        return False
    return urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


def build_request(
    system, prompt, max_tokens=1536, schema=None, temperature=0, seed=42, model=None
):
    """Share credentials and model/schema settings between regular and SSE calls."""
    visitor = current_provider()
    url = (
        visitor.base_url
        if visitor
        else os.getenv("MODEL_BASE_URL", "http://127.0.0.1:8100/v1")
    ).rstrip("/")
    api_key = visitor.api_key if visitor else os.getenv("MODEL_API_KEY", "local-demo")
    chosen_model = (
        visitor.model if visitor else (model or os.getenv("MODEL_NAME", "qwen-base"))
    )
    is_local = urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")
    if not is_local and visitor is None and os.getenv("ALLOW_PAID_API") != "1":
        raise RuntimeError("Paid model endpoints disabled by experiment budget")

    sys_content = system
    use_vllm = visitor is None and _use_vllm_guided(url)
    if schema and not use_vllm and "json" not in (sys_content + "\n" + prompt).lower():
        sys_content = sys_content + "\n请严格输出合法的 JSON 对象。"

    body = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": sys_content},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if use_vllm:
        body["seed"] = seed
        if schema:
            body["guided_json"] = decoder_schema(schema)
            body["guided_decoding_backend"] = "xgrammar"
    elif schema:
        body["response_format"] = {"type": "json_object"}

    return url + "/chat/completions", {"Authorization": "Bearer " + api_key}, body


async def complete(
    system, prompt, max_tokens=1536, schema=None, temperature=0, seed=42, model=None
):
    endpoint, headers, body = build_request(
        system, prompt, max_tokens, schema, temperature, seed, model
    )
    started = time.perf_counter()
    async with httpx.AsyncClient(
        timeout=180, trust_env=False, follow_redirects=False
    ) as client:
        response = await client.post(
            endpoint,
            headers=headers,
            json=body,
        )
        response.raise_for_status()
        data = response.json()
    return {
        "text": data["choices"][0]["message"]["content"],
        "finish_reason": data["choices"][0].get("finish_reason"),
        "usage": data.get("usage", {}),
        "latency_ms": (time.perf_counter() - started) * 1000,
        "model": body["model"],
        "prompt_sha256": hashlib.sha256((system + "\n" + prompt).encode()).hexdigest(),
    }


def append_jsonl(path, row):
    from pathlib import Path

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf8") as f:
        f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
