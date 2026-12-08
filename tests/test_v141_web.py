"""v1.4.1 HTTP surface for the address book.

Every test here goes through TestClient, i.e. a real request/response round
trip: the v1.4 status endpoint once returned a non-serialisable object and the
panel went blank while the pure functions still passed.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from starebook import addresses, config, store, web


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    return path


@pytest.fixture
def client(cfg_path):
    return TestClient(web.app)


def _book(client) -> dict:
    response = client.get("/api/address-book")
    assert response.status_code == 200
    return response.json()["address_book"]


def test_empty_install_offers_onboarding_and_no_false_alarm(client):
    data = client.get("/api/view?mode=new").json()
    book = data["address_book"]
    assert book["state"] == "EMPTY"
    assert book["total_configured"] == 0
    assert book["show_onboarding"] is True
    assert data["pool"] == []


def test_batch_add_normalises_and_turns_unknown_not_dead(client):
    response = client.post(
        "/api/address",
        json={"urls": ["https://a.test/book/1", "https://b.test", "nope"]},
    )
    body = response.json()
    assert body["added"] == ["https://a.test", "https://b.test"]
    assert body["invalid"] == ["nope"]

    data = client.get("/api/view?mode=new").json()
    book = data["address_book"]
    assert book["total_configured"] == 2
    # Added but never checked: must NOT read as "everything is dead".
    assert book["state"] == "UNKNOWN"
    assert book["unknown_count"] == 2
    assert book["show_onboarding"] is False
    assert book["merged"][0] == {
        "url": "https://a.test", "origins": ["manual"], "probe": None
    }
    assert data["pool"] == ["https://a.test", "https://b.test"]
    # The first address the user ever adds becomes current: leaving the header
    # at "not configured" right after a save reads as "my input was lost".
    assert book["selected"] == "https://a.test"


def test_only_the_first_address_becomes_current(client):
    client.post("/api/address", json={"url": "https://a.test"})
    client.post("/api/address", json={"url": "https://b.test"})
    assert _book(client)["selected"] == "https://a.test"


def test_duplicate_batch_add_is_reported_not_silently_ignored(client):
    client.post("/api/address", json={"url": "https://a.test"})
    body = client.post("/api/address", json={"urls": ["https://a.test", "https://a.test"]}).json()
    assert body["added"] == []
    assert body["duplicates"] == ["https://a.test", "https://a.test"]
    assert _book(client)["total_configured"] == 1


def test_source_add_update_and_origin_merge(client, monkeypatch):
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": True, "addresses": ["https://c.test", "https://d.test"],
                               "error": ""},
    )
    client.post("/api/address", json={"url": "https://c.test"})
    added = client.post("/api/sources", json={"urls": ["https://lists.test/README.md"]}).json()
    sid = added["added"][0]["id"]

    outcome = client.post(f"/api/sources/{sid}/update").json()
    assert outcome["ok"] is True
    assert outcome["found"] == 2
    # c.test was already manual: it is not "news" to the user.
    assert outcome["added"] == ["https://d.test"]

    book = _book(client)
    rows = {row["url"]: row for row in book["merged"]}
    assert sorted(rows["https://c.test"]["origins"]) == sorted(["manual", sid])
    assert book["sources"][0]["address_count"] == 2
    assert book["sources"][0]["last_ok"] is True


def test_adding_the_same_list_page_twice_does_not_create_a_second_row(client):
    first = client.post("/api/sources", json={"urls": ["https://lists.test/README.md"]}).json()
    second = client.post(
        "/api/sources", json={"urls": ["https://lists.test/README.md?utm_source=x"]}
    ).json()
    assert second["added"] == []
    assert second["duplicates"] == [first["added"][0]["id"]]
    assert len(_book(client)["sources"]) == 1


def test_failed_update_keeps_the_previous_addresses(client, monkeypatch):
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": True, "addresses": ["https://a.test"], "error": ""},
    )
    sid = client.post("/api/sources", json={"urls": ["https://lists.test/x"]}).json()["added"][0]["id"]
    client.post(f"/api/sources/{sid}/update")

    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": False, "addresses": [], "error": "连接超时（网络慢或地址不可达）"},
    )
    outcome = client.post(f"/api/sources/{sid}/update").json()
    assert outcome["ok"] is False
    assert outcome["kept"] == 1

    book = _book(client)
    assert book["total_configured"] == 1
    assert book["sources"][0]["last_error"].startswith("连接超时")
    assert book["sources"][0]["last_ok"] is False


def test_deleting_a_list_page_keeps_its_addresses(client, monkeypatch):
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": True, "addresses": ["https://a.test", "https://b.test"],
                               "error": ""},
    )
    sid = client.post("/api/sources", json={"urls": ["https://lists.test/x"]}).json()["added"][0]["id"]
    client.post(f"/api/sources/{sid}/update")

    outcome = client.delete(f"/api/sources/{sid}").json()
    assert outcome == {"ok": True, "kept": 2}
    book = _book(client)
    assert book["sources"] == []
    assert book["total_configured"] == 2
    assert all(row["origins"] == ["deleted"] for row in book["merged"])


def test_removing_an_address_drops_every_origin(client, monkeypatch):
    """The pool row has one delete button, so it must remove the row.

    Keeping a list-page claim behind would make the row reappear on the next
    update and the delete look broken.
    """
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": True, "addresses": ["https://a.test"], "error": ""},
    )
    client.post("/api/address", json={"url": "https://a.test"})
    sid = client.post("/api/sources", json={"urls": ["https://lists.test/x"]}).json()["added"][0]["id"]
    client.post(f"/api/sources/{sid}/update")

    outcome = client.post("/api/address/remove", json={"url": "https://a.test"}).json()
    assert outcome["ok"] is True
    assert outcome["from_pool"] is True
    assert outcome["from_sources"] == [sid]
    rows = {row["url"]: row for row in _book(client)["merged"]}
    assert "https://a.test" not in rows
    # The list page keeps working; it simply has one address fewer until the
    # next update, which will add it back -- by design.
    sources = {s["id"]: s for s in _book(client)["sources"]}
    assert sources[sid]["address_count"] == 0


def test_removing_only_the_manual_claim_keeps_the_list_page_origin(client, monkeypatch):
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": True, "addresses": ["https://a.test"], "error": ""},
    )
    client.post("/api/address", json={"url": "https://a.test"})
    sid = client.post("/api/sources", json={"urls": ["https://lists.test/x"]}).json()["added"][0]["id"]
    client.post(f"/api/sources/{sid}/update")

    outcome = client.post("/api/address/remove-manual", json={"url": "https://a.test"}).json()
    assert outcome == {"ok": True, "removed": True, "still_in_pool": True}
    rows = {row["url"]: row for row in _book(client)["merged"]}
    assert rows["https://a.test"]["origins"] == [sid]


def test_select_refuses_an_address_outside_the_pool(client):
    client.post("/api/address", json={"url": "https://a.test"})
    bad = client.post("/api/select", json={"url": "https://elsewhere.test"}).json()
    assert bad["ok"] is False
    good = client.post("/api/select", json={"url": "https://a.test"}).json()
    assert good["ok"] is True
    assert _book(client)["selected"] == "https://a.test"


def test_single_available_state_comes_from_the_probe_cache(client):
    client.post("/api/address", json={"urls": ["https://a.test", "https://b.test"]})
    store.save_probes([
        {"url": "https://a.test", "ok": True, "status": 200, "latency_ms": 42, "note": "正常"},
    ])
    book = _book(client)
    assert book["state"] == "SINGLE_AVAILABLE"
    assert book["available_count"] == 1
    assert book["unknown_count"] == 1
    assert book["merged"][0]["probe"]["latency_ms"] == 42


def test_view_keeps_the_selected_address_in_the_merged_pool(client):
    client.post("/api/address", json={"urls": ["https://a.test", "https://b.test"]})
    client.post("/api/select", json={"url": "https://b.test"})
    data = client.get("/api/view?mode=new").json()
    assert data["selected"] == "https://b.test"
    assert data["address_book"]["selected"] == "https://b.test"


def test_v2_config_is_migrated_to_v3_on_first_load(client, cfg_path):
    cfg_path.write_text(json.dumps({
        "config_version": 2,
        "selected": "https://a.test",
        "pool": [{"url": "https://a.test", "note": "手动添加"},
                 {"url": "https://b.test", "note": "自动发现"}],
        "sources": ["https://lists.test/README.md"],
    }), encoding="utf-8")

    book = _book(client)
    assert book["total_configured"] == 2
    assert book["sources"][0]["url"] == "https://lists.test/README.md"

    written = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert written["config_version"] == 3
    # The old flat source turned into an object; nothing was dropped.
    assert isinstance(written["sources"][0], dict)
    assert [row["url"] for row in written["pool"]] == ["https://a.test", "https://b.test"]


def test_onboarding_hides_the_address_row(client):
    """One entrance per action: the card owns "add", so the row is not shown."""
    html = client.get("/").text
    assert 'id="addrPanel"' in html
    script = html.split("<script>", 1)[1]
    assert "$('addrPanel').hidden=on" in script


def test_pool_rows_offer_delete_and_the_duplicate_manual_list_is_gone(client):
    client.post("/api/address", json={"urls": ["https://a.test"]})
    html = client.get("/").text
    script = html.split("<script>", 1)[1]
    assert "data-del-url=" in script
    # The manual list duplicated exactly what the pool already showed.
    assert "manualList" not in script
    assert "data-del-manual" not in script


def test_adding_never_starts_a_probe(client):
    """Add is a write, not a check: probing here duplicated a later manual run."""
    html = client.get("/").text
    script = html.split("<script>", 1)[1]
    block = script.split("$('obSaveAddr').onclick", 1)[1].split("$('obSaveSources')", 1)[0]
    assert "startCheck" not in block
    assert "reloadAll()" in block
    # A list page is read once on add, and that read must show progress: with a
    # bare await the dialog looks frozen for the seconds github takes.
    lp = script.split("async function addListPages", 1)[1].split("$('sourceAdd')", 1)[0]
    assert "读取中…" in lp
    assert "btn.disabled=true" in lp


def test_deleting_the_active_address_prefers_a_usable_one(client):
    """Re-pointing at whatever is first can land on a dead mirror."""
    client.post("/api/address", json={"urls": ["https://a.test", "https://b.test"]})
    store.save_probes([
        {"url": "https://a.test", "ok": True, "latency_ms": 30, "note": "正常"},
        {"url": "https://b.test", "ok": False, "latency_ms": 900, "note": "连接超时"},
    ])
    assert _book(client)["selected"] == "https://a.test"

    client.post("/api/address/remove", json={"url": "https://a.test"})
    # Only b.test is left, so it wins by default -- but the healthy one is
    # preferred whenever there is a choice.
    assert _book(client)["selected"] == "https://b.test"

    client.post("/api/address", json={"urls": ["https://c.test"]})
    store.save_probes([{"url": "https://c.test", "ok": True, "latency_ms": 20, "note": "正常"}])
    client.post("/api/address/remove", json={"url": "https://b.test"})
    assert _book(client)["selected"] == "https://c.test"


def test_a_list_page_that_yields_nothing_still_shows_the_first_run_card(client, monkeypatch):
    """Empty table + configured page reads as "my books vanished".

    With no address to switch to there is nothing to browse, so the card must
    come back even though a list page is still configured.
    """
    monkeypatch.setattr(
        addresses, "fetch_list",
        lambda url, cfg=None: {"ok": False, "addresses": [], "error": "HTTP 404"},
    )
    sid = client.post("/api/sources", json={"urls": ["https://lists.test/x"]}).json()["added"][0]["id"]
    client.post(f"/api/sources/{sid}/update")
    data = client.get("/api/view?mode=new").json()
    assert data["address_book"]["total_configured"] == 0
    assert data["address_book"]["show_onboarding"] is True
    assert client.get("/").text.count('id="obSrcNote"') == 1


def test_deleting_the_last_address_leaves_nothing_and_closes_the_dialog(client):
    client.post("/api/address", json={"urls": ["https://a.test"]})
    assert client.post("/api/address/remove", json={"url": "https://a.test"}).json()["ok"]
    data = client.get("/api/view?mode=new").json()
    assert data["address_book"]["total_configured"] == 0
    assert data["address_book"]["show_onboarding"] is True
    script = client.get("/").text.split("<script>", 1)[1]
    assert "if(after&&after.total_configured===0)$('switchModal').hidden=true" in script


def test_status_notice_carries_no_buttons(client):
    """The address row above already has both actions; repeating them here made
    the user choose between two identical doors."""
    html = client.get("/").text
    script = html.split("<script>", 1)[1]
    tip = script.split("function renderAddrTip", 1)[1].split("function renderOnboard", 1)[0]
    assert "<button" not in tip
    assert "尚未检查地址可用性" in tip
    assert "当前没有可用地址" in tip


def test_list_pages_are_not_echoed_below_the_pool(client):
    """Every parsed address is already a pool row with its origin labelled."""
    html = client.get("/").text
    assert 'id="sourceList"' not in html
    script = html.split("<script>", 1)[1]
    assert "data-src-update" not in script
    assert "data-src-del" not in script
    assert "id=\"srcLine\"" in html or "id='srcLine'" in html or "srcLine" in html


def test_challenge_badge_says_usable_not_the_mechanism(client):
    """The user asked "pass or fail"; naming the mechanism answered neither."""
    script = client.get("/").text.split("<script>", 1)[1]
    assert "可用（需浏览器验证）" in script
