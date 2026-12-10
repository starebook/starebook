from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import addresses, i18n, ingested, library, store, subcat, window, zh_channel
from .config import load_config, normalize_url
from .fetcher import ChallengeRequired, SiteHTTPError, fetch_page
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


# v1.3: a digest is a SNAPSHOT, not the book data. It stores only the ordered
# list of stable book_uids plus the category tree and fetch metadata; the full
# book objects live in the `books` library table. The key deliberately does NOT
# include the mirror: books and categories are objective facts, so switching
# mirrors must never invalidate the list or trigger a re-fetch.
DIGEST_PREFIX = "digest:v5:"
LAST_GOOD_PREFIX = "digest:lastgood:v5"
# A last-good digest is kept far longer than the normal cache TTL on purpose:
# a degraded fetch must be able to fall back to readable data even after the
# user left the panel open for a whole day.
LAST_GOOD_TTL = 7 * 86400


def _digest_key(max_books: int) -> str:
    return f"{DIGEST_PREFIX}{max_books}"


def _last_good_key(base: str = "") -> str:
    # `base` is accepted for call-site compatibility but intentionally ignored:
    # there is one global last-good snapshot in v1.3.
    return LAST_GOOD_PREFIX


def _restore(data: dict, max_books: int | None = None) -> dict | None:
    """Turn a snapshot into a full digest by restoring books from the library."""
    if not data or not isinstance(data, dict):
        return None
    uids = data.get("book_uids")
    if uids is None:
        # Pre-v5 payload (a complete digest). No uid list -> cannot restore.
        return None
    books = library.get_books(list(uids))
    if max_books:
        books = books[:max_books]
    return {**data, "books": books}


def _snapshot_payload(
    base: str, categories: list[dict], category_tree: list[dict],
    books: list[dict], errors: list[str], notes: list[str],
    parent_covered: int, fetched_at: float, stale: bool = False,
    **extra,
) -> dict:
    return {
        "base": base,
        "categories": categories,
        "category_tree": category_tree,
        "book_uids": [library.book_uid(b) for b in books],
        "errors": errors,
        "notes": notes,
        "parent_total": len(category_tree),
        "parent_covered": parent_covered,
        "stale": stale,
        "fetched_at": fetched_at,
        **extra,
    }


def _last_good(base: str = "") -> dict | None:
    raw = store.get_cache(_last_good_key(), LAST_GOOD_TTL)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    restored = _restore(data)
    return restored if restored and restored.get("books") else None


def _save_snapshot(key: str, payload: dict) -> None:
    store.set_cache(key, json.dumps(payload, ensure_ascii=False))


def seed_last_good_from_cache(row: tuple[str, str, float] | None = None) -> bool:
    """Keep the current book list across the v1.3 cache-schema upgrade.

    The startup purge deletes old digest entries; without this, a user whose
    IP is being throttled at that exact moment would open the panel to an empty
    list. An old complete digest is imported into the library and converted to
    a v5 snapshot. ``row`` is read before the purge by the caller.
    """
    found = row if row is not None else store.latest_cache("digest:")
    if not found:
        return False
    key, payload, fetched = found
    if ":zh:" in key:
        return False
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return False
    if isinstance(data, dict) and data.get("book_uids"):
        # Already a v5 snapshot (e.g. written by a previous startup attempt).
        _save_snapshot(_last_good_key(), data)
        return True
    books = data.get("books") if isinstance(data, dict) else None
    if not books or not data.get("base"):
        return False
    base = data["base"]
    library.normalize_books(books, base, fetched)
    library.upsert(books, base, fetched)
    snap = _snapshot_payload(
        base, data.get("categories", []), data.get("category_tree", []), books,
        data.get("errors", []), data.get("notes", []),
        data.get("parent_covered", len({b["category_id"] for b in books})),
        data.get("fetched_at") or fetched,
    )
    _save_snapshot(_last_good_key(), snap)
    return True


def _fallback_digest(base: str, max_books: int, errors: list[str], attempts: int) -> dict:
    """Return the last complete pool instead of an empty list.

    Why this exists: a forced refresh that trips the anti-bot layer returns a
    page with zero book cards for every class. That used to be rendered as an
    empty table (the user then had to click 搜索 to get the old data back from
    the still-valid digest cache). Serving the previous pool plus an explicit
    warning is both truthful and usable.
    """
    last = _last_good()
    if not last:
        return {
            "base": base, "categories": [], "books": [], "errors": errors,
            "category_tree": [], "parent_total": 0, "parent_covered": 0,
            "notes": [], "stale": False, "fetched_at": None,
            "attempted_at": time.time(), "attempted_books": attempts,
        }
    books = last.get("books", [])[:max_books]
    stamp = last.get("fetched_at")
    when = time.strftime("%m-%d %H:%M", time.localtime(stamp)) if stamp else "上次"
    if attempts:
        reason = f"本次抓取只拿到 {attempts} 本（上次 {len(last.get('books', []))} 本），已保留上次结果（{when}）。"
    else:
        reason = f"本次抓取没有拿到任何书，已保留上次结果（{when}）。"
    return {
        **last,
        "base": base,
        "books": books,
        # Cause first: the actionable line ("站点限流…") is what the user can
        # act on; the "kept the previous result" line is the consequence.
        "errors": [e for e in errors if e] + [reason],
        "parent_covered": len({b["category_id"] for b in books}),
        "stale": True,
        # Notes from the previous successful fetch are stale by definition; the
        # current attempt's notes were folded into `errors` above.
        "notes": [],
        "attempted_at": time.time(),
        "attempted_books": attempts,
    }


def build_digest(cfg: dict, force: bool = False) -> dict:
    """Aggregate the newest books from every top-level category.

    A parent category page already contains the books of all its children, so
    39 requests cover all 39 top-level groups (the old page-order slice of 60
    flat categories only ever reached 3 groups).
    """
    max_books = int(cfg.get("max_books", 500))

    # v5: the digest is a global snapshot (uid list), NOT per mirror. The cap
    # stays in the key so changing it never serves a stale slice. The mirror is
    # intentionally absent: switching addresses must not invalidate the list.
    digest_cache_key = _digest_key(max_books)
    if not force:
        ttl = int(cfg.get("cache_minutes", 30)) * 60
        cached = store.get_cache(digest_cache_key, ttl)
        if cached:
            try:
                result = _restore(json.loads(cached), max_books)
            except (json.JSONDecodeError, TypeError):
                result = None
            # Never reuse an empty digest: that is what makes a healthy mirror
            # look like it "cannot fetch data" after an earlier transient error.
            if result and result.get("books"):
                return result

    # Public release ships no default address. A cached / last-good pool still
    # works (books are local), but never build a URL from an empty string.
    try:
        base = normalize_url(cfg.get("selected", ""))
    except ValueError:
        return _fallback_digest(
            "", max_books,
            ["尚未配置站点地址：请点「切换地址」添加你有权访问的站点，再检查新书。"], 0,
        )

    errors: list[str] = []
    try:
        categories_html = fetch_page(base + "/categories", cfg, force)
    except Exception as exc:
        detail = addresses.describe_exception(exc)
        return _fallback_digest(
            base, max_books,
            [f"分类页获取失败（地址连通，但抓取失败）：{detail}"], 0,
        )

    category_tree = parse_category_tree(categories_html)
    if not category_tree:
        # A 200 response that contains no category at all is a throttled or
        # changed page, not an empty site. Without this branch the panel would
        # happily render "0 本" with no explanation.
        return _fallback_digest(
            base, max_books,
            ["分类页没有解析出任何分类（可能被限流，或站点结构有变）"], 0,
        )
    parent_ids = [group["id"] for group in category_tree]
    quota = quota_for(max_books, len(parent_ids))
    # Fetch more than the quota so leftovers are available for the fill step.
    page_limit = max(quota, int(cfg.get("parent_page_limit", 50)))

    pools: dict[int, list[dict]] = {}
    empty_classes: list[str] = []

    def fetch_parent(group: dict) -> tuple[int, list[dict]]:
        category = {
            "id": group["id"], "name": group["name"],
            "path": f"/category/{group['id']}",
        }
        url = f"{base}/category/{group['id']}?order=date"
        # cache_html=False + explicit write below: a challenge/empty page must
        # never replace a good page in the cache, otherwise one throttled
        # refresh poisons the next 30 minutes of normal loads.
        html = fetch_page(url, cfg, force, cache_html=False)
        items = parse_books(html, base, category, page_limit)
        if items:
            try:
                store.set_cache(f"page:{url}", html)
            except Exception:
                pass
        return group["id"], items

    workers = max(1, min(6, int(cfg.get("workers", 6))))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_parent, group): group for group in category_tree}
        for future in as_completed(futures):
            group = futures[future]
            try:
                parent_id, items = future.result()
                pools[parent_id] = items
                if not items:
                    empty_classes.append(group["name"])
            except Exception as exc:
                errors.append(f"{group['name']}：{addresses.describe_exception(exc)}")

    books = select_books(pools, parent_ids, max_books)
    fetched_at = time.time()
    # One throttled mirror produces the same sentence for every class; a
    # de-duplicated list keeps the warning readable.
    errors = list(dict.fromkeys(errors))

    categories = [
        {"id": group["id"], "name": group["name"],
         "path": f"/category/{group['id']}"}
        for group in category_tree
    ]
    notes: list[str] = []
    if empty_classes:
        notes.append(
            f"{len(empty_classes)} 个分类本次没有返回书卡（{', '.join(empty_classes[:5])}"
            f"{' 等' if len(empty_classes) > 5 else ''}），已达翻页上限或遇到限流"
        )

    # A degraded refresh must not replace a complete pool: same address, same
    # cap, but suddenly 300 books instead of 1900 is a throttled fetch, not a
    # smaller site. Coverage (not a magic ratio) decides: some classes returned
    # nothing AND the total shrank.
    last = _last_good()
    if last and (not books or (empty_classes and len(books) < len(last.get("books", [])))):
        result = _fallback_digest(base, max_books, errors + notes, len(books))
        return result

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

    # Books are the source of truth. This is the ONLY place facts are written:
    # new books are inserted, existing books keep their title/author/category
    # and merely gain this mirror's ref. "检查新书" therefore adds, never
    # rewrites, and switching mirrors changes no stored fact at all.
    if books:
        library.upsert(books, base, fetched_at)
    snap = _snapshot_payload(
        base, categories, category_tree, books, errors, notes,
        len({b["category_id"] for b in books}), fetched_at,
    )
    result = {**snap, "books": books}
    if books:
        _save_snapshot(digest_cache_key, snap)
        try:
            _save_snapshot(_last_good_key(), snap)
        except Exception:
            pass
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

    # The list is mirror-independent; only the OUTBOUND link follows the
    # currently selected address, resolved per book from its refs.
    try:
        current_base = normalize_url(
            cfg.get("selected") or digest.get("base") or ""
        )
    except ValueError:
        current_base = digest.get("base", "")

    # Cached digests may predate the translation work. Normalize every time so
    # old cache entries immediately show Chinese labels without a refetch.
    all_books = digest["books"]
    # Attach stable uids / fresh refs to every book (idempotent, in place).
    # Unit-test fixtures without a uid get one derived from global_id.
    library.normalize_books(all_books, current_base)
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
        ids = [i for i in subcat_map.get(library.key_of(book), []) if i in child_meta]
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
        books = [b for b in books if library.key_of(b) not in clicked]

    # Sorting rules (answer to "what is the cross-category order"):
    # - added: site-wide global book id (monotonic, larger = more recently added).
    #   This is the only key that gives a true global "newest added" across
    #   categories; category-local added_rank cannot be compared across feeds.
    # - published: the year shown on the source card, then newest id first.
    # There is intentionally no ingest-time sort: one fetch stamps the whole
    # pool with the same first_seen_at, so it would collapse into fetch order.
    if sort == "window":
        # v1.4: one fetch stamps a whole BATCH, so first_seen_at alone cannot
        # order books within a batch. global_id (the site's monotonic add id)
        # is the continuous, cross-category tie-breaker; year is last.
        books.sort(
            key=lambda b: (
                b.get("first_seen_at") or 0,
                b.get("global_id") or 0,
                b.get("year") or 0,
            ),
            reverse=True,
        )
    elif sort == "published":
        books.sort(key=lambda b: (b.get("year") or 0, b.get("global_id", 0)), reverse=True)
    else:
        books.sort(key=lambda b: b.get("global_id", 0), reverse=True)

    books = books[: int(cfg.get("max_books", 100))]
    for book in books:
        book["clicked"] = library.key_of(book) in clicked
        # Per-domain link: never splice an old hash onto the new host (measured
        # 302 -> homepage). Fall back to the most recently seen native link.
        book["url"], book["link_fallback"] = library.resolve_url(book, current_base)

    page_size = max(1, int(cfg.get("page_size", 20)))
    pages = max(1, (len(books) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    start = (page - 1) * page_size

    return {
        "base": current_base,
        "sort": sort,
        "total": len(books),
        "page": page,
        "pages": pages,
        "items": books[start : start + page_size],
        "categories": digest["categories"],
        "category_tree": category_tree,
        # v1.3 stats: count ONLY the book list the user is currently looking
        # at. No cumulative library totals, no "未跳转", no double-counted 中文
        # figure in the 中文 view (the frontend decides what to print).
        "category_covered": len({b["category_id"] for b in books}),
        "zh_total": sum(1 for b in books if zh_channel.is_zh(b)),
        "link_fallback_total": sum(1 for b in books if b.get("link_fallback")),
        "clicked_total": sum(1 for b in books if b["clicked"]),
        "ingested_new_total": sum(1 for b in books if b.get("is_new")),
        "ingested_badge_hours": ingested.badge_hours(cfg),
        "category_counts": _category_counts(books, parent_children),
        "formats": sorted({b["format"] for b in all_books if b["format"]}),
        "languages": sorted_languages(b["language"] for b in all_books if b["language"]),
        "errors": digest["errors"],
        # One global "when was this list fetched" stamp instead of a per-book
        # time: every book in one fetch shares it, so per-book times would only
        # repeat the same number down the table.
        "fetched_at": digest.get("fetched_at"),
        "attempted_at": digest.get("attempted_at"),
        "stale": bool(digest.get("stale")),
        "notes": digest.get("notes", []),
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


# --- v1.4: sliding discovery window + true incremental check ---------------

def _cached_snapshot_payload() -> dict:
    """Read the newest digest snapshot from the LOCAL cache only.

    The new-books stream must paint without waiting for the 40-request check
    (and must work while the user's VPN is off), so this never calls
    ``fetch_page`` or ``build_digest``.
    """
    for prefix in (DIGEST_PREFIX, LAST_GOOD_PREFIX):
        row = store.latest_cache(prefix)
        if not row:
            continue
        try:
            data = json.loads(row[1])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def window_digest() -> dict:
    """Digest-shaped pool for the new-books stream. Zero network requests."""
    books = window.window_books()
    snap = _cached_snapshot_payload()
    return {
        "base": snap.get("base") or "",
        "categories": snap.get("categories") or [],
        "category_tree": snap.get("category_tree") or [],
        "books": books,
        "errors": [],
        "notes": [],
        "fetched_at": snap.get("fetched_at"),
        "parent_total": snap.get("parent_total", 0),
        "parent_covered": len({b.get("category_id") for b in books}),
        "stale": False,
    }


def query_new_books(
    cfg: dict | None = None,
    sort: str = "window",
    fmt: str = "",
    language: str = "",
    category: str = "",
    keyword: str = "",
    hide_clicked: bool = False,
    page: int = 1,
) -> dict:
    """新书流: same filtering/paging pipeline, but its pool is the window.

    The window is per-batch seen watermarks, so a fresh batch always lands on
    top without being swallowed by progress made in an older batch.
    """
    cfg = cfg or load_config()
    digest = window_digest()
    # The legacy display cap must never truncate the window: 「不丢新书」 means
    # every unseen batch stays visible, not just the newest 500/2000.
    # v1.4.1: honor the requested sort. "window" keeps batch grouping (the
    # default); "added"/"published" reorder within the same zero-request pool.
    # 已逛 is now a concrete uid set, so re-sorting can never misalign it.
    result = query_books(
        {**cfg, "max_books": max(1, len(digest["books"]))},
        sort if sort in ("window", "added", "published") else "window",
        fmt, language, category, keyword, hide_clicked, page, False,
        digest=digest,
    )
    result["view"] = "new"
    result["window"] = window.window_summary()
    result["catchup"] = window.plan_catchup(cfg)
    return result


def check_new(cfg: dict) -> dict:
    """v1.4 true incremental check. Fixed 40 requests, append-only writes.

    Differences from ``build_digest(force=True)``:

    * only NEW uids are appended to ``books`` (``library.upsert`` already has
      that semantic); the pool is never rebuilt as a primary action;
    * the Chinese pool cache is NOT invalidated;
    * a degraded fetch never triggers a whole-pool last-good fallback -- it
      just reports the failure, and the snapshot's uid list is refreshed only
      on a healthy fetch;
    * a successful run appends one aggregate per-category count to
      ``catchup_check_history`` for the adaptive L2 page-depth plan.
    """
    now = time.time()
    max_books = int(cfg.get("max_books", 2000))
    errors: list[str] = []
    notes: list[str] = []

    def failed(reason: str, hint: str = "") -> dict:
        return {
            "ok": False, "stale": True, "new_books": 0, "pool_books": 0,
            "errors": [reason], "hint": hint, "fetched_at": now, "per_category": {},
        }

    # Public-release default ships no address. Never raise (which would 500
    # the API) when the user simply has not configured one yet.
    try:
        base = normalize_url(cfg.get("selected", ""))
    except ValueError:
        return failed("尚未配置站点地址：请点「切换地址」添加你有权访问的站点，再检查新书。")

    try:
        categories_html = fetch_page(base + "/categories", cfg, True)
    except ChallengeRequired as exc:
        # Not a network problem: the site is up and asking for a browser check.
        # Tag it so the UI can offer the one click that fixes it.
        return failed(str(exc), hint="challenge")
    except Exception as exc:
        return failed(f"分类页获取失败：{addresses.describe_exception(exc)}")
    tree = parse_category_tree(categories_html)
    if not tree:
        return failed("分类页没有解析出任何分类（可能被限流，或站点结构有变）")

    parent_ids = [g["id"] for g in tree]
    # v1.4.1: a check uses its own, smaller per-category depth. 全站最新 and
    # the Chinese channel keep parent_page_limit (50) so their snapshots do
    # not shrink just because the daily discovery stream got shorter.
    page_limit = max(1, int(cfg.get("check_page_limit", 10)))
    pools: dict[int, list[dict]] = {}
    empty_classes: list[str] = []

    def fetch_parent(group: dict) -> tuple[int, list[dict]]:
        category = {
            "id": group["id"], "name": group["name"],
            "path": f"/category/{group['id']}",
        }
        url = f"{base}/category/{group['id']}?order=date"
        html = fetch_page(url, cfg, True, cache_html=False)
        items = parse_books(html, base, category, page_limit)
        if items:
            try:
                store.set_cache(f"page:{url}", html)
            except Exception:
                pass
        return group["id"], items

    workers = max(1, min(6, int(cfg.get("workers", 6))))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_parent, g): g for g in tree}
        for future in as_completed(futures):
            group = futures[future]
            try:
                pid, items = future.result()
                pools[pid] = items
                if not items:
                    empty_classes.append(group["name"])
            except Exception as exc:
                errors.append(f"{group['name']}：{addresses.describe_exception(exc)}")

    if empty_classes:
        notes.append(
            f"{len(empty_classes)} 个分类本次没有返回书卡"
            f"（{', '.join(empty_classes[:5])}{' 等' if len(empty_classes) > 5 else ''}）"
        )
    errors = list(dict.fromkeys(errors))
    books = select_books(pools, parent_ids, max_books)

    # Append EVERY parsed card (not just the quota-selected slice). The window
    # reads from `books`, so it must never miss a new uid that the quota would
    # have pushed out of the display snapshot.
    existing_before = set(library.all_uids())
    seen: set[str] = set()
    unique: list[dict] = []
    per_category: dict[int, int] = {pid: 0 for pid in parent_ids}
    for pid, items in pools.items():
        for book in items:
            uid = library.book_uid(book)
            if uid in seen:
                continue
            seen.add(uid)
            unique.append(book)
            if uid not in existing_before:
                per_category[pid] = per_category.get(pid, 0) + 1
    new_books = sum(per_category.values())
    degraded = not books or not unique
    if unique:
        library.upsert(unique, base, now)

    if not degraded:
        categories = [
            {"id": g["id"], "name": g["name"], "path": f"/category/{g['id']}"}
            for g in tree
        ]
        snap = _snapshot_payload(
            base, categories, tree, books, errors, notes,
            len({b["category_id"] for b in books}), now,
        )
        _save_snapshot(_digest_key(max_books), snap)
        try:
            _save_snapshot(_last_good_key(), snap)
        except Exception:
            pass
        window.record_check(per_category, finished_at=now, new_total=new_books)

    return {
        "ok": not degraded,
        "stale": degraded,
        "new_books": new_books,
        "pool_books": len(books),
        "errors": errors,
        "notes": notes,
        "fetched_at": now,
        "per_category": per_category,
    }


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


# --- background refresh ----------------------------------------------------
# The forced refresh used to run inside the POST handler. The browser then had
# to wait for 40+ requests with nothing to show, and any throttled class turned
# the response into an empty table. Running it in a thread keeps the current
# list on screen; the UI polls the status and reloads when the new digest is
# cached.
_refresh: dict = {
    "state": "idle",       # idle | running | done | failed
    "started_at": 0.0,
    "finished_at": 0.0,
    "books": 0,
    "new_books": 0,        # v1.4: genuinely appended uids this check
    "errors": [],
    "hint": "",            # machine-readable next step, e.g. "challenge"
    "stale": False,
    "fetched_at": 0.0,
}
_refresh_lock = threading.Lock()


def _refresh_snapshot() -> dict:
    with _refresh_lock:
        return {**_refresh, "errors": list(_refresh["errors"])}


def refresh_status() -> dict:
    return _refresh_snapshot()


def start_refresh(cfg: dict | None = None) -> dict:
    """Kick off a forced digest rebuild in the background (idempotent)."""
    cfg = cfg or load_config()
    with _refresh_lock:
        if _refresh["state"] == "running":
            return {**_refresh, "errors": list(_refresh["errors"])}
        _refresh.update(
            state="running", started_at=time.time(), finished_at=0.0,
            books=0, new_books=0, errors=[], hint="", stale=False, fetched_at=0.0,
        )
    threading.Thread(target=_run_refresh, args=(dict(cfg),), daemon=True).start()
    return _refresh_snapshot()


def _run_refresh(cfg: dict) -> None:
    """v1.4: delegate to the true incremental ``check_new``.

    The Chinese pool is NOT invalidated here: it is an objective local fact
    with its own TTL (v1.3 global cache key), and re-paging it on every check
    would waste requests for no benefit. A failed check leaves it untouched.
    """
    state, books, new_books, errors, hint, stale, fetched_at = (
        "failed", 0, 0, [], "", False, 0.0,
    )
    try:
        result = check_new(cfg)
        books = int(result.get("pool_books") or 0)
        new_books = int(result.get("new_books") or 0)
        errors = list(result.get("errors", [])) + list(result.get("notes", []))
        hint = str(result.get("hint") or "")
        stale = bool(result.get("stale"))
        fetched_at = result.get("fetched_at") or 0.0
        state = "failed" if (stale or not result.get("ok")) else "done"
    except ChallengeRequired:
        hint = "challenge"
        errors = [addresses.describe_exception(ChallengeRequired())]
    except Exception as exc:
        errors = [addresses.describe_exception(exc)]
    finally:
        with _refresh_lock:
            _refresh.update(
                state=state, finished_at=time.time(), books=books,
                new_books=new_books, errors=errors, hint=hint, stale=stale,
                fetched_at=fetched_at,
            )
