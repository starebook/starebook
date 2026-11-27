from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import store
from .config import load_config, normalize_url
from .fetcher import fetch_page
from .parser import parse_books, parse_categories


def build_digest(cfg: dict, force: bool = False) -> dict:
    """Aggregate the first page of every category, sorted by the site's own order=date."""
    base = normalize_url(cfg["selected"])
    limit = int(cfg.get("per_category_limit", 30))
    max_books = int(cfg.get("max_books", 100))

    digest_cache_key = f"digest:{base}"
    if not force:
        cached = store.get_cache(digest_cache_key, 60)
        if cached:
            return json.loads(cached)

    errors: list[str] = []
    try:
        categories_html = fetch_page(base + "/categories", cfg, force)
    except Exception as exc:
        return {"base": base, "categories": [], "books": [], "errors": [f"分类页获取失败: {type(exc).__name__}"]}

    all_categories = parse_categories(categories_html)
    max_categories = int(cfg.get("max_categories", 40))
    # Only scan a bounded number of categories: enough to fill 100 books and
    # avoids hammering the mirror with 800+ requests per refresh.
    categories = all_categories[:max_categories] if max_categories > 0 else all_categories
    books: list[dict] = []
    seen: set[str] = set()

    def fetch_category(category: dict) -> list[dict]:
        url = f"{base}{category['path']}?order=date"
        html = fetch_page(url, cfg, force)
        return parse_books(html, base, category, limit)

    workers = max(1, min(6, int(cfg.get("workers", 4))))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_category, cat): cat for cat in categories}
        for future in as_completed(futures):
            cat = futures[future]
            try:
                items = future.result()
            except Exception as exc:
                errors.append(f"{cat['name']}: {type(exc).__name__}")
                continue
            for item in items:
                if item["book_key"] not in seen:
                    seen.add(item["book_key"])
                    books.append(item)

    # A successful digest IS proof the current address works. Reflect it in the
    # probe cache so the status badge and the book list never disagree.
    if not force or books:
        store.save_probes([{
            "url": base, "ok": True, "status": 200,
            "latency_ms": None, "note": "正常",
        }])

    result = {"base": base, "categories": categories, "books": books, "errors": errors}
    store.set_cache(digest_cache_key, json.dumps(result, ensure_ascii=False))
    return result


def query_books(
    cfg: dict | None = None,
    sort: str = "added",
    fmt: str = "",
    language: str = "",
    category: str = "",
    keyword: str = "",
    hide_clicked: bool = False,
    page: int = 1,
    force: bool = False,
) -> dict:
    cfg = cfg or load_config()
    digest = build_digest(cfg, force)
    books = list(digest["books"])
    clicked = store.clicked_keys()

    if fmt:
        books = [b for b in books if b["format"] == fmt]
    if language:
        wanted = {x.strip() for x in language.split(",") if x.strip()}
        books = [b for b in books if b["language"] in wanted]
    if category:
        books = [
            b for b in books
            if b["category"] == category or str(b["category_id"]) == category
        ]
    if keyword:
        needle = keyword.strip().lower()
        books = [
            b for b in books
            if needle in b["title"].lower()
            or needle in " ".join(b["authors"]).lower()
        ]
    if hide_clicked:
        books = [b for b in books if b["book_key"] not in clicked]

    # Sorting rules (answer to "what is the cross-category order"):
    # - added: site-wide global book id (monotonic, larger = more recently added).
    #   This is the only key that gives a true global "newest added" across
    #   categories; category-local added_rank cannot be compared across feeds.
    # - published: the year shown on the source card, then newest id first.
    if sort == "published":
        books.sort(key=lambda b: (b.get("year") or 0, b.get("global_id", 0)), reverse=True)
    else:
        books.sort(key=lambda b: b.get("global_id", 0), reverse=True)

    books = books[: int(cfg.get("max_books", 100))]
    for book in books:
        book["clicked"] = book["book_key"] in clicked

    page_size = max(1, int(cfg.get("page_size", 20)))
    pages = max(1, (len(books) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    start = (page - 1) * page_size

    return {
        "base": digest["base"],
        "sort": sort,
        "total": len(books),
        "page": page,
        "pages": pages,
        "items": books[start : start + page_size],
        "categories": digest["categories"],
        "formats": sorted({b["format"] for b in digest["books"] if b["format"]}),
        "languages": sorted({b["language"] for b in digest["books"] if b["language"]}),
        "errors": digest["errors"],
    }
