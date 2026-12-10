"""v1.4: sliding window, true incremental check, adaptive catch-up planning.

All tests run against the isolated temp DB from conftest.py and never touch
the network. `fetch_page` / parsers are always monkeypatched.
"""

import json

import pytest

from starebook import library, service, store, window

BASE = "https://a.test"


def card(key, gid, cid=1, title=None, publisher="Pub"):
    return {
        "book_key": key, "title": title or f"Title {gid}",
        "authors": ["Author"], "publisher": publisher,
        "format": "PDF", "language": "中文", "year": 2026,
        "size": "1 MB", "category": f"C{cid}", "category_id": cid,
        "cover": "", "global_id": gid, "added_rank": 1,
        "path": f"/book/{key}/slug.html",
        "url": f"{BASE}/book/{key}/slug.html",
    }


def seed(books, ts, base=BASE):
    library.upsert(books, base, ts)


# --- stage A: baseline / cursor -------------------------------------------

def test_baseline_is_last_batch_and_excludes_older_stock():
    seed([card("old1", 1), card("old2", 2)], 100.0)
    seed([card("mid", 3)], 200.0)
    seed([card("new1", 4), card("new2", 5)], 300.0)
    report = window.ensure_baseline()
    assert report["skipped"] is False
    assert window.baseline_ts() == 300.0
    assert set(window.window_uids()) == {"zlib:4", "zlib:5"}
    assert library.count() == 5           # nothing was deleted


def test_ensure_seen_store_archives_the_retired_global_cursor():
    store.set_meta(window.LEGACY_CURSOR_KEY, "1700000000.5")
    report = window.ensure_seen_store()
    assert report["skipped"] is False
    assert store.get_meta("window_legacy_cursor_v1") == "1700000000.5"
    assert window.loaded_uids() == set() and window.cleared_uids() == set()
    # Idempotent, and the retired cursor is never replayed into the new model.
    assert window.ensure_seen_store()["skipped"] is True
    assert window.window_uids() == []


def test_archive_all_as_seen_clears_the_window_without_deleting_books():
    # User-approved one-time cut: everything collected so far counts as
    # browsed, so the stream starts clean for future fetch batches.
    seed([card("stock", 1)], 100.0)                      # pre-upgrade stock
    seed([card("last", 2), card("last2", 3)], 200.0)     # becomes baseline
    window.ensure_baseline()                             # baseline = 200.0
    window.ensure_seen_store()
    seed([card("r1", 4)], 300.0)                         # round after upgrade
    seed([card("r2", 5), card("r3", 6)], 400.0)          # another round
    assert window.window_uids() == ["zlib:6", "zlib:5", "zlib:4",
                                    "zlib:3", "zlib:2"]
    report = window.archive_all_as_seen()
    assert report["skipped"] is False
    assert report["batches"] == 3 and report["books"] == 5
    assert report["remaining"] == 0
    assert window.window_uids() == []
    assert window.window_segments() == []
    assert library.count() == 6                          # nothing deleted
    # first_seen_at is a fact; the cut must never rewrite it.
    with store.connect() as conn:
        stamps = {r[0] for r in conn.execute(
            "SELECT first_seen_at FROM books").fetchall()}
    assert stamps == {100.0, 200.0, 300.0, 400.0}


def test_archive_runs_once_and_never_hides_future_batches():
    seed([card("a", 10)], 500.0)
    window.ensure_baseline()
    window.ensure_seen_store()
    seed([card("b", 11)], 600.0)
    assert window.archive_all_as_seen()["skipped"] is False
    assert window.window_uids() == []
    assert store.get_meta(window.ARCHIVE_ALL_KEY) == "1"
    # A second boot must not archive again.
    assert window.archive_all_as_seen()["skipped"] is True
    # A batch fetched AFTER the cut has no seen entry -> shown in full.
    seed([card("fresh1", 12), card("fresh2", 13)], 700.0)
    assert window.window_uids() == ["zlib:13", "zlib:12"]
    # Simulate a real second startup: all helpers skip, the fresh batch stays.
    window.ensure_baseline()
    window.ensure_seen_store()
    window.archive_all_as_seen()
    assert window.window_uids() == ["zlib:13", "zlib:12"]
    assert library.count() == 4


def test_archive_respects_partial_progress_and_is_reversible():
    seed([card("base", 20)], 800.0)
    window.ensure_baseline()
    window.ensure_seen_store()
    seed([card("n1", 21), card("n2", 22), card("n3", 23)], 900.0)
    # One book has appeared on screen but not been cleared yet: it stays in
    # the stream until 「清除已逛」 is pressed.
    window.mark_loaded(["zlib:23"])
    assert window.window_uids() == ["zlib:23", "zlib:22", "zlib:21", "zlib:20"]
    report = window.archive_all_as_seen()
    # Archive clears EVERY window book (appeared or not); none is deleted.
    assert report["books"] == 4
    assert window.window_uids() == []
    assert window.cleared_uids() == {"zlib:20", "zlib:21", "zlib:22", "zlib:23"}
    # Reversible: reset ONLY the cleared set, keep the marker so startup does
    # not archive a second time. Books were never deleted.
    window._write_uid_set(window.CLEARED_KEY, set())
    assert window.archive_all_as_seen()["skipped"] is True
    assert len(window.window_uids()) == 4
    assert library.count() == 4


def test_appeared_books_stay_visible_until_clear_and_others_survive():
    seed([card("a", 10)], 500.0)
    seed([card("b", 11), card("c", 12)], 600.0)
    window.ensure_baseline()
    assert window.window_uids() == ["zlib:12", "zlib:11"]
    # Appearing does NOT remove a book; only 清除已逛 does.
    window.mark_loaded(["zlib:12"])
    assert window.window_uids() == ["zlib:12", "zlib:11"]
    r = window.clear_seen()
    assert r["ok"] is True and r["cleared"] == 1 and r["remaining"] == 1
    assert window.window_uids() == ["zlib:11"]
    assert library.count() == 3                  # nothing was deleted
    assert window.window_summary()["total_seen"] == 1


def test_clear_seen_is_idempotent_and_resets_the_appeared_batch():
    seed([card("a", 20), card("b", 21), card("c", 22)], 700.0)
    window.ensure_baseline()
    window.mark_loaded(["zlib:22", "zlib:21"])   # appeared in this browsing
    r = window.clear_seen()
    assert r["cleared"] == 2
    assert window.window_uids() == ["zlib:20"]
    # A second clear with nothing newly appeared is a no-op (never rewinds).
    assert window.clear_seen()["cleared"] == 0
    assert window.window_uids() == ["zlib:20"]
    # New page appears -> fresh appeared batch, clear again removes only those.
    window.mark_loaded(["zlib:20"])
    assert window.clear_seen()["cleared"] == 1
    assert window.window_uids() == []


def test_clear_seen_by_uid_is_sort_independent():
    """The defining v1.4.1 rule: 出现过即已逛, regardless of ordering."""
    seed([card("a", 30), card("b", 31), card("c", 32), card("d", 33)], 800.0)
    window.ensure_baseline()
    # First sort shows a,b,c; re-sort shows b,c,d. All four appeared.
    window.mark_loaded(["zlib:30", "zlib:31", "zlib:32"])
    window.mark_loaded(["zlib:31", "zlib:32", "zlib:33"])
    assert window.loaded_uids() == {"zlib:30", "zlib:31", "zlib:32", "zlib:33"}
    assert window.clear_seen()["cleared"] == 4
    assert window.window_uids() == []
    assert library.count() == 4


def test_new_batch_is_never_swallowed_by_an_old_clear():
    seed([card("a", 30), card("b", 31)], 800.0)
    window.ensure_baseline()
    window.mark_loaded(["zlib:31", "zlib:30"])
    window.clear_seen()                          # whole first round put aside
    assert window.window_uids() == []
    seed([card("fresh", 32), card("fresh2", 33)], 900.0)
    # A cleared uid set never hides a NEW batch's never-seen uids.
    assert window.window_uids() == ["zlib:33", "zlib:32"]
    assert library.count() == 4


def test_clear_seen_touches_only_the_appeared_books():
    seed([card("baseline", 40)], 1000.0)
    window.ensure_baseline()
    seed([card("b1", 41), card("b2", 42)], 1100.0)
    seed([card("b3", 43)], 1200.0)
    assert window.window_uids() == ["zlib:43", "zlib:42", "zlib:41", "zlib:40"]
    window.mark_loaded(["zlib:41", "zlib:42"])
    assert window.clear_seen()["cleared"] == 2
    assert window.window_uids() == ["zlib:43", "zlib:40"]
    assert library.count() == 4


def test_clear_seen_refuses_when_a_filter_is_active():
    seed([card("a", 50), card("b", 51)], 1200.0)
    window.ensure_baseline()
    assert window.clear_seen(filtered=True) == {"ok": False, "reason": "filtered"}
    assert window.window_uids() == ["zlib:51", "zlib:50"]


def test_segments_report_appeared_cleared_newest_first():
    seed([card("baseline", 60)], 1300.0)
    window.ensure_baseline()
    seed([card("n1", 61), card("n2", 62), card("n3", 63)], 1400.0)
    window.mark_loaded(["zlib:63", "zlib:62"])   # appeared, not cleared yet
    segs = window.window_segments()
    assert len(segs) == 2
    assert segs[0]["ts"] == 1400.0
    assert segs[0]["total"] == 3
    assert segs[0]["appeared"] == 2 and segs[0]["seen"] == 0
    assert segs[0]["remaining"] == 3
    assert segs[1]["ts"] == 1300.0 and segs[1]["total"] == 1
    assert window.clear_seen()["cleared"] == 2
    segs = window.window_segments()
    assert segs[0]["seen"] == 2 and segs[0]["remaining"] == 1
    assert window.window_summary()["total"] == 2


def test_window_order_uses_global_id_within_one_batch():
    seed([card("low", 40), card("high", 42), card("mid", 41)], 1000.0)
    window.ensure_baseline()
    assert window.window_uids() == ["zlib:42", "zlib:41", "zlib:40"]


def test_new_books_query_is_local_only_and_never_truncated(monkeypatch):
    seed([card("a", 50), card("b", 51)], 1100.0)
    window.ensure_baseline()
    # If it called build_digest it would touch the network: make that fatal.
    def boom(*a, **kw):
        raise AssertionError("new-books stream must never call build_digest")
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, cfg: {})
    cfg = {"selected": BASE, "max_books": 1, "page_size": 20,
           "cache_minutes": 30}
    result = service.query_new_books(cfg)
    assert result["view"] == "new"
    # max_books=1 must NOT truncate the window (「不丢新书」).
    assert result["total"] == 2
    assert result["window"]["batches"] == 1
    assert [b["global_id"] for b in result["items"]] == [51, 50]


# --- stage A: orphan cleanup ----------------------------------------------

def test_cleanup_removes_only_orphan_keys_and_never_deletes_books():
    seed([card("a", 60)], 1200.0)
    uid = "zlib:60"
    store.register_ingested([uid, "ghost-ingested"])
    store.mark_clicked(uid)
    store.mark_clicked("ghost-clicked")
    store.set_cache(f"subcat:{uid}", "[]")
    store.set_cache("subcat:ghost-subcat", "[]")
    store.set_cache("subcat_fail:ghost-keep", "1")
    report = window.cleanup_orphans()
    assert report["skipped"] is False
    assert report["ingested_removed"] == 1
    assert report["subcat_removed"] == 1
    assert report["clicked_matched"] == 1
    assert report["clicked_orphans"] == ["ghost-clicked"]
    assert library.count() == 1
    assert store.get_cache(f"subcat:{uid}", 3600) == "[]"
    assert store.get_cache("subcat:ghost-subcat", 3600) is None
    # Clicked orphans are archived, not silently lost.
    assert json.loads(store.get_meta("window_clicked_orphans_v1")) == ["ghost-clicked"]
    # Only valid local state survives.
    assert uid in {r[0] for r in _clicked_rows()}
    assert uid in {r[0] for r in _ingested_rows()}


def _clicked_rows():
    with store.connect() as conn:
        return conn.execute("SELECT book_key FROM clicked").fetchall()


def _ingested_rows():
    with store.connect() as conn:
        return conn.execute("SELECT book_key FROM ingested").fetchall()


# --- stage C: true incremental check --------------------------------------

def _patch_check_network(monkeypatch, pages):
    def fake_fetch(url, cfg, force=False, cache_html=True):
        for pid, (marker, _) in pages.items():
            if f"/category/{pid}?" in url:
                return marker
        return "CATEGORIES"

    def fake_parse(html, base, category, limit=50):
        for pid, (marker, items) in pages.items():
            if html == marker:
                return list(items)
        return []

    monkeypatch.setattr(service, "fetch_page", fake_fetch)
    monkeypatch.setattr(service, "parse_category_tree", lambda html: [
        {"id": 1, "name": "A", "zh": "A", "children": []},
        {"id": 2, "name": "B", "zh": "B", "children": []},
    ])
    monkeypatch.setattr(service, "parse_books", fake_parse)


def test_check_new_appends_only_new_uids_and_keeps_zh_cache(monkeypatch):
    seed([card("a", 70, 1)], 1300.0)
    store.set_cache("digest:zh:v1:global", "{\"books\":[\"kept\"]}")
    _patch_check_network(monkeypatch, {
        1: ("H1", [card("a", 70, 1), card("newA", 71, 1)]),
        2: ("H2", [card("newB", 72, 2)]),
    })
    cfg = {"selected": BASE, "max_books": 100, "parent_page_limit": 50,
           "workers": 1, "cache_minutes": 30}
    result = service.check_new(cfg)
    assert result["ok"] is True
    assert result["new_books"] == 2
    assert result["per_category"] == {1: 1, 2: 1}
    assert library.count() == 3
    # The Chinese pool cache must NOT be invalidated by a check.
    assert store.get_cache("digest:zh:v1:global", 3600) is not None
    # Existing book keeps its original ingest time (facts are immutable).
    assert library.get_books(["zlib:70"])[0]["first_seen_at"] == 1300.0


def test_check_new_degraded_fetch_does_not_rewrite_snapshot(monkeypatch):
    seed([card("a", 80, 1)], 1400.0)
    window.record_check({1: 1}, finished_at=1400.0, new_total=1)
    _patch_check_network(monkeypatch, {1: ("E1", []), 2: ("E2", [])})
    cfg = {"selected": BASE, "max_books": 100, "parent_page_limit": 50,
           "workers": 1, "cache_minutes": 30}
    result = service.check_new(cfg)
    assert result["ok"] is False and result["stale"] is True
    assert result["new_books"] == 0
    # No successful check record was appended.
    assert len(window._load_history()) == 1


# --- stage D: adaptive page depth ----------------------------------------

def test_rates_are_linear_and_ignore_zero_checks():
    window.record_check({1: 10, 2: 2}, finished_at=1000.0, new_total=12)
    window.record_check({}, finished_at=2800.0, new_total=0)
    window.record_check({1: 10, 2: 2}, finished_at=4600.0, new_total=12)
    lam, hours = window.rates()
    assert hours == 1.0
    assert lam == {1: 20.0, 2: 4.0}


def test_cold_start_uses_the_five_page_prior():
    store.set_meta(window.LAST_CHECK_KEY, "1000")
    plan = window.plan_catchup({"selected": BASE}, [1, 2, 3], now=4600.0)
    assert plan["cold_start"] is True
    assert plan["d_ref"] == 5
    assert plan["extra_requests"] == 12          # 3 classes x 4 extra pages
    assert plan["plans"]["1"]["pages"] == 5
    assert plan["plans"]["3"]["pages"] == 5


def test_fast_class_deeper_than_slow_and_inactive_stays_at_home():
    window.record_check({1: 10, 2: 2}, finished_at=1000.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=4600.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=8200.0, new_total=12)
    plan = window.plan_catchup(
        {"selected": BASE}, [1, 2, 3], now=8200.0 + 10 * 3600,
    )
    assert plan["cold_start"] is False
    assert plan["active_categories"] == 2
    assert plan["plans"]["1"]["pages"] > plan["plans"]["2"]["pages"]
    assert plan["plans"]["3"]["pages"] == 1      # zero-rate class: home only
    assert plan["plans"]["3"]["active"] is False


def test_longer_absence_grows_depth_continuously():
    window.record_check({1: 10, 2: 2}, finished_at=1000.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=4600.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=8200.0, new_total=12)
    short = window.plan_catchup({"selected": BASE}, [1, 2], now=8200.0 + 3600)
    long = window.plan_catchup({"selected": BASE}, [1, 2], now=8200.0 + 100 * 3600)
    assert long["d_ref"] > short["d_ref"]
    assert long["extra_requests"] >= short["extra_requests"]


def test_five_is_not_a_per_class_cap_when_rates_are_known():
    window.record_check({1: 10, 2: 2}, finished_at=1000.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=4600.0, new_total=12)
    window.record_check({1: 10, 2: 2}, finished_at=8200.0, new_total=12)
    plan = window.plan_catchup({"selected": BASE}, [1, 2], now=8200.0 + 3600)
    assert plan["d_ref"] != 5                    # derived, not hardcoded
