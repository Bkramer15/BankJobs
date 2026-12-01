"""Write the ranked jobs to a formatted Excel tracker."""
from __future__ import annotations

from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .models import Job

COLUMNS = [
    ("New", 6), ("Score", 7), ("Title", 44), ("Company", 22), ("Location", 28), ("Posted", 12),
    ("Yrs Req", 8), ("Flags", 20), ("Why it matched", 42), ("Pay", 16), ("Source", 11), ("Link", 7),
    ("Status", 13), ("Notes", 30), ("Description", 70),
]
STATUSES = ["Not applied", "Applied", "Assessment", "Interview", "Rejected", "Offer", "Skip"]
HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
NEW_FILL = PatternFill("solid", fgColor="E8F1FB")


def _txt(v, limit=2000) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or ""))[:limit]


def _header(ws, names_widths):
    ws.append([n for n, _ in names_widths])
    for i, (_, w) in enumerate(names_widths, start=1):
        c = ws.cell(row=1, column=i)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), HEADER_FILL
        c.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[1].height = 20


def write_excel(jobs: list[Job], log_rows: list[tuple], path: str, meta: dict) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Jobs"
    _header(ws, COLUMNS)
    col = {n: i for i, (n, _) in enumerate(COLUMNS, start=1)}

    for j in sorted(jobs, key=lambda x: x.score, reverse=True):
        ws.append([
            "NEW" if j.is_new else "", j.score, _txt(j.title), _txt(j.company), _txt(j.location, 200),
            _txt(j.posted), j.years_required if j.years_required is not None else "", _txt(", ".join(j.flags)),
            _txt(", ".join(j.matched_terms)), _txt(j.pay), _txt(j.source), "Open" if j.url else "",
            _txt(j.status) or "Not applied", _txt(j.notes), _txt(j.description.replace("\n", " "), 1500),
        ])
        r = ws.max_row
        if j.url:
            link = ws.cell(row=r, column=col["Link"])
            link.hyperlink, link.style = j.url, "Hyperlink"
        if j.is_new:
            ws.cell(row=r, column=col["New"]).fill = NEW_FILL

    last = ws.max_row
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(last, 2)}"
    if last >= 2:
        score_col = get_column_letter(col["Score"])
        ws.conditional_formatting.add(
            f"{score_col}2:{score_col}{last}",
            ColorScaleRule(start_type="num", start_value=0, start_color="F8696B",
                           mid_type="num", mid_value=50, mid_color="FFEB84",
                           end_type="num", end_value=100, end_color="63BE7B"))
        dv = DataValidation(type="list", formula1='"' + ",".join(STATUSES) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        status_col = get_column_letter(col["Status"])
        dv.add(f"{status_col}2:{status_col}{last}")

    lg = wb.create_sheet("Run log")
    _header(lg, [("Source", 12), ("Company / query", 40), ("Fetched", 9), ("Kept", 7), ("Error", 90)])
    for row in log_rows:
        lg.append([_txt(x, 500) for x in row[:2]] + list(row[2:4]) + [_txt(row[4], 500)])

    ab = wb.create_sheet("About")
    ab.column_dimensions["A"].width, ab.column_dimensions["B"].width = 22, 90
    for k, v in [("Generated", datetime.now().strftime("%Y-%m-%d %H:%M")), *meta.items(),
                 ("Score", "0-100: résumé keyword similarity + entry-level title + preferred city "
                           "- penalty if the posting asks for more years than your max. Read the posting.")]:
        ab.append([k, _txt(v, 1000)])
        ab.cell(row=ab.max_row, column=1).font = Font(bold=True)

    wb.save(path)
