from pathlib import Path

from zlib_compass.parser import parse_books, parse_categories

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_parse_categories():
    html = (FIXTURES / "categories.html").read_text(encoding="utf-8")
    categories = parse_categories(html)
    assert [c["id"] for c in categories] == [1, 40, 2, 9]
    assert categories[1]["name"] == "Architecture"
    assert categories[2]["path"] == "/category/2"


def test_parse_books():
    html = (FIXTURES / "category.html").read_text(encoding="utf-8")
    books = parse_books(html, "https://zh.z-lib.gd", {"id": 2, "name": "Astronomy"})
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
    assert first["url"].startswith("https://zh.z-lib.gd/book/")


def test_parse_books_limit():
    html = (FIXTURES / "category.html").read_text(encoding="utf-8")
    books = parse_books(html, "https://a.test", {"id": 1, "name": "A"}, limit=2)
    assert len(books) == 2
