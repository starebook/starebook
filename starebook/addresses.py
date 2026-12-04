from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse

import httpx

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # optional, but recommended for JS-challenge pages
    cffi_requests = None

from . import store, challenge
from .config import load_config, normalize_url, save_config
from .fetcher import HEADERS, request_timeout
from .netenv import (
    effective_proxy,
    env_proxies,
    open_ports,
    system_proxy,
)

MARKERS = ("Z-Library", "z-library", "电子书库", "z-bookcard", "categories")
CANDIDATE_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
ZLIB_HOST_RE = re.compile(r"z-?lib|zlibrary", re.I)
BAD_HOST_RE = re.compile(
    r"t\.me|telegram|twitter|x\.com|github|quark|pan\.|\.onion$|\.i2p$", re.I
)
CHALLENGE_MARKERS = ("checking your browser", "just a moment", "cf-browser-verification")


def describe_exception(exc: Exception) -> str:
    """Turn raw client exceptions into short Chinese explanations for the UI."""
    name = type(exc).__name__
    text = str(exc).lower()
    if name == "RateLimited":
        # Already a complete Chinese sentence written by the fetcher.
        return str(exc)
    if name in ("TimeoutException", "ReadTimeout", "ConnectTimeout", "Timeout"):
        return "连接超时（网络慢或地址不可达）"
    if name in ("SSLError", "SSLCertVerificationError", "SSLWantReadError",
                "SSLHandshakeError", "SSLV3AlertCertificateExpired"):
        return "加密连接失败（SSL 证书异常，可能代理劫持）"
    if name in ("ProxyError", "ProxyConnectionError"):
        return "代理不通（请检查本地代理设置）"
    if name in ("ConnectError", "ConnectionError", "NetworkError", "RemoteDisconnected"):
        return "网络不通（连接失败）"
    if name in ("RemoteProtocolError", "ProtocolError", "BadStatusLine"):
        return "服务器提前断开连接"
    if name in ("TooManyRedirects",):
        return "跳转过多（地址配置异常）"
    if name in ("DecodingError", "ChunkedEncodingError", "ContentDecodingError"):
        return "响应内容异常"
    if "ssl" in text or "certificate" in text:
        return "加密连接失败（SSL 证书异常）"
    if "proxy" in text:
        return "代理不通（请检查本地代理设置）"
    if "timed out" in text or "timeout" in text:
        return "连接超时（网络慢或地址不可达）"
    if "connection" in text or "connect" in text:
        return "网络不通（连接失败）"
    return f"连接异常（{name}）"


def probe(url: str, timeout: float | None = None, proxy: str | None = None) -> dict:
    """Check a mirror using only public static pages.

    Requests only the homepage: no /book/, no download endpoint, no login, and
    no /categories. Connectivity and book-list availability are different
    things: a mirror may be reachable while its category pages fail. Book
    fetching errors are reported separately in the panel.
    When proxy is None it is resolved automatically from config/env/system.
    """
    url = normalize_url(url)
    cfg = load_config()
    timeout = timeout if timeout is not None else request_timeout(cfg)
    chosen_proxy = effective_proxy(cfg) if proxy is None else proxy
    proxy_options = {"proxy": chosen_proxy} if chosen_proxy else {}
    target = url + "/"
    started = time.perf_counter()
    result = {"url": url, "ok": False, "status": None, "latency_ms": None, "note": ""}
    try:
        if cffi_requests is not None:
            response = cffi_requests.get(
                target, impersonate="chrome", timeout=timeout, **proxy_options
            )
            # Auto-solving the browser challenge is opt-in (default off).
            # Without it we keep the challenge page so the result honestly
            # reads "浏览器验证页，需本机复查".
            if challenge.is_challenge(response.text) and cfg.get("allow_pow", False):
                unlocked = challenge.unlock(
                    target, proxy=chosen_proxy, timeout=int(timeout) + 10
                )
                if unlocked is not None:
                    response = unlocked
            status, text = response.status_code, response.text
        else:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                trust_env=False,
                headers=HEADERS,
                **proxy_options,
            ) as client:
                response = client.get(target)
            status, text = response.status_code, response.text
        result["status"] = status
        result["latency_ms"] = int((time.perf_counter() - started) * 1000)
        lowered = text.lower()
        if status != 200:
            result["note"] = f"HTTP {status}"
        elif any(marker in lowered for marker in CHALLENGE_MARKERS):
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
        result["note"] = describe_exception(exc)
    return result


def check_all(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    urls = [item["url"] for item in cfg.get("pool", [])]
    results = []
    with ThreadPoolExecutor(max_workers=max(1, int(cfg.get("workers", 4)))) as pool:
        futures = {
            pool.submit(probe, url, request_timeout(cfg), effective_proxy(cfg)): url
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


RAW_GITHUB_RE = re.compile(
    r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$"
)


def _source_updated_at(source: str, client: httpx.Client, fallback: str = "") -> str:
    """Best-effort last-commit date for a GitHub README source."""
    match = RAW_GITHUB_RE.match(source)
    if not match:
        return ""
    owner, repo, branch, path = match.groups()
    # The commits Atom feed is public and not subject to the API rate limit.
    # raw.githubusercontent may keep an old branch name after a default-branch
    # rename, so try the other common branch as well.
    branches = [branch] + [b for b in ("main", "master") if b != branch]
    for candidate in branches:
        atom = f"https://github.com/{owner}/{repo}/commits/{candidate}/{path}.atom"
        try:
            response = client.get(atom, timeout=12)
            found = re.search(r"<updated>([^<]+)</updated>", response.text)
            if response.status_code == 200 and found:
                return found.group(1)
        except Exception:
            pass
    api = (
        f"https://api.github.com/repos/{owner}/{repo}/commits"
        f"?path={quote(path)}&per_page=1"
    )
    try:
        response = client.get(api, headers={"Accept": "application/vnd.github+json"})
        payload = response.json()
        if isinstance(payload, list) and payload:
            return payload[0]["commit"]["committer"]["date"]
    except Exception:
        pass
    # The GitHub commits API is rate-limited; the raw server's Last-Modified
    # header is a good fallback when the API is unavailable.
    if fallback:
        try:
            return parsedate_to_datetime(fallback).date().isoformat()
        except (TypeError, ValueError):
            return fallback[:10]
    return ""


def _domains_in(text: str) -> set[str]:
    found: set[str] = set()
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
    return found


def discover_detail(cfg: dict | None = None) -> dict:
    """Fetch configured public lists and report source freshness and results."""
    cfg = cfg or load_config()
    found: set[str] = set()
    sources: list[dict] = []
    proxy = effective_proxy(cfg)
    stamp = str(int(time.time()))
    with httpx.Client(
        timeout=12,
        follow_redirects=True,
        trust_env=False,
        **({"proxy": proxy} if proxy else {}),
    ) as client:
        for source in cfg.get("sources", []):
            entry: dict = {
                "url": source, "updated_at": "", "domains": 0,
                "ok": False, "error": "",
            }
            # raw.githubusercontent may cache a README for a long time. A
            # changing query string forces a fresh lookup without changing the
            # configured source itself.
            separator = "&" if "?" in source else "?"
            last_modified = ""
            try:
                response = client.get(f"{source}{separator}_={stamp}")
                response.raise_for_status()
                last_modified = response.headers.get("last-modified", "")
                domains = _domains_in(response.text)
                found.update(domains)
                entry.update(ok=True, domains=len(domains))
            except Exception as exc:
                entry["error"] = describe_exception(exc)
            entry["updated_at"] = _source_updated_at(source, client, last_modified)
            sources.append(entry)

    known = {item["url"] for item in cfg.get("pool", [])}
    added = sorted(found - known)
    for url in added:
        cfg.setdefault("pool", []).append({"url": url, "note": "自动发现"})
    if added:
        save_config(cfg)

    info = {
        "checked_at": time.time(),
        "found": len(found),
        "added": len(added),
        "sources": sources,
    }
    store.set_meta("discover_info", json.dumps(info, ensure_ascii=False))
    return {"added": added, "info": info}


def discover(cfg: dict | None = None) -> list[str]:
    """Read candidate domains from configured public lists, then add them to the pool."""
    return discover_detail(cfg)["added"]


def diagnose(cfg: dict | None = None) -> str:
    """Human-readable report to pinpoint why the tool cannot reach the site."""
    cfg = cfg or load_config()
    lines: list[str] = []
    lines.append("=== 网络诊断 ===")
    lines.append(f"当前地址: {cfg.get('selected')}")
    lines.append(f"手动代理: {cfg.get('proxy') or '(空)'}")
    env = env_proxies()
    lines.append(
        "环境变量代理: "
        + (", ".join(f"{k}={v}" for k, v in env.items()) if env else "(无)")
    )
    sys_proxy = system_proxy()
    lines.append(f"macOS 系统代理: {sys_proxy or '(无/未启用)'}")
    active = effective_proxy(cfg)
    lines.append(f"最终使用代理: {active or '(直连)'}")
    lines.append(f"超时: {request_timeout(cfg):g}s")
    ports = open_ports()
    lines.append(f"本机常见代理端口: {', '.join(map(str, ports)) if ports else '(无)'}")
    lines.append("")

    target = normalize_url(cfg.get("selected"))
    modes: list[tuple[str, str]] = [("直连", "")]
    if env:
        modes.append(("环境变量代理", env_proxy_pick_safe(env)))
    if sys_proxy and sys_proxy not in [m[1] for m in modes]:
        modes.append(("系统代理", sys_proxy))
    if active and active not in [m[1] for m in modes]:
        modes.append(("最终代理", active))

    lines.append(f"--- 测试 {target} ---")
    outcomes: list[tuple[str, bool]] = []
    for label, px in modes:
        result = probe(target, timeout=min(request_timeout(cfg), 12), proxy=px)
        outcomes.append((label, result["ok"]))
        outcome = "可用" if result["ok"] else "不可用"
        lines.append(
            f"[{label} {px or '直连'}] {outcome} "
            f"HTTP {result['status']} {result['latency_ms']}ms {result['note']}"
        )

    lines.append("")
    ok_modes = [label for label, ok in outcomes if ok]
    if ok_modes:
        lines.append("结论: 存在可用访问方式：" + "、".join(ok_modes) + "。")
        lines.append("建议: 若“直连”不可用但代理可用，请在面板“本地代理”填入对应地址后保存。")
    else:
        lines.append("结论: 所有方式均失败。可能原因：站点要求 JS 挑战、当前镜像已失效、或代理未正确配置。")
        lines.append("建议: 1) 在浏览器打开该地址确认可访问；2) 点“从公开列表更新地址”并逐个检查；")
        lines.append("      3) 若浏览器能开但全部方式失败，多为 JS 验证挑战，需本机浏览器 Cookie/调试模式。")
    return "\n".join(lines)


def env_proxy_pick_safe(env: dict[str, str]) -> str:
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
                "HTTP_PROXY", "http_proxy"):
        if key in env:
            return env[key]
    return ""
