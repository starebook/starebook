"""v1.1: full top-level coverage, dynamic quota and subcategory backfill."""

import pytest

from zlib_compass import service, store, subcat


def book(key, gid, parent, fmt="PDF", lang="中文"):
    return {
        "book_key": key, "book_uid": key, "title": key, "authors": [], "format": fmt,
        "language": lang, "year": 2024, "size": "1 MB",
        "category": f"P{parent}", "category_zh": "", "category_id": parent,
        "cover": "", "global_id": gid, "added_rank": 1,
        "path": f"/book/{key}/x.html", "url": f"https://a.test/book/{key}/x.html",
    }


# --- breadcrumb parsing ---------------------------------------------------

def test_parse_subcategory_reads_only_the_breadcrumb():
    html = """<div class="page-title__breadcrumbs-list">
      <a href="/">Main</a>
      <a href="/category/571/Science-General-Scientific-popular">Science (General)</a>
      <a href="/category/571/Science-General-Scientific-popular">duplicate</a>
    </div>
    <a href="/category/999/Some-Nav-Link">nav</a>"""
    assert subcat.parse_subcategory(html) == [571]


def test_parse_subcategory_falls_back_to_whole_page():
    html = '<a href="/category/775/Computers-Other">Computers - Other</a>'
    assert subcat.parse_subcategory(html) == [775]


def test_parse_subcategory_no_link():
    assert subcat.parse_subcategory("<div>no category here</div>") == []


# --- dynamic quota and coverage ------------------------------------------

def test_quota_scales_with_limit_and_group_count():
    # floor keeps quota * groups <= max_books; the rest is filled round-robin.
    assert service.quota_for(500, 39) == 12
    assert service.quota_for(100, 39) == 2
    assert service.quota_for(500, 1) == 500
    assert service.quota_for(0, 39) == 1


def test_select_books_covers_all_39_parents():
    pools = {
        pid: [book(f"{pid}-{j}", 100000 - j * 100 - pid, pid) for j in range(20)]
        for pid in range(39)
    }
    chosen = service.select_books(pools, list(range(39)), 500)
    assert len(chosen) == 500
    assert len({b["category_id"] for b in chosen}) == 39


def test_select_books_appends_leftovers_only():
    # Two parents share their first five books; the quota pass dedupes them,
    # so the fill step must append from the leftovers without dropping a parent.
    pools = {
        1: [book(f"same-{j}", 900 - j, 1) for j in range(5)]
           + [book(f"p1-{j}", 500 - j, 1) for j in range(5)],
        2: [book(f"same-{j}", 900 - j, 2) for j in range(5)]
           + [book(f"p2-{j}", 400 - j, 2) for j in range(5)],
    }
    chosen = service.select_books(pools, [1, 2], 10)
    keys = [b["book_key"] for b in chosen]
    assert len(keys) == 10 == len(set(keys))
    assert {b["category_id"] for b in chosen} == {1, 2}
    assert keys[:5] == [f"same-{j}" for j in range(5)]


def test_select_books_short_pool_never_exceeds_available():
    pools = {1: [book("a", 30, 1), book("b", 20, 1)], 2: [book("c", 10, 2)]}
    chosen = service.select_books(pools, [1, 2], 500)
    assert {b["book_key"] for b in chosen} == {"a", "b", "c"}


# --- cache of derived ids -------------------------------------------------

def test_get_map_reads_cached_ids(monkeypatch):
    monkeypatch.setattr(
        subcat.store, "get_cache_map",
        lambda keys, ttl: {"subcat:a": "[571]", "subcat:bad": "not-json"},
    )
    result = subcat.get_map([{"book_key": "a"}, {"book_key": "b"},
                             {"book_key": "bad"}], {})
    assert result == {"a": [571]}


def test_get_map_empty_book_list():
    assert subcat.get_map([], {}) == {}


# --- filtering by real subcategory ----------------------------------------

@pytest.fixture
def subcat_digest(monkeypatch):
    tree = [{
        "id": 33, "name": "Science (General)", "children": [
            {"id": 571, "name": "Scientific-popular", "zh": "科普读物"},
            {"id": 572, "name": "Astronomy", "zh": "天文学"},
        ],
    }]
    digest = {
        "base": "https://a.test", "categories": [], "category_tree": tree,
        "books": [book("a", 300, 33), book("b", 200, 33), book("c", 100, 33)],
        "errors": [], "parent_total": 1, "parent_covered": 1,
    }
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: digest)
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    monkeypatch.setattr(
        service.subcat, "get_map",
        lambda books, cfg: {"a": [571], "b": [572]},
    )
    return digest


def test_filter_by_subcategory_id(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    assert [b["book_key"] for b in service.query_books(cfg, category="571")["items"]] == ["a"]
    assert [b["book_key"] for b in service.query_books(cfg, category="572")["items"]] == ["b"]


def test_parent_selection_still_matches_unfilled_books(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    result = service.query_books(cfg, category="33")
    assert {b["book_key"] for b in result["items"]} == {"a", "b", "c"}


def test_display_category_prefers_subcategory(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    result = service.query_books(cfg)
    items = {b["book_key"]: b for b in result["items"]}
    assert items["a"]["display_category"] == "Scientific-popular"
    assert items["a"]["display_category_zh"]
    # Not backfilled yet: falls back to the parent label, never blank.
    assert items["c"]["display_category"] == "P33"
    assert items["c"]["display_category_zh"]
    assert result["subcat_covered"] == 2
    assert result["subcat_total"] == 2
    assert result["subcat_filled"] == 2


# --- "未分类" virtual bucket: sum(children) == parent -----------------------

def test_every_parent_gets_an_unclassified_bucket(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    result = service.query_books(cfg)
    tree = result["category_tree"]
    assert len(tree) == 1
    children = tree[0]["children"]
    assert [c["id"] for c in children] == [571, 572, service.unclassified_id(33)]
    assert children[-1]["virtual"] is True
    assert children[-1]["name"] == "未分类"
    # The bucket is display-only: it must not inflate real category stats.
    assert result["subcat_total"] == 2
    assert result["subcat_covered"] == 2


def test_child_counts_sum_exactly_to_parent(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    counts = service.query_books(cfg)["category_counts"]
    parent = counts["33"]
    children = sum(
        counts.get(str(k), 0)
        for k in (571, 572, service.unclassified_id(33))
    )
    assert parent == 3
    assert children == parent
    assert counts[service.unclassified_id(33)] == 1


def test_filter_by_unclassified_bucket(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    bucket = service.unclassified_id(33)
    only = service.query_books(cfg, category=bucket)
    assert [b["book_key"] for b in only["items"]] == ["c"]
    # Combining a virtual bucket with a real child is a normal multi-select.
    mixed = service.query_books(cfg, category=f"571,{bucket}")
    assert [b["book_key"] for b in mixed["items"]] == ["a", "c"]
    # A parent still includes its unfilled books (regression guard).
    parent = service.query_books(cfg, category="33")
    assert {b["book_key"] for b in parent["items"]} == {"a", "b", "c"}


def test_virtual_id_never_leaks_into_numeric_filters(subcat_digest):
    cfg = {"max_books": 500, "page_size": 20}
    result = service.query_books(cfg, category=service.unclassified_id(33))
    assert result["total"] == 1
    assert all(not b["subcategory_ids"] for b in result["items"])


def test_multi_level_breadcrumb_counts_once():
    # If a future mirror exposes a breadcrumb with several real child ids,
    # the book still contributes to exactly one child count.
    books = [{"category_id": 33, "subcategory_ids": [571, 572]}]
    counts = service._category_counts(books, {33: {571, 572}})
    assert counts["33"] == 1
    assert counts["572"] == 1
    assert counts.get("571", 0) == 0
    assert sum(
        counts.get(k, 0)
        for k in ("571", "572", service.unclassified_id(33))
    ) == 1
