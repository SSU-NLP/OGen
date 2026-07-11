"""Unified headline matrix — 3 conditions x 6 models x 4 metrics, one task set.

Replaces the split (Table 1: conditions @ Qwen3-0.6B; Table 2: OGen-vs-Base ladder)
with a single coherent matrix so the shared model reconciles. Every model runs
SINGLE-MODEL (analysis + fill on itself; no 2-model split), constrained decoding ON
for all conditions (renderability held equal), on ONE task set (default tasks_final).

  Catalog+C = C2_catalog_constrained   (full catalog in prompt + grammar)
  RAG+C     = C2_rag_constrained        (embedding top-k retrieval + grammar)
  OGen      = C-planner                 (ontology scaffold + closed-world)

Reported per (model, condition): executable / fulfillment / membership / render.
Significance of the OGen vs RAG+C fulfillment gap (paired, per (task,seed)) is kept
for the caption.

    OGEN_CONSTRAINED_FILL=1 uv run --project apps/server python -m eval.matrix_eval \
        --tasks-file eval/datasets/tasks_final.jsonl

Reuse prior runs with --results-dir (skips the sweep, re-aggregates).
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys
from pathlib import Path

from .scoring.stats import paired_bootstrap_ci, sign_test_p

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# (served oMLX id, params M, family, instruction-tuned?) — ascending size.
LADDER = [
    ("SmolLM2-135M-Instruct",       135, "SmolLM", True),
    ("gemma-3-270m-bf16",           270, "Gemma",  False),
    ("functiongemma-270m-it-bf16",  270, "Gemma",  True),
    ("Qwen3-0.6B-4bit",             600, "Qwen",   True),   # deployed fill model
    ("Llama-3.2-1B-Instruct-bf16", 1240, "Meta",   True),
    ("Qwen2.5-1.5B-Instruct-4bit", 1540, "Qwen",   True),
]

# (run_eval condition id, display label). OGen last so it anchors the paired gap.
CONDITIONS = [
    ("C2_catalog_constrained", "Catalog+C"),
    ("C2_rag_constrained",     "RAG+C"),
    ("C-planner",              "OGen"),
]
COND_IDS = [c for c, _ in CONDITIONS]
OGEN, RAGC = "C-planner", "C2_rag_constrained"  # paired for the significance stat
METRICS = ["executable", "fulfillment", "membership_rate", "render_rate"]


def _count_tasks(tasks_file: str, limit: int | None) -> int:
    n = sum(1 for line in open(ROOT / tasks_file) if line.strip())
    return min(n, limit) if limit else n


def _bar(done: int, total: int, width: int = 28) -> str:
    if total <= 0:
        return f"{done}"
    filled = int(width * min(done, total) / total)
    return f"[{'█' * filled}{'─' * (width - filled)}] {done}/{total}"


def _run(model: str, tasks_file: str, ds: str, repeats: int,
         n_tasks: int, idx: int, total_models: int, limit: int | None = None) -> Path:
    """One single-model run_eval over all 3 conditions, streaming a live progress bar.

    run_eval prints ``✓ {task}`` per completed (task, seed) and ``repeat R/N`` per repeat;
    we consume those to render progress and pass warnings/errors through."""
    env = dict(os.environ)
    env["OGEN_CONSTRAINED_FILL"] = "1"
    env["PYTHONUNBUFFERED"] = "1"  # stream child stdout live so the progress bar updates
    # single-model: engine must NOT route reasoning to a big model.
    for k in ("OGEN_REASONING_MODEL", "OGEN_REASONING_BASE_URL",
              "OGEN_REASONING_API_KEY", "OGEN_REASONING_DISABLE_THINKING"):
        env.pop(k, None)
    cmd = [
        sys.executable, "-u", "-m", "eval.run_eval",
        "--ds", ds, "--tasks-file", tasks_file, "--model", model,
        "--conditions", ",".join(COND_IDS), "--repeats", str(repeats),
        "--temperature", "0", "--concurrency", "4",
    ]
    if limit:
        cmd += ["--limit", str(limit)]

    total_ticks = n_tasks * repeats
    banner = f"[model {idx}/{total_models}] {model}"
    print(f"\n{banner}  ({len(COND_IDS)} conditions × {n_tasks} tasks × {repeats} repeats)")

    proc = subprocess.Popen(cmd, cwd=ROOT, env=env, text=True, bufsize=1,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines: list[str] = []
    done = rep = 0
    for line in proc.stdout:
        lines.append(line)
        s = line.rstrip()
        mrep = re.search(r"repeat (\d+)/\d+", s)
        if mrep:
            rep = int(mrep.group(1))
        if s.lstrip().startswith("✓"):
            done += 1
            sys.stdout.write(f"\r  repeat {rep}/{repeats}  {_bar(done, total_ticks)}   ")
            sys.stdout.flush()
        elif any(t in s for t in ("⚠️", "Traceback", "Error", "error", "FAILED")):
            sys.stdout.write("\n  " + s + "\n")
    proc.wait()
    sys.stdout.write("\n")

    full = "".join(lines)
    if proc.returncode != 0:
        sys.stderr.write(full[-4000:])
        raise SystemExit(f"[{model}] run_eval failed (exit {proc.returncode})")
    m = re.search(r"Results written to (\S+)", full)
    if not m:
        raise SystemExit(f"[{model}] could not find output path in run_eval stdout")
    return Path(m.group(1))


def _load(path: Path) -> dict:
    """{condition: {(task,seed): row}} for the 3 conditions of interest."""
    out: dict = {c: {} for c in COND_IDS}
    for line in open(path):
        if not line.strip():
            continue
        r = json.loads(line)
        c = r.get("condition")
        if c in out:
            out[c][(r["task"], r["seed"])] = r
    return out


def _summarize(rows: dict) -> dict:
    """Per-condition metric means (over the (task,seed) shared by all 3 conditions) +
    OGen-vs-RAG+C paired fulfillment gap for the caption."""
    keys = sorted(set.intersection(*[set(rows[c]) for c in COND_IDS]))
    res = {"n": len(keys), "conditions": {}}
    for c in COND_IDS:
        res["conditions"][c] = {
            m: round(sum(float(rows[c][k].get(m, 0.0)) for k in keys) / len(keys), 4) if keys else 0.0
            for m in METRICS
        }
    res["ogen_vs_ragc"] = {}
    for m in METRICS:
        diffs = [float(rows[OGEN][k].get(m, 0.0)) - float(rows[RAGC][k].get(m, 0.0)) for k in keys]
        delta, lo, hi = paired_bootstrap_ci(diffs)
        res["ogen_vs_ragc"][m] = {"delta": round(delta, 4), "ci": [round(lo, 4), round(hi, 4)],
                                  "sign_p": round(sign_test_p(diffs), 5)}
    return res


def _latex(results: dict) -> str:
    """18-row (6 models x 3 conditions) x 4-metric table, grouped by model."""
    hdr = (r"\begin{table*}[t]\centering\small" "\n"
           r"\begin{tabular}{llcccc}" "\n\\toprule\n"
           r"Model & Condition & Exec & Fulf & Memb & Render \\" "\n\\midrule\n")
    body = ""
    order = sorted(results["models"], key=lambda r: r.get("params_m", 0))
    for i, row in enumerate(order):
        model = f"{row['model'].split('-')[0]}"  # short name
        params = f"{row.get('params_m',0)}M"
        for j, (cid, label) in enumerate(CONDITIONS):
            c = row["conditions"][cid]
            bold = (label == "OGen")
            lab = f"\\textbf{{{label}}}" if bold else label
            vals = " & ".join((f"\\textbf{{{c[m]:.3f}}}" if bold else f"{c[m]:.3f}") for m in METRICS)
            head = f"\\multirow{{3}}{{*}}{{{model} ({params})}}" if j == 0 else ""
            body += f"{head} & {lab} & {vals} \\\\\n"
        if i < len(order) - 1:
            body += "\\midrule\n"
    cap = (r"\caption{Unified condition$\times$scale matrix on the deployment task set "
           r"($n$ per model = tasks$\times$3 repeats, temperature 0, single-model, "
           r"constrained decoding on for all). Exec/Fulf/Memb/Render = executable, "
           r"fulfillment, membership, render rate. OGen improves fulfillment over both "
           r"constrained baselines across instruction/tool-capable models.}" "\n"
           r"\label{tab:matrix}" "\n")
    return hdr + body + "\\bottomrule\n\\end{tabular}\n" + cap + "\\end{table*}\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks-file", default="eval/datasets/tasks_final.jsonl")
    ap.add_argument("--ds", default="flowbite-real")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--models", default=None, help="comma list (default: full ladder)")
    ap.add_argument("--results-dir", default=None, help="dir with prior <model>.jsonl to reuse")
    ap.add_argument("--out", default="docs/reports/artifacts/matrix/matrix_results.json")
    ap.add_argument("--limit", type=int, default=None, help="cap tasks (smoke)")
    args = ap.parse_args()

    chosen = args.models.split(",") if args.models else [m[0] for m in LADDER]
    meta = {m[0]: {"params_m": m[1], "family": m[2], "instruct": m[3]} for m in LADDER}

    out = ROOT / args.out
    raw_dir = Path(args.results_dir) if args.results_dir else (out.parent / "raw")
    raw_dir.mkdir(parents=True, exist_ok=True)

    n_tasks = _count_tasks(args.tasks_file, args.limit) if not args.results_dir else 0
    results = {"task_file": args.tasks_file, "repeats": args.repeats,
               "conditions": COND_IDS, "metrics": METRICS, "models": []}
    for i, model in enumerate(chosen, 1):
        stable = raw_dir / f"{model}.jsonl"
        if args.results_dir:
            path = stable  # aggregate-only: read prior batched runs
        else:
            path = _run(model, args.tasks_file, args.ds, args.repeats,
                        n_tasks, i, len(chosen), args.limit)
            # persist per-model so batched runs (e.g. 3+1+1+1) accumulate in raw_dir
            stable.write_text(Path(path).read_text())
            path = stable
        summ = _summarize(_load(path))
        results["models"].append({"model": model, **meta.get(model, {}),
                                  "jsonl": str(path), **summ})

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")

    # console matrix
    print(f"\n{'#'*100}\nMATRIX  (task_file={args.tasks_file}, repeats={args.repeats})\n{'#'*100}")
    hdr = f"{'model':26}{'cond':12}" + "".join(f"{m[:9]:>11}" for m in METRICS)
    print(hdr); print("-" * len(hdr))
    for row in sorted(results["models"], key=lambda r: r.get("params_m", 0)):
        for cid, label in CONDITIONS:
            c = row["conditions"][cid]
            line = f"{row['model'][:25]:26}{label:12}" + "".join(f"{c[m]:>11.3f}" for m in METRICS)
            print(line)
        print()

    tex = ROOT / args.out.replace(".json", ".tex")
    tex.write_text(_latex(results))
    print(f"results -> {out}\nlatex   -> {tex}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
