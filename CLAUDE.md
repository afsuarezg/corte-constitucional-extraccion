# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
uv sync

# Run the scraper (no browser required)
uv run python scraper.py

# Custom date range
uv run python scraper.py --start 2023-01-01 --end 2023-12-31

# All options
uv run python scraper.py --start 2024-01-01 --end 2024-04-12 --output downloads --delay 1.5
```

## Architecture

Single-file scraper (`scraper.py`) with three phases, all using plain `requests` — no browser required:

**Phase 1 — Listing (requests, JSON API)**
The Angular SPA at `/relatoria/buscador-jurisprudencia/` calls an internal JSON search API at `/relatoria/buscador_new/?accion=search&tipo=json`. This API is accessible via plain `requests` without a browser. A probe call retrieves `tot_resultados` (total count), then a single second call with `maxprov=tot_resultados` fetches all results. Each result includes a `rutahtml` field (e.g. `2024/C-113-24.htm` or `Autos/2024/A707-24.htm`) used to construct the case URL.

**Phase 2 — Case pages (requests)**
Each case link (e.g. `/relatoria/2024/C-116-24.htm`) is a static `.htm` file, server-rendered, accessible via plain `requests`. The RTF/doc link is found via regex on the raw HTML.

**Phase 3 — Download (requests)**
The document URL (e.g. `/sentencias/2024/C-116-24.rtf`) is fetched with `requests` and written to the output folder. Already-downloaded files are skipped for resume support. Errors are appended immediately to `downloads/errors.log`.

## Key constraints

- `[tool.uv] link-mode = "copy"` is required in `pyproject.toml` — the project lives on OneDrive, which does not support hardlinks.
- The API caps results at 10 000 per call (Elasticsearch `max_result_window`). For date ranges with more than 10 000 decisions, split the range into smaller chunks.
