from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import httpx

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # optional, but recommended for JS-challenge pages
    cffi_requests = None

from . import addrbook, store, challenge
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
    # Our own errors already carry a written Chinese explanation. Returning the
    # class name instead ("连接异常（RuntimeError）") threw away the only part
    # the user could act on -- that is what made a blocked first run look like
    # an unexplained crash.
    message = str(exc).strip()
    if any("\u4e00" <= ch <= "\u9fff" for ch in message):
        return message
    if name == "RateLimited":
        # Already a complete Chinese sentence written by the fetcher.
        return str(exc)
    if name == "SiteHTTPError":
        status = getattr(exc, "status", None)
        if status:
            return f"页面返回 {_status_note(status)}，无法读取"
        return "页面返回异常状态"
    if name in ("HTTPStatusError", "HTTPError"):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status:
            return f"页面返回 HTTP {status}，无法读取"
        return "页面返回异常状态"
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


def _status_note(status: int) -> str:
    """Explain the status codes a mirror actually returns.

    A bare "HTTP 503" reads as "the address is wrong" to a first-time user,
    while the code usually means the opposite: the host is up and throttling.
    """
    if status in (502, 504):
        return f"HTTP {status}（镜像后端异常，可稍后重试）"
    if status in (503, 429):
        return f"HTTP {status}（限流或维护中，可稍后重试）"
    if status in (401, 403):
        return f"HTTP {status}（需要登录或被拒绝）"
    if status == 404:
        return "HTTP 404（页面不存在）"
    if 500 <= status < 600:
        return f"HTTP {status}（站点服务端错误）"
    return f"HTTP {status}"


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
    result = {"url": url, "ok": False, "status": None, "latency_ms": None,
              "note": "", "challenge": False}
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
        # Challenge pages answer 503/403, so testing the status code first would
        # report "HTTP 503 -- broken" for a site that a browser opens fine.
        # A challenge page is proof the site answered: it is not a dead mirror.
        if challenge.is_challenge(text) or any(
            marker in lowered for marker in CHALLENGE_MARKERS
        ):
            result["challenge"] = True
            # Plain "pass or fail" wording: the address works (a book link
            # opens in the browser, which clears the check); what it does not
            # do is let the app read the page itself. Say where the permission
            # lives, otherwise the next step (检查新书) fails for no visible
            # reason.
            result["note"] = (
                "站点在线，要求浏览器验证"
                if cfg.get("allow_pow", False)
                else "站点在线，要求浏览器验证（读新书需在「网络设置」开启授权）"
            )
        elif status != 200:
            result["note"] = _status_note(status)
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
    # Check the merged pool, not just the manual entries: an address that only
    # a list page knows about is just as switchable and must be probed too.
    urls = addrbook.merged_urls(cfg)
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


def fetch_list(url: str, cfg: dict | None = None) -> dict:
    """Fetch ONE address-list page and extract site addresses from its text.

    Returns ``{"ok", "addresses", "error"}`` and never raises: the caller stores
    the outcome on the list page so the UI can show why an update failed. A page
    that answers with 200 but contains no recognisable address counts as a
    failure -- that is a layout change or a block page far more often than a
    page that genuinely lists nothing.
    """
    cfg = cfg or load_config()
    proxy = effective_proxy(cfg)
    # raw.githubusercontent caches a README for a long time. A changing query
    # string forces a fresh lookup without touching the stored URL.
    stamp = str(int(time.time()))
    separator = "&" if "?" in url else "?"
    try:
        with httpx.Client(
            timeout=12,
            follow_redirects=True,
            trust_env=False,
            **({"proxy": proxy} if proxy else {}),
        ) as client:
            response = client.get(f"{url}{separator}_={stamp}")
            response.raise_for_status()
            addresses = sorted(_domains_in(response.text))
    except Exception as exc:
        return {"ok": False, "addresses": [], "error": describe_exception(exc)}
    if not addresses:
        return {"ok": False, "addresses": [],
                "error": "未识别到站点地址，请确认是文本或 HTML 页面"}
    return {"ok": True, "addresses": addresses, "error": ""}


def discover_detail(cfg: dict | None = None) -> dict:
    """Update every configured list page and report what changed.

    Kept as the CLI/`/api/discover` entry point. Each page is reconciled on its
    own, so one broken page can never wipe another page's findings.
    """
    cfg = cfg or load_config()
    results: list[dict] = []
    added_total: list[str] = []
    found_total = 0
    for source in cfg.get("sources", []):
        sid = source.get("id") or ""
        fetched = fetch_list(source.get("url", ""), cfg)
        outcome = addrbook.apply_update(cfg, sid, fetched)
        found_total += outcome.get("found", 0)
        added_total.extend(outcome.get("added", []))
        results.append({
            "id": sid,
            "url": source.get("url", ""),
            "ok": outcome.get("ok", False),
            "found": outcome.get("found", 0),
            "added": outcome.get("added", []),
            "removed": outcome.get("removed", []),
            "error": outcome.get("error", ""),
        })
    if results:
        save_config(cfg)
    info = {
        "checked_at": time.time(),
        "found": found_total,
        "added": len(added_total),
        "sources": results,
    }
    store.set_meta("discover_info", json.dumps(info, ensure_ascii=False))
    return {"added": added_total, "info": info}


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
