"""Local first-seen book registry ("入库时间").

This is deliberately NOT a source-site update time. A book is registered the
first time it appears in the local aggregated pool; the timestamp is written
once and never updated. Switching mirrors clears digest caches but leaves this
table untouched, because ``book_key`` is the hash inside ``/book/<hash>/`` and
is identical across domains.

Two extras:
- a one-time baseline: everything already in the pool on the first run is
  marked ``baseline=1`` and shown as "历史收录" instead of a made-up date;
- a lightweight "新" badge for genuinely new, non-baseline books whose
  first_seen_at falls inside a configurable display window. The window only
  decides when the badge disappears - it never filters, sorts or truncates.
"""

from __future__ import annotations

import time
from datetime import date, datetime

from . import store

BASELINE_META_KEY = "ingest_baseline_v1"
DEFAULT_BADGE_HOURS = 24.0


def badge_hours(cfg: dict) -> float:
    try:
        return max(0.0, float(cfg.get("ingest_badge_hours", DEFAULT_BADGE_HOURS)))
    except (TypeError, ValueError):
        return DEFAULT_BADGE_HOURS


def relative_label(ts: float | None, baseline: bool, now: float | None = None) -> str:
    """'历史收录' / '今天' / '3 天前' / '11-27' (or '2025-11-27')."""
    if baseline or not ts:
        return "历史收录"
    now = time.time() if now is None else now
    seen = date.fromtimestamp(ts)
    today = date.fromtimestamp(now)
    days = (today - seen).days
    if days <= 0:
        return "今天"
    if days == 1:
        return "昨天"
    if days < 7:
        return f"{days} 天前"
    if seen.year == today.year:
        return seen.strftime("%m-%d")
    return seen.strftime("%Y-%m-%d")


def annotate(books: list[dict], cfg: dict, now: float | None = None) -> dict:
    """Register every book in the pool and attach display fields in place.

    Returns a small summary for the stats line. Registration is a no-op for
    keys already present, so calling this on every request is cheap and safe.
    """
    now = time.time() if now is None else now
    keys = [b["book_key"] for b in books if b.get("book_key")]
    if not books:
        return {"new_total": 0}

    # The registry is a local nicety, never a reason to lose the book list.
    try:
        # One-time baseline. Never write the marker for an empty/failed digest,
        # otherwise every later book would be mislabelled as newly ingested.
        if keys and not store.get_meta(BASELINE_META_KEY):
            store.register_ingested(keys, baseline=True, now=now)
            store.set_meta(BASELINE_META_KEY, "1")
        else:
            store.register_ingested(keys, now=now)
        records = store.ingested_map(keys)
    except Exception:
        records = {}
    window = badge_hours(cfg) * 3600
    for book in books:
        rec = records.get(book["book_key"])
        if not rec:
            book["ingested_at"] = None
            book["ingested_baseline"] = False
            book["ingested_label"] = "—"
            book["ingested_exact"] = ""
            book["is_new"] = False
            continue
        baseline = rec["baseline"]
        ts = rec["first_seen_at"]
        book["ingested_at"] = None if baseline else ts
        book["ingested_baseline"] = baseline
        book["ingested_label"] = relative_label(ts, baseline, now)
        book["ingested_exact"] = "" if baseline else exact_time(ts)
        # Only non-baseline books inside the window get the badge. A book that
        # leaves the pool and comes back keeps its original first_seen_at, so
        # it can never be re-badged as new. No lower bound on (now - ts):
        # first_seen_at is always written with this same clock reading, and
        # dropping the bound avoids a silent miss if the system clock steps
        # backwards between requests.
        book["is_new"] = bool(not baseline and (now - ts) <= window)
    return {"new_total": sum(1 for b in books if b.get("is_new"))}


def sort_key(book: dict):
    """Newest ingestions first; baseline (unknown real date) always last."""
    return (
        0 if book.get("ingested_baseline") else 1,
        book.get("ingested_at") or 0,
        book.get("global_id") or 0,
    )


def exact_time(ts: float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
