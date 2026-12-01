import re

from fastapi.testclient import TestClient

from zlib_compass import web
from zlib_compass.config import load_config


def _script() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", web.HTML, re.S))


def test_first_page_has_address_and_loading_state():
    # No lifespan: this only checks the served HTML, not the SQLite startup.
    client = TestClient(web.app)
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "__SELECTED_URL__" not in html
    assert html.count(load_config()["selected"]) >= 1
    assert "正在加载书单" in html
    assert 'id="loadingStrip"' in html


def test_zh_view_poll_has_no_undeclared_reference():
    """Regression: the 中文 tab silently kept the previous view's rows.

    ``load()`` used to read ``zhMeta.partial`` without declaring ``zhMeta``.
    Only the zh view evaluated that operand (the all view short-circuits on
    ``d.view==='zh'``), so a ReferenceError aborted load() before the table
    was redrawn. load() has only try/finally, so nothing was reported.
    """
    script = _script()
    lines = script.splitlines()
    poll = next(l for l in lines if "pollZh()" in l and "d.view==='zh'" in l)
    body_before_poll = script[
        script.index("async function load(") : script.index(poll)
    ]
    for name in re.findall(r"\b([A-Za-z_$][\w$]*)\.", poll):
        if name == "d":
            continue
        assert re.search(rf"\b{re.escape(name)}\s*=", body_before_poll), (
            f"`{name}` is read by the zh poll line but never declared in load()"
        )
    # Both response objects are read defensively.
    assert "d.zh_task||{}" in script and "d.zh||{}" in script
    # The table render must come AFTER the poll line: anything that throws
    # before it leaves stale rows on screen.
    assert script.index("$('books').innerHTML") > script.index(poll)
