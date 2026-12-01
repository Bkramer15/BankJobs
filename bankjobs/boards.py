"""Job-board search (Indeed, Google Jobs, ZipRecruiter, Glassdoor, LinkedIn) via JobSpy.

Covers banks whose own career sites aren't Workday/Greenhouse/Lever/Ashby, since most
of them syndicate postings to Indeed and Google. Optional: pip install -r requirements-boards.txt
"""
from __future__ import annotations

import math

from .models import Filters, Job


def _clean(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    return str(v).strip()


def _pay(row) -> str:
    lo, hi, interval = _clean(row.get("min_amount")), _clean(row.get("max_amount")), _clean(row.get("interval"))
    if not lo and not hi:
        return ""
    fmt = lambda x: f"${float(x):,.0f}" if x else "?"
    return f"{fmt(lo)}–{fmt(hi)}" + (f" / {interval}" if interval else "")


def fetch_boards(cfg: dict, search: dict, filters: Filters, log) -> list[Job]:
    try:
        from jobspy import scrape_jobs
    except ImportError:
        log("boards", "-", 0, 0, "JobSpy not installed: pip install -r requirements-boards.txt")
        return []

    sites = cfg.get("sites") or ["indeed", "google"]
    queries = cfg.get("queries") or search.get("queries") or ["financial analyst"]
    locations = search.get("locations") or ["United States"]
    out: list[Job] = []
    for q in queries:
        for loc in locations:
            label = f"{q} @ {loc}"
            try:
                kwargs = dict(site_name=sites, search_term=q, location=loc,
                              results_wanted=int(cfg.get("results_per_query", 30)),
                              hours_old=int(cfg.get("hours_old", 168)), country_indeed="USA",
                              google_search_term=f"{q} jobs near {loc}")
                if cfg.get("job_type"):
                    kwargs["job_type"] = cfg["job_type"]
                if "linkedin" in sites:
                    kwargs["linkedin_fetch_description"] = True
                try:
                    df = scrape_jobs(**kwargs)
                except TypeError:  # older JobSpy versions lack some kwargs
                    for k in ("google_search_term", "linkedin_fetch_description"):
                        kwargs.pop(k, None)
                    df = scrape_jobs(**kwargs)
            except Exception as e:  # one bad query shouldn't kill the run
                log("boards", label, 0, 0, f"{type(e).__name__}: {e}"[:200])
                continue
            rows = df.to_dict("records") if df is not None else []
            kept = 0
            for row in rows:
                title, where = _clean(row.get("title")), _clean(row.get("location"))
                if not filters.title_ok(title) or not filters.location_ok(where):
                    continue
                out.append(Job(title=title, company=_clean(row.get("company")) or "?", location=where,
                               url=_clean(row.get("job_url_direct")) or _clean(row.get("job_url")),
                               posted=_clean(row.get("date_posted"))[:10],
                               description=_clean(row.get("description")),
                               source=_clean(row.get("site")).title() or "Board",
                               job_type=_clean(row.get("job_type")), pay=_pay(row)))
                kept += 1
            log("boards", label, len(rows), kept, "")
    return out
