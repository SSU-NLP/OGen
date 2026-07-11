"""Task dataset loading + the capability/DS join used by scoring.

Tasks reference DS-independent capabilities; a per-DS map resolves each capability
to acceptable component ids. ``kind`` (in/out_of_catalog) is *derived* per (task, DS)
from the map, not stored — so the same prompt is naturally in-catalog for one DS and
out-of-catalog for another (the portability probe).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .ds import DesignSystem

DATA_DIR = Path(__file__).resolve().parent / "datasets"


@dataclass
class Task:
    id: str
    screen: str
    prompt: str
    gold_capabilities: list[str]


def _strip_comments(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def load_capabilities(path: str | Path | None = None) -> dict:
    path = Path(path or DATA_DIR / "capabilities.json")
    return _strip_comments(json.loads(path.read_text(encoding="utf-8")))


def load_tasks(path: str | Path | None = None) -> list[Task]:
    path = Path(path or DATA_DIR / "tasks.jsonl")
    tasks = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        tasks.append(Task(d["id"], d.get("screen", ""), d["prompt"], d["gold_capabilities"]))
    return tasks


def load_ds_map(ds_name: str, path: str | Path | None = None) -> dict:
    path = Path(path or DATA_DIR / "ds_maps" / f"{ds_name}.json")
    return _strip_comments(json.loads(path.read_text(encoding="utf-8")))


def validate_ds_map(ds_map: dict, ds: DesignSystem) -> tuple[dict, list[str]]:
    """Drop any component id not in the DS catalog. Returns (clean_map, dropped)."""
    clean: dict = {}
    dropped: list[str] = []
    for cap, ids in ds_map.items():
        kept = []
        for cid in ids:
            (kept if cid in ds.allowed_ids else dropped).append(cid if cid in ds.allowed_ids else f"{cap}->{cid}")
        clean[cap] = kept
    return clean, dropped


def task_kind(task: Task, clean_ds_map: dict) -> str:
    """in_catalog iff every gold capability resolves to >=1 component in this DS."""
    for cap in task.gold_capabilities:
        if not clean_ds_map.get(cap):
            return "out_of_catalog"
    return "in_catalog"


def _iter_types(node):
    if isinstance(node, dict):
        t = node.get("type")
        if isinstance(t, str):
            yield t
        for c in node.get("children") or []:
            yield from _iter_types(c)


def fulfillment(
    tree: dict, task: Task, clean_ds_map: dict, registry_ids: set | None = None
) -> tuple[float, list[str]]:
    """Fraction of gold capabilities satisfied by an actually-rendered component.

    A capability counts as satisfied if any of its acceptable component ids appears as a
    node ``type`` in the tree. When ``registry_ids`` is given (render-aware mode), only
    types that actually render on the real registry count — so a capability "satisfied"
    by a node that would become a Fallback placeholder does NOT count (renderability must
    not mask a semantic miss). ``registry_ids=None`` keeps the legacy id-presence behaviour.
    """
    present = set(_iter_types(tree))
    if registry_ids is not None:
        present &= set(registry_ids)
    satisfied = [cap for cap in task.gold_capabilities if present & set(clean_ds_map.get(cap, []))]
    total = len(task.gold_capabilities)
    return (len(satisfied) / total if total else 1.0), satisfied
