"""Offline end-to-end test with fake HTTP responses. Run: python -m pytest -q  (or python tests/test_offline.py)"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import load_workbook  # noqa: E402

from bankjobs.ats import UnsupportedSite, detect  # noqa: E402
from bankjobs.cli import run_pipeline  # noqa: E402
from bankjobs.score import years_required  # noqa: E402

RESUME = """Finance and Economics student. Financial Analyst Intern building project finance models,
DCF, IRR, NPV, cash flow modeling, comparable companies, precedent transactions, LBO modeling, valuation,
Python, pandas, scikit-learn, ridge regression, Black-Scholes options pricing, equity portfolio,
investment memo, pitch deck, Excel, PowerPoint, SQL. Sector rotation model backtested 30 years. """ * 3

WD = "https://demobank.wd1.myworkdayjobs.com/wday/cxs/demobank/External"


def _desc(body):
    return {"jobPostingInfo": {"jobDescription": f"<p>{body}</p><ul><li>Equal opportunity employer.</li></ul>",
                               "location": "Charlotte, NC", "timeType": "Full time", "startDate": "2026-11-20"}}


ROUTES = {
    ("POST", WD + "/jobs"): {"total": 4, "jobPostings": [
        {"title": "2027 Investment Banking Analyst", "externalPath": "/job/Charlotte/IB-Analyst_R1",
         "locationsText": "Charlotte, NC", "postedOn": "Posted 2 Days Ago"},
        {"title": "Senior Vice President, Credit", "externalPath": "/job/Charlotte/SVP_R2",
         "locationsText": "Charlotte, NC"},
        {"title": "Equity Research Associate", "externalPath": "/job/NYC/ER_R3", "locationsText": "2 Locations"},
        {"title": "Financial Analyst", "externalPath": "/job/Dallas/FA_R4", "locationsText": "Dallas, TX"},
    ]},
    ("GET", WD + "/job/Charlotte/IB-Analyst_R1"): _desc(
        "Build DCF, LBO and comparable companies models, precedent transactions, pitch deck support. "
        "0-1 years of experience. Excel, PowerPoint, valuation."),
    ("GET", WD + "/job/NYC/ER_R3"): {"jobPostingInfo": {
        "jobDescription": "<p>Equity research on healthcare. Requires 5+ years of relevant experience "
                          "covering biotech. Excel modeling.</p>",
        "location": "New York, NY", "additionalLocations": ["Charlotte, NC"]}},
    ("GET", "https://boards-api.greenhouse.io/v1/boards/demofund/jobs"): {"jobs": [
        {"title": "Quantitative Research Analyst", "absolute_url": "https://job-boards.greenhouse.io/demofund/jobs/1",
         "location": {"name": "New York, NY"}, "first_published": "2026-11-25T10:00:00Z",
         "content": "&lt;p&gt;Python, pandas, scikit-learn, regression, backtesting signals, options pricing, "
                    "Black-Scholes.&lt;/p&gt;"},
        {"title": "Office Manager", "absolute_url": "https://x/2", "location": {"name": "New York, NY"},
         "content": "admin"},
    ]},
    ("GET", "https://api.lever.co/v0/postings/demoboutique"): [
        {"text": "Investment Banking Summer Analyst 2027", "hostedUrl": "https://jobs.lever.co/demoboutique/abc",
         "categories": {"location": "New York, NY", "commitment": "Internship"}, "createdAt": 1764000000000,
         "descriptionPlain": "M&A advisory. Financial modeling, valuation, DCF, comparable companies.",
         "lists": [{"text": "You have", "content": "<li>Excel and PowerPoint</li>"}]},
    ],
}


class FakeResp:
    def __init__(self, data):
        self._d = data
        self.status_code = 200 if data is not None else 404

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("404")

    def json(self):
        return self._d


class FakeSession:
    def __init__(self):
        self.calls = []

    def _hit(self, method, url):
        self.calls.append((method, url))
        return FakeResp(ROUTES.get((method, url)))

    def post(self, url, **kw):
        return self._hit("POST", url)

    def get(self, url, **kw):
        return self._hit("GET", url)


CFG = {
    "search": {"queries": ["analyst"], "locations": ["Charlotte, NC", "New York, NY"],
               "include_title_words": ["analyst", "associate", "quantitative"],
               "exclude_title_words": ["senior", "vice president"]},
    "scoring": {"max_years_experience": 2},
    "companies": [
        {"name": "Demo Bank", "careers_url": "https://demobank.wd1.myworkdayjobs.com/en-US/External"},
        {"name": "Demo Fund", "careers_url": "https://job-boards.greenhouse.io/demofund"},
        {"name": "Demo Boutique", "careers_url": "https://jobs.lever.co/demoboutique"},
        {"name": "Some Bank", "careers_url": "https://careers.somebank.com/jobs"},
    ],
    "delay_seconds": 0,
}


def test_detect():
    assert detect("https://x.wd5.myworkdayjobs.com/en-US/Careers/job/NY/Analyst_R9")["site"] == "Careers"
    assert detect("https://wd3.myworkdaysite.com/recruiting/acme/Jobs")["tenant"] == "acme"
    assert detect("https://boards.greenhouse.io/embed/job_board?for=fund")["token"] == "fund"
    assert detect("https://jobs.lever.co/firm/123")["company"] == "firm"
    assert detect("https://jobs.ashbyhq.com/firm")["board"] == "firm"
    try:
        detect("https://careers.somebank.com")
        raise AssertionError
    except UnsupportedSite:
        pass


def test_years():
    assert years_required("Requires 5+ years of relevant experience") == 5
    assert years_required("0-1 years of experience preferred") == 0
    assert years_required("We are 150 years old") is None


def test_pipeline():
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "jobs.xlsx"
        jobs = run_pipeline(CFG, RESUME, str(out), session=FakeSession(), echo=lambda *_: None)
        titles = {j.title for j in jobs}
        assert "Senior Vice President, Credit" not in titles      # excluded title
        assert "Financial Analyst" not in titles                   # Dallas filtered out
        assert "Office Manager" not in titles                      # include filter
        assert len(jobs) == 4, titles
        er = next(j for j in jobs if j.title == "Equity Research Associate")
        assert "asks 5+ yrs" in er.flags and er.location.startswith("New York")
        top = max(jobs, key=lambda j: j.score)
        assert top.score > er.score

        # mark one as applied, rerun: status survives, nothing is NEW
        wb = load_workbook(out)
        ws = wb["Jobs"]
        hdr = [c.value for c in ws[1]]
        ws.cell(row=2, column=hdr.index("Status") + 1, value="Applied")
        ws.cell(row=2, column=hdr.index("Notes") + 1, value="referral from X")
        applied_title = ws.cell(row=2, column=hdr.index("Title") + 1).value
        wb.save(out)

        jobs2 = run_pipeline(CFG, RESUME, str(out), session=FakeSession(), echo=lambda *_: None)
        j = next(j for j in jobs2 if j.title == applied_title)
        assert (j.status, j.notes) == ("Applied", "referral from X")
        assert not any(j.is_new for j in jobs2)
        log = [r for r in load_workbook(out)["Run log"].iter_rows(min_row=2, values_only=True)]
        assert any(r[0] == "skipped" and "Some Bank" in r[1] for r in log)
        assert json.loads(out.with_suffix(".seen.json").read_text())


if __name__ == "__main__":
    for t in (test_detect, test_years, test_pipeline):
        t()
        print("ok", t.__name__)
