from zlib_compass import service, store


def fake_digest():
    def make(key, title, year, rank, fmt="PDF", lang="英语", cat="A", cid=1):
        return {
            "book_key": key,
            "title": title,
            "authors": [],
            "format": fmt,
            "language": lang,
            "year": year,
            "category": cat,
            "category_id": cid,
            "added_rank": rank,
            "path": f"/book/{key}/x.html",
            "url": f"https://a.test/book/{key}/x.html",
        }

    return {
        "base": "https://a.test",
        "categories": [{"id": 1, "name": "A"}],
        "books": [
            make("a", "Alpha", 2020, 1),
            make("b", "Beta", 2026, 2, fmt="EPUB", lang="西班牙语", cat="B", cid=2),
            make("c", "Gamma", None, 3),
        ],
        "errors": [],
    }


def test_sort_published_and_added(monkeypatch):
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: fake_digest())
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    cfg = {"max_books": 100, "page_size": 2}

    added = service.query_books(cfg, sort="added", page=1)
    assert [b["book_key"] for b in added["items"]] == ["a", "b"]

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
