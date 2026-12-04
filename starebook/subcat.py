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

from . import library, store
from .fetcher import RateLimited, fetch_page, is_rate_limited

CACHE_PREFIX = "subcat:"
# A failed book is cooled down for a short while. Without this, a book that
# 404s (or a mirror that is rate limiting us) rejoins every single refresh and
# the "正在补全" strip would never go away.
FAIL_PREFIX = "subcat_fail:"
# Throttled books need their own, much longer cooldown. A rate-limited mirror
# answers EVERY detail page with a non-book body; treating that as an ordinary
# 404 makes the whole pool rejoin the queue 30 minutes later, which looks like
# a brand-new full backfill every time the panel is opened.
RATE_PREFIX = "subcat_rate:"
CATEGORY_LINK_RE = re.compile(r"/category/(\d+)")

# Circuit breaker (v1.3): throttling is tracked PER DOMAIN, because the
# backfill now rotates requests across mirrors. One throttled mirror must not
# stop the others. ``_rate_paused_until`` remains a float for the UI / status
# and is only set when EVERY usable domain is paused (or a test injects it).
_rate_paused_until = 0.0
_rate_paused_by_domain: dict[str, float] = {}


def _base_of(url: str) -> str:
    from urllib.parse import urlparse
    parsed = urlparse(url or "")
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""


def _domains_for(book: dict) -> list[str]:
    """Domains where this book has a NATIVE (valid hash) detail link."""
    refs = book.get("refs")
    if isinstance(refs, dict) and refs:
        return [d for d, r in refs.items() if isinstance(r, dict) and r.get("url")]
    own = _base_of(book.get("url") or "")
    return [own] if own else []


def _domain_paused(base: str, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return _rate_paused_by_domain.get(base, 0.0) > now


def _mark_domain_paused(base: str, seconds: float, domains: list[str]) -> None:
    """Pause one domain; only halt the whole run when none are usable."""
    global _rate_paused_until
    now = time.time()
    if base:
        _rate_paused_by_domain[base] = now + seconds
    pool = domains or ([base] if base else [])
    if pool and all(_domain_paused(d, now) for d in pool):
        _rate_paused_until = max(
            _rate_paused_until,
            max(_rate_paused_by_domain.get(d, 0.0) for d in pool),
        )


def _assign_domains(books: list[dict], cfg: dict) -> list[str]:
    """Round-robin each pending book onto a usable mirror.

    A book can only be opened on a domain where it has its own ref (splicing a
    foreign hash onto a host is a guaranteed 302). Books with several refs are
    spread across mirrors; single-ref books stay on their only working domain.
    """
    now = time.time()
    all_domains: list[str] = []
    for book in books:
        for domain in _domains_for(book):
            if domain not in all_domains:
                all_domains.append(domain)
    if not all_domains:
        fallback = _base_of(cfg.get("selected") or "") or _base_of(
            (books[0].get("url") if books else "") or ""
        )
        all_domains = [fallback] if fallback else [""]
    usable = [d for d in all_domains if not _domain_paused(d, now)]
    counter = 0
    for book in books:
        own = [d for d in _domains_for(book) if d in usable]
        if not own:
            # Every domain for this book is paused: leave it for the next run
            # instead of hammering a throttled mirror.
            own = [d for d in _domains_for(book)] or all_domains[:1]
        book["_fetch_base"] = own[counter % len(own)]
        counter += 1
    return all_domains

# A single global task: there is nothing to gain from two concurrent backfills
# of the same book set, and one task keeps the UI progress simple.
# ``updated_at`` is refreshed on every completed book, so a stalled task can be
# detected without guessing from wall-clock batch durations.
_task: dict = {
    "state": "idle",       # idle | running | done | cancelled | paused
    "total": 0,
    "done": 0,
    "filled": 0,
    "failed": 0,
    "cached": 0,           # books skipped because their id is already cached
    "fail_reasons": {},    # {"站点限流": 12, ...} for the current run
    "rate_limited": False,
    "retry_after": 0.0,    # seconds until an automatic retry is allowed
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
    """Return ``{book_uid: [subcategory ids]}`` for books already classified.

    v1.3: categories are immutable book facts, so the library table is the
    primary (permanent, no-TTL) store. The legacy cache table is still read as
    a fallback for rows imported before the migration and for test fixtures.
    """
    if not books:
        return {}
    keys = [library.key_of(b) for b in books]
    wanted = set(keys)
    result: dict[str, list[int]] = {
        k: v for k, v in library.subcategory_map().items() if k in wanted
    }
    raw = store.get_cache_map([f"{CACHE_PREFIX}{k}" for k in keys], cache_ttl(cfg))
    for key in keys:
        if key in result:
            continue
        cache_key = f"{CACHE_PREFIX}{key}"
        if cache_key not in raw:
            continue
        try:
            value = json.loads(raw[cache_key])
            if isinstance(value, list):
                result[key] = [int(x) for x in value]
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return result


def _snapshot() -> dict:
    # .get() keeps this safe when a test (or a hot reload) swaps in a leaner
    # _task dict that predates the rate-limit fields.
    return {
        "state": _task["state"],
        "total": _task["total"],
        "done": _task["done"],
        "filled": _task["filled"],
        "failed": _task["failed"],
        "cached": _task.get("cached", 0),
        "fail_reasons": dict(_task.get("fail_reasons", {})),
        "rate_limited": bool(_task.get("rate_limited", False)),
        "retry_after": max(0.0, _rate_paused_until - time.time()),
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
    global _rate_paused_until, _rate_paused_by_domain
    known = get_map(books, cfg)
    cooldown = max(0.0, float(cfg.get("subcat_fail_cooldown_minutes", 30))) * 60
    rate_cooldown = max(
        0.0, float(cfg.get("subcat_rate_cooldown_minutes", 120))
    ) * 60
    fail_keys = [f"{FAIL_PREFIX}{library.key_of(b)}" for b in books]
    # v1.3: rate cooldowns are per (domain, book). The legacy unqualified key
    # is still queried so rows written by v1.2 keep suppressing retries.
    rate_keys: list[str] = []
    for b in books:
        key = library.key_of(b)
        rate_keys.append(f"{RATE_PREFIX}{key}")
        rate_keys.extend(f"{RATE_PREFIX}{d}:{key}" for d in _domains_for(b))
    recent_fail = (
        set(store.get_cache_map(fail_keys, cooldown)) if cooldown > 0 else set()
    )
    recent_rate = (
        set(store.get_cache_map(rate_keys, rate_cooldown))
        if rate_cooldown > 0 else set()
    )

    def rate_cooled(book: dict) -> bool:
        key = library.key_of(book)
        if f"{RATE_PREFIX}{key}" in recent_rate:
            return True
        return any(
            f"{RATE_PREFIX}{d}:{key}" in recent_rate for d in _domains_for(book)
        )

    pending = [
        b for b in books
        if library.key_of(b) not in known
        and f"{FAIL_PREFIX}{library.key_of(b)}" not in recent_fail
        and not rate_cooled(b)
    ]
    # Expire stale per-domain breakers before choosing where to send requests.
    now_ts = time.time()
    for domain in [d for d, until in _rate_paused_by_domain.items() if until <= now_ts]:
        del _rate_paused_by_domain[domain]
    with _lock:
        _collect_stalled()
        now = time.time()
        # A throttled mirror must not be hammered by every page refresh. The
        # circuit breaker holds automatic starts until the pause expires; the
        # explicit retry button (manual=True) can still override it.
        paused_for = _rate_paused_until - now
        if paused_for > 0 and not manual:
            _task.update(
                state="paused", cached=len(known), rate_limited=True,
                retry_after=paused_for,
            )
            return _snapshot()
        if manual:
            # The user explicitly asked to retry: clear all breakers so a
            # successful run is not reported as paused afterwards.
            _rate_paused_until = 0.0
            _rate_paused_by_domain.clear()
        elif _rate_paused_until <= now:
            _rate_paused_until = 0.0
        if _task["state"] == "running" or not pending:
            if not pending and _task["state"] not in ("running", "paused"):
                _task["state"] = "done"
                _task["cached"] = len(known)
            return _snapshot()
        if _task["stalled"] and not manual:
            return _snapshot()
        domains = _assign_domains(pending, cfg)
        _task.update(
            state="running", total=len(pending), done=0, filled=0, failed=0,
            cached=len(known), fail_reasons={}, rate_limited=False,
            retry_after=0.0, stalled=False, domains=domains,
            stall_after=max(30.0, float(cfg.get("subcat_stall_seconds", 90))),
            started_at=now, updated_at=now,
            cancel=threading.Event(),
        )
        event = _task["cancel"]
    thread = threading.Thread(
        target=_run, args=(list(pending), dict(cfg), event, domains), daemon=True
    )
    thread.start()
    return status()


def _fetch_one(book: dict, cfg: dict) -> tuple[str, list[int]]:
    # v1.3: use the domain assigned by the round-robin, and that domain's OWN
    # native link. A foreign hash on a new host is a hard 302 to the homepage.
    base = book.get("_fetch_base") or _base_of(book.get("url") or "")
    url, _ = library.resolve_url(book, base)
    # cache_html=False: the derived id is tiny, the raw detail page is not.
    html_text = fetch_page(url or book.get("url", ""), cfg, False, cache_html=False)
    ids = parse_subcategory(html_text)
    library.touch_ref(library.key_of(book), base, url or book.get("url", ""))
    return library.key_of(book), ids


def _classify_failure(exc: BaseException | None) -> str:
    """Bucket a failed detail-page request so the UI can explain WHY."""
    if exc is None:
        return "其它"
    if isinstance(exc, RateLimited) or is_rate_limited(str(exc)):
        return "站点限流"
    text = str(exc).lower()
    if "timeout" in text or "timed out" in text or "超时" in text:
        return "请求超时"
    if "pow" in text or "验证" in text or "challenge" in text:
        return "浏览器验证"
    if "http" in text or "404" in text or "403" in text:
        return "HTTP 错误"
    return "其它"


def _bump_reason(kind: str, count: int = 1) -> None:
    reasons = _task.setdefault("fail_reasons", {})
    reasons[kind] = reasons.get(kind, 0) + count


def _run(
    books: list[dict], cfg: dict, event: threading.Event,
    domains: list[str] | None = None,
) -> None:
    global _rate_paused_until
    workers = max(1, min(10, int(cfg.get("subcat_workers", 6))))
    batch_size = max(1, int(cfg.get("subcat_batch_size", 30)))
    pause = max(0.0, float(cfg.get("subcat_batch_pause", 0.5)))
    req_timeout = float(cfg.get("timeout", 15)) + 10
    rate_cooldown = max(
        0.0, float(cfg.get("subcat_rate_cooldown_minutes", 120))
    ) * 60
    domains = domains or _assign_domains(books, cfg)
    rate_stop = False

    try:
        for start in range(0, len(books), batch_size):
            if event.is_set() or rate_stop:
                break
            chunk = books[start : start + batch_size]
            # Re-assign every batch: a domain throttled in the previous batch
            # is now paused, so its books must move to another usable mirror.
            _assign_domains(chunk, cfg)
            writes: list[tuple[str, str]] = []
            fail_writes: list[tuple[str, str]] = []
            rate_writes: list[tuple[str, str]] = []
            lib_writes: list[tuple[str, list[int]]] = []
            # curl_cffi has its own timeout; this is a backstop for the rare
            # case where a connection hangs without ever firing it. Without
            # it, one hung request would freeze the ENTIRE batch at 0/N.
            batch_timeout = max(
                60.0, (math.ceil(len(chunk) / workers) + 1) * req_timeout
            )
            pool = ThreadPoolExecutor(max_workers=workers)
            futures = {}
            batch_rate = False
            try:
                futures = {pool.submit(_fetch_one, b, cfg): b for b in chunk}
                for future in as_completed(futures, timeout=batch_timeout):
                    book = futures[future]
                    key = library.key_of(book)
                    ids, err = None, None
                    try:
                        _, ids = future.result()
                    except Exception as exc:
                        err = exc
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
                            # v1.3 also persists it in the library (only fills
                            # a NULL classification, never overwrites one).
                            writes.append((f"{CACHE_PREFIX}{key}", json.dumps(ids)))
                            lib_writes.append((key, ids))
                            _task["filled"] += 1
                        else:
                            kind = _classify_failure(err)
                            _bump_reason(kind)
                            _task["failed"] += 1
                            if kind == "站点限流":
                                # v1.3: pause ONLY this domain. Other mirrors
                                # keep serving the rest of the queue.
                                domain = book.get("_fetch_base") or ""
                                _mark_domain_paused(domain, rate_cooldown, domains)
                                rate_writes.append(
                                    (f"{RATE_PREFIX}{domain}:{key}", "1")
                                )
                                # Legacy unqualified key kept so a v1.2 row
                                # (and the UI's coarse view) still applies.
                                rate_writes.append((f"{RATE_PREFIX}{key}", "1"))
                                batch_rate = True
                            else:
                                fail_writes.append((f"{FAIL_PREFIX}{key}", "1"))
                    if batch_rate:
                        # Stop the CURRENT batch (continuing would just produce
                        # more identical throttled pages), but not the whole
                        # run unless every domain is now paused.
                        break
                if batch_rate:
                    outstanding = sum(1 for f in futures if not f.done())
                    with _lock:
                        _task["done"] += outstanding
                        _task["failed"] += outstanding
                        _bump_reason("站点限流", outstanding)
                        _task["updated_at"] = time.time()
                    for f in futures:
                        f.cancel()
            except FutureTimeout:
                outstanding = sum(1 for f in futures if not f.done())
                with _lock:
                    _task["done"] += outstanding
                    _task["failed"] += outstanding
                    _bump_reason("请求超时", outstanding)
                    _task["updated_at"] = time.time()
                for f in futures:
                    f.cancel()
            finally:
                # wait=False: never let a hung worker keep the loop (and the
                # whole task) from terminating.
                pool.shutdown(wait=False, cancel_futures=True)

            if lib_writes:
                try:
                    for uid, ids in lib_writes:
                        library.set_subcategories(uid, ids)
                except Exception:
                    pass
            if writes:
                try:
                    store.set_cache_many(writes)
                except Exception:
                    with _lock:
                        _task["filled"] -= len(writes)
                        _task["failed"] += len(writes)
                        _bump_reason("写入失败", len(writes))
                    fail_writes.extend(
                        (f"{FAIL_PREFIX}{k[len(CACHE_PREFIX):]}", "1")
                        for k, _ in writes
                    )
            if fail_writes:
                try:
                    store.set_cache_many(fail_writes)
                except Exception:
                    pass
            if rate_writes:
                try:
                    store.set_cache_many(rate_writes)
                except Exception:
                    pass
            if batch_rate and all(_domain_paused(d) for d in domains):
                # Every usable mirror is throttled: halt the run and keep
                # automatic page loads from immediately starting a fresh
                # backfill. A single throttled domain does NOT get here.
                rate_stop = True
                with _lock:
                    _rate_paused_until = time.time() + rate_cooldown
                    _task["rate_limited"] = True
                    _task["retry_after"] = rate_cooldown
                break
            # Gentle pacing between batches keeps a first-time 500-page
            # backfill from looking like a burst to the anti-bot layer.
            if pause and start + batch_size < len(books):
                event.wait(pause)
    except Exception:
        # A background exception must never leave state stuck at "running".
        pass
    finally:
        with _lock:
            # Cancelled/paused before a batch started: report the remainder so
            # the strip always reaches N/N instead of freezing mid-way.
            if _task["done"] < _task["total"]:
                _task["done"] = _task["total"]
            _task["state"] = (
                "cancelled" if event.is_set()
                else "paused" if rate_stop
                else "done"
            )
            if rate_stop:
                _task["rate_limited"] = True
            _task["updated_at"] = time.time()
