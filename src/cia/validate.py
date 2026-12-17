"""SHACL validation of the data graph. Violations are REPORTED, never silently fixed.

Usage:  python -m cia.validate --build build      (exit code 1 if the graph does not conform)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pyshacl import validate as shacl_validate
from rdflib import RDF, Graph, Namespace

SH = Namespace("http://www.w3.org/ns/shacl#")

SHAPES = Path(__file__).resolve().parents[2] / "ontology" / "shapes.ttl"


def validate(data: Graph) -> tuple[bool, int, str]:
    """Returns (conforms, number_of_violations, human-readable report)."""
    shapes = Graph().parse(SHAPES, format="turtle")
    conforms, results, text = shacl_validate(data, shacl_graph=shapes, inference="none", advanced=False)
    n = len(set(results.subjects(RDF.type, SH.ValidationResult)))
    return bool(conforms), n, text


def main() -> None:
    ap = argparse.ArgumentParser(description="Validate the knowledge graph with SHACL")
    ap.add_argument("--build", default="build", type=Path)
    args = ap.parse_args()
    data = Graph().parse(args.build / "graph.ttl", format="turtle")
    conforms, n, text = validate(data)
    (args.build / "shacl_report.txt").write_text(text, encoding="utf-8")
    print(f"SHACL: {'conforms' if conforms else f'{n} violations'} -> {args.build / 'shacl_report.txt'}")
    sys.exit(0 if conforms else 1)


if __name__ == "__main__":
    main()
