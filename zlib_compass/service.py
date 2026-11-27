from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import addresses, i18n, store
from .config import load_config, normalize_url
from .fetcher import fetch_page
from .parser import large_cover, parse_books, parse_categories, parse_category_tree

# Frequently used languages first in the picker; everything else stays in the
# original alphabetical order.
LANGUAGE_PRIORITY = ["中文", "繁体字", "英语", "日语", "汉语", "法语"]


def sorted_languages(values) -> list[str]:
    languages = sorted(set(values))
    return sorted(
        languages,
        key=lambda name: (
            LANGUAGE_PRIORITY.index(name) if name in LANGUAGE_PRIORITY else len(LANGUAGE_PRIORITY),
            "" if name in LANGUAGE_PRIORITY else name,
        ),
    )


def build_digest(cfg: dict, force: bool = False) -> dict:
    """Aggregate the first page of every category, sorted by the site's own order=date."""
    base = normalize_url(cfg["selected"])
    limit = int(cfg.get("per_category_limit", 30))
    max_books = int(cfg.get("max_books", 100))

    digest_cache_key = f"digest:{base}"
    if not force:
        ttl = int(cfg.get("cache_minutes", 30)) * 60
        cached = store.get_cache(digest_cache_key, ttl)
        if cached:
            result = json.loads(cached)
            # Never reuse an empty digest: that is what makes a healthy mirror
            # look like it "cannot fetch data" after an earlier transient error.
            if result.get("books"):
                return result

    errors: list[str] = []
    try:
        categories_html = fetch_page(base + "/categories", cfg, force)
    except Exception as exc:
        detail = addresses.describe_exception(exc)
        return {
            "base": base, "categories": [], "books": [],
            "errors": [f"分类页获取失败（地址连通，但抓取失败）：{detail}"],
        }

    all_categories = parse_categories(categories_html)
    category_tree = parse_category_tree(categories_html)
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
                errors.append(f"{cat['name']}：{addresses.describe_exception(exc)}")
                continue
            for item in items:
                if item["book_key"] not in seen:
                    seen.add(item["book_key"])
                    books.append(item)

    # A successful digest IS proof the current address works. Keep the latency
    # measured by the connectivity check instead of wiping it with None.
    if books:
        previous = next(
            (p for p in store.list_probes() if p["url"] == base), {}
        )
        try:
            store.save_probes([{
                "url": base, "ok": True, "status": 200,
                "latency_ms": previous.get("latency_ms"), "note": "正常",
            }])
        except Exception:
            pass  # status bookkeeping must never break the book list

    result = {
        "base": base, "categories": categories, "category_tree": category_tree,
        "books": books, "errors": errors,
    }
    if books:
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

    # Cached digests may predate the translation work. Normalize every time so
    # old cache entries immediately show Chinese labels without a refetch.
    all_books = digest["books"]
    for book in all_books:
        book["language"] = i18n.translate_language(book.get("language", ""))
        book["category_zh"] = i18n.translate(book.get("category", "")) or book.get("category_zh", "")
        book["cover_large"] = large_cover(book.get("cover", ""))
    category_tree = []
    for node in digest.get("category_tree", []):
        item = dict(node)
        item["zh"] = i18n.translate(node.get("name", "")) or node.get("zh", "")
        item["children"] = [
            {**child, "zh": i18n.translate(child.get("name", "")) or child.get("zh", "")}
            for child in node.get("children", [])
        ]
        category_tree.append(item)

    books = list(all_books)
    clicked = store.clicked_keys()

    if fmt:
        wanted_fmt = {x.strip().upper() for x in fmt.split(",") if x.strip()}
        books = [b for b in books if b["format"].upper() in wanted_fmt]
    if language:
        wanted = {x.strip() for x in language.split(",") if x.strip()}
        books = [b for b in books if b["language"] in wanted]
    if category:
        wanted_ids = {int(x) for x in category.split(",") if x.strip().isdigit()}
        # Selecting a parent category also selects all of its children.
        for node in category_tree:
            if node["id"] in wanted_ids:
                wanted_ids.update(c["id"] for c in node.get("children", []))
        books = [b for b in books if b["category_id"] in wanted_ids]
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
        "category_tree": category_tree,
        "clicked_total": sum(1 for b in books if b["clicked"]),
        "category_counts": {
            str(cid): sum(1 for b in books if b["category_id"] == cid)
            for cid in {b["category_id"] for b in books}
        },
        "formats": sorted({b["format"] for b in all_books if b["format"]}),
        "languages": sorted_languages(b["language"] for b in all_books if b["language"]),
        "errors": digest["errors"],
    }
