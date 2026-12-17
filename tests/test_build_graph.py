"""Graph build tests: the graph holds every entity, every link has provenance, and C-0012's chain is connected."""
import json

import pytest
from rdflib import RDF, Graph, URIRef

import generate_data as g
from cia.adapters import load_all
from cia.build_graph import CIA, build, uri
from cia.resolve import resolve_all

PFX = "PREFIX cia:<https://example.org/cia#> PREFIX rdf:<http://www.w3.org/1999/02/22-rdf-syntax-ns#> "


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("raw")
    g.generate(d, 42)
    data = load_all(d)
    return build(data, resolve_all(data)), json.loads((d / "ground_truth.json").read_text())


def count(graph, cls):
    return len(set(graph.subjects(RDF.type, cls)))


def test_entity_counts_match_truth(built):
    graph, gt = built
    t = gt["truth"]
    assert count(graph, CIA.Product) == len(t["products"])
    assert count(graph, CIA.Part) == len(t["parts"])
    assert count(graph, CIA.Supplier) == len(t["suppliers"])       # 24 ERP records merged into 12
    assert count(graph, CIA.PurchaseOrder) == len(t["pos"])
    assert count(graph, CIA.Unit) == len(t["units"])
    assert count(graph, CIA.Plant) == len(t["plants"])
    assert count(graph, CIA.Customer) == len(t["customers"])


def test_every_link_has_a_provenance_statement(built):
    graph, _ = built
    links = {(s, p, o) for s, p, o in graph if str(p).startswith(str(CIA)) and isinstance(o, URIRef)}
    stmts = set(graph.subjects(RDF.type, RDF.Statement))
    covered = {(graph.value(st, RDF.subject), graph.value(st, RDF.predicate), graph.value(st, RDF.object))
               for st in stmts
               if graph.value(st, CIA.sourceSystem) and graph.value(st, CIA.sourceRecordId)
               and graph.value(st, CIA.matchConfidence) is not None}
    assert links and links <= covered


def test_confidences_between_0_and_1(built):
    graph, _ = built
    vals = [float(o) for o in graph.objects(None, CIA.matchConfidence)]
    assert vals and all(0 < v <= 1 for v in vals)


def test_demo_part_chain_is_connected(built):
    graph, gt = built
    q = PFX + """SELECT DISTINCT ?plant WHERE {
        ?part cia:identifier "C-0012" ; cia:orderedIn ?po .
        ?lot cia:usesComponentLot ?po . ?unit cia:producedIn ?lot ; cia:installedAt ?p . ?p cia:identifier ?plant }"""
    plants = {str(r[0]) for r in graph.query(q)}
    assert plants == set(gt["impact"]["C-0012"]["plants"])


def test_turtle_roundtrip(built, tmp_path):
    graph, _ = built
    p = tmp_path / "graph.ttl"
    graph.serialize(p, format="turtle")
    assert len(Graph().parse(p, format="turtle")) == len(graph)
