from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager

from .config import DB_PATH


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clicked (
                book_key TEXT PRIMARY KEY,
                clicked_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cache (
                key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                fetched_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS probe_cache (
                url TEXT PRIMARY KEY,
                ok INTEGER NOT NULL,
                status INTEGER,
                latency_ms REAL,
                note TEXT,
                checked_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            -- Local first-seen registry. Independent of `cache` / `clicked`:
            -- switching mirrors clears digest caches but must never reset this.
            CREATE TABLE IF NOT EXISTS ingested (
                book_key TEXT PRIMARY KEY,
                first_seen_at REAL NOT NULL,
                baseline INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # v1.3 book library. Local import avoids a module cycle (library
        # imports store for connect()); by now store is fully initialised.
        from . import library
        conn.executescript(library.SCHEMA_SQL)
        # Migration: older databases lack the note column.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(probe_cache)")}
        if "note" not in columns:
            conn.execute("ALTER TABLE probe_cache ADD COLUMN note TEXT")
        # v1.4.1: a browser-check page is reachable but not "ok". Storing the
        # flag keeps that distinction out of the note text, so rewording the
        # message cannot silently downgrade the address to "broken".
        if "challenge" not in columns:
            conn.execute(
                "ALTER TABLE probe_cache ADD COLUMN challenge INTEGER NOT NULL DEFAULT 0"
            )


def mark_clicked(book_key: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO clicked(book_key, clicked_at) VALUES (?, ?)",
            (book_key, time.time()),
        )


def clicked_keys() -> set[str]:
    with connect() as conn:
        return {row[0] for row in conn.execute("SELECT book_key FROM clicked")}


def get_cache(key: str, ttl_seconds: float) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT payload, fetched_at FROM cache WHERE key = ?", (key,)
        ).fetchone()
    if not row or time.time() - row["fetched_at"] > ttl_seconds:
        return None
    return row["payload"]


def set_cache(key: str, payload: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO cache(key, payload, fetched_at) VALUES (?, ?, ?)",
            (key, payload, time.time()),
        )


def get_cache_map(keys: list[str], ttl_seconds: float) -> dict[str, str]:
    """Batch-read cache entries. Avoids one SQLite connection per book."""
    result: dict[str, str] = {}
    now = time.time()
    # Stay below SQLite's default 999 bound variable limit.
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        if not chunk:
            continue
        marks = ",".join("?" for _ in chunk)
        with connect() as conn:
            rows = conn.execute(
                f"SELECT key, payload, fetched_at FROM cache WHERE key IN ({marks})",
                chunk,
            ).fetchall()
        for row in rows:
            if now - row["fetched_at"] <= ttl_seconds:
                result[row["key"]] = row["payload"]
    return result


def set_cache_many(items: list[tuple[str, str]]) -> None:
    """Batch-write cache entries in one transaction (safe under a thread pool)."""
    if not items:
        return
    now = time.time()
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO cache(key, payload, fetched_at) VALUES (?, ?, ?)",
            [(key, payload, now) for key, payload in items],
        )


def clear_cache() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM cache")


def delete_cache(prefix: str) -> None:
    """Delete cached entries whose key starts with prefix."""
    with connect() as conn:
        conn.execute("DELETE FROM cache WHERE key LIKE ?", (prefix + "%",))


def latest_cache(prefix: str) -> tuple[str, str, float] | None:
    """Newest cache entry (key, payload, fetched_at) under a prefix, any age."""
    with connect() as conn:
        row = conn.execute(
            "SELECT key, payload, fetched_at FROM cache WHERE key LIKE ? "
            "ORDER BY fetched_at DESC LIMIT 1",
            (prefix + "%",),
        ).fetchone()
    return (row["key"], row["payload"], row["fetched_at"]) if row else None


def save_probes(results: list[dict]) -> None:
    now = time.time()
    with connect() as conn:
        for r in results:
            conn.execute(
                "INSERT OR REPLACE INTO probe_cache"
                "(url, ok, status, latency_ms, note, checked_at, challenge) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    r["url"],
                    1 if r["ok"] else 0,
                    r.get("status"),
                    r.get("latency_ms"),
                    r.get("note", ""),
                    now,
                    1 if r.get("challenge") else 0,
                ),
            )


def list_probes() -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM probe_cache")]


def set_meta(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value)
        )


def get_meta(key: str, default: str | None = None) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def register_ingested(
    book_keys: list[str], baseline: bool = False, now: float | None = None
) -> int:
    """Register books once. Returns how many rows were actually new.

    INSERT OR IGNORE is the whole point: first_seen_at is written a single
    time and never updated, so refreshes, re-fetches and mirror switches can
    never rewrite a book's ingest time or turn a stored baseline record into
    a "new" one. ``now`` is injected by the caller so the write timestamp and
    the badge-window comparison use exactly the same clock reading.
    """
    keys = list(dict.fromkeys(k for k in book_keys if k))
    if not keys:
        return 0
    now = time.time() if now is None else now
    flag = 1 if baseline else 0
    inserted = 0
    with connect() as conn:
        for start in range(0, len(keys), 400):
            chunk = keys[start : start + 400]
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO ingested(book_key, first_seen_at, baseline) "
                "VALUES (?, ?, ?)",
                [(key, now, flag) for key in chunk],
            )
            inserted += conn.total_changes - before
    return inserted


def ingested_map(book_keys: list[str]) -> dict[str, dict]:
    """Batch-read first-seen info for the given keys."""
    keys = list(dict.fromkeys(k for k in book_keys if k))
    result: dict[str, dict] = {}
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        if not chunk:
            continue
        marks = ",".join("?" for _ in chunk)
        with connect() as conn:
            rows = conn.execute(
                f"SELECT book_key, first_seen_at, baseline FROM ingested "
                f"WHERE book_key IN ({marks})",
                chunk,
            ).fetchall()
        for row in rows:
            result[row["book_key"]] = {
                "first_seen_at": row["first_seen_at"],
                "baseline": bool(row["baseline"]),
            }
    return result


def forget_ingested(book_keys: list[str]) -> int:
    """Delete registry rows so the next request re-registers them as new.

    Local demo helper only. The one-time baseline marker is deliberately left
    alone, otherwise a wipe would just re-baseline the whole pool and no badge
    would ever appear.
    """
    keys = list(dict.fromkeys(k for k in book_keys if k))
    if not keys:
        return 0
    removed = 0
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        marks = ",".join("?" for _ in chunk)
        with connect() as conn:
            removed += conn.execute(
                f"SELECT COUNT(*) FROM ingested WHERE book_key IN ({marks})", chunk
            ).fetchone()[0]
            conn.execute(f"DELETE FROM ingested WHERE book_key IN ({marks})", chunk)
    return removed
