"""Subcategory backfill for books aggregated from parent-category pages.

A book card carries no category field, but the public detail page has a
breadcrumb with exactly one ``/category/<id>/<slug>`` link that points at the
book's *subcategory*. Categories are static attributes of a book, so we fetch
each detail page once, extract that id and cache it for a long time. Only new
books need a request on later refreshes.

This module never touches login, download or ``/dl/`` endpoints: it reads the
same public HTML a browser sees when opening a book page.
"""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from bs4 import BeautifulSoup

from . import store
from .fetcher import fetch_page

CACHE_PREFIX = "subcat:"
CATEGORY_LINK_RE = re.compile(r"/category/(\d+)")

# A single global task: there is nothing to gain from two concurrent backfills
# of the same book set, and one task keeps the UI progress simple.
_task: dict = {
    "state": "idle",       # idle | running | done | cancelled
    "total": 0,
    "done": 0,
    "filled": 0,
    "failed": 0,
    "cancel": threading.Event(),
}
_lock = threading.Lock()


def parse_subcategory(html_text: str) -> list[int]:
    """Return the distinct category ids found in the detail-page breadcrumb."""
    soup = BeautifulSoup(html_text, "html.parser")
    scope = (
        soup.select_one(".page-title__breadcrumbs-list")
        or soup.select_one("[class*='breadcrumb']")
        or soup
    )
    ids: list[int] = []
    for anchor in scope.select('a[href*="/category/"]'):
        for raw in CATEGORY_LINK_RE.findall(anchor.get("href", "")):
            value = int(raw)
            if value not in ids:
                ids.append(value)
    return ids


def cache_ttl(cfg: dict) -> float:
    return float(cfg.get("subcat_cache_days", 30)) * 86400


def get_map(books: list[dict], cfg: dict) -> dict[str, list[int]]:
    """Return ``{book_key: [subcategory ids]}`` for books already backfilled."""
    if not books:
        return {}
    keys = [f"{CACHE_PREFIX}{b['book_key']}" for b in books]
    raw = store.get_cache_map(keys, cache_ttl(cfg))
    result: dict[str, list[int]] = {}
    for book in books:
        key = f"{CACHE_PREFIX}{book['book_key']}"
        if key not in raw:
            continue
        try:
            value = json.loads(raw[key])
            if isinstance(value, list):
                result[book["book_key"]] = [int(x) for x in value]
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return result


def _snapshot() -> dict:
    return {
        "state": _task["state"],
        "total": _task["total"],
        "done": _task["done"],
        "filled": _task["filled"],
        "failed": _task["failed"],
    }


def status() -> dict:
    with _lock:
        return _snapshot()


def cancel() -> bool:
    with _lock:
        if _task["state"] != "running":
            return False
        _task["cancel"].set()
        return True


def ensure_started(books: list[dict], cfg: dict) -> dict:
    """Idempotently start a backfill for books whose ids are not cached yet."""
    known = get_map(books, cfg)
    pending = [b for b in books if b["book_key"] not in known]
    with _lock:
        if _task["state"] == "running" or not pending:
            if not pending and _task["state"] != "running":
                _task["state"] = "done"
            return _snapshot()
        _task.update(
            state="running", total=len(pending), done=0, filled=0, failed=0,
            cancel=threading.Event(),
        )
        event = _task["cancel"]
    thread = threading.Thread(
        target=_run, args=(list(pending), dict(cfg), event), daemon=True
    )
    thread.start()
    return status()


def _fetch_one(book: dict, cfg: dict) -> tuple[str, list[int]]:
    # cache_html=False: the derived id is tiny, the raw detail page is not.
    html_text = fetch_page(book["url"], cfg, False, cache_html=False)
    return book["book_key"], parse_subcategory(html_text)


def _run(books: list[dict], cfg: dict, event: threading.Event) -> None:
    workers = max(1, min(10, int(cfg.get("subcat_workers", 6))))
    batch_size = max(1, int(cfg.get("subcat_batch_size", 30)))
    pause = max(0.0, float(cfg.get("subcat_batch_pause", 0.5)))

    for start in range(0, len(books), batch_size):
        if event.is_set():
            break
        chunk = books[start : start + batch_size]
        writes: list[tuple[str, str]] = []
        failures = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_fetch_one, b, cfg): b for b in chunk}
            for future in as_completed(futures):
                if event.is_set():
                    continue
                try:
                    key, ids = future.result()
                    # An empty list is a valid result (no breadcrumb link):
                    # cache it so we do not retry the same book forever.
                    writes.append((f"{CACHE_PREFIX}{key}", json.dumps(ids)))
                except Exception:
                    failures += 1
        if writes:
            try:
                store.set_cache_many(writes)
            except Exception:
                failures += len(writes)
                writes = []
        with _lock:
            _task["done"] += len(chunk)
            _task["filled"] += len(writes)
            _task["failed"] += failures
        # Gentle pacing between batches keeps a first-time 500-page backfill
        # from looking like a burst to the mirror's anti-bot layer.
        if pause and start + batch_size < len(books):
            event.wait(pause)

    with _lock:
        _task["state"] = "cancelled" if event.is_set() else "done"
