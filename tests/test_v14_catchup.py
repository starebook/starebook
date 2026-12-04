"""v1.4 L2 catch-up: natural stop conditions and rate-adaptive depth.

Every test runs `_run` synchronously against the isolated temp DB; network is
always monkeypatched, so no real request is ever made.
"""

import re
import threading

from zlib_compass import catchup, library, window
from zlib_compass.fetcher import RateLimited

BASE = "https://a.test"


def card(key, gid, cid=1):
    return {
        "book_key": key, "title": key, "authors": [], "publisher": "Pub",
        "format": "PDF", "language": "中文", "year": 2026, "size": "1 MB",
        "category": f"C{cid}", "category_id": cid, "global_id": gid,
        "cover": "", "path": f"/book/{key}/slug.html",
        "url": f"{BASE}/book/{key}/slug.html",
    }


def cfg():
    return {"selected": BASE, "catchup_class_pause": 0,
            "catchup_page_capacity": 50}


def patch_network(monkeypatch, pages, rate_limited=False):
    """pages: {(category_id, page): [book cards]}."""
    calls = []

    def fake_fetch(url, c, force=False, cache_html=True):
        calls.append(url)
        if rate_limited:
            raise RateLimited("站点限流：本 IP 请求过多")
        return url

    def fake_parse(html, base, category, limit):
        cid = int(re.search(r"/category/(\d+)", html).group(1))
        page = int(re.search(r"page=(\d+)", html).group(1))
        return list(pages.get((cid, page), []))

    monkeypatch.setattr(catchup, "fetch_page", fake_fetch)
    monkeypatch.setattr(catchup, "parse_books", fake_parse)
    return calls


def plan(plans, capacity=50):
    return {
        "page_capacity": capacity,
        "extra_requests": sum(p["pages"] - 1 for p in plans.values()),
        "plans": plans,
    }


def test_stops_at_known_uid_and_keeps_the_new_book(monkeypatch):
    library.upsert([card("known", 100)], BASE, 1000.0)
    pages = {
        (1, 2): [card("fresh", 101), card("known", 100)],
        (1, 3): [card("never", 102)],
    }
    patch_network(monkeypatch, pages)
    catchup._run(cfg(), plan({"1": {"pages": 4, "rate": 1.0, "active": True}}),
                 threading.Event())
    assert "zlib:101" in library.all_uids()
    assert "zlib:102" not in library.all_uids()      # stopped at the water line
    s = catchup.status()
    assert s["per_class"]["1"]["stop_reason"] == "known_uid"
    assert s["per_class"]["1"]["pages"] == 1
    assert s["new_books"] == 1


def test_empty_page_is_a_normal_stop_not_an_error(monkeypatch):
    pages = {(1, 2): [], (1, 3): [card("never", 110)]}
    patch_network(monkeypatch, pages)
    catchup._run(cfg(), plan({"1": {"pages": 4, "rate": 1.0, "active": True}}),
                 threading.Event())
    s = catchup.status()
    assert s["per_class"]["1"]["stop_reason"] == "empty_page"
    assert s["requests"] == 1
    assert s["errors"] == []


def test_rate_limit_stops_the_whole_job(monkeypatch):
    patch_network(monkeypatch, {}, rate_limited=True)
    catchup._run(cfg(), plan({
        "1": {"pages": 4, "rate": 1.0, "active": True},
        "2": {"pages": 4, "rate": 1.0, "active": True},
    }), threading.Event())
    s = catchup.status()
    assert s["state"] == "rate_limited"
    assert s["rate_limited"] is True
    assert s["requests"] == 0
    assert s["classes"] == 0


def test_cancel_stops_immediately(monkeypatch):
    patch_network(monkeypatch, {(1, 2): [card("a", 120)]})
    event = threading.Event()
    event.set()
    catchup._run(cfg(), plan({"1": {"pages": 4, "rate": 1.0, "active": True}}),
                 event)
    assert catchup.status()["state"] == "cancelled"


def test_fast_class_gets_more_pages_than_inactive_class(monkeypatch):
    calls = patch_network(monkeypatch, {
        (1, 2): [card("a", 130)],
        (1, 3): [card("b", 131)],
        (2, 2): [card("should-not-run", 132)],
    })
    catchup._run(cfg(), plan({
        "1": {"pages": 3, "rate": 10.0, "active": True},
        "2": {"pages": 1, "rate": 0.0, "active": False},
    }), threading.Event())
    assert catchup.status()["per_class"]["1"]["pages"] == 2
    assert all("/category/2?" not in u for u in calls)
    assert "zlib:132" not in library.all_uids()


def test_zero_budget_plan_is_refused_without_a_thread(monkeypatch):
    result = catchup.start(cfg(), plan({"1": {"pages": 1, "rate": 0.0,
                                              "active": False}}))
    assert result["ok"] is False
    assert result["reason"] == "no_budget"


def test_successful_catchup_records_a_frequency_sample(monkeypatch):
    patch_network(monkeypatch, {(1, 2): [card("a", 140), card("b", 141)]})
    before = len(window._load_history())
    catchup._run(cfg(), plan({"1": {"pages": 2, "rate": 1.0, "active": True}}),
                 threading.Event())
    assert len(window._load_history()) == before + 1
    assert catchup.status()["new_books"] == 2


def test_whole_catchup_round_shares_one_batch_timestamp(monkeypatch):
    # One round of catch-up must produce ONE segment in the new-books stream,
    # not a dozen fragments from stamping each page with its own time.time().
    patch_network(monkeypatch, {
        (1, 2): [card("a", 150)],
        (1, 3): [card("b", 151)],
        (1, 4): [card("c", 152)],
    })
    catchup._run(cfg(), plan({"1": {"pages": 4, "rate": 1.0, "active": True}}),
                 threading.Event())
    books = library.get_books(["zlib:150", "zlib:151", "zlib:152"])
    assert len(books) == 3
    assert len({b["first_seen_at"] for b in books}) == 1
