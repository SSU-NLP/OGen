from ogen_stream.engine import OgenEngine
from eval.ds_to_ttl import metadata_to_ttl


def _engine(tmp_path):
    return OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))


def test_selfcontained_parent_not_expanded(tmp_path):
    eng = _engine(tmp_path)
    ttl = metadata_to_ttl({
        "Widget": {"category": "Organism", "label": "Widget", "selfContained": True,
                   "hasPart": ["Leaf"]},
        "Leaf": {"category": "Atom", "label": "Leaf"},
    })
    eng.connect_user_data(ttl, base_iri="http://myapp.com/ui/", force=True)
    ctx = eng.get_subgraph_context("http://myapp.com/ui/Widget")
    ids = {n.get("id") for n in ctx}
    assert "Widget" in ids
    assert "Leaf" not in ids


def test_non_selfcontained_parent_is_expanded(tmp_path):
    eng = _engine(tmp_path)
    ttl = metadata_to_ttl({
        "Box": {"category": "Organism", "label": "Box", "hasPart": ["Leaf"]},
        "Leaf": {"category": "Atom", "label": "Leaf"},
    })
    eng.connect_user_data(ttl, base_iri="http://myapp.com/ui/", force=True)
    ctx = eng.get_subgraph_context("http://myapp.com/ui/Box")
    ids = {n.get("id") for n in ctx}
    assert {"Box", "Leaf"} <= ids
