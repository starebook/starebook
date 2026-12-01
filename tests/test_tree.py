from zlib_compass.parser import parse_category_tree
from zlib_compass import service, store
from zlib_compass.config import load_config


def test_parse_category_tree():
    html = """<div class="subcategories-container">
      <h3 class="category-name" data-id="1"><a href="/category/1">Arts</a></h3>
      <ul><li class="subcategory-name"><a href="/category/40/Architecture">Architecture&nbsp;<span class="books-count">(23333)</span></a></li>
          <li class="subcategory-name"><a href="/category/49/Business-of-Art">Business of Art&nbsp;<span class="books-count">(730)</span></a></li></ul>
    </div>"""
    tree = parse_category_tree(html)
    assert tree == [{"id": 1, "name": "Arts", "zh": "艺术", "children": [
        {"id": 40, "name": "Architecture", "zh": "建筑"},
        {"id": 49, "name": "Business of Art", "zh": "艺术商业"},
    ]}]


def test_parent_category_selects_children(monkeypatch, tmp_path, ):
    monkeypatch.setenv("ZLIB_COMPASS_HOME", str(tmp_path))
    import importlib
    import zlib_compass.config as config
    importlib.reload(config)
    digest = {
        "base": "https://a.test", "categories": [],
        "category_tree": [{"id": 1, "name": "Arts", "children": [{"id": 40, "name": "Architecture"}]}],
        # v1.1 aggregates parent pages, so a book carries the parent id and
        # the backfilled breadcrumb id for its precise subcategory.
        "books": [{"book_key": "x", "book_uid": "x", "title": "X", "authors": [], "format": "PDF",
                   "language": "英语", "year": 2020, "size": "1 MB", "category": "Arts",
                   "category_id": 1, "global_id": 1, "path": "/book/x/a.html",
                   "url": "https://a.test/book/x/a.html"}],
        "errors": [],
    }
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: digest)
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    monkeypatch.setattr(service.subcat, "get_map", lambda books, cfg: {"x": [40]})
    cfg = {"max_books": 100, "page_size": 20}
    # Selecting the parent still selects the whole group.
    assert [b["book_key"] for b in service.query_books(cfg, category="1")["items"]] == ["x"]
    # Selecting the child now really filters on the backfilled breadcrumb id.
    assert [b["book_key"] for b in service.query_books(cfg, category="40")["items"]] == ["x"]
