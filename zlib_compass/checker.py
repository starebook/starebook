from __future__ import annotations

import threading
import uuid
from typing import Callable

from . import addresses, store
from .config import load_config, save_config
from .netenv import effective_proxy

_tasks: dict[str, dict] = {}
_lock = threading.Lock()


def start(urls: list[str], auto_switch: bool | None = None) -> str:
    """Start a background connectivity check and return its task id.

    The task keeps running even if the caller closes the modal / page polling.
    """
    task_id = uuid.uuid4().hex[:10]
    with _lock:
        _tasks[task_id] = {
            "state": "running",
            "results": [],
            "total": len(urls),
            "cancel": threading.Event(),
        }
    thread = threading.Thread(
        target=_run, args=(task_id, list(urls), auto_switch), daemon=True
    )
    thread.start()
    return task_id


def _run(task_id: str, urls: list[str], auto_switch: bool | None) -> None:
    with _lock:
        task = _tasks[task_id]
    cfg = load_config()
    proxy = effective_proxy(cfg)
    timeout = float(cfg.get("timeout", 15))
    cancel_event = task["cancel"]

    for url in urls:
        if cancel_event.is_set():
            with _lock:
                task["state"] = "cancelled"
            return
        result = addresses.probe(url, timeout=timeout, proxy=proxy)
        with _lock:
            task["results"].append(result)
        # Persist each result immediately so the UI can show progress live.
        store.save_probes([result])

    with _lock:
        task["state"] = "done"

    should_switch = cfg.get("auto_switch", True) if auto_switch is None else auto_switch
    if should_switch:
        healthy = [r for r in task["results"] if r["ok"]]
        if healthy:
            cfg2 = load_config()
            if not any(r["url"] == cfg2.get("selected") for r in healthy):
                cfg2["selected"] = healthy[0]["url"]
                save_config(cfg2)


def status(task_id: str) -> dict:
    with _lock:
        task = _tasks.get(task_id)
        if not task:
            return {"state": "missing", "results": [], "total": 0}
        return {
            "state": task["state"],
            "results": list(task["results"]),
            "total": task["total"],
        }


def cancel(task_id: str) -> bool:
    with _lock:
        task = _tasks.get(task_id)
        if not task or task["state"] != "running":
            return False
        task["cancel"].set()
        return True
