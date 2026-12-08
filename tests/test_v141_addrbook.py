"""v1.4.1 address book: standardisation, merge, reconciliation, availability.

The rules here are the ones a user feels immediately: adding the same list page
twice must not create two rows, a failed update must not erase addresses, and
"never checked" must not be reported as "everything is dead".
"""

from __future__ import annotations

from starebook import addrbook


def _cfg(**kw) -> dict:
    base = {
        "config_version": 3,
        "selected": "",
        "pool": [],
        "sources": [],
        "auto_switch": False,
    }
    base.update(kw)
    return base


def _source(cfg, url="https://lists.test/README.md") -> dict:
    return addrbook.add_sources(cfg, [url])["added"][0]


def test_normalize_list_url_collapses_noise():
    assert addrbook.normalize_list_url("http://Example.com/list/") == "http://example.com/list"
    assert addrbook.normalize_list_url("https://example.com/list#top") == "https://example.com/list"
    assert (
        addrbook.normalize_list_url("https://example.com/list?utm_source=x&b=2&a=1")
        == "https://example.com/list?a=1&b=2"
    )
    assert addrbook.normalize_list_url("https://example.com/") == "https://example.com"
    assert addrbook.normalize_list_url("https://example.com:443/x") == "https://example.com/x"
    # http and https stay distinct: they may serve different content.
    assert addrbook.normalize_list_url("http://example.com/x") != addrbook.normalize_list_url(
        "https://example.com/x"
    )


def test_normalize_list_url_rejects_non_http():
    for bad in ("", "example.com/list", "ftp://example.com/x"):
        try:
            addrbook.normalize_list_url(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} should be rejected")


def test_upgrade_v2_config_never_drops_an_address():
    cfg = {
        "config_version": 2,
        "pool": [
            {"url": "https://a.test", "note": "手动添加"},
            {"url": "https://b.test/", "note": "自动发现"},
        ],
        "sources": ["https://lists.test/README.md"],
    }
    assert addrbook.upgrade_config(cfg) is True
    assert [row["url"] for row in cfg["pool"]] == ["https://a.test", "https://b.test"]
    # The old "auto discovered" origin is not recoverable; the address is kept
    # and simply becomes owned by the user.
    assert cfg["pool"][1]["note"] == addrbook.NOTE_MIGRATED
    assert isinstance(cfg["sources"][0], dict)
    assert cfg["sources"][0]["addresses"] == []
    assert cfg["sources"][0]["last_ok"] is None
    # Idempotent: a second pass changes nothing.
    assert addrbook.upgrade_config(cfg) is False


def test_merge_keeps_every_origin_and_dedupes():
    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"}])
    first = _source(cfg)
    second = _source(cfg, "https://lists.test/two")
    addrbook.apply_update(cfg, first["id"], {"ok": True, "addresses": ["https://a.test", "https://c.test"]})
    addrbook.apply_update(cfg, second["id"], {"ok": True, "addresses": ["https://c.test"]})
    rows = {row["url"]: row for row in addrbook.merged(cfg)}
    assert rows["https://a.test"]["origins"] == ["manual", first["id"]]
    assert sorted(rows["https://c.test"]["origins"]) == sorted([first["id"], second["id"]])


def test_add_manual_batch_reports_added_duplicates_and_invalid():
    cfg = _cfg()
    outcome = addrbook.add_manual(cfg, ["https://a.test/book/1", "https://a.test", "abc"])
    assert outcome["added"] == ["https://a.test"]
    assert outcome["duplicates"] == ["https://a.test"]
    assert outcome["invalid"] == ["abc"]
    assert len(cfg["pool"]) == 1


def test_adding_a_deleted_leftover_by_hand_promotes_it_to_manual():
    cfg = _cfg(pool=[{"url": "https://a.test", "note": addrbook.NOTE_DELETED}])
    outcome = addrbook.add_manual(cfg, ["https://a.test"])
    assert outcome["added"] == ["https://a.test"]
    assert cfg["pool"][0]["note"] == addrbook.NOTE_MANUAL
    assert addrbook.merged(cfg)[0]["origins"] == ["manual"]


def test_removing_manual_keeps_the_address_if_a_list_page_provides_it():
    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"}], selected="https://a.test")
    source = _source(cfg)
    addrbook.apply_update(cfg, source["id"], {"ok": True, "addresses": ["https://a.test"]})

    outcome = addrbook.remove_manual(cfg, "https://a.test")
    assert outcome == {"removed": True, "still_in_pool": True}
    assert cfg["selected"] == "https://a.test"      # still switchable
    assert addrbook.merged(cfg)[0]["origins"] == [source["id"]]


def test_removing_the_only_source_of_the_current_address_clears_it():
    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"}], selected="https://a.test")
    addrbook.remove_manual(cfg, "https://a.test")
    assert cfg["selected"] == ""


def test_add_sources_treats_equivalent_urls_as_one_entry():
    cfg = _cfg()
    outcome = addrbook.add_sources(cfg, [
        "https://lists.test/README.md",
        "https://lists.test/README.md?utm_source=x",
        "https://LISTS.test/README.md/",
    ])
    assert len(outcome["added"]) == 1
    assert len(outcome["duplicates"]) == 2
    assert len(cfg["sources"]) == 1


def test_patch_source_rejects_a_collision_but_keeps_addresses():
    cfg = _cfg()
    first = _source(cfg)["id"]
    _source(cfg, "https://lists.test/two")
    addrbook.apply_update(cfg, first, {"ok": True, "addresses": ["https://a.test"]})

    clash = addrbook.patch_source(cfg, first, url="https://lists.test/two")
    assert clash["ok"] is False
    ok = addrbook.patch_source(cfg, first, url="https://lists.test/moved", title="新列表")
    assert ok["ok"] is True
    assert ok["source"]["title"] == "新列表"
    assert ok["source"]["addresses"] == ["https://a.test"]


def test_delete_source_keeps_its_addresses_as_leftovers():
    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"}], selected="https://b.test")
    sid = _source(cfg)["id"]
    addrbook.apply_update(cfg, sid, {"ok": True, "addresses": ["https://a.test", "https://b.test"]})

    outcome = addrbook.delete_source(cfg, sid)
    assert outcome == {"ok": True, "kept": 1}          # a.test was already manual
    assert cfg["sources"] == []
    rows = {row["url"]: row for row in addrbook.merged(cfg)}
    assert rows["https://a.test"]["origins"] == ["manual"]
    assert rows["https://b.test"]["origins"] == ["deleted"]
    assert cfg["selected"] == "https://b.test"         # still in the pool


def test_update_reconciles_added_removed_and_kept():
    cfg = _cfg(pool=[{"url": "https://keep.test", "note": "手动添加"}])
    sid = _source(cfg)["id"]
    addrbook.apply_update(cfg, sid, {"ok": True, "addresses": ["https://b.test", "https://c.test"]})

    outcome = addrbook.apply_update(
        cfg, sid, {"ok": True, "addresses": ["https://b.test", "https://e.test", "https://keep.test"]}
    )
    assert outcome["ok"] is True
    assert outcome["added"] == ["https://e.test"]
    assert outcome["removed"] == ["https://c.test"]
    assert outcome["found"] == 3
    assert outcome["kept"] == 2
    # The page no longer lists keep.test, but it is manual: it stays in the pool.
    assert "https://keep.test" in addrbook.merged_urls(cfg)
    assert addrbook.find_source(cfg, sid)["addresses"] == [
        "https://b.test", "https://e.test", "https://keep.test"
    ]


def test_update_failure_keeps_every_address():
    cfg = _cfg()
    sid = _source(cfg)["id"]
    addrbook.apply_update(cfg, sid, {"ok": True, "addresses": ["https://a.test", "https://b.test"]})

    outcome = addrbook.apply_update(cfg, sid, {"ok": False, "addresses": [], "error": "连接超时"})
    assert outcome["ok"] is False
    assert outcome["kept"] == 2
    assert addrbook.find_source(cfg, sid)["last_error"] == "连接超时"
    assert addrbook.find_source(cfg, sid)["last_ok"] is False
    assert len(addrbook.find_source(cfg, sid)["addresses"]) == 2


def test_empty_page_counts_as_failure_not_as_deletion():
    cfg = _cfg()
    sid = _source(cfg)["id"]
    addrbook.apply_update(cfg, sid, {"ok": True, "addresses": ["https://a.test"]})
    outcome = addrbook.apply_update(cfg, sid, {"ok": True, "addresses": []})
    assert outcome["ok"] is False
    assert len(addrbook.find_source(cfg, sid)["addresses"]) == 1


def test_shared_address_survives_one_page_dropping_it():
    cfg = _cfg()
    first = _source(cfg)["id"]
    second = _source(cfg, "https://lists.test/two")["id"]
    addrbook.apply_update(cfg, first, {"ok": True, "addresses": ["https://shared.test"]})
    addrbook.apply_update(cfg, second, {"ok": True, "addresses": ["https://shared.test"]})

    outcome = addrbook.apply_update(cfg, first, {"ok": True, "addresses": ["https://other.test"]})
    assert outcome["removed"] == []
    assert "https://shared.test" in addrbook.merged_urls(cfg)


def test_source_never_lists_its_own_url():
    cfg = _cfg()
    source = _source(cfg)
    addrbook.apply_update(
        cfg, source["id"],
        {"ok": True, "addresses": [source["url"], "https://a.test"]},
    )
    assert addrbook.find_source(cfg, source["id"])["addresses"] == ["https://a.test"]


def test_states_cover_empty_unknown_dead_single_and_multiple():
    empty = addrbook.summarize(_cfg(), [])
    assert empty["state"] == addrbook.STATE_EMPTY

    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"},
                     {"url": "https://b.test", "note": "手动添加"}])
    assert addrbook.summarize(cfg, [])["state"] == addrbook.STATE_UNKNOWN

    dead = [{"url": "https://a.test", "ok": 0, "note": "连接超时"},
            {"url": "https://b.test", "ok": 0, "note": "连接超时"}]
    assert addrbook.summarize(cfg, dead)["state"] == addrbook.STATE_NONE_AVAILABLE

    single = addrbook.summarize(cfg, [{"url": "https://a.test", "ok": 1, "latency_ms": 9}])
    assert single["state"] == addrbook.STATE_SINGLE_AVAILABLE
    assert single["available"] == ["https://a.test"]
    assert single["unknown_count"] == 1        # never checked, not "dead"

    both = addrbook.summarize(cfg, [
        {"url": "https://a.test", "ok": 1}, {"url": "https://b.test", "ok": 1},
    ])
    assert both["state"] == addrbook.STATE_MULTI_AVAILABLE
    # Probe rows are whitelisted, never passed through wholesale.
    assert set(both["merged"][0]["probe"]) == {
        "ok", "latency_ms", "checked_at", "note", "challenge",
    }


def test_challenge_page_counts_as_usable_but_is_labelled():
    """A browser-check page is reachable: click a book and the browser passes it.

    Counting it as dead would tell the user their only address is broken while
    their browser opens the same site.
    """
    cfg = _cfg(pool=[{"url": "https://a.test", "note": "手动添加"}])
    probes = [{"url": "https://a.test", "ok": False, "challenge": True,
               "note": "浏览器验证页（站点在线，盯书机暂不代过）"}]
    summary = addrbook.summarize(cfg, probes)
    assert summary["state"] == addrbook.STATE_SINGLE_AVAILABLE
    assert summary["available"] == ["https://a.test"]
    assert summary["merged"][0]["probe"]["challenge"] is True


def test_deleting_a_list_page_address_keeps_the_reported_count_honest():
    """"发现 22 个地址" next to an empty pool sends users hunting a bug."""
    cfg = _cfg()
    sid = addrbook.add_sources(cfg, ["https://lists.test/x"])["added"][0]["id"]
    addrbook.apply_update(
        cfg, sid, {"ok": True, "addresses": ["https://a.test", "https://b.test"], "error": ""}
    )
    assert cfg["sources"][0]["last_found"] == 2

    addrbook.remove_address(cfg, "https://a.test")
    assert cfg["sources"][0]["addresses"] == ["https://b.test"]
    assert cfg["sources"][0]["last_found"] == 1
