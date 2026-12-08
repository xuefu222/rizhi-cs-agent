"""Demo sessions shared by processes using the same SQLite storage.

Independent containers still require shared state or a single-replica deployment.
Only token hashes, demo identity, thread ID and bounded chat history are stored;
provider credentials and access codes must never be passed to this store.
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from uuid import uuid4

from . import demo_guard


class SessionStore:
    def __init__(self, path=None, *, clock=time.time, ttl_seconds=86400):
        directory = (
            demo_guard.runtime_dir()
            if demo_guard.public_mode()
            else demo_guard.ROOT / "data"
        )
        self.path = Path(
            path or os.getenv("DEMO_SESSION_PATH") or directory / "sessions.sqlite"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.ttl_seconds = ttl_seconds
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS demo_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                thread TEXT NOT NULL,
                history TEXT NOT NULL,
                expires_at REAL NOT NULL
            )""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def create(self):
        token = secrets.token_urlsafe(32)
        key = hashlib.sha256(token.encode()).hexdigest()
        now = self.clock()
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM demo_sessions WHERE expires_at <= ?", (now,))
            db.execute(
                "INSERT INTO demo_sessions VALUES (?, ?, ?, ?, ?)",
                (key, "u-01", uuid4().hex, "[]", now + self.ttl_seconds),
            )
        return token

    def load(self, token):
        if not isinstance(token, str) or not 1 <= len(token) <= 512:
            return None
        key = hashlib.sha256(token.encode()).hexdigest()
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT * FROM demo_sessions WHERE token_hash = ? AND expires_at > ?",
                (key, self.clock()),
            ).fetchone()
        if row is None:
            return None
        return {
            "_key": key,
            "user_id": row["user_id"],
            "thread": row["thread"],
            "history": json.loads(row["history"]),
        }

    def append_turn(self, session, question, answer):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT history FROM demo_sessions WHERE token_hash = ? AND expires_at > ?",
                (session["_key"], self.clock()),
            ).fetchone()
            if row is None:
                raise RuntimeError("Session expired before history could be saved")
            history = (
                json.loads(row["history"])
                + [
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": answer},
                ]
            )[-20:]
            db.execute(
                "UPDATE demo_sessions SET history = ? WHERE token_hash = ?",
                (json.dumps(history, ensure_ascii=False), session["_key"]),
            )
        session["history"] = history
