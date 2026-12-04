"""
Offline tests: no internet needed. Run with:   python tests/test_parser.py
They use fake pages shaped like the real SearchIQS pages from DevTools.
"""
import sys
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scraper as s

RESULTS_PAGE_1 = """
<html><body><form method="post" action="./SearchResultsMP.aspx" id="f">
<input type="hidden" name="__VIEWSTATE" value="VS1"/>
<input type="hidden" name="__EVENTTARGET" value=""/>
<input type="hidden" name="__EVENTARGUMENT" value=""/>
<select name="ctl00$ContentPlaceHolder1$ddlGoToPage1"><option value="1" selected>1</option><option value="2">2</option></select>
<span>A total of 3 documents were found</span>
<a id="ctl00_ContentPlaceHolder1_lbNext1" href="javascript:__doPostBack('ctl00$ContentPlaceHolder1$lbNext1','')">Next</a>
<span>You are viewing page 1 of 2</span>
<table><tr><td>
<table>
<tr><td></td><td></td><td>Select</td><td>Party 1</td><td>Party 2</td><td><a>Type</a></td><td><a>Book-Page</a></td><td><a>Date</a><img src="x"/></td><td>Description</td><td>Additional Description</td><td>Related</td></tr>
<tr><td><input type="submit" value="View*"/></td><td><input type="submit" value="My Doc"/></td><td><input type="checkbox"/></td>
 <td>CONNECTICUT STATE OF</td><td>GESSAY DENNIS F ESTATE</td><td>PROBTAX CERT</td><td>217-577</td><td>09/14/2026</td><td></td><td></td><td><a>BK: 68 <br/>PG:802</a></td></tr>
<tr><td><input type="submit" value="View*"/></td><td><input type="submit" value="My Doc"/></td><td><input type="checkbox"/></td>
 <td>KUBASEK CAROL L ET AL<br/>SPECYALSKI HEATHER<br/>KUBASEK ANTHONY J</td><td>WILMINGTON SAVINGS<br/>FUND SOCIETY FSB</td><td>LIS PEND</td><td>217-583</td><td>09/14/2026</td><td>VOL 202 PG 333</td><td>extra</td><td></td></tr>
<tr><td colspan="11">pager row</td></tr>
</table></td></tr></table>
</form></body></html>
"""

RESULTS_LAST_PAGE = RESULTS_PAGE_1.replace(
    '<a id="ctl00_ContentPlaceHolder1_lbNext1" href="javascript:__doPostBack(\'ctl00$ContentPlaceHolder1$lbNext1\',\'\')">Next</a>',
    '<span id="ctl00_ContentPlaceHolder1_lbNext1">Next</span>',
).replace("page 1 of 2", "page 2 of 2")


def test_dates_are_dynamic():
    assert s.get_date_range(80, today=date(2026, 12, 3)) == ("09/14/2026", "12/03/2026")
    assert s.get_date_range(80, today=date(2027, 1, 1)) == ("10/13/2026", "01/01/2027")


def test_parse_rows():
    r = s.parse_results_page(RESULTS_PAGE_1)
    assert r["total"] == 3 and r["page"] == 1 and r["pages"] == 2
    assert len(r["rows"]) == 2, r["rows"]
    first, second = r["rows"]
    assert first["Party 1"] == "CONNECTICUT STATE OF"
    assert first["Book-Page"] == "217-577" and first["Date"] == "09/14/2026"
    assert first["Description"] == "" and first["Related"] == "BK: 68 PG:802"
    assert second["Party 1"] == "KUBASEK CAROL L ET AL; SPECYALSKI HEATHER; KUBASEK ANTHONY J"
    assert second["Description"] == "VOL 202 PG 333"
    assert second["Additional Description"] == "extra"


def test_next_link_detection():
    assert s.parse_results_page(RESULTS_PAGE_1)["next_link"] is not None
    assert s.parse_results_page(RESULTS_LAST_PAGE)["next_link"] is None


def test_postback_target_extracted():
    link = s.parse_results_page(RESULTS_PAGE_1)["next_link"]
    data = {}
    s.apply_control(data, link)
    assert data["__EVENTTARGET"] == "ctl00$ContentPlaceHolder1$lbNext1"


def test_form_fields():
    soup = BeautifulSoup(RESULTS_PAGE_1, "lxml")
    data = s.collect_form_fields(soup.find("form"))
    assert data["__VIEWSTATE"] == "VS1"
    assert data["ctl00$ContentPlaceHolder1$ddlGoToPage1"] == "1"
    assert not any("View" in str(v) for v in data.values())  # buttons skipped


def test_guest_control_variants():
    link = BeautifulSoup('<a href="javascript:__doPostBack(\'btnGuestLogin\',\'\')">Search Records as Guest</a>', "lxml")
    btn = BeautifulSoup('<input type="submit" name="b" value="Search Records as Guest"/>', "lxml")
    d1, d2 = {}, {}
    s.apply_control(d1, s.find_guest_control(link))
    s.apply_control(d2, s.find_guest_control(btn))
    assert d1["__EVENTTARGET"] == "btnGuestLogin"
    assert d2["b"] == "Search Records as Guest"


def test_land_records_value():
    html = ('<select name="ctl00$ContentPlaceHolder1$cboDocGroup"><option value="">(ALL)</option>'
            '<option value="LR">LAND RECORDS</option></select>')
    assert s.find_land_records_value(BeautifulSoup(html, "lxml")) == "LR"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"\n{len(tests)} tests passed")
