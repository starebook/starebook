"""Rate-limit circuit breaker for the subcategory backfill.

A throttled mirror answers EVERY detail page with the same non-book body.
Treating that as an ordinary 404 made the whole pool rejoin the queue after
30 minutes, so opening the panel the next morning looked like a brand-new
full backfill with dozens of failures.
"""

import threading
import time

import pytest

from zlib_compass import subcat
from zlib_compass.fetcher import RateLimited

# The fixture stubs _run so ensure_started() does not spawn real workers;
# tests that exercise the run itself call the original function directly.
_REAL_RUN = subcat._run


def book(key):
    return {
        "book_key": key,
        "url": f"https://a.test/book/{key}/x.html",
        "category_id": 1,
    }


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(subcat, "_task", {
        "state": "idle", "total": 0, "done": 0, "filled": 0, "failed": 0,
        "cached": 0, "fail_reasons": {}, "rate_limited": False,
        "retry_after": 0.0, "stalled": False, "stall_after": 90.0,
        "started_at": 0.0, "updated_at": time.time(),
        "cancel": threading.Event(),
    })
    monkeypatch.setattr(subcat, "_rate_paused_until", 0.0)
    monkeypatch.setattr(subcat.store, "set_cache_many", lambda items: None)
    monkeypatch.setattr(subcat.store, "get_cache_map", lambda keys, ttl: {})
    # ensure_started() would otherwise spawn a real worker thread.
    monkeypatch.setattr(subcat, "_run", lambda *a, **kw: None)


def _running(n):
    subcat._task.update(
        state="running", total=n, done=0, filled=0, failed=0,
        updated_at=time.time(),
    )


def test_classify_failure_buckets(monkeypatch):
    assert subcat._classify_failure(
        RateLimited("站点限流：本 IP 请求过多")
    ) == "站点限流"
    assert subcat._classify_failure(RuntimeError("HTTP 404")) == "HTTP 错误"
    assert subcat._classify_failure(RuntimeError("ReadTimeout")) == "请求超时"
    assert subcat._classify_failure(None) == "其它"


def test_throttled_detail_page_stops_the_run(monkeypatch):
    written = []
    monkeypatch.setattr(
        subcat.store, "set_cache_many", lambda items: written.extend(items)
    )

    def throttled(b, cfg):
        raise RateLimited("站点限流：本 IP 请求过多，请稍后重试")

    monkeypatch.setattr(subcat, "_fetch_one", throttled)
    books = [book(f"k{i}") for i in range(6)]
    _running(len(books))
    _REAL_RUN(
        books,
        {"subcat_workers": 1, "subcat_batch_pause": 0, "timeout": 15,
         "subcat_rate_cooldown_minutes": 120},
        threading.Event(),
    )
    s = subcat.status()
    assert s["state"] == "paused"
    assert s["rate_limited"] is True
    assert s["retry_after"] > 7000
    assert s["fail_reasons"].get("站点限流", 0) >= 1
    assert written and all(k.startswith("subcat_rate:") for k, _ in written)
    assert subcat._rate_paused_until > time.time()


def test_automatic_start_is_held_during_the_pause(monkeypatch):
    subcat._rate_paused_until = time.time() + 600
    s = subcat.ensure_started(
        [book("a"), book("b")], {"subcat_rate_cooldown_minutes": 120}
    )
    assert s["state"] == "paused"
    assert s["retry_after"] > 500
    assert s["rate_limited"] is True
    # No new task was started (the state snapshot must not say running).
    assert subcat._task["state"] == "paused"


def test_manual_retry_clears_the_breaker(monkeypatch):
    subcat._rate_paused_until = time.time() + 600
    s = subcat.ensure_started(
        [book("a")], {"subcat_rate_cooldown_minutes": 120}, manual=True
    )
    assert s["state"] == "running"
    assert subcat._rate_paused_until == 0.0
    assert s["rate_limited"] is False


def test_rate_failures_use_their_own_long_cooldown(monkeypatch):
    calls = []

    def fake_map(keys, ttl):
        calls.append((keys[0] if keys else "", ttl))
        if keys and keys[0].startswith("subcat_rate:"):
            return {"subcat_rate:a": "1"}
        return {}

    monkeypatch.setattr(subcat.store, "get_cache_map", fake_map)
    s = subcat.ensure_started(
        [book("a"), book("b")],
        {"subcat_fail_cooldown_minutes": 30,
         "subcat_rate_cooldown_minutes": 120},
    )
    # "a" is in the long rate cooldown and must not rejoin the queue.
    assert s["total"] == 1
    rate_calls = [ttl for prefix, ttl in calls if prefix.startswith("subcat_rate:")]
    assert rate_calls and rate_calls[0] == 120 * 60


def test_cached_count_is_reported(monkeypatch):
    def fake_map(keys, ttl):
        if keys and keys[0].startswith("subcat:"):
            return {"subcat:a": "[]"}
        return {}

    monkeypatch.setattr(subcat.store, "get_cache_map", fake_map)
    s = subcat.ensure_started(
        [book("a"), book("b")], {"subcat_fail_cooldown_minutes": 30}
    )
    assert s["cached"] == 1
    assert s["total"] == 1
