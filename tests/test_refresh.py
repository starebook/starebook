"""v1.2 stage 3: refresh robustness.

Covers the four issues reported after a forced re-fetch:
1. empty class pages must not be reported as per-page errors;
2. a degraded fetch must never replace a good pool with an empty list;
3. an empty/challenge page must never overwrite a good page in the cache;
4. the digest carries one global ``fetched_at`` stamp.
"""

import json
import threading
import time

import pytest

from zlib_compass import service, store, zh_channel

BASE = "https://a.test"


def book(key, gid, cid=1, language="English"):
    return {
        "book_key": key, "title": key, "authors": [], "format": "PDF",
        "language": language, "year": 2024, "size": "1 MB",
        "category": f"C{cid}", "category_id": cid, "global_id": gid,
        "cover": "", "url": f"{BASE}/book/{key}/x.html",
    }


TREE = [
    {"id": 1, "name": "A", "zh": "A", "children": []},
    {"id": 2, "name": "B", "zh": "B", "children": []},
]


@pytest.fixture(autouse=True)
def clean_refresh_state():
    service._refresh.update(
        state="idle", started_at=0.0, finished_at=0.0, books=0, new_books=0,
        errors=[], stale=False, fetched_at=0.0,
    )
    yield


def patch_network(monkeypatch, pages):
    """pages: {parent_id: (html_marker, [books])}"""
    def fake_fetch(url, cfg, force=False, cache_html=True):
        for pid, (marker, _) in pages.items():
            if f"/category/{pid}?" in url:
                return marker
        return "CATEGORIES"

    def fake_parse(html, base, category, limit=30):
        for pid, (marker, items) in pages.items():
            if html == marker:
                return list(items)
        return []

    monkeypatch.setattr(service, "fetch_page", fake_fetch)
    monkeypatch.setattr(service, "parse_category_tree", lambda html: TREE)
    monkeypatch.setattr(service, "parse_books", fake_parse)


def cfg():
    return {"selected": BASE, "max_books": 100, "cache_minutes": 30,
            "parent_page_limit": 50, "workers": 2}


def test_successful_digest_records_one_global_fetch_time(monkeypatch):
    patch_network(monkeypatch, {
        1: ("H1", [book("a1", 10, 1), book("a2", 11, 1)]),
        2: ("H2", [book("b1", 20, 2)]),
    })
    result = service.build_digest(cfg(), force=True)
    assert len(result["books"]) == 3
    assert result["stale"] is False
    assert isinstance(result["fetched_at"], float)
    # The same stamp is served from cache, so the UI never shows a moving time.
    cached = service.build_digest(cfg())
    assert cached["fetched_at"] == result["fetched_at"]


def test_empty_fetch_keeps_the_previous_pool(monkeypatch):
    patch_network(monkeypatch, {
        1: ("H1", [book("a1", 10, 1), book("a2", 11, 1)]),
        2: ("H2", [book("b1", 20, 2)]),
    })
    first = service.build_digest(cfg(), force=True)
    assert len(first["books"]) == 3

    # Throttled refresh: every class answers with a page that has no book card.
    patch_network(monkeypatch, {
        1: ("E1", []),
        2: ("E2", []),
    })
    second = service.build_digest(cfg(), force=True)
    assert {b["book_key"] for b in second["books"]} == {"a1", "a2", "b1"}
    assert second["stale"] is True
    assert second["fetched_at"] == first["fetched_at"]  # stamp of the shown data
    assert any("已保留上次结果" in e for e in second["errors"])
    assert second["notes"] == []


def test_partial_fetch_keeps_the_bigger_previous_pool(monkeypatch):
    patch_network(monkeypatch, {
        1: ("H1", [book("a1", 10, 1), book("a2", 11, 1)]),
        2: ("H2", [book("b1", 20, 2)]),
    })
    service.build_digest(cfg(), force=True)

    # One class still works, the other is empty: 1 < 3 with an empty class is a
    # degraded fetch, not a smaller site.
    patch_network(monkeypatch, {
        1: ("E1", []),
        2: ("H2", [book("b1", 20, 2)]),
    })
    result = service.build_digest(cfg(), force=True)
    assert len(result["books"]) == 3
    assert result["stale"] is True
    assert any("只拿到 1 本" in e for e in result["errors"])


def test_empty_page_never_overwrites_a_good_page_cache(monkeypatch):
    patch_network(monkeypatch, {
        1: ("GOOD-A", [book("a1", 10, 1)]),
        2: ("GOOD-B", [book("b1", 20, 2)]),
    })
    service.build_digest(cfg(), force=True)
    url = f"{BASE}/category/1?order=date"
    assert store.get_cache(f"page:{url}", 3600) == "GOOD-A"

    patch_network(monkeypatch, {
        1: ("CHALLENGE", []),
        2: ("GOOD-B", [book("b1", 20, 2)]),
    })
    service.build_digest(cfg(), force=True)
    # The throttled page must not poison the cache used by normal loads.
    assert store.get_cache(f"page:{url}", 3600) == "GOOD-A"


def test_first_ever_failure_returns_no_books_but_an_error(monkeypatch):
    patch_network(monkeypatch, {1: ("E1", []), 2: ("E2", [])})
    result = service.build_digest(cfg(), force=True)
    assert result["books"] == []
    assert result["stale"] is False
    assert result["errors"] == []  # empty pages are not errors
    assert result["notes"]  # but they are explained once


def test_background_refresh_reports_done(monkeypatch):
    # v1.4: the background refresh delegates to the true incremental check.
    monkeypatch.setattr(
        service, "check_new",
        lambda cfg: {
            "ok": True, "stale": False, "pool_books": 1, "new_books": 1,
            "errors": [], "notes": [], "fetched_at": 1700000000.0,
            "per_category": {1: 1},
        },
    )
    service.start_refresh(cfg())
    for _ in range(200):
        state = service.refresh_status()
        if state["state"] != "running":
            break
        time.sleep(0.01)
    assert state["state"] == "done"
    assert state["books"] == 1
    assert state["fetched_at"] == 1700000000.0


def test_background_refresh_reports_failure(monkeypatch):
    monkeypatch.setattr(
        service, "check_new",
        lambda cfg: {
            "ok": False, "stale": True, "pool_books": 1, "new_books": 0,
            "errors": ["本次抓取没有拿到任何书，已保留上次结果（01-01 00:00）。"],
            "notes": [], "fetched_at": 1.0, "per_category": {},
        },
    )
    service.start_refresh(cfg())
    for _ in range(200):
        state = service.refresh_status()
        if state["state"] != "running":
            break
        time.sleep(0.01)
    assert state["state"] == "failed"
    assert state["stale"] is True


# --- zh channel: empty pages are a normal end, not an error ---------------

def test_zh_empty_pages_are_counted_not_reported(monkeypatch):
    home = {
        "base": BASE, "categories": [], "category_tree": [], "errors": [],
        "books": [book("a1", 100, 36, "Chinese")], "fetched_at": 123.0,
        "parent_total": 1, "parent_covered": 1,
    }

    def fake_fetch(url, cfg, force=False, cache_html=True):
        return "EMPTY-PAGE"

    def fake_parse(html, base, category, limit):
        return []

    monkeypatch.setattr(zh_channel, "fetch_page", fake_fetch)
    monkeypatch.setattr(zh_channel, "parse_books", fake_parse)
    zh_channel._task.update(
        state="idle", total=0, done=0, requests=0, zh_total=0, target=500,
        reason="", last_progress=0.0, cancel=threading.Event(),
    )

    cfg = {"zh_max_books": 500, "zh_max_pages": 2, "zh_max_classes": 5,
           "cache_minutes": 30, "parent_page_limit": 50}
    zh_channel._run(home, cfg, threading.Event())

    result = json.loads(store.get_cache(zh_channel.cache_key(BASE), 3600))
    assert result["errors"] == []
    assert result["zh_meta"]["empty_pages"] == 1
    assert result["notes"] and "没有返回书卡" in result["notes"][0].replace("未返回书卡", "没有返回书卡")
    assert result["fetched_at"] == 123.0


# --- throttling is reported, not silently rendered as "0 books" -----------

def test_rate_limited_body_is_detected():
    from zlib_compass import fetcher

    body = "Too many requests from your IP 37.9.33.56. Try again later. Err #ipd3"
    assert fetcher.is_rate_limited(body) is True
    assert fetcher.is_rate_limited("<html><z-bookcard href='/book/a/x.html'>") is False


def test_unparseable_category_page_is_an_error_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(service, "fetch_page", lambda *a, **kw: "<html>nothing</html>")
    monkeypatch.setattr(service, "parse_category_tree", lambda html: [])
    result = service.build_digest(cfg(), force=True)
    assert result["books"] == []
    assert "没有解析出任何分类" in result["errors"][0]


# --- throttling is reported, not silently rendered as "0 books" -----------

def test_rate_limited_body_is_detected():
    from zlib_compass import fetcher

    body = "Too many requests from your IP 37.9.33.56. Try again later. Err #ipd3"
    assert fetcher.is_rate_limited(body) is True
    assert fetcher.is_rate_limited("<html><z-bookcard href='/book/a/x.html'>") is False


def test_unparseable_category_page_is_an_error_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(service, "fetch_page", lambda *a, **kw: "<html>nothing</html>")
    monkeypatch.setattr(service, "parse_category_tree", lambda html: [])
    result = service.build_digest(cfg(), force=True)
    assert result["books"] == []
    assert "没有解析出任何分类" in result["errors"][0]
