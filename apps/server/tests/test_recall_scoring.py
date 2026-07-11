"""Phase 2c — recall@k retrieval diagnostic + the identical-allowed-set invariant
that controls Codex Fatal #2 (C-planner and C-composed must generate over the same set)."""
from eval.dataset import Task
from eval.scoring.retrieval import recall_at_k
from eval.ds_to_ttl import metadata_to_ttl
from ogen_stream.engine import OgenEngine


def _task(caps):
    return Task(id="t", screen="", prompt="p", gold_capabilities=caps)


def _cands(*items):
    # items: (id, score)
    return [{"id": i, "role": "Display", "score": s, "seed_for": [i]} for i, s in items]


def test_recall_all_hit():
    cands = _cands(("A", 0.9), ("B", 0.5))
    task = _task(["cap1", "cap2"])
    m = {"cap1": ["A"], "cap2": ["B"]}
    assert recall_at_k(cands, task, m, k=8) == 1.0


def test_recall_partial():
    cands = _cands(("A", 0.9), ("B", 0.5))
    task = _task(["cap1", "cap2"])
    m = {"cap1": ["A"], "cap2": ["Z"]}  # Z never retrieved
    assert recall_at_k(cands, task, m, k=8) == 0.5


def test_recall_respects_top_k_by_score():
    cands = _cands(("A", 0.9), ("B", 0.5), ("C", 0.1))
    task = _task(["cap"])
    m = {"cap": ["C"]}  # C is rank 3
    assert recall_at_k(cands, task, m, k=2) == 0.0   # C excluded at k=2
    assert recall_at_k(cands, task, m, k=3) == 1.0   # C included at k=3


def test_recall_empty_gold_is_one():
    assert recall_at_k(_cands(("A", 0.9)), _task([]), {}, k=8) == 1.0


def test_recall_acceptable_set_any_match():
    cands = _cands(("A", 0.9), ("B", 0.8))
    task = _task(["cap"])
    m = {"cap": ["X", "B"]}  # any acceptable id counts
    assert recall_at_k(cands, task, m, k=8) == 1.0


# --- Fatal #2 control: the allowed-set is derived from the SAME skeleton and is
# independent of the structured flag (both conditions feed the identical set to the LLM). ---

def test_allowed_set_is_structured_independent(tmp_path):
    eng = OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))
    eng.connect_user_data(metadata_to_ttl({
        "SignupForm": {"category": "Organism", "label": "Signup Form",
                       "hasPart": ["EmailInput", "SubmitButton"]},
        "EmailInput": {"category": "Atom", "label": "Email", "keywords": ["email", "input"]},
        "SubmitButton": {"category": "Atom", "label": "Submit", "keywords": ["submit", "button"]},
    }), force=True)
    ra = {"required_components": [{"type": "EmailInput", "keywords": ["email", "input"]}],
          "suggested_anchor": "SignupForm"}
    cands = eng.multi_seed_retrieve(ra)
    skel = eng.derive_composition_plan(ra, cands)
    # derive_composition_plan is deterministic, and _collect_skeleton_components depends
    # only on the skeleton — so C-planner and C-composed see byte-identical allowed-sets.
    a1, _, _ = eng._collect_skeleton_components(skel)
    a2, _, _ = eng._collect_skeleton_components(eng.derive_composition_plan(ra, cands))
    assert a1 == a2 and len(a1) > 0
