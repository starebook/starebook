from __future__ import annotations

import threading

from curl_cffi import requests as cffi_requests

from . import challenge
from .netenv import effective_proxy

_session: cffi_requests.Session | None = None
_unlocked_base: str = ""
_lock = threading.Lock()


def get_unlocked_session(base: str, cfg: dict) -> cffi_requests.Session | None:
    """Return a session for this site.

    Solving the challenge once grants access to every page on the mirror, so we
    keep a single shared session instead of solving per request.

    Auto-solving a site's browser challenge is opt-in (``allow_pow``, default
    False). When it is off and the site presents a challenge we simply report
    that no session is available -- the caller shows an actionable message
    instead of silently working around the site's access control.
    """
    global _session, _unlocked_base
    with _lock:
        proxy = effective_proxy(cfg)
        timeout = int(cfg.get("timeout", 15)) + 10
        need_new = (
            _session is None
            or _unlocked_base != base
        )
        if not need_new:
            return _session

        kwargs = {"impersonate": "chrome", "timeout": timeout}
        if proxy:
            kwargs["proxy"] = proxy
        session = cffi_requests.Session(**kwargs)
        try:
            response = session.get(base + "/")
            if challenge.is_challenge(response.text):
                if not cfg.get("allow_pow", False):
                    _session, _unlocked_base = None, ""
                    return None
                params = challenge.parse_challenge(response.text)
                if not params:
                    _session, _unlocked_base = None, ""
                    return None
                token = challenge.solve_pow(params)
                if not token:
                    _session, _unlocked_base = None, ""
                    return None
                from urllib.parse import urlparse
                domain = "." + (urlparse(base).hostname or "")
                session.cookies.set(params["cookie_name"], token, domain=domain, path="/")
                session.cookies.set("c_time", "0.5", domain=domain, path="/")
            _session, _unlocked_base = session, base
            return session
        except Exception:
            _session, _unlocked_base = None, ""
            return None


def invalidate() -> None:
    global _session, _unlocked_base
    with _lock:
        _session, _unlocked_base = None, ""
