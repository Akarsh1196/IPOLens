"""Before/after experiments.

  python -m evals.compare --a "chunk_tokens=80" --b "chunk_tokens=300"
  python -m evals.compare --a "embedding_backend=hash" --b "embedding_backend=sentence-transformers"

Each config is "key=value,key=value" and becomes environment variables (CHUNK_TOKENS=80, ...).
Each side runs in its OWN fresh data folder (re-ingesting the demo filing), so nothing is shared.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_config(config: str, suites: str) -> dict:
    env = dict(os.environ)
    for pair in filter(None, config.split(",")):
        k, _, v = pair.partition("=")
        env[k.strip().upper()] = v.strip()
    with tempfile.TemporaryDirectory() as tmp:
        env["DATA_DIR"] = tmp
        out = Path(tmp) / "report.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "evals.run",
                "--suite",
                suites,
                "--no-save",
                "--json-out",
                str(out),
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        return json.loads(out.read_text())


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m evals.compare")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--suite", default="retrieval,numbers")
    a = ap.parse_args()
    ra, rb = run_config(a.a, a.suite), run_config(a.b, a.suite)
    print(f"| Suite | Metric | A: {a.a} | B: {a.b} | Delta (B-A) |\n|---|---|---|---|---|")
    for suite in ra["results"]:
        for m, va in ra["results"][suite]["metrics"].items():
            vb = rb["results"][suite]["metrics"].get(m)
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and m != "k":
                print(f"| {suite} | {m} | {va} | {vb} | {vb - va:+.4f} |")


if __name__ == "__main__":
    main()
