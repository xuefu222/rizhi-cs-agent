"""Public demo access control: access code, atomic Beijing-day quota, concurrency lease and BYOK allowlist."""
from __future__ import annotations

from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import ipaddress
import os
from pathlib import Path
import re
import socket
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_ALLOWED_BASE_URLS = (
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    "https://api.deepseek.com/v1",
    "https://api.openai.com/v1",
    "https://api.siliconflow.cn/v1",
)


@dataclass(frozen=True)
class Provider:
    base_url: str
    api_key: str
    model: str


_VISITOR_PROVIDER: ContextVar[Provider | None] = ContextVar("rizhi_visitor_provider", default=None)


class DemoDenied(Exception):
    def __init__(self, message: str, status: int = 403):
        self.message = message
        self.status = status
        super().__init__(message)


def public_mode() -> bool:
    return os.getenv("PUBLIC_DEMO_MODE", "0") == "1"


def runtime_dir() -> Path:
    configured = os.getenv("DEMO_RUNTIME_DIR")
    if configured:
        path = Path(configured)
    elif os.name != "nt" and Path("/mnt/workspace").is_dir():
        path = Path("/mnt/workspace/rizhi-cs-demo")
    else:
        path = ROOT / "runtime"
    path.mkdir(parents=True, exist_ok=True)
    return path


def allowed_base_urls() -> list[str]:
    raw = os.getenv("DEMO_ALLOWED_BASE_URLS")
    values = raw.split(",") if raw else list(DEFAULT_ALLOWED_BASE_URLS)
    return sorted({v.strip().rstrip("/") for v in values if v.strip()})


def current_provider() -> Provider | None:
    return _VISITOR_PROVIDER.get()


@contextmanager
def use_provider(provider: Provider | None):
    token = _VISITOR_PROVIDER.set(provider)
    try:
        yield
    finally:
        _VISITOR_PROVIDER.reset(token)


def server_ready() -> bool:
    url = os.getenv("MODEL_BASE_URL", "").strip()
    model = os.getenv("MODEL_NAME", "").strip()
    key = os.getenv("MODEL_API_KEY", "").strip()
    if not url or not model:
        return False
    host = urlsplit(url).hostname
    if host in ("127.0.0.1", "localhost", "::1"):
        return True
    return bool(key) and os.getenv("ALLOW_PAID_API") == "1"


def parse_provider(value: dict, resolver=None) -> Provider:
    if not isinstance(value, dict) or set(value) != {"base_url", "api_key", "model"}:
        raise DemoDenied("自备模型接口配置不完整，请填写 BASE_URL、API Key 和模型名称。", 422)
    if any(not isinstance(v, str) for v in value.values()):
        raise DemoDenied("自备模型接口配置格式不正确。", 422)
    base = value["base_url"].strip().rstrip("/")
    key = value["api_key"].strip()
    model = value["model"].strip()
    try:
        parsed = urlsplit(base)
        port = parsed.port
    except ValueError:
        raise DemoDenied("接口地址格式不合法。", 422) from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or port not in (None, 443)
        or base not in allowed_base_urls()
    ):
        raise DemoDenied("接口地址不在管理员允许的官方 HTTPS 列表中。", 422)
    if not 1 <= len(key) <= 2048 or "\n" in key or "\r" in key:
        raise DemoDenied("API Key 格式不正确。", 422)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model):
        raise DemoDenied("模型名称格式不正确。", 422)
    try:
        addresses = (resolver or socket.getaddrinfo)(parsed.hostname, port or 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(r[4][0]).is_global for r in addresses):
            raise ValueError("non-global address")
    except (OSError, ValueError):
        raise DemoDenied("接口域名未通过公网地址安全校验。", 422) from None
    return Provider(base_url=base, api_key=key, model=model)


def access_code_matches(access_code: str) -> bool:
    expected = os.getenv("DEMO_ACCESS_CODE", "").strip()
    if not expected:
        return True
    return bool(access_code) and hmac.compare_digest(access_code.strip().encode("utf8"), expected.encode("utf8"))


def authorize(access_code: str = "", provider: dict | None = None, resolver=None) -> Provider | None:
    if provider is not None:
        return parse_provider(provider, resolver=resolver)
    expected = os.getenv("DEMO_ACCESS_CODE", "").strip()
    if expected and not access_code_matches(access_code):
        raise DemoDenied("体验口令不正确。请填写简历附带的体验口令，或在下方配置您自己的模型接口。", 403)
    if not server_ready():
        raise DemoDenied("管理员尚未配置共享模型密钥，请在下方填写您自己的模型接口。", 503)
    return None


def verify_action_auth(admin_token: str = "", access_code: str = "", provider: dict | None = None, resolver=None) -> None:
    expected_admin = os.getenv("ADMIN_TOKEN", "").strip()
    if expected_admin and admin_token and hmac.compare_digest(admin_token.strip().encode("utf8"), expected_admin.encode("utf8")):
        return
    if public_mode():
        if provider is not None:
            parse_provider(provider, resolver=resolver)
            return
        expected_code = os.getenv("DEMO_ACCESS_CODE", "").strip()
        if not expected_code or access_code_matches(access_code):
            return
        raise DemoDenied("请先输入正确的体验口令，再执行审批或规则热更新演示。", 403)
    raise DemoDenied("需要管理员令牌。", 403)


class Quota:
    """Atomic per-Beijing-day shared-key quota and concurrency guard backed by SQLite."""

    def __init__(self, path: str | Path | None = None, clock=time.time):
        default_path = os.getenv("DEMO_QUOTA_PATH") or str(runtime_dir() / "quota.sqlite")
        self.path = Path(path or default_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with closing(self.connect()) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, used INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS leases(id TEXT PRIMARY KEY, expires REAL NOT NULL);
                """
            )
            db.commit()

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def day(self) -> str:
        return datetime.fromtimestamp(self.clock(), timezone(timedelta(hours=8))).date().isoformat()

    def status(self) -> dict:
        with closing(self.connect()) as db:
            row = db.execute("SELECT used FROM daily WHERE day=?", (self.day(),)).fetchone()
        limit = max(0, int(os.getenv("DEMO_DAILY_LIMIT", "30")))
        used = int(row[0]) if row else 0
        return {
            "day": self.day(),
            "timezone": "Asia/Shanghai",
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used),
        }

    def reserve(self, charged: bool = True) -> str:
        lease_id = uuid4().hex
        now = self.clock()
        day = self.day()
        limit = max(0, int(os.getenv("DEMO_DAILY_LIMIT", "30")))
        slots = max(1, min(6, int(os.getenv("DEMO_MAX_CONCURRENT", "2"))))
        with closing(self.connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM leases WHERE expires<=?", (now,))
                active = db.execute("SELECT COUNT(*) FROM leases").fetchone()[0]
                if active >= slots:
                    raise DemoDenied("当前同时体验人数较多，请稍后几秒重试。", 429)
                if charged:
                    db.execute("INSERT OR IGNORE INTO daily VALUES(?, 0)", (day,))
                    used = db.execute("SELECT used FROM daily WHERE day=?", (day,)).fetchone()[0]
                    if used >= limit:
                        raise DemoDenied("今日共享体验额度已用完，可在下方填写您自己的 API Key 继续体验。", 429)
                    db.execute("UPDATE daily SET used=used+1 WHERE day=?", (day,))
                db.execute("INSERT INTO leases VALUES(?, ?)", (lease_id, now + 300))
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return lease_id

    def release(self, lease_id: str) -> None:
        with closing(self.connect()) as db:
            db.execute("DELETE FROM leases WHERE id=?", (lease_id,))
            db.commit()
