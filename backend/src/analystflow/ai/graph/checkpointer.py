"""Isolated SQLite LangGraph checkpointer with hardened deserialization (`Phase 5.3`).

Security controls:
- Completely separate SQLite file from the authoritative application database.
- `JsonPlusSerializer(pickle_fallback=False, allowed_json_modules=None,
  allowed_msgpack_modules=None)` mitigates `CVE-2026-27794` and blocks arbitrary Python classes.
- `langgraph-checkpoint-sqlite >= 3.0.1` floor mitigates `CVE-2025-67644`; additionally, this
  wrapper never exposes untrusted metadata filter keys to `list()` / search APIs.
- Explicit WAL, FULL synchronous mode, busy_timeout, foreign keys, threading lock, and close().
- Zero `sqlite-vec` usage or vector extensions loaded.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver


def build_hardened_serde() -> JsonPlusSerializer:
    """Create strict primitive-only serializer with pickle fallback disabled."""
    return JsonPlusSerializer(
        pickle_fallback=False,
        allowed_json_modules=None,
        allowed_msgpack_modules=None,
    )


def resolve_sqlite_checkpoint_path(raw_url: str) -> Path:
    """Normalize a local SQLite path/URL (`sqlite:///...` or filesystem path) into a Path."""
    cleaned = raw_url.strip()
    if cleaned.startswith("sqlite:///"):
        cleaned = cleaned[len("sqlite:///") :]
    elif cleaned.startswith("sqlite://"):
        cleaned = cleaned[len("sqlite://") :]
    expanded = os.path.expandvars(cleaned)
    return Path(expanded)


class IsolatedSqliteCheckpointer:
    """Thread-safe lifecycle wrapper around LangGraph's `SqliteSaver`."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._saver: SqliteSaver | None = None

    @property
    def db_path(self) -> Path:
        return self._db_path

    def ensure_initialized(self) -> SqliteSaver:
        """Lazily open and harden the isolated checkpoint DB without touching app DB."""
        with self._lock:
            if self._saver is not None:
                return self._saver
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self._db_path),
                check_same_thread=False,
                isolation_level=None,
            )
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("PRAGMA busy_timeout = 5000")
            saver = SqliteSaver(conn, serde=build_hardened_serde())
            saver.setup()
            self._conn = conn
            self._saver = saver
            return saver

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def close(self) -> None:
        """Close underlying SQLite connection deterministically (zero ResourceWarnings)."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
                self._saver = None
