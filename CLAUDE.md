# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
uv sync

# Run the scraper (opens a visible Chrome window — required to bypass WAF on listing pages)
uv run python scraper.py

# Custom date range
uv run python scraper.py --start 2023-01-01 --end 2023-12-31

# All options
uv run python scraper.py --start 2024-01-01 --end 2024-04-12 --output downloads --delay 1.5 --headless
```

## Architecture

Single-file scraper (`scraper.py`) with three phases:

**Phase 1 — Listing (Playwright, visible browser)**
The listing URL (`/relatoria/buscador-jurisprudencia/texto/{start}/{end}/{page}/0/0`) is an Angular SPA. Plain HTTP requests return a WAF block. A non-headless Playwright browser bypasses it. Pagination increments `{page}` until a page returns zero new links.

**Phase 2 — Case pages (requests)**
Each case link (e.g. `/relatoria/2024/C-116-24.htm`) is a static `.htm` file, server-rendered, accessible via plain `requests`. The RTF/doc link is found via regex on the raw HTML.

**Phase 3 — Download (requests)**
The document URL (e.g. `/sentencias/2024/C-116-24.rtf`) is fetched with `requests` and written to the output folder. Already-downloaded files are skipped for resume support. Errors are appended immediately to `downloads/errors.log`.

## Key constraints

- `[tool.uv] link-mode = "copy"` is required in `pyproject.toml` — the project lives on OneDrive, which does not support hardlinks.
- The browser **must run non-headless** (default) for the listing pages. The WAF (Attack ID: 20000051) blocks headless Chromium. Use `--headless` only if you know the network allows it.
- `playwright install chromium` must be run once after `uv sync` to download the browser binary.
