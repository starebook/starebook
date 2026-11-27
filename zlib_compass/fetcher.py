from __future__ import annotations

import json

import httpx

from . import store

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def make_client(cfg: dict) -> httpx.Client:
    return httpx.Client(
        timeout=cfg.get("timeout", 8),
        follow_redirects=True,
        trust_env=bool(cfg.get("use_env_proxy", False)),
        headers=HEADERS,
    )


def fetch_page(url: str, cfg: dict, force: bool = False) -> str:
    """Fetch a public HTML page with local cache; never touches book/download URLs."""
    cache_key = f"page:{url}"
    ttl = float(cfg.get("cache_minutes", 30)) * 60
    if not force:
        cached = store.get_cache(cache_key, ttl)
        if cached is not None:
            return cached
    with make_client(cfg) as client:
        response = client.get(url)
        response.raise_for_status()
        html = response.text
    store.set_cache(cache_key, html)
    return html


def fetch_json(url: str, cfg: dict) -> object:
    with make_client(cfg) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.json()


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)
