"""Ontology tests: the ontology parses and contains the expected classes, relations and provenance fields."""
from pathlib import Path

from rdflib import Graph, Namespace, RDF, RDFS, OWL

CIA = Namespace("https://example.org/cia#")
TTL = Path(__file__).resolve().parents[1] / "ontology" / "core.ttl"

CLASSES = ["Product", "Assembly", "Part", "Supplier", "PurchaseOrder", "ProductionLot",
           "Unit", "Plant", "Customer", "ChangeRequest", "QualityIssue"]
RELATIONS = ["hasComponent", "suppliedBy", "orderedIn", "usesComponentLot", "producedIn",
             "installedAt", "operatedBy", "concerns", "proposesChangeTo", "ofProduct"]


def load():
    g = Graph()
    g.parse(TTL, format="turtle")
    return g


def test_parses():
    assert len(load()) > 100


def test_all_plan_classes_exist_with_comments():
    g = load()
    for c in CLASSES:
        assert (CIA[c], RDF.type, OWL.Class) in g, c
        assert (CIA[c], RDFS.comment, None) in g, f"{c} has no comment"


def test_all_relations_declared_with_domain_and_range():
    g = load()
    for r in RELATIONS:
        assert (CIA[r], RDF.type, OWL.ObjectProperty) in g, r
        assert (CIA[r], RDFS.domain, None) in g and (CIA[r], RDFS.range, None) in g, r


def test_has_component_is_transitive():
    assert (CIA.hasComponent, RDF.type, OWL.TransitiveProperty) in load()


def test_provenance_fields_declared():
    g = load()
    for p in ("sourceSystem", "sourceRecordId", "matchConfidence"):
        assert (CIA[p], RDF.type, OWL.DatatypeProperty) in g


def test_transitivity_works_in_sparql_path():
    """Product -> Assembly -> Part: the path hasComponent+ finds the grandchild."""
    g = load()
    for s, o in [("P1", "A1"), ("A1", "C1")]:
        g.add((CIA[s], CIA.hasComponent, CIA[o]))
    rows = list(g.query("PREFIX cia:<https://example.org/cia#> SELECT ?x WHERE { cia:P1 cia:hasComponent+ ?x }"))
    assert {str(r[0]).split('#')[1] for r in rows} == {"A1", "C1"}
