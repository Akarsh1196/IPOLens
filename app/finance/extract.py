"""Deterministic financial-metric extraction (no LLM involved).

How it works, in plain words:
  1. Look at the tables pdfplumber found. Find the header row with years
     ("Fiscal 2024 | Fiscal 2023 ..."), then read the rows whose label we know
     ("Revenue from operations", "Net worth", ...).
  2. If a metric is not found in a table, fall back to text lines on the page.
  3. One-off facts (price band, lot size, issue size) come from text patterns.
Pages that mention "Restated" are preferred, because the Restated Consolidated
Financial Information is the most reliable section of a DRHP.
Every result remembers its page number and starts with status = "auto".
"""

import re
from dataclasses import dataclass

from app.db.models import Company, Document, Financial, IPODetail, Page, TableRow
from app.db.session import session_scope
from app.finance.numbers import normalize_fy, parse_number

# metric -> (label regexes, kind). kind: money | per_share | percent
YEARLY = {
    "revenue": ([r"revenue from operations"], "money"),
    "ebitda": ([r"^\s*ebitda\b", r"earnings before interest,? tax"], "money"),
    "pat": ([r"profit after tax", r"profit for the (year|period)", r"^\s*pat\b"], "money"),
    "net_worth": ([r"^\s*net worth"], "money"),
    "total_borrowings": ([r"total borrowings", r"total debt"], "money"),
    "eps": ([r"earnings per (equity )?share", r"^\s*eps\b"], "per_share"),
    "roe": ([r"return on (net worth|equity)", r"\bronw\b", r"^\s*roe\b"], "percent"),
    "roce": ([r"return on capital employed", r"\broce\b"], "percent"),
}
SINGLE = ["issue_size", "fresh_issue", "ofs", "price_band_lower", "price_band_upper", "lot_size"]
METRICS = list(YEARLY) + SINGLE

_UNIT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*(?:in\s*)?(lakhs?|crores?|millions?|billions?)", re.I)
_UNIT_RE2 = re.compile(r"\bin\s+(?:₹|rs\.?|inr)\s*(lakhs?|crores?|millions?|billions?)", re.I)
_MONEY = r"(?:rs\.?|₹|inr)\s*([\d,]+(?:\.\d+)?)\s*(crore|million|lakh)s?"


@dataclass
class Candidate:
    metric: str
    fiscal_year: str
    value: float
    unit: str
    page: int
    restated: bool
    source: str  # table | text


def _unit_from_text(text: str) -> str:
    m = _UNIT_RE2.search(text) or _UNIT_RE.search(text)
    if not m:
        return "INR (unit not stated)"
    return "INR " + m.group(1).lower().rstrip("s")


def _unit_for(kind: str, page_text: str) -> str:
    if kind == "percent":
        return "%"
    if kind == "per_share":
        return "INR per share"
    return _unit_from_text(page_text)


def _match_metric(label: str) -> str | None:
    low = label.lower().strip()
    for metric, (patterns, _) in YEARLY.items():
        if any(re.search(p, low) for p in patterns):
            if metric == "eps" and "diluted" in low:
                return None  # prefer basic EPS
            return metric
    return None


def _from_tables(rows_by_table: dict, page_text: dict[int, str]) -> list[Candidate]:
    out = []
    for (page, _), rows in rows_by_table.items():
        header_years: dict[int, str] = {}
        for row in rows:
            years = {i: fy for i, c in enumerate(row) if (fy := normalize_fy(c))}
            if len(years) >= 1 and not header_years:
                header_years = years
                break
        if not header_years:
            continue
        ptext = page_text.get(page, "")
        restated = "restated" in ptext.lower()
        for row in rows:
            if not row or not row[0]:
                continue
            metric = _match_metric(row[0])
            if not metric:
                continue
            unit = _unit_for(YEARLY[metric][1], ptext)
            if "(%)" in row[0] or "%" in row[0]:
                unit = "%"
            for col, fy in header_years.items():
                if col < len(row) and (v := parse_number(row[col])) is not None:
                    out.append(Candidate(metric, fy, v, unit, page, restated, "table"))
    return out


def _from_text(page_text: dict[int, str]) -> list[Candidate]:
    """Fallback: lines like 'Net worth 86,225.75 66,355.10' under a line of year labels."""
    out = []
    for page, text in page_text.items():
        restated = "restated" in text.lower()
        header_years: list[str] = []
        for line in text.splitlines():
            years = [fy for tok in re.split(r"\s{2,}|\|", line) if (fy := normalize_fy(tok))]
            if len(years) >= 2:
                header_years = years
                continue
            metric = _match_metric(re.split(r"\s\d", line, maxsplit=1)[0])
            if not metric or not header_years:
                continue
            nums = [parse_number(t) for t in re.findall(r"\(?-?[\d,]+(?:\.\d+)?\)?", line.split(None, 1)[-1])]
            nums = [n for n in nums if n is not None]
            if len(nums) >= len(header_years):
                unit = _unit_for(YEARLY[metric][1], text)
                for fy, v in zip(header_years, nums[-len(header_years) :], strict=True):
                    out.append(Candidate(metric, fy, v, unit, page, restated, "text"))
    return out


def _singles(page_text: dict[int, str]) -> list[Candidate]:
    out = []
    for page, text in page_text.items():
        flat = re.sub(r"\s+", " ", text)
        m = re.search(
            r"price band[^0-9]{0,60}(?:rs\.?|₹|inr)?\s*([\d,]+(?:\.\d+)?)\s*(?:to|-|–|and)\s*(?:rs\.?|₹|inr)?\s*([\d,]+(?:\.\d+)?)",
            flat,
            re.I,
        )
        if m:
            lo, hi = parse_number(m.group(1)), parse_number(m.group(2))
            if lo and hi and lo <= hi:
                out.append(Candidate("price_band_lower", "", lo, "INR per share", page, False, "text"))
                out.append(Candidate("price_band_upper", "", hi, "INR per share", page, False, "text"))
        m = re.search(
            r"(?:lot size|bid lot|minimum bid lot)[^0-9]{0,40}([\d,]+)\s*(?:equity )?shares",
            flat,
            re.I,
        )
        if m and (v := parse_number(m.group(1))):
            out.append(Candidate("lot_size", "", v, "shares", page, False, "text"))
        for metric, label in [
            ("issue_size", r"(?:total )?(?:issue|offer) size"),
            ("fresh_issue", r"fresh issue"),
            ("ofs", r"offer for sale"),
        ]:
            m = re.search(label + r"[^0-9]{0,60}" + _MONEY, flat, re.I)
            if m and (v := parse_number(m.group(1))):
                out.append(Candidate(metric, "", v, "INR " + m.group(2).lower(), page, False, "text"))
    return out


def extract_candidates(doc_id: int) -> list[Candidate]:
    """Run the extractor on one stored document. Does NOT save anything."""
    with session_scope() as db:
        pages = {p.page: p.text for p in db.query(Page).filter(Page.doc_id == doc_id)}
        rows_by_table: dict[tuple[int, int], list[list[str]]] = {}
        for r in (
            db.query(TableRow)
            .filter(TableRow.doc_id == doc_id)
            .order_by(TableRow.page, TableRow.table_idx, TableRow.row_idx)
        ):
            rows_by_table.setdefault((r.page, r.table_idx), []).append(r.cells)
    cands = _from_tables(rows_by_table, pages) + _from_text(pages) + _singles(pages)
    return cands


def _plausible(c: Candidate) -> bool:
    if c.metric in YEARLY and YEARLY[c.metric][1] == "money":
        if c.unit == "%":
            return False  # a percentage row (e.g. "% of revenue") is not an amount
        if c.metric == "revenue" and c.value <= 0:
            return False
    return True


def best_per_metric(cands: list[Candidate]) -> dict[tuple[str, str], Candidate]:
    """Pick one candidate per (metric, year).

    Yearly metrics: a DRHP repeats its key numbers on several pages (summary, restated financials,
    basis for offer price...), so the value found most often wins. If several different values were
    found and none repeats, the metric is left out: no number beats a wrong number. EBITDA / PAT
    larger than that year's revenue are dropped. Ties and one-off facts (price band, lot size) go to
    restated pages first, then tables, then the earliest page.
    """
    rank = lambda c: ("not stated" in c.unit, not c.restated, c.source != "table", c.page)  # noqa: E731
    groups: dict[tuple[str, str], list[Candidate]] = {}
    for c in cands:
        if _plausible(c):
            groups.setdefault((c.metric, c.fiscal_year), []).append(c)
    best: dict[tuple[str, str], Candidate] = {}
    for key, cs in groups.items():
        if not key[1]:  # one-off fact
            best[key] = min(cs, key=rank)
            continue
        votes: dict[float, int] = {}
        for c in cs:
            votes[c.value] = votes.get(c.value, 0) + 1
        top = max(votes.values())
        if top == 1 and len(votes) > 1:
            continue  # several values, none confirmed
        best[key] = min((c for c in cs if votes[c.value] == top), key=rank)
    for (metric, fy), c in list(best.items()):
        rev = best.get(("revenue", fy))
        if metric in ("ebitda", "pat") and rev and rev.unit == c.unit and c.value > rev.value:
            del best[(metric, fy)]
    return best


def extract_and_store(doc_id: int) -> int:
    """Extract numbers for a document and save them as status='auto'. Returns how many were saved."""
    best = best_per_metric(extract_candidates(doc_id))
    saved = 0
    with session_scope() as db:
        doc = db.get(Document, doc_id)
        for (metric, fy), c in best.items():
            row = (
                db.query(Financial)
                .filter_by(company_id=doc.company_id, metric=metric, fiscal_year=fy)
                .first()
            )
            if row and row.status == "verified":
                continue  # never overwrite a number a human checked
            if row is None:
                row = Financial(company_id=doc.company_id, metric=metric, fiscal_year=fy)
                db.add(row)
            row.doc_id, row.value, row.unit, row.source_page, row.status = (
                doc_id,
                c.value,
                c.unit,
                c.page,
                "auto",
            )
            saved += 1
        # Re-extraction: drop this document's old machine-extracted rows that no longer pass the checks.
        for row in db.query(Financial).filter_by(company_id=doc.company_id, doc_id=doc_id, status="auto"):
            if (row.metric, row.fiscal_year) not in best:
                db.delete(row)
        _prefill_ipo_details(db, doc.company_id, best)
    return saved


def _prefill_ipo_details(db, company_id: int, best) -> None:
    """If we found the price band / lot size / issue size, pre-fill empty IPO fields."""
    g = lambda m: best[(m, "")].value if (m, "") in best else None  # noqa: E731
    if all(g(m) is None for m in ("price_band_lower", "price_band_upper", "lot_size", "issue_size")):
        return
    ipo = db.query(IPODetail).filter_by(company_id=company_id).first() or IPODetail(company_id=company_id)
    db.add(ipo)
    ipo.price_lower = ipo.price_lower or g("price_band_lower")
    ipo.price_upper = ipo.price_upper or g("price_band_upper")
    ipo.lot_size = ipo.lot_size or (int(g("lot_size")) if g("lot_size") else None)
    if ipo.issue_size_cr is None and (c := best.get(("issue_size", ""))):
        from app.finance.numbers import to_crore

        ipo.issue_size_cr = to_crore(c.value, c.unit)


def company_name(company_id: int) -> str:
    with session_scope() as db:
        c = db.get(Company, company_id)
        return c.name if c else ""
