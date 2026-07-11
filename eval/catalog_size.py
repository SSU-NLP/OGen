"""Validity gate for the compliance regime.

The closed-world render guarantee only becomes a *differentiator* when the baseline's flat
catalog EXCEEDS a small model's context: then the baseline overflows / hallucinates while the
engine retrieves a small subgraph and stays renderable. This token-counts build_catalog_md(ds)
so we can assert flowbite-real exceeds the budget (overflow pressure present) while demo-ds is
the negative control that fits.

    uv run --project apps/server python -m eval.catalog_size --ds flowbite-real
    uv run --project apps/server python -m eval.catalog_size --ds demo-ds
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .catalog import build_catalog_md
from .ds import load_design_system

ROOT = Path(__file__).resolve().parents[1]


def resolve(name: str):
    if name == "demo-ds":
        return ROOT / "apps/front/src/lib/design-studio.metadata.json", "demo-ds"
    return ROOT / f"eval/datasets/ds/{name}.metadata.json", name


def count_tokens(text: str) -> tuple[int, str]:
    try:
        import tiktoken

        return len(tiktoken.get_encoding("cl100k_base").encode(text)), "tiktoken/cl100k_base"
    except Exception:
        return len(text) // 4, "chars/4 (tiktoken unavailable)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", default="flowbite-real")
    ap.add_argument("--budget", type=int, default=30000, help="small-model context budget (tokens)")
    args = ap.parse_args()

    meta_path, ds_name = resolve(args.ds)
    ds = load_design_system(meta_path, ds_name)
    md = build_catalog_md(ds)
    n, how = count_tokens(md)
    print(f"DS: {ds_name}  components={len(ds.allowed_ids)}  catalog={len(md)} chars  ~{n} tokens ({how})")
    print(f"budget: {args.budget} tokens")
    if n > args.budget:
        print("=> EXCEEDS context ✓  (overflow pressure present — regime is valid for this model)")
    else:
        print("=> fits in context  (no overflow — closed-world guarantee not yet a differentiator here)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
