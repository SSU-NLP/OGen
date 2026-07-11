"""Quantify the 2-model split (reasoning model + on-device fill).

Runs the SAME engine condition (C-planner = OGen scaffold) through run_eval TWICE,
as two SEPARATE invocations (the shared per-(task,seed) `_engine_plan` cache entangles
analyze, so OFF/ON cannot be two conditions in one run):

  OFF  — no reasoning model: every stage (analyze/anchor/prune + fill) on the on-device
         0.6B fill model. The pure on-device baseline.
  ON   — OGEN_REASONING_MODEL set: analyze/anchor/prune routed to the big reasoning model
         (qwen36 @ :8020), fill stays on the 0.6B on-device model.

Then it pairs rows by (task, seed) and reports Δ(ON − OFF) on executable / fulfillment /
membership / render% / node-count with a paired bootstrap 95% CI + sign test — the same
stats the rest of the eval uses.

    OGEN_CONSTRAINED_FILL=1 uv run --project apps/server python -m eval.two_model_split_eval

Optional: --tasks-file (default eval/datasets/tasks_uncurated.jsonl), --repeats, --ds.
The big-model endpoint defaults to the handoff values; override with OGEN_REASONING_*.
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys
from pathlib import Path

from .scoring.stats import paired_bootstrap_ci, sign_test_p

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

REASONING_ENV = {
    "OGEN_REASONING_MODEL": os.getenv("OGEN_REASONING_MODEL", "qwen36"),
    "OGEN_REASONING_BASE_URL": os.getenv("OGEN_REASONING_BASE_URL", "http://118.36.246.189:8020/v1"),
    "OGEN_REASONING_API_KEY": os.getenv("OGEN_REASONING_API_KEY", "sk-whtjdgus04!"),
    "OGEN_REASONING_DISABLE_THINKING": "1",  # Qwen3: thinking burns the budget -> empty content
}

# metric key in the result row -> (display, sign so that "higher Δ = ON better")
METRICS = [
    ("executable", "executable", 1.0),
    ("fulfillment", "fulfillment", 1.0),
    ("membership_rate", "membership", 1.0),
    ("render_rate", "render%", 1.0),
    ("n_nodes", "nodes", 1.0),
]


def _run(label: str, tasks_file: str, ds: str, repeats: int, reasoning: bool) -> Path:
    """One run_eval invocation; returns the path of the jsonl it wrote."""
    env = dict(os.environ)
    env["OGEN_CONSTRAINED_FILL"] = "1"
    # OFF must NOT see a reasoning model even if the caller's shell exported one.
    for k in REASONING_ENV:
        env.pop(k, None)
    if reasoning:
        env.update(REASONING_ENV)
    cmd = [
        sys.executable, "-m", "eval.run_eval",
        "--ds", ds, "--tasks-file", tasks_file,
        "--conditions", "C-planner", "--repeats", str(repeats),
        "--temperature", "0", "--concurrency", "4",
    ]
    print(f"\n{'='*90}\n[{label}] {'2-MODEL (big reasons / 0.6B fills)' if reasoning else 'BASELINE (0.6B everything)'}\n{'='*90}")
    print("  $", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    sys.stdout.write(proc.stdout[-2000:])
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"[{label}] run_eval failed (exit {proc.returncode})")
    m = re.search(r"Results written to (\S+)", proc.stdout)
    if not m:
        raise SystemExit(f"[{label}] could not find output path in run_eval stdout")
    return Path(m.group(1))


def _load(path: Path) -> dict:
    """{(task, seed): row} for condition C-planner."""
    out = {}
    for line in open(path):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("condition") != "C-planner":
            continue
        out[(r["task"], r["seed"])] = r
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks-file", default="eval/datasets/tasks_uncurated.jsonl")
    ap.add_argument("--ds", default="flowbite-real")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--off-results", default=None, help="reuse an existing OFF jsonl (skip the OFF run)")
    ap.add_argument("--on-results", default=None, help="reuse an existing ON jsonl (skip the ON run)")
    args = ap.parse_args()

    off_path = Path(args.off_results) if args.off_results else _run(
        "OFF", args.tasks_file, args.ds, args.repeats, reasoning=False)
    on_path = Path(args.on_results) if args.on_results else _run(
        "ON", args.tasks_file, args.ds, args.repeats, reasoning=True)

    off, on = _load(off_path), _load(on_path)
    keys = sorted(set(off) & set(on))
    print(f"\n{'#'*90}\n2-MODEL SPLIT  (paired by (task,seed), n={len(keys)})")
    print(f"OFF: {off_path}\nON : {on_path}\n{'#'*90}")

    def agg(rows, k):
        vals = [float(r[k]) for r in rows.values()]
        return sum(vals) / len(vals) if vals else 0.0

    print(f"\n{'metric':14}{'OFF':>10}{'ON':>10}{'Δ(ON-OFF)':>12}{'95% CI':>20}{'sign p':>9}  verdict")
    print("-" * 90)
    for key, disp, sign in METRICS:
        diffs = [sign * (float(on[k][key]) - float(off[k][key])) for k in keys]
        delta, lo, hi = paired_bootstrap_ci(diffs)
        p = sign_test_p(diffs)
        win = "ON" if (lo > 0) else ("OFF" if hi < 0 else "tie")
        print(f"{disp:14}{agg(off, key):>10.3f}{agg(on, key):>10.3f}"
              f"{delta:>+12.3f}{f'[{lo:+.3f},{hi:+.3f}]':>20}{p:>9.3f}  {win}")

    # per-task fulfillment (the headline metric for the completeness story)
    print(f"\n{'per-task':22}{'OFF exec/ful':>16}{'ON exec/ful':>16}   anchor flip?")
    print("-" * 90)
    tasks = sorted({t for (t, _) in keys})
    for t in tasks:
        ks = [k for k in keys if k[0] == t]
        oe = sum(float(off[k]["executable"]) for k in ks) / len(ks)
        of = sum(float(off[k]["fulfillment"]) for k in ks) / len(ks)
        ne = sum(float(on[k]["executable"]) for k in ks) / len(ks)
        nf = sum(float(on[k]["fulfillment"]) for k in ks) / len(ks)
        flag = "  <== ON gains" if nf - of > 0.15 else ""
        print(f"{t:22}{f'{oe:.2f}/{of:.2f}':>16}{f'{ne:.2f}/{nf:.2f}':>16}{flag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
