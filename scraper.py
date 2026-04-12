"""
Corte Constitucional scraper.

Downloads RTF case documents from the Colombian Constitutional Court website.

Architecture:
  - Listing pages  → Playwright (JS-rendered Angular app; headless blocked by WAF)
  - Case pages     → requests (static .htm; server-rendered, no WAF block)
  - File downloads → requests (direct binary download)

Usage:
    python scraper.py --start 2024-01-01 --end 2024-04-12
    python scraper.py --start 2023-01-01 --end 2023-12-31 --output my_folder --delay 1.5
    python scraper.py --headless   # headless mode (may be WAF-blocked on some networks)
"""

import argparse
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from playwright.sync_api import Page, TimeoutError as PWTimeout, sync_playwright

BASE_URL = "https://www.corteconstitucional.gov.co"
LISTING_URL = BASE_URL + "/relatoria/buscador-jurisprudencia/texto/{start}/{end}/{page}/0/0"

# Matches /relatoria/YYYY/ANYTHING  (e.g. /relatoria/2024/C-116-24.htm)
CASE_PATH_RE = re.compile(r"^/relatoria/\d{4}/[^/]+$")

# Document extensions to look for on case pages
DOC_EXTENSIONS = (".rtf", ".doc", ".docx")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _requests_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = BROWSER_UA
    return s


def _is_waf_block(text: str) -> bool:
    return "Attack ID" in text or "Client IP" in text and "Message ID" in text


def _fetch(session: requests.Session, url: str, retries: int = 3, backoff: float = 2.0):
    """GET with retries. Returns Response or None on permanent failure."""
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            print(f"    [warn] attempt {attempt}/{retries}: {exc}")
            if attempt < retries:
                time.sleep(backoff * attempt)
    return None


# ---------------------------------------------------------------------------
# Phase 1: collect case links via Playwright (listing is Angular / JS-rendered)
# ---------------------------------------------------------------------------

def _extract_case_links_from_page(page: Page) -> list[str]:
    """Return fully-qualified case URLs visible in the rendered DOM."""
    links = []
    for a in page.query_selector_all("a[href]"):
        href = a.get_attribute("href") or ""
        path = href if href.startswith("/") else urlparse(href).path
        if CASE_PATH_RE.match(path):
            full = BASE_URL + path if href.startswith("/") else href
            links.append(full)
    return links


def collect_case_links(page: Page, start: str, end: str, delay: float) -> list[str]:
    """Paginate the listing and return sorted, deduplicated case page URLs."""
    seen: set[str] = set()
    pg = 0

    while True:
        url = LISTING_URL.format(start=start, end=end, page=pg)
        print(f"[listing] page {pg} — {url}")

        try:
            page.goto(url, timeout=30_000)
            page.wait_for_load_state("networkidle", timeout=30_000)
        except PWTimeout:
            print(f"  [error] timeout loading listing page {pg}, stopping pagination.")
            break

        body = page.inner_text("body")
        if _is_waf_block(body):
            print("  [error] WAF block detected on listing page. Try running without --headless.")
            break

        new_links = [l for l in _extract_case_links_from_page(page) if l not in seen]

        if not new_links:
            print(f"  [info] No new links on page {pg} — pagination complete.")
            break

        seen.update(new_links)
        print(f"  +{len(new_links)} links (total: {len(seen)})")
        pg += 1
        time.sleep(delay)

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
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between requests (default: 1.0)")
    parser.add_argument("--headless", action="store_true", default=False,
                        help="Run browser headless (may be WAF-blocked; default: visible)")
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    error_log = output_dir / "errors.log"
    # Clear stale error log from a previous run
    error_log.unlink(missing_ok=True)

    http = _requests_session()
    errors: list[str] = []

    def log_error(msg: str) -> None:
        errors.append(msg)
        with error_log.open("a", encoding="utf-8") as f:
            f.write(msg + "\n")

    # ------------------------------------------------------------------
    # Phase 1 — collect case links (requires browser for Angular listing)
    # ------------------------------------------------------------------
    print(f"\n=== Collecting case links ({args.start} to {args.end}) ===")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=args.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(
            user_agent=BROWSER_UA,
            viewport={"width": 1280, "height": 800},
            locale="es-CO",
        )
        ctx.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = ctx.new_page()
        case_links = collect_case_links(page, args.start, args.end, args.delay)
        ctx.close()
        browser.close()

    print(f"\nTotal case links: {len(case_links)}\n")
    if not case_links:
        print("No cases found. Check the date range or run without --headless.")
        return

    # ------------------------------------------------------------------
    # Phase 2 & 3 — for each case: find doc URL then download it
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
