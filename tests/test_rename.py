"""StareBook rename regressions, especially data-directory compatibility."""

from pathlib import Path

import pytest

from starebook import __version__, config, web


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("STAREBOOK_HOME", raising=False)
    monkeypatch.delenv("ZLIB_COMPASS_HOME", raising=False)
    return tmp_path


def _with_db(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "state.db").touch()
    return path


def test_legacy_library_is_kept_when_new_dir_is_missing(home):
    old = _with_db(home / ".config" / "zlib-compass")
    assert config.resolve_app_dir() == old


def test_empty_new_directory_does_not_hide_legacy_library(home):
    old = _with_db(home / ".config" / "zlib-compass")
    (home / ".config" / "starebook").mkdir(parents=True)  # exists, no state.db
    assert config.resolve_app_dir() == old


def test_new_library_wins_when_it_has_a_database(home):
    _with_db(home / ".config" / "zlib-compass")
    new = _with_db(home / ".config" / "starebook")
    assert config.resolve_app_dir() == new


def test_fresh_install_uses_new_directory(home):
    assert config.resolve_app_dir() == home / ".config" / "starebook"


def test_starebook_home_takes_priority_over_legacy_env(home, monkeypatch):
    monkeypatch.setenv("STAREBOOK_HOME", str(home / "explicit-new"))
    monkeypatch.setenv("ZLIB_COMPASS_HOME", str(home / "explicit-old"))
    assert config.resolve_app_dir() == home / "explicit-new"


def test_legacy_env_is_still_supported(home, monkeypatch):
    monkeypatch.setenv("ZLIB_COMPASS_HOME", str(home / "explicit-old"))
    assert config.resolve_app_dir() == home / "explicit-old"


def test_empty_env_values_are_ignored(home, monkeypatch):
    old = _with_db(home / ".config" / "zlib-compass")
    monkeypatch.setenv("STAREBOOK_HOME", "")
    monkeypatch.setenv("ZLIB_COMPASS_HOME", "")
    assert config.resolve_app_dir() == old


def test_public_brand_identifiers():
    # Do not pin the exact number here: a version bump must not fail the brand
    # test. The changelog check is what actually catches a forgotten bump.
    assert __version__.count(".") == 2
    assert all(part.isdigit() for part in __version__.split("."))
    root = Path(__file__).resolve().parents[1]
    assert f"## v{__version__}" in (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert config.__name__ == "starebook.config"
    assert web.app.title == "StareBook"
    assert "<title>StareBook</title>" in web.HTML
    assert "<h1>StareBook</h1>" in web.HTML
