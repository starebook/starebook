from __future__ import annotations

import json

import httpx

try:
    from curl_cffi import requests as cffi_requests
except ImportError:
    cffi_requests = None

from . import store, challenge, session as shared_session
from .netenv import effective_proxy
from urllib.parse import urlparse

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# Public release: auto-solving a site's browser challenge is opt-in. When it
# is disabled, fail with an actionable message instead of a confusing
# "PoW failed" (nothing was attempted).
CHALLENGE_HINT = (
    "这个地址要求浏览器验证（JS / PoW 挑战），盯书机默认不代为求解，所以读不到内容。"
    "可在「网络设置」里勾选「允许通过浏览器验证」后重试；"
    "换一个不需要验证的地址也可以。"
)

# The mirror answers HTTP 200 with a short plain-text body when it throttles:
# "Too many requests from your IP ... Err #ipd3". Without this check the body
# parses to zero books and the panel looks like "the site has no books".
RATE_LIMIT_MARKERS = (
    "too many requests",
    "err #ipd",
    "rate limit",
    "请求过多",
)


class RateLimited(RuntimeError):
    """The mirror is throttling this IP. Retrying immediately makes it worse."""


class ChallengeRequired(RuntimeError):
    """The site wants a browser (JS / PoW) check that we did not attempt.

    A dedicated type, not a bare RuntimeError: the caller has to react
    differently (offer to enable ``allow_pow``) than it would to a network
    failure, and the message alone is for humans.
    """

    def __init__(self, message: str = CHALLENGE_HINT) -> None:
        super().__init__(message)


class SiteHTTPError(RuntimeError):
    """The page answered, but not with 200."""

    def __init__(self, status: int, url: str = "") -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.url = url


def is_rate_limited(html: str) -> bool:
    lowered = html[:2000].lower()
    return any(marker in lowered for marker in RATE_LIMIT_MARKERS)


def proxy_kwargs(cfg: dict) -> dict:
    proxy = effective_proxy(cfg)
    return {"proxy": proxy} if proxy else {}


def request_timeout(cfg: dict) -> float:
    return float(cfg.get("timeout", 15))


def make_client(cfg: dict) -> httpx.Client:
    return httpx.Client(
        timeout=request_timeout(cfg),
        follow_redirects=True,
        trust_env=False,
        headers=HEADERS,
        **proxy_kwargs(cfg),
    )


def fetch_page(
    url: str, cfg: dict, force: bool = False, cache_html: bool = True
) -> str:
    """Fetch a public HTML page; never touches login or download endpoints.

    ``cache_html=False`` is used by the subcategory backfill: detail pages are
    large and have no reuse value once the breadcrumb id is extracted, so we
    keep only the tiny derived cache entry instead of storing the whole page.
    """
    cache_key = f"page:{url}"
    ttl = float(cfg.get("cache_minutes", 30)) * 60
    if not force:
        cached = store.get_cache(cache_key, ttl)
        if cached is not None:
            return cached
    if cffi_requests is not None:
        base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        sess = shared_session.get_unlocked_session(base, cfg)
        if sess is None:
            raise ChallengeRequired()
        response = sess.get(url)
        if challenge.is_challenge(response.text):
            # Cookie expired mid-run; invalidate and retry once with a fresh solve.
            shared_session.invalidate()
            sess = shared_session.get_unlocked_session(base, cfg)
            if sess is None:
                raise ChallengeRequired()
            response = sess.get(url)
        if response.status_code != 200:
            raise SiteHTTPError(response.status_code, url)
        html = response.text
    else:
        with make_client(cfg) as client:
            response = client.get(url)
            response.raise_for_status()
            html = response.text
    lowered = html.lower()
    if "checking your browser" in lowered or "just a moment" in lowered:
        raise ChallengeRequired()
    if is_rate_limited(html):
        # Never cache it: a throttled body would be replayed for the whole TTL.
        raise RateLimited("站点限流：本 IP 请求过多，请稍后重试或切换地址")
    if cache_html:
        store.set_cache(cache_key, html)
    return html


def fetch_json(url: str, cfg: dict) -> object:
    with make_client(cfg) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.json()


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)
