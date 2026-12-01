"""v1.2: local first-seen registry, powering the "新" badge only.

There is no 入库时间 column and no ingest-time sort by design: a single fetch
registers the whole pool within the same instant, so those timestamps carry no
ordering information (measured: 500 rows, one distinct timestamp). Only the
badge carries real signal. These tests lock that in.

All tests use the isolated temp DB from tests/conftest.py, never the user's
real ~/.config/zlib-compass/state.db.
"""

import time

from zlib_compass import ingested, service, store


def seed(key, first_seen_at, baseline=False):
    """Force a known first-seen row (register_ingested always uses time.time())."""
    with store.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ingested(book_key, first_seen_at, baseline) "
            "VALUES (?, ?, ?)",
            (key, first_seen_at, 1 if baseline else 0),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, '1')",
            (ingested.BASELINE_META_KEY,),
        )


def books(*keys):
    return [
        {
            "book_key": k, "book_uid": k, "title": k, "authors": [], "format": "PDF",
            "language": "中文", "year": 2024, "size": "1 MB",
            "category": "P1", "category_id": 1, "global_id": 100 + i,
            "cover": "", "url": f"https://a.test/book/{k}/x.html",
        }
        for i, k in enumerate(keys)
    ]


# --- store layer: idempotence ---------------------------------------------

def test_register_is_idempotent_and_never_overwrites():
    assert store.register_ingested(["a", "b", "a"]) == 2
    before = store.ingested_map(["a", "b"])
    time.sleep(0.01)
    assert store.register_ingested(["a", "b"], baseline=True) == 0
    after = store.ingested_map(["a", "b"])
    assert after == before
    assert not after["a"]["baseline"]  # baseline flag cannot be flipped either
    assert store.register_ingested(["c"]) == 1
    assert "c" in store.ingested_map(["a", "b", "c"])


def test_forget_ingested_supports_local_demo():
    """The demo-new command forgets rows so the badge can be exercised today."""
    now = time.time()
    seed("a", now - 60)
    seed("b", now - 60)
    assert store.forget_ingested(["a", "missing"]) == 1
    assert set(store.ingested_map(["a", "b"])) == {"b"}
    # The one-time baseline marker must survive, otherwise the next request
    # would silently re-baseline everything and no badge would ever show.
    assert store.get_meta(ingested.BASELINE_META_KEY) == "1"
    pool = books("a")
    ingested.annotate(pool, {}, now=now)
    assert pool[0]["ingested_baseline"] is False
    assert pool[0]["is_new"] is True


def test_baseline_written_once_for_the_initial_pool():
    pool = books("a", "b", "c")
    ingested.annotate(pool, {"ingest_badge_hours": 24})
    assert all(b["ingested_baseline"] for b in pool)
    assert all(not b["is_new"] for b in pool)
    assert store.get_meta(ingested.BASELINE_META_KEY) == "1"

    # Later arrivals are real new books, not re-baselined.
    later = books("a", "b", "c", "d")
    stats = ingested.annotate(later, {"ingest_badge_hours": 24})
    by_key = {b["book_key"]: b for b in later}
    assert by_key["a"]["ingested_baseline"] is True
    assert by_key["d"]["ingested_baseline"] is False
    assert by_key["d"]["is_new"] is True
    assert stats["new_total"] == 1


def test_empty_digest_does_not_consume_the_baseline():
    assert ingested.annotate([], {})["new_total"] == 0
    assert store.get_meta(ingested.BASELINE_META_KEY) is None
    pool = books("a")
    ingested.annotate(pool, {})
    assert pool[0]["ingested_baseline"] is True


def test_delete_digest_cache_does_not_touch_ingested():
    """Switching mirrors clears digest caches only."""
    pool = books("a", "b")
    ingested.annotate(pool, {})
    store.set_cache("digest:v2:https://a.test", "{}")
    store.delete_cache("digest:v2:https://a.test")
    assert store.get_cache("digest:v2:https://a.test", 3600) is None
    rec = store.ingested_map(["a", "b"])
    assert set(rec) == {"a", "b"} and rec["a"]["baseline"]


# --- badge window ---------------------------------------------------------

def test_badge_window_only_controls_the_badge():
    now = time.time()
    seed("fresh", now - 3600)            # 1h ago -> inside the 24h window
    seed("old", now - 25 * 3600)         # 25h ago -> outside
    seed("legacy", now - 3600, baseline=True)
    pool = books("fresh", "old", "legacy")
    ingested.annotate(pool, {"ingest_badge_hours": 24}, now=now)
    by_key = {b["book_key"]: b for b in pool}
    assert by_key["fresh"]["is_new"] is True
    assert by_key["old"]["is_new"] is False       # aged out of the window
    assert by_key["legacy"]["is_new"] is False    # baseline never badged
    # The window must not filter anything out.
    assert len(pool) == 3


def test_badge_hours_configurable_and_invalid_falls_back():
    now = time.time()
    seed("a", now - 10 * 3600)
    pool = books("a")
    ingested.annotate(pool, {"ingest_badge_hours": 2}, now=now)
    assert pool[0]["is_new"] is False
    ingested.annotate(pool, {"ingest_badge_hours": 48}, now=now)
    assert pool[0]["is_new"] is True
    assert ingested.badge_hours({"ingest_badge_hours": "oops"}) == 24.0
    assert ingested.badge_hours({"ingest_badge_hours": -5}) == 0.0


# --- service layer --------------------------------------------------------

def fake_digest(base, keys):
    return {
        "base": base,
        "categories": [{"id": 1, "name": "P1"}],
        "category_tree": [{"id": 1, "name": "P1", "children": []}],
        "books": [
            {**b, "url": f"{base}/book/{b['book_key']}/x.html"}
            for b in books(*keys)
        ],
        "errors": [],
    }


def _patch(monkeypatch, digest):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: digest)
    monkeypatch.setattr(service.subcat, "get_map", lambda b, cfg: {})
    monkeypatch.setattr(store, "clicked_keys", lambda: set())


def test_default_sort_untouched_and_badge_count(monkeypatch):
    now = time.time()
    seed("a", now - 100, baseline=True)
    seed("b", now - 10)
    seed("c", now - 5)
    _patch(monkeypatch, fake_digest("https://a.test", ["a", "b", "c"]))
    cfg = {"max_books": 100, "page_size": 20, "ingest_badge_hours": 24}
    r = service.query_books(cfg)
    assert r["sort"] == "added"
    assert [b["book_key"] for b in r["items"]] == ["c", "b", "a"]  # global_id desc
    assert r["ingested_new_total"] == 2
    assert r["ingested_badge_hours"] == 24
    # The removed 入库时间 column must not linger in the payload.
    assert "ingested_label" not in r["items"][0]
    assert "ingested_exact" not in r["items"][0]


def test_no_ingest_sort_option_falls_back_to_default(monkeypatch):
    """A stale UI/bookmark passing sort=ingested must not crash or reorder."""
    _patch(monkeypatch, fake_digest("https://a.test", ["a", "b", "c"]))
    cfg = {"max_books": 100, "page_size": 20}
    r = service.query_books(cfg, sort="ingested")
    assert [b["book_key"] for b in r["items"]] == ["c", "b", "a"]


def test_switching_address_never_rebadges_existing_books(monkeypatch):
    """The core guarantee the user asked for: 切址不影响新收录角标."""
    now = time.time()
    current = {"d": fake_digest("https://a.test", ["a", "b"])}
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: current["d"])
    monkeypatch.setattr(service.subcat, "get_map", lambda b, cfg: {})
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 20, "ingest_badge_hours": 24}

    # First run on mirror A: everything is historical baseline.
    first = service.query_books(cfg)
    assert all(b["ingested_baseline"] and not b["is_new"] for b in first["items"])

    # A genuinely new arrival on A gets a precise timestamp and a badge.
    seed("a", now - 7200)  # pretend "a" was first seen 2h ago, not baseline
    current["d"] = fake_digest("https://a.test", ["a", "b", "c"])
    on_a = service.query_books(cfg)
    by_key = {b["book_key"]: b for b in on_a["items"]}
    a_at = by_key["a"]["ingested_at"]
    assert by_key["a"]["is_new"] is True
    assert by_key["c"]["is_new"] is True

    # Simulate /api/select: clear digest caches for the new mirror, keep
    # the ingested table. Mirror B has the same books plus one more.
    store.delete_cache("digest:https://b.test")
    store.delete_cache("digest:v2:https://b.test")
    current["d"] = fake_digest("https://b.test", ["a", "b", "c", "d"])
    on_b = service.query_books(cfg)
    by_key = {b["book_key"]: b for b in on_b["items"]}
    assert by_key["a"]["ingested_at"] == a_at   # unchanged, not re-badged
    assert by_key["a"]["is_new"] is True        # still genuinely new
    assert by_key["b"]["ingested_baseline"] is True  # old book stays old
    assert by_key["d"]["is_new"] is True        # truly unseen book is new
    assert on_b["ingested_new_total"] == 3
