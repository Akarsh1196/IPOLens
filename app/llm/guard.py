"""Cost guard: stops runaway spending BEFORE a call is made.

Two limits (both from .env):
  MAX_LLM_CALLS_PER_DAY  - counted in the database, survives restarts
  MAX_COST_PER_RUN       - counted in memory for this process / eval run
"""

import threading
from datetime import date

from app.config import get_settings
from app.db.models import LLMUsage
from app.db.session import session_scope
from app.llm.base import LLMLimitError

_lock = threading.Lock()
_run_cost = 0.0
_run_budget: float | None = None  # overrides MAX_COST_PER_RUN (used by evals --max-cost)


def reset_run(budget: float | None = None) -> None:
    global _run_cost, _run_budget
    with _lock:
        _run_cost, _run_budget = 0.0, budget


def run_cost() -> float:
    return _run_cost


def check_before_call() -> None:
    s = get_settings()
    budget = _run_budget if _run_budget is not None else s.max_cost_per_run
    with _lock:
        if _run_cost >= budget:
            raise LLMLimitError(f"Cost limit reached (${_run_cost:.4f} of ${budget:.2f} for this run).")
    with session_scope() as db:
        row = db.get(LLMUsage, date.today())
        if row and row.calls >= s.max_llm_calls_per_day:
            raise LLMLimitError(
                f"Daily LLM call limit reached ({s.max_llm_calls_per_day}). Raise MAX_LLM_CALLS_PER_DAY in .env."
            )


def record_call(cost_usd: float) -> None:
    global _run_cost
    with _lock:
        _run_cost += cost_usd
    with session_scope() as db:
        row = db.get(LLMUsage, date.today())
        if row is None:
            row = LLMUsage(day=date.today(), calls=0, cost_usd=0.0)
            db.add(row)
        row.calls += 1
        row.cost_usd += cost_usd


def calls_today() -> int:
    with session_scope() as db:
        row = db.get(LLMUsage, date.today())
        return row.calls if row else 0
