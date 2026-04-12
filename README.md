# Corte Constitucional - Descarga de Jurisprudencia

Downloads RTF/Word case documents from the Colombian Constitutional Court ([corteconstitucional.gov.co](https://www.corteconstitucional.gov.co)).

## Setup

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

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

## Output

- `downloads/*.rtf` — downloaded case documents
- `downloads/errors.log` — cases where a document could not be found or downloaded (only created if there are errors)

Already-downloaded files are skipped, so interrupted runs can be resumed safely.

## How it works

The scraper has three phases, all using plain HTTP — no browser required:

1. **Listing** — Calls the site's internal JSON search API (`/relatoria/buscador_new/`) used by the Angular SPA. A probe request gets the total result count, then a single second request retrieves all case links at once.
2. **Case pages** — Each case page (`.htm`) is fetched with `requests`; the document link is extracted via regex.
3. **Download** — Documents are streamed to disk with `requests`.

> **Note**: The API is backed by Elasticsearch and caps results at 10 000 per call. For date ranges larger than ~10 years, split the range into smaller chunks.
