from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse


def resolve_app_dir() -> Path:
    """Choose the data directory without ever hiding an existing library.

    Explicit env vars win (STAREBOOK_HOME is new, ZLIB_COMPASS_HOME is the
    legacy alias). Otherwise a new directory only counts when it actually
    contains a state.db; an existing legacy database keeps winning so upgrades
    never silently start from an empty library. Fresh installs use the new path.
    """
    for key in ("STAREBOOK_HOME", "ZLIB_COMPASS_HOME"):
        value = os.environ.get(key)
        if value:
            return Path(value)
    new = Path.home() / ".config" / "starebook"
    old = Path.home() / ".config" / "zlib-compass"
    if (new / "state.db").exists():
        return new
    if (old / "state.db").exists():
        return old
    return new


APP_DIR = resolve_app_dir()
CONFIG_PATH = APP_DIR / "config.json"
DB_PATH = APP_DIR / "state.db"

CONFIG_VERSION = 3

# Public-release defaults: ship NO mirror addresses and NO address-discovery
# sources. The project is an unaffiliated local tool; which site (if any) the
# user connects to is entirely their decision. See config.example.json and the
# README's "First run" section. Existing users keep their own config.json --
# load_config() merges user values over these defaults, so an upgrade never
# removes a configured address.
DEFAULT_CONFIG = {
    "config_version": CONFIG_VERSION,
    "selected": "",
    "pool": [],
    "sources": [],
    "auto_switch": False,
    # Some mirrors put an Anubis JS/PoW check in front of their pages. Solving
    # it locally is part of a normal check now: one click of 「检查新书」 must
    # be enough, so no second confirmation is required. Users who do not want
    # the app to answer a site's challenge can set false in config.json.
    "allow_pow": True,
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
    # v1.4.1: one check collects the newest 10 books per top-level category
    # (~390 total). 50 made the first run ~95 pages nobody would browse, so
    # people marked everything seen and the browse/mark loop never happened.
    # A smaller pool still brings a few dozen genuinely new books per check.
    "check_page_limit": 10,
    # v1.2: 500 was a display cap, not a fetch cap. The 39 home pages already
    # hold ~1900 unique books at zero extra requests, so capping the site view
    # at 500 made "全站" look smaller than the 中文 view. This is an upper
    # bound only; the digest never invents books the pool does not have.
    "max_books": 2000,
    "page_size": 20,
    # Subcategory backfill (detail-page breadcrumbs). Conservative defaults:
    # small batches with a pause so a first run does not look like a burst.
    "subcat_workers": 6,
    "subcat_batch_size": 30,
    "subcat_batch_pause": 0.5,
    "subcat_cache_days": 30,
    # A throttled detail page is not a 404: give it a much longer cooldown and
    # pause the whole backfill for this long, so a rate-limited mirror does not
    # turn every page load into another "full" backfill attempt.
    "subcat_rate_cooldown_minutes": 120,
    # v1.2: how long the "新" badge stays visible for a freshly ingested book.
    # Display-only - it never filters, sorts or truncates the list.
    "ingest_badge_hours": 24,
    # v1.2 stage 2: the dedicated 中文 view. It flips extra category pages, so
    # the request budget is the real limit: keep flipping down the density
    # ranking until the target is met or the budget runs out.
    "zh_max_books": 500,
    "zh_max_pages": 3,
    "zh_max_classes": 39,
    "zh_max_requests": 45,
    # Serial by default. Flipping many classes concurrently made the mirror
    # answer with non-book pages (rate limiting), which looked like "exhausted"
    # after a handful of requests. One class at a time plus a short pause keeps
    # the success rate at ~100%.
    "zh_workers": 1,
    "zh_class_pause": 0.35,
    # v1.4: L2 catch-up. These are calibration/storage bounds, not per-class
    # caps: real page depth is allocated from measured per-category rates.
    "catchup_ref_pages": 5,          # cold-start median-class calibration
    "catchup_page_capacity": 50,     # source cards per page
    "catchup_class_pause": 0.35,     # gentle pacing between classes
}


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("地址必须是 http(s) 开头并包含域名")
    return f"{parsed.scheme}://{parsed.netloc}"


def _migrate(cfg: dict, user_cfg: dict) -> tuple[dict, bool]:
    """One-time upgrade for config files written by older versions.

    The version must be read from the USER file, not from the merged config:
    the merged one already carries DEFAULT_CONFIG's current version, which
    would make every old file look upgraded and silently skip the migration.
    """
    changed = False
    try:
        version = int(user_cfg.get("config_version", 1))
    except (TypeError, ValueError):
        version = 1
    if version < 2:
        # Only lift the cap when it still holds the old default, so a user who
        # deliberately chose another number keeps it.
        try:
            current = int(user_cfg.get("max_books", 0) or 0)
        except (TypeError, ValueError):
            current = 0
        if current in (0, 500):
            cfg["max_books"] = DEFAULT_CONFIG["max_books"]
        cfg["config_version"] = 2
        changed = True
    if version < 3:
        # v1.4.1: flat ``pool`` + string ``sources`` -> address book. Imported
        # lazily because addrbook imports normalize_url from this module.
        from . import addrbook

        addrbook.upgrade_config(cfg)
        cfg["config_version"] = 3
        changed = True
    return cfg, changed


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    migrated = False
    user_cfg: dict = {}
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return cfg
        cfg.update(user_cfg)
        try:
            cfg, migrated = _migrate(cfg, user_cfg)
        except (TypeError, ValueError):
            pass
    if migrated:
        try:
            # Persist ONLY what the user had plus the migrated fields. Writing
            # the whole merged config would freeze today's defaults (e.g. the
            # new zh_* keys) into their file, so later default changes would
            # silently stop applying.
            keep = dict(user_cfg)
            keep.update({
                k: cfg[k]
                for k in ("max_books", "config_version", "pool", "sources")
                if k in cfg
            })
            save_config(keep)
        except OSError:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    """Write the config atomically.

    A half-written config.json used to mean "your addresses are gone": the next
    boot falls back to the defaults. Writing to a sibling temp file and
    replacing it keeps the old file intact if the process dies mid-write.
    """
    APP_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
