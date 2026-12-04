from __future__ import annotations

import hashlib
import re

from curl_cffi import requests as cffi_requests

try:
    from curl_cffi import requests as cffi_requests
except ImportError:
    cffi_requests = None

# Anubis proof-of-work: find nonce where SHA1(challenge+nonce) has two specific
# bytes at a fixed offset equal to 0xb0, 0x0b. Then set cookie c_token=<challenge+nonce>.
_ARRAY_RE = re.compile(r"const a0_0x2a54=\[(.*?)\];")
_ROT_RE = re.compile(r"\}\(a0_0x2a54,0x([0-9a-f]+)\)")
_STR_RE = re.compile(r"'([^']*)'")
MAX_NONCE = 3_000_000


def is_challenge(html: str) -> bool:
    lowered = html.lower()
    return (
        "checking your browser" in lowered
        or "just a moment" in lowered
        or "cf-browser-verification" in lowered
    )


def parse_challenge(html: str) -> dict | None:
    """Extract (challenge, digest_method, cookie_name, target_offset) from the page."""
    arr_match = _ARRAY_RE.search(html)
    rot_match = _ROT_RE.search(html)
    if not arr_match or not rot_match:
        return None
    arr = _STR_RE.findall(arr_match.group(1))
    if len(arr) < 3:
        return None
    rot = int(rot_match.group(1), 16)
    n = rot % len(arr)  # ++x passed, while(--x) => rot rotations
    rotated = arr[:]
    for _ in range(n):
        rotated.append(rotated.pop(0))

    # Standard layout: [cookie_prefix, digest_method, challenge]
    found_challenge, digest_method, cookie_prefix = None, None, None
    for idx, value in enumerate(rotated):
        if value in ("array", "hex") and digest_method is None:
            digest_method = value
        if value.startswith("c_token") and cookie_prefix is None:
            cookie_prefix = value
        if re.fullmatch(r"[0-9A-Fa-f]{20,}", value) and found_challenge is None:
            found_challenge = value
    if not found_challenge or not digest_method or not cookie_prefix:
        return None

    n1 = int(found_challenge[0], 16)
    return {
        "challenge": found_challenge,
        "digest_method": digest_method,
        "cookie_name": cookie_prefix.rstrip("="),
        "cookie_prefix": cookie_prefix,
        "offset": n1,
        "target": (0xB0, 0x0B),
    }


def solve_pow(params: dict) -> str | None:
    """Brute-force the nonce and return the full cookie token value."""
    challenge = params["challenge"]
    n1 = params["offset"]
    target_a, target_b = params["target"]
    for nonce in range(MAX_NONCE):
        digest = hashlib.sha1((challenge + str(nonce)).encode()).digest()
        if n1 + 1 < len(digest) and digest[n1] == target_a and digest[n1 + 1] == target_b:
            return challenge + str(nonce)
    return None


def unlock(url: str, proxy: str = "", timeout: int = 25, max_attempts: int = 2):
    """Fetch a URL, solving Anubis PoW challenges automatically.

    Returns a curl_cffi Response that is past the challenge, or None.
    """
    if cffi_requests is None:
        return None
    kwargs = {"impersonate": "chrome", "timeout": timeout}
    if proxy:
        kwargs["proxy"] = proxy
    session = cffi_requests.Session(**kwargs)
    response = session.get(url)
    for _ in range(max_attempts):
        if not is_challenge(response.text):
            return response
        params = parse_challenge(response.text)
        if not params:
            return None
        token = solve_pow(params)
        if not token:
            return None
        domain = "." + urlparse_host(url)
        session.cookies.set(params["cookie_name"], token, domain=domain, path="/")
        session.cookies.set("c_time", "0.5", domain=domain, path="/")
        response = session.get(url)
    return response if not is_challenge(response.text) else None


def urlparse_host(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).hostname or ""
