"""Versioned public-answer cache. Never caches private or write-action requests."""

import json, os, re, threading, hashlib
import numpy as np


class SemanticCache:
    def __init__(self, retriever, mode="semantic", threshold=0.9):
        self.retriever = retriever
        self.mode = mode
        self.threshold = threshold
        self.entries = []
        self.lock = threading.Lock()
        self.redis = None
        self.backend = "memory"
        if os.getenv("REDIS_URL"):
            try:
                import redis

                self.redis = redis.Redis.from_url(
                    os.environ["REDIS_URL"], socket_timeout=1
                )
                self.redis.ping()
                self.backend = "redis+memory_vectors"
            except Exception:
                self.redis = None

    @staticmethod
    def eligible(query):
        return not any(
            s in query.lower()
            for s in (
                "o-",
                "退款",
                "改地址",
                "工单",
                "密钥",
                "api_key",
                "所有用户",
                "地址",
                "订单",
                "物流",
                "快递",
                "发货",
                "揽收",
                "收货",
                "催",
            )
        )

    @staticmethod
    def signature(query):
        return tuple(sorted(re.findall(r"SKU-\d+|\d+", query.upper()))), any(
            w in query for w in ("不", "没", "否")
        )

    def key(self, query, version):
        return hashlib.sha256((str(version) + "|" + query.strip()).encode()).hexdigest()

    def get(self, query, version):
        if self.mode == "none" or not self.eligible(query):
            return None
        key = self.key(query, version)
        if self.redis:
            try:
                raw = self.redis.get("rizhi:" + key)
                if raw:
                    return {
                        "answer": json.loads(raw)["answer"],
                        "score": 1.0,
                        "source_query": query,
                    }
            except Exception:
                pass
        use_dense = self.mode == "semantic" and (
            getattr(self.retriever, "dense_model", True) is not None
            or os.getenv("PUBLIC_DEMO_MODE") != "1"
        )
        vector = self.retriever.embedding(query) if use_dense else None
        best = None
        with self.lock:
            for item in self.entries:
                if item["version"] != version or item["signature"] != self.signature(
                    query
                ):
                    continue
                score = (
                    1.0
                    if item["query"] == query
                    else float(vector @ item["vector"])
                    if (vector is not None and item["vector"] is not None)
                    else -1
                )
                if score >= self.threshold and (best is None or score > best["score"]):
                    best = {
                        "answer": item["answer"],
                        "score": score,
                        "source_query": item["query"],
                    }
        return best

    def put(self, query, version, answer):
        if self.mode == "none" or not self.eligible(query):
            return
        use_dense = self.mode == "semantic" and (
            getattr(self.retriever, "dense_model", True) is not None
            or os.getenv("PUBLIC_DEMO_MODE") != "1"
        )
        vector = self.retriever.embedding(query) if use_dense else None
        with self.lock:
            self.entries.append(
                {
                    "query": query,
                    "version": version,
                    "answer": answer,
                    "vector": vector,
                    "signature": self.signature(query),
                }
            )
            self.entries = self.entries[-300:]
        if self.redis:
            try:
                self.redis.setex(
                    "rizhi:" + self.key(query, version),
                    3600,
                    json.dumps({"answer": answer}, ensure_ascii=False),
                )
            except Exception:
                pass
