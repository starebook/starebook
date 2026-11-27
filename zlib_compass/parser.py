from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from . import i18n

CATEGORY_RE = re.compile(r"/category/(\d+)(?:/[^?\"']*)?(?:\?|$)")
BOOK_RE = re.compile(r"/book/([^/]+)/([^\"?#]+)")
YEAR_RE = re.compile(r"(?:年\s*:\s*|Year\s*:\s*)(\d{4})")
LANG_RE = re.compile(r"(?:语言\s*:\s*|Language\s*:\s*)([^\s,，;；]+)")
FORMAT_RE = re.compile(r"(?:文件\s*:\s*|File\s*:\s*)([A-Za-z0-9]+)")
NOISE = ("已下载", "Downloaded", "添加到我的图书馆")


def parse_categories(html: str) -> list[dict]:
    """Parse /categories into [{id, name, url_path}]."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[int, dict] = {}
    for a in soup.select('a[href*="/category/"]'):
        href = a.get("href", "")
        match = CATEGORY_RE.search(href)
        if not match:
            continue
        cat_id = int(match.group(1))
        name = re.sub(r"\s*\(\d+\)\s*$", "", a.get_text(" ", strip=True)).strip()
        if not name or cat_id in found:
            continue
        found[cat_id] = {
            "id": cat_id,
            "name": name,
            "path": f"/category/{cat_id}",
        }
    return list(found.values())


def parse_category_tree(html: str) -> list[dict]:
    """Parse /categories into parent groups with their subcategories.

    The site renders <h3 class="category-name"> followed by a <ul> of
    <li class="subcategory-name"> items. Used by the category picker so a
    parent can select all of its children.
    """
    soup = BeautifulSoup(html, "html.parser")
    tree: list[dict] = []
    for box in soup.select(".subcategories-container"):
        heading = box.select_one("h3.category-name")
        if heading is None:
            continue
        link = heading.select_one('a[href*="/category/"]')
        match = CATEGORY_RE.search(link.get("href", "")) if link else None
        if not match:
            continue
        children: list[dict] = []
        for li in box.select("li.subcategory-name"):
            child_link = li.select_one('a[href*="/category/"]')
            child_match = CATEGORY_RE.search(child_link.get("href", "")) if child_link else None
            if not child_match:
                continue
            name = re.sub(
                r"\s*\(\d+\)\s*$", "", child_link.get_text(" ", strip=True)
            ).strip()
            if name:
                children.append({
                    "id": int(child_match.group(1)), "name": name,
                    "zh": i18n.translate(name),
                })
        parent_name = heading.get_text(" ", strip=True).strip()
        tree.append({
            "id": int(match.group(1)),
            "name": parent_name,
            "zh": i18n.translate(parent_name),
            "children": children,
        })
    if tree:
        return tree
    # Fallback for mirrors with a flat category page.
    return [{"id": c["id"], "name": c["name"],
             "zh": i18n.translate(c["name"]), "children": []}
            for c in parse_categories(html)]


def large_cover(url: str) -> str:
    """Upgrade the site's 100px thumbnail URL to its 600px variant.

    The public cover CDN exposes the same image under covers100 / covers200 /
    covers300 / covers600 / covers1000. Only rewrite real cover paths; the
    site's local placeholder must be left alone.
    """
    if not url or "/covers100/" not in url:
        return url
    return url.replace("/covers100/", "/covers600/", 1)


def _clean_title(raw: str, authors: list[str]) -> str:
    title = raw
    for noise in NOISE:
        title = title.replace(noise, " ")
    for author in authors:
        if author:
            title = title.replace(author, " ")
    title = re.sub(r"\s+", " ", title).strip()
    return title


def parse_books(html: str, base_url: str, category: dict, limit: int = 30) -> list[dict]:
    """Parse a category listing into book dicts.

    The observed Z-Library template uses <z-bookcard href="/book/<hash>/<slug>.html">.
    A generic fallback supports templates that only expose <a href="/book/...">.
    """
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.find_all("z-bookcard")
    if not cards:
        cards = []
        for a in soup.select('a[href^="/book/"]'):
            parent = a.find_parent(["div", "article", "li"])
            if parent is not None and parent not in cards:
                cards.append(parent)

    books: list[dict] = []
    seen: set[str] = set()
    for index, card in enumerate(cards):
        href = card.get("href") if card.name == "z-bookcard" else None
        if not href:
            anchor = card.select_one('a[href^="/book/"]')
            href = anchor.get("href") if anchor else None
        if not href:
            continue
        match = BOOK_RE.search(href)
        if not match:
            continue
        book_key = match.group(1)
        if book_key in seen:
            continue
        seen.add(book_key)

        text = card.get_text(" ", strip=True)
        is_card = card.name == "z-bookcard"

        # Attribute-based fields (the real Z-Library template exposes these).
        attr_year = card.get("year", "") if is_card else ""
        attr_lang = card.get("language", "") if is_card else ""
        attr_fmt = card.get("extension", "") if is_card else ""
        attr_pub = card.get("publisher", "") if is_card else ""
        attr_size = card.get("filesize", "") if is_card else ""
        # Numeric book id is a global, monotonic key across categories — the
        # category-local added_rank alone cannot express a global "latest".
        book_id = card.get("id", "") if is_card else ""
        try:
            global_id = int(book_id)
        except (TypeError, ValueError):
            global_id = 0

        # Slot-based title/author (rendered inside <z-bookcard>).
        slot_title = card.select_one('[slot="title"]')
        slot_author = card.select_one('[slot="author"]')
        if slot_author and slot_author.get_text(strip=True):
            authors = [slot_author.get_text(" ", strip=True)]
        else:
            authors = [
                a.get_text(" ", strip=True)
                for a in card.select('a[href^="/author/"]')
                if a.get_text(strip=True)
            ]

        anchors = [
            a.get_text(" ", strip=True)
            for a in card.select('a[href^="/book/"]')
            if a.get_text(strip=True)
        ]
        if slot_title and slot_title.get_text(strip=True):
            raw_title = slot_title.get_text(" ", strip=True)
        elif anchors:
            raw_title = max(anchors, key=len)
        else:
            raw_title = text
        title = _clean_title(raw_title, authors) or text[:80]

        publisher = attr_pub or next(
            (
                a.get_text(" ", strip=True)
                for a in card.select('a[href^="/publisher/"]')
                if a.get_text(strip=True)
            ),
            "",
        )
        year_match = YEAR_RE.search(text)
        lang_match = LANG_RE.search(text)
        fmt_match = FORMAT_RE.search(text)
        year_value = (
            int(attr_year)
            if attr_year and attr_year.isdigit()
            else (int(year_match.group(1)) if year_match else None)
        )
        # Normalize at the source so English and zh mirrors produce the same
        # Chinese label (and the filter values stay stable across mirrors).
        lang_value = i18n.translate_language(
            attr_lang or (lang_match.group(1) if lang_match else "")
        )
        fmt_value = (
            attr_fmt.upper()
            if attr_fmt
            else (fmt_match.group(1).upper() if fmt_match else "")
        )

        # Cover images are lazy-loaded via data-src on the real site. We only
        # store the public CDN URL; the browser fetches the image itself.
        cover_img = card.select_one("img[data-src]") or card.select_one("img[src]")
        cover_raw = (
            (cover_img.get("data-src") or cover_img.get("src") or "")
            if cover_img else ""
        )
        cover = urljoin(base_url, cover_raw) if cover_raw else ""

        books.append(
            {
                "book_key": book_key,
                "title": title,
                "authors": authors,
                "publisher": publisher,
                "year": year_value,
                "language": lang_value,
                "format": fmt_value,
                "size": attr_size,
                "category": category["name"],
                "category_zh": i18n.translate(category["name"]),
                "category_id": category["id"],
                "cover": cover,
                "cover_large": large_cover(cover),
                "global_id": global_id,
                "added_rank": index + 1,
                "path": href if href.startswith("/") else "/" + href.lstrip("/"),
                "url": urljoin(base_url, href),
            }
        )
        if len(books) >= limit:
            break
    return books
