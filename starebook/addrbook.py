"""The address book: manual sites plus address-list pages, merged into one pool.

v1.4.1 replaces v1.4.0's flat model (``pool`` = list of URLs, ``sources`` =
list of strings) with something that can answer four questions the UI needs:

* which address did I add by hand, and which came from a list page?
* I deleted a list page -- are the addresses it found still usable?
* the list page changed -- which addresses appeared, which disappeared?
* how many addresses are actually usable right now?

Storage stays deliberately small:

* ``pool`` holds addresses the user owns (manual ones, plus leftovers from a
  deleted list page, marked in ``note``);
* ``sources`` holds one object per list page with whatever its last successful
  update returned;
* the merged pool is **derived at read time** and never written back, so a
  manual entry and a list page can never disagree about who owns an address.

Nothing here touches the network: the caller fetches, then hands the result to
``apply_update`` so the reconciliation rules can be tested without HTTP.
"""

from __future__ import annotations

import hashlib
import json
import time
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .config import normalize_url

NOTE_MANUAL = "手动添加"
NOTE_DELETED = "来自已删除列表页"
NOTE_MIGRATED = "迁移保留"
NOTE_DISCOVERED = "自动发现"

# Origin tags used by the merged view. A source contributes its own id, so the
# UI can look the title up in ``sources``; "manual" and "deleted" are special.
ORIGIN_MANUAL = "manual"
ORIGIN_DELETED = "deleted"

STATE_EMPTY = "EMPTY"
STATE_UNKNOWN = "UNKNOWN"
STATE_NONE_AVAILABLE = "NONE_AVAILABLE"
STATE_SINGLE_AVAILABLE = "SINGLE_AVAILABLE"
STATE_MULTI_AVAILABLE = "MULTI_AVAILABLE"

# Query parameters that only carry tracking noise. Dropping them keeps the same
# list page recognisable when a link is copied from a newsletter or a search
# result, which is exactly when users add the same list twice.
_TRACKING_KEYS = {"gclid", "fbclid", "mc_cid", "mc_eid", "spm", "ref", "ref_src"}


def _is_tracking(key: str) -> bool:
    lowered = key.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_KEYS


def normalize_list_url(url: str) -> str:
    """Standardise a list-page URL so adding it twice cannot create two entries.

    Rules (mirrors the PRD): scheme/host lower-cased, default port dropped,
    fragment and trailing slash dropped, tracking parameters removed, remaining
    query parameters sorted. http and https stay distinct on purpose -- they may
    serve different content, and guessing would silently rewrite user input.
    """
    raw = (url or "").strip()
    if not raw:
        raise ValueError("列表页地址不能为空")
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("列表页地址必须是 http(s) 开头并包含域名")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("列表页地址缺少域名")
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("列表页地址的端口不合法") from None
    default_port = 80 if scheme == "http" else 443
    netloc = host if not port or port == default_port else f"{host}:{port}"
    path = parsed.path or ""
    if path == "/":
        path = ""
    elif path.endswith("/"):
        path = path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
             if not _is_tracking(k)]
    query.sort()
    return urlunparse((scheme, netloc, path, "", urlencode(query), ""))


def source_id(normalized_url: str) -> str:
    """Stable, opaque id. Readability is not a requirement; stability is."""
    return "s_" + hashlib.sha1(normalized_url.encode("utf-8")).hexdigest()[:8]


def make_source(url: str, title: str = "", now: float | None = None) -> dict:
    normalized = normalize_list_url(url)
    host = urlparse(normalized).hostname or "列表页"
    return {
        "id": source_id(normalized),
        "url": normalized,
        "title": (title or "").strip() or host,
        "addresses": [],
        "added_at": int(now if now is not None else time.time()),
        # 0 / None mean "never updated", which must not read as "failed".
        "last_checked_at": 0,
        "last_ok": None,
        "last_found": 0,
        "last_error": "",
    }


def _unique_id(cfg: dict, base: str) -> str:
    used = {s.get("id") for s in cfg.get("sources", [])}
    if base not in used:
        return base
    index = 1
    while f"{base}-{index}" in used:
        index += 1
    return f"{base}-{index}"


def _clean_address_list(values) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        try:
            url = normalize_url(str(raw))
        except ValueError:
            continue
        if url not in out:
            out.append(url)
    return out


def upgrade_config(cfg: dict) -> bool:
    """v2 -> v3 in place. Returns True when anything actually changed.

    Conservative by design: an address is never dropped, and a v2 pool entry
    that used to be marked "自动发现" becomes a plain owned address because its
    origin is no longer recoverable. Losing an address on upgrade is worse than
    showing an imprecise origin label.
    """
    before = json.dumps(
        [cfg.get("pool"), cfg.get("sources")], ensure_ascii=False, sort_keys=True
    )
    pool: list[dict] = []
    seen_pool: set[str] = set()
    for item in cfg.get("pool") or []:
        if isinstance(item, str):
            item = {"url": item, "note": NOTE_MANUAL}
        if not isinstance(item, dict):
            continue
        try:
            url = normalize_url(str(item.get("url", "")))
        except ValueError:
            continue
        if url in seen_pool:
            continue
        note = str(item.get("note") or NOTE_MANUAL)
        if note == NOTE_DISCOVERED:
            note = NOTE_MIGRATED
        pool.append({"url": url, "note": note})
        seen_pool.add(url)
    cfg["pool"] = pool

    sources: list[dict] = []
    seen_sources: set[str] = set()
    for raw in cfg.get("sources") or []:
        if isinstance(raw, str):
            try:
                source = make_source(raw)
            except ValueError:
                continue
        elif isinstance(raw, dict):
            try:
                source = make_source(str(raw.get("url", "")), str(raw.get("title") or ""))
            except ValueError:
                continue
            source["addresses"] = _clean_address_list(raw.get("addresses"))
            source["added_at"] = int(raw.get("added_at") or source["added_at"])
            source["last_checked_at"] = int(raw.get("last_checked_at") or 0)
            source["last_ok"] = raw.get("last_ok")
            source["last_found"] = int(raw.get("last_found") or len(source["addresses"]))
            source["last_error"] = str(raw.get("last_error") or "")
            if raw.get("id"):
                source["id"] = str(raw["id"])
        else:
            continue
        if source["url"] in seen_sources:
            continue
        source["id"] = _unique_id({"sources": sources}, source["id"])
        sources.append(source)
        seen_sources.add(source["url"])
    cfg["sources"] = sources

    after = json.dumps(
        [cfg.get("pool"), cfg.get("sources")], ensure_ascii=False, sort_keys=True
    )
    return before != after


def find_source(cfg: dict, sid: str) -> dict | None:
    for source in cfg.get("sources", []):
        if source.get("id") == sid:
            return source
    return None


def manual_urls(cfg: dict) -> list[str]:
    return [item["url"] for item in cfg.get("pool", []) if item.get("url")]


def merged(cfg: dict) -> list[dict]:
    """Union of manual addresses and every list page's findings, de-duplicated.

    Order is stable: manual entries first (in the order the user added them),
    then whatever each list page contributed. Each row keeps every origin so the
    UI can render "手动 + 列表 A" instead of picking a winner.
    """
    rows: dict[str, dict] = {}
    for item in cfg.get("pool", []):
        url = item.get("url")
        if not url:
            continue
        row = rows.setdefault(url, {"url": url, "origins": []})
        origin = ORIGIN_DELETED if item.get("note") == NOTE_DELETED else ORIGIN_MANUAL
        if origin not in row["origins"]:
            row["origins"].append(origin)
    for source in cfg.get("sources", []):
        sid = source.get("id") or ""
        for url in source.get("addresses", []):
            row = rows.setdefault(url, {"url": url, "origins": []})
            if sid and sid not in row["origins"]:
                row["origins"].append(sid)
    return list(rows.values())


def merged_urls(cfg: dict) -> list[str]:
    return [row["url"] for row in merged(cfg)]


def add_manual(cfg: dict, urls) -> dict:
    """Add one or more site addresses. Invalid lines never block valid ones."""
    added: list[str] = []
    duplicates: list[str] = []
    invalid: list[str] = []
    pool = cfg.setdefault("pool", [])
    index = {item["url"]: item for item in pool if item.get("url")}
    for raw in urls or []:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            url = normalize_url(text)
        except ValueError:
            invalid.append(text)
            continue
        item = index.get(url)
        if item is None:
            item = {"url": url, "note": NOTE_MANUAL}
            pool.append(item)
            index[url] = item
            added.append(url)
        elif item.get("note") == NOTE_DELETED:
            # The address survived a list-page deletion; adding it by hand
            # promotes it back to an owned address.
            item["note"] = NOTE_MANUAL
            added.append(url)
        else:
            duplicates.append(url)
    return {"added": added, "duplicates": duplicates, "invalid": invalid}


def remove_manual(cfg: dict, url: str) -> dict:
    """Remove the manual claim only. A list page may still provide the address."""
    normalized = normalize_url(url)
    pool = cfg.get("pool", [])
    cfg["pool"] = [item for item in pool if item.get("url") != normalized]
    removed = len(cfg["pool"]) != len(pool)
    still = normalized in merged_urls(cfg)
    if removed and not still and cfg.get("selected") == normalized:
        cfg["selected"] = ""
    return {"removed": removed, "still_in_pool": still}


def remove_address(cfg: dict, url: str) -> dict:
    """Delete an address from the pool entirely.

    Different from ``remove_manual``: this drops every origin, including the
    list pages that found it, so the row disappears now. If a list page still
    lists that address, the next update brings it back -- that is the list
    page doing its job, not a failure, and the UI says so.
    """
    normalized = normalize_url(url)
    existed = any(row["url"] == normalized for row in merged(cfg))
    if not existed:
        return {"ok": False, "error": "地址不在地址池中"}

    pool = cfg.get("pool", [])
    cfg["pool"] = [item for item in pool if item.get("url") != normalized]
    from_pool = len(cfg["pool"]) != len(pool)

    touched: list[str] = []
    for source in cfg.get("sources", []):
        addresses = source.get("addresses", [])
        if normalized in addresses:
            source["addresses"] = [u for u in addresses if u != normalized]
            # Keep the reported count honest. "发现 22 个地址" next to an empty
            # pool is the kind of contradiction that sends users hunting a bug.
            source["last_found"] = len(source["addresses"])
            touched.append(source.get("id") or "")

    if cfg.get("selected") == normalized:
        cfg["selected"] = ""
    return {
        "ok": True,
        "from_pool": from_pool,
        "from_sources": [sid for sid in touched if sid],
    }


def add_sources(cfg: dict, urls) -> dict:
    """Add list pages. The same page (after standardisation) can only exist once."""
    added: list[dict] = []
    duplicates: list[str] = []
    invalid: list[str] = []
    sources = cfg.setdefault("sources", [])
    index = {s["url"]: s for s in sources if s.get("url")}
    for raw in urls or []:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            normalized = normalize_list_url(text)
        except ValueError:
            invalid.append(text)
            continue
        existing = index.get(normalized)
        if existing is not None:
            duplicates.append(existing["id"])
            continue
        source = make_source(normalized)
        source["id"] = _unique_id(cfg, source["id"])
        sources.append(source)
        index[normalized] = source
        added.append({"id": source["id"], "url": source["url"]})
    return {"added": added, "duplicates": duplicates, "invalid": invalid}


def patch_source(cfg: dict, sid: str, url: str | None = None,
                 title: str | None = None) -> dict:
    source = find_source(cfg, sid)
    if source is None:
        return {"ok": False, "error": "列表页不存在"}
    if url is not None and url.strip():
        try:
            normalized = normalize_list_url(url)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        for other in cfg.get("sources", []):
            if other is not source and other.get("url") == normalized:
                return {"ok": False, "error": "该列表页已存在，不能重复添加"}
        source["url"] = normalized
        if not (title or "").strip():
            source["title"] = urlparse(normalized).hostname or source["title"]
    if title is not None and title.strip():
        source["title"] = title.strip()
    return {"ok": True, "source": source}


def delete_source(cfg: dict, sid: str) -> dict:
    """Delete a list page but keep the addresses it found.

    Addresses it exclusively introduced move into ``pool`` with the "deleted"
    note, so they stay switchable and their origin stays honest. Addresses that
    are already manual (or shared with another list page) are simply left alone.
    """
    source = find_source(cfg, sid)
    if source is None:
        return {"ok": False, "error": "列表页不存在"}
    pool = cfg.setdefault("pool", [])
    owned = {item["url"] for item in pool if item.get("url")}
    kept = 0
    for url in source.get("addresses", []):
        if url in owned:
            continue
        pool.append({"url": url, "note": NOTE_DELETED})
        owned.add(url)
        kept += 1
    cfg["sources"] = [s for s in cfg.get("sources", []) if s.get("id") != sid]
    if cfg.get("selected") and cfg["selected"] not in merged_urls(cfg):
        cfg["selected"] = ""
    return {"ok": True, "kept": kept}


def _failed_update(source: dict, error: str, now: int) -> dict:
    source["last_checked_at"] = now
    source["last_ok"] = False
    source["last_error"] = error
    # A failed fetch proves nothing about the addresses: keep every one of them.
    return {
        "ok": False,
        "error": error,
        "found": 0,
        "added": [],
        "removed": [],
        "kept": len(source.get("addresses", [])),
        "selected_removed": False,
    }


def apply_update(cfg: dict, sid: str, fetched: dict) -> dict:
    """Reconcile one list page against what it just returned.

    ``fetched`` is ``{"ok": bool, "addresses": [...], "error": str}``. A page
    that answers but contains no usable address counts as a failure: an empty
    result is far more likely to be a layout change or a block page than a real
    "this page no longer lists anything", and clearing the pool on that guess
    would strand the user.
    """
    source = find_source(cfg, sid)
    if source is None:
        return {"ok": False, "error": "列表页不存在", "found": 0, "added": [],
                "removed": [], "kept": 0, "selected_removed": False}
    now = int(time.time())
    if not fetched.get("ok"):
        return _failed_update(source, str(fetched.get("error") or "更新失败"), now)

    parsed_all: list[str] = []
    own_url = source.get("url")
    # A list page must not nominate itself (or its own host) as a site: the
    # page URL is not switchable, and its origin is the page's server, not a
    # book site. Hosts such as github.com are already filtered upstream.
    own_parsed = urlparse(own_url or "")
    own_origin = (
        f"{own_parsed.scheme}://{own_parsed.netloc}" if own_parsed.netloc else ""
    )
    for raw in fetched.get("addresses") or []:
        try:
            url = normalize_url(str(raw))
        except ValueError:
            continue
        if url in (own_url, own_origin) or url in parsed_all:
            continue
        parsed_all.append(url)
    if not parsed_all:
        return _failed_update(source, "未识别到站点地址，请确认是文本或 HTML 页面", now)
    # No tombstone list on purpose: an address deleted by hand comes back if the
    # page still lists it. That is the page doing its job; the UI tells the user
    # instead of silently fighting the source.
    cleaned = parsed_all

    old = list(source.get("addresses", []))
    manual = {item["url"] for item in cfg.get("pool", []) if item.get("url")}
    shared: set[str] = set()
    for other in cfg.get("sources", []):
        if other is not source:
            shared.update(other.get("addresses", []))

    # "新增" means new to the POOL, not new to this page: an address that was
    # already added by hand (or found by another page) is not news to the user.
    added = [url for url in cleaned
             if url not in old and url not in manual and url not in shared]
    removed = [url for url in old if url not in cleaned
               and url not in manual and url not in shared]

    # The stored list is exactly what this page returned. Addresses that are
    # also manual or shared disappear from THIS source only -- they survive in
    # the pool through their other origin, so no address is ever lost.
    source["addresses"] = cleaned
    source["last_checked_at"] = now
    source["last_ok"] = True
    source["last_found"] = len(cleaned)
    source["last_error"] = ""

    selected_removed = False
    selected = cfg.get("selected") or ""
    if selected and selected not in merged_urls(cfg):
        selected_removed = True
        cfg["selected"] = ""
    return {
        "ok": True,
        "error": "",
        "found": len(cleaned),
        "added": added,
        "removed": removed,
        "kept": len(cleaned) - len(added),
        "selected_removed": selected_removed,
    }


def public_probe(probe: dict | None) -> dict | None:
    """Whitelist the probe fields the page is allowed to see."""
    if not probe:
        return None
    return {
        "ok": bool(probe.get("ok")),
        "latency_ms": probe.get("latency_ms"),
        "checked_at": probe.get("checked_at"),
        "note": probe.get("note") or "",
        # Not "ok" but not dead either: the site answered with a browser-check
        # page. The UI must not paint this red like an unreachable host.
        "challenge": bool(probe.get("challenge")),
    }


def summarize(cfg: dict, probes: list[dict] | None = None) -> dict:
    """Everything the address UI needs, derived from cfg + the probe cache.

    UNKNOWN exists on purpose: "never checked" and "checked and dead" look the
    same to a naive implementation, and telling a first-time user that all
    addresses failed before any request was made is a false alarm.
    """
    by_url = {p["url"]: p for p in (probes or []) if p.get("url")}
    rows = merged(cfg)
    merged_rows: list[dict] = []
    available: list[str] = []
    unknown: list[str] = []
    unavailable: list[str] = []
    for row in rows:
        probe = by_url.get(row["url"])
        merged_rows.append({**row, "probe": public_probe(probe)})
        if not probe:
            unknown.append(row["url"])
        elif probe.get("ok") or probe.get("challenge"):
            # A challenge page means the site is up and a browser gets through
            # it. Clicking a book opens the browser anyway, so this address
            # works for the user -- calling it dead would push them off a site
            # they can actually use.
            available.append(row["url"])
        else:
            unavailable.append(row["url"])

    if not rows:
        state = STATE_EMPTY
    elif available:
        state = STATE_SINGLE_AVAILABLE if len(available) == 1 else STATE_MULTI_AVAILABLE
    elif unknown:
        state = STATE_UNKNOWN
    else:
        state = STATE_NONE_AVAILABLE

    manual_rows = []
    for item in cfg.get("pool", []):
        url = item.get("url")
        if not url:
            continue
        manual_rows.append({
            "url": url,
            "note": item.get("note") or NOTE_MANUAL,
            "deleted": item.get("note") == NOTE_DELETED,
            "probe": public_probe(by_url.get(url)),
        })

    source_rows = []
    for source in cfg.get("sources", []):
        source_rows.append({
            "id": source.get("id") or "",
            "url": source.get("url") or "",
            "title": source.get("title") or "",
            "address_count": len(source.get("addresses", [])),
            "addresses": list(source.get("addresses", [])),
            "added_at": source.get("added_at") or 0,
            "last_checked_at": source.get("last_checked_at") or 0,
            "last_ok": source.get("last_ok"),
            "last_found": source.get("last_found") or 0,
            "last_error": source.get("last_error") or "",
        })

    return {
        "total_configured": len(rows),
        "available_count": len(available),
        "unavailable_count": len(unavailable),
        "unknown_count": len(unknown),
        "available": available,
        "state": state,
        "manual": manual_rows,
        "sources": source_rows,
        "merged": merged_rows,
    }
