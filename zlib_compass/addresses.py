from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import httpx

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # optional, but recommended for JS-challenge pages
    cffi_requests = None

from . import store
from .config import load_config, normalize_url, save_config
from .fetcher import HEADERS

MARKERS = ("Z-Library", "z-library", "电子书库", "z-bookcard", "categories")
CANDIDATE_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
ZLIB_HOST_RE = re.compile(r"z-?lib|zlibrary", re.I)
BAD_HOST_RE = re.compile(
    r"t\.me|telegram|twitter|x\.com|github|quark|pan\.|\.onion$|\.i2p$", re.I
)


def probe(
    url: str, timeout: int = 8, trust_env: bool = False, proxy: str = ""
) -> dict:
    """Check a mirror using only public static pages.

    Requests only the homepage: no /book/ page, no download endpoint, no login.
    """
    url = normalize_url(url)
    proxy_options = {"proxy": proxy} if proxy else {}
    started = time.perf_counter()
    result = {"url": url, "ok": False, "status": None, "latency_ms": None, "note": ""}
    try:
        if cffi_requests is not None:
            response = cffi_requests.get(
                url + "/", impersonate="chrome", timeout=timeout, **proxy_options
            )
            status, text = response.status_code, response.text
        else:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                trust_env=trust_env,
                headers=HEADERS,
                **proxy_options,
            ) as client:
                response = client.get(url + "/")
            status, text = response.status_code, response.text
        result["status"] = status
        result["latency_ms"] = int((time.perf_counter() - started) * 1000)
        lowered = text.lower()
        if status != 200:
            result["note"] = f"HTTP {status}"
        elif "checking your browser" in lowered:
            result["note"] = "浏览器验证页，需本机复查"
        elif not any(marker.lower() in lowered for marker in MARKERS):
            result["note"] = "页面内容不像 Z-Library"
        elif "/category/" not in text and "categories" not in lowered:
            result["note"] = "缺少分类入口"
        else:
            result["ok"] = True
            result["note"] = "正常"
    except Exception as exc:  # network errors, TLS, timeout
        result["latency_ms"] = int((time.perf_counter() - started) * 1000)
        result["note"] = type(exc).__name__
    return result


def check_all(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    urls = [item["url"] for item in cfg.get("pool", [])]
    results = []
    with ThreadPoolExecutor(max_workers=max(1, int(cfg.get("workers", 4)))) as pool:
        futures = {
            pool.submit(
                probe,
                url,
                cfg.get("timeout", 8),
                cfg.get("use_env_proxy", False),
                cfg.get("proxy", ""),
            ): url
            for url in urls
        }
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda r: (not r["ok"], r["latency_ms"] or 10**9))
    store.save_probes(results)

    if cfg.get("auto_switch", True):
        healthy = [r for r in results if r["ok"]]
        selected = cfg.get("selected")
        if healthy and not any(r["url"] == selected for r in healthy):
            cfg["selected"] = healthy[0]["url"]
            save_config(cfg)
    return results


def discover(cfg: dict | None = None) -> list[str]:
    """Read candidate domains from configured public lists, then add them to the pool."""
    cfg = cfg or load_config()
    found: set[str] = set()
    for source in cfg.get("sources", []):
        try:
            proxy = cfg.get("proxy", "")
            with httpx.Client(
                timeout=12,
                follow_redirects=True,
                trust_env=True,
                **({"proxy": proxy} if proxy else {}),
            ) as client:
                text = client.get(source).text
        except Exception:
            continue
        for raw in CANDIDATE_RE.findall(text):
            raw = raw.rstrip(".,;:!?)")
            try:
                parsed = urlparse(raw)
            except ValueError:
                continue
            host = parsed.netloc.lower()
            if not ZLIB_HOST_RE.search(host) or BAD_HOST_RE.search(host):
                continue
            if parsed.path.startswith("/book/"):
                continue
            found.add(f"{parsed.scheme}://{parsed.netloc}")

    known = {item["url"] for item in cfg.get("pool", [])}
    added = sorted(found - known)
    for url in added:
        cfg.setdefault("pool", []).append({"url": url, "note": "自动发现"})
    if added:
        save_config(cfg)
    return added
