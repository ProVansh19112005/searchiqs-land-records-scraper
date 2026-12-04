"""
Tries several client fingerprints against the site and prints which ones work.
Run this when the scraper says the connection was dropped or blocked.
Then put the working name in the .env file, for example IMPERSONATE=safari
"""
import requests
from curl_cffi import requests as cr

URL = "https://www.searchiqs.com/CTASH/"


def show(label, fn):
    """Run one request and print OK or FAIL with the result."""
    try:
        r = fn()
        print(f"OK    {label:<22} status={r.status_code} "
              f"cf-mitigated={r.headers.get('cf-mitigated')}")
    except Exception as exc:
        print(f"FAIL  {label:<22} {type(exc).__name__}: {str(exc)[:90]}")


show("plain requests", lambda: requests.get(URL, timeout=30))
show("curl_cffi no-imperson.", lambda: cr.get(URL, timeout=30))
for target in ["chrome", "chrome131", "chrome124", "chrome120", "chrome110",
               "edge", "safari", "firefox"]:
    show(f"curl_cffi {target}",
         lambda t=target: cr.get(URL, impersonate=t, timeout=30))
show("chrome + HTTP/1.1",
     lambda: cr.get(URL, impersonate="chrome", http_version="v1", timeout=30))