"""Re-score stored binding raw artifacts into the JOINT end-to-end compliance metric.

The headline of the "DS + policy 동시 보장" framing is a single conjunction per run:

    fully_compliant = (0 non-DS components) AND (0 policy violations) AND (coverage == 1.0)

The symbolic binder is fully_compliant by construction; any LLM baseline is dragged to ~0 by
the policy axis alone. This script recomputes that metric from the already-persisted
``binding_raw_*`` specs — NO new LLM calls — so the position can be scored on existing data.

    uv run --project apps/server python -m eval.score_joint                 # auto-discover latest
    uv run --project apps/server python -m eval.score_joint eval/results/binding_raw_policy_1781073513
"""
from __future__ import annotations

import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from .ds_to_ttl import metadata_to_ttl
from .scoring.binding_validity import score_joint_compliance, dashboard_ds_ids

ROOT = Path(__file__).resolve().parents[1]
DASH_META = json.loads((ROOT / "eval/datasets/ds/dashboard.metadata.json").read_text())


def _policy_ctx_for(tag: str) -> dict:
    # Mirrors binding_eval.main: policy runs use viewer + PII masking; complexity runs unconstrained.
    return {"role": "viewer", "mask_pii": True} if tag == "policy" else {}


def _condition_model(raw: dict, fname: str) -> tuple[str, str]:
    """Condition + model. New artifacts encode model as ``<cond>__<model>``; old ones omit it."""
    cond = raw.get("condition", "")
    if "__" in cond:
        c, m = cond.split("__", 1)
        return c, m
    return cond, raw.get("model", "(unknown)")


def discover_dirs(args: list[str]) -> list[Path]:
    if args:
        return [Path(a) for a in args]
    dirs = sorted((ROOT / "eval" / "results").glob("binding_raw_*"))
    if not dirs:
        sys.exit("no binding_raw_* dirs found under eval/results — pass a path explicitly")
    return dirs


def main() -> int:
    from ogen_stream.engine import OgenEngine
    eng = OgenEngine(openai_api_key="k", persistence_dir=tempfile.mkdtemp())
    eng.connect_user_data(metadata_to_ttl(DASH_META), force=True)
    kg = eng._get_binding_controls()
    ds_ids = dashboard_ds_ids(DASH_META)

    # agg[(tag, model, condition)] = list of per-run dicts
    agg: dict = defaultdict(list)
    for d in discover_dirs(sys.argv[1:]):
        for fp in sorted(Path(d).glob("*.json")):
            raw = json.loads(fp.read_text())
            tag = raw.get("tag", "?")
            cond, model = _condition_model(raw, fp.name)
            r = score_joint_compliance(raw.get("spec") or {}, raw.get("schema") or {},
                                       kg, ds_ids, _policy_ctx_for(tag))
            agg[(tag, model, cond)].append({
                "fully_compliant": r.fully_compliant,
                "ds_membership_ok": r.ds_membership_ok,
                "policy_compliant": r.binding.policy_compliant,
                "coverage": r.binding.coverage,
                "policy_v": len(r.binding.policy_violations),
                "n_out_of_ds": r.n_out_of_ds,
            })

    def rate(rows, key):
        return sum(1 for x in rows if x[key]) / len(rows) if rows else float("nan")

    def mean(rows, key):
        return sum(x[key] for x in rows) / len(rows) if rows else float("nan")

    print(f"\n{'tag':9} {'model':22} {'condition':18} {'n':>3} "
          f"{'JOINT':>6} {'ds_ok':>6} {'pol_ok':>6} {'cover':>6} {'leaks':>6} {'oodDS':>6}")
    print("-" * 96)
    out_rows = []
    for (tag, model, cond) in sorted(agg):
        rows = agg[(tag, model, cond)]
        rec = {"tag": tag, "model": model, "condition": cond, "n": len(rows),
               "joint_compliance_rate": round(rate(rows, "fully_compliant"), 4),
               "ds_membership_rate": round(rate(rows, "ds_membership_ok"), 4),
               "policy_rate": round(rate(rows, "policy_compliant"), 4),
               "mean_coverage": round(mean(rows, "coverage"), 4),
               "mean_policy_leaks": round(mean(rows, "policy_v"), 4),
               "mean_out_of_ds": round(mean(rows, "n_out_of_ds"), 4)}
        out_rows.append(rec)
        print(f"{tag:9} {model:22} {cond:18} {rec['n']:>3} "
              f"{rec['joint_compliance_rate']:>6.2f} {rec['ds_membership_rate']:>6.2f} "
              f"{rec['policy_rate']:>6.2f} {rec['mean_coverage']:>6.2f} "
              f"{rec['mean_policy_leaks']:>6.2f} {rec['mean_out_of_ds']:>6.2f}")

    outfile = ROOT / "eval" / "results" / "joint_compliance_summary.json"
    outfile.write_text(json.dumps(out_rows, indent=2))
    print(f"\nwrote {outfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
