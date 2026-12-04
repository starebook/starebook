"""v1.4 L2: explicit, rate-adaptive catch-up paging after an absence.

The user must click 「开始补漏」 before ANY extra request is sent. Page depth
comes from ``window.plan_catchup()`` (proportional to measured per-category
update rates), but it is only a target: every class stops naturally at an
already-known uid, an empty page, a throttle response, or a user cancel.
Books found on each page are written immediately, so stopping never loses them.

No login, no download, no quota endpoint is ever touched.
"""

from __future__ import annotations

import threading
import time

from . import library, store, window
from .config import normalize_url
from .fetcher import RateLimited, fetch_page
from .parser import parse_books

_task: dict = {
    "state": "idle",       # idle | running | done | cancelled | rate_limited
    "total": 0,            # planned EXTRA page requests
    "done": 0,
    "requests": 0,
    "new_books": 0,
    "classes": 0,
    "per_class": {},
    "errors": [],
    "rate_limited": False,
    "started_at": 0.0,
    "finished_at": 0.0,
    "cancel": threading.Event(),
}
_lock = threading.Lock()


# Only JSON-safe fields are exposed. `_task["cancel"]` is an internal
# threading.Event: returning it makes FastAPI's pydantic response serializer
# raise (a 500 on BOTH /api/catchup/status and /api/view, because /api/view
# embeds catchup_task). Direct function-call unit tests never catch this --
# it only shows up over a real HTTP request/response cycle.
_PUBLIC_STATUS_FIELDS = (
    "state", "total", "done", "requests", "new_books", "classes",
    "rate_limited", "started_at", "finished_at",
)


def status() -> dict:
    with _lock:
        return {
            **{k: _task[k] for k in _PUBLIC_STATUS_FIELDS},
            "per_class": {k: dict(v) for k, v in _task["per_class"].items()},
            "errors": list(_task["errors"]),
        }


def cancel() -> bool:
    with _lock:
        if _task["state"] != "running":
            return False
        _task["cancel"].set()
        return True


def start(cfg: dict, plan: dict | None = None) -> dict:
    """Start the background job. Idempotent; refuses a zero-budget plan."""
    plan = plan or window.plan_catchup(cfg)
    with _lock:
        if _task["state"] == "running":
            return status()
        if not plan.get("extra_requests"):
            return {"ok": False, "reason": "no_budget", "plan": plan}
        event = threading.Event()
        _task.update(
            state="running", total=int(plan["extra_requests"]), done=0,
            requests=0, new_books=0, classes=0, per_class={}, errors=[],
            rate_limited=False, started_at=time.time(), finished_at=0.0,
            cancel=event,
        )
    thread = threading.Thread(
        target=_run, args=(dict(cfg), plan, event), daemon=True
    )
    thread.start()
    return {"ok": True, **status()}


def _run(cfg: dict, plan: dict, event: threading.Event) -> None:
    state, errors = "done", []
    base = normalize_url(cfg["selected"])
    capacity = int(plan.get("page_capacity") or 50)
    existing = set(library.all_uids())
    # One catch-up round = ONE batch. Stamping each page with its own
    # time.time() used to fragment a single round into a dozen batch rows in
    # the new-books stream, which made the per-batch segment model meaningless.
    batch_ts = time.time()
    requests = new_books = 0
    per_class: dict[str, dict] = {}
    rate_limited = False
    halt = False

    try:
        pause = max(0.0, float(cfg.get("catchup_class_pause", 0.35)))
    except (TypeError, ValueError):
        pause = 0.35

    try:
        for cid_str, spec in (plan.get("plans") or {}).items():
            if halt or event.is_set():
                break
            try:
                cid = int(cid_str)
            except (TypeError, ValueError):
                continue
            depth = max(1, int(spec.get("pages", 1)))
            if depth <= 1:
                continue
            category = {
                "id": cid, "name": str(cid), "path": f"/category/{cid}",
            }
            pages_fetched = 0
            class_new = 0
            stop_reason = "depth"

            for page in range(2, depth + 1):
                if event.is_set():
                    stop_reason = "cancelled"
                    break
                url = f"{base}/category/{cid}?order=date&page={page}"
                try:
                    html = fetch_page(url, cfg, cache_html=False)
                except RateLimited as exc:
                    rate_limited = True
                    stop_reason = "rate_limited"
                    errors.append(str(exc))
                    halt = True
                    break
                except Exception as exc:
                    stop_reason = "error"
                    errors.append(f"类 {cid} 第 {page} 页：{exc}")
                    break
                # A delivered page is a spent request even when it parses empty:
                # an empty last page is a NORMAL stop, not a failed request.
                # Throttled/error responses above never reach this line, so the
                # site never served them and they stay out of the count.
                requests += 1
                pages_fetched += 1
                with _lock:
                    _task["requests"] = requests
                    _task["done"] = requests

                items = parse_books(html, base, category, capacity)
                if not items:
                    # Past the last page of this class. No page cache is written
                    # (an empty/challenge body must never poison later loads).
                    stop_reason = "empty_page"
                    break

                fresh, known = [], 0
                for book in items:
                    uid = library.book_uid(book)
                    if uid in existing:
                        known += 1
                    else:
                        fresh.append(book)
                if fresh:
                    library.upsert(fresh, base, batch_ts)
                    existing.update(library.book_uid(b) for b in fresh)
                    new_books += len(fresh)
                    class_new += len(fresh)
                with _lock:
                    _task["new_books"] = new_books
                if known or not fresh:
                    # Reached the previous water line: deeper pages are older.
                    stop_reason = "known_uid"
                    break

            # Only classes that actually got a page back are reported. A class
            # throttled on its very first extra page contributed nothing and
            # must not inflate 已补漏类数; the global rate_limited flag and
            # errors already describe that situation.
            if pages_fetched:
                per_class[cid_str] = {
                    "pages": pages_fetched,
                    "new_books": class_new,
                    "stop_reason": stop_reason,
                    "target_pages": depth - 1,
                }
                with _lock:
                    _task["classes"] = len(per_class)
                    _task["per_class"] = dict(per_class)
            if event.is_set() or halt:
                break
            if pause:
                event.wait(pause)
    except Exception as exc:
        errors.append(f"补漏异常：{exc}")
    finally:
        with _lock:
            if event.is_set():
                state = "cancelled"
            elif rate_limited:
                state = "rate_limited"
            _task.update(
                state=state, requests=requests, new_books=new_books,
                classes=len(per_class), per_class=dict(per_class),
                errors=list(dict.fromkeys(errors)), rate_limited=rate_limited,
                done=requests, finished_at=time.time(),
            )
        # A successful catch-up is also a successful check: keep the water line
        # and the frequency sample honest for the next absence.
        if state in ("done", "cancelled") and requests:
            try:
                added: dict[int, int] = {}
                for cid_str, info in per_class.items():
                    if info["new_books"]:
                        added[int(cid_str)] = info["new_books"]
                window.record_check(added, finished_at=time.time(),
                                    new_total=new_books)
            except Exception:
                pass
