"""
End-to-end test against a FAKE local server that imitates the SearchIQS flow
(landing -> guest -> search -> 2 result pages). Run: python tests/test_flow.py
"""
import sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scraper as s

SEEN = {}

def page(body):
    return f'<html><body><form method="post" action=""><input type="hidden" name="__VIEWSTATE" value="vs"/>{body}</form></body></html>'

def results(n):
    rows = "".join(
        f'<tr><td></td><td></td><td></td><td>P1-{n}-{i}</td><td>P2</td><td>MTG</td><td>{n}-{i}</td><td>09/14/2026</td><td></td><td></td><td></td></tr>'
        for i in range(3))
    nxt = ('<a id="x_lbNext1" href="javascript:__doPostBack(\'ctl00$ContentPlaceHolder1$lbNext1\',\'\')">Next</a>'
           if n == 1 else '<span id="x_lbNext1">Next</span>')
    return page(f'A total of 6 documents were found {nxt} You are viewing page {n} of 2'
                f'<table><tr><td></td><td></td><td></td><td>Party 1</td><td>Party 2</td><td>Type</td><td>Book-Page</td><td>Date</td>'
                f'<td>Description</td><td>Additional Description</td><td>Related</td></tr>{rows}</table>')

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body="", loc=None):
        self.send_response(code)
        if loc: self.send_header("Location", loc)
        self.send_header("Content-Type", "text/html"); self.end_headers()
        self.wfile.write(body.encode())
    def do_GET(self):
        if self.path.startswith("/CTASH/SearchResultsMP"): return self.send(200, results(1))
        if self.path.startswith("/CTASH/SearchAdvancedMP"):
            return self.send(200, page('<select name="ctl00$ContentPlaceHolder1$cboDocGroup"><option value="">(ALL)</option><option value="LR">LAND RECORDS</option></select>'
                                       '<input name="ctl00$ContentPlaceHolder1$txtFromDate"/><input name="ctl00$ContentPlaceHolder1$txtThruDate"/>'))
        self.send(200, page('<a href="javascript:__doPostBack(\'btnGuestLogin\',\'\')">Search Records as Guest</a>'))
    def do_POST(self):
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/CTASH/" and data.get("__EVENTTARGET") == ["btnGuestLogin"]:
            return self.send(302, loc="/CTASH/SearchAdvancedMP.aspx")
        if "SearchAdvanced" in self.path:
            SEEN.update(data); return self.send(302, loc="/CTASH/SearchResultsMP.aspx")
        if "SearchResults" in self.path and data.get("__EVENTTARGET") == ["ctl00$ContentPlaceHolder1$lbNext1"]:
            return self.send(200, results(2))
        self.send(400, "bad")

def test_full_flow():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    s.BASE_URL = f"http://127.0.0.1:{srv.server_port}/CTASH/"
    s.PAUSE_SECONDS = 0
    rows, f, t = s.scrape(s.new_session(), 80)
    assert len(rows) == 6, rows
    assert rows[0]["Party 1"] == "P1-1-0" and rows[-1]["Party 1"] == "P1-2-2"
    assert SEEN["ctl00$ContentPlaceHolder1$cboDocGroup"] == ["LR"]
    assert SEEN["ctl00$ContentPlaceHolder1$txtFromDate"] == [f]
    assert SEEN["ctl00$ContentPlaceHolder1$cmdSearch"] == ["Search"]
    srv.shutdown()

if __name__ == "__main__":
    test_full_flow(); print("PASS test_full_flow")
