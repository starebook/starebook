"""Local first-seen registry: powers the "新" badge only.

This is deliberately NOT a source-site update time. A book is registered the
first time it appears in the local aggregated pool; the timestamp is written
once and never updated. Since v1.3 the key is the stable ``book_uid`` (e.g.
``zlib:129527424``), NOT the per-domain URL hash: measured on 2026-12-01, the
same book has different hashes on different mirrors, so keying by that hash
made switching mirrors look like a brand-new pool. ``library.key_of()`` keeps
a fallback for legacy rows and test fixtures.

There is no "入库时间" column and no ingest-time sort on purpose: one fetch
registers ~500 books within the same instant, so ingest timestamps are all
identical and sorting by them degenerates into the raw fetch order. Only the
badge carries real signal.

A one-time baseline marks everything already in the pool on first run, so those
books never get a badge. The badge window only decides when the badge
disappears - it never filters, sorts or truncates.
"""

from __future__ import annotations

import time

from . import library, store

BASELINE_META_KEY = "ingest_baseline_v1"
DEFAULT_BADGE_HOURS = 24.0


def badge_hours(cfg: dict) -> float:
    try:
        return max(0.0, float(cfg.get("ingest_badge_hours", DEFAULT_BADGE_HOURS)))
    except (TypeError, ValueError):
        return DEFAULT_BADGE_HOURS


def annotate(books: list[dict], cfg: dict, now: float | None = None) -> dict:
    """Register every book in the pool and attach ``is_new`` in place.

    Returns a small summary for the stats line. Registration is a no-op for
    keys already present, so calling this on every request is cheap and safe.
    """
    now = time.time() if now is None else now
    keys = [k for k in (library.key_of(b) for b in books) if k]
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
        rec = records.get(library.key_of(book))
        if not rec:
            book["ingested_at"] = None
            book["ingested_baseline"] = False
            book["is_new"] = False
            continue
        baseline = rec["baseline"]
        ts = rec["first_seen_at"]
        book["ingested_at"] = None if baseline else ts
        book["ingested_baseline"] = baseline
        # Only non-baseline books inside the window get the badge. A book that
        # leaves the pool and comes back keeps its original first_seen_at, so
        # it can never be re-badged as new. No lower bound on (now - ts):
        # first_seen_at is always written with this same clock reading, and
        # dropping the bound avoids a silent miss if the system clock steps
        # backwards between requests.
        book["is_new"] = bool(not baseline and (now - ts) <= window)
    return {"new_total": sum(1 for b in books if b.get("is_new"))}
