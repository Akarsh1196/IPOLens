"""Parsing and formatting numbers the way Indian filings write them."""

import re

_YEAR_PATTERNS = [
    # "March 31, 2024", "31 March 2024", "As at March 31, 2024"
    re.compile(r"(?:march\s+31,?\s+|31(?:st)?\s+march,?\s+)(20\d\d)", re.I),
    # "FY 2023-24", "F.Y. 2023-24", "2023-24", "Fiscal 2023-24"
    re.compile(r"(?:fy|f\.y\.|fiscal(?:\s+year)?)?\s*(20\d\d)\s*[-/–]\s*(\d\d)\b", re.I),
    # "FY 2024", "FY2024", "Fiscal 2024", "Fiscal Year 2024"
    re.compile(r"(?:fy|f\.y\.|fiscal(?:\s+year)?)\s*[-:]?\s*(20\d\d)\b", re.I),
    # "FY24"
    re.compile(r"\bfy\s*(\d\d)\b", re.I),
]


def normalize_fy(token: str) -> str | None:
    """Turn any year label into 'FY2024' (FY ends in March of that year). None if not a year."""
    t = token.strip()
    m = _YEAR_PATTERNS[0].search(t)
    if m:
        return f"FY{m.group(1)}"
    m = _YEAR_PATTERNS[1].search(t)
    if m:
        start = int(m.group(1))
        return f"FY{start + 1}"
    m = _YEAR_PATTERNS[2].search(t)
    if m:
        return f"FY{m.group(1)}"
    m = _YEAR_PATTERNS[3].search(t)
    if m:
        return f"FY20{m.group(1)}"
    return None


def parse_number(cell: str) -> float | None:
    """'1,20,450.25' -> 120450.25 ; '(1,234)' -> -1234 ; '-' / 'NA' -> None."""
    if cell is None:
        return None
    t = cell.strip().replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("%", "").strip()
    if not t or t in {"-", "–", "—", "NA", "N.A.", "N/A", "nil", "Nil"}:
        return None
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").replace(",", "").replace(" ", "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", t):
        return None
    v = float(t)
    return -v if neg else v


def indian_group(n: float, decimals: int = 2) -> str:
    """1204500.5 -> '12,04,500.50'"""
    s = f"{abs(n):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join([*parts, tail])
    return ("-" if n < 0 else "") + whole + (f".{frac}" if decimals else "")


_TO_CRORE = {"INR lakh": 1 / 100, "INR crore": 1.0, "INR million": 1 / 10, "INR billion": 100.0}


def to_crore(value: float, unit: str) -> float | None:
    f = _TO_CRORE.get(unit)
    return None if f is None else value * f


def format_money(value: float, unit: str) -> str:
    """Show the stored number with its original unit, plus a crore view for lakh/million."""
    base = f"Rs. {indian_group(value)} {unit.replace('INR ', '')}"
    cr = to_crore(value, unit)
    if cr is not None and unit != "INR crore":
        base += f" (= Rs. {indian_group(cr)} crore)"
    return base
