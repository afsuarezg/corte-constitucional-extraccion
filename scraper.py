"""
Corte Constitucional scraper.

Downloads RTF/Word case documents from the Colombian Constitutional Court website.

Architecture:
  - Case listing  → requests (JSON API at /relatoria/buscador_new/)
  - Case pages    → requests (static .htm; server-rendered)
  - File downloads → requests (direct binary download)

The listing phase no longer requires a browser: the Angular SPA calls a JSON
search API (/relatoria/buscador_new/?accion=search&tipo=json) that is accessible
via plain HTTP. All 800+ results are fetched in a single call using the
tot_resultados field from the first response.

Usage:
    python scraper.py --start 2024-01-01 --end 2024-04-12
    python scraper.py --start 2023-01-01 --end 2023-12-31 --output my_folder --delay 1.5
"""

import argparse
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

BASE_URL = "https://www.corteconstitucional.gov.co"

# Search API used by the Angular SPA internally
_API_BASE = BASE_URL + "/relatoria/buscador_new/"
_API_PARAMS = {
    "searchOption": "texto",
    "buscar_por": "",
    "slop": "1",
    "accion": "search",
    "tipo": "json",
}

# Document extensions to look for on case pages
DOC_EXTENSIONS = (".rtf", ".doc", ".docx")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# Maximum results per API call (Elasticsearch window limit is typically 10 000)
_MAX_RESULTS_PER_CALL = 10_000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _requests_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = BROWSER_UA
    s.headers["Referer"] = BASE_URL + "/relatoria/buscador-jurisprudencia/"
    return s


def _is_waf_block(text: str) -> bool:
    return "Attack ID" in text or ("Client IP" in text and "Message ID" in text)


def _fetch(session: requests.Session, url: str, retries: int = 3, backoff: float = 2.0,
           **kwargs):
    """GET with retries. Returns Response or None on permanent failure."""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=30, **kwargs)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            print(f"    [warn] attempt {attempt}/{retries}: {exc}")
            if attempt < retries:
                time.sleep(backoff * attempt)
    return None


# ---------------------------------------------------------------------------
# Phase 1: collect case links via the JSON search API
# ---------------------------------------------------------------------------

def collect_case_links(session: requests.Session, start: str, end: str) -> list[str]:
    """Return sorted, deduplicated case page URLs for the given date range.

    Calls the site's internal JSON search API (used by the Angular SPA) to get
    all matching decisions in one or two HTTP requests.
    """
    # --- Step 1: probe to get total result count ---
    probe_params = {**_API_PARAMS, "fini": start, "ffin": end, "maxprov": 1}
    resp = _fetch(session, _API_BASE, params=probe_params)
    if resp is None:
        print("  [error] Could not reach the search API.")
        return []

    try:
        probe_data = resp.json()
    except Exception as exc:
        print(f"  [error] API did not return JSON: {exc}")
        return []

    total = probe_data.get("parametros", {}).get("tot_resultados", 0)
    print(f"  [info] API reports {total} total decisions for this date range.")

    if total == 0:
        return []

    # --- Step 2: fetch all results ---
    # Elasticsearch caps results at max_result_window (typically 10 000).
    # If total exceeds our per-call limit we warn and cap; a scroll-based
    # approach would be needed for very large date ranges.
    fetch_count = min(total, _MAX_RESULTS_PER_CALL)
    if total > _MAX_RESULTS_PER_CALL:
        print(f"  [warn] {total} results exceeds per-call limit of {_MAX_RESULTS_PER_CALL}. "
              f"Only the first {fetch_count} will be collected. "
              "Use a narrower date range to avoid missing results.")

    all_params = {**_API_PARAMS, "fini": start, "ffin": end, "maxprov": fetch_count}
    resp = _fetch(session, _API_BASE, params=all_params)
    if resp is None:
        print("  [error] Failed to fetch full result set from API.")
        return []

    try:
        data = resp.json()
    except Exception as exc:
        print(f"  [error] API response not JSON: {exc}")
        return []

    hits = data.get("data", {}).get("hits", {}).get("hits", [])
    print(f"  [info] Retrieved {len(hits)} records from API.")

    # --- Step 3: build case page URLs from rutahtml ---
    seen: set[str] = set()
    for hit in hits:
        ruta = hit.get("_source", {}).get("rutahtml", "").strip()
        if not ruta:
            continue
        # rutahtml is a relative path from /relatoria/, e.g.:
        #   "2024/C-113-24.htm"        -> /relatoria/2024/C-113-24.htm
        #   "Autos/2024/A707-24.htm"   -> /relatoria/Autos/2024/A707-24.htm
        case_url = BASE_URL + "/relatoria/" + ruta
        seen.add(case_url)

    return sorted(seen)


# ---------------------------------------------------------------------------
# Phase 2: find document URL via requests (case pages are static .htm)
# ---------------------------------------------------------------------------

def find_doc_url(session: requests.Session, case_url: str) -> str | None:
    """Fetch a case page and return the first document link (.rtf/.doc/.docx)."""
    resp = _fetch(session, case_url)
    if resp is None:
        return None

    if _is_waf_block(resp.text):
        print("  [warn] WAF block on case page")
        return None

    # Search for document hrefs in raw HTML (case pages are server-rendered)
    pattern = r'href=["\']([^"\']+(?:' + "|".join(re.escape(e) for e in DOC_EXTENSIONS) + r'))["\']'
    matches = re.findall(pattern, resp.text, re.IGNORECASE)
    if not matches:
        return None

    href = matches[0]
    return href if href.startswith("http") else urljoin(BASE_URL, href)


# ---------------------------------------------------------------------------
# Phase 3: download file via requests
# ---------------------------------------------------------------------------

def download_file(session: requests.Session, doc_url: str, output_dir: Path) -> bool:
    """Stream-download a document to output_dir. Returns True on success."""
    filename = Path(urlparse(doc_url).path).name
    dest = output_dir / filename

    if dest.exists():
        print(f"  [skip] {filename} already exists")
        return True

    resp = _fetch(session, doc_url)
    if resp is None:
        print(f"  [error] failed to download after retries: {doc_url}")
        return False

    dest.write_bytes(resp.content)
    print(f"  [ok]   {filename} ({len(resp.content) / 1024:.1f} KB)")
    return True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Download RTF cases from Corte Constitucional")
    parser.add_argument("--start", default="2024-01-01", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--end", default="2024-04-12", help="End date (YYYY-MM-DD)")
    parser.add_argument("--output", default="downloads", help="Output folder")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="Seconds between requests (default: 1.0)")
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    error_log = output_dir / "errors.log"
    error_log.unlink(missing_ok=True)

    http = _requests_session()
    errors: list[str] = []

    def log_error(msg: str) -> None:
        errors.append(msg)
        with error_log.open("a", encoding="utf-8") as f:
            f.write(msg + "\n")

    # ------------------------------------------------------------------
    # Phase 1: collect case links via JSON API
    # ------------------------------------------------------------------
    print(f"\n=== Collecting case links ({args.start} to {args.end}) ===")
    case_links = collect_case_links(http, args.start, args.end)

    print(f"\nTotal case links: {len(case_links)}\n")
    if not case_links:
        print("No cases found. Check the date range.")
        return

    # ------------------------------------------------------------------
    # Phase 2 & 3: for each case: find doc URL then download it
    # ------------------------------------------------------------------
    print("=== Downloading documents ===")
    for i, case_url in enumerate(case_links, start=1):
        case_id = case_url.rstrip("/").split("/")[-1]
        print(f"[{i}/{len(case_links)}] {case_id}")

        doc_url = find_doc_url(http, case_url)
        if doc_url is None:
            log_error(f"No document found: {case_url}")
            print(f"  [warn] no document link found")
            continue

        time.sleep(args.delay)
        if not download_file(http, doc_url, output_dir):
            log_error(f"Download failed: {doc_url}  (case: {case_url})")

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    if errors:
        print(f"\n{len(errors)} error(s) — see {error_log}")
    else:
        print("\nAll downloads completed with no errors.")
        error_log.unlink(missing_ok=True)

    print(f"Files saved to: {output_dir.resolve()}")


if __name__ == "__main__":
    main()
