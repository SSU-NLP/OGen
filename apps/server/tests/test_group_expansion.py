"""Group-sibling expansion in multi_seed_retrieve (OGEN_GROUP_EXPANSION=1).

Hypothesis (06-09 retrieval-recall gap): the wanted id is often IN the catalog but
outside the embedding top-k → closed-world coerces it to Fallback. Expansion admits
the *semantic-group siblings* (ogen:inCategory) of every retrieved candidate, widening
the allowed-set structurally (related components only) instead of blindly raising k.

Pure / deterministic — no network. per_seed_k=1 pins retrieval to the single best
embedding hit so sibling admission is attributable to expansion alone.
"""
import pytest

from ogen_stream.engine import OgenEngine
from eval.ds_to_ttl import metadata_to_ttl


_DS = {
    # "forms" group: SelectField is the obvious top-1 for a "select" requirement;
    # RangeSlider shares the group but is semantically far from "select dropdown".
    "SelectField": {
        "category": "Atom",
        "label": "Select Field",
        "keywords": ["select", "dropdown", "choose"],
        "group": "forms",
    },
    "RangeSlider": {
        "category": "Atom",
        "label": "Range Slider",
        "keywords": ["range", "slider"],
        "group": "forms",
    },
    # Different group — must NOT be admitted by expansion from a forms seed.
    "StatBadge": {
        "category": "Atom",
        "label": "Stat Badge",
        "keywords": ["badge", "stat", "indicator"],
        "group": "indicators",
    },
    # No group at all — never expanded, never expands.
    "PlainDivider": {
        "category": "Atom",
        "label": "Plain Divider",
        "keywords": ["divider", "rule"],
    },
}

_RA = {"required_components": [{"type": "select", "keywords": ["dropdown"]}]}


def _engine(tmp_path, monkeypatch, expansion: bool):
    if expansion:
        monkeypatch.setenv("OGEN_GROUP_EXPANSION", "1")
    else:
        monkeypatch.delenv("OGEN_GROUP_EXPANSION", raising=False)
    eng = OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))
    eng.connect_user_data(metadata_to_ttl(_DS), force=True)
    return eng


def test_expansion_off_by_default_admits_top_k_only(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, expansion=False)
    cands = eng.multi_seed_retrieve(_RA, per_seed_k=1)
    ids = {c["id"] for c in cands}
    assert ids == {"SelectField"}  # regression: no expansion without the flag


def test_expansion_admits_same_group_sibling_only(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, expansion=True)
    cands = eng.multi_seed_retrieve(_RA, per_seed_k=1)
    ids = {c["id"] for c in cands}
    assert "SelectField" in ids
    assert "RangeSlider" in ids  # forms sibling admitted
    assert "StatBadge" not in ids  # other group stays out
    assert "PlainDivider" not in ids  # ungrouped stays out


def test_expanded_sibling_inherits_seed_and_scores_below_seed(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, expansion=True)
    cands = {c["id"]: c for c in eng.multi_seed_retrieve(_RA, per_seed_k=1)}
    seed, sib = cands["SelectField"], cands["RangeSlider"]
    # Inherits the puller's seed_for so derive_composition_plan slots can use it.
    assert sib["seed_for"] == seed["seed_for"]
    # Expansion is a recall device, not a ranking device: never outranks the seed.
    assert sib["score"] < seed["score"]
    # Marked so eval/diagnostics can attribute provenance.
    assert sib.get("group_expanded") is True
    assert not seed.get("group_expanded")


def test_expansion_does_not_duplicate_already_retrieved(tmp_path, monkeypatch):
    eng = _engine(tmp_path, monkeypatch, expansion=True)
    # k=4 >= catalog size: everything retrieved normally; expansion must be a no-op.
    cands = eng.multi_seed_retrieve(_RA, per_seed_k=4)
    ids = [c["id"] for c in cands]
    assert len(ids) == len(set(ids))
    assert not any(c.get("group_expanded") for c in cands)
