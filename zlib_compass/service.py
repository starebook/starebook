from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import addresses, i18n, ingested, store, subcat, zh_channel
from .config import load_config, normalize_url
from .fetcher import fetch_page
from .parser import large_cover, parse_books, parse_category_tree

# Frequently used languages first in the picker; everything else stays in the
# original alphabetical order.
LANGUAGE_PRIORITY = ["中文", "繁体字", "英语", "日语", "汉语", "法语"]

# Virtual subcategory id. A book whose breadcrumb has not been backfilled yet
# is filed under "<prefix><parent id>", so every top-level group satisfies
# sum(visible children) == parent count. It is a string on purpose: it can
# never collide with a real numeric category id from the source site.
UNCLASSIFIED_PREFIX = "unclassified:"


def unclassified_id(parent_id) -> str:
    return f"{UNCLASSIFIED_PREFIX}{parent_id}"


def sorted_languages(values) -> list[str]:
    languages = sorted(set(values))
    return sorted(
        languages,
        key=lambda name: (
            LANGUAGE_PRIORITY.index(name) if name in LANGUAGE_PRIORITY else len(LANGUAGE_PRIORITY),
            "" if name in LANGUAGE_PRIORITY else name,
        ),
    )


def quota_for(max_books: int, parent_count: int) -> int:
    """Even quota per top-level category, derived from the display limit.

    Uses floor so ``quota * parent_count`` can never exceed max_books. With
    ceil, 39 groups x 13 would produce 507 candidates and truncating back to
    500 would push the least-recent group out of the digest — exactly the
    coverage bias v1.1 is meant to remove. The shortfall is filled below.
    """
    return max(1, math.floor(max_books / max(1, parent_count)))


def select_books(
    pools: dict[int, list[dict]], parent_ids: list[int], max_books: int
) -> list[dict]:
    """Pick the digest from per-parent pools without starving any group.

    Step 1: take the newest ``quota`` books from every parent. Step 2: fill the
    remaining slots round-robin across parents, taking each group's next newest
    leftover per round. Round-robin (instead of one global id sort) matters
    because books appear in several category pages: a pure global sort can hand
    every extra slot to one group whose duplicates were skipped elsewhere.
    Step 2 only *appends*, so no parent can be pushed out of the result.
    """
    quota = quota_for(max_books, len(parent_ids))
    chosen: list[dict] = []
    seen: set[str] = set()
    for parent_id in parent_ids:
        for book in pools.get(parent_id, [])[:quota]:
            if book["book_key"] in seen:
                continue
            seen.add(book["book_key"])
            chosen.append(book)

    cursors = {pid: quota for pid in parent_ids}
    while len(chosen) < max_books:
        round_items: list[dict] = []
        for pid in parent_ids:
            pool = pools.get(pid, [])
            index = cursors[pid]
            if index >= len(pool):
                continue
            book = pool[index]
            cursors[pid] += 1
            round_items.append(book)
        if not round_items:
            break
        # Within a round, newer books still come first.
        round_items.sort(key=lambda b: b.get("global_id", 0), reverse=True)
        for book in round_items:
            if len(chosen) >= max_books:
                break
            if book["book_key"] in seen:
                continue
            seen.add(book["book_key"])
            chosen.append(book)
    return chosen


def build_digest(cfg: dict, force: bool = False) -> dict:
    """Aggregate the newest books from every top-level category.

    A parent category page already contains the books of all its children, so
    39 requests cover all 39 top-level groups (the old page-order slice of 60
    flat categories only ever reached 3 groups).
    """
    base = normalize_url(cfg["selected"])
    max_books = int(cfg.get("max_books", 500))

    # v3: the cache key now includes the display cap. Raising max_books (500 ->
    # 1900 reachable books) must not keep serving the old 500-book aggregate
    # for another 30 minutes, and a per-cap key also means switching the cap
    # back and forth never returns a stale slice.
    digest_cache_key = f"digest:v3:{base}:{max_books}"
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
            "base": base, "categories": [], "books": [], "errors":
            [f"分类页获取失败（地址连通，但抓取失败）：{detail}"],
            "category_tree": [], "parent_total": 0, "parent_covered": 0,
        }

    category_tree = parse_category_tree(categories_html)
    parent_ids = [group["id"] for group in category_tree]
    quota = quota_for(max_books, len(parent_ids))
    # Fetch more than the quota so leftovers are available for the fill step.
    page_limit = max(quota, int(cfg.get("parent_page_limit", 50)))

    pools: dict[int, list[dict]] = {}

    def fetch_parent(group: dict) -> tuple[int, list[dict]]:
        category = {
            "id": group["id"], "name": group["name"],
            "path": f"/category/{group['id']}",
        }
        url = f"{base}/category/{group['id']}?order=date"
        html = fetch_page(url, cfg, force)
        return group["id"], parse_books(html, base, category, page_limit)

    workers = max(1, min(6, int(cfg.get("workers", 6))))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_parent, group): group for group in category_tree}
        for future in as_completed(futures):
            group = futures[future]
            try:
                parent_id, items = future.result()
                pools[parent_id] = items
            except Exception as exc:
                errors.append(f"{group['name']}：{addresses.describe_exception(exc)}")

    books = select_books(pools, parent_ids, max_books)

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

    categories = [
        {"id": group["id"], "name": group["name"],
         "path": f"/category/{group['id']}"}
        for group in category_tree
    ]
    result = {
        "base": base, "categories": categories, "category_tree": category_tree,
        "books": books, "errors": errors,
        "parent_total": len(category_tree),
        "parent_covered": len({b["category_id"] for b in books}),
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
    digest: dict | None = None,
) -> dict:
    cfg = cfg or load_config()
    # ``digest`` lets the 中文 channel reuse this exact filtering/sorting/paging
    # pipeline with a different book pool. Nothing else changes.
    digest = digest or build_digest(cfg, force)

    # Cached digests may predate the translation work. Normalize every time so
    # old cache entries immediately show Chinese labels without a refetch.
    all_books = digest["books"]
    category_tree = []
    child_meta: dict[int, dict] = {}
    parent_ids: set[int] = set()
    parent_children: dict[int, set[int]] = {}
    for node in digest.get("category_tree", []):
        item = dict(node)
        item["zh"] = i18n.translate(node.get("name", "")) or node.get("zh", "")
        item["children"] = [
            {**child, "zh": i18n.translate(child.get("name", "")) or child.get("zh", "")}
            for child in node.get("children", [])
        ]
        parent_ids.add(node["id"])
        parent_children[node["id"]] = {c["id"] for c in item["children"]}
        for child in item["children"]:
            child_meta[child["id"]] = {
                "name": child["name"],
                "zh": child.get("zh", "") or child["name"],
                "parent_id": node["id"],
            }
        # A virtual bucket for books whose breadcrumb is not backfilled yet.
        # Appended LAST and deliberately kept out of child_meta / parent_children:
        # it is a display-only node, not a real category id. This keeps
        # subcat_total, subcat_covered and subcategory filtering unchanged.
        item["children"].append({
            "id": unclassified_id(node["id"]),
            "name": "未分类",
            "zh": "",
            "virtual": True,
        })
        category_tree.append(item)

    # Subcategory ids are static book attributes cached across refreshes.
    # Books not backfilled yet keep the parent-category label as a fallback.
    subcat_map = subcat.get_map(all_books, cfg)
    for book in all_books:
        book["language"] = i18n.translate_language(book.get("language", ""))
        book["category_zh"] = i18n.translate(book.get("category", "")) or book.get("category_zh", "")
        book["cover_large"] = large_cover(book.get("cover", ""))
        ids = [i for i in subcat_map.get(book["book_key"], []) if i in child_meta]
        book["subcategory_ids"] = ids
        if ids:
            meta = child_meta[ids[-1]]  # most specific breadcrumb id
            book["display_category"] = meta["name"]
            book["display_category_zh"] = meta["zh"]
        else:
            book["display_category"] = book["category"]
            book["display_category_zh"] = book["category_zh"] or book["category"]

    # Register on the FULL digest pool (before filtering/paging), so a book's
    # first-seen time never depends on which filter or page the user happens
    # to be viewing. Switching addresses only clears digest caches; `ingested`
    # lives in its own table and is keyed by the domain-independent book hash.
    ingested.annotate(all_books, cfg)

    books = list(all_books)
    clicked = store.clicked_keys()

    if fmt:
        wanted_fmt = {x.strip().upper() for x in fmt.split(",") if x.strip()}
        books = [b for b in books if b["format"].upper() in wanted_fmt]
    if language:
        wanted = {x.strip() for x in language.split(",") if x.strip()}
        books = [b for b in books if b["language"] in wanted]
    if category:
        tokens = [x.strip() for x in category.split(",") if x.strip()]
        wanted_ids = {int(x) for x in tokens if x.isdigit()}
        # Virtual "未分类" buckets are string ids; collect them separately so
        # they never leak into the numeric id sets above.
        wanted_unclassified = {
            int(x[len(UNCLASSIFIED_PREFIX):]) for x in tokens
            if x.startswith(UNCLASSIFIED_PREFIX)
            and x[len(UNCLASSIFIED_PREFIX):].isdigit()
        }
        # Selecting a parent category also selects all of its real children.
        for node in category_tree:
            if node["id"] in wanted_ids:
                wanted_ids.update(
                    c["id"] for c in node.get("children", [])
                    if not c.get("virtual")
                )
        wanted_parents = {i for i in wanted_ids if i in parent_ids}
        wanted_children = wanted_ids - wanted_parents
        books = [
            b for b in books
            if b["category_id"] in wanted_parents
            or bool(wanted_children & set(b.get("subcategory_ids", [])))
            or (
                b["category_id"] in wanted_unclassified
                and not b.get("subcategory_ids")
            )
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
    # There is intentionally no ingest-time sort: one fetch stamps the whole
    # pool with the same first_seen_at, so it would collapse into fetch order.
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
        "ingested_new_total": sum(1 for b in books if b.get("is_new")),
        "ingested_badge_hours": ingested.badge_hours(cfg),
        "category_counts": _category_counts(books, parent_children),
        "formats": sorted({b["format"] for b in all_books if b["format"]}),
        "languages": sorted_languages(b["language"] for b in all_books if b["language"]),
        "errors": digest["errors"],
        # Coverage is now a visible metric instead of a hidden assumption.
        "parent_covered": digest.get("parent_covered", 0),
        "parent_total": digest.get("parent_total", 0),
        "subcat_covered": len({
            sid for b in all_books for sid in b.get("subcategory_ids", [])
        }),
        "subcat_total": len(child_meta),
        "subcat_filled": len(subcat_map),
        "digest_books": len(all_books),
        # Books without a recognized subcategory are counted only in their
        # parent group. Surfacing this number explains why a parent's count
        # can exceed the sum of its visible children.
        "subcat_missing": sum(1 for b in books if not b.get("subcategory_ids")),
    }


def zh_pool(cfg: dict, force: bool = False) -> dict:
    """Current 中文 book pool: cache first, shared home pages as instant fallback.

    Never blocks on paging. The background job fills the cache while the UI
    shows the Chinese books already present in the 39 shared home pages, then
    polls the job status and refreshes itself.
    """
    home = build_digest(cfg, force)
    cached_digest = None if force else zh_channel.cached(cfg)
    if cached_digest:
        # Keep the freshest category tree: the cached pool may predate a tree
        # change, and query_books builds its subcategory map from the tree.
        return {
            **cached_digest,
            "base": home["base"],
            "categories": home.get("categories") or cached_digest.get("categories", []),
            "category_tree": home.get("category_tree") or cached_digest.get("category_tree", []),
            "parent_total": home.get("parent_total", 0),
        }
    return zh_channel.home_fallback(home, cfg)


def query_zh_books(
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
    """中文 500 view: identical filtering/sorting/paging, Chinese-only pool."""
    cfg = cfg or load_config()
    digest = zh_pool(cfg, force)
    try:
        zh_limit = max(1, int(cfg.get("zh_max_books", 500)))
    except (TypeError, ValueError):
        zh_limit = 500
    result = query_books(
        {**cfg, "max_books": zh_limit},
        sort, fmt, language, category, keyword, hide_clicked, page, False,
        digest=digest,
    )
    result["view"] = "zh"
    result["zh"] = {
        **(digest.get("zh_meta") or {}),
        "partial": bool(digest.get("zh_partial")),
    }
    return result


def _category_counts(
    books: list[dict], parent_children: dict[int, set[int]] | None = None
) -> dict[str, int]:
    """Count parent groups, real subcategories and the virtual "未分类" bucket.

    Each book contributes exactly ONE child count: its most specific
    breadcrumb id that belongs to its own parent group, or the virtual
    bucket when nothing was recognised. That is what makes
    ``sum(child counts) == parent count`` hold for every group, instead of
    double counting books with a multi-level breadcrumb.
    """
    counts: dict[str, int] = {}
    for book in books:
        parent = str(book["category_id"])
        counts[parent] = counts.get(parent, 0) + 1
        ids = book.get("subcategory_ids", [])
        assigned = None
        if ids:
            allowed = parent_children.get(book["category_id"]) if parent_children else None
            if allowed is None:
                assigned = ids[-1]
            else:
                for sid in reversed(ids):
                    if sid in allowed:
                        assigned = sid
                        break
        key = str(assigned) if assigned is not None else unclassified_id(parent)
        counts[key] = counts.get(key, 0) + 1
    return counts
