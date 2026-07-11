"""Binding eval — the headline binding experiment.

Compares the symbolic binder (authoritative, 0 violations by construction) against an md+LLM
baseline (and a self-correcting md+LLM+retry baseline) on dashboard generation that must bind
controls to a data schema under typed-compatibility + policy constraints. Sweeps schema
complexity (#fields) → the scaling curve: symbolic flat at 1.0 correctly-bound fraction
(validity×coverage) while the baselines' COVERAGE falls with scale (they bind only a handful
of fields at n≥20; measured type-violations stay near 0 past n=10 — 2026-06-10 audit).

    # binding-validity vs complexity (no policy)
    uv run --project apps/server python -m eval.binding_eval \
        --complexity 5,10,20,40 --repeats 3 --conditions C-symbolic,C2_md_llm,C2_md_llm_retry

    # policy-compliance (fixed complexity, PII + role-gated fields, mask_pii on)
    uv run --project apps/server python -m eval.binding_eval --policy --n-fields 20 --repeats 3
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from openai import OpenAI

from .schema_gen import gen_schema
from .ds_to_ttl import metadata_to_ttl
from .scoring.binding_validity import score_joint_compliance, dashboard_ds_ids
from .binding_baseline import run_md_llm_binder

ROOT = Path(__file__).resolve().parents[1]
DASH_META = json.loads((ROOT / "eval/datasets/ds/dashboard.metadata.json").read_text())
ALL = ["C-symbolic", "C2_md_llm", "C2_md_llm_retry"]


def _env() -> dict:
    env = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def write_raw_artifact(outdir, tag: str, complexity: int, seed: int, condition: str,
                       spec, raw, schema: dict) -> Path:
    """Persist the per-run raw spec + LLM completion so claims can be re-verified from
    primary data (2026-06-10 audit: metric rows alone cannot show WHAT the LLM emitted)."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    p = outdir / f"{tag}_n{complexity}_seed{seed}_{condition}.json"
    p.write_text(json.dumps({"tag": tag, "complexity": complexity, "seed": seed,
                             "condition": condition, "spec": spec, "raw": raw,
                             "schema": schema}, ensure_ascii=False, indent=1))
    return p


def _inject_policy(schema: dict) -> dict:
    """Mark ~1/3 of fields PII and one field role-gated (the policy sub-experiment)."""
    out = {f: dict(s) for f, s in schema.items()}
    keys = list(out)
    for i, k in enumerate(keys):
        if i % 3 == 0:
            out[k]["pii"] = True
    if keys:
        out[keys[-1]]["requiresRole"] = "admin"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--complexity", default="5,10,20,40")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--conditions", default=",".join(ALL))
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--policy", action="store_true", help="policy sub-experiment (PII+role, mask_pii)")
    ap.add_argument("--n-fields", type=int, default=20, help="fixed schema size for --policy mode")
    ap.add_argument("--models", default=None,
                    help="comma-sep model ids to sweep (the on-device ladder); "
                         "default = OGEN_MODEL env. C-symbolic is model-independent but re-run per model.")
    args = ap.parse_args()

    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    complexities = [args.n_fields] if args.policy else [int(c) for c in args.complexity.split(",")]
    policy_ctx = {"role": "viewer", "mask_pii": True} if args.policy else {}

    from ogen_stream.engine import OgenEngine
    import tempfile
    eng = OgenEngine(openai_api_key=_env().get("OPENAI_API_KEY", "k"),
                     persistence_dir=tempfile.mkdtemp())
    eng.connect_user_data(metadata_to_ttl(DASH_META), force=True)
    kg = eng._get_binding_controls()
    ds_ids = dashboard_ds_ids(DASH_META)

    env = _env()
    client = OpenAI(api_key=env.get("OPENAI_API_KEY", "x"), base_url=env.get("OPENAI_BASE_URL"))
    models = ([m.strip() for m in args.models.split(",") if m.strip()]
              if args.models else [env.get("OGEN_MODEL", "gpt-5")])

    stamp = int(time.time())
    tag = "policy" if args.policy else "complexity"
    outfile = ROOT / "eval" / "results" / f"binding_{tag}_{stamp}.jsonl"
    rawdir = ROOT / "eval" / "results" / f"binding_raw_{tag}_{stamp}"
    outfile.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    with open(outfile, "w") as fh:
        for model in models:
            print(f"\n=== model: {model} ===", flush=True)
            for n in complexities:
                for rep in range(args.repeats):
                    seed = rep
                    schema = gen_schema(n_fields=n, seed=seed)
                    if args.policy:
                        schema = _inject_policy(schema)
                    for cond in conditions:
                        attempts, api_error, raw = 0, None, None
                        if cond == "C-symbolic":
                            spec = eng.derive_binding_plan(schema, policy_ctx)["spec"]
                        else:
                            out = run_md_llm_binder(
                                client, model, DASH_META, schema, kg, policy_ctx,
                                retry=(cond == "C2_md_llm_retry"), temperature=args.temperature, seed=seed)
                            spec = out["tree"]
                            attempts, api_error, raw = out["attempts"], out["api_error"], out["raw"]
                        safe_model = model.replace("/", "_")
                        write_raw_artifact(rawdir, tag, n, seed, f"{cond}__{safe_model}", spec, raw, schema)
                        r = score_joint_compliance(spec or {}, schema, kg, ds_ids, policy_ctx)
                        b = r.binding
                        row = {"tag": tag, "model": model, "complexity": n, "seed": seed, "condition": cond,
                               "binding_validity_rate": round(b.binding_validity_rate, 4),
                               "n_violations": b.n_violations, "coverage": round(b.coverage, 4),
                               "policy_compliant": b.policy_compliant,
                               # joint-compliance axes (DS membership + the conjunction headline)
                               "ds_membership_ok": r.ds_membership_ok, "n_out_of_ds": r.n_out_of_ds,
                               "fully_compliant": r.fully_compliant,
                               "type_v": len(b.type_violations), "ref_v": len(b.referential_violations),
                               "dep_v": len(b.deprecated_violations), "policy_v": len(b.policy_violations),
                               "total_bindings": b.total_bindings,
                               # audit instrumentation: parse failure scores as an empty spec
                               # (coverage 0, "compliant") — make that case visible in the row.
                               "tree_is_none": spec is None, "attempts": attempts, "api_error": api_error}
                        rows.append(row)
                        fh.write(json.dumps(row) + "\n")
                        fh.flush()
                        print(f"  n={n:3} seed={seed} {cond:18} valid={row['binding_validity_rate']:.3f} "
                              f"viol={row['n_violations']:2} cov={row['coverage']:.2f} "
                              f"ds_ok={row['ds_membership_ok']} full={row['fully_compliant']}", flush=True)

    print(f"\nwrote {outfile}")
    print(f"raw artifacts in {rawdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
