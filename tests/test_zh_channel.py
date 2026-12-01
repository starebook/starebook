"""v1.2 stage 2: the dedicated 中文 500 channel.

Network is never touched: ``fetch_page`` and ``parse_books`` are monkeypatched
so these tests only exercise ranking, de-duplication, stop conditions and
caching. All DB access uses the isolated temp DB from tests/conftest.py.
"""

import threading

import pytest

from zlib_compass import store, zh_channel


def book(key, language, gid, cid=1, title=None):
    return {
        "book_key": key, "title": title or key, "authors": [],
        "format": "PDF", "language": language, "year": 2024, "size": "1 MB",
        "category": f"C{cid}", "category_id": cid, "global_id": gid,
        "cover": "", "url": f"https://a.test/book/{key}/x.html",
    }


def home_digest(books):
    return {
        "base": "https://a.test",
        "categories": [], "category_tree": [],
        "books": books, "errors": [],
        "parent_total": 39, "parent_covered": 39,
    }


@pytest.fixture(autouse=True)
def reset_task():
    def reset():
        zh_channel._task.update(
            state="idle", total=0, done=0, requests=0, zh_total=0,
            target=500, reason="", last_progress=0.0,
            cancel=threading.Event(),
        )
    reset()
    yield
    reset()


# --- language membership --------------------------------------------------

def test_is_zh_counts_chinese_and_traditional_only():
    assert zh_channel.is_zh({"language": "中文"})
    assert zh_channel.is_zh({"language": "Chinese"})            # mirror's raw label
    assert zh_channel.is_zh({"language": "Traditional Chinese"})
    assert zh_channel.is_zh({"language": "繁体字"})
    # Mandarin is mostly audiobooks/oral drills and is NOT part of 中文+繁体字.
    assert not zh_channel.is_zh({"language": "Mandarin"})
    assert not zh_channel.is_zh({"language": "English"})


# --- ranking --------------------------------------------------------------

def test_rank_parents_orders_by_density_and_drops_empty_classes():
    pools = {
        1: [book("a", "Chinese", 10), book("b", "English", 11),
            book("c", "English", 12), book("d", "English", 13)],   # 25%
        36: [book("e", "Chinese", 20), book("f", "Chinese", 21)],  # 100%
        8: [book("g", "Chinese", 30), book("h", "English", 31)],   # 50%
        9: [book("i", "English", 40)],                             # 0% -> dropped
    }
    ranked = zh_channel.rank_parents(pools)
    assert [r["id"] for r in ranked] == [36, 8, 1]
    assert ranked[0]["density"] == 1.0
    assert ranked[0]["count"] == 2
    assert ranked[0]["min_id"] == 20


def test_rank_parents_breaks_density_ties_by_count_then_id():
    pools = {
        1: [book("a", "Chinese", 100), book("b", "English", 101)],   # 50%, 1 本
        2: [book("c", "Chinese", 200), book("d", "Chinese", 201),
            book("e", "English", 202), book("f", "English", 203)],   # 50%, 2 本
    }
    ranked = zh_channel.rank_parents(pools)
    assert [r["id"] for r in ranked] == [2, 1]


# --- fallback vs cache ----------------------------------------------------

def test_home_fallback_keeps_only_chinese_newest_first():
    digest = home_digest([
        book("a", "Chinese", 10), book("b", "English", 99),
        book("c", "Traditional Chinese", 50),
    ])
    out = zh_channel.home_fallback(digest, {"zh_max_books": 500})
    assert [b["book_key"] for b in out["books"]] == ["c", "a"]
    assert out["view"] == "zh" and out["zh_partial"] is True


def test_cache_key_is_global():
    # v1.3: the Chinese pool is mirror-independent, so switching addresses
    # must not invalidate the cache and trigger a fresh paging run.
    assert zh_channel.cache_key("https://a.test") == zh_channel.cache_key("https://b.test")
    assert zh_channel.cache_key("https://a.test/") == zh_channel.cache_key("https://a.test")


def test_cached_ignores_empty_payload():
    store.set_cache(zh_channel.cache_key("https://a.test"), "{}")
    cfg = {"selected": "https://a.test", "cache_minutes": 30}
    assert zh_channel.cached(cfg) is None


# --- the paging run -------------------------------------------------------

def _patch_network(monkeypatch, pages):
    """pages: {(parent_id, page): [books]}, served for ?page=N requests."""
    def fake_fetch(url, cfg, force=False, cache_html=True):
        return url

    def fake_parse(html, base, category, limit):
        for (cid, page), items in pages.items():
            if f"/category/{cid}?" in html and f"page={page}" in html:
                return items
        return []

    monkeypatch.setattr(zh_channel, "fetch_page", fake_fetch)
    monkeypatch.setattr(zh_channel, "parse_books", fake_parse)


def test_run_reaches_target_dedupes_and_caches(monkeypatch):
    home = home_digest([
        book("a1", "Chinese", 100, cid=36), book("a2", "Chinese", 101, cid=36),
        book("b1", "Chinese", 90, cid=8), book("b2", "English", 91, cid=8),
    ])
    # Page 2 repeats a2 (adjacent pages overlap) and adds two new Chinese books.
    _patch_network(monkeypatch, {
        (36, 2): [book("a2", "Chinese", 101, cid=36),
                  book("a3", "Chinese", 102, cid=36),
                  book("a4", "Chinese", 103, cid=36)],
    })
    cfg = {"zh_max_books": 5, "zh_max_pages": 2, "zh_max_classes": 12,
           "cache_minutes": 30, "parent_page_limit": 50}

    zh_channel._run(home, cfg, threading.Event())

    books = store.get_cache(zh_channel.cache_key("https://a.test"), 3600)
    assert books
    import json
    result = json.loads(books)
    keys = [b["book_key"] for b in result["books"]]
    assert keys == ["a4", "a3", "a2", "a1", "b1"]     # ids desc, a2 not duplicated
    assert result["zh_meta"]["complete"] is True
    assert result["zh_meta"]["reason"] == "reached"
    assert zh_channel.status()["state"] == "done"


def test_run_stops_a_class_when_its_page_is_already_older(monkeypatch):
    """Deeper pages only get older: a stale page must not enter the pool."""
    home = home_digest([book("a1", "Chinese", 500, cid=36)])
    _patch_network(monkeypatch, {
        (36, 2): [book("old1", "Chinese", 10, cid=36),
                  book("old2", "Chinese", 11, cid=36)],
    })
    cfg = {"zh_max_books": 500, "zh_max_pages": 3, "zh_max_classes": 5,
           "cache_minutes": 30, "parent_page_limit": 50}

    zh_channel._run(home, cfg, threading.Event())

    import json
    result = json.loads(store.get_cache(zh_channel.cache_key("https://a.test"), 3600))
    assert [b["book_key"] for b in result["books"]] == ["a1"]
    assert result["zh_meta"]["complete"] is False
    assert result["zh_meta"]["reason"] == "exhausted"


def test_run_skips_a_class_with_no_chinese_on_page_two(monkeypatch):
    home = home_digest([book("a1", "Chinese", 100, cid=36)])
    _patch_network(monkeypatch, {
        (36, 2): [book("e1", "English", 101, cid=36)],
    })
    cfg = {"zh_max_books": 500, "zh_max_pages": 3, "zh_max_classes": 5,
           "cache_minutes": 30, "parent_page_limit": 50}

    zh_channel._run(home, cfg, threading.Event())

    import json
    result = json.loads(store.get_cache(zh_channel.cache_key("https://a.test"), 3600))
    assert [b["book_key"] for b in result["books"]] == ["a1"]


def test_ensure_started_does_not_restart_when_cache_is_fresh(monkeypatch):
    store.set_cache(
        zh_channel.cache_key("https://a.test"),
        '{"base":"https://a.test","books":[{"book_key":"a","global_id":1}],'
        '"categories":[],"category_tree":[],"errors":[]}',
    )
    cfg = {"selected": "https://a.test", "cache_minutes": 30, "zh_max_books": 500}

    def boom(*a, **kw):
        raise AssertionError("must not page again when the cache is valid")

    monkeypatch.setattr(zh_channel, "fetch_page", boom)
    status = zh_channel.ensure_started(home_digest([book("a", "Chinese", 1)]), cfg)
    assert status["state"] == "done"
