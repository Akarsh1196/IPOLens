"""Eval runner.   python -m evals.run --suite all [--with-llm] [--max-cost 1.00]

Deterministic suites (no LLM, no cost): retrieval, numbers, safety, gmp_backtest.
LLM suites (cost money, need --with-llm): accuracy, faithfulness, tool_choice.
With --app-data the cases come from evals/datasets/real/ (suites without a file there are skipped).
Exit code is 1 if any score is below its threshold, so CI can fail the build.
"""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import yaml

from app.config import get_settings, reset_settings_cache
from app.db.models import EvalRun
from app.db.session import init_db, session_scope
from app.llm import LLMError, LLMLimitError, force_provider, get_provider, guard
from evals import suites

REPORTS = suites.REPORTS
THRESHOLDS = Path(__file__).parent / "thresholds.yaml"

# Rough token sizes per case, used only for the cost ESTIMATE before running.
EST = {
    "accuracy": [(3000, 250), (700, 80)],
    "faithfulness": [(3000, 250), (2800, 80)],
    "tool_choice": [(1800, 80)],
}


def estimate_cost(selected: list[str]) -> tuple[float, int]:
    s = get_settings()
    total, calls = 0.0, 0
    for name in selected:
        if name in EST:
            n = suites.case_count(name)
            for tin, tout in EST[name]:
                total += n * (tin * s.llm_price_in_per_mtok + tout * s.llm_price_out_per_mtok) / 1e6
                calls += n
    return total, calls


def check_thresholds(results: dict) -> list[dict]:
    th = yaml.safe_load(THRESHOLDS.read_text())
    checks = []
    for suite, res in results.items():
        if res.get("skipped"):
            continue
        for key, limit in (th.get(suite) or {}).items():
            is_max = key.endswith("_max")
            metric = key[:-4] if is_max else key
            val = res["metrics"].get(metric)
            if val is None:
                checks.append(
                    {
                        "suite": suite,
                        "metric": metric,
                        "value": None,
                        "threshold": limit,
                        "ok": True,
                        "note": "n/a (no data)",
                    }
                )
                continue
            ok = val <= limit if is_max else val >= limit
            checks.append(
                {
                    "suite": suite,
                    "metric": metric,
                    "value": val,
                    "threshold": limit,
                    "kind": "max" if is_max else "min",
                    "ok": bool(ok),
                }
            )
    return checks


def to_markdown(report: dict) -> str:
    L = [
        "# IPOLens eval report",
        "",
        f"- Run at: {report['created_at']}",
        f"- LLM mode: **{report['llm_mode']}**  |  est. LLM cost: ${report['cost_usd']:.4f}",
        f"- Result: **{'PASS' if report['passed'] else 'FAIL'}**",
        "",
        "| Suite | Metric | Score | Threshold | OK |",
        "|---|---|---|---|---|",
    ]
    for c in report["checks"]:
        sym = "<=" if c.get("kind") == "max" else ">="
        v = "n/a" if c["value"] is None else c["value"]
        L.append(
            f"| {c['suite']} | {c['metric']} | {v} | {sym} {c['threshold']} | {'yes' if c['ok'] else '**NO**'} |"
        )
    for suite, res in report["results"].items():
        L += ["", f"## {suite}" + (" (skipped)" if res.get("skipped") else ""), ""]
        if res.get("skipped"):
            L.append(res["note"])
            continue
        L.append(f"Cases: {res['n']}. Metrics: `{json.dumps(res['metrics'])}`")
        if res.get("note"):
            L.append(f"\n{res['note']}")
        if res.get("confusion"):
            L += ["", "Tool confusion (expected -> chosen):", ""]
            for exp, got in res["confusion"].items():
                L.append(f"- {exp}: " + ", ".join(f"{g} x{n}" for g, n in got.items()))
        if res["failures"]:
            L += ["", "Failures:", ""] + [f"- {f['case']}: {f['reason']}" for f in res["failures"]]
    return "\n".join(L) + "\n"


def update_readme_table(report: dict) -> None:
    readme = Path(__file__).parent.parent / "README.md"
    if not readme.exists():
        return
    text = readme.read_text()
    a, b = "<!-- EVAL_TABLE_START -->", "<!-- EVAL_TABLE_END -->"
    if a not in text or b not in text:
        return
    rows = ["| Suite | Metric | Score | Threshold |", "|---|---|---|---|"]
    for c in report["checks"]:
        if c["value"] is not None:
            rows.append(
                f"| {c['suite']} | {c['metric']} | {c['value']} | {'<=' if c.get('kind') == 'max' else '>='} {c['threshold']} |"
            )
    note = f"_Last run {report['created_at']} on the FAKE demo filing, LLM mode: {report['llm_mode']}._"
    readme.write_text(
        text.split(a)[0] + a + "\n" + "\n".join(rows) + "\n\n" + note + "\n" + b + text.split(b)[1]
    )


@contextmanager
def data_dir(path: Path):
    """Point the whole app (database, vectors, uploads) at another folder for a while."""
    old = os.environ.get("DATA_DIR")
    os.environ["DATA_DIR"] = str(path)
    reset_settings_cache()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = old
        reset_settings_cache()


def run(
    selected: list[str],
    with_llm: bool,
    max_cost: float,
    k: int,
    yes: bool,
    save: bool,
    app_data: bool = False,
) -> dict:
    """By default the suites run on the FAKE demo inside `<data dir>/eval_workspace`,
    so your real filings are never touched; only the summary row is saved in the
    app's database (for the Evals page). With app_data=True they run on your real
    data (for real-filing cases you added) and the demo is NOT loaded."""
    app_dir = get_settings().data_dir
    if app_data:
        suites.use_datasets(suites.REAL_DATASETS)
        try:
            report = _run(selected, with_llm, max_cost, k, yes, load_demo_data=False)
        finally:
            suites.use_datasets(suites.DATASETS)
        report["config"]["data"] = "your real filings (evals/datasets/real/)"
    else:
        with data_dir(app_dir / "eval_workspace"):
            report = _run(selected, with_llm, max_cost, k, yes, load_demo_data=True)
    if save:
        _save(report)
    return report


def _run(
    selected: list[str], with_llm: bool, max_cost: float, k: int, yes: bool, load_demo_data: bool
) -> dict:
    from sample_data.load_demo import load_demo

    init_db()
    if load_demo_data:
        load_demo(verbose=False)
    force_provider(None if with_llm else "mock")
    provider = get_provider()
    llm_names = [s for s in selected if s in suites.LLM_SUITES]
    guard.reset_run(max_cost)
    if with_llm and llm_names:
        est, calls = estimate_cost(llm_names)
        print(f"LLM suites: {', '.join(llm_names)} | provider={provider.name} model={provider.model}")
        print(
            f"Estimated: ~{calls} calls, ~${est:.4f} (cap ${max_cost:.2f}). Prices come from .env; verify them."
        )
        if provider.name == "mock":
            print("Note: provider is MOCK, so this costs nothing and tests the heuristics, not a real model.")
        if provider.name != "mock" and not yes:
            if not sys.stdin.isatty() or input("Continue? [y/N] ").strip().lower() != "y":
                print("Aborted. (Use --yes to skip this question.)")
                sys.exit(2)

    results = {}
    for name in selected:
        if name in suites.LLM_SUITES and not with_llm:
            results[name] = {
                "n": 0,
                "metrics": {},
                "failures": [],
                "skipped": True,
                "note": "Skipped: needs --with-llm (costs money with a real provider).",
            }
            continue
        try:
            if name == "retrieval":
                results[name] = suites.retrieval(k)
            elif name == "safety":
                results[name] = suites.safety_suite(with_llm)
            else:
                results[name] = suites.SUITE_FUNCS[name]()
        except suites.NoCases as e:
            results[name] = {
                "n": 0,
                "metrics": {},
                "failures": [],
                "skipped": True,
                "no_cases": True,
                "note": f"Skipped: {e}.",
            }
        except (LLMLimitError, LLMError) as e:
            results[name] = {
                "n": 0,
                "metrics": {},
                "failures": [{"case": "(suite aborted)", "reason": str(e)}],
                "skipped": True,
                "note": f"Stopped: {e}",
            }
        print(f"  {name:13s} {json.dumps(results[name]['metrics'])}")

    checks = check_thresholds(results)
    passed = all(c["ok"] for c in checks) and not any(
        r.get("skipped") and not r.get("no_cases") and name in suites.LLM_SUITES and with_llm
        for name, r in results.items()
    )
    report = {
        "created_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "llm_mode": ("LIVE" if provider.name != "mock" else "MOCK") if with_llm else "none (deterministic)",
        "config": {
            "k": k,
            "chunk_tokens": get_settings().chunk_tokens,
            "top_k": get_settings().top_k,
            "embedding": get_settings().embedding_backend,
            "suites": selected,
        },
        "cost_usd": round(guard.run_cost(), 6),
        "passed": passed,
        "checks": checks,
        "results": results,
    }
    return report


def _save(report: dict) -> None:
    """Write the report files and one summary row in the app's database (Evals page)."""
    init_db()
    REPORTS.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    (REPORTS / f"eval_{stamp}.json").write_text(json.dumps(report, indent=2))
    (REPORTS / f"eval_{stamp}.md").write_text(to_markdown(report))
    summary = {n: r["metrics"] for n, r in report["results"].items() if not r.get("skipped")}
    with session_scope() as db:
        db.add(
            EvalRun(
                config=report["config"],
                summary=summary,
                passed=report["passed"],
                report=report,
                cost_usd=report["cost_usd"],
            )
        )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evals.run")
    ap.add_argument("--suite", default="all", help="all or comma list of: " + ", ".join(suites.SUITE_FUNCS))
    ap.add_argument("--with-llm", action="store_true", help="also run LLM suites (may cost money)")
    ap.add_argument("--max-cost", type=float, default=1.00, help="hard stop in USD")
    ap.add_argument("--k", type=int, default=3, help="k for retrieval hit@k")
    ap.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument(
        "--app-data",
        action="store_true",
        help="run on your real uploaded filings instead of the FAKE demo workspace (no demo is loaded)",
    )
    ap.add_argument("--json-out", help="also write the report JSON to this path")
    ap.add_argument("--update-readme", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true", help="print the full Markdown report")
    a = ap.parse_args(argv)
    selected = list(suites.SUITE_FUNCS) if a.suite == "all" else [s.strip() for s in a.suite.split(",")]
    unknown = [s for s in selected if s not in suites.SUITE_FUNCS]
    if unknown:
        ap.error(f"unknown suite(s): {unknown}")
    report = run(selected, a.with_llm, a.max_cost, a.k, a.yes, not a.no_save, a.app_data)
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(report, indent=2))
    if a.update_readme:
        update_readme_table(report)
    print(
        to_markdown(report)
        if a.verbose
        else f"\n{'PASS' if report['passed'] else 'FAIL'}"
        + ("" if a.no_save else f"  (report saved in evals/reports/; est. cost ${report['cost_usd']:.4f})")
    )
    for c in report["checks"]:
        if not c["ok"]:
            print(f"  below threshold: {c['suite']}.{c['metric']} = {c['value']} (limit {c['threshold']})")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
