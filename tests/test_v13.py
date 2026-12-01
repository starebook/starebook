"""v1.3: stable book ids, immutable facts, per-mirror refs, global digest.

These lock in the design decisions made after the 2026-12-01 measurement:
the URL hash is domain-bound (old hash + new host -> 302 homepage), while
``global_id`` is shared, so local state must be keyed by a namespaced uid.
"""

import json

from zlib_compass import library, service, store, subcat, web

BASE_A = "https://a.test"
BASE_B = "https://b.test"


def card(key, gid, base, title=None, cid=1, language="中文"):
    return {
        "book_key": key, "title": title or f"Title {gid}",
        "authors": ["Author"], "format": "PDF", "language": language,
        "year": 2024, "size": "1 MB", "category": "Arts", "category_id": cid,
        "cover": "", "global_id": gid, "added_rank": 1,
        "path": f"/book/{key}/slug.html",
        "url": f"{base}/book/{key}/slug.html",
    }


# --- identity --------------------------------------------------------------

def test_uid_is_shared_across_mirrors_and_namespaced():
    a = card("AAA", 129527424, BASE_A)
    b = card("BBB", 129527424, BASE_B)
    assert library.book_uid(a) == library.book_uid(b) == "zlib:129527424"
    assert library.fingerprint(a) == library.fingerprint(b)
    # A raw parsed card has no uid yet (legacy/test fixture compatibility).
    assert library.key_of(a) == "AAA"
    library.normalize_books([a], BASE_A)
    assert library.key_of(a) == "zlib:129527424"
    # Never the raw site id alone: a future source (Anna's Archive) can add
    # its own namespace without colliding.
    assert library.book_uid(a) != "129527424"


def test_uid_without_site_id_uses_fingerprint():
    a = card("AAA", 0, BASE_A)
    assert library.book_uid(a).startswith("zlib:fp:")


# --- immutable facts + refs ------------------------------------------------

def test_upsert_adds_but_never_rewrites_existing_facts():
    assert library.upsert([card("AAA", 100, BASE_A, title="Original")], BASE_A) == 1
    assert library.upsert([card("BBB", 100, BASE_B, title="CHANGED")], BASE_B) == 0
    got = library.get_books(["zlib:100"])[0]
    assert got["title"] == "Original"          # facts do not change
    assert got["year"] == 2024
    assert set(got["refs"]) == {BASE_A, BASE_B}
    assert got["refs"][BASE_B]["hash"] == "BBB"


def test_resolve_url_uses_native_ref_and_never_splices_hash():
    library.upsert([card("AAA", 200, BASE_A)], BASE_A)
    library.upsert([card("BBB", 200, BASE_B)], BASE_B)
    got = library.get_books(["zlib:200"])[0]
    url_a, fb_a = library.resolve_url(got, BASE_A)
    url_b, fb_b = library.resolve_url(got, BASE_B)
    assert url_a.startswith(BASE_A) and "/AAA/" in url_a and fb_a is None
    assert url_b.startswith(BASE_B) and "/BBB/" in url_b and fb_b is None
    # A third mirror has no ref: fall back to a WHOLE native link, never
    # build "https://c.test/book/AAA/...".
    url_c, fb_c = library.resolve_url(got, "https://c.test")
    assert fb_c in (BASE_A, BASE_B)
    assert url_c.startswith(fb_c)


def test_legacy_cache_book_is_filed_under_its_real_host():
    # A v1.2 book has no refs; its hash belongs to A even though B is now
    # selected. Recording it under B would recreate the measured 302.
    old = card("AAA", 300, BASE_A)
    library.normalize_books([old], BASE_B)
    assert BASE_A in old["refs"]
    assert BASE_B not in old["refs"]


def test_subcategories_only_fill_null():
    library.upsert([card("AAA", 400, BASE_A)], BASE_A)
    library.set_subcategories("zlib:400", [571])
    library.set_subcategories("zlib:400", [999])
    assert library.subcategory_map()["zlib:400"] == [571]


# --- digest is a mirror-independent snapshot -------------------------------

def _patch_network(monkeypatch, calls):
    def fake_fetch(url, cfg, force=False, cache_html=True):
        calls.append(url)
        return "PAGE"

    def fake_parse(html, base, category, limit=30):
        return [card(f"k{category['id']}", 10 + category["id"], base)]

    monkeypatch.setattr(service, "fetch_page", fake_fetch)
    monkeypatch.setattr(service, "parse_books", fake_parse)
    monkeypatch.setattr(service, "parse_category_tree", lambda html: [
        {"id": 1, "name": "A", "zh": "A", "children": []},
    ])


def _cfg(base):
    return {"selected": base, "max_books": 100, "cache_minutes": 30,
            "parent_page_limit": 50, "workers": 1}


def test_digest_snapshot_stores_uids_not_book_objects(monkeypatch):
    calls = []
    _patch_network(monkeypatch, calls)
    result = service.build_digest(_cfg(BASE_A), force=True)
    assert result["books"]
    raw = store.get_cache(service._digest_key(100), 3600)
    snap = json.loads(raw)
    assert "books" not in snap
    assert snap["book_uids"] == ["zlib:11"]
    assert library.count() == 1


def test_switching_mirror_hits_the_same_snapshot_with_zero_requests(monkeypatch):
    calls = []
    _patch_network(monkeypatch, calls)
    first = service.build_digest(_cfg(BASE_A), force=True)
    assert first["books"]
    before = len(calls)
    second = service.build_digest(_cfg(BASE_B))
    assert len(calls) == before            # no re-fetch on mirror switch
    assert second["books"]
    assert second["base"] == BASE_A        # snapshot remembers its origin


def test_query_books_resolves_links_for_the_selected_mirror(monkeypatch):
    library.upsert([card("AAA", 500, BASE_A)], BASE_A)
    library.upsert([card("BBB", 500, BASE_B)], BASE_B)
    digest = {
        "base": BASE_A, "categories": [], "category_tree": [],
        "books": library.get_books(["zlib:500"]), "errors": [], "notes": [],
        "fetched_at": 0, "parent_total": 0, "parent_covered": 0,
    }
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: digest)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, cfg: {})
    monkeypatch.setattr(store, "clicked_keys", lambda: set())
    view = service.query_books(_cfg(BASE_B))
    assert view["base"] == BASE_B
    assert view["items"][0]["url"].startswith(BASE_B)
    assert view["link_fallback_total"] == 0
    assert view["zh_total"] == 1
    assert view["category_covered"] == 1


# --- select endpoint -------------------------------------------------------

def test_select_address_changes_only_outbound_domain(monkeypatch):
    store.set_cache(service._digest_key(100), "{}")
    store.set_cache("page:https://a.test/x", "cached-page")
    cfg = {"selected": BASE_A,
           "pool": [{"url": BASE_A}, {"url": BASE_B}]}
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(web, "save_config", lambda c: None)
    assert web.select_address(web.UrlPayload(url=BASE_B))["ok"] is True
    assert cfg["selected"] == BASE_B
    assert store.get_cache(service._digest_key(100), 3600) == "{}"
    assert store.get_cache("page:https://a.test/x", 3600) == "cached-page"


# --- backfill domain rotation ---------------------------------------------

def test_assign_domains_spreads_books_with_two_refs():
    books = []
    for i in range(6):
        gid = 1000 + i
        library.upsert([card(f"a{i}", gid, BASE_A)], BASE_A)
        library.upsert([card(f"b{i}", gid, BASE_B)], BASE_B)
        books.append(library.get_books([f"zlib:{gid}"])[0])
    domains = subcat._assign_domains(books, {"selected": BASE_A})
    assert set(domains) == {BASE_A, BASE_B}
    assert {b["_fetch_base"] for b in books} == {BASE_A, BASE_B}


def test_one_throttled_domain_does_not_pause_the_other():
    subcat._mark_domain_paused(BASE_A, 7200, [BASE_A, BASE_B])
    assert subcat._domain_paused(BASE_A) is True
    assert subcat._domain_paused(BASE_B) is False
    # Global breaker stays clear while at least one mirror is usable.
    assert subcat._rate_paused_until <= __import__("time").time()
