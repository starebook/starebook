import pytest

from zlib_compass import service, store


@pytest.fixture(autouse=True)
def no_subcat_lookup(monkeypatch):
    """Unit tests must never touch the user's real cache database."""
    monkeypatch.setattr(service.subcat, "get_map", lambda books, cfg: {})


def fake_digest():
    def make(key, title, year, rank, gid=0, fmt="PDF", lang="英语", cat="A", cid=1):
        return {
            "book_key": key,
            "book_uid": key,
            "title": title,
            "authors": [],
            "format": fmt,
            "language": lang,
            "year": year,
            "category": cat,
            "category_id": cid,
            "global_id": gid,
            "size": "1.2 MB",
            "added_rank": rank,
            "path": f"/book/{key}/x.html",
            "url": f"https://a.test/book/{key}/x.html",
        }

    return {
        "base": "https://a.test",
        "categories": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}],
        "category_tree": [
            {"id": 1, "name": "A", "children": []},
            {"id": 2, "name": "B", "children": []},
        ],
        "books": [
            make("a", "Alpha", 2020, 1, gid=100),
            make("b", "Beta", 2026, 2, gid=300, fmt="EPUB", lang="西班牙语", cat="B", cid=2),
            make("c", "Gamma", None, 3, gid=200),
        ],
        "errors": [],
    }


def test_sort_published_and_added(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 2}

    # Global id: b(300) > c(200) > a(100), a true cross-category "newest".
    added = service.query_books(cfg, sort="added", page=1)
    assert [b["book_key"] for b in added["items"]] == ["b", "c"]

    published = service.query_books(cfg, sort="published", page=1)
    assert [b["book_key"] for b in published["items"]] == ["b", "a"]


def test_filters_and_pagination(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: {"a"})
    cfg = {"max_books": 100, "page_size": 1}

    result = service.query_books(cfg, fmt="PDF", keyword="Alpha", page=1)
    assert result["total"] == 1
    assert result["items"][0]["clicked"] is True

    hidden = service.query_books(cfg, hide_clicked=True, sort="added", page=2)
    assert [b["book_key"] for b in hidden["items"]] == ["c"]


def test_language_multi_select(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 20}
    result = service.query_books(cfg, language="英语,西班牙语", sort="added")
    assert {b["book_key"] for b in result["items"]} == {"a", "b", "c"}
    only_es = service.query_books(cfg, language="西班牙语", sort="added")
    assert [b["book_key"] for b in only_es["items"]] == ["b"]


def test_size_field_present(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 20}
    result = service.query_books(cfg)
    assert result["items"][0]["size"] == "1.2 MB"


def test_format_and_category_multi_select(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 20}
    # fake_digest has PDF(a,c) and EPUB(b); categories A(1) and B(2)
    r = service.query_books(cfg, fmt="PDF,EPUB", category="1,2")
    assert {b["book_key"] for b in r["items"]} == {"a", "b", "c"}
    r2 = service.query_books(cfg, fmt="EPUB")
    assert [b["book_key"] for b in r2["items"]] == ["b"]
    r3 = service.query_books(cfg, category="2")
    assert [b["book_key"] for b in r3["items"]] == ["b"]


def test_stats_fields(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: {"a"})
    cfg = {"max_books": 100, "page_size": 20}
    r = service.query_books(cfg)
    assert r["clicked_total"] == 1
    assert r["total"] == 3
    # Unfilled books now land in each parent's virtual "未分类" bucket, so the
    # sum of a group's children always equals its parent count.
    assert r["category_counts"] == {
        "1": 2, "2": 1,
        service.unclassified_id(1): 2,
        service.unclassified_id(2): 1,
    }
    for group in r["category_tree"]:
        assert sum(
            r["category_counts"].get(str(c["id"]), 0)
            for c in group["children"]
        ) == r["category_counts"][str(group["id"])]


def test_language_picker_priority():
    values = ["德语", "英语", "乌克兰语", "中文", "法语", "日语", "繁体字", "汉语"]
    assert service.sorted_languages(values) == [
        "中文", "繁体字", "英语", "日语", "汉语", "法语",
        "乌克兰语", "德语",
    ]
