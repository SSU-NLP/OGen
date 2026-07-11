"""The REAL frontend component registry — the set of ids that actually render.

The eval's executability metric must check against what the served app can render,
not against catalog metadata. The single source of truth is the `designSystem` object
in `apps/front/src/lib/ds.ts`: its KEYS are the ids `UIRenderer` looks up (`registry[node.type]`).
A spec node whose `type` is not a key renders as the reserved `Fallback` placeholder.

We parse the keys directly from ds.ts (no JS runtime needed). `default` and `Fallback`
are excluded from the "real" set: `default` is the catch-all, and `Fallback` is the
degraded placeholder — counting it as renderable would defeat the executability metric.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DS_TS = ROOT / "apps/front/src/lib/ds.ts"

_EXCLUDE = {"default", "Fallback"}
_KEY_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*[,:]")


@lru_cache(maxsize=8)
def load_registry_ids(
    ds_ts: str | Path | None = None, obj: str = "designSystem"
) -> frozenset[str]:
    """Return the set of component ids that render in the real frontend registry.

    `obj` selects which exported object to parse — `designSystem` (demo-ds, in ds.ts)
    or `flowbiteDesignSystem` (flowbite-real regime, in flowbite.ds.ts).
    """
    path = Path(ds_ts or DS_TS)
    text = path.read_text(encoding="utf-8")
    # Isolate the `export const <obj> ... { ... };` block.
    m = re.search(rf"export const {re.escape(obj)}[^{{]*\{{(.*?)\n\}};", text, re.S)
    if not m:
        raise ValueError(f"could not locate {obj} object in {path}")
    body = m.group(1)
    ids = set()
    for line in body.splitlines():
        km = _KEY_RE.match(line)
        if km:
            key = km.group(1)
            if key not in _EXCLUDE:
                ids.add(key)
    if not ids:
        raise ValueError(f"parsed no registry ids from {path}")
    return frozenset(ids)
