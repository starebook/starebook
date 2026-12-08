# StareBook · 盯书机

> `Stare` means **keeping an eye on newly listed books** — not "Star", and not an e-book reader.

A **local-first compass for newly listed books** that never loses a book you have already seen. It is a compass, not a library manager: it discovers and points, never downloads, never asks for an account.

Everything stays on your machine. The default view (the *new-books stream*) is rendered entirely from the local database — it works with the network off.

[中文说明](README.md)

---

## What it does / does not

| Does | Does not |
|---|---|
| Reads **bibliographic metadata** from public category pages of a site you configure | Download or host any book file |
| Remembers every book seen locally and shows unvisited batches | Maintain a personal library or a cumulative reading list |
| Inline local preview card (title / cover / category / publisher / author) | Fetch full detail pages or full text |
| Sends you to the corresponding page on the site you configured | Log in on your behalf or touch account quotas |
| Fixed request budget, pacing, caching, explicit catch-up | Silently crawl in the background or run as a hosted service |

Unlike search-and-download tools, this answers: **"Since I last opened it, which new books haven't I browsed yet?"**

## Install

Requires Python 3.10+.

```bash
pipx install starebook        # recommended: isolated env, command on your PATH
# no pipx? python3 -m pip install --user pipx && pipx ensurepath
```

Or install into the current Python:

```bash
python3 -m pip install --user starebook     # Windows: py -m pip install --user starebook
```

Start it:

```bash
starebook serve
```

The browser opens `http://127.0.0.1:8765` automatically; **if it does not, copy the address printed in the terminal**.
Use `starebook serve --port 9000` for another port, or `--no-open` to skip the browser.

The server binds to loopback only — do not expose it to the public internet.

### First-run configuration

**No site address and no address-discovery source ship with the public build.** Which site to use, and whether to use one at all, is entirely your decision and your responsibility to verify.

The first launch shows a two-path card:

1. **I have a site address** — paste one per line and click "Save and check"; connectivity is checked immediately.
2. **I have an address-list page** — paste the page URL and click "Add and update"; the app extracts site addresses from the page text. Where to find such pages: [`docs/address-sources.md`](docs/address-sources.md) (third-party, manual reference, never fetched automatically).

Alternatively place a `config.json` in the data directory (see [`config.example.json`](config.example.json)) with `selected` and `pool` filled in.

The address pool is the union of manual addresses and everything the list pages returned, de-duplicated:

- deleting a list page keeps the addresses it found, labelled "from a deleted list page";
- a list-page update reconciles against the newest result, and a failed request deletes nothing;
- the panel adapts its hint to 0 / 1 / multiple usable addresses, and never calls unchecked addresses "all dead".

Data directory:

- Fresh install: `~/.config/starebook/`
- Upgrading with an existing `~/.config/zlib-compass/state.db`: the legacy directory keeps being used, **in place**
- Override: `STAREBOOK_HOME` or the legacy `ZLIB_COMPASS_HOME` environment variable

`state.db` is the only library file. **Do not delete it**; backing up is just copying it.

## How it works

- **New-books stream (default)**: the window selects local books with `first_seen_at >= the last fetch batch before activation`, ordered by `first_seen_at DESC, global_id DESC, year DESC`, with **no count truncation**. Zero network requests on first paint.
- **Per-batch watermark, no book left behind**: `window_seen_v1` records visited counts per batch timestamp. A new batch is accounted independently and can never be swallowed by an older watermark. Marking a batch visited never deletes books.
- **Zero-request preview**: the card expands local metadata plus an outbound link; no detail page is fetched.
- **True incremental check**: a fixed **40 requests** across 39 top-level category homepages, append-only new uids, no Chinese-pool cache invalidation.
- **Explicit catch-up (L2)**: page depth is allocated from measured per-category update rates, and extra requests are issued **only after you click "Start catch-up"**. Stops on known uids, empty pages or rate limits. No claim that long absences are fully recoverable.
- **Links stored per domain**: the same book has different hashes on different mirrors, so `refs` keeps each domain's native link. Switching addresses never rewrites stored links (hard-swapping the host yields a 302 to the homepage); each card labels which domain its outbound link actually came from.

## Configuration

See [`config.example.json`](config.example.json). Values in your `config.json` override defaults; upgrading never removes an address you configured.

| Key | Default | Meaning |
|---|---|---|
| `selected` / `pool` | `""` / `[]` | Site address and candidate pool; empty in the public build |
| `sources` | `[]` | Address-discovery sources; automatic discovery is off by default |
| `auto_switch` | `false` | Automatic address switching |
| `allow_pow` | `false` | **Automatic solving of browser (Anubis PoW) challenges is off by default.** Only when enabled does the tool parse a challenge and hold the site's session token |
| `workers` / `timeout` / `cache_minutes` | `6` / `15` / `30` | Concurrency, timeout, cache TTL |
| `proxy` / `use_env_proxy` | `""` / `false` | Proxy settings |

Cookies: no login state, no reading of browser cookies, no account fields. The only cookie that can appear is the browser-verification token the site issues to all visitors, used in an in-process session only when `allow_pow = true`, never persisted.

## Compliance boundary

- This is an **unofficial** personal tool, **not affiliated** with Z-Library, the zlib compression library, or any mirror site. The name and marks denote this project only.
- The repository **contains no book files and offers no downloads**; it reads bibliographic metadata from public pages and never touches login or download endpoints.
- The public build **ships no site addresses, performs no automatic address discovery, and does not automatically solve browser challenges**. The decision to connect, and how, is entirely the user's.
- Verify that you are authorised to access the site you configure, comply with applicable law, the site's terms and `robots.txt`, and respect its request budget. The fixed 40-request budget, pacing, caching and explicit catch-up are engineering choices, not authorisation or encouragement to bypass access controls.
- Provided "as is"; the author accepts no responsibility for misuse. On a rights-holder complaint the maintainer may take the project down or rename it.

## Run from source

For development and debugging only. Day-to-day use should follow **Install** above; no clone needed.

```bash
git clone https://gitee.com/roshason/starebook.git   # primary (Gitee)
# or the GitHub mirror: git clone https://github.com/starebook/starebook.git
cd starebook
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt      # use requirements-dev.txt for development
.venv/bin/python -m starebook serve --port 8765
```

> On macOS there is only `python3`, no `python`. Windows uses `.venv\Scripts\python` instead.

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q --basetemp=/tmp/starebook-pytest
python3 scripts/check_embedded_js.py
```

CI (`.github/workflows/ci.yml`) runs the same test suite and embedded-JS syntax check.

> The HTML/JS in `web.py` is a module constant — **restart uvicorn after editing**; a browser refresh will not reload it.

Release notes: [CHANGELOG.md](CHANGELOG.md). The full v1.0–v1.4 development log is kept as a separate project archive and is not distributed with the public repository. **The git history still contains the old project name and site addresses used in early tests**; the current public code and config ship no real addresses.

## Contributing

- Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a PR: product boundaries, required pre-submit checks, and what must never enter the repository.
- Report security issues privately per [SECURITY.md](SECURITY.md); do not post details in a public issue.
- Discussion rules: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- The primary repository is on Gitee (`roshason/starebook`); `starebook/starebook` on GitHub is a one-way mirror. Please file issues and PRs on the primary.

## License

[MIT](LICENSE) © 2026 roshason and StareBook contributors.
