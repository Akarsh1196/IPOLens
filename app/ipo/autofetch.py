"""Keep a company's IPO details and GMP up to date from GMP_SOURCE_URL.

Runs only when ENABLE_GMP_FETCH=true and GMP_SOURCE_URL is set in .env (see
gmp_fetch.py for the safety rules: https only, robots.txt, size/time limits).

Called automatically when you open the IPO & GMP page and when you ask an IPO
or GMP question. To be polite to the site it fetches a company at most once
every MIN_GAP_SECONDS; the "Refresh now" button skips that wait.

What gets saved:
  * IPO details (price band, lot size, issue size, dates, category, status):
    every field the site gives overwrites the stored one, and `source` becomes
    the site's name. Fields the site does not give are left as they were.
  * GMP: one row per day per site, refreshed on each fetch (note "auto-fetched...").
"""

import logging
import time
from datetime import date

from app.config import get_settings
from app.db.models import GMPEntry
from app.db.session import session_scope
from app.ipo import gmp_fetch
from app.ipo.service import add_gmp, upsert_ipo

log = logging.getLogger(__name__)
MIN_GAP_SECONDS = 300
FETCH_NOTE = "auto-fetched"
_last: dict[int, float] = {}


def enabled() -> bool:
    s = get_settings()
    return bool(s.enable_gmp_fetch and s.gmp_source_url.strip())


def _save_gmp(company_id: int, on_date: str, gmp: float, source: str, matched: str) -> None:
    day = date.fromisoformat(on_date)
    with session_scope() as db:
        e = (  # today's fetched row (from any earlier fetch): refresh it, no duplicates
            db.query(GMPEntry)
            .filter_by(company_id=company_id, on_date=day, source=source[:100])
            .filter(GMPEntry.note.like(FETCH_NOTE + "%"))
            .first()
        )
        if e is not None:
            e.gmp = gmp
            return
    add_gmp(company_id, day, gmp, source, f"{FETCH_NOTE}: {matched}")


def refresh(company_id: int, company_name: str, force: bool = False) -> dict:
    """Fetch and save. Never raises: returns {"refreshed": bool, "message": str, ...}."""
    if not enabled():
        return {"refreshed": False, "message": "Fetching is off (ENABLE_GMP_FETCH / GMP_SOURCE_URL in .env)."}
    now = time.monotonic()
    if not force and now - _last.get(company_id, -1e9) < MIN_GAP_SECONDS:
        return {"refreshed": False, "message": "Fetched less than 5 minutes ago."}
    _last[company_id] = now
    try:
        p = gmp_fetch.preview_gmp(company_name)
    except Exception as e:  # network, robots.txt, bad URL: keep what is stored
        log.info("Auto-fetch skipped: %s", e)
        return {
            "refreshed": False,
            "message": str(e) if isinstance(e, gmp_fetch.FetchError) else "Fetch failed.",
        }
    saved = []
    if p.get("ipo"):
        upsert_ipo(company_id, {**p["ipo"], "source": p["source"]})
        saved.append("IPO details")
    if p.get("found"):
        _save_gmp(company_id, p["on_date"], p["gmp"], p["source"], p.get("matched_name", ""))
        saved.append("GMP")
    if not saved:
        return {"refreshed": False, "message": p.get("message", "Nothing found.")}
    return {
        "refreshed": True,
        "source": p["source"],
        "matched_name": p.get("matched_name"),
        "message": f"Updated {' and '.join(saved)} from {p['source']} ({p.get('matched_name')}).",
    }
