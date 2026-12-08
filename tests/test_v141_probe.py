"""Probe classification: a browser-check page is not a dead mirror.

Every Z-Library mirror answers its challenge page with HTTP 503, so checking
the status code before the page body reports "HTTP 503 -- broken" for a site a
browser opens instantly. These tests pin the order of those checks.
"""

from __future__ import annotations

import types

from starebook import addresses


class _Resp:
    def __init__(self, status: int, text: str):
        self.status_code = status
        self.text = text


def _fake_client(status: int, text: str):
    return types.SimpleNamespace(
        get=lambda url, **kwargs: _Resp(status, text)
    )


def _probe(monkeypatch, status: int, text: str) -> dict:
    cfg = {"allow_pow": False, "proxy": "", "timeout": 5}
    monkeypatch.setattr(addresses, "cffi_requests", _fake_client(status, text))
    monkeypatch.setattr(addresses, "load_config", lambda: cfg)
    return addresses.probe("https://z-library.website", 5, "")


CHALLENGE = (
    "<html><head><title>Checking your browser ...</title></head>"
    "<body><script>document.cookie='_cookie_1=true'</script></body></html>"
)
NORMAL = (
    "<html><body>Z-Library <a href='/category/1'>分类</a>"
    "<div class='z-bookcard'>book</div></body></html>"
)


def test_503_challenge_page_is_reported_as_a_check_page(monkeypatch):
    result = _probe(monkeypatch, 503, CHALLENGE)
    assert result["challenge"] is True
    assert result["ok"] is False
    assert "浏览器验证" in result["note"]
    assert "503" not in result["note"]


def test_502_explains_the_backend_not_the_address(monkeypatch):
    result = _probe(monkeypatch, 502, "<html><h1>502 Bad Gateway</h1></html>")
    assert result["ok"] is False
    assert result["challenge"] is False
    assert "镜像后端异常" in result["note"]


def test_plain_503_says_throttled_not_broken(monkeypatch):
    result = _probe(monkeypatch, 503, "<html><body>Service Unavailable</body></html>")
    assert result["ok"] is False
    assert "限流或维护" in result["note"]


def test_normal_page_still_passes(monkeypatch):
    result = _probe(monkeypatch, 200, NORMAL)
    assert result["ok"] is True
    assert result["challenge"] is False


def test_challenge_flag_survives_the_probe_cache():
    """The flag must be a column, not something parsed back out of the note."""
    from starebook import addrbook, store

    store.save_probes([{
        "url": "https://a.test", "ok": False, "status": 503,
        "latency_ms": 1200, "note": "浏览器验证页（站点在线，盯书机暂不代过）",
        "challenge": True,
    }])
    cached = {p["url"]: p for p in store.list_probes()}
    assert cached["https://a.test"]["challenge"] == 1
    public = addrbook.public_probe(cached["https://a.test"])
    assert public["challenge"] is True
