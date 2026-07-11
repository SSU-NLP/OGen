"""Context-budget sweep driver (compliance regime).

Runs run_eval once per simulated context budget and records which result file belongs to
which budget, so the scaling curve can be assembled afterward. Each budget is a separate
run_eval invocation, and run_eval streams rows to disk as they are produced, so a mid-sweep
gateway failure only loses the budget in flight (every completed budget is already on disk).

    uv run --project apps/server python -m eval.budget_sweep \
        --ds flowbite-real --tasks-file eval/datasets/tasks_hard.jsonl --repeats 3

The engine (C-planner) is budget-immune (it retrieves a small subgraph); only the baseline
(C2_catalog) sees a truncated catalog. Both are re-run at every budget so paired (task,seed)
stats are exact per budget.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUDGETS = [3000, 2000, 1500, 1000, 750, 500]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", default="flowbite-real")
    ap.add_argument("--tasks-file", default="eval/datasets/tasks_hard.jsonl")
    ap.add_argument("--conditions", default="C-planner,C2_catalog")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--budgets", default=",".join(str(b) for b in DEFAULT_BUDGETS),
                    help="comma-separated token budgets to sweep")
    args = ap.parse_args()

    budgets = [int(b) for b in args.budgets.split(",") if b.strip()]
    stamp = int(time.time())
    manifest_path = ROOT / "eval" / "results" / f"budget_sweep_{stamp}.json"
    manifest = {"stamp": stamp, "ds": args.ds, "tasks_file": args.tasks_file,
                "conditions": args.conditions, "repeats": args.repeats,
                "temperature": args.temperature, "runs": []}

    for b in budgets:
        print(f"\n{'#' * 70}\n# BUDGET {b}\n{'#' * 70}", flush=True)
        cmd = [sys.executable, "-m", "eval.run_eval",
               "--ds", args.ds, "--conditions", args.conditions,
               "--tasks-file", args.tasks_file, "--repeats", str(args.repeats),
               "--temperature", str(args.temperature), "--ctx-budget", str(b)]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        sys.stdout.write(proc.stdout)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr[-2000:])
        # run_eval prints "Results written to <path>" on success.
        result_path = None
        for line in proc.stdout.splitlines():
            if "Results written to" in line:
                result_path = line.split("Results written to", 1)[1].strip()
        manifest["runs"].append({"budget": b, "result_path": result_path,
                                 "returncode": proc.returncode})
        manifest_path.write_text(json.dumps(manifest, indent=2))  # checkpoint after each
        print(f"[sweep] budget={b} -> {result_path} (rc={proc.returncode})", flush=True)

    print(f"\n[sweep] manifest: {manifest_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
