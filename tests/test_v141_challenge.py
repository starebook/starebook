"""A site that asks for a browser check must not read as a crash.

The first real run on `https://z-library.website` reported
「检查新书失败：分类页获取失败：连接异常（RuntimeError）」 -- the actionable
Chinese explanation was thrown away and only the exception class name reached
the user, and there was no way to grant the permission the message asked for.
These tests pin both halves: the text, and the switch that fixes it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from starebook import addresses, config, fetcher, service, web


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    return path


@pytest.fixture
def client(cfg_path):
    return TestClient(web.app)


@pytest.fixture(autouse=True)
def clean_refresh_state():
    service._refresh.update(
        state="idle", started_at=0.0, finished_at=0.0, books=0, new_books=0,
        errors=[], hint="", stale=False, fetched_at=0.0,
    )
    yield


def test_our_own_explanation_is_not_replaced_by_the_class_name():
    described = addresses.describe_exception(fetcher.ChallengeRequired())
    assert "浏览器验证" in described
    assert "RuntimeError" not in described


def test_a_bare_runtime_error_with_chinese_text_keeps_its_text():
    """Other internal paths raise RuntimeError with a written message too."""
    described = addresses.describe_exception(RuntimeError("站点限流：请稍后重试"))
    assert described == "站点限流：请稍后重试"


def test_http_status_from_the_fetcher_says_what_the_code_means():
    assert "513" in addresses.describe_exception(fetcher.SiteHTTPError(513))


def test_check_new_offers_the_permission_instead_of_a_dead_end(monkeypatch):
    def refuse(*_a, **_kw):
        raise fetcher.ChallengeRequired()

    monkeypatch.setattr(service, "fetch_page", refuse)
    result = service.check_new({"selected": "https://a.test", "max_books": 10})

    assert result["ok"] is False
    assert result["hint"] == "challenge"
    message = result["errors"][0]
    assert "自动通过" in message
    assert "RuntimeError" not in message


def test_refresh_status_carries_the_hint(monkeypatch):
    monkeypatch.setattr(
        service, "check_new",
        lambda cfg: {
            "ok": False, "stale": True, "new_books": 0, "pool_books": 0,
            "errors": ["需要授权"], "hint": "challenge", "fetched_at": 1.0,
        },
    )
    service._run_refresh({"selected": "https://a.test"})
    assert service.refresh_status()["hint"] == "challenge"
    assert service.refresh_status()["state"] == "failed"


def test_saving_the_permission_does_not_wipe_the_proxy(client):
    assert client.post("/api/config", json={"proxy": "http://127.0.0.1:7897"}).json()["ok"]
    client.post("/api/config", json={"allow_pow": True})

    settings = client.get("/api/settings").json()
    assert settings["allow_pow"] is True
    assert settings["proxy"] == "http://127.0.0.1:7897"


def test_saving_the_proxy_does_not_wipe_the_permission(client):
    client.post("/api/config", json={"allow_pow": True})
    client.post("/api/config", json={"proxy": "http://127.0.0.1:7897"})

    assert client.get("/api/settings").json()["allow_pow"] is True


def test_the_switch_is_on_by_default(client):
    """One「检查新书」click must be enough, so verification is automatic."""
    assert client.get("/api/settings").json()["allow_pow"] is True


def test_settings_dialog_ships_the_switch_and_the_retry_button(client):
    html = client.get("/").text
    assert 'id="allowPow"' in html
    script = html.split("<script>", 1)[1]
    assert "允许通过站点的浏览器验证" in html
    # One click from the failure notice: just retry, no second permission.
    assert "data-retry-refresh" in script
    assert "rf.state==='done'" in script
    # The dialog must show stored values rather than an empty box.
    assert "/api/settings" in script


def test_the_failure_notice_is_rendered_from_the_view_payload(client):
    """Appended once in the poll loop, any later reload erased it.

    The notice now travels in /api/view so a redraw cannot lose the only
    explanation on screen -- with the button that fixes it.
    """
    service._refresh.update(
        state="failed", errors=["需要授权"], hint="challenge",
        finished_at=1.0, books=0, new_books=0, stale=True, fetched_at=0.0,
    )
    data = client.get("/api/view?mode=new").json()
    assert data["refresh"]["state"] == "failed"
    assert data["refresh"]["hint"] == "challenge"

    script = client.get("/").text.split("<script>", 1)[1]
    block = script.split("const rf=d.refresh||{}", 1)[1].split("if(sub.state", 1)[0]
    assert "rf.state==='failed'" in block
    assert "data-retry-refresh" in block


def test_one_click_check_no_longer_needs_a_permission_click(client):
    """A failed verify offers a plain retry; no second concept to learn."""
    html = client.get("/").text
    script = html.split("<script>", 1)[1]
    assert "data-enable-pow" not in script
    assert "data-retry-refresh" in script
    assert "默认不代为通过" not in html


def test_a_successful_check_says_how_many_books_were_added(client):
    script = client.get("/").text.split("<script>", 1)[1]
    assert "本次新收录 ${rf.new_books} 本" in script
    assert "不是今天新上架" in script


def test_catchup_message_is_a_plain_promise_not_an_estimator():
    from starebook import window

    msg = window.plan_catchup({"selected": ""})["message"]
    assert msg == "本次会补回之前没翻到的书，遇到已知书就停。"
    for jargon in ("冷启动", "先验", "样本", "中位"):
        assert jargon not in msg
