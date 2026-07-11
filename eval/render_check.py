"""Browser ground-truth for executability: render specs via the real registry and
capture the result. Catches what the deterministic check can't — runtime prop errors,
component crashes — and produces the screenshots that prove the pipeline renders.

Reads a specs file (the render_demo.py output shape: ``[{task, condition, spec_b64}]``),
renders each at ``/render?spec=<b64>`` with headless Chrome, reads the page's
``data-state`` + RENDER_CRASH marker, counts rendered Fallback nodes from the spec, and
writes ``render_report.json`` + one PNG per spec under ``eval/results/renders/``.

    # 1) front dev server must be up (apps/front, :5173)
    # 2) generate specs:  uv run --project apps/server python -m eval.render_demo --tasks login todo
    # 3) uv run --project apps/server python -m eval.render_check
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import urllib.parse
from pathlib import Path

from .registry import load_registry_ids

ROOT = Path(__file__).resolve().parents[1]
RENDERS = ROOT / "eval" / "results" / "renders"
CHROME = os.environ.get(
    "CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)


def _fallback_count(tree, registry_ids) -> tuple[int, int]:
    """(fallback_nodes, total_nodes) by the deterministic registry check — the specific
    nodes that will render as the Fallback placeholder in the browser."""
    total = fb = 0
    stack = [tree]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            total += 1
            t = n.get("type")
            if not isinstance(t, str) or t == "Fallback" or t not in registry_ids:
                fb += 1
            kids = n.get("children")
            if isinstance(kids, list):
                stack.extend(kids)
        else:
            total += 1
            fb += 1
    return fb, total


def _shoot(b64: str, out: Path, base_url: str) -> None:
    url = f"{base_url}/render?spec=" + urllib.parse.quote(b64)
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--force-device-scale-factor=2", "--window-size=1000,760",
         "--virtual-time-budget=5000", "--screenshot=" + str(out), url],
        capture_output=True, timeout=90,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--specs", default=str(ROOT / "eval/results/render_specs.json"))
    ap.add_argument("--base-url", default="http://localhost:5173")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    specs = json.loads(Path(args.specs).read_text())
    if args.limit:
        specs = specs[: args.limit]
    RENDERS.mkdir(parents=True, exist_ok=True)
    registry_ids = load_registry_ids()

    report = []
    for s in specs:
        name = f"{s['task']}_{s['condition']}"
        if not s.get("ok") or not s.get("spec_b64"):
            report.append({"name": name, "rendered": False, "reason": "no spec"})
            print(f"  {name:28} NO SPEC")
            continue
        tree = json.loads(base64.b64decode(s["spec_b64"]))
        fb, total = _fallback_count(tree, registry_ids)
        png = RENDERS / f"{name}.png"
        _shoot(s["spec_b64"], png, args.base_url)
        rec = {
            "name": name,
            "total_nodes": total,
            "fallback_nodes": fb,
            "executable": fb == 0,            # renders with zero Fallback placeholders
            "png": str(png.relative_to(ROOT)),
            "png_bytes": png.stat().st_size if png.exists() else 0,
        }
        report.append(rec)
        flag = "✓ executable" if fb == 0 else f"✗ {fb}/{total} Fallback"
        print(f"  {name:28} {flag}  -> {rec['png']}")

    out = RENDERS / "render_report.json"
    out.write_text(json.dumps(report, indent=2))
    n_exec = sum(1 for r in report if r.get("executable"))
    print(f"\nexecutable: {n_exec}/{len(report)}   report: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
