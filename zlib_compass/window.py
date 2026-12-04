"""v1.4 sliding discovery window, catch-up planning and orphan cleanup.

Design constraints (from the reviewed v1.4 plan):

* The window is a ``WHERE`` clause plus a PER-BATCH seen watermark. **No book
  is deleted and no user-book relation table is introduced.** A marked book
  only leaves the new-books stream; it stays in ``books`` forever and remains
  reachable from 全站最新 / 中文 500.
* ``books.first_seen_at`` is a FETCH BATCH timestamp (one ``library.upsert``
  call stamps the whole batch), not a per-book ingest time. One round of
  fetching = one batch = one independently tracked segment.
* The watermark is stored PER BATCH, never as one global position: a newer
  batch has a larger ``first_seen_at`` and therefore sorts to the TOP of the
  stream. A single global cursor would treat that brand-new batch as already
  consumed and silently hide it -- breaking 「不丢新书」.
* Browsing progress is a continuous integer (books seen inside a batch), not
  a threshold: 翻过的页标记已逛 advances it to the last book on that page,
  整批收起 advances it to the batch size. Both are monotonic (never decrease).
* Normal "检查新书" is a fixed 40 requests. L2 catch-up is a separate,
  explicitly user-triggered job whose extra page budget is allocated by
  measured per-category update rates ``lambda_c`` -- never a uniform hard cap.

Everything in this module is local-only: it never touches the network.
"""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict

from . import library, store

# --- meta keys -------------------------------------------------------------

BASELINE_KEY = "window_baseline_ts_v1"
SEEN_KEY = "window_seen_v1"            # {"<batch_ts>": books already browsed}
LEGACY_CURSOR_KEY = "window_cursor_ts_v1"   # archived, never read again
HISTORY_KEY = "catchup_check_history_v1"
LAST_CHECK_KEY = "catchup_last_check_at_v1"
INIT_KEY = "window_init_v1"
CLEANUP_KEY = "window_cleanup_v1"
# User-approved one-time cut: treat everything already collected as browsed so
# only FUTURE fetch batches show up in the new-books stream.
ARCHIVE_ALL_KEY = "window_archive_all_v1"

MAX_HISTORY = 120                 # storage bound, NOT a business threshold
DEFAULT_REF_PAGES = 5            # user-measured cold-start calibration
DEFAULT_PAGE_CAPACITY = 50       # source site cards per page


# --- helpers ---------------------------------------------------------------

def _float_meta(key: str, default: float = 0.0) -> float:
    try:
        return float(store.get_meta(key, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _load_history() -> list[dict]:
    raw = store.get_meta(HISTORY_KEY)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return [r for r in data if isinstance(r, dict) and r.get("t")] if isinstance(data, list) else []


def _median(values: list[float]) -> float:
    vals = sorted(values)
    n = len(vals)
    if not n:
        return 0.0
    mid = n // 2
    return float(vals[mid]) if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _snapshot_fetched_at() -> float:
    """Last-good / digest snapshot timestamp, read from the local cache only."""
    for prefix in ("digest:v5:", "digest:lastgood:v5"):
        row = store.latest_cache(prefix)
        if not row:
            continue
        try:
            data = json.loads(row[1])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("fetched_at"):
            return float(data["fetched_at"])
    return 0.0


def _cached_category_ids() -> list[int]:
    """Category ids from the cached digest snapshot. Never triggers a fetch."""
    for prefix in ("digest:v5:", "digest:lastgood:v5"):
        row = store.latest_cache(prefix)
        if not row:
            continue
        try:
            data = json.loads(row[1])
        except (json.JSONDecodeError, TypeError):
            continue
        tree = data.get("category_tree") if isinstance(data, dict) else None
        if tree:
            ids = []
            for node in tree:
                try:
                    ids.append(int(node["id"]))
                except (KeyError, TypeError, ValueError):
                    continue
            if ids:
                return ids
    return []


# --- one-time initialisation ----------------------------------------------

def ensure_baseline() -> dict:
    """One-time. Baseline = the last fetch batch already in the library.

    The window reads ``first_seen_at >= baseline``. Equality is deliberate:
    the newest pre-upgrade batch becomes the initial window while older stock
    is excluded. Those books are NOT deleted -- they stay in ``books`` forever.
    """
    if store.get_meta(INIT_KEY, "") == "1":
        return {"skipped": True, "baseline": _float_meta(BASELINE_KEY)}
    with store.connect() as conn:
        row = conn.execute("SELECT MAX(first_seen_at) AS ts FROM books").fetchone()
    ts = float(row["ts"] or 0.0)
    store.set_meta(BASELINE_KEY, str(ts))
    store.set_meta(INIT_KEY, "1")
    return {"skipped": False, "baseline": ts}


def ensure_seen_store() -> dict:
    """Initialise the per-batch seen map; archive the retired global cursor.

    The old single cursor is NOT migrated. Under the new model a book that was
    never explicitly marked stays in the window, so replaying an old cursor
    could silently hide books. Archiving it keeps the transition auditable and
    never loses a book.
    """
    if store.get_meta(SEEN_KEY, ""):
        return {"skipped": True}
    legacy = store.get_meta(LEGACY_CURSOR_KEY, "") or ""
    if legacy and legacy not in ("0", "0.0"):
        store.set_meta("window_legacy_cursor_v1", legacy)
    store.set_meta(SEEN_KEY, "{}")
    return {"skipped": False, "archived_legacy_cursor": legacy or None}


def archive_all_as_seen() -> dict:
    """One-time user-approved cut: treat every book currently in the window
    as already browsed, so the stream starts clean and only FUTURE batches
    appear from the top.

    Writes ONLY ``window_seen_v1`` (per-batch seen counts) plus a marker.
    No book row is deleted, ``books.first_seen_at`` is never changed, and no
    user-book relation is created. Fully reversible: setting
    ``window_seen_v1`` back to ``{}`` restores the whole window (keep the
    marker so startup does not archive a second time).

    The marker makes this run EXACTLY ONCE. A batch fetched after this moment
    has no seen entry, so it is shown in full -- 「不丢新书」 is preserved.
    """
    if store.get_meta(ARCHIVE_ALL_KEY, "") == "1":
        return {"skipped": True}
    rows = _all_window_rows()
    totals: dict[str, int] = defaultdict(int)
    for _, ts in rows:
        totals[str(ts)] += 1
    seen = _load_seen()
    for key, total in totals.items():
        seen[key] = max(seen.get(key, 0), total)   # monotonic, never rewinds
    _write_seen(seen)
    store.set_meta(ARCHIVE_ALL_KEY, "1")
    return {
        "skipped": False,
        "batches": len(totals),
        "books": len(rows),
        "remaining": len(window_uids()),
        "baseline_ts": baseline_ts(),
    }


def baseline_ts() -> float:
    return _float_meta(BASELINE_KEY)


def _load_seen() -> dict[str, int]:
    raw = store.get_meta(SEEN_KEY, "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in data.items():
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if n > 0:
            out[str(key)] = n
    return out


def _write_seen(seen: dict[str, int]) -> None:
    store.set_meta(SEEN_KEY, json.dumps(seen, ensure_ascii=False))


# --- window query ----------------------------------------------------------

WINDOW_ORDER = "first_seen_at DESC, global_id DESC, year DESC"


def _all_window_rows() -> list[tuple[str, float]]:
    """Every ``>= baseline`` book, ordered, BEFORE the seen watermark.

    Kept separate from ``window_uids()`` because the watermark must always be
    computed against the FULL batch, never against an already-trimmed list
    (that would double-count on a second mark). One SQL read, no network.
    """
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT book_uid, first_seen_at FROM books "
            "WHERE first_seen_at >= ? "
            f"ORDER BY {WINDOW_ORDER}",
            (baseline_ts(),),
        ).fetchall()
    return [(r[0], float(r[1] or 0.0)) for r in rows]


def _visible_uids(rows: list[tuple[str, float]], seen: dict[str, int]) -> list[str]:
    """Drop the first ``seen[batch]`` books of each batch.

    ``rows`` is ordered by ``first_seen_at DESC``, so all rows of one batch are
    contiguous and the running counter is exactly the position inside that
    batch. Continuous integer progress, no threshold, no book deletion.
    """
    out: list[str] = []
    pos: dict[str, int] = defaultdict(int)
    for uid, ts in rows:
        key = str(ts)
        i = pos[key]
        pos[key] = i + 1
        if i >= seen.get(key, 0):
            out.append(uid)
    return out


def window_uids() -> list[str]:
    return _visible_uids(_all_window_rows(), _load_seen())


def window_books() -> list[dict]:
    """Full book objects, in window order, restored from the library."""
    return library.get_books(window_uids())


def window_segments() -> list[dict]:
    """Per-batch progress for the batch header rows. Newest first."""
    rows = _all_window_rows()
    seen = _load_seen()
    grouped: dict[str, dict] = {}
    for _, ts in rows:
        key = str(ts)
        seg = grouped.setdefault(key, {
            "ts": ts, "total": 0, "seen": 0, "remaining": 0,
        })
        seg["total"] += 1
    for key, seg in grouped.items():
        seg["seen"] = min(seen.get(key, 0), seg["total"])
        seg["remaining"] = seg["total"] - seg["seen"]
    return [
        seg for _, seg in sorted(grouped.items(), key=lambda kv: -kv[1]["ts"])
        if seg["remaining"] > 0
    ]


def window_summary() -> dict:
    segs = window_segments()
    return {
        "total": sum(s["remaining"] for s in segs),
        "batches": len(segs),
        "segments": segs,
        "latest_batch_ts": segs[0]["ts"] if segs else 0.0,
        "oldest_batch_ts": segs[-1]["ts"] if segs else 0.0,
        "baseline_ts": baseline_ts(),
        "total_seen": sum(s["seen"] for s in segs),
    }


def mark_seen(uid: str, filtered: bool = False) -> dict:
    """「翻过的页标记已逛」: advance each touched batch to ``uid``'s position.

    ``uid`` is the LAST book on the current page, so this works regardless of
    which page the user is on. With a filter active the visible page is a
    subset and marking by position would also consume books the user never
    saw, so the caller disables it and the backend refuses as a second guard.
    """
    if filtered:
        return {"ok": False, "reason": "filtered"}
    rows = _all_window_rows()
    idx = next((i for i, (u, _) in enumerate(rows) if u == uid), -1)
    if idx < 0:
        return {"ok": False, "reason": "not_in_window"}
    seen = _load_seen()
    counts: dict[str, int] = defaultdict(int)
    for _, ts in rows[:idx + 1]:
        counts[str(ts)] += 1
    for key, n in counts.items():
        seen[key] = max(seen.get(key, 0), n)   # monotonic, never rewinds
    _write_seen(seen)
    return {
        "ok": True, "remaining": len(window_uids()),
        "segments": window_segments(),
    }


def dismiss_batch(ts: float) -> dict:
    """「整批收起」: mark one whole batch as browsed. Other batches untouched."""
    rows = _all_window_rows()
    target: str | None = None
    for _, t in rows:
        if abs(t - float(ts)) < 1e-6:
            target = str(t)
            break
    if target is None:
        return {"ok": False, "reason": "batch_not_found"}
    total = sum(1 for _, t in rows if str(t) == target)
    seen = _load_seen()
    seen[target] = max(seen.get(target, 0), total)
    _write_seen(seen)
    return {
        "ok": True, "dismissed": total, "remaining": len(window_uids()),
        "segments": window_segments(),
    }


# --- per-category update frequency -----------------------------------------

def record_check(per_category: dict[int, int], finished_at: float | None = None,
                 new_total: int = 0) -> dict:
    """Append ONE aggregate record after a successful check.

    Zero-new checks are recorded too: without them we could not tell "the site
    did not add anything" from "the panel was never opened". This is aggregate
    per-category book counts, never a user-book relation.
    """
    t = float(finished_at if finished_at is not None else time.time())
    per = {}
    for key, value in (per_category or {}).items():
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if n > 0:
            per[str(int(key))] = n
    history = _load_history()
    history.append({"t": t, "per": per, "new": int(new_total)})
    history = history[-MAX_HISTORY:]
    store.set_meta(HISTORY_KEY, json.dumps(history, ensure_ascii=False))
    store.set_meta(LAST_CHECK_KEY, str(t))
    return {"records": len(history), "at": t, "categories": len(per)}


def rates() -> tuple[dict[int, float], float]:
    """Return ({category_id: books/hour}, sampled hours).

    A linear cumulative rate: each check record stores the NEW unique uids
    that check found, so EVERY record (the first one included) feeds the
    numerator. The denominator is the elapsed time between the first and the
    last record; zero-new checks still lengthen that window, which is what
    keeps "the site added nothing" distinguishable from "never checked".
    No weights, no "active if > N" threshold.
    """
    history = _load_history()
    if len(history) < 2:
        return {}, 0.0
    hours = (history[-1]["t"] - history[0]["t"]) / 3600.0
    if hours <= 0:
        return {}, 0.0
    sums: dict[int, int] = defaultdict(int)
    for rec in history:
        for key, value in (rec.get("per") or {}).items():
            try:
                sums[int(key)] += int(value)
            except (TypeError, ValueError):
                continue
    return ({k: v / hours for k, v in sums.items() if v > 0}, hours)


def last_check_at() -> float:
    t = _float_meta(LAST_CHECK_KEY)
    return t if t > 0 else _snapshot_fetched_at()


# --- L2 adaptive page-depth plan ------------------------------------------

def _allocate_extra(weights: dict[int, float], budget: int) -> dict[int, int]:
    """Distribute `budget` extra pages proportionally, largest remainder first."""
    if budget <= 0 or not weights:
        return {c: 0 for c in weights}
    total = sum(weights.values()) or 1.0
    raw = {c: budget * w / total for c, w in weights.items()}
    base = {c: int(math.floor(v)) for c, v in raw.items()}
    left = budget - sum(base.values())
    order = sorted(weights, key=lambda c: (-(raw[c] - base[c]), -weights[c], c))
    for c in order[:max(0, left)]:
        base[c] += 1
    return base


def plan_catchup(cfg: dict, category_ids: list[int] | None = None,
                 now: float | None = None) -> dict:
    """Compute the L2 page budget. Pure math over local data, zero requests.

    * ``lambda_c``  = measured new books per hour for category c.
    * ``lambda_ref``= median of the ACTIVE categories' rates.
    * ``D_ref``     = max(1, ceil(lambda_ref * gap_hours / page_capacity)).
    * extra budget  = active_count * (D_ref - 1), allocated by lambda_c.
    * fast classes get more pages than D_ref, slow ones fewer, inactive ones 1
      (the home page already fetched by the normal 40-request check).
    * longer absence -> larger gap -> D_ref grows continuously. 5 pages is only
      the cold-start prior (user-measured median), never a per-class cap.
    """
    now = float(now if now is not None else time.time())
    capacity = max(1, int(cfg.get("catchup_page_capacity", DEFAULT_PAGE_CAPACITY)))
    ref_pages = max(1, int(cfg.get("catchup_ref_pages", DEFAULT_REF_PAGES)))
    cids = [int(c) for c in (category_ids or _cached_category_ids())]
    last = last_check_at()
    gap_h = max(0.0, (now - last) / 3600.0) if last > 0 else 0.0

    lam, sample_hours = rates()
    active = {c: lam.get(c, 0.0) for c in cids if lam.get(c, 0.0) > 0}
    cold_start = not active
    if cold_start:
        d_ref = ref_pages
        weights = {c: 1.0 for c in cids}
    else:
        lambda_ref = _median(list(active.values()))
        d_ref = max(1, math.ceil(lambda_ref * gap_h / capacity))
        weights = active

    extra_budget = len(weights) * (d_ref - 1)
    extra = _allocate_extra(weights, extra_budget)

    plans: dict[str, dict] = {}
    for c in cids:
        is_active = c in weights
        plans[str(c)] = {
            "pages": 1 + int(extra.get(c, 0)),
            "rate": round(weights.get(c, 0.0), 6),
            "active": is_active,
        }

    if cold_start:
        message = (f"尚无更新频次样本，暂按中位类 {d_ref} 页均分（冷启动先验）；"
                   f"积累几次「检查新书」后将按实测频次自动分配。")
    else:
        message = (f"活跃大类 {len(active)}/{len(cids)} 个，中位频次对应基准 {d_ref} 页；"
                   f"按各类更新频次分配，快类更深、慢类更浅。")

    return {
        "needed": bool(last > 0 and gap_h > 0 and extra_budget > 0),
        "cold_start": cold_start,
        "gap_hours": round(gap_h, 3),
        "sample_hours": round(sample_hours, 3),
        "last_check_at": last,
        "page_capacity": capacity,
        "d_ref": d_ref,
        "extra_requests": extra_budget,
        "active_categories": len(active),
        "total_categories": len(cids),
        "plans": plans,
        "message": message,
    }


# --- one-time orphan cleanup (approved in the v1.4 review) ----------------

def cleanup_orphans() -> dict:
    """Delete local state keys that no longer map to a book in ``books``.

    Only ORPHAN KEYS are removed; no book row is ever deleted. Clicked rows
    are user behaviour, so their removed keys are archived in meta instead of
    being silently lost. Idempotent, guarded by a meta flag.
    """
    if store.get_meta(CLEANUP_KEY) == "1":
        return {"skipped": True}
    uids = set(library.all_uids())
    report = {
        "skipped": False, "library_books": len(uids),
        "ingested_total": 0, "ingested_removed": 0,
        "subcat_total": 0, "subcat_removed": 0,
        "clicked_total": 0, "clicked_matched": 0, "clicked_orphans": [],
    }
    with store.connect() as conn:
        ingested_rows = conn.execute("SELECT book_key FROM ingested").fetchall()
        report["ingested_total"] = len(ingested_rows)
        orphan_ingested = [r[0] for r in ingested_rows if r[0] not in uids]
        for start in range(0, len(orphan_ingested), 400):
            chunk = orphan_ingested[start:start + 400]
            if not chunk:
                continue
            marks = ",".join("?" for _ in chunk)
            report["ingested_removed"] += conn.execute(
                f"DELETE FROM ingested WHERE book_key IN ({marks})", chunk
            ).rowcount

        subcat_rows = conn.execute(
            "SELECT key FROM cache WHERE key LIKE 'subcat:%'"
        ).fetchall()
        report["subcat_total"] = len(subcat_rows)
        orphan_subcat = []
        for r in subcat_rows:
            key = r[0]
            if key.startswith("subcat_fail:") or key.startswith("subcat_rate:"):
                continue
            if key[len("subcat:"):] not in uids:
                orphan_subcat.append(key)
        for start in range(0, len(orphan_subcat), 400):
            chunk = orphan_subcat[start:start + 400]
            if not chunk:
                continue
            marks = ",".join("?" for _ in chunk)
            report["subcat_removed"] += conn.execute(
                f"DELETE FROM cache WHERE key IN ({marks})", chunk
            ).rowcount

        clicked_rows = conn.execute("SELECT book_key FROM clicked").fetchall()
        report["clicked_total"] = len(clicked_rows)
        report["clicked_matched"] = sum(1 for r in clicked_rows if r[0] in uids)
        orphans = [r[0] for r in clicked_rows if r[0] not in uids]
        report["clicked_orphans"] = orphans
        for start in range(0, len(orphans), 400):
            chunk = orphans[start:start + 400]
            if not chunk:
                continue
            marks = ",".join("?" for _ in chunk)
            conn.execute(f"DELETE FROM clicked WHERE book_key IN ({marks})", chunk)

    store.set_meta(
        "window_clicked_orphans_v1",
        json.dumps(report["clicked_orphans"], ensure_ascii=False),
    )
    store.set_meta(CLEANUP_KEY, "1")
    return report
