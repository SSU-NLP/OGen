from eval.ds_to_ttl import metadata_to_ttl


def test_emits_selfcontained_true_when_flagged():
    ttl = metadata_to_ttl({"LoginCard": {"category": "Organism", "selfContained": True,
                                          "hasPart": ["EmailField"]}})
    assert "ogen:selfContained true" in ttl


def test_omits_selfcontained_when_absent_or_false():
    ttl = metadata_to_ttl({"Button": {"category": "Atom"},
                           "Card": {"category": "Molecule", "selfContained": False}})
    assert "selfContained" not in ttl


def test_group_emits_in_category():
    """Regression guard: metadata `group` -> ogen:inCategory literal (classification
    only — never ogen:hasPart, which would corrupt assembly semantics)."""
    ttl = metadata_to_ttl({
        "SelectField": {"category": "Atom", "label": "Select", "group": "forms"},
        "NoGroup": {"category": "Atom", "label": "Plain"},
    })
    assert 'ogen:inCategory "forms"' in ttl
    assert ttl.count("ogen:inCategory") == 1
    assert "hasPart" not in ttl
