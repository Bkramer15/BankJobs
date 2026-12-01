# bankjobs

Pull entry-level finance jobs **straight from bank and fund career sites**, plus the big job boards,
rank them against your résumé, and get one Excel tracker you can sort, filter and update.

- **Company career sites:** Workday (many banks), Greenhouse, Lever and Ashby, through their public job APIs. No login and no browser.
- **Job boards (optional):** Indeed, Google Jobs, ZipRecruiter and Glassdoor via [JobSpy](https://github.com/speedyapply/JobSpy). These catch banks on Oracle, Phenom or custom sites.
- **Ranking:** TF-IDF similarity to your résumé, a boost for entry-level titles and your cities, and a penalty when a posting asks for more years than you have.
- **Tracker:** Status and Notes survive reruns, new postings are tagged `NEW`, and rows you're tracking stay even after the posting comes down.
- **Private:** your résumé is read locally and never uploaded anywhere. There's no AI API and no account.

## Install

```bash
git clone https://github.com/<you>/bankjobs && cd bankjobs
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements-boards.txt                   # optional: job boards
cp config.example.yaml config.yaml
```

## Use

1. **Add firms.** Open a firm's careers site, click into any job, hit *Apply*, and copy the URL of the page you land on. Check it:
   ```bash
   python -m bankjobs detect https://<bank>.wd1.myworkdayjobs.com/External https://jobs.lever.co/<firm>
   ```
   Paste the `OK` lines into `companies:` in `config.yaml`. Firms that come back `NO` are covered by `boards:`.
2. **Set your filters:** cities, title include/exclude words, and the maximum years of experience.
3. **Run:**
   ```bash
   python -m bankjobs run --resume ~/resume.pdf --out jobs.xlsx
   ```
   Rerun daily or weekly into the same file. Your Status and Notes are kept.

## The spreadsheet

| Sheet | What's on it |
|---|---|
| **Jobs** | Ranked postings: score (color-coded), title, firm, location, posted date, years asked, flags, matching keywords, pay if listed, link, Status dropdown, Notes, description |
| **Run log** | Each firm and query: how many jobs were fetched and kept, plus errors (blocked, unsupported site, etc.) |
| **About** | Run settings and how the score works |

## How the score works, and its limits

`score = 60 × résumé similarity + 25 × entry-level title + 15 × preferred city − 25 if it asks for more years than your max`.
All of these weights can be changed under `scoring:`. It measures keyword overlap, so it's a triage tool: it tells you which postings to read first, not which to apply to. Postings with short descriptions get flagged because their scores are less reliable.

## Etiquette and terms

- The default pause between requests is 1 second, with retries and backoff. Keep it there, and run it once a day at most.
- Workday, Greenhouse, Lever and Ashby job lists are public data that the firms publish for applicants.
- **LinkedIn is off by default.** Scraping it breaks LinkedIn's User Agreement and can get your account restricted. Turning it on is your own call.
- This tool finds and ranks jobs. It doesn't apply for you, and it shouldn't.

## Tests

```bash
python tests/test_offline.py      # offline, fake HTTP
```

## License

MIT
# BankJobs
