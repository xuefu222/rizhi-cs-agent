"""Measure first non-empty content token from real OpenAI-compatible SSE."""
import os,json,time
from urllib.parse import urlsplit
import httpx
from .decoder_schema import decoder_schema
async def stream_complete(system,prompt,max_tokens=1536,schema=None):
    url=os.environ.get("MODEL_BASE_URL","http://127.0.0.1:8100/v1").rstrip("/")
    if urlsplit(url).hostname not in ("localhost","127.0.0.1","::1") and os.getenv("ALLOW_PAID_API")!="1":raise RuntimeError("paid endpoint disabled")
    body={"model":os.getenv("MODEL_NAME","qwen-base"),"messages":[{"role":"system","content":system},{"role":"user","content":prompt}],
          "temperature":0,"max_tokens":max_tokens,"stream":True,"stream_options":{"include_usage":True}}
    if schema:
        body["guided_json"]=decoder_schema(schema)
        body["guided_decoding_backend"]="xgrammar"
    started=time.perf_counter();first=None;parts=[];usage={}
    async with httpx.AsyncClient(timeout=180,trust_env=False) as client:
        async with client.stream("POST",url+"/chat/completions",json=body,headers={"Authorization":"Bearer local-demo"}) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):continue
                payload=line[6:]
                if payload=="[DONE]":break
                item=json.loads(payload)
                if item.get("usage"):usage=item["usage"]
                for choice in item.get("choices",[]):
                    token=choice.get("delta",{}).get("content") or ""
                    if token:
                        if first is None:first=(time.perf_counter()-started)*1000
                        parts.append(token)
    return {"text":"".join(parts),"ttft_ms":first,"latency_ms":(time.perf_counter()-started)*1000,"usage":usage,
            "metric":"first_nonempty_model_content_delta","model":body["model"]}

