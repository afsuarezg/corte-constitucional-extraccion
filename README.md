# Corte Constitucional - Descarga de Jurisprudencia

Downloads RTF/Word case documents from the Colombian Constitutional Court ([corteconstitucional.gov.co](https://www.corteconstitucional.gov.co)).

## Setup

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run playwright install chromium
```

> The browser binary (`playwright install`) only needs to be installed once.

## Usage

```bash
# Default: 2024-01-01 to 2024-04-12, saved to downloads/
uv run python scraper.py

# Custom date range
uv run python scraper.py --start 2023-01-01 --end 2023-12-31

# All options
uv run python scraper.py --start 2024-01-01 --end 2024-04-12 \
    --output downloads \
    --delay 1.5
```

| Argument | Default | Description |
|---|---|---|
| `--start` | `2024-01-01` | Start date (YYYY-MM-DD) |
| `--end` | `2024-04-12` | End date (YYYY-MM-DD) |
| `--output` | `downloads` | Folder for downloaded files |
| `--delay` | `1.0` | Seconds between requests |
| `--headless` | off | Run browser headless (may be WAF-blocked) |

## Output

- `downloads/*.rtf` — downloaded case documents
- `downloads/errors.log` — cases where a document could not be found or downloaded (only created if there are errors)

Already-downloaded files are skipped, so interrupted runs can be resumed safely.

## How it works

The scraper has three phases:

1. **Listing pages** — A visible Chromium browser (via Playwright) loads the Angular-rendered search results and collects all case links. Pagination stops when a page returns no new links.
2. **Case pages** — Each case page (`.htm`) is fetched with `requests`; the document link is extracted via regex.
3. **Download** — Documents are streamed to disk with `requests`.

The browser is required for step 1 because the listing page is an Angular SPA and the site's WAF blocks headless browsers. Case pages and downloads use plain HTTP requests.
