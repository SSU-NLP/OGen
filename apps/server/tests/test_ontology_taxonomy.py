PREFIX = (
    "PREFIX ex: <http://ogen.ai/ontology/> "
    "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> "
    "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> "
)


def _exists(store, where: str) -> bool:
    rows = list(store.query(PREFIX + "SELECT * WHERE { " + where + " } LIMIT 1"))
    return len(rows) > 0


def test_page_level_added(engine):
    assert _exists(engine.store, "ex:Page rdfs:subClassOf ex:UIElement .")


def test_role_class_and_individuals(engine):
    for role in ["ContainerRole", "ActionRole", "InputRole", "DisplayRole"]:
        assert _exists(engine.store, f"ex:{role} a ex:Role ."), role


def test_uirole_property_distinct_from_aria_role(engine):
    assert _exists(engine.store, "ex:uiRole rdfs:domain ex:UIElement . ex:uiRole rdfs:range ex:Role .")
    # legacy ARIA ex:role (string) must still be present and unchanged
    assert _exists(engine.store, "ex:role rdfs:range <http://www.w3.org/2001/XMLSchema#string> .")


def test_selfcontained_property(engine):
    assert _exists(
        engine.store,
        "ex:selfContained rdfs:domain ex:UIElement . "
        "ex:selfContained rdfs:range <http://www.w3.org/2001/XMLSchema#boolean> .",
    )
