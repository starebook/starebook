"""v1.4 web layer: default new-books stream, local-only first paint,
inline preview card, explicit catch-up entry point.
"""

import re

from fastapi.testclient import TestClient

from starebook import library, service, store, web, window

BASE = "https://a.test"


def _script() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", web.HTML, re.S))


def _routes() -> set[str]:
    return {getattr(r, "path", "") for r in web.app.routes}


def card(key, gid, cid=1, publisher="Pub"):
    return {
        "book_key": key, "title": key, "authors": ["Author"],
        "publisher": publisher, "format": "PDF", "language": "中文",
        "year": 2026, "size": "1 MB", "category": f"C{cid}",
        "category_id": cid, "cover": "", "global_id": gid,
        "path": f"/book/{key}/slug.html",
        "url": f"{BASE}/book/{key}/slug.html",
    }


# --- default view ----------------------------------------------------------

def test_index_ships_new_stream_as_default():
    client = TestClient(web.app)
    html = client.get("/").text
    assert 'data-mode="new"' in html
    assert re.search(r'class="mini view-tab on" data-mode="new"', html)
    # Only two peer tabs. 中文 500 is a shortcut inside 全站最新, so it lives
    # in the filter row instead of pretending to be a third equal view.
    assert 'class="ghost mini view-tab" data-mode="all"' in html
    assert 'data-mode="zh"' not in html
    assert 'id="zhQuick"' in html
    script = _script()
    assert "mode:'new'" in script
    # The three old stat rows are merged into the single #stats line.
    assert 'id="windowBatchInfo"' not in html
    assert 'id="coverage"' not in html
    assert 'id="catchupStrip"' in html
    assert 'id="windowActions"' not in html       # retired
    assert 'rewindBatch' not in html              # retired


def test_new_view_is_local_only_and_never_calls_build_digest(monkeypatch):
    library.upsert([card("a", 10), card("b", 11)], BASE, 2000.0)
    window.ensure_baseline()
    cfg = {"selected": BASE, "max_books": 2000, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": BASE}], "workers": 1}

    def boom(*a, **kw):
        raise AssertionError("first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})
    monkeypatch.setattr(service.subcat, "status", lambda: {"state": "idle"})
    result = web.view(mode="new", page=1)
    assert result["view"] == "new"
    assert result["total"] == 2
    assert result["window"]["batches"] == 1
    assert "catchup" in result and "catchup_task" in result


# --- endpoints -------------------------------------------------------------

def test_window_and_catchup_endpoints_are_registered():
    paths = _routes()
    for path in (
        "/api/window/mark-loaded", "/api/window/clear-seen",
        "/api/catchup/plan", "/api/catchup/status",
        "/api/catchup/start", "/api/catchup/cancel",
    ):
        assert path in paths
    # The two per-batch watermark endpoints are gone: 已逛 is a uid set now.
    assert "/api/window/mark-seen" not in paths
    assert "/api/window/dismiss-batch" not in paths


def test_mark_loaded_and_clear_seen_endpoints_never_delete_books():
    library.upsert([card("a", 20), card("b", 21)], BASE, 2100.0)
    window.ensure_baseline()
    before = library.count()
    # Appearing on screen does not remove a book; only 清除已逛 does.
    web.window_mark_loaded(uids="zlib:21")
    assert window.window_uids() == ["zlib:21", "zlib:20"]
    r = web.window_clear_seen()
    assert r["ok"] is True and r["cleared"] == 1 and r["remaining"] == 1
    assert library.count() == before
    assert window.window_uids() == ["zlib:20"]
    web.window_mark_loaded(uids="zlib:20")
    assert web.window_clear_seen()["cleared"] == 1
    assert window.window_uids() == []
    assert library.count() == before
    assert web.window_clear_seen(filtered=True) == {
        "ok": False, "reason": "filtered"
    }


# --- preview card / catch-up UI -------------------------------------------

def test_preview_card_has_the_five_decision_fields_and_zero_request_note():
    script = _script()
    for token in (
        "function detailRow", "function toggleDetail", "出版社", "分类",
        "去官网看详情 / 试读", "书卡素材全部来自本地书库",
        "class=\"cover-large\"", "publisher||'-'",
    ):
        assert token in script


def test_catchup_is_show_then_explicitly_started():
    script = _script()
    assert 'data-catchup="start"' in script
    assert "/api/catchup/start" in script
    assert "距上次检查 ${fmtGap(c.gap_hours)}" in script
    assert "预计补漏约" not in script
    assert "renderCatchup(d)" in script
    # No automatic start on page load.
    assert not re.search(r"load\(\);\s*api\('/api/catchup/start'", script)


def test_catchup_done_state_reports_per_class_results():
    # §2.5.3 / §3: after a catch-up the UI must report what actually happened
    # per class, and must never imply the absence gap was fully recovered.
    script = _script()
    for token in (
        "function catchupStopLabel", "function catchupDetailHtml",
        "t.state==='done'", "补漏完成", "按类明细", "知道了",
        "实际翻到", "target_pages", "stop_reason",
        'data-catchup="ack"', 'data-catchup="detail"',
        "catchupAck", "catchupDetail", "不冒充完整",
    ):
        assert token in script


def test_catchup_status_exposes_the_done_fields():
    s = web.catchup_status()
    for key in ("state", "requests", "new_books", "classes", "per_class",
                "rate_limited"):
        assert key in s


def test_api_view_and_catchup_status_serialize_over_http(monkeypatch):
    # Regression for the 500 that blanked the whole panel: catchup.status()
    # must never leak the internal threading.Event. Calling web.view() directly
    # does NOT exercise FastAPI's -> dict response serialization, so this one
    # goes through a real HTTP round trip.
    library.upsert([card("a", 90), card("b", 91)], BASE, 2200.0)
    window.ensure_baseline()
    cfg = {"selected": BASE, "max_books": 2000, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": BASE}], "workers": 1}

    def boom(*a, **kw):
        raise AssertionError("first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})

    client = TestClient(web.app)
    r = client.get("/api/view", params={"mode": "new", "page": 1})
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    assert d["view"] == "new" and d["total"] == 2
    assert "cancel" not in d["catchup_task"]
    s = client.get("/api/catchup/status")
    assert s.status_code == 200, s.text[:300]
    assert "cancel" not in s.json()


def test_batch_grouping_and_sort_are_enabled():
    script = _script()
    assert 'class="batch-row"' in script
    assert "本地收录于" in script
    # v1.4.1: sorting is enabled in every view (已逛 is a uid set, not a page
    # watermark), and each view keeps its own sort value.
    assert "$('sort').disabled = false" in script
    assert "sortByMode" in script
    for token in (
        "clearSeenBtn", "清除已逛", "window.segments",
        "未逛 ${s.remaining} 本", "新一轮", "上一轮没逛完",
        "首次收录·站点当前书架", "翻到 ${s.appeared} 本",
    ):
        assert token in script
    # The two per-batch buttons are gone.
    assert 'data-window="mark"' not in script
    assert 'data-window="dismiss"' not in script
    assert "这批不看了" not in script


def test_retired_rewind_and_temporary_cursor_are_gone():
    html, script = web.HTML, _script()
    for gone in (
        "windowActions", "rewindBatch", "window_cursor", "rewindCursor",
        "回看上一批", "本批已逛", "换一批",
    ):
        assert gone not in html, gone
        assert gone not in script, gone


def test_zh_quick_is_an_in_place_filter_not_a_view_jump():
    html, script = web.HTML, _script()
    assert 'id="zhQuick"' in html and ">只看中文<" in html
    assert "中文 500" not in html
    # Clicking toggles a language filter in the CURRENT view; it never calls
    # applyViewMode (which would jump to 全站最新).
    block = script.split("$('zhQuick').onclick=", 1)[1].split("$('books')", 1)[0]
    assert "applyViewMode" not in block
    assert "state.draftLangs.add('中文')" in block
    assert "state.draftLangs.add('繁体字')" in block
    assert "classList.toggle('on')" in block


def test_batch_operations_work_over_real_http(monkeypatch):
    # Query-parameter binding + JSON serialization only show up over a real
    # HTTP round trip; direct Python calls would not catch either.
    library.upsert([card("a", 95), card("b", 96)], BASE, 2300.0)
    window.ensure_baseline()
    cfg = {"selected": BASE, "max_books": 2000, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": BASE}], "workers": 1}

    def boom(*a, **kw):
        raise AssertionError("first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})

    client = TestClient(web.app)
    v = client.get("/api/view", params={"mode": "new", "page": 1})
    assert v.status_code == 200, v.text[:300]
    d = v.json()
    assert d["total"] == 2 and len(d["window"]["segments"]) == 1

    # The GET above already recorded the page items as "appeared" (出现即已逛).
    # mark-loaded is idempotent: replaying a uid adds nothing new.
    ml = client.post("/api/window/mark-loaded", params={"uids": "zlib:96"})
    assert ml.status_code == 200, ml.text[:300]
    assert ml.json()["ok"] is True and ml.json()["added"] == 0
    # Appearing does not remove; 清除已逛 does.
    assert client.get("/api/view", params={"mode": "new"}).json()["total"] == 2

    # Both page items were recorded as appeared by the GET, so 清除已逛 clears 2.
    x = client.post("/api/window/clear-seen", params={"filtered": "0"})
    assert x.status_code == 200, x.text[:300]
    assert x.json()["ok"] is True and x.json()["cleared"] == 2
    assert client.get("/api/view", params={"mode": "new"}).json()["total"] == 0


def test_startup_init_does_not_bump_cache_schema():
    # v1.3's cache purge/migration must never be replayed by v1.4 init.
    assert web.CACHE_SCHEMA == "4"
    assert window.INIT_KEY != "cache_schema"


def test_startup_archives_existing_books_and_new_batch_survives(monkeypatch):
    # User-approved one-time cut, exercised through the REAL startup lifespan
    # and a real HTTP round trip (direct Python calls would miss both).
    library.upsert([card("a", 40), card("b", 41)], BASE, 3000.0)
    window.ensure_baseline()
    window.ensure_seen_store()
    library.upsert([card("c", 42)], BASE, 3100.0)      # a round after upgrade
    store.set_meta("cache_schema", web.CACHE_SCHEMA)  # isolate v1.3 migration
    cfg = {"selected": BASE, "max_books": 2000, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": BASE}], "workers": 1}

    def boom(*a, **kw):
        raise AssertionError("first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})

    # Starlette only runs lifespan/startup on __enter__ -- plain TestClient
    # construction does not, which is why the other HTTP tests stay unaffected.
    with TestClient(web.app) as client:
        assert store.get_meta(window.ARCHIVE_ALL_KEY) == "1"
        r = client.get("/api/view", params={"mode": "new", "page": 1})
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["total"] == 0 and d["window"]["segments"] == []
        assert "cancel" not in d["catchup_task"]
        assert library.count() == 3                    # books never deleted

    # A batch fetched AFTER the cut appears in full, and a second boot must
    # not archive it away (marker already set).
    library.upsert([card("fresh", 43)], BASE, 3200.0)
    with TestClient(web.app) as client:
        d = client.get("/api/view", params={"mode": "new", "page": 1}).json()
        assert d["total"] == 1
        seg = d["window"]["segments"][0]
        assert seg["ts"] == 3200.0 and seg["remaining"] == 1


# --- v1.4 A: link provenance & address-switch notice ----------------------

def test_link_notice_sits_next_to_the_current_address():
    html = web.HTML
    assert 'id="linkNotice"' in html
    assert 'class="link-notice"' in html
    assert 'id="linkFallback"' not in html      # retired: it scrolled away
    # The notice lives in the ADDRESS panel, directly under the URL row:
    # before the sticky filter panel, not buried at the bottom of it. The user
    # asked for visual continuity with the address it refers to.
    assert (
        html.index('id="currentUrl"')
        < html.index('id="linkNotice"')
        < html.index('class="panel filter-panel"')
    )


def test_misleading_rotation_wording_is_replaced_by_explicit_recheck():
    script = _script()
    # v1.4 检查新书 is single-mirror: 分类补全 never rotates mirrors to fill
    # links in, so this sentence was simply false.
    assert "分类补全会在各地址轮番时逐步补齐" not in script
    assert "图书链接已更新" not in script        # switching cannot change links
    for token in (
        "function hostOf", "function renderLinkNotice", "renderLinkNotice(d)",
        "切换地址后请重新检查新书", "请重新检查新书补采",
        "不同地址的书链接互不相同，切换不自动重拉",
        "link_fallback_total",
    ):
        assert token in script


def test_switch_sets_notice_without_force_and_refresh_clears_it():
    script = _script()
    # v1.4.1 moved the switch into a helper so the same code serves the pool row
    # and the "only one usable address" notice.
    assert "state.switchNotice=url" in script
    assert "await load(false,'地址已切换')" in script   # never auto re-fetch
    assert "state.switchNotice=''" in script
    # The clear belongs to a real 检查新书 run, not to every render.
    assert re.search(
        r"async function startRefresh\(\)[\s\S]{0,200}state\.switchNotice=''",
        script,
    )
    # After closing the dialog, scroll back up so the address + the notice
    # right below it are visible together (the notice is no longer sticky).
    assert re.search(
        r"\$\('switchModal'\)\.hidden=true;\s*window\.scrollTo\(\{top:0,behavior:'smooth'\}\)",
        script,
    )


def test_preview_card_marks_each_outbound_links_real_host():
    script = _script()
    for token in (
        "function linkVia", "${linkVia(b)}", "b.link_fallback||sel",
        "出站链接来自", "当前地址", "非当前地址原生链接",
        'class="link-via',
    ):
        assert token in script


def test_fallback_provenance_is_real_over_http(monkeypatch):
    """The per-book host label is backed by real data, not a UI guess."""
    OLD, NEW = "https://old.test", "https://new.test"

    def old_card(key, gid):
        c = dict(card(key, gid))
        c["url"] = f"{OLD}/book/{key}/slug.html"
        c["path"] = f"/book/{key}/slug.html"
        return c

    library.upsert([old_card("a", 71), old_card("b", 72)], OLD, 3300.0)
    window.ensure_baseline()
    cfg = {"selected": NEW, "max_books": 2000, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": NEW}], "workers": 1}

    def boom(*a, **kw):
        raise AssertionError("first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})

    client = TestClient(web.app)
    r = client.get("/api/view", params={"mode": "new", "page": 1})
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    assert d["selected"] == NEW and d["link_fallback_total"] == 2
    for item in d["items"]:
        assert item["link_fallback"] == OLD       # mirror that supplied it
        assert item["url"].startswith(OLD)        # honest, never spliced onto NEW


def test_detail_cover_falls_back_instead_of_disappearing():
    """The CDN often has covers100 only; a derived covers600 URL 502s.

    Hiding the img on error made the detail card look like it lost the book.
    Falling back to the working thumbnail keeps the cover on screen.
    """
    script = _script()
    block = script.split("function detailRow(b){", 1)[1].split("function toggleDetail", 1)[0]
    assert "data-fallback=" in block
    assert "this.src!==this.dataset.fallback" in block
    assert "onerror=\"this.style.display='none'\"" not in block


def test_lightbox_uses_the_src_that_actually_loaded():
    script = _script()
    assert script.count("$('lightboxImg').src=img.src||img.dataset.full") == 3


def test_stats_are_one_line_with_no_explanatory_prose():
    """Coverage / window info used to repeat the same numbers in 3 places."""
    html = TestClient(web.app).get("/").text
    script = html.split("<script>", 1)[1]
    # One render, plus the in-place click counter update on that same line.
    assert script.count("$('stats').textContent=") == 2
    assert "未逛 ${d.total} 本" not in script
    assert "catBtn').title=" in script
    stats_line = [x for x in script.splitlines() if "$('stats').textContent=" in x][0]
    assert "已识别" not in stats_line
    assert "windowBatchInfo" not in stats_line


def test_first_check_uses_a_smaller_per_category_depth():
    from starebook import config

    assert config.DEFAULT_CONFIG["check_page_limit"] == 10
    assert config.DEFAULT_CONFIG["parent_page_limit"] == 50  # 全站最新 unchanged
    script = _script()


def test_check_new_passes_the_smaller_depth_to_the_parser(monkeypatch):
    """39 classes x 10 books = ~390 on first check, not 50 x 39 = 1950."""
    seen_limits = []

    def fake_fetch(url, cfg, force=False, cache_html=True):
        return "CATEGORIES" if "/categories" in url else "PAGE"

    def fake_tree(html):
        return [{"id": i, "name": f"C{i}", "children": []} for i in range(1, 40)]

    def fake_parse(html, base, category, limit=30):
        seen_limits.append(limit)
        cid = category["id"]
        base_id = cid * 1000
        return [{"book_key": f"{cid}-{i}", "title": "t",
                 "authors": [], "format": "PDF", "language": "English",
                 "year": 2024, "size": "1 MB", "category": "c",
                 "category_id": cid, "global_id": base_id + i,
                 "cover": "", "url": f"{base}/book/{cid}-{i}.html"} for i in range(limit)]

    monkeypatch.setattr(service, "fetch_page", fake_fetch)
    monkeypatch.setattr(service, "parse_category_tree", fake_tree)
    monkeypatch.setattr(service, "parse_books", fake_parse)
    monkeypatch.setattr(service, "library", service.library)
    monkeypatch.setattr(service.store, "get_cache", lambda *a, **k: None)
    monkeypatch.setattr(service.store, "set_cache", lambda *a, **k: None)

    cfg = {"selected": "https://a.test", "max_books": 2000, "workers": 2,
           "cache_minutes": 0, "check_page_limit": 10, "parent_page_limit": 50}
    result = service.check_new(cfg)

    assert seen_limits and set(seen_limits) == {10}
    assert result["new_books"] == 390


# --- v1.4.1 round 10: 排序生效 / 出现即已逛 / 只看中文 ----------------------

def test_new_mode_honors_requested_sort():
    """排序对「没看过的」真正生效 (added/published), not just cosmetically."""
    library.upsert([card("old_year", 10), card("new_year", 11)], BASE, 2400.0)
    # global_id asc -> 10 then 11; make years oppose global_id.
    with store.connect() as conn:
        conn.execute("UPDATE books SET year=CASE WHEN global_id=10 THEN 2030 ELSE 2020 END")
    window.ensure_baseline()
    cfg = {"selected": BASE, "max_books": 200, "page_size": 20, "cache_minutes": 30}
    by_added = service.query_new_books(cfg, sort="added")
    by_year = service.query_new_books(cfg, sort="published")
    assert [b["global_id"] for b in by_added["items"]] == [11, 10]
    assert [b["global_id"] for b in by_year["items"]] == [10, 11]
    assert by_added["sort"] == "added" and by_year["sort"] == "published"


def test_view_load_records_page_items_as_appeared(monkeypatch):
    """A GET of mode=new marks every returned item as appeared, no click."""
    library.upsert([card("a", 10), card("b", 11)], BASE, 2500.0)
    window.ensure_baseline()
    cfg = {"selected": BASE, "max_books": 200, "page_size": 20,
           "cache_minutes": 30, "pool": [{"url": BASE}]}

    def boom(*a, **kw):
        raise AssertionError("new first paint must not hit the network")
    monkeypatch.setattr(web, "load_config", lambda: cfg)
    monkeypatch.setattr(service, "build_digest", boom)
    monkeypatch.setattr(service.subcat, "get_map", lambda books, c: {})
    TestClient(web.app).get("/api/view", params={"mode": "new"})
    assert window.loaded_uids() == {"zlib:10", "zlib:11"}
    assert window.cleared_uids() == set()  # not removed until 清除已逛


def test_sort_value_is_kept_per_view():
    """Changing 全站最新 sort cannot反显 into 没看过的 on switch-back."""
    script = _script()
    assert "state.sortByMode[state.mode]=$('sort').value" in script
    block = script.split("function applyViewMode(mode){", 1)[1].split("$('viewTabs')", 1)[0]
    assert "state.sortByMode[mode]" in block
    assert "$('sort').value=want" in block
