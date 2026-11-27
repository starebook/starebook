from __future__ import annotations

import argparse

from . import addresses, service, store
from .config import load_config, normalize_url
from .fetcher import fetch_page
from .parser import parse_books, parse_categories


def main() -> None:
    parser = argparse.ArgumentParser(prog="zlib-compass")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve").add_argument("--port", type=int, default=8765)
    sub.add_parser("check")
    sub.add_parser("doctor")
    sub.add_parser("discover")
    sub.add_parser("refresh")
    probe_parser = sub.add_parser("probe")
    probe_parser.add_argument("--url", default="")
    args = parser.parse_args()
    store.init_db()
    cfg = load_config()

    if args.command == "serve":
        import uvicorn

        uvicorn.run("zlib_compass.web:app", host="127.0.0.1", port=args.port)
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
