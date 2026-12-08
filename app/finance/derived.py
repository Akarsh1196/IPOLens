"""Derived metrics. Computed in PYTHON, never by the LLM (LLMs are bad at arithmetic).

Each result carries its formula and inputs so the UI can show them on hover.
"""

from app.db.models import Financial, IPODetail
from app.db.session import session_scope


def _latest_fy(rows: list[Financial], metric: str) -> str | None:
    years = sorted({r.fiscal_year for r in rows if r.metric == metric and r.fiscal_year})
    return years[-1] if years else None


def _get(rows: list[Financial], metric: str, fy: str):
    return next((r for r in rows if r.metric == metric and r.fiscal_year == fy), None)


def _result(name, value, formula, inputs, fy, unit=""):
    return {
        "name": name,
        "value": None if value is None else round(value, 2),
        "unit": unit,
        "formula": formula,
        "inputs": inputs,
        "fiscal_year": fy,
    }


def compute_derived(company_id: int) -> list[dict]:
    with session_scope() as db:
        rows = db.query(Financial).filter_by(company_id=company_id).all()
        ipo = db.query(IPODetail).filter_by(company_id=company_id).first()
        upper = ipo.price_upper if ipo else None
        if upper is None:
            ub = next((r for r in rows if r.metric == "price_band_upper"), None)
            upper = ub.value if ub else None
    out = []
    fy = _latest_fy(rows, "revenue") or _latest_fy(rows, "pat") or _latest_fy(rows, "eps")
    if not fy:
        return out

    def same_unit(a, b):
        return a is not None and b is not None and a.unit == b.unit

    eps = _get(rows, "eps", fy)
    if upper and eps and eps.value > 0:
        out.append(
            _result(
                "P/E at upper price band",
                upper / eps.value,
                "upper price band / EPS",
                {"upper_price_band": upper, "eps": eps.value},
                fy,
                "x",
            )
        )
    nw, debt = _get(rows, "net_worth", fy), _get(rows, "total_borrowings", fy)
    if same_unit(nw, debt) and nw.value:
        out.append(
            _result(
                "Debt-to-equity",
                debt.value / nw.value,
                "total borrowings / net worth",
                {"total_borrowings": debt.value, "net_worth": nw.value},
                fy,
                "x",
            )
        )
    rev, pat, ebitda = _get(rows, "revenue", fy), _get(rows, "pat", fy), _get(rows, "ebitda", fy)
    if same_unit(pat, rev) and rev.value:
        out.append(
            _result(
                "PAT margin",
                pat.value / rev.value * 100,
                "PAT / revenue from operations x 100",
                {"pat": pat.value, "revenue": rev.value},
                fy,
                "%",
            )
        )
    if same_unit(ebitda, rev) and rev.value:
        out.append(
            _result(
                "EBITDA margin",
                ebitda.value / rev.value * 100,
                "EBITDA / revenue from operations x 100",
                {"ebitda": ebitda.value, "revenue": rev.value},
                fy,
                "%",
            )
        )
    # year-on-year growth for each money metric that has two consecutive years
    for metric, label in [("revenue", "Revenue"), ("ebitda", "EBITDA"), ("pat", "PAT")]:
        years = sorted({r.fiscal_year for r in rows if r.metric == metric and r.fiscal_year})
        if len(years) >= 2:
            cur, prev = _get(rows, metric, years[-1]), _get(rows, metric, years[-2])
            if same_unit(cur, prev) and prev.value:
                out.append(
                    _result(
                        f"{label} growth",
                        (cur.value - prev.value) / abs(prev.value) * 100,
                        f"({years[-1]} - {years[-2]}) / {years[-2]} x 100",
                        {years[-1]: cur.value, years[-2]: prev.value},
                        years[-1],
                        "%",
                    )
                )
    return out
