"""The impact query. "If part X changes, what does that affect?"

Each category is ONE SPARQL property path walked from the part:
    hasComponent+      follow 'has component' one or more times (part -> assembly -> product)
    ^usesComponentLot  follow the arrow BACKWARDS (from a PO to the lots that consumed it)
    a/b                follow a, then b

    Part --orderedIn--> PO <--usesComponentLot-- Lot <--producedIn-- Unit --installedAt--> Plant --operatedBy--> Customer

Usage:  python -m cia.impact C-0012 --build build
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from rdflib import RDF, Graph, Literal, Namespace
from rdflib.plugins.sparql import prepareQuery

CIA = Namespace("https://example.org/cia#")

PREFIX = "PREFIX cia: <https://example.org/cia#>\nPREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"

# category -> graph pattern from ?part to ?x (the thing that is affected)
PATHS = {
    "assemblies": "?x cia:hasComponent ?part . ?x a cia:Assembly .",
    "products":   "?x cia:hasComponent+ ?part . ?x a cia:Product .",
    "suppliers":  "?part cia:suppliedBy ?x .",
    "open_orders": '?part cia:orderedIn ?x . ?x cia:status "OPEN" .',
    "lots":       "?part cia:orderedIn/^cia:usesComponentLot ?x .",
    "units":      "?part cia:orderedIn/^cia:usesComponentLot/^cia:producedIn ?x .",
    "plants":     "?part cia:orderedIn/^cia:usesComponentLot/^cia:producedIn/cia:installedAt ?x .",
    "customers":  "?part cia:orderedIn/^cia:usesComponentLot/^cia:producedIn/cia:installedAt/cia:operatedBy ?x .",
    "quality_issues": "?x cia:concerns ?part .",
}

# prepared once (parsed + optimised), then reused for every part
_QUERIES = {
    cat: prepareQuery(PREFIX + "SELECT DISTINCT ?id ?label WHERE { ?part a cia:Part ; cia:identifier ?pid . "
                      + pattern + " ?x cia:identifier ?id . OPTIONAL { ?x rdfs:label ?label } }")
    for cat, pattern in PATHS.items()
}


def impact_of_change(graph: Graph, part_id: str) -> dict:
    """Full impact set for one part, grouped by type, with counts. Raises KeyError for an unknown part."""
    if not any((s, RDF.type, CIA.Part) in graph for s in graph.subjects(CIA.identifier, Literal(part_id))):
        raise KeyError(f"unknown part id: {part_id}")
    result = {"part_id": part_id, "counts": {}, "items": {}}
    for cat, q in _QUERIES.items():
        rows = graph.query(q, initBindings={"pid": Literal(part_id)})
        items = sorted(({"id": str(r.id), "label": str(r.label) if r.label else None} for r in rows),
                       key=lambda i: i["id"])
        result["items"][cat] = items
        result["counts"][cat] = len(items)
    return result


def main() -> None:
    from .build_graph import load_graph
    ap = argparse.ArgumentParser(description="What does changing this part affect?")
    ap.add_argument("part_id")
    ap.add_argument("--build", default="build", type=Path)
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = ap.parse_args()
    res = impact_of_change(load_graph(args.build), args.part_id)
    if args.json:
        print(json.dumps(res, indent=1))
        return
    print(f"Impact of changing {args.part_id}:")
    for cat, n in res["counts"].items():
        sample = ", ".join((i["label"] or i["id"]) for i in res["items"][cat][:3])
        print(f"  {cat:<15}{n:>5}   {sample}{' ...' if n > 3 else ''}")


if __name__ == "__main__":
    main()
