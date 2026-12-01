"""Pull jobs straight from company career sites.

Supported systems (all public, no login):
  - Workday   (*.myworkdayjobs.com, *.myworkdaysite.com)  - used by many banks
  - Greenhouse (boards.greenhouse.io / job-boards.greenhouse.io)
  - Lever     (jobs.lever.co)
  - Ashby     (jobs.ashbyhq.com)

Paste any careers URL into the config; `detect()` works out which system it is.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from .models import Filters, Job, strip_html

LOCALE = re.compile(r"^[a-z]{2}-[A-Z]{2}$")


class UnsupportedSite(ValueError):
    pass


def detect(url: str) -> dict:
    """Careers URL -> {'ats': ..., <ids>}. Raises UnsupportedSite if unknown."""
    u = urlparse(url.strip())
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]

    if host.endswith(".myworkdaysite.com"):
        # https://wd3.myworkdaysite.com/recruiting/<tenant>/<site>
        parts = [p for p in parts if not LOCALE.match(p)]
        if len(parts) >= 3 and parts[0] == "recruiting":
            return {"ats": "workday", "host": host, "tenant": parts[1], "site": parts[2]}
        raise UnsupportedSite(f"Workday URL missing /recruiting/<tenant>/<site>: {url}")

    if host.endswith(".myworkdayjobs.com"):
        # https://<tenant>.wd1.myworkdayjobs.com/[en-US/]<site>[/job/...]
        parts = [p for p in parts if not LOCALE.match(p)]
        if not parts:
            raise UnsupportedSite(f"Workday URL needs the site name after the domain (e.g. /External): {url}")
        return {"ats": "workday", "host": host, "tenant": host.split(".")[0], "site": parts[0]}

    if host.endswith("greenhouse.io"):
        q = parse_qs(u.query)
        if "for" in q:
            return {"ats": "greenhouse", "token": q["for"][0]}
        if parts and parts[0] not in ("embed", "v1"):
            return {"ats": "greenhouse", "token": parts[0]}
        raise UnsupportedSite(f"Couldn't find the Greenhouse board name in {url}")

    if host == "jobs.lever.co" and parts:
        return {"ats": "lever", "company": parts[0]}

    if host == "jobs.ashbyhq.com" and parts:
        return {"ats": "ashby", "board": parts[0]}

    raise UnsupportedSite(
        f"{host or url}: not a Workday/Greenhouse/Lever/Ashby site. Open a job on that site and copy "
        "the URL of the application page, or let the job-board search (boards:) cover this company."
    )


# --------------------------------------------------------------------------- Workday

def fetch_workday(sess, info, company, queries, filters: Filters, max_jobs, delay, details=True):
    host, tenant, site = info["host"], info["tenant"], info["site"]
    api = f"https://{host}/wday/cxs/{tenant}/{site}"
    public = (f"https://{host}/recruiting/{tenant}/{site}" if host.endswith("myworkdaysite.com")
              else f"https://{host}/{site}")
    found: dict[str, Job] = {}

    for q in (queries or [""]):
        offset, total = 0, None
        while len(found) < max_jobs:
            r = sess.post(api + "/jobs", timeout=30,
                          json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q})
            r.raise_for_status()
            data = r.json() or {}
            if total is None:  # Workday only reports the total reliably on the first page
                total = int(data.get("total") or 0)
            posts = data.get("jobPostings") or []
            for p in posts:
                path, title = p.get("externalPath"), p.get("title") or ""
                loc = p.get("locationsText") or ""
                if not path or path in found or not filters.title_ok(title) or not filters.location_ok(loc):
                    continue
                found[path] = Job(title=title, company=company, location=loc, url=public + path,
                                  posted=p.get("postedOn") or "", source="Workday")
                if len(found) >= max_jobs:
                    break
            offset += len(posts)
            if not posts or offset >= total:
                break
            time.sleep(delay)

    if details:
        for path, job in found.items():
            try:
                r = sess.get(api + path, timeout=30)
                r.raise_for_status()
                d = (r.json() or {}).get("jobPostingInfo") or {}
                job.description = strip_html(d.get("jobDescription"))
                job.posted = d.get("startDate") or job.posted
                locs = [x for x in [d.get("location"), *(d.get("additionalLocations") or [])] if x]
                if locs:
                    job.location = "; ".join(locs)
                job.job_type = d.get("timeType") or ""
                if d.get("externalUrl"):
                    job.url = d["externalUrl"]
            except Exception:
                job.flags.append("no description")
            time.sleep(delay)

    return [j for j in found.values() if filters.location_ok(j.location)]


# --------------------------------------------------------------------------- Greenhouse / Lever / Ashby

def fetch_greenhouse(sess, info, company, filters: Filters, max_jobs):
    r = sess.get(f"https://boards-api.greenhouse.io/v1/boards/{info['token']}/jobs",
                 params={"content": "true"}, timeout=30)
    r.raise_for_status()
    out = []
    for p in (r.json() or {}).get("jobs", []):
        title, loc = p.get("title") or "", (p.get("location") or {}).get("name") or ""
        if not filters.title_ok(title) or not filters.location_ok(loc):
            continue
        out.append(Job(title=title, company=company, location=loc, url=p.get("absolute_url") or "",
                       posted=(p.get("first_published") or p.get("updated_at") or "")[:10],
                       description=strip_html(p.get("content")), source="Greenhouse"))
        if len(out) >= max_jobs:
            break
    return out


def fetch_lever(sess, info, company, filters: Filters, max_jobs):
    r = sess.get(f"https://api.lever.co/v0/postings/{info['company']}", params={"mode": "json"}, timeout=30)
    r.raise_for_status()
    out = []
    for p in r.json() or []:
        cats = p.get("categories") or {}
        title = p.get("text") or ""
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        if not filters.title_ok(title) or not filters.location_ok(loc):
            continue
        sections = [f"{s.get('text', '')}\n{strip_html(s.get('content'))}" for s in p.get("lists") or []]
        desc = "\n".join([p.get("descriptionPlain") or "", *sections, p.get("additionalPlain") or ""])
        created = p.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, tz=timezone.utc).date().isoformat() if created else ""
        out.append(Job(title=title, company=company, location=loc, url=p.get("hostedUrl") or "",
                       posted=posted, description=desc.strip(), job_type=cats.get("commitment") or "",
                       source="Lever"))
        if len(out) >= max_jobs:
            break
    return out


def fetch_ashby(sess, info, company, filters: Filters, max_jobs):
    r = sess.get(f"https://api.ashbyhq.com/posting-api/job-board/{info['board']}",
                 params={"includeCompensation": "true"}, timeout=30)
    r.raise_for_status()
    out = []
    for p in (r.json() or {}).get("jobs", []):
        if p.get("isListed") is False:
            continue
        title = p.get("title") or ""
        locs = [p.get("location") or ""] + [s.get("location") for s in p.get("secondaryLocations") or []
                                             if s.get("location")]
        loc = "; ".join(x for x in locs if x)
        if p.get("isRemote") and "remote" not in loc.lower():
            loc = (loc + "; Remote").strip("; ")
        if not filters.title_ok(title) or not filters.location_ok(loc):
            continue
        out.append(Job(title=title, company=company, location=loc,
                       url=p.get("jobUrl") or p.get("applyUrl") or "",
                       posted=(p.get("publishedAt") or "")[:10],
                       description=p.get("descriptionPlain") or strip_html(p.get("descriptionHtml")),
                       job_type=p.get("employmentType") or "",
                       pay=(p.get("compensation") or {}).get("compensationTierSummary") or "",
                       source="Ashby"))
        if len(out) >= max_jobs:
            break
    return out


def fetch_company(sess, entry: dict, search: dict, filters: Filters, delay: float) -> tuple[list[Job], str]:
    """Returns (jobs, system name)."""
    info = detect(entry["careers_url"])
    name = entry.get("name") or info.get("tenant") or info.get("token") or info.get("company") or info.get("board")
    cap = int(entry.get("max_jobs") or search.get("max_per_company") or 100)
    ats = info["ats"]
    if ats == "workday":
        jobs = fetch_workday(sess, info, name, search.get("queries"), filters, cap, delay,
                             details=search.get("fetch_descriptions", True))
    elif ats == "greenhouse":
        jobs = fetch_greenhouse(sess, info, name, filters, cap)
    elif ats == "lever":
        jobs = fetch_lever(sess, info, name, filters, cap)
    else:
        jobs = fetch_ashby(sess, info, name, filters, cap)
    return jobs, ats
