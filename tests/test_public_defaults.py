"""Public-release P0: no bundled site addresses, no turnkey PoW solving.

These are the boundaries that make the project safe to publish: the user
decides which site (if any) to connect to, and decides whether to answer a
browser challenge. Existing config.json values still override every default.
"""

import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from starebook import addresses, config, service, session, web


def test_public_defaults_ship_no_site_addresses():
    d = config.DEFAULT_CONFIG
    assert d["selected"] == ""
    assert d["pool"] == []
    assert d["sources"] == []
    assert d["auto_switch"] is False
    assert d["allow_pow"] is True
    blob = json.dumps(d, ensure_ascii=False).lower()
    for marker in ("z-lib", "zlibrary", "githubusercontent", "awesome-zlibrary"):
        assert marker not in blob, marker


def test_user_config_still_wins_over_public_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(
        json.dumps({"selected": "https://a.test", "allow_pow": True}),
        encoding="utf-8",
    )
    cfg = config.load_config()
    assert cfg["selected"] == "https://a.test"
    assert cfg["allow_pow"] is True


def _challenge_session(monkeypatch):
    """A fake curl_cffi session whose homepage is a browser challenge."""
    response = MagicMock()
    response.text = "<html><body>Checking your browser before accessing</body></html>"
    fake_session = MagicMock()
    fake_session.get.return_value = response
    monkeypatch.setattr(session.cffi_requests, "Session", lambda **kw: fake_session)
    monkeypatch.setattr(session.challenge, "is_challenge", lambda html: True)
    monkeypatch.setattr(
        session.challenge, "parse_challenge",
        lambda html: {"cookie_name": "c_token", "challenge": "ABCDEF"},
    )
    solve = MagicMock(return_value="ABCDEF123")
    monkeypatch.setattr(session.challenge, "solve_pow", solve)
    session.invalidate()
    return solve, fake_session


def test_pow_is_solved_by_default(monkeypatch):
    solve, fake_session = _challenge_session(monkeypatch)
    got = session.get_unlocked_session("https://a.test", {"timeout": 15})
    assert got is fake_session
    solve.assert_called_once()


def test_pow_can_be_switched_off(monkeypatch):
    solve, _ = _challenge_session(monkeypatch)
    got = session.get_unlocked_session(
        "https://a.test", {"timeout": 15, "allow_pow": False}
    )
    assert got is None
    solve.assert_not_called()


def test_address_probe_honours_an_explicit_opt_out(monkeypatch):
    monkeypatch.setattr(
        addresses, "load_config",
        lambda: {"selected": "https://a.test", "allow_pow": False, "timeout": 15},
    )
    response = MagicMock(status_code=200, text="Checking your browser")
    monkeypatch.setattr(addresses.cffi_requests, "get", lambda *a, **kw: response)
    monkeypatch.setattr(addresses.challenge, "is_challenge", lambda html: True)
    unlock = MagicMock(return_value=None)
    monkeypatch.setattr(addresses.challenge, "unlock", unlock)
    out = addresses.probe("https://a.test")
    unlock.assert_not_called()
    assert out["ok"] is False
    assert "浏览器验证" in out["note"]


def test_check_new_without_address_never_touches_network(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("network touched without an address")

    monkeypatch.setattr(service, "fetch_page", boom)
    out = service.check_new({"selected": ""})
    assert out["ok"] is False
    assert "尚未配置站点地址" in out["errors"][0]


def test_build_digest_without_address_returns_clean_empty_pool(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("network touched without an address")

    monkeypatch.setattr(service, "fetch_page", boom)
    monkeypatch.setattr(service, "_last_good", lambda: None)
    out = service.build_digest({"selected": ""}, force=True)
    assert out["books"] == []
    assert "尚未配置站点地址" in out["errors"][0]


def test_empty_address_state_is_actionable(monkeypatch):
    monkeypatch.setattr(web, "load_config", lambda: {"selected": ""})
    response = TestClient(web.app).get("/")
    assert response.status_code == 200
    assert "尚未配置地址" in response.text
    assert "__SELECTED_HREF__" not in response.text
    assert "__SELECTED_TEXT__" not in response.text
