from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess

COMMON_PORTS = (7890, 7897, 1087, 1080, 8080, 10808, 10809, 8888, 6152)


def env_proxies() -> dict[str, str]:
    """Proxy settings visible to this process via environment variables."""
    found: dict[str, str] = {}
    for key in (
        "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
        "HTTP_PROXY", "http_proxy",
    ):
        value = os.environ.get(key, "").strip()
        if value:
            found[key] = value
    return found


def system_proxy() -> str:
    """Read the macOS system HTTP/SOCKS proxy (scutil --proxy).

    This is the missing piece for "global VPN": a system-level proxy is visible
    to the browser but NOT to Python unless we read it explicitly.
    """
    if not shutil.which("scutil"):
        return ""
    try:
        output = subprocess.run(
            ["scutil", "--proxy"], capture_output=True, text=True, timeout=5
        ).stdout
    except Exception:
        return ""
    values: dict[str, str] = {}
    for line in output.splitlines():
        match = re.match(r"\s*([A-Za-z]\w*)\s*:\s*(.+)", line)
        if match:
            values[match.group(1)] = match.group(2).strip()

    def enabled(prefix: str) -> bool:
        return values.get(prefix + "Enable", "0") == "1"

    if enabled("HTTPS") and values.get("HTTPSProxy") and values.get("HTTPSPort"):
        return f"http://{values['HTTPSProxy']}:{values['HTTPSPort']}"
    if enabled("HTTP") and values.get("HTTPProxy") and values.get("HTTPPort"):
        return f"http://{values['HTTPProxy']}:{values['HTTPPort']}"
    if enabled("SOCKS") and values.get("SOCKSProxy") and values.get("SOCKSPort"):
        return f"socks5://{values['SOCKSProxy']}:{values['SOCKSPort']}"
    return ""


def env_proxy_pick() -> str:
    proxies = env_proxies()
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
                "HTTP_PROXY", "http_proxy"):
        if key in proxies:
            return proxies[key]
    return ""


def open_ports(ports=COMMON_PORTS, timeout: float = 0.4) -> list[int]:
    """Quick local TCP scan to hint at a running VPN/proxy client."""
    result: list[int] = []
    for port in ports:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout):
                result.append(port)
        except OSError:
            continue
    return result


def local_proxy() -> str:
    """A proxy client listening on a common localhost port, if any."""
    ports = open_ports()
    return f"http://127.0.0.1:{ports[0]}" if ports else ""


def effective_proxy(cfg: dict) -> str:
    """Resolve which proxy the HTTP clients should use.

    Priority: manual > macOS system proxy > local proxy port > env variable.
    Environment proxies are last because this tool is often launched from an
    IDE/sandbox that injects a proxy unrelated to the user's real VPN.
    Empty string means a direct connection (correct for TUN-mode global VPN).
    """
    manual = (cfg.get("proxy") or "").strip()
    if manual:
        return manual
    return system_proxy() or local_proxy() or env_proxy_pick()
