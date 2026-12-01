"""Rank jobs against a résumé.

Score (0-100) = fit_weight * text similarity   (TF-IDF cosine vs. résumé, scaled so the best match = 1)
              + title_weight * title boost      (title contains an entry-level / target word)
              + location_weight * location      (1 = preferred city, 0.5 = remote)
              - years_penalty                   (posting asks for more experience than max_years)

It's keyword overlap, not judgment: it finds the postings worth reading, it doesn't read them for you.
"""
from __future__ import annotations

import re

from .models import Filters, Job, words_re

YEARS = re.compile(
    r"(?i)\b(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b[^.\n]{0,60}?\bexperience"
)

DEFAULTS = {
    "fit_weight": 60,
    "title_weight": 25,
    "location_weight": 15,
    "years_penalty": 25,
    "max_years_experience": 2,
    "boost_title_words": ["analyst", "summer analyst", "new grad", "graduate", "entry level", "rotational",
                          "development program", "intern", "internship", "quantitative", "quant", "research"],
}


def years_required(text: str) -> int | None:
    vals = [int(m.group(1)) for m in YEARS.finditer(text or "")]
    vals = [v for v in vals if v <= 20]
    return min(vals) if vals else None


def score_jobs(jobs: list[Job], resume_text: str, scoring: dict, filters: Filters) -> None:
    if not jobs:
        return
    from sklearn.feature_extraction.text import TfidfVectorizer

    cfg = {**DEFAULTS, **(scoring or {})}
    boost = words_re(cfg["boost_title_words"])

    docs = [resume_text] + [f"{j.title} {j.title} {j.description}" for j in jobs]
    vec = TfidfVectorizer(
        stop_words="english", ngram_range=(1, 2), sublinear_tf=True,
        max_df=0.85 if len(jobs) >= 20 else 1.0,  # drops boilerplate (EEO text etc.) shared by most postings
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#&]+\b",
    )
    X = vec.fit_transform(docs)
    sims = (X[1:] @ X[0].T).toarray().ravel()
    top = sims.max() or 1.0
    feats = vec.get_feature_names_out()
    res = X[0].toarray().ravel()

    for i, j in enumerate(jobs):
        j.fit = float(sims[i] / top)
        title_bonus = 1.0 if boost and boost.search(j.title) else 0.0
        low = j.location.lower()
        if any(c in low for c in filters.cities):
            loc_bonus = 1.0
        elif "remote" in low:
            loc_bonus = 0.5
        else:
            loc_bonus = 0.0 if filters.cities else 1.0

        penalty = 0.0
        j.years_required = years_required(j.description)
        if j.years_required is not None and j.years_required > cfg["max_years_experience"]:
            penalty += cfg["years_penalty"]
            j.flags.append(f"asks {j.years_required}+ yrs")
        if len(j.description) < 300 and "no description" not in j.flags:
            j.flags.append("short description")

        j.score = round(max(0.0, min(100.0, cfg["fit_weight"] * j.fit + cfg["title_weight"] * title_bonus
                                     + cfg["location_weight"] * loc_bonus - penalty)), 1)

        prod = X[i + 1].toarray().ravel() * res
        idx = prod.argsort()[::-1][:6]
        j.matched_terms = [feats[k] for k in idx if prod[k] > 0]
