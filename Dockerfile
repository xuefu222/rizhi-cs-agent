FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    PORT=7860 \
    PUBLIC_DEMO_MODE=1 \
    ALLOW_PAID_API=1 \
    MODEL_BACKEND=openai \
    DEMO_DAILY_LIMIT=30 \
    DEMO_MAX_CONCURRENT=2 \
    EMBED_MODEL=/app/models/bge-small-zh-v1.5 \
    RERANK_MODEL=/app/models/bge-reranker-base

COPY pyproject.toml README.md ./
COPY customer ./customer
COPY web ./web

# Install CPU-only PyTorch, project deps, initialize synthetic SQLite DB, and pre-download BGE models
RUN mkdir -p /app/data /app/runtime /app/logs \
    && python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && python -m pip install --no-cache-dir ".[retrieval]" \
    && python -m customer.deployment_check \
    && python -c "from customer import store; store.init()" \
    && python -c "from huggingface_hub import snapshot_download; \
        snapshot_download('BAAI/bge-small-zh-v1.5', local_dir='/app/models/bge-small-zh-v1.5'); \
        snapshot_download('BAAI/bge-reranker-base', local_dir='/app/models/bge-reranker-base')" \
    && useradd --uid 1000 --create-home demo \
    && chown -R demo:demo /app/runtime /app/logs /app/data

USER demo
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','7860')+'/health', timeout=4)"

CMD ["sh", "-c", "python -m uvicorn customer.app:app --host 0.0.0.0 --port ${PORT:-7860}"]
