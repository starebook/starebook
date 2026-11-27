from fastapi.testclient import TestClient

from zlib_compass import web
from zlib_compass.config import load_config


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
