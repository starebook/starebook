from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

APP_DIR = Path(os.environ.get("ZLIB_COMPASS_HOME") or Path.home() / ".config" / "zlib-compass")
CONFIG_PATH = APP_DIR / "config.json"
DB_PATH = APP_DIR / "state.db"

DEFAULT_CONFIG = {
    "selected": "https://zh.z-lib.gd",
    "pool": [{"url": "https://zh.z-lib.gd", "note": "初始地址"}],
    "sources": [
        "https://raw.githubusercontent.com/z-libraryopp/z-libraryopp.github.io/master/README.md",
        "https://raw.githubusercontent.com/dongyubin/Awesome-Zlibrary/main/README.md",
    ],
    "auto_switch": True,
    "proxy": "",
    "use_env_proxy": False,
    "timeout": 15,
    "workers": 6,
    "cache_minutes": 30,
    # v1.1 aggregates the 39 top-level category pages instead of the first 60
    # flat categories. These two legacy keys are kept so older config files
    # still load, but no longer drive the digest.
    "per_category_limit": 12,
    "max_categories": 60,
    "parent_page_limit": 50,
    "max_books": 500,
    "page_size": 20,
    # Subcategory backfill (detail-page breadcrumbs). Conservative defaults:
    # small batches with a pause so a first run does not look like a burst.
    "subcat_workers": 6,
    "subcat_batch_size": 30,
    "subcat_batch_pause": 0.5,
    "subcat_cache_days": 30,
    # v1.2: how long the "新" badge stays visible for a freshly ingested book.
    # Display-only - it never filters, sorts or truncates the list.
    "ingest_badge_hours": 24,
}


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("地址必须是 http(s) 开头并包含域名")
    return f"{parsed.scheme}://{parsed.netloc}"


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg.update(user_cfg)
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save_config(cfg: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
