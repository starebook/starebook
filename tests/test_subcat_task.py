"""Regression tests for the subcategory backfill progress / stall handling."""

import threading
import time

import pytest

from zlib_compass import subcat


def book(key):
    return {
        "book_key": key,
        "url": f"https://a.test/book/{key}/x.html",
        "category_id": 1,
    }


@pytest.fixture(autouse=True)
def reset_task(monkeypatch):
    """Isolate the module-level task and never touch the real cache DB."""
    monkeypatch.setattr(subcat, "_task", {
        "state": "idle", "total": 0, "done": 0, "filled": 0, "failed": 0,
        "stalled": False, "stall_after": 90.0,
        "started_at": 0.0, "updated_at": time.time(),
        "cancel": threading.Event(),
    })
    monkeypatch.setattr(subcat.store, "set_cache_many", lambda items: None)
    monkeypatch.setattr(subcat.store, "get_cache_map", lambda keys, ttl: {})


def _mark_running(n):
    subcat._task.update(
        state="running", total=n, done=0, filled=0, failed=0,
        stalled=False, updated_at=time.time(), stall_after=90.0,
    )


def test_progress_advances_per_book_not_per_batch(monkeypatch):
    # One worker makes the completions observable one at a time. The old code
    # only added len(chunk) AFTER the whole batch, so done stayed 0/N forever
    # from the UI's point of view.
    def slow(b, cfg):
        time.sleep(0.12)
        return b["book_key"], []

    monkeypatch.setattr(subcat, "_fetch_one", slow)
    cfg = {"subcat_workers": 1, "subcat_batch_pause": 0, "timeout": 15}
    books = [book(f"k{i}") for i in range(5)]
    _mark_running(len(books))
    ev = threading.Event()
    thread = threading.Thread(
        target=subcat._run, args=(books, cfg, ev), daemon=True
    )
    thread.start()
    time.sleep(0.35)
    mid = subcat.status()
    assert 0 < mid["done"] < len(books), mid
    thread.join(timeout=5)
    final = subcat.status()
    assert final["state"] == "done"
    assert final["done"] == len(books)
    assert final["filled"] == len(books)


def test_stall_watchdog_frees_a_stuck_task(monkeypatch):
    monkeypatch.setattr(
        subcat, "_fetch_one", lambda b, cfg: (b["book_key"], [])
    )
    books = [book("a")]
    subcat._task.update(
        state="running", total=1, done=0, filled=0, failed=0,
        stalled=False, updated_at=time.time() - 999, stall_after=60,
        cancel=threading.Event(),
    )
    snapshot = subcat.status()
    assert snapshot["state"] == "done"
    assert snapshot["stalled"] is True

    # A normal page refresh must not immediately restart the same hang.
    automatic = subcat.ensure_started(books, {"subcat_stall_seconds": 60})
    assert automatic["state"] == "done"
    assert automatic["stalled"] is True

    # The explicit retry button is allowed to restart it.
    manual = subcat.ensure_started(
        books, {"subcat_stall_seconds": 60}, manual=True
    )
    assert manual["stalled"] is False


def test_failed_books_are_cooled_down(monkeypatch):
    def fake_map(keys, ttl):
        # First call is the subcat lookup; the second is the failure cooldown.
        if keys and keys[0].startswith("subcat_fail:"):
            return {"subcat_fail:a": "1"}
        return {}

    monkeypatch.setattr(subcat.store, "get_cache_map", fake_map)
    monkeypatch.setattr(
        subcat, "_fetch_one", lambda b, cfg: (b["book_key"], [])
    )
    result = subcat.ensure_started(
        [book("a"), book("b")], {"subcat_fail_cooldown_minutes": 30}
    )
    # "a" failed recently and must not rejoin the queue on every refresh.
    assert result["total"] == 1


def test_run_converges_when_every_request_fails(monkeypatch):
    written = []
    monkeypatch.setattr(
        subcat.store, "set_cache_many", lambda items: written.extend(items)
    )

    def boom(b, cfg):
        raise RuntimeError("HTTP 404")

    monkeypatch.setattr(subcat, "_fetch_one", boom)
    books = [book(f"k{i}") for i in range(4)]
    _mark_running(len(books))
    subcat._run(
        books,
        {"subcat_workers": 2, "subcat_batch_pause": 0, "timeout": 15},
        threading.Event(),
    )
    result = subcat.status()
    assert result["state"] == "done"
    assert result["done"] == 4
    assert result["failed"] == 4
    assert result["filled"] == 0
    assert written and all(k.startswith("subcat_fail:") for k, _ in written)


def test_cancel_reports_full_progress(monkeypatch):
    monkeypatch.setattr(
        subcat, "_fetch_one", lambda b, cfg: (b["book_key"], [])
    )
    books = [book(f"k{i}") for i in range(5)]
    _mark_running(len(books))
    ev = threading.Event()
    ev.set()
    subcat._run(
        books,
        {"subcat_workers": 2, "subcat_batch_pause": 0, "timeout": 15},
        ev,
    )
    result = subcat.status()
    assert result["state"] == "cancelled"
    assert result["done"] == 5
