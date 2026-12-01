"""Global test isolation: never read or write the user's real state.db.

`query_books` registers books into the local `ingested` table, so every test
that goes through it needs a throwaway database. Patching `store.DB_PATH`
(module-level binding used by `connect()`) is enough; `init_db()` creates the
schema including the new `ingested` table.
"""

import pytest

from zlib_compass import store, subcat


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "state.db")
    # v1.3: per-domain circuit breakers are module-level; keep tests isolated.
    monkeypatch.setattr(subcat, "_rate_paused_by_domain", {})
    store.init_db()
