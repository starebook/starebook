from pathlib import Path

from starebook.addresses import describe_exception
from starebook.parser import large_cover, parse_books, parse_categories

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_parse_categories():
    html = (FIXTURES / "categories.html").read_text(encoding="utf-8")
    categories = parse_categories(html)
    assert [c["id"] for c in categories] == [1, 40, 2, 9]
    assert categories[1]["name"] == "Architecture"
    assert categories[2]["path"] == "/category/2"


def test_parse_books():
    html = (FIXTURES / "category.html").read_text(encoding="utf-8")
    books = parse_books(html, "https://books.example", {"id": 2, "name": "Astronomy"})
    assert len(books) == 3
    first = books[0]
    assert first["book_key"] == "NrYxKOqDP7"
    assert first["title"] == "Just Six Numbers: The Deep Forces That Shape the Universe"
    assert first["authors"] == ["Martin J. Rees"]
    assert first["publisher"] == "Basic Books"
    assert first["year"] == 2000
    assert first["language"] == "英语"
    assert first["format"] == "EPUB"
    assert first["added_rank"] == 1
    assert first["url"].startswith("https://books.example/book/")


def test_parse_books_limit():
    html = (FIXTURES / "category.html").read_text(encoding="utf-8")
    books = parse_books(html, "https://a.test", {"id": 1, "name": "A"}, limit=2)
    assert len(books) == 2


def test_parse_books_from_attributes():
    """Real Z-Library cards expose year/language/extension as attributes and title/author via slots."""
    html = """<div id="searchResultBox">
    <div class="book-item"><z-bookcard id="1" href="/book/ABC123/some-book.html"
        language="中文" year="2019" extension="pdf" publisher="Foo Press">
        <div slot="title">指端光阴</div><div slot="author">徐方芳</div>
    </z-bookcard></div></div>"""
    books = parse_books(html, "https://books.example", {"id": 40, "name": "Architecture"})
    assert len(books) == 1
    b = books[0]
    assert b["title"] == "指端光阴"
    assert b["authors"] == ["徐方芳"]
    assert b["year"] == 2019
    assert b["language"] == "中文"
    assert b["format"] == "PDF"
    assert b["publisher"] == "Foo Press"


def test_cover_and_category_zh():
    """Real cards expose a lazy-loaded cover via data-src; category names get Chinese labels."""
    html = """<div id="searchResultBox"><div class="book-item"><z-bookcard id="1"
        href="/book/ABC/some-book.html" language="Chinese" year="2019"
        extension="pdf" filesize="4.85 MB">
        <img data-src="https://cdn.example/cover.jpg">
        <div slot="title">指端光阴</div><div slot="author">徐方芳</div>
    </z-bookcard></div></div>"""
    books = parse_books(html, "https://a.test", {"id": 40, "name": "Architecture"})
    assert books[0]["cover"] == "https://cdn.example/cover.jpg"
    assert books[0]["category_zh"] == "建筑"


def test_large_cover_upgrades_only_real_cover_paths():
    small = "https://cdn.test/covers100/collections/userbooks/abc.jpg"
    assert large_cover(small) == small.replace("covers100", "covers600")
    placeholder = "https://site.test/img/cover-not-exists.png"
    assert large_cover(placeholder) == placeholder


def test_network_errors_are_explained_in_chinese():
    assert "网络不通" in describe_exception(ConnectionError("Connection refused"))
    assert "加密连接" in describe_exception(Exception("SSLError"))
    assert "超时" in describe_exception(TimeoutError("timed out"))
