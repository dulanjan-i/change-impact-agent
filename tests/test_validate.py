"""Validation tests: the real graph conforms, and deliberately broken data is caught (a validator that never fails proves nothing)."""
import generate_data as g
import pytest
from rdflib import Literal

from cia.adapters import load_all
from cia.build_graph import CIA, build, uri
from cia.resolve import resolve_all
from cia.validate import validate


@pytest.fixture(scope="module")
def graph(tmp_path_factory):
    d = tmp_path_factory.mktemp("raw")
    g.generate(d, 42)
    data = load_all(d)
    return build(data, resolve_all(data))


def copy(graph):
    from rdflib import Graph
    c = Graph()
    for t in graph:
        c.add(t)
    return c


def test_real_graph_conforms(graph):
    conforms, n, _ = validate(graph)
    assert conforms and n == 0


def test_unit_with_two_products_is_caught(graph):
    bad = copy(graph)
    bad.add((uri("unit", "SN-2025-000001") if (uri("unit", "SN-2025-000001"), None, None) in bad
             else next(bad.subjects(CIA.producedIn, None)), CIA.ofProduct, uri("product", "P-999")))
    conforms, n, text = validate(bad)
    assert not conforms and n >= 1 and "exactly one Product" in text


def test_po_without_supplier_and_bad_status_is_caught(graph):
    bad = copy(graph)
    po = uri("po", "PO-00001")
    bad.remove((po, CIA.suppliedBy, None))
    bad.set((po, CIA.status, Literal("MAYBE")))
    conforms, n, text = validate(bad)
    assert not conforms and n >= 2
    assert "exactly one Supplier" in text and "OPEN or CLOSED" in text


def test_non_canonical_part_id_is_caught(graph):
    bad = copy(graph)
    bad.set((uri("part", "C-0012"), CIA.identifier, Literal("C12")))
    conforms, _, text = validate(bad)
    assert not conforms and "canonical like C-0012" in text
