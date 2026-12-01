"""Shared data model and text helpers."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_BLOCK = re.compile(r"(?i)<\s*(?:br|/p|/li|/h[1-6]|/div|li|/tr)\b[^>]*>")
_TAG = re.compile(r"<[^>]+>")
_COMPANY_SUFFIX = re.compile(
    r"\b(inc|llc|l\.?p|ltd|corp(oration)?|co|company|group|holdings?|n\.?a|plc|"
    r"bank|bancorp|financial|securities|the)\b\.?",
    re.I,
)


def strip_html(s: str | None) -> str:
    """HTML (possibly entity-escaped, as Greenhouse sends it) -> plain text."""
    if not s:
        return ""
    s = html.unescape(s)
    s = _BLOCK.sub("\n", s)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0​]+", " ", s)
    s = re.sub(r"\s*\n\s*", "\n", s)
    return s.strip()


def words_re(words) -> re.Pattern | None:
    words = [w for w in (words or []) if str(w).strip()]
    if not words:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(str(w).strip()) for w in words) + r")\b", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def norm_company(s: str) -> str:
    return _norm(_COMPANY_SUFFIX.sub(" ", s or ""))


def city_token(location: str) -> str:
    """'Charlotte, NC' / 'Charlotte, North Carolina' -> 'charlotte'."""
    first = re.split(r"[;,|/]| - ", location or "")[0]
    return _norm(first)


@dataclass
class Job:
    title: str
    company: str
    location: str = ""
    url: str = ""
    posted: str = ""
    description: str = ""
    source: str = ""
    job_type: str = ""
    pay: str = ""
    # filled in by scoring
    score: float = 0.0
    fit: float = 0.0
    years_required: int | None = None
    flags: list[str] = field(default_factory=list)
    matched_terms: list[str] = field(default_factory=list)
    is_new: bool = True
    # carried over from the previous spreadsheet
    status: str = "Not applied"
    notes: str = ""

    def key(self) -> str:
        return f"{norm_company(self.company)}|{_norm(self.title)}|{city_token(self.location)}"


class Filters:
    """Title and location filters from the `search` block of the config."""

    AMBIGUOUS_LOC = re.compile(r"\d+\s+locations|multiple|various|^$", re.I)

    def __init__(self, search: dict):
        self.include = words_re(search.get("include_title_words"))
        self.exclude = words_re(search.get("exclude_title_words"))
        self.cities = [c.split(",")[0].strip().lower() for c in search.get("locations") or [] if c.strip()]
        self.allow_remote = bool(search.get("allow_remote", True))

    def title_ok(self, title: str) -> bool:
        if self.exclude and self.exclude.search(title or ""):
            return False
        if self.include and not self.include.search(title or ""):
            return False
        return True

    def location_ok(self, loc: str) -> bool:
        if not self.cities:
            return True
        low = (loc or "").strip().lower()
        if self.AMBIGUOUS_LOC.search(low):
            return True  # can't tell yet; keep it
        if self.allow_remote and "remote" in low:
            return True
        return any(c in low for c in self.cities)
