"""IPO details, GMP history, listing outcomes and the GMP backtest."""

import csv
import io
from datetime import date

from app.db.models import Company, GMPEntry, IPODetail, ListingOutcome
from app.db.session import session_scope

GMP_WARNING = (
    "GMP is an unofficial grey-market indicator. It is not issued or verified by SEBI, NSE or BSE "
    "and can be wrong or manipulated."
)
MIN_BACKTEST_IPOS = 10

LISTING_TEMPLATE = (
    "# IPOLens listing-outcome import. One row per IPO. Dates are YYYY-MM-DD. Delete these comment lines if you like.\n"
    "# Fill ONLY from public records (exchange listing data, your own notes). Never invent values.\n"
    "company,upper_price,gmp,listing_price,day1_close,listing_date,gmp_source,note,is_demo\n"
    "Example Company Ltd (EXAMPLE),100,20,118,121,2024-01-15,your source name,last GMP before listing,true\n"
)

_IPO_FIELDS = [
    "price_lower",
    "price_upper",
    "lot_size",
    "open_date",
    "close_date",
    "allotment_date",
    "listing_date",
    "issue_size_cr",
    "category",
    "status",
    "source",
]
_DATE_FIELDS = {"open_date", "close_date", "allotment_date", "listing_date"}


def _ipo_dict(ipo: IPODetail | None, company_id: int) -> dict:
    if ipo is None:
        return {"company_id": company_id, "exists": False}
    d = {"company_id": company_id, "exists": True}
    for f in _IPO_FIELDS:
        v = getattr(ipo, f)
        d[f] = v.isoformat() if isinstance(v, date) else v
    return d


def get_ipo(company_id: int) -> dict:
    with session_scope() as db:
        return _ipo_dict(db.query(IPODetail).filter_by(company_id=company_id).first(), company_id)


def upsert_ipo(company_id: int, data: dict) -> dict:
    with session_scope() as db:
        if db.get(Company, company_id) is None:
            raise ValueError("Unknown company")
        ipo = db.query(IPODetail).filter_by(company_id=company_id).first()
        if ipo is None:
            ipo = IPODetail(company_id=company_id)
            db.add(ipo)
        for f in _IPO_FIELDS:
            if f in data and data[f] not in (None, ""):
                v = data[f]
                setattr(ipo, f, date.fromisoformat(v) if f in _DATE_FIELDS and isinstance(v, str) else v)
        db.flush()
        return _ipo_dict(ipo, company_id)


def add_gmp(company_id: int, on_date: date, gmp: float, source: str = "manual", note: str = "") -> dict:
    with session_scope() as db:
        if db.get(Company, company_id) is None:
            raise ValueError("Unknown company")
        e = GMPEntry(company_id=company_id, on_date=on_date, gmp=gmp, source=source[:100], note=note)
        db.add(e)
        db.flush()
        return {
            "id": e.id,
            "on_date": e.on_date.isoformat(),
            "gmp": e.gmp,
            "source": e.source,
            "note": e.note,
        }


def delete_gmp(entry_id: int) -> None:
    with session_scope() as db:
        e = db.get(GMPEntry, entry_id)
        if e:
            db.delete(e)


def get_gmp(company_id: int, include_history: bool = True) -> dict:
    with session_scope() as db:
        entries = (
            db.query(GMPEntry).filter_by(company_id=company_id).order_by(GMPEntry.on_date, GMPEntry.id).all()
        )
        ipo = db.query(IPODetail).filter_by(company_id=company_id).first()
        upper = ipo.price_upper if ipo else None
        out: dict = {
            "company_id": company_id,
            "warning": GMP_WARNING,
            "price_upper": upper,
            "latest": None,
        }
        history = [
            {
                "id": e.id,
                "on_date": e.on_date.isoformat(),
                "gmp": e.gmp,
                "source": e.source,
                "note": e.note,
                "implied_pct": round(e.gmp / upper * 100, 2) if upper else None,
            }
            for e in entries
        ]
        if entries:
            last = history[-1]
            out["latest"] = {
                **last,
                "implied_listing_price": round(upper + last["gmp"], 2) if upper else None,
            }
        else:
            out["message"] = "No GMP entries stored for this company."
        if include_history:
            out["history"] = history
        return out


def set_listing(company_id: int, listing_price: float, day1_close: float | None = None) -> dict:
    with session_scope() as db:
        if db.get(Company, company_id) is None:
            raise ValueError("Unknown company")
        lo = db.query(ListingOutcome).filter_by(company_id=company_id).first()
        if lo is None:
            lo = ListingOutcome(company_id=company_id, listing_price=listing_price)
            db.add(lo)
        lo.listing_price, lo.day1_close = listing_price, day1_close
        return {"company_id": company_id, "listing_price": listing_price, "day1_close": day1_close}


def get_listing(company_id: int) -> dict | None:
    with session_scope() as db:
        lo = db.query(ListingOutcome).filter_by(company_id=company_id).first()
        return (
            None
            if lo is None
            else {
                "company_id": company_id,
                "listing_price": lo.listing_price,
                "day1_close": lo.day1_close,
            }
        )


# ------------------------------------------------------------------ CSV import
def import_listing_csv(text: str) -> dict:
    """Import rows from the template. Returns {imported, errors:[...]}."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    imported, errors = 0, []
    for n, row in enumerate(reader, start=2):
        try:
            name = (row.get("company") or "").strip()
            if not name:
                raise ValueError("company is empty")
            upper, listing = float(row["upper_price"]), float(row["listing_price"])
            gmp = float(row["gmp"])
            ldate = date.fromisoformat((row.get("listing_date") or "").strip())
            close = float(row["day1_close"]) if (row.get("day1_close") or "").strip() else None
            is_demo = (row.get("is_demo") or "").strip().lower() in ("true", "1", "yes")
            with session_scope() as db:
                c = db.query(Company).filter_by(name=name).first()
                if c is None:
                    c = Company(name=name, is_demo=is_demo)
                    db.add(c)
                    db.flush()
                cid = c.id
            upsert_ipo(cid, {"price_upper": upper, "listing_date": ldate.isoformat(), "status": "listed"})
            add_gmp(
                cid,
                ldate,
                gmp,
                (row.get("gmp_source") or "csv import").strip(),
                (row.get("note") or "").strip(),
            )
            set_listing(cid, listing, close)
            imported += 1
        except (KeyError, ValueError, TypeError) as e:
            errors.append(f"row {n}: {e}")
    return {"imported": imported, "errors": errors}


# --------------------------------------------------------------------- backtest
def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def compute_backtest(rows: list[dict]) -> dict:
    """Pure function (easy to test). rows: [{name, upper, gmp, listing_price}]."""
    points = []
    for r in rows:
        if not r["upper"]:
            continue
        pred = r["gmp"] / r["upper"] * 100
        actual = (r["listing_price"] - r["upper"]) / r["upper"] * 100
        points.append(
            {
                "name": r["name"],
                "predicted_pct": round(pred, 2),
                "actual_pct": round(actual, 2),
                "error_pp": round(abs(pred - actual), 2),
                "direction_ok": _sign(pred) == _sign(actual),
            }
        )
    n = len(points)
    res: dict = {
        "n": n,
        "min_required": MIN_BACKTEST_IPOS,
        "points": points,
        "warning": GMP_WARNING,
    }
    if n < MIN_BACKTEST_IPOS:
        res.update(
            status="need_more_data",
            direction_accuracy=None,
            mae_pp=None,
            message=f"Need at least {MIN_BACKTEST_IPOS} IPOs with GMP and listing price; you have {n}.",
        )
    else:
        res.update(
            status="ok",
            direction_accuracy=round(sum(p["direction_ok"] for p in points) / n, 4),
            mae_pp=round(sum(p["error_pp"] for p in points) / n, 2),
        )
    return res


def backtest_summary() -> dict:
    rows = []
    with session_scope() as db:
        for lo in db.query(ListingOutcome).all():
            ipo = db.query(IPODetail).filter_by(company_id=lo.company_id).first()
            if not ipo or not ipo.price_upper:
                continue
            q = db.query(GMPEntry).filter_by(company_id=lo.company_id)
            if ipo.listing_date:
                q = q.filter(GMPEntry.on_date <= ipo.listing_date)
            last = q.order_by(GMPEntry.on_date.desc(), GMPEntry.id.desc()).first()
            if last is None:
                continue
            rows.append(
                {
                    "name": db.get(Company, lo.company_id).name,
                    "upper": ipo.price_upper,
                    "gmp": last.gmp,
                    "listing_price": lo.listing_price,
                }
            )
    return compute_backtest(rows)


def backtest_from_csv(path: str) -> dict:
    """Used by the eval suite: compute the backtest straight from a CSV file (no database)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    rows = [
        {
            "name": r["company"],
            "upper": float(r["upper_price"]),
            "gmp": float(r["gmp"]),
            "listing_price": float(r["listing_price"]),
        }
        for r in csv.DictReader(io.StringIO("\n".join(lines)))
    ]
    return compute_backtest(rows)
