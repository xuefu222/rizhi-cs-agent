"""BM25, actual BGE dense retrieval, RRF and actual cross-encoder reranking."""

import re, os
import numpy as np
from . import store


def tokens(text):
    return re.findall(r"[a-zA-Z]+-?\d*|\d+|[\u4e00-\u9fff]", text.lower())


def rewrite(query, history):
    if not re.search(r"SKU-\d+", query, re.I):
        refs = re.findall(r"SKU-\d+", " ".join(m["content"] for m in history), re.I)
        if refs:
            query = refs[-1] + " " + query
    return query.replace("保价", "价保").replace("还剩", "库存")


class Retriever:
    def __init__(self, dense_model=None, rerank_model=None, path=None):
        self.path = path
        self.dense_model = dense_model or os.getenv("EMBED_MODEL")
        self.rerank_model = rerank_model or os.getenv("RERANK_MODEL")
        self.encoder = None
        self.reranker = None
        self.version = None

    def refresh(self):
        docs, version = store.knowledge(self.path)
        if version == self.version:
            return
        from rank_bm25 import BM25Okapi

        self.docs = docs
        self.version = version
        self.bm25 = BM25Okapi([tokens(d["text"] + " " + d["id"]) for d in docs])
        self.matrix = None
        if self.dense_model:
            from sentence_transformers import SentenceTransformer

            if self.encoder is None:
                self.encoder = SentenceTransformer(self.dense_model, device="cpu")
            self.matrix = self.encoder.encode(
                [d["text"] for d in docs], normalize_embeddings=True
            )

    def embedding(self, text):
        self.refresh()
        if self.encoder is None:
            raise RuntimeError("Dense retrieval requires a real embedding model")
        return self.encoder.encode([text], normalize_embeddings=True)[0]

    def search(self, query, history=(), mode="full", k=5):
        self.refresh()
        if mode in ("rewrite", "full"):
            query = rewrite(query, history)
        bm = np.asarray(self.bm25.get_scores(tokens(query)))
        dense = self.matrix @ self.embedding(query) if self.matrix is not None else None
        if mode != "bm25" and dense is None:
            if os.getenv("PUBLIC_DEMO_MODE") == "1":
                mode = "bm25"
            else:
                raise RuntimeError(
                    "Dense model not configured; do not label BM25 as dense"
                )
        if mode == "bm25":
            scores = bm
        elif mode == "dense":
            scores = dense
        else:
            scores = np.zeros(len(self.docs))
            weights = (
                (0.7, 0.3)
                if mode == "full" and re.search(r"SKU-\d+", query)
                else (0.5, 0.5)
            )
            for weight, values in zip(weights, (bm, dense)):
                for rank, idx in enumerate(np.argsort(-values)):
                    scores[idx] += weight / (60 + rank + 1)
        selected = list(np.argsort(-scores)[: max(k, 10) if mode == "full" else k])
        ce = {}
        if mode == "full":
            if not self.rerank_model:
                if os.getenv("PUBLIC_DEMO_MODE") != "1":
                    raise RuntimeError("Full retrieval requires a real cross encoder")
            else:
                from sentence_transformers import CrossEncoder

                if self.reranker is None:
                    self.reranker = CrossEncoder(self.rerank_model, device="cpu")
                values = self.reranker.predict(
                    [(query, self.docs[i]["text"]) for i in selected]
                )
                ce = dict(zip(selected, map(float, values)))
                selected = sorted(selected, key=lambda i: ce[i], reverse=True)
        return [
            {
                "id": self.docs[i]["id"],
                "text": self.docs[i]["text"],
                "bm25": float(bm[i]),
                "dense": float(dense[i]) if dense is not None else None,
                "rrf": float(scores[i]),
                "rerank": ce.get(i),
                "version": self.version,
            }
            for i in selected[:k]
        ]
