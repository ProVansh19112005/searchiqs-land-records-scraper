#!/usr/bin/env python3
"""
Scraper for land records on the SearchIQS website for Ashford, CT.

It uses an HTTP client and BeautifulSoup only. No browser automation.

The site is an ASP.NET WebForms site. Every click is a form POST that must
send back the hidden fields of the page (like __VIEWSTATE). So the script
reads the form of each page, changes only the fields it needs, and posts
it back.

Steps:
  1. GET the landing page.
  2. POST the guest login (__EVENTTARGET=btnGuestLogin).
  3. POST the search form with the dates and the Land Records group.
  4. POST the Next link on each results page until there is no Next link.

Run with: python scraper.py
"""

import argparse
import csv
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# curl_cffi is an HTTP client (not a browser). It sends the same TLS
# fingerprint as a real browser, which Cloudflare accepts more often than
# the fingerprint of plain requests. If it is not installed, we fall back
# to plain requests.
try:
    from curl_cffi import requests as cffi_requests
except ImportError:
    cffi_requests = None

# Errors that mean the connection itself failed (dropped, reset, timeout).
NETWORK_ERRORS = (requests.exceptions.RequestException,)
if cffi_requests is not None:
    NETWORK_ERRORS += (cffi_requests.exceptions.RequestException,)

# Settings
BASE_URL = "https://www.searchiqs.com/CTASH/"
GUEST_EVENT_TARGET = "btnGuestLogin"         # value seen in browser DevTools
FIELD_PREFIX = "ctl00$ContentPlaceHolder1$"  # prefix of the form field names
DATE_FORMAT = "%m/%d/%Y"                     # the site wants mm/dd/yyyy
DEFAULT_DAYS_BACK = 80                       # from date = today minus 80 days
MAX_PAGES = 500                              # stop after this many pages
PAUSE_SECONDS = 1.0                          # wait between page requests

# The 8 columns we need. Also used as the header row of the sheet.
FIELDS = [
    "Party 1",
    "Party 2",
    "Type",
    "Book-Page",
    "Date",
    "Description",
    "Additional Description",
    "Related",
]

# Headers used only when curl_cffi is not installed.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


class ScraperError(RuntimeError):
    """A problem we can explain to the user."""


class BlockedError(ScraperError):
    """The site (Cloudflare) blocked or challenged our request."""


# Small helper functions

def get_date_range(days_back=DEFAULT_DAYS_BACK, today=None):
    """Return (from_date, to_date) as mm/dd/yyyy strings, based on today."""
    today = today or date.today()
    start = today - timedelta(days=days_back)
    return start.strftime(DATE_FORMAT), today.strftime(DATE_FORMAT)


def save_debug(name, text):
    """Save a page into the debug folder so we can look at it later."""
    folder = Path("debug")
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def check_vpn():
    """Print the public IP and location. Return True if the country is US."""
    try:
        info = requests.get("https://ipinfo.io/json", timeout=20).json()
    except Exception as exc:
        print(f"[vpn] Could not check IP location: {exc}")
        return False
    country = info.get("country")
    print(
        f"[vpn] Public IP {info.get('ip')} | {info.get('city')}, "
        f"{info.get('region')}, {country} | {info.get('org')}"
    )
    return country == "US"


def check_blocked(resp, step):
    """Raise BlockedError if the response looks like a Cloudflare block."""
    challenged = (
        resp.status_code in (403, 429, 503)
        or resp.headers.get("cf-mitigated")
        or "Just a moment" in resp.text[:3000]
        or "cf-chl" in resp.text[:5000]
    )
    if challenged:
        path = save_debug(f"blocked_{step}.html", resp.text)
        raise BlockedError(
            f"Step '{step}' was blocked (HTTP {resp.status_code}, "
            f"cf-mitigated={resp.headers.get('cf-mitigated')}). "
            f"Response saved to {path}. Try another US VPN server, then re-run."
        )


# Form handling

def collect_form_fields(root):
    """
    Collect the values a browser would send for this form: hidden fields,
    text boxes, checked boxes and the selected option of each dropdown.
    Buttons are skipped. We add the button we want to click ourselves.
    """
    data = {}
    for el in root.find_all(["input", "select", "textarea"]):
        name = el.get("name")
        if not name:
            continue
        if el.name == "input":
            kind = (el.get("type") or "text").lower()
            if kind in ("submit", "button", "image", "reset", "file"):
                continue
            if kind in ("checkbox", "radio"):
                if el.has_attr("checked"):
                    data[name] = el.get("value", "on")
                continue
            data[name] = el.get("value", "")
        elif el.name == "select":
            option = el.find("option", selected=True) or el.find("option")
            if option is None:
                data[name] = ""
            else:
                data[name] = option.get("value", option.get_text(strip=True))
        else:
            data[name] = el.get_text()
    return data


def get_form_and_action(soup, page_url):
    """Return the form element and the full URL the form posts to."""
    form = soup.find("form")
    action = (form.get("action") if form else None) or page_url
    return (form or soup), urljoin(page_url, action)


def find_guest_control(soup):
    """Find the 'Search Records as Guest' button or link."""
    for el in soup.find_all(["input", "button", "a"]):
        label = el.get("value") or el.get_text(" ", strip=True) or ""
        if "guest" in label.lower():
            return el
    return None


def apply_control(data, el):
    """Add the click of a button or a __doPostBack link to the form data."""
    # A link or button can call __doPostBack('target','argument').
    source = (el.get("href") or "") + " " + (el.get("onclick") or "")
    match = re.search(r"__doPostBack\('([^']*)'\s*,\s*'([^']*)'\)", source)
    if match:
        data["__EVENTTARGET"], data["__EVENTARGUMENT"] = match.groups()
    elif el.get("name"):
        # A normal submit button sends its own name and value.
        data[el["name"]] = el.get("value", "")
    else:
        raise ScraperError("Control has neither __doPostBack nor a name.")


# Steps 1 to 3: guest login and search

def new_session():
    """Create an HTTP session. It keeps cookies between requests."""
    if cffi_requests is not None:
        # IMPERSONATE in the .env file can change the browser fingerprint,
        # for example safari, chrome110 or edge.
        target = os.getenv("IMPERSONATE", "chrome")
        session = cffi_requests.Session(impersonate=target)
        session.headers.update({"Accept-Language": "en-US,en;q=0.9"})
        print(f"[session] Using curl_cffi (impersonating {target})")
        return session
    session = requests.Session()
    session.headers.update(HEADERS)
    print("[session] curl_cffi not installed, using plain requests")
    return session


def start_guest_session(session):
    """Open the site and log in as guest. Return the search page response."""
    landing = session.get(BASE_URL, timeout=60)
    check_blocked(landing, "landing")
    soup = BeautifulSoup(landing.text, "lxml")

    root, action = get_form_and_action(soup, landing.url)
    data = collect_form_fields(root)

    guest = find_guest_control(soup)
    try:
        if guest is None:
            raise ScraperError("Guest control not found in the page.")
        apply_control(data, guest)
    except ScraperError as exc:
        # If the control cannot be read, use the value seen in DevTools.
        save_debug("landing.html", landing.text)
        print(f"[warn] {exc} Using {GUEST_EVENT_TARGET} directly.")
        data["__EVENTTARGET"] = GUEST_EVENT_TARGET
        data["__EVENTARGUMENT"] = ""

    resp = session.post(
        action, data=data, timeout=60, headers={"Referer": landing.url}
    )
    check_blocked(resp, "guest_login")
    if "SearchAdvancedMP" not in resp.url:
        path = save_debug("after_guest.html", resp.text)
        raise ScraperError(
            f"Guest login did not reach the search page (ended at {resp.url}). "
            f"See {path}."
        )
    return resp


def find_land_records_value(soup):
    """Find the dropdown value for LAND RECORDS. It is LR on this site."""
    select = soup.find("select", attrs={"name": re.compile(r"cboDocGroup$")})
    if select:
        for option in select.find_all("option"):
            if option.get_text(strip=True).upper() == "LAND RECORDS":
                return option.get("value", "LR")
    return "LR"


def submit_search(session, search_resp, from_date, to_date):
    """Fill in the dates and Land Records, press Search, return results."""
    soup = BeautifulSoup(search_resp.text, "lxml")
    root, action = get_form_and_action(soup, search_resp.url)
    data = collect_form_fields(root)

    data[FIELD_PREFIX + "txtFromDate"] = from_date
    data[FIELD_PREFIX + "txtThruDate"] = to_date
    data[FIELD_PREFIX + "cboDocGroup"] = find_land_records_value(soup)
    data[FIELD_PREFIX + "cmdSearch"] = "Search"

    resp = session.post(
        action, data=data, timeout=120, headers={"Referer": search_resp.url}
    )
    check_blocked(resp, "search")
    if "SearchResultsMP" not in resp.url:
        path = save_debug("after_search.html", resp.text)
        raise ScraperError(
            f"Search did not reach the results page (ended at {resp.url}). "
            f"See {path}."
        )
    return resp


# Step 4: reading the results and going through the pages

def _clean(label):
    """Lowercase a header label and remove symbols so matching is easy."""
    return re.sub(r"[^a-z0-9 \-]", "", label.lower()).strip()


def cell_text(td, sep=" "):
    """Return the text of a table cell with extra spaces removed."""
    parts = [s.strip() for s in td.stripped_strings if s.strip()]
    return sep.join(" ".join(p.split()) for p in parts)


def parse_results_page(html):
    """
    Read one results page and return a dict with:
      rows       list of dicts, one per record, keyed by FIELDS
      total      number from 'A total of N documents were found'
      page       current page number
      pages      total number of pages
      next_link  the Next link tag, or None on the last page
    """
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True)

    m = re.search(r"total of\s+([\d,]+)\s+documents", text, re.I)
    total = int(m.group(1).replace(",", "")) if m else None

    m = re.search(r"viewing page\s+(\d+)\s+of\s+(\d+)", text, re.I)
    page, pages = (int(m.group(1)), int(m.group(2))) if m else (None, None)

    # On the last page Next is plain text, so it has no href.
    next_link = None
    for a in soup.find_all("a", id=re.compile(r"lbNext1$")):
        if a.get("href"):
            next_link = a
            break

    # Find the header row of the results table.
    header_tr, header_labels = None, []
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        labels = [_clean(c.get_text(" ", strip=True)) for c in cells]
        if "party 1" in labels and "party 2" in labels:
            header_tr, header_labels = tr, labels
            break

    rows = []
    if header_tr is not None:
        # Match columns by header name, not by position.
        index = {f: header_labels.index(_clean(f)) for f in FIELDS
                 if _clean(f) in header_labels}
        missing = [f for f in FIELDS if f not in index]
        if missing:
            print(f"[warn] Columns not found in table header: {missing}")

        table = header_tr.find_parent("table")
        own_rows = [tr for tr in table.find_all("tr")
                    if tr.find_parent("table") is table]
        for tr in own_rows[own_rows.index(header_tr) + 1:]:
            cells = tr.find_all(["td", "th"], recursive=False)
            if len(cells) != len(header_labels):
                continue  # skip rows that are not records, like the pager
            row = {}
            for field in FIELDS:
                if field not in index:
                    row[field] = ""
                    continue
                # A party cell can hold several names, join them with ;
                sep = "; " if field in ("Party 1", "Party 2") else " "
                row[field] = cell_text(cells[index[field]], sep)
            if any(row.values()):
                rows.append(row)

    return {"rows": rows, "total": total, "page": page, "pages": pages,
            "next_link": next_link}


def go_to_next_page(session, results_resp, next_link):
    """Click Next by posting the page form with __EVENTTARGET set."""
    soup = BeautifulSoup(results_resp.text, "lxml")
    root, action = get_form_and_action(soup, results_resp.url)
    data = collect_form_fields(root)
    apply_control(data, next_link)

    resp = session.post(
        action, data=data, timeout=120, headers={"Referer": results_resp.url}
    )
    check_blocked(resp, "next_page")
    return resp


def scrape(session, days_back=DEFAULT_DAYS_BACK):
    """Run all steps. Return (rows, from_date, to_date)."""
    from_date, to_date = get_date_range(days_back)
    print(f"[scrape] Date range: {from_date} -> {to_date} ({days_back} days)")

    search_resp = start_guest_session(session)
    print("[scrape] Guest session started")
    resp = submit_search(session, search_resp, from_date, to_date)
    print("[scrape] Search submitted")

    all_rows, last_page, total = [], None, None
    for _ in range(MAX_PAGES):
        parsed = parse_results_page(resp.text)
        total = parsed["total"] if total is None else total

        # If the page number did not change, stop to avoid a loop.
        if parsed["page"] is not None and parsed["page"] == last_page:
            print("[scrape] Page number did not change, stopping.")
            break
        last_page = parsed["page"]

        all_rows.extend(parsed["rows"])
        print(f"[scrape] Page {parsed['page']}/{parsed['pages']}: "
              f"{len(parsed['rows'])} rows (running total {len(all_rows)})")

        # No Next link means this was the last page.
        if parsed["next_link"] is None:
            break
        time.sleep(PAUSE_SECONDS)
        resp = go_to_next_page(session, resp, parsed["next_link"])
    else:
        print(f"[warn] Stopped at the limit of {MAX_PAGES} pages.")

    # Compare our count with the count the site reports.
    if total is not None and total != len(all_rows):
        print(f"[warn] Site says {total} documents but we scraped "
              f"{len(all_rows)}. Check the debug output.")
    else:
        print(f"[scrape] OK - scraped {len(all_rows)} records "
              f"(site reported {total}).")
    return all_rows, from_date, to_date


# Output

def write_csv(rows, path):
    """Write the rows to a CSV file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def main():
    parser = argparse.ArgumentParser(
        description="SearchIQS Ashford CT land records scraper")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS_BACK,
                        help="Days back to search (default 80, site max is 90).")
    parser.add_argument("--no-sheet", action="store_true",
                        help="Only write the CSV, skip Google Sheets.")
    parser.add_argument("--skip-vpn-check", action="store_true",
                        help="Do not check that the IP is in the US.")
    args = parser.parse_args()

    # Load settings from the .env file if python-dotenv is installed.
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    if not args.skip_vpn_check and not check_vpn():
        sys.exit("[vpn] Public IP is not in the US. Connect your US VPN "
                 "(or use --skip-vpn-check for testing only).")

    try:
        rows, from_date, to_date = scrape(new_session(), args.days)
    except ScraperError as exc:
        sys.exit(f"[error] {exc}")
    except NETWORK_ERRORS as exc:
        sys.exit(
            "[error] The connection to the site failed before it answered "
            "(dropped or reset). This usually means the site rejected this "
            "VPN IP or the VPN connection dropped. Change the VPN server "
            "and run again.\n"
            f"        Details: {str(exc)[:200]}"
        )

    csv_path = write_csv(rows, f"output/land_records_{date.today():%Y%m%d}.csv")
    print(f"[output] CSV saved: {csv_path}")

    if args.no_sheet:
        return
    if not rows:
        print("[sheet] No rows scraped, so Google Sheets was not updated.")
        return

    from sheets_export import export_to_sheet
    url = export_to_sheet(
        rows, FIELDS,
        credentials_file=os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json"),
        spreadsheet_id=os.getenv("SPREADSHEET_ID") or None,
        title=os.getenv("SHEET_TITLE", "SearchIQS Ashford CT - Land Records"),
    )
    print(f"[sheet] Google Sheet (anyone with link can view): {url}")


if __name__ == "__main__":
    main()