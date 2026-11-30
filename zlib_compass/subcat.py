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
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout, as_completed

from bs4 import BeautifulSoup

from . import store
from .fetcher import fetch_page

CACHE_PREFIX = "subcat:"
# A failed book is cooled down for a short while. Without this, a book that
# 404s (or a mirror that is rate limiting us) rejoins every single refresh and
# the "正在补全" strip would never go away.
FAIL_PREFIX = "subcat_fail:"
CATEGORY_LINK_RE = re.compile(r"/category/(\d+)")

# A single global task: there is nothing to gain from two concurrent backfills
# of the same book set, and one task keeps the UI progress simple.
# ``updated_at`` is refreshed on every completed book, so a stalled task can be
# detected without guessing from wall-clock batch durations.
_task: dict = {
    "state": "idle",       # idle | running | done | cancelled
    "total": 0,
    "done": 0,
    "filled": 0,
    "failed": 0,
    "stalled": False,
    "stall_after": 90.0,
    "started_at": 0.0,
    "updated_at": 0.0,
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
        "stalled": _task["stalled"],
    }


def _collect_stalled() -> None:
    """Fold a task that stopped making progress into a restartable state.

    A hung HTTP request must not leave ``state == "running"`` forever: that
    blocks ``ensure_started`` from ever starting a new task, which is exactly
    how the UI ends up showing "0/N" indefinitely.
    """
    if (
        _task["state"] == "running"
        and time.time() - _task["updated_at"] > _task["stall_after"]
    ):
        _task["state"] = "done"
        _task["stalled"] = True


def status() -> dict:
    with _lock:
        _collect_stalled()
        return _snapshot()


def cancel() -> bool:
    with _lock:
        if _task["state"] != "running":
            return False
        _task["cancel"].set()
        return True


def ensure_started(
    books: list[dict], cfg: dict, manual: bool = False
) -> dict:
    """Idempotently start a backfill for books whose ids are not cached yet.

    ``manual=True`` is used by the explicit "重新补全" button. Automatic calls
    from /api/view must not restart a task that was just declared stalled,
    otherwise every page refresh would re-trigger the same hang.
    """
    known = get_map(books, cfg)
    cooldown = max(0.0, float(cfg.get("subcat_fail_cooldown_minutes", 30))) * 60
    fail_keys = [f"{FAIL_PREFIX}{b['book_key']}" for b in books]
    recent_fail = (
        set(store.get_cache_map(fail_keys, cooldown)) if cooldown > 0 else set()
    )
    pending = [
        b for b in books
        if b["book_key"] not in known
        and f"{FAIL_PREFIX}{b['book_key']}" not in recent_fail
    ]
    with _lock:
        _collect_stalled()
        if _task["state"] == "running" or not pending:
            if not pending and _task["state"] != "running":
                _task["state"] = "done"
            return _snapshot()
        if _task["stalled"] and not manual:
            return _snapshot()
        _task.update(
            state="running", total=len(pending), done=0, filled=0, failed=0,
            stalled=False,
            stall_after=max(30.0, float(cfg.get("subcat_stall_seconds", 90))),
            started_at=time.time(), updated_at=time.time(),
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
    req_timeout = float(cfg.get("timeout", 15)) + 10

    try:
        for start in range(0, len(books), batch_size):
            if event.is_set():
                break
            chunk = books[start : start + batch_size]
            writes: list[tuple[str, str]] = []
            fail_writes: list[tuple[str, str]] = []
            # curl_cffi has its own timeout; this is a backstop for the rare
            # case where a connection hangs without ever firing it. Without
            # it, one hung request would freeze the ENTIRE batch at 0/N.
            batch_timeout = max(
                60.0, (math.ceil(len(chunk) / workers) + 1) * req_timeout
            )
            pool = ThreadPoolExecutor(max_workers=workers)
            futures = {}
            try:
                futures = {pool.submit(_fetch_one, b, cfg): b for b in chunk}
                for future in as_completed(futures, timeout=batch_timeout):
                    book = futures[future]
                    key = book["book_key"]
                    ids = None
                    try:
                        _, ids = future.result()
                    except Exception:
                        ids = None
                    # Progress is per BOOK, not per batch. The old code added
                    # len(chunk) only after every request in the batch had
                    # finished, so the strip sat at 0/N for the whole batch.
                    with _lock:
                        _task["done"] += 1
                        _task["updated_at"] = time.time()
                        if event.is_set():
                            pass  # cancelled: counted, but do not cache
                        elif ids is not None:
                            # An empty list is a valid result (no breadcrumb):
                            # cache it so we do not retry the same book forever.
                            writes.append((f"{CACHE_PREFIX}{key}", json.dumps(ids)))
                            _task["filled"] += 1
                        else:
                            fail_writes.append((f"{FAIL_PREFIX}{key}", "1"))
                            _task["failed"] += 1
            except FutureTimeout:
                outstanding = sum(1 for f in futures if not f.done())
                with _lock:
                    _task["done"] += outstanding
                    _task["failed"] += outstanding
                    _task["updated_at"] = time.time()
                for f in futures:
                    f.cancel()
            finally:
                # wait=False: never let a hung worker keep the loop (and the
                # whole task) from terminating.
                pool.shutdown(wait=False, cancel_futures=True)

            if writes:
                try:
                    store.set_cache_many(writes)
                except Exception:
                    with _lock:
                        _task["filled"] -= len(writes)
                        _task["failed"] += len(writes)
                    fail_writes.extend(
                        (f"{FAIL_PREFIX}{k[len(CACHE_PREFIX):]}", "1")
                        for k, _ in writes
                    )
            if fail_writes:
                try:
                    store.set_cache_many(fail_writes)
                except Exception:
                    pass
            # Gentle pacing between batches keeps a first-time 500-page
            # backfill from looking like a burst to the anti-bot layer.
            if pause and start + batch_size < len(books):
                event.wait(pause)
    except Exception:
        # A background exception must never leave state stuck at "running".
        pass
    finally:
        with _lock:
            # Cancelled before a batch started: report the remainder so the
            # strip always reaches N/N instead of freezing mid-way.
            if _task["done"] < _task["total"]:
                _task["done"] = _task["total"]
            _task["state"] = "cancelled" if event.is_set() else "done"
            _task["updated_at"] = time.time()
