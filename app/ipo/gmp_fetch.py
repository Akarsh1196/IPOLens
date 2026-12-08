"""OPTIONAL auto-fetch of GMP data. DISABLED by default (ENABLE_GMP_FETCH=false).

WARNING for the person enabling this:
  * Check the data source's Terms of Service and robots.txt BEFORE fetching.
    Many sites forbid automated access. You are responsible for what you fetch.
  * No site is hard-coded here on purpose. You put the page's URL in `.env`
    (GMP_SOURCE_URL). The browser can never choose the URL, so the server
    cannot be tricked into fetching arbitrary addresses.
  * GMP is an unofficial indicator. Fetched values are shown as a PREVIEW and
    saved only when you click Save, with the site's name as the source.

How it works: download one page (https only, robots.txt respected, size and
time limits), find HTML tables with a column whose header mentions "GMP",
and pick the row whose name best matches the company. Pages that build their
tables with JavaScript cannot be read (the table is not in the HTML).
"""

import difflib
import re
import urllib.robotparser
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx

from app.config import get_settings

USER_AGENT = "IPOLens/0.1 (personal research tool; respects robots.txt)"
MAX_BYTES = 3_000_000
TIMEOUT = 12.0


class FetchError(RuntimeError):
    """Readable reason the fetch did not work (shown to the user)."""


# ------------------------------------------------------------------ download
def _same_site(a: str, b: str) -> bool:
    strip = lambda h: (h or "").lower().removeprefix("www.")  # noqa: E731
    return strip(a) == strip(b)


def _robots_allows(url: str) -> bool:
    parts = urlparse(url)
    try:
        r = httpx.get(
            f"https://{parts.hostname}/robots.txt",
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
    except httpx.HTTPError:
        return True  # no robots.txt reachable: the standard says fetching is allowed
    if r.status_code in (401, 403):
        return False
    if r.status_code >= 400:
        return True
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(r.text.splitlines())
    return rp.can_fetch(USER_AGENT, url) and rp.can_fetch("IPOLens", url)


def fetch_text(url: str) -> str:
    if not get_settings().enable_gmp_fetch:
        raise FetchError(
            "GMP fetching is disabled. Set ENABLE_GMP_FETCH=true in .env after "
            "checking the source's terms of service and robots.txt."
        )
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        raise FetchError("GMP_SOURCE_URL must be an https:// address.")
    if not _robots_allows(url):
        raise FetchError(f"{parts.hostname}'s robots.txt does not allow automated access to that page.")
    try:
        with httpx.stream(
            "GET",
            url,
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            follow_redirects=True,
        ) as r:
            final = urlparse(str(r.url))
            if final.scheme != "https" or not _same_site(final.hostname, parts.hostname):
                raise FetchError("The page redirected to a different site; not following it.")
            if r.status_code in (401, 403, 429):
                raise FetchError(f"{parts.hostname} refused the request (HTTP {r.status_code}).")
            if r.status_code >= 400:
                raise FetchError(f"{parts.hostname} answered HTTP {r.status_code}.")
            chunks, size = [], 0
            for chunk in r.iter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    break
            return b"".join(chunks)[:MAX_BYTES].decode(r.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as e:
        raise FetchError(f"Could not reach {parts.hostname}: {type(e).__name__}.") from None


# --------------------------------------------------------------- HTML tables
class _Tables(HTMLParser):
    """Collect every <table> as a list of rows of cell texts (stdlib only)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.links: list[list[str]] = []  # first <a href> of each row, parallel to tables
        self._stack: list[list[list[str]]] = []
        self._lstack: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._stack.append([])
            self._lstack.append([])
        elif tag == "tr" and self._stack:
            self._stack[-1].append([])
            self._lstack[-1].append(dict(attrs).get("data-href") or "")  # clickable rows
        elif tag in ("td", "th") and self._stack:
            if not self._stack[-1]:
                self._stack[-1].append([])
                self._lstack[-1].append("")
            self._cell = []
        elif tag == "a" and self._lstack and self._lstack[-1] and not self._lstack[-1][-1]:
            self._lstack[-1][-1] = dict(attrs).get("href") or ""
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._stack:
            self._stack[-1][-1].append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "table" and self._stack:
            rows, links = self._stack.pop(), self._lstack.pop()
            keep = [i for i, r in enumerate(rows) if r]
            self.tables.append([rows[i] for i in keep])
            self.links.append([links[i] for i in keep])

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


_NUM = re.compile(r"[-+−–]?\s*\d[\d,]*(?:\.\d+)?")


def parse_gmp_value(cell: str) -> float | None:
    """'₹45 (12.5%)' -> 45.0, '-12' -> -12.0, '–' or '' -> None."""
    m = _NUM.search(cell.replace("₹", " ").replace("Rs.", " ").replace("Rs", " "))
    if not m:
        return None
    raw = m.group(0).replace(" ", "").replace(",", "").replace("−", "-").replace("–", "-")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_gmp_tables(html: str) -> list[dict]:
    """Every row of every table that has a 'GMP' column: [{'name', 'gmp', 'gmp_text'}]."""
    p = _Tables()
    p.feed(html)
    out = []
    for table, links in zip(p.tables, p.links, strict=True):
        for hi, header in enumerate(table[:3]):  # header is usually the first row
            low = [c.lower() for c in header]
            gmp_col = next((i for i, c in enumerate(low) if "gmp" in c or "grey market" in c), None)
            if gmp_col is None:
                continue
            name_col = next(
                (
                    i
                    for i, c in enumerate(low)
                    if i != gmp_col and re.search(r"\b(ipo|name|company|issue)\b", c)
                ),
                0,
            )
            for row, link in zip(table[hi + 1 :], links[hi + 1 :], strict=True):
                if len(row) <= max(gmp_col, name_col) or not row[name_col]:
                    continue
                cells = {low[i]: c for i, c in enumerate(row) if i < len(low)}
                out.append(
                    {
                        "name": row[name_col],
                        "gmp": parse_gmp_value(row[gmp_col]),
                        "gmp_text": row[gmp_col],
                        "cells": cells,
                        "link": link,
                    }
                )
            break
    return out


# ------------------------------------------------------------- name matching
_STOP = {
    "limited",
    "ltd",
    "ipo",
    "private",
    "pvt",
    "india",
    "the",
    "and",
    "co",
    "company",
    "sme",
    "nse",
    "bse",
    "mainboard",
    "upcoming",
    "ongoing",
    "open",
    "closed",
    "listed",
}


def _tokens(name: str) -> list[str]:
    name = re.sub(r"\(.*?\)", " ", name.lower())
    return [t for t in re.findall(r"[a-z0-9]+", name) if t not in _STOP]


def match_row(company: str, rows: list[dict]) -> tuple[dict | None, float]:
    want = _tokens(company)
    if not want:
        return None, 0.0
    best, best_score = None, 0.0
    for r in rows:
        got = _tokens(r["name"])
        if not got:
            continue
        score = difflib.SequenceMatcher(None, " ".join(want), " ".join(got)).ratio()
        if got[: len(want)] == want or want[: len(got)] == got:
            score = max(score, 0.9)  # "Encube Ethicals" vs "Encube Ethicals Ltd IPO"
        elif want[0] != got[0]:
            score *= 0.6  # different first word: probably a different company
        if score > best_score:
            best, best_score = r, score
    return (best, round(best_score, 2)) if best_score >= 0.75 else (None, round(best_score, 2))


# --------------------------------------------------------------- IPO details
_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}


def parse_date(text: str) -> str | None:
    """'03 Dec 2026', 'Dec 06, 2026', '2026-12-03' -> '2026-12-03'. No year -> None."""
    t = text.lower()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"(\d{1,2})\s+([a-z]{3})[a-z]*,?\s+(\d{4})", t) or None
        if m:
            d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
        else:
            m = re.search(r"([a-z]{3})[a-z]*\s+(\d{1,2}),?\s+(\d{4})", t)
            if not m:
                return None
            mon, d, y = m.group(1), int(m.group(2)), int(m.group(3))
        if mon not in _MONTHS:
            return None
        mo = _MONTHS[mon]
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def _num(text: str) -> float | None:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    return float(m.group(0).replace(",", "")) if m else None


_BAND = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:-|–|—|to)\s*₹?\s*(\d[\d,]*(?:\.\d+)?)")


def _band(text: str) -> tuple[float, float] | None:
    m = _BAND.search((text or "").replace("Rs.", "").replace("Rs", ""))
    if not m:
        return None
    lo, hi = (float(g.replace(",", "")) for g in m.groups())
    return (lo, hi) if 0 < lo <= hi else None


def ipo_from_row(row: dict) -> dict:
    """What the GMP list row itself says: price band, issue size, category, status."""
    out: dict = {}
    for head, cell in (row.get("cells") or {}).items():
        if ("price" in head and "est" not in head and "list" not in head) or "band" in head:
            b = _band(cell)
            if b:
                out["price_lower"], out["price_upper"] = b
        elif "size" in head and re.search(r"cr", cell, re.I):
            out["issue_size_cr"] = _num(cell)
    words = set(re.findall(r"[a-z]+", row["name"].lower()))
    out["category"] = "sme" if "sme" in words else "mainboard"
    for w, st in (
        ("upcoming", "upcoming"),
        ("ongoing", "open"),
        ("open", "open"),
        ("closed", "closed"),
        ("listed", "listed"),
    ):
        if w in words:
            out["status"] = st
            break
    return out


def parse_ipo_detail(html: str) -> dict:
    """Dates and lot size from a company's own page (tables like Event/Date and Lots/Shares)."""
    p = _Tables()
    p.feed(html)
    out: dict = {}
    keys = (
        ("open", "open_date"),
        ("close", "close_date"),
        ("allotment", "allotment_date"),
        ("listing", "listing_date"),
    )
    for table in p.tables:
        for row in table:
            if len(row) < 2:
                continue
            label = row[0].lower()
            for word, key in keys:
                if word in label and "refund" not in label and key not in out:
                    d = parse_date(row[1])
                    if d:
                        out[key] = d
        head = [c.lower() for c in table[0]] if table else []
        if "shares" in head and any("lot" in c for c in head) and "lot_size" not in out:
            si, li = head.index("shares"), next(i for i, c in enumerate(head) if "lot" in c)
            for row in table[1:]:
                if len(row) > max(si, li) and _num(row[li]) == 1:  # the 1-lot row = minimum application
                    n = _num(row[si])
                    if n:
                        out["lot_size"] = int(n)
                    break
    if "price_upper" not in out:
        text = re.sub(r"<[^>]+>", " ", html)
        m = re.search(
            r"price band[^0-9₹]{0,20}₹?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:-|–|to)\s*₹?\s*(\d[\d,]*(?:\.\d+)?)",
            text,
            re.I,
        )
        if m:
            out["price_lower"], out["price_upper"] = (float(g.replace(",", "")) for g in m.groups())
    return out


def fetch_detail(list_url: str, link: str) -> dict:
    """Follow the row's link (same site only). If that page has no dates, try its parent page."""
    from urllib.parse import urljoin

    if not link:
        return {}
    url = urljoin(list_url, link)
    if not _same_site(urlparse(url).hostname, urlparse(list_url).hostname):
        return {}
    tried = []
    for u in (url, url.rstrip("/").rsplit("/", 1)[0]):
        if u in tried or not urlparse(u).path.strip("/"):
            continue
        tried.append(u)
        try:
            d = parse_ipo_detail(fetch_text(u))
        except FetchError:
            continue
        if any(k.endswith("_date") for k in d):
            return d
    return {}


# ------------------------------------------------------------------ preview
def preview_gmp(company: str) -> dict:
    """Fetch the configured page and find this company's GMP. Saves nothing."""
    url = get_settings().gmp_source_url.strip()
    if not url:
        raise FetchError("Set GMP_SOURCE_URL in .env to the https page that lists IPO GMPs.")
    html = fetch_text(url)
    rows = parse_gmp_tables(html)
    host = (urlparse(url).hostname or "").removeprefix("www.")
    base = {"source": host, "url": url, "on_date": date.today().isoformat(), "rows_seen": len(rows)}
    if not rows:
        return {
            **base,
            "found": False,
            "message": "No table with a GMP column was found on that page. The site may build its "
            "table with JavaScript, which IPOLens cannot read; try another page or enter GMP manually.",
        }
    row, score = match_row(company, rows)
    if row is None:
        return {
            **base,
            "found": False,
            "message": f"{company} is not listed on that page (checked {len(rows)} rows).",
        }
    if row["gmp"] is None:
        return {
            **base,
            "found": False,
            "matched_name": row["name"],
            "ipo": {**ipo_from_row(row), **fetch_detail(url, row.get("link", ""))},
            "message": f"Found '{row['name']}' but its GMP cell ('{row['gmp_text']}') has no number yet.",
        }
    ipo = {**ipo_from_row(row), **fetch_detail(url, row.get("link", ""))}
    return {
        **base,
        "found": True,
        "matched_name": row["name"],
        "match_score": score,
        "gmp": row["gmp"],
        "gmp_text": row["gmp_text"],
        "ipo": ipo,
    }
