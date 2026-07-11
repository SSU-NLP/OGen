"""Model-ladder eval — "the smaller the model, the more the guarantee matters".

For each ≤1B on-device model, run the SAME task set through two conditions in ONE
run_eval invocation (so they share (task,seed) and pair cleanly), all on that single
model (no 2-model split — qwen36 is NOT used):

  OGen     = C-planner          (ontology scaffold + closed-world)
  baseline = C2_rag_constrained (same model + retrieval + grammar; md+LLM)

Constrained decoding is ON for BOTH (renderability is a serving feature, held equal),
so OGen's contribution is isolated to structure/completeness. We then report, per model,
mean executable / membership / fulfillment for each condition and the paired gap
(OGen − baseline) with a bootstrap CI + sign test. Saves a results json the plotter and
report read offline.

    OGEN_CONSTRAINED_FILL=1 uv run --project apps/server python -m eval.ladder_eval

Reuse prior runs with --results-dir (skips the expensive sweep, re-aggregates).
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys
from pathlib import Path

from .scoring.stats import paired_bootstrap_ci, sign_test_p

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# (served oMLX id, params in millions, family, instruction-tuned?)  — ascending size.
LADDER = [
    ("SmolLM2-135M-Instruct",       135, "SmolLM", True),
    ("gemma-3-270m-bf16",           270, "Gemma",  False),  # base (non-IT) extreme
    ("functiongemma-270m-it-bf16",  270, "Gemma",  True),
    ("Qwen3-0.6B-4bit",             600, "Qwen",   True),   # the deployed fill model
    ("Llama-3.2-1B-Instruct-bf16", 1240, "Meta",   True),
    ("Qwen2.5-1.5B-Instruct-4bit", 1540, "Qwen",   True),   # >1B upper anchor (gap-closes)
]

OGEN, BASE = "C-planner", "C2_rag_constrained"
METRICS = ["executable", "membership_rate", "fulfillment"]


def _run(model: str, tasks_file: str, ds: str, repeats: int, limit: int | None = None) -> Path:
    """One single-model run_eval invocation (both conditions); returns its jsonl path."""
    env = dict(os.environ)
    env["OGEN_CONSTRAINED_FILL"] = "1"
    # single-model: the engine must NOT route reasoning to a big model.
    for k in ("OGEN_REASONING_MODEL", "OGEN_REASONING_BASE_URL",
              "OGEN_REASONING_API_KEY", "OGEN_REASONING_DISABLE_THINKING"):
        env.pop(k, None)
    cmd = [
        sys.executable, "-m", "eval.run_eval",
        "--ds", ds, "--tasks-file", tasks_file, "--model", model,
        "--conditions", f"{OGEN},{BASE}", "--repeats", str(repeats),
        "--temperature", "0", "--concurrency", "4",
    ]
    if limit:
        cmd += ["--limit", str(limit)]
    print(f"\n{'='*90}\n[{model}]\n  $ {' '.join(cmd)}\n{'='*90}")
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    sys.stdout.write(proc.stdout[-1500:])
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"[{model}] run_eval failed (exit {proc.returncode})")
    m = re.search(r"Results written to (\S+)", proc.stdout)
    if not m:
        raise SystemExit(f"[{model}] could not find output path in run_eval stdout")
    return Path(m.group(1))


def _load(path: Path) -> dict:
    """{condition: {(task,seed): row}} for the two conditions of interest."""
    out: dict = {OGEN: {}, BASE: {}}
    for line in open(path):
        if not line.strip():
            continue
        r = json.loads(line)
        c = r.get("condition")
        if c in out:
            out[c][(r["task"], r["seed"])] = r
    return out


def _summarize(rows: dict) -> dict:
    """Per-condition means + paired (OGen−baseline) gap CI/sign-p for one model."""
    keys = sorted(set(rows[OGEN]) & set(rows[BASE]))
    res = {"n": len(keys), "conditions": {}, "gap": {}}
    for cond in (OGEN, BASE):
        res["conditions"][cond] = {
            m: round(sum(float(rows[cond][k][m]) for k in keys) / len(keys), 4) if keys else 0.0
            for m in METRICS
        }
    for m in METRICS:
        diffs = [float(rows[OGEN][k][m]) - float(rows[BASE][k][m]) for k in keys]
        delta, lo, hi = paired_bootstrap_ci(diffs)
        res["gap"][m] = {"delta": round(delta, 4), "ci": [round(lo, 4), round(hi, 4)],
                         "sign_p": round(sign_test_p(diffs), 5)}
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks-file", default="eval/datasets/tasks_scenarios.jsonl")
    ap.add_argument("--ds", default="flowbite-real")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--models", default=None, help="comma list of served ids (default: full ladder)")
    ap.add_argument("--results-dir", default=None,
                    help="dir with prior <model>.jsonl to reuse (skip the sweep)")
    ap.add_argument("--out", default="docs/reports/artifacts/ladder/ladder_results.json")
    ap.add_argument("--limit", type=int, default=None, help="cap tasks (smoke)")
    args = ap.parse_args()

    chosen = args.models.split(",") if args.models else [m[0] for m in LADDER]
    meta = {m[0]: {"params_m": m[1], "family": m[2], "instruct": m[3]} for m in LADDER}

    results = {"task_file": args.tasks_file, "repeats": args.repeats,
               "ogen": OGEN, "baseline": BASE, "metrics": METRICS, "models": []}
    for model in chosen:
        if args.results_dir:
            path = Path(args.results_dir) / f"{model}.jsonl"
        else:
            path = _run(model, args.tasks_file, args.ds, args.repeats, args.limit)
        summ = _summarize(_load(path))
        results["models"].append({"model": model, **meta.get(model, {}),
                                  "jsonl": str(path), **summ})

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")

    # console table: per model, OGen vs baseline per metric + gap
    print(f"\n{'#'*96}\nMODEL LADDER  (task_file={args.tasks_file}, repeats={args.repeats})\n{'#'*96}")
    hdr = f"{'model':30}{'params':>7}{'n':>4}  " + "".join(
        f"{m[:9]:>11}{'(base)':>9}{'Δgap':>9}" for m in METRICS)
    print(hdr); print("-" * len(hdr))
    for row in sorted(results["models"], key=lambda r: r.get("params_m", 0)):
        line = f"{row['model']:30}{row.get('params_m',0):>7}{row['n']:>4}  "
        for m in METRICS:
            o = row["conditions"][OGEN][m]; b = row["conditions"][BASE][m]
            g = row["gap"][m]["delta"]; sig = "*" if row["gap"][m]["ci"][0] > 0 else " "
            line += f"{o:>11.3f}{b:>9.3f}{f'{g:+.3f}{sig}':>9}"
        print(line)
    print(f"\nresults -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
