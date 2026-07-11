"""Dry-run orchestrator: a few DS-A tasks x {C1 Ogen, C2 catalog, C2b catalog+retry},
scored on compliance + fulfillment + speed/cost. Proves the harness end-to-end before
scaling to the full matrix (more models/DS/ablations/seeds).

    cd /Users/joseonghyeon/Ogen && \
      uv run --project apps/server python -m eval.run_eval --limit 3
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import tempfile
import time
from pathlib import Path

from .catalog import build_catalog_md
from .dataset import fulfillment, load_ds_map, load_tasks, task_kind, validate_ds_map
from .ds import load_design_system
from .ds_to_ttl import metadata_to_ttl
from .instrument import Recorder, instrument_client
from .runners.catalog_runner import run_catalog
from .runners.composed_runner import run_composed
from .runners.ogen_runner import run_ogen
from .scoring.compliance import score_compliance
from .scoring.executability import executability
from .scoring.retrieval import recall_at_k
from .scoring.stats import paired_bootstrap_ci, sign_test_p
from .registry import load_registry_ids

ENGINE_CONDITIONS = {"C-planner", "C-composed", "C-planner-shuffled"}  # run through OgenEngine (paired by seed)
ALL_CONDITIONS = ["C-planner", "C-planner-shuffled", "C-composed", "C2_catalog",
                  "C2_catalog_constrained", "C2b_catalog_retry", "C2_rag", "C2_rag_constrained"]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TASKS = ["login", "todo", "image-carousel"]  # in, in-composite, out-of-catalog


def resolve_ds(name: str):
    """Return (metadata_path, ds_map_name, registry_ts, registry_obj).

    The last two select WHICH frontend registry the executability/guard checks parse:
    demo-ds (and any default DS) uses the demo `designSystem` in ds.ts; flowbite-real uses
    the SEPARATE `flowbiteDesignSystem` in flowbite.ds.ts. registry_ts=None means the
    registry default (ds.ts)."""
    if name == "demo-ds":
        return ROOT / "apps/front/src/lib/design-studio.metadata.json", "demo-ds", None, "designSystem"
    if name == "flowbite-real":
        return (ROOT / "eval/datasets/ds/flowbite-real.metadata.json", name,
                ROOT / "apps/front/src/lib/flowbite.ds.ts", "flowbiteDesignSystem")
    return ROOT / f"eval/datasets/ds/{name}.metadata.json", name, None, "designSystem"


def load_env() -> dict:
    env = {}
    envfile = ROOT / ".env"
    if envfile.exists():
        for line in envfile.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _delta(rec: Recorder, before: dict) -> dict:
    return {
        "llm_calls": rec.calls - before["llm_calls"],
        "prompt_tokens": rec.prompt_tokens - before["prompt_tokens"],
        "completion_tokens": rec.completion_tokens - before["completion_tokens"],
        "latency_s": round(rec.latency_s - before["latency_s"], 3),
    }


def _score_row(tree, task, ds, clean_map, kind, cost, extra, registry_ids) -> dict:
    """Render-truthful scoring. HEADLINE = executability (renders on the real registry),
    render-aware fulfillment (satisfied by an actually-rendered component), cost.
    Symbolic compliance (membership/schema/structural) kept only as diagnostics."""
    if tree is not None:
        ex = executability(tree, registry_ids, ds.schema_map)
        ful, _ = fulfillment(tree, task, clean_map, registry_ids=registry_ids)
        comp = score_compliance(tree, ds)  # diagnostics only
        row = {
            # headline
            "executable": ex.executable,
            "render_rate": round(ex.render_rate, 3),
            "fulfillment": round(ful, 3),
            "n_nodes": ex.total_nodes,
            "fallback_nodes": ex.fallback_nodes,
            "schema_invalid_nodes": ex.schema_invalid_nodes,
            # diagnostics (demoted)
            "membership_rate": round(comp.membership_rate, 3),
            "schema_rate": round(comp.schema_rate, 3),
        }
    else:
        # Hard error: nothing produced → non-executable, non-fulfilled.
        row = {"executable": False, "render_rate": 0.0, "fulfillment": 0.0,
               "n_nodes": 0, "fallback_nodes": 0, "schema_invalid_nodes": 0,
               "membership_rate": 0.0, "schema_rate": 0.0}
    # degraded = not fully renderable OR not fully fulfilled (pairs the two headline axes
    # so "renders but empty" cannot pass — the product-detail Fallback-masking lesson).
    row["degraded"] = (not row["executable"]) or (row["fulfillment"] < 1.0)
    row.update({"kind": kind, "cost": cost, **extra})
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--tasks", nargs="*", default=None)
    ap.add_argument("--tasks-file", default=None, help="alt JSONL of tasks (e.g. eval/datasets/tasks_hard.jsonl)")
    ap.add_argument("--ds", default="demo-ds", help="demo-ds | flowbite | <name in eval/datasets/ds>")
    ap.add_argument("--model", default=None, help="override OGEN_MODEL (e.g. a large-context model)")
    ap.add_argument("--temperature", type=float, default=0.7,
                    help="sampling temperature applied to BOTH C1 and C2/C2b (fair comparison)")
    ap.add_argument("--repeats", type=int, default=5,
                    help="run each task x condition N times (variance); seed = seed-base + i")
    ap.add_argument("--seed-base", type=int, default=0, help="first seed; repeats use seed-base..+N-1")
    ap.add_argument("--conditions", default="C-planner,C-composed",
                    help="comma-list from C-planner,C-composed,C2_catalog,C2b_catalog_retry")
    ap.add_argument("--recall-k", type=int, default=8, help="k for retrieval recall@k diagnostic")
    ap.add_argument("--concurrency", type=int, default=1,
                    help="parallel tasks per seed (exploits oMLX continuous batching). "
                         ">1 disables cost/latency measurement (recorder deltas overlap); "
                         "run --concurrency 1 for timing. Quality metrics stay correct.")
    ap.add_argument("--ctx-budget", type=int, default=None,
                    help="simulate a small context window: truncate the BASELINE catalog to "
                         "this many tokens (engine conditions are unaffected). Thesis regime.")
    args = ap.parse_args()
    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    bad = [c for c in conditions if c not in ALL_CONDITIONS]
    assert not bad, f"unknown conditions {bad}; choose from {ALL_CONDITIONS}"

    env = load_env()
    api_key = env.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = env.get("OPENAI_BASE_URL") or os.getenv("OPENAI_BASE_URL")
    model = args.model or env.get("OGEN_MODEL") or os.getenv("OGEN_MODEL", "gpt-4o-mini")
    os.environ["OGEN_MODEL"] = model
    if not api_key:
        print("No OPENAI_API_KEY found in .env; cannot run the live dry-run.")
        return 1
    print(f"Endpoint: {base_url}  Model: {model}  Temp: {args.temperature}  Repeats: {args.repeats}")

    meta_path, ds_name, registry_ts, registry_obj = resolve_ds(args.ds)
    ds = load_design_system(meta_path, ds_name)
    clean_map, dropped = validate_ds_map(load_ds_map(ds_name), ds)
    assert not dropped, dropped

    # Render-truthfulness guard: executability only means something if the eval catalog is
    # the ACTUALLY-rendering registry. Assert every catalog id is a real frontend component;
    # demo-ds passes, the synthetic flowbite-app (88% non-renderable stubs) FAILS here — the
    # exact mistake that made prior fulfillment numbers measure non-renderable output.
    registry_ids = load_registry_ids(registry_ts, registry_obj)
    non_renderable = sorted(set(ds.allowed_ids) - set(registry_ids))
    if non_renderable:
        raise SystemExit(
            f"DS '{ds_name}' has {len(non_renderable)}/{len(ds.allowed_ids)} ids with NO real "
            f"frontend component (e.g. {non_renderable[:8]}). Executability would be meaningless. "
            f"Use a DS whose ids are registered in apps/front/src/lib/ds.ts (e.g. demo-ds), or "
            f"register the components first."
        )
    print(f"DS: {ds_name} ({len(ds.allowed_ids)} components, schema_cov {ds.schema_coverage:.0%}) "
          f"— all in real registry ✓")

    task_objs = load_tasks(ROOT / args.tasks_file) if args.tasks_file else load_tasks()
    all_tasks = {t.id: t for t in task_objs}
    if args.tasks:
        chosen_ids = args.tasks
    elif args.tasks_file:
        chosen_ids = list(all_tasks)[: args.limit] if args.limit else list(all_tasks)
    else:
        chosen_ids = DEFAULT_TASKS[: args.limit]
    tasks = [all_tasks[i] for i in chosen_ids if i in all_tasks]

    # --- C1 engine: load DS-A as TTL so the engine catalog == the oracle ---
    from ogen_stream.engine import OgenEngine

    tmp = tempfile.mkdtemp(prefix="ogen-eval-")
    print(f"Constructing OgenEngine + loading {ds_name} ...")
    engine = OgenEngine(openai_api_key=api_key, persistence_dir=tmp, openai_base_url=base_url,
                        temperature=args.temperature)
    ttl = metadata_to_ttl(ds.components)
    conn = engine.connect_user_data(ttl, base_iri="http://myapp.com/ui/", force=True)
    print(f"  {ds_name} loaded into engine: {conn.get('node_count')} nodes")
    erec = Recorder()
    instrument_client(engine.client, erec)

    # --- catalog client (C2/C2b) ---
    from openai import OpenAI

    crec = Recorder()
    cclient = instrument_client(OpenAI(api_key=api_key, base_url=base_url), crec)

    # Shared engine prep per (task, seed): analyze -> retrieve -> skeleton, computed ONCE
    # and reused by C-planner and C-composed so they generate over the byte-identical
    # allowed-set (closes Fatal #2 + removes run-analyzer-twice nondeterminism). The prep
    # cost is attributed to each engine condition (both would incur it standalone).
    shared: dict = {}
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    _shared_lock = threading.Lock()
    _write_lock = threading.Lock()
    measure_cost = args.concurrency <= 1
    _zero_cost = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "latency_s": 0.0}

    def _engine_plan(task, seed):
        key = (task.id, seed)
        with _shared_lock:
            cached = shared.get(key)
        if cached is None:
            b = erec.as_dict()
            try:
                analysis = engine.analyze_requirement(task.prompt)
                candidates = engine.multi_seed_retrieve(analysis)
                skeleton = (engine.derive_composition_plan(analysis, candidates)
                            if candidates else None)
            except Exception as e:
                # A gateway timeout/error during prep must not kill the whole run; both
                # conditions become hard-errors for this (task, seed) and we move on.
                print(f"⚠️ engine prep failed for {task.id} seed {seed}: {e}")
                analysis, candidates, skeleton = {}, [], None
            # The shared, deterministic allowed-set both conditions generate over (the
            # Fatal #2 control). Recorded here, NOT from each fill result, so a crashed
            # condition can't masquerade as an eligibility mismatch.
            allowed = sorted(engine._collect_skeleton_components(skeleton)[0]) if skeleton else []
            cached = ((analysis, candidates, skeleton),
                      _delta(erec, b) if measure_cost else dict(_zero_cost), allowed)
            with _shared_lock:
                shared[key] = cached
        return cached

    def _run_condition(cond, task, seed):
        """Run one condition on one task at one seed; return (out, cost, extra)."""
        if cond in ENGINE_CONDITIONS:
            plan, prep_cost, allowed = _engine_plan(task, seed)
            b = erec.as_dict()
            if cond == "C-planner-shuffled":
                # HONEST-EVAL fake-scaffold control: same skeleton TOPOLOGY as
                # C-planner (slot count/nesting/roles/fixed_props/purpose all preserved) but
                # each slot's component identity replaced by a same-role random catalog id.
                # Isolates 'correct structure' from 'merely more slots'. Deep-copy so the
                # cached real plan (reused by C-planner) is untouched.
                import copy, zlib
                analysis, candidates, skeleton = plan
                if skeleton:
                    sk = engine.shuffle_skeleton_types(
                        copy.deepcopy(skeleton),
                        seed=zlib.crc32(f"{task.id}:{seed}".encode()))
                    plan = (analysis, candidates, sk)
                    allowed = sorted(engine._collect_skeleton_components(sk)[0])
                out = run_ogen(engine, task, plan=plan)
            else:
                runner = run_ogen if cond == "C-planner" else run_composed
                out = runner(engine, task, plan=plan)
            out["allowed_ids"] = allowed  # authoritative shared set (not the crash-empty one)
            if measure_cost:
                fill_cost = _delta(erec, b)
                cost = {k: prep_cost.get(k, 0) + fill_cost.get(k, 0) for k in fill_cost}
            else:
                cost = dict(_zero_cost)   # recorder deltas race under concurrency
            return out, cost, {"engine_error": out.get("engine_error")}
        # catalog baselines (whole-catalog prompt; different question, off by default)
        retry = cond == "C2b_catalog_retry"
        # C2_rag = budget-constrained RETRIEVAL baseline (B2): under the budget, keep the most
        # relevant components instead of naive alphabetical truncation. Reuse the engine's
        # own embedder so retrieval is the SAME neural signal — isolates the engine's symbolic
        # composition + closed-world value from "retrieval alone".
        is_rag = cond.startswith("C2_rag")
        constrained = cond.endswith("_constrained")
        selection = "rag" if is_rag else "alpha"
        embed = engine.embedder.encode if is_rag else None
        b = crec.as_dict()
        out = run_catalog(cclient, model, ds, task, validate_retry=retry,
                          temperature=args.temperature, seed=seed, ctx_budget=args.ctx_budget,
                          selection=selection, embed=embed, constrained=constrained)
        cat_cost = _delta(crec, b) if measure_cost else dict(_zero_cost)
        return out, cat_cost, {"attempts": out["attempts"], "api_error": out.get("api_error"),
                                      "budget": out.get("budget"), "catalog_tokens": out.get("catalog_tokens"),
                                      "truncated": out.get("truncated"), "dropped_ids": out.get("dropped_ids"),
                                      "selection": out.get("selection")}

    # Stream rows to disk as they are produced so a mid-run gateway failure never loses
    # progress (the earlier write-at-end design lost a 55/64 run when the gateway hung).
    outdir = ROOT / "eval" / "results"
    outdir.mkdir(parents=True, exist_ok=True)
    outfile = outdir / f"dryrun-{int(time.time())}.jsonl"
    rows = []

    def _process_task(task, seed):
        """All conditions for one (task, seed) → list of scored rows. The unit of
        parallelism; each unit owns its (task, seed) so the shared prep cache never
        collides and engine.seed (fixed per outer seed loop) is never raced."""
        kind = task_kind(task, clean_map)
        out_rows = []
        for cond in conditions:
            out, cost, extra = _run_condition(cond, task, seed)
            rec = (recall_at_k(out.get("candidates", []), task, clean_map, k=args.recall_k)
                   if cond in ENGINE_CONDITIONS else None)
            extra.update({"task": task.id, "condition": cond, "seed": seed,
                          "recall_at_k": (round(rec, 3) if rec is not None else None),
                          "allowed_ids": out.get("allowed_ids", [])})
            out_rows.append(_score_row(out["tree"], task, ds, clean_map, kind, cost, extra, registry_ids))
        return out_rows

    def _emit(out_rows, _f):
        with _write_lock:
            for row in out_rows:
                rows.append(row)
                _f.write(json.dumps(row, ensure_ascii=False) + "\n")
                _f.flush()

    with open(outfile, "w") as _f:
        for rep in range(args.repeats):
            seed = args.seed_base + rep
            engine.seed = seed  # same seed/temperature drive ALL conditions this repeat (paired)
            print(f"\n########## repeat {rep + 1}/{args.repeats}  (seed={seed}) "
                  f"[concurrency={args.concurrency}] ##########")
            if args.concurrency > 1:
                # Parallelise tasks WITHIN this seed → concurrent requests to oMLX, which
                # continuous-batches them. Cost/latency not measured (see --concurrency help).
                with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
                    futs = {ex.submit(_process_task, t, seed): t for t in tasks}
                    for fut in as_completed(futs):
                        _emit(fut.result(), _f)
                        print(f"  ✓ {futs[fut].id}", flush=True)
            else:
                for task in tasks:
                    print(f"\n=== {task.id} ({task_kind(task, clean_map)}) — {task.prompt[:60]}")
                    _emit(_process_task(task, seed), _f)

    # --- report --- HEADLINE = executability / render-aware fulfillment / cost.
    print("\n" + "=" * 116)
    print(f"{'task':16}{'condition':18}{'exec':6}{'rend%':7}{'fulf':6}{'fb':4}"
          f"{'degr':6}{'  | memb':8}{'rec@k':7}{'calls':6}{'lat(s)':7}")
    print("-" * 116)
    for r in rows:
        rec = r.get("recall_at_k")
        print(f"{r['task']:16}{r['condition']:18}"
              f"{str(r['executable']):6}{r['render_rate']:<7}{r['fulfillment']:<6}"
              f"{r.get('fallback_nodes', 0):<4}{str(r['degraded']):6}"
              f"{'  | ':4}{r['membership_rate']:<6}{(rec if rec is not None else '-'):<7}"
              f"{r['cost']['llm_calls']:<6}{r['cost']['latency_s']:<7}")

    # --- variance summary: mean ± std per condition across all task×seed rows ---
    import statistics as _st
    from collections import defaultdict as _dd

    def _ms(xs):
        xs = [x for x in xs if x is not None]
        if not xs:
            return "n/a"
        m = _st.mean(xs)
        s = _st.pstdev(xs) if len(xs) > 1 else 0.0
        return f"{m:.3f}±{s:.3f}"

    agg = _dd(lambda: _dd(list))
    for r in rows:
        a = agg[r["condition"]]
        a["exec"].append(1.0 if r["executable"] else 0.0)
        a["rend"].append(r["render_rate"])
        a["fulf"].append(r["fulfillment"])
        a["memb"].append(r["membership_rate"])      # diagnostic
        a["rec"].append(r.get("recall_at_k"))       # diagnostic
        a["degr"].append(1.0 if r["degraded"] else 0.0)
        a["fb"].append(r.get("fallback_nodes", 0))
        a["calls"].append(r["cost"]["llm_calls"])
        a["lat"].append(r["cost"]["latency_s"])

    print("\n" + "=" * 116)
    print(f"VARIANCE SUMMARY — {args.repeats} repeat(s) × {len(tasks)} task(s), temp={args.temperature}")
    print("HEADLINE: executable (renders, 0 Fallback) | fulfillment (render-aware) | cost  ·  "
          "diagnostics: render% / membership / recall@k")
    print(f"{'condition':18}{'executable':14}{'fulfillment':14}{'degr%':7}{'calls':7}{'med_lat':9}"
          f"{'| render%':14}{'membership':14}{'recall@k':12}")
    print("-" * 116)
    for cond in conditions:
        a = agg.get(cond)
        if not a:
            continue
        degr_pct = 100.0 * _st.mean(a["degr"]) if a["degr"] else 0.0
        print(f"{cond:18}{_ms(a['exec']):14}{_ms(a['fulf']):14}{degr_pct:<7.0f}"
              f"{_st.mean(a['calls']):<7.1f}{_st.median(a['lat']):<9.2f}"
              f"{'| ':2}{_ms(a['rend']):12}{_ms(a['memb']):14}{_ms(a['rec']):12}")

    # --- paired Δ(C-planner − comparator) with bootstrap 95% CI + sign test ---
    # MAIN comparison = planner vs the catalog baselines (C2/C2b); ABLATION = planner vs
    # C-composed. Same paired (task,seed) design for all comparators.
    if "C-planner" in conditions:
        by_key = _dd(dict)  # (task, seed) -> {condition: row}
        for r in rows:
            by_key[(r["task"], r["seed"])][r["condition"]] = r

        for comparator in [c for c in conditions if c != "C-planner"]:
            pairs = [v for v in by_key.values() if "C-planner" in v and comparator in v]
            if not pairs:
                continue
            tag = "ABLATION" if comparator == "C-composed" else "MAIN"

            def _diffs(metric, sign=1.0, comp=comparator):
                return [sign * (v["C-planner"][metric] - v[comp][metric]) for v in pairs]

            print("\n" + "=" * 92)
            print(f"[{tag}] PAIRED Δ (C-planner − {comparator}), n={len(pairs)} matched (task,seed) pairs")
            # The identical-allowed-set guard is meaningful ONLY for the composed ablation;
            # catalog baselines legitimately generate over the whole catalog, so skip it.
            if comparator == "C-composed":
                mismatches = sum(
                    1 for v in pairs
                    if set(v["C-planner"].get("allowed_ids", [])) != set(v[comparator].get("allowed_ids", []))
                )
                print(f"  identical-allowed-set check: {len(pairs) - mismatches}/{len(pairs)} pairs match"
                      f"{'  ⚠️ MISMATCH — Fatal #2 not controlled' if mismatches else '  ✓'}")
            print("-" * 92)
            # executability + fulfillment up is good; fallback down is good (negate → +).
            for label, metric, sign in [("Δ executable", "executable", 1.0),
                                        ("Δ fulfillment", "fulfillment", 1.0),
                                        ("Δ render_rate", "render_rate", 1.0),
                                        ("Δ fallback (↓good→+)", "fallback_nodes", -1.0)]:
                # executable is bool → coerce to float for the stats
                d = [float(x) for x in _diffs(metric, sign)]
                mean, lo, hi = paired_bootstrap_ci(d)
                p = sign_test_p(d)
                verdict = ("planner better" if lo > 0
                           else (f"{comparator} better" if hi < 0 else "CI straddles 0 (n.s.)"))
                print(f"  {label:22} mean={mean:+.3f}  95%CI=[{lo:+.3f},{hi:+.3f}]  sign-p={p:.3f}  -> {verdict}")
        print("\n  (Success = a CI excludes 0 in the planner's favour; else report no marginal value.)")

    print(f"\nResults written to {outfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
