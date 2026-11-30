"""v1.2: raising the site-wide cap (500 -> reachable pool) and keeping the
中文 view capped independently.

The 500 cap was a display limit, not a fetch limit: the 39 home pages already
hold ~1900 unique books at zero extra requests. These tests lock in the
migration and the fact that the two views no longer contradict each other.
"""

import json

from zlib_compass import config, service


def test_migrate_lifts_the_old_default_cap():
    user = {"max_books": 500}
    out, changed = config._migrate(dict(user), dict(user))
    assert changed is True
    assert out["max_books"] == config.DEFAULT_CONFIG["max_books"]
    assert out["config_version"] == 2


def test_migrate_keeps_a_cap_the_user_chose_herself():
    user = {"max_books": 800}
    out, changed = config._migrate(dict(user), dict(user))
    assert out["max_books"] == 800     # explicit choice is respected
    assert changed is True             # the version is still bumped


def test_migrate_is_idempotent():
    user = {"max_books": 2000, "config_version": 2}
    out, changed = config._migrate(dict(user), dict(user))
    assert changed is False
    assert out["max_books"] == 2000


def test_load_config_does_not_freeze_current_defaults(tmp_path, monkeypatch):
    """Migrating must not write today's new default keys into the user file."""
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"selected": "https://a.test", "max_books": 500}), encoding="utf-8"
    )
    monkeypatch.setattr(config, "CONFIG_PATH", path)

    cfg = config.load_config()
    assert cfg["max_books"] == config.DEFAULT_CONFIG["max_books"]

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["max_books"] == config.DEFAULT_CONFIG["max_books"]
    assert written["config_version"] == 2
    assert written["selected"] == "https://a.test"      # user data preserved
    assert "zh_max_classes" not in written               # defaults not frozen


def test_quota_never_exceeds_the_cap_but_still_covers_every_group():
    for cap in (500, 1900, 2000):
        quota = service.quota_for(cap, 39)
        assert quota * 39 <= cap or quota == 1


def _digest(n_chinese, base="https://a.test"):
    books = [
        {
            "book_key": f"k{i}", "title": f"书{i}", "authors": [], "format": "PDF",
            "language": "中文", "year": 2024, "size": "1 MB",
            "category": "C1", "category_id": 1, "global_id": 1000 + i,
            "cover": "", "url": f"{base}/book/k{i}/x.html",
        }
        for i in range(n_chinese)
    ]
    return {
        "base": base, "categories": [], "category_tree": [],
        "books": books, "errors": [], "parent_total": 39, "parent_covered": 1,
    }


def test_zh_view_caps_at_zh_max_books_not_at_max_books(monkeypatch):
    """The site view may hold 1900 books; the Chinese view must stay at 500."""
    pool = _digest(600)
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: {**pool, "books": []})
    monkeypatch.setattr(service.zh_channel, "cached", lambda cfg: pool)
    cfg = {"selected": "https://a.test", "max_books": 2000,
           "zh_max_books": 500, "page_size": 20}

    result = service.query_zh_books(cfg)
    assert result["total"] == 500
    assert result["view"] == "zh"


def test_site_view_can_exceed_500(monkeypatch):
    pool = _digest(900)
    monkeypatch.setattr(service, "build_digest", lambda cfg, force=False: pool)
    cfg = {"selected": "https://a.test", "max_books": 2000, "page_size": 20}
    result = service.query_books(cfg)
    assert result["total"] == 900
