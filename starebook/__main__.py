from __future__ import annotations

import argparse
import os
import socket
import threading
import time
import unicodedata
import webbrowser

from . import addresses, ingested, service, store
from .config import load_config, normalize_url
from .fetcher import fetch_page
from .parser import parse_books, parse_categories


def _display_width(text: str) -> int:
    """Terminal columns, counting CJK glyphs as two."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _banner(lines: list[str], inner: int = 42) -> str:
    """A box that stays aligned in terminals with double-width characters."""
    top = "┌" + "─" * inner + "┐"
    bottom = "└" + "─" * inner + "┘"
    body = []
    for line in lines:
        padding = inner - 2 - _display_width(line)
        body.append("│ " + line + " " * max(0, padding) + " │")
    return "\n".join([top, *body, bottom])


def _port_in_use(host: str, port: int) -> bool:
    """A successful TCP connect means somebody is already serving this port.

    Deliberately NOT a bind() probe: after Ctrl+C the previous socket can sit in
    TIME_WAIT, where a plain bind (no SO_REUSEADDR) fails even though uvicorn --
    which does set SO_REUSEADDR -- would bind fine. "Stop it and start it again"
    is the most common thing a user does, and it must not report a conflict.
    A genuine bind failure is still reported by uvicorn itself.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _is_listening(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def _announce_when_ready(host: str, port: int, url: str, open_browser: bool,
                         timeout: float = 10.0) -> None:
    """Wait for the server to accept a connection, then announce it once.

    Printing the banner before uvicorn is actually listening would claim
    "started" on a failed boot (port taken, import error). Opening the browser
    at that moment would land on an error page.
    """
    deadline = time.monotonic() + timeout
    listening = False
    while time.monotonic() < deadline:
        if _is_listening(host, port):
            listening = True
            break
        time.sleep(0.1)
    print(
        _banner([
            "盯书机已启动",
            "",
            f"在浏览器打开：{url}",
            "如果没有自动打开，请复制上面的地址",
            "",
            "按 Ctrl+C 停止服务",
        ]),
        flush=True,
    )
    if listening and open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            # No GUI, no default browser, sandboxed session: the address above
            # is still on screen, so this is not worth an error message.
            pass


def main() -> None:
    parser = argparse.ArgumentParser(prog="starebook")
    sub = parser.add_subparsers(dest="command", required=True)
    serve_parser = sub.add_parser("serve")
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument(
        "--no-open", action="store_true",
        help="不自动打开浏览器（也可用环境变量 STAREBOOK_NO_OPEN=1）",
    )
    sub.add_parser("check")
    sub.add_parser("doctor")
    sub.add_parser("discover")
    sub.add_parser("refresh")
    demo_parser = sub.add_parser("demo-new", help="本地演示「新」角标")
    demo_parser.add_argument("--count", type=int, default=5)
    probe_parser = sub.add_parser("probe")
    probe_parser.add_argument("--url", default="")
    args = parser.parse_args()
    store.init_db()
    cfg = load_config()

    if args.command == "serve":
        import uvicorn

        host = "127.0.0.1"
        if _port_in_use(host, args.port):
            print(
                f"启动失败：{host}:{args.port} 已被占用。\n"
                f"换一个端口再试，例如：starebook serve --port {args.port + 1}",
                flush=True,
            )
            raise SystemExit(1)
        url = f"http://{host}:{args.port}"
        no_open_env = os.environ.get("STAREBOOK_NO_OPEN", "").strip().lower()
        open_browser = not args.no_open and no_open_env not in ("1", "true", "yes")
        threading.Thread(
            target=_announce_when_ready,
            args=(host, args.port, url, open_browser),
            daemon=True,
        ).start()
        # warning level keeps uvicorn's startup line out of the banner's way;
        # request logging would only bury the one address the user needs.
        uvicorn.run("starebook.web:app", host=host, port=args.port, log_level="warning")
    elif args.command == "check":
        for result in addresses.check_all(cfg):
            status = "OK  " if result["ok"] else "FAIL"
            print(
                f"{status} {result['url']:<40} {str(result['latency_ms']):>5}ms "
                f"{result['note']}"
            )
        print(f"当前地址: {cfg['selected']}")
    elif args.command == "doctor":
        from . import addresses

        print(addresses.diagnose(cfg))
    elif args.command == "discover":
        added = addresses.discover(cfg)
        print(f"新增候选地址 {len(added)} 个")
        for url in added:
            print(" ", url)
    elif args.command == "refresh":
        digest = service.build_digest(cfg, force=True)
        print(
            f"分类 {len(digest['categories'])} 个，书籍 {len(digest['books'])} 本，"
            f"失败 {len(digest['errors'])} 个分类"
        )
    elif args.command == "demo-new":
        # Local demo only: forget the registry rows of the newest N books so
        # the next page load re-registers them "now" and the 新 badge shows up.
        # Nothing else is touched: book list, caches and click marks stay.
        if not store.get_meta(ingested.BASELINE_META_KEY):
            print("尚未建立收录基线。请先启动服务并刷新一次页面，再运行本命令。")
            return
        digest = service.build_digest(cfg)
        pool = sorted(
            digest.get("books", []),
            key=lambda b: b.get("global_id") or 0,
            reverse=True,
        )
        if not pool:
            print("当前书籍池为空，请先运行一次 serve 或 refresh。")
            return
        picked = pool[: max(1, int(args.count))]
        removed = store.forget_ingested([b["book_key"] for b in picked])
        print(f"已把 {removed} 本书标记为「未收录」，刷新页面即可看到「新」角标：")
        for book in picked:
            print(f"  {book['title'][:56]}  (global_id={book.get('global_id')})")
        print("仅本地演示：不影响书单、抓取缓存与已跳转记录，下次刷新会自动重新登记。")
    elif args.command == "probe":
        url = normalize_url(args.url or cfg["selected"])
        html = fetch_page(url + "/categories", cfg, force=True)
        categories = parse_categories(html)
        print(f"分类数: {len(categories)}；前 3 个: {[c['name'] for c in categories[:3]]}")
        if not categories:
            return
        category_html = fetch_page(f"{url}{categories[0]['path']}?order=date", cfg, force=True)
        books = parse_books(category_html, url, categories[0], limit=3)
        print(f"首个分类「{categories[0]['name']}」解析到 {len(books)} 本书：")
        for book in books:
            print(
                f"  {book['title'][:60]} | {book['format']} | "
                f"{book['language']} | {book['year']} | {book['path']}"
            )
        print("若解析结果为 0，请把页面 HTML 发给我用于适配选择器。")


if __name__ == "__main__":
    main()
