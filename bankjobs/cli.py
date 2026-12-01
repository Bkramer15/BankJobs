"""bankjobs: pull entry-level finance jobs from bank career sites + job boards,
rank them against your résumé, and write an Excel tracker.

  python -m bankjobs run --config config.yaml --resume resume.pdf --out jobs.xlsx
  python -m bankjobs detect https://<bank>.wd1.myworkdayjobs.com/External
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .ats import UnsupportedSite, detect, fetch_company
from .boards import fetch_boards
from .export import COLUMNS, write_excel
from .models import Filters, Job
from .resume import read_resume
from .score import score_jobs

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def build_session(cfg: dict) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": cfg.get("user_agent") or DEFAULT_UA,
                      "Accept": "application/json", "Accept-Language": "en-US"})
    retry = Retry(total=3, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504],
                  allowed_methods=["GET", "POST"])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def load_previous(path: Path) -> tuple[dict, list[Job]]:
    """Status/Notes you typed into last run's sheet, keyed by job, plus tracked rows to carry forward."""
    if not path.exists():
        return {}, []
    from openpyxl import load_workbook
    try:
        ws = load_workbook(path)["Jobs"]
    except Exception:
        return {}, []
    names = [c.value for c in ws[1]]
    idx = {n: i for i, n in enumerate(names)}
    need = ("Title", "Company", "Location", "Status", "Notes")
    if not all(n in idx for n in need):
        return {}, []
    prev, tracked = {}, []
    for row in ws.iter_rows(min_row=2):
        get = lambda n: (row[idx[n]].value or "") if n in idx else ""
        link = row[idx["Link"]].hyperlink.target if "Link" in idx and row[idx["Link"]].hyperlink else ""
        j = Job(title=str(get("Title")), company=str(get("Company")), location=str(get("Location")),
                url=link, posted=str(get("Posted")), source=str(get("Source")), pay=str(get("Pay")),
                description=str(get("Description")), status=str(get("Status")) or "Not applied",
                notes=str(get("Notes")))
        try:
            j.score = float(get("Score") or 0)
        except (TypeError, ValueError):
            pass
        prev[j.key()] = j
        if link:
            prev[link] = j
        if j.status not in ("Not applied", ""):
            tracked.append(j)
    return prev, tracked


def run_pipeline(cfg: dict, resume_text: str, out_path: str, session=None, echo=print) -> list[Job]:
    search = cfg.get("search") or {}
    filters = Filters(search)
    delay = float(cfg.get("delay_seconds", 1.0))
    sess = session or build_session(cfg)
    log_rows: list[tuple] = []

    def log(source, label, fetched, kept, err):
        log_rows.append((source, label, fetched, kept, err))
        echo(f"  [{source}] {label}: {kept} kept" + (f"  !! {err}" if err else ""))

    jobs: list[Job] = []
    for entry in cfg.get("companies") or []:
        label = entry.get("name") or entry.get("careers_url", "?")
        try:
            found, ats = fetch_company(sess, entry, search, filters, delay)
            jobs.extend(found)
            log(ats, label, len(found), len(found), "")
        except UnsupportedSite as e:
            log("skipped", label, 0, 0, str(e))
        except Exception as e:
            log("error", label, 0, 0, f"{type(e).__name__}: {e}"[:300])

    boards_cfg = cfg.get("boards") or {}
    if boards_cfg.get("enabled"):
        if "linkedin" in (boards_cfg.get("sites") or []):
            echo("  note: LinkedIn scraping breaks LinkedIn's terms and can get your IP/account flagged.")
        jobs.extend(fetch_boards(boards_cfg, search, filters, log))

    # de-duplicate: company sites come first, so they win over board copies
    seen_keys, unique = set(), []
    for j in jobs:
        k = j.key()
        if (j.url and j.url in seen_keys) or k in seen_keys:
            continue
        seen_keys.update({k, j.url} - {""})
        unique.append(j)

    score_jobs(unique, resume_text, cfg.get("scoring") or {}, filters)

    out = Path(out_path)
    prev, tracked = load_previous(out)
    seen_file = out.with_suffix(".seen.json")
    ever_seen = set(json.loads(seen_file.read_text())) if seen_file.exists() else set()
    for j in unique:
        old = prev.get(j.url) or prev.get(j.key())
        if old:
            j.status, j.notes = old.status, old.notes
        j.is_new = j.key() not in ever_seen
    current = {j.key() for j in unique}
    for t in tracked:  # keep rows you're tracking even if the posting came down
        if t.key() not in current:
            t.flags.append("no longer listed")
            t.is_new = False
            unique.append(t)

    seen_file.write_text(json.dumps(sorted(ever_seen | current)))
    write_excel(unique, log_rows, str(out), {
        "Companies searched": len(cfg.get("companies") or []),
        "Job boards": ", ".join(boards_cfg.get("sites") or []) if boards_cfg.get("enabled") else "off",
        "Locations": ", ".join(search.get("locations") or []) or "any",
        "Jobs in sheet": len(unique),
    })
    return unique


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bankjobs", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="fetch, rank, write Excel")
    r.add_argument("--config", default="config.yaml")
    r.add_argument("--resume", required=True, help="PDF, DOCX, TXT or MD")
    r.add_argument("--out", default="jobs.xlsx")
    d = sub.add_parser("detect", help="check which careers URLs are supported")
    d.add_argument("urls", nargs="+")
    a = ap.parse_args(argv)

    if a.cmd == "detect":
        for u in a.urls:
            try:
                info = detect(u)
                print(f"OK  {info['ats']:<10} {u}\n    - name: CHANGE_ME\n      careers_url: {u}")
            except UnsupportedSite as e:
                print(f"NO  {e}")
        return 0

    cfg = yaml.safe_load(Path(a.config).read_text()) or {}
    resume_text = read_resume(a.resume)
    print(f"Résumé: {len(resume_text.split())} words. Fetching...")
    jobs = run_pipeline(cfg, resume_text, a.out)
    print(f"\nWrote {len(jobs)} jobs to {a.out} (columns: {', '.join(n for n, _ in COLUMNS[:6])}...)")
    for j in sorted(jobs, key=lambda x: x.score, reverse=True)[:10]:
        print(f"  {j.score:5.1f}  {j.title[:55]:<55}  {j.company[:20]:<20}  {j.location[:25]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
