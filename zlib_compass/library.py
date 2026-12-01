"""Book library (v1.3): stable IDs, immutable facts, per-mirror links.

Why this module exists
----------------------
In v1.2 every local fact (clicked, first-seen, subcategory backfill) was keyed
by ``book_key`` -- the 10-character hash inside ``/book/<hash>/<slug>.html``.
Real mirrors encode that hash per domain: the SAME book has global_id 129527424
on both mirrors but a different hash, and swapping the host into an old path
yields a hard ``302 -> /`` (measured 2026-12-01). So switching mirrors used to
silently wipe all local state.

v1.3 makes the book itself the source of truth:

* ``book_uid = <source>:<source_id>`` (e.g. ``zlib:129527424``). The namespace
  is deliberately NOT the site's raw id, so a future Anna's Archive / SaaS
  shared library can add ``aa:...`` without colliding.
* ``fingerprint`` = hash of normalised title | authors | year | format. It is
  the fallback identity for books with no site id, and the cross-source join
  key for later.
* ``refs`` = ``{base: {hash, path, url, seen_at}}``. Links are per-domain
  facts, not identity. Switching mirrors only looks up a different ref.
* Books and categories are immutable facts. Re-fetching, checking for new
  books and switching mirrors may add NEW books / fill EMPTY fields, but never
  rewrite an existing book's title, author, year or category.

Only public listing/detail pages are involved: no login, no download, no quota
bypass.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from urllib.parse import urlparse

from . import store

SOURCE = "zlib"
MIGRATION_META_KEY = "library_migrated_v1"


# --- identity --------------------------------------------------------------

def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def fingerprint(book: dict) -> str:
    """Content identity, used when the site exposes no numeric id."""
    authors = book.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    parts = [
        _norm(book.get("title")),
        "|".join(sorted(_norm(a) for a in authors)),
        _norm(book.get("year")),
        _norm(book.get("format")),
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def book_uid(book: dict) -> str:
    """Stable, namespaced identity. Never the site id alone."""
    explicit = book.get("book_uid")
    if explicit:
        return str(explicit)
    try:
        gid = int(book.get("global_id") or 0)
    except (TypeError, ValueError):
        gid = 0
    if gid > 0:
        return f"{SOURCE}:{gid}"
    return f"{SOURCE}:fp:{fingerprint(book)}"


def key_of(book: dict) -> str:
    """Key used by local state tables (clicked / ingested / subcat cache).

    Production books carry ``book_uid``. Legacy books and unit-test fixtures
    only have ``book_key``; falling back keeps those paths working while the
    real app gets a domain-independent key.
    """
    return str(book.get("book_uid") or book.get("book_key") or "")


# --- refs ------------------------------------------------------------------

def _base_of(url: str) -> str:
    parsed = urlparse(url or "")
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return ""


def ref_for(book: dict, base: str, now: float | None = None) -> dict | None:
    """One domain's link for this book, derived from a parsed listing card."""
    path = (book.get("path") or "").strip()
    if not path:
        url = book.get("url") or ""
        if not url:
            return None
        path = urlparse(url).path
    if not path.startswith("/"):
        path = "/" + path
    url = (book.get("url") or "").strip() or (base + path)
    return {
        "hash": str(book.get("book_key") or ""),
        "path": path,
        "url": url,
        "seen_at": time.time() if now is None else now,
    }


def normalize_books(books: list[dict], base: str, now: float | None = None) -> list[dict]:
    """Attach a stable uid and the current mirror's ref, in place.

    Safe to call on books restored from the library too: an existing ref is
    refreshed (seen_at) but never replaced with a cross-domain hash.
    """
    stamp = time.time() if now is None else now
    for book in books:
        book["book_uid"] = book_uid(book)
        refs = book.get("refs")
        if not isinstance(refs, dict):
            refs = {}
        incoming = ref_for(book, base, stamp)
        if incoming:
            # A book restored from a v1.2 cache carries a hash that belongs to
            # the mirror which produced it, NOT to `base`. File the ref under
            # the URL's real host: recording it under the new host would
            # recreate the exact cross-domain 302 we are avoiding. Books from
            # the library already have refs; this just refreshes seen_at.
            target = _base_of(book.get("url") or "") or base
            previous = refs.get(target) if isinstance(refs.get(target), dict) else None
            if previous:
                incoming = {**previous, "seen_at": stamp}
            refs[target] = incoming
        book["refs"] = refs
        book.setdefault("book_key", "")
    return books


def resolve_url(book: dict, base: str) -> tuple[str, str | None]:
    """Return (url, fallback_base) for the currently selected mirror.

    ``fallback_base`` is None when the current mirror has its own ref (the
    normal case after a fetch). Otherwise we return the most recently seen
    WORKING native link, because splicing an old hash onto a new host is a
    guaranteed 302 back to the homepage.
    """
    refs = book.get("refs")
    if not isinstance(refs, dict):
        return (book.get("url") or ""), _base_of(book.get("url") or "")
    own = refs.get(base)
    if isinstance(own, dict) and own.get("url"):
        return own["url"], None
    usable = [
        (k, v) for k, v in refs.items()
        if isinstance(v, dict) and v.get("url")
    ]
    if usable:
        best = max(usable, key=lambda kv: float(kv[1].get("seen_at") or 0))
        return best[1]["url"], best[0]
    return (book.get("url") or ""), _base_of(book.get("url") or "")


# --- schema ----------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS books (
    book_uid        TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    fingerprint     TEXT NOT NULL,
    title           TEXT,
    authors         TEXT,
    publisher       TEXT,
    year            INTEGER,
    language        TEXT,
    format          TEXT,
    size            TEXT,
    category        TEXT,
    category_id     INTEGER,
    cover           TEXT,
    cover_large     TEXT,
    global_id       INTEGER,
    added_rank      INTEGER,
    refs            TEXT NOT NULL DEFAULT '{}',
    subcategory_ids TEXT,
    first_seen_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_books_fingerprint ON books(fingerprint);
CREATE INDEX IF NOT EXISTS idx_books_global_id   ON books(global_id);
"""


# --- persistence -----------------------------------------------------------

def _json(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value or [], ensure_ascii=False)


def _row(book: dict, refs: dict, now: float) -> tuple:
    uid = book["book_uid"]
    source_id = uid.split(":", 1)[1] if ":" in uid else uid
    return (
        uid,
        SOURCE,
        source_id,
        book.get("fingerprint") or fingerprint(book),
        book.get("title") or "",
        _json(book.get("authors")),
        book.get("publisher") or "",
        book.get("year"),
        book.get("language") or "",
        book.get("format") or "",
        book.get("size") or "",
        book.get("category") or "",
        book.get("category_id"),
        book.get("cover") or "",
        book.get("cover_large") or "",
        int(book.get("global_id") or 0),
        int(book.get("added_rank") or 0),
        json.dumps(refs, ensure_ascii=False),
        now,
    )


UPSERT_SQL = """
INSERT INTO books (
    book_uid, source, source_id, fingerprint, title, authors, publisher,
    year, language, format, size, category, category_id, cover, cover_large,
    global_id, added_rank, refs, first_seen_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(book_uid) DO UPDATE SET
    /* Immutable facts: only ever fill an EMPTY value, never overwrite. */
    title       = COALESCE(NULLIF(books.title, ''), excluded.title),
    authors     = CASE WHEN books.authors IN ('', '[]', 'null') THEN excluded.authors ELSE books.authors END,
    publisher   = COALESCE(NULLIF(books.publisher, ''), excluded.publisher),
    year        = COALESCE(books.year, excluded.year),
    language    = COALESCE(NULLIF(books.language, ''), excluded.language),
    format      = COALESCE(NULLIF(books.format, ''), excluded.format),
    size        = COALESCE(NULLIF(books.size, ''), excluded.size),
    category    = COALESCE(NULLIF(books.category, ''), excluded.category),
    category_id = COALESCE(books.category_id, excluded.category_id),
    cover       = COALESCE(NULLIF(books.cover, ''), excluded.cover),
    cover_large = COALESCE(NULLIF(books.cover_large, ''), excluded.cover_large),
    global_id   = CASE WHEN books.global_id = 0 THEN excluded.global_id ELSE books.global_id END,
    added_rank  = CASE WHEN books.added_rank = 0 THEN excluded.added_rank ELSE books.added_rank END,
    /* Links and classification are the two fields that MAY grow. */
    refs            = excluded.refs,
    subcategory_ids = COALESCE(books.subcategory_ids, excluded.subcategory_ids)
"""


def upsert(books: list[dict], base: str, now: float | None = None) -> int:
    """Add new books; merge refs; fill empty fields. Returns new-book count.

    This is the ONLY write path for book facts. There is deliberately no
    "full update" mode for users: facts do not change when a mirror changes.
    """
    if not books:
        return 0
    stamp = time.time() if now is None else now
    normalize_books(books, base, stamp)
    uids = [b["book_uid"] for b in books]
    existing: dict[str, dict] = {}
    with store.connect() as conn:
        for start in range(0, len(uids), 400):
            chunk = uids[start : start + 400]
            marks = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT book_uid, refs FROM books WHERE book_uid IN ({marks})", chunk
            ):
                try:
                    existing[row["book_uid"]] = json.loads(row["refs"] or "{}")
                except (json.JSONDecodeError, TypeError):
                    existing[row["book_uid"]] = {}
        rows = []
        for book in books:
            uid = book["book_uid"]
            merged = dict(existing.get(uid, {}))
            for domain, ref in (book.get("refs") or {}).items():
                old = merged.get(domain) if isinstance(merged.get(domain), dict) else None
                merged[domain] = {**(old or {}), **ref} if old else ref
            rows.append(_row(book, merged, stamp))
        conn.executemany(UPSERT_SQL, rows)
    # `existing` only contains ids from THIS batch that were already present,
    # so the difference is exactly the number of newly inserted books.
    return len(set(uids) - set(existing))


def _decode(row) -> dict:
    book = dict(row)
    for field in ("authors", "refs", "subcategory_ids"):
        raw = book.get(field)
        if raw is None or raw == "":
            book[field] = None if field == "subcategory_ids" else ([] if field == "authors" else {})
            continue
        try:
            book[field] = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            book[field] = None if field == "subcategory_ids" else ([] if field == "authors" else {})
    refs = book.get("refs") or {}
    own = next(iter(refs.values()), None)
    book["book_key"] = (own or {}).get("hash", "")
    book["path"] = (own or {}).get("path", "")
    book["url"] = (own or {}).get("url", "")
    return book


def get_books(uids: list[str]) -> list[dict]:
    """Restore full book objects in the exact order of ``uids``."""
    if not uids:
        return []
    found: dict[str, dict] = {}
    with store.connect() as conn:
        for start in range(0, len(uids), 400):
            chunk = uids[start : start + 400]
            marks = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT * FROM books WHERE book_uid IN ({marks})", chunk
            ):
                found[row["book_uid"]] = _decode(row)
    return [found[uid] for uid in uids if uid in found]


def all_uids() -> list[str]:
    with store.connect() as conn:
        return [r[0] for r in conn.execute("SELECT book_uid FROM books")]


def count() -> int:
    with store.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]


def touch_ref(uid: str, base: str, url: str) -> None:
    """Confirm a native detail link still works (and collect it if new).

    The backfill rotates across mirrors; opening a book page on a domain is
    proof that domain's ref is live. New per-domain hashes are primarily
    collected by 检查新书 (which parses listing cards), but a ref discovered
    here is recorded too, so the outbound link never needs a cross-domain
    splice.
    """
    if not uid or not base or not url:
        return
    path = urlparse(url).path
    segments = path.split("/")
    hash_part = segments[2] if len(segments) > 2 and segments[1] == "book" else ""
    now = time.time()
    with store.connect() as conn:
        row = conn.execute(
            "SELECT refs FROM books WHERE book_uid = ?", (uid,)
        ).fetchone()
        if not row:
            return
        try:
            refs = json.loads(row["refs"] or "{}")
        except (json.JSONDecodeError, TypeError):
            refs = {}
        existing = refs.get(base)
        if isinstance(existing, dict):
            existing["seen_at"] = now
        else:
            refs[base] = {
                "hash": hash_part, "path": path, "url": url, "seen_at": now,
            }
        conn.execute(
            "UPDATE books SET refs = ? WHERE book_uid = ?",
            (json.dumps(refs, ensure_ascii=False), uid),
        )


def set_subcategories(uid: str, ids: list[int]) -> None:
    """Only fill an un-classified book. Never overwrite a known category."""
    with store.connect() as conn:
        conn.execute(
            "UPDATE books SET subcategory_ids = ? WHERE book_uid = ? "
            "AND subcategory_ids IS NULL",
            (json.dumps(ids), uid),
        )


def subcategory_map() -> dict[str, list[int]]:
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT book_uid, subcategory_ids FROM books "
            "WHERE subcategory_ids IS NOT NULL"
        ).fetchall()
    result = {}
    for row in rows:
        try:
            result[row["book_uid"]] = json.loads(row["subcategory_ids"])
        except (json.JSONDecodeError, TypeError):
            continue
    return result


# --- one-time migration from v1.2 -----------------------------------------

LEGACY_DIGEST_PREFIXES = ("digest:v4:", "digest:v3:", "digest:v2:", "digest:", "digest:lastgood:")


def _legacy_payloads() -> list[tuple[str, dict, float]]:
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT key, payload, fetched_at FROM cache WHERE key LIKE 'digest:%'"
        ).fetchall()
    out = []
    for row in rows:
        key = row["key"]
        if ":zh:" in key:
            continue
        try:
            data = json.loads(row["payload"])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("books"):
            out.append((key, data, row["fetched_at"]))
    return out


def migrate_legacy() -> dict:
    """Import v1.2 digest caches into the library and re-key local state.

    Idempotent: guarded by a meta flag. Old rows are re-keyed, not deleted, so
    a failed mid-migration cannot lose clicked / first-seen history.
    """
    if store.get_meta(MIGRATION_META_KEY):
        return {"skipped": True}
    payloads = _legacy_payloads()
    mapping: dict[str, str] = {}
    imported = 0
    for key, data, fetched in payloads:
        base = data.get("base") or _base_of(
            (data.get("books") or [{}])[0].get("url") or ""
        )
        books = data.get("books") or []
        for book in books:
            old = book.get("book_key")
            if old:
                mapping[old] = book_uid(book)
        if base:
            imported += upsert(books, base, fetched)

    # Re-key local state in place (the tables keep their column name; only the
    # VALUES change from a per-domain hash to a stable book_uid).
    moved_clicked = moved_ingested = moved_subcat = 0
    with store.connect() as conn:
        for old, uid in mapping.items():
            if old == uid:
                continue
            # Copy-then-delete: if the uid row already exists (user clicked the
            # book after the upgrade), INSERT OR IGNORE keeps the newer record
            # and the old hash row is still cleaned up.
            moved_clicked += conn.execute(
                "INSERT OR IGNORE INTO clicked(book_key, clicked_at) "
                "SELECT ?, clicked_at FROM clicked WHERE book_key = ?",
                (uid, old),
            ).rowcount
            conn.execute("DELETE FROM clicked WHERE book_key = ?", (old,))
            moved_ingested += conn.execute(
                "INSERT OR IGNORE INTO ingested(book_key, first_seen_at, baseline) "
                "SELECT ?, first_seen_at, baseline FROM ingested WHERE book_key = ?",
                (uid, old),
            ).rowcount
            conn.execute("DELETE FROM ingested WHERE book_key = ?", (old,))
        rows = conn.execute(
            "SELECT key, payload FROM cache WHERE key LIKE 'subcat:%' "
            "AND key NOT LIKE 'subcat_fail:%' AND key NOT LIKE 'subcat_rate:%'"
        ).fetchall()
        for row in rows:
            old = row["key"][len("subcat:"):]
            uid = mapping.get(old)
            if not uid or uid == old:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO cache(key, payload, fetched_at) "
                "SELECT ?, payload, fetched_at FROM cache WHERE key = ?",
                (f"subcat:{uid}", row["key"]),
            )
            conn.execute("DELETE FROM cache WHERE key = ?", (row["key"],))
            moved_subcat += 1
    store.set_meta(MIGRATION_META_KEY, "1")
    return {
        "skipped": False,
        "digests": len(payloads),
        "mapped_keys": len(mapping),
        "imported_books": imported,
        "library_books": count(),
        "moved_clicked": moved_clicked,
        "moved_ingested": moved_ingested,
        "moved_subcat": moved_subcat,
    }
