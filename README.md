# SearchIQS Ashford, CT - Land Records Scraper

Scrapes land records from the last 80 days from https://www.searchiqs.com/CTASH/
using Python HTTP requests + BeautifulSoup (no Selenium/Playwright/Puppeteer or
any real-browser automation) and exports them to a Google Sheet.

**Sample output (public, read-only):** https://docs.google.com/spreadsheets/d/1nC4lm2SwENDPVavwz7YNkZEQtQBWOqOwjp-6w4fd4jY/edit?gid=0#gid=0

## What it does
1. Opens the site and performs "Search Records as Guest" (a form POST).
2. Selects "Land Records" and sets From Date = today - 80 days, To Date = today
   (calculated at runtime, never hard-coded).
3. Walks every results page until there is no "Next" link.
4. Extracts Party 1, Party 2, Type, Book-Page, Date, Description,
   Additional Description, Related.
5. Saves a CSV in `output/` and writes everything to a Google Sheet that
   anyone with the link can view.
6. Checks that the number of scraped rows equals the site's
   "A total of N documents were found" message.

## How it works
The site is an ASP.NET WebForms app. Each action is a form POST that must send
back the page's hidden state fields (`__VIEWSTATE` etc.), so the script copies
all form fields from each page, changes only what a user would, and posts them
back. The site is behind Cloudflare, so the script uses `curl_cffi`, an HTTP
client that mimics a browser's TLS fingerprint (it is not a browser and does
no automation).

## Setup
```bash
python -m venv venv
venv\Scripts\activate          # Mac/Linux: source venv/bin/activate
pip install -r requirements.txt
```

### Google Sheets (one-time)
1. Google Cloud: create a project, enable the Google Sheets API and Google Drive API.
2. Create a service account, then Keys -> Add key -> JSON. Save it as `credentials.json` in this folder (never commit it).
3. Create a blank Google Sheet and share it with the service account's email (Editor).
4. Copy `.env.example` to `.env` and set `SPREADSHEET_ID` to the ID in the sheet's URL.

## Run (through a US VPN)
Connect a desktop VPN app to a US server, then:
```bash
python scraper.py
```
The script prints the public IP/location first and refuses to run outside the US.

| Option | Meaning |
|---|---|
| `--no-sheet` | CSV only, skip Google Sheets |
| `--days N` | change the window (default 80; the site allows at most 90) |
| `--skip-vpn-check` | testing only |

## Troubleshooting
- **Blocked / HTTP 403 / connection dropped:** Cloudflare judges each VPN IP
  differently. Reconnect to another US server and retry.
- If the connection is dropped on some networks, run `python diagnose.py` to see
  which browser fingerprint works, then set it in `.env`, e.g. `IMPERSONATE=safari`.
- **Tests (offline):** `python tests/test_parser.py` and `python tests/test_flow.py`.

## Proof of run
![Run output](screenshots/run_output.png)
![Public sheet](screenshots/sheet_public.png)