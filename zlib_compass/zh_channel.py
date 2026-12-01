"""中文 500 独立通道（v1.2 阶段 2）。

为什么单独开一条通道
------------------
全站视图的第一目标是「39 个大类都要有书」，所以每类只取首页 50 本，池子上限
1900 本，中文只能凑到 100 多本。但中文书在大类之间高度集聚（实测中文最多的
10 个大类占全部中文的 57.7%，单类最高 74%），继续平均用力是浪费，定向翻页才是
有效率的做法。

做法（全部基于公开分类页，不登录、不下载、不碰额度）
--------------------------------------------------
1. 复用全站 digest 的 39 个首页（共享页面缓存，零额外请求）；
2. 用首页数据算出每个大类的「中文密度 / 中文数量 / 最新中文 id」，
   靠排序决定翻页顺序——不写死白名单，也不设「密度 > 40% 才翻」这类硬阈值；
3. 只翻 page>=2，单类最多 ``zh_max_pages`` 页（站点实测第 4 页返回空书卡）；
4. 相邻页会有重叠，按 ``book_key`` 去重；
5. 停止条件是连续的：凑满 ``zh_max_books`` / 单类翻满 / 该页最新中文 id 已旧于
   池内最小的中文 id（这一类不会再贡献更新的中文书）。

口径说明：这是「存量 500」视图，不是「每日新增 500」。站点本身无法保证一天有
500 本中文入库，界面如实展示覆盖的类数与请求次数，不冒充更新时间。
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import addresses, i18n, store
from .config import normalize_url
from .fetcher import RateLimited, fetch_page
from .parser import parse_books

# "中文" + "繁体字" only. Mandarin（汉语）多为有声书/口语教材，不计入。
ZH_LANGUAGES = ("中文", "繁体字")

CACHE_PREFIX = "digest:zh:v1:"
DEFAULT_MAX_BOOKS = 500
DEFAULT_MAX_PAGES = 3
DEFAULT_MAX_CLASSES = 39
DEFAULT_MAX_REQUESTS = 45
STALL_SECONDS = 120.0

_task: dict = {
    "state": "idle",       # idle | running | done | cancelled | stalled
    "total": 0,            # 计划翻页的类数
    "done": 0,
    "requests": 0,         # 翻页新增请求数（不含首页 39 类）
    "zh_total": 0,         # 池内中文书数量
    "target": DEFAULT_MAX_BOOKS,
    "reason": "",          # reached | exhausted | cancelled | error | pending
    "last_progress": 0.0,
    "cancel": threading.Event(),
}
_lock = threading.Lock()


def is_zh(book: dict) -> bool:
    return i18n.translate_language(book.get("language", "")) in ZH_LANGUAGES


def cache_key(base: str = "") -> str:
    """Global cache key (v1.3).

    The Chinese pool is an objective fact, just like the full list: switching
    mirrors must not invalidate it and trigger fresh paging. Book links are
    resolved per-mirror from ``refs`` when rendering, so the cached book
    objects never need to be rebuilt for a new host. ``base`` is kept in the
    signature for call-site compatibility.
    """
    return f"{CACHE_PREFIX}global"


def _int_cfg(cfg: dict, key: str, default: int) -> int:
    try:
        return max(1, int(cfg.get(key, default)))
    except (TypeError, ValueError):
        return default


def _max_books(cfg: dict) -> int:
    return _int_cfg(cfg, "zh_max_books", DEFAULT_MAX_BOOKS)


def _max_pages(cfg: dict) -> int:
    return _int_cfg(cfg, "zh_max_pages", DEFAULT_MAX_PAGES)


def _max_classes(cfg: dict) -> int:
    return _int_cfg(cfg, "zh_max_classes", DEFAULT_MAX_CLASSES)


def _max_requests(cfg: dict) -> int:
    return _int_cfg(cfg, "zh_max_requests", DEFAULT_MAX_REQUESTS)


def rank_parents(pools: dict[int, list[dict]]) -> list[dict]:
    """Order top-level categories by how much Chinese they can contribute.

    Density first (how pure a class is), then absolute count, then the newest
    Chinese id. Classes with zero Chinese are left out entirely — the ordering
    itself decides who gets flipped, so no hard threshold is needed.
    """
    ranked: list[dict] = []
    for parent_id, books in pools.items():
        uniq: dict[str, dict] = {}
        for book in books:
            uniq.setdefault(book["book_key"], book)
        zh = [b for b in uniq.values() if is_zh(b)]
        if not zh:
            continue
        total = len(uniq) or 1
        ranked.append({
            "id": parent_id,
            "density": len(zh) / total,
            "count": len(zh),
            "min_id": min((b.get("global_id") or 0) for b in zh),
        })
    ranked.sort(key=lambda r: (r["density"], r["count"], r["min_id"]), reverse=True)
    return ranked


def group_by_parent(books: list[dict]) -> dict[int, list[dict]]:
    pools: dict[int, list[dict]] = {}
    for book in books:
        pools.setdefault(book.get("category_id"), []).append(book)
    return pools


def dedupe(books: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for book in books:
        seen.setdefault(book["book_key"], book)
    return list(seen.values())


def _snapshot() -> dict:
    stalled = (
        _task["state"] == "running"
        and _task["last_progress"]
        and time.time() - _task["last_progress"] > STALL_SECONDS
    )
    return {
        "state": "stalled" if stalled else _task["state"],
        "total": _task["total"],
        "done": _task["done"],
        "requests": _task["requests"],
        "zh_total": _task["zh_total"],
        "target": _task["target"],
        "reason": _task["reason"],
        "stalled": bool(stalled),
    }


def status() -> dict:
    with _lock:
        return _snapshot()


def cancel() -> bool:
    with _lock:
        if _task["state"] != "running":
            return False
        _task["cancel"].set()
        return True


def _page_url(base: str, parent_id: int, page: int) -> str:
    return f"{base}/category/{parent_id}?order=date&page={page}"


def _flip_class(
    candidate: dict, base: str, cfg: dict, shared: dict,
    stop: threading.Event, errors: list[str]
) -> int:
    """Flip pages 2..N of one class. Returns how many Chinese books were added."""
    parent_id = candidate["id"]
    category = {"id": parent_id, "name": str(parent_id), "path": f"/category/{parent_id}"}
    limit = int(cfg.get("parent_page_limit", 50))
    target = _max_books(cfg)
    added = 0

    for page in range(2, _max_pages(cfg) + 1):
        if stop.is_set():
            break
        # Request budget is the real limit: classes are visited in density
        # order, so once the budget is gone the remaining classes are the ones
        # least likely to help anyway.
        with _lock:
            if _task["requests"] >= _max_requests(cfg):
                stop.set()
                break
        url = _page_url(base, parent_id, page)
        try:
            html = fetch_page(url, cfg, cache_html=False)
        except RateLimited as exc:
            # Throttling is global, not per class: stop the whole run and say
            # it once instead of 39 identical lines.
            with _lock:
                if not shared.get("rate_limit"):
                    shared["rate_limit"] = str(exc)
                    errors.append(str(exc))
            stop.set()
            break
        except Exception as exc:
            errors.append(f"类 {parent_id} 第 {page} 页：{addresses.describe_exception(exc)}")
            break
        items = parse_books(html, base, category, limit)
        if not items:
            # A page past the class's last page is a normal end of list, not an
            # error: the site answers with an empty listing (no z-bookcard) for
            # most small classes on page 2. Only count it and stop here — one
            # "没有书卡" line per class used to fill the UI with fake failures.
            with _lock:
                shared["empty_pages"] += 1
                _task["last_progress"] = time.time()
            break
        # Cache only pages that really contain cards, so a throttled/challenge
        # response can never poison the next run.
        try:
            store.set_cache(f"page:{url}", html)
        except Exception:
            pass
        with _lock:
            _task["requests"] += 1
            _task["last_progress"] = time.time()

        # Claim unseen keys inside the lock so two classes flipping at once can
        # never add the same book twice.
        zh: list[dict] = []
        with _lock:
            for book in items:
                if book["book_key"] in shared["seen"]:
                    continue
                shared["seen"].add(book["book_key"])
                if is_zh(book):
                    zh.append(book)
        if not zh:
            break

        with _lock:
            page_newest = max((b.get("global_id") or 0) for b in zh)
            # Deeper pages only get older. If even this page's newest Chinese
            # book is older than everything we already hold, stop this class.
            if shared["min_id"] and page_newest < shared["min_id"]:
                break
            for book in zh:
                shared["pools"].setdefault(parent_id, []).append(book)
                gid = book.get("global_id") or 0
                if gid and (not shared["min_id"] or gid < shared["min_id"]):
                    shared["min_id"] = gid
            _task["zh_total"] = sum(len(v) for v in shared["pools"].values())
            reached = _task["zh_total"] >= target
        added += len(zh)
        if reached:
            stop.set()
            break
    return added


def _run(home_digest: dict, cfg: dict, event: threading.Event) -> None:
    base = home_digest["base"]
    target = _max_books(cfg)
    home_pools = group_by_parent(home_digest.get("books", []))

    # Seed pool: Chinese books already present in the shared 39-class home pages.
    pools: dict[int, list[dict]] = {}
    for parent_id, books in home_pools.items():
        zh = [b for b in books if is_zh(b)]
        if zh:
            pools[parent_id] = zh
    seed = [b for group in pools.values() for b in group]
    shared = {
        "seen": {b["book_key"] for b in seed},
        "pools": pools,
        "min_id": min((b.get("global_id") or 0) for b in seed) if seed else 0,
        "empty_pages": 0,
        "rate_limit": "",
    }

    ranked = rank_parents(home_pools)
    candidates = ranked[: _max_classes(cfg)]
    with _lock:
        _task.update(
            state="running", total=len(candidates), done=0, requests=0,
            zh_total=len(seed), target=target, reason="",
            last_progress=time.time(),
        )

    errors: list[str] = []
    stop = threading.Event()
    workers = max(1, min(4, _int_cfg(cfg, "zh_workers", 1)))
    try:
        pause = max(0.0, float(cfg.get("zh_class_pause", 0.35)))
    except (TypeError, ValueError):
        pause = 0.35

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_flip_class, c, base, cfg, shared, stop, errors)
                for c in candidates
            ]
            for future in as_completed(futures):
                if event.is_set():
                    stop.set()
                try:
                    future.result()
                except Exception as exc:  # never let one class kill the task
                    errors.append(f"翻页异常：{addresses.describe_exception(exc)}")
                with _lock:
                    _task["done"] += 1
                    _task["last_progress"] = time.time()
                    reached = _task["zh_total"] >= target
                if reached:
                    stop.set()
                    for pending in futures:
                        pending.cancel()
                    break
                if pause:
                    event.wait(pause)
    except Exception as exc:
        errors.append(f"中文通道异常：{addresses.describe_exception(exc)}")

    books = sorted(
        dedupe([b for group in shared["pools"].values() for b in group]),
        key=lambda b: b.get("global_id") or 0,
        reverse=True,
    )[:target]

    cancelled = event.is_set()
    reached = len(books) >= target
    notes: list[str] = []
    if shared["empty_pages"] and not _task["requests"]:
        # Every flipped page was empty: that is a throttled/challenged mirror,
        # not an exhausted catalogue. One note, not one error per class.
        notes.append(
            f"翻页请求全部未返回书卡（{shared['empty_pages']} 页），可能被临时限流；"
            "当前只展示首页里的中文书，稍后可再点「继续补全」"
        )
    with _lock:
        _task.update(
            state="cancelled" if cancelled else "done",
            done=_task["total"],
            zh_total=len(books),
            reason="cancelled" if cancelled else ("reached" if reached else "exhausted"),
        )

    if not books or cancelled:
        return
    result = {
        "base": base,
        "categories": home_digest.get("categories", []),
        "category_tree": home_digest.get("category_tree", []),
        "books": books,
        "errors": list(home_digest.get("errors", [])) + errors,
        "notes": notes,
        "fetched_at": home_digest.get("fetched_at"),
        "parent_total": home_digest.get("parent_total", 0),
        "parent_covered": len({b.get("category_id") for b in books}),
        "view": "zh",
        "zh_meta": {
            "generated_at": time.time(),
            "complete": reached,
            "paging_requests": _task["requests"],
            "empty_pages": shared["empty_pages"],
            "class_count": len({b.get("category_id") for b in books}),
            "planned_classes": len(candidates),
            "reason": _task["reason"],
        },
    }
    try:
        store.set_cache(cache_key(base), json.dumps(result, ensure_ascii=False))
    except Exception:
        pass


def cached(cfg: dict) -> dict | None:
    base = normalize_url(cfg["selected"])
    ttl = int(cfg.get("cache_minutes", 30)) * 60
    raw = store.get_cache(cache_key(base), ttl)
    if not raw:
        return None
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return result if result.get("books") else None


def home_fallback(home_digest: dict, cfg: dict) -> dict:
    """Instant first paint: Chinese books already in the shared home pages."""
    books = [b for b in home_digest.get("books", []) if is_zh(b)]
    books = sorted(books, key=lambda b: b.get("global_id") or 0, reverse=True)
    return {
        **home_digest,
        "books": books[: _max_books(cfg)],
        "view": "zh",
        "zh_partial": True,
        "zh_meta": {
            "generated_at": 0,
            "complete": False,
            "paging_requests": 0,
            "class_count": len({b.get("category_id") for b in books}),
            "planned_classes": 0,
            "reason": "pending",
        },
    }


def ensure_started(home_digest: dict, cfg: dict, manual: bool = False) -> dict:
    """Idempotently start the background paging job."""
    base = home_digest.get("base", "")
    if not base or not home_digest.get("books"):
        return status()
    if not manual and cached(cfg):
        with _lock:
            if _task["state"] != "running":
                _task["state"] = "done"
            return _snapshot()
    with _lock:
        if _task["state"] == "running":
            return _snapshot()
        event = threading.Event()
        _task.update(
            state="running", total=0, done=0, requests=0, zh_total=0,
            target=_max_books(cfg), reason="", last_progress=time.time(),
            cancel=event,
        )
    thread = threading.Thread(
        target=_run, args=(home_digest, dict(cfg), event), daemon=True
    )
    thread.start()
    return status()
