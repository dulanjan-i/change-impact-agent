"""Build the knowledge graph from cleaned + resolved records, with provenance.

    raw files --adapters--> clean records --resolve--> matches --THIS--> graph.ttl (+ review_queue.csv)

Two kinds of provenance:
  * entity: the node itself carries cia:sourceSystem / cia:sourceRecordId
  * link:   every relationship triple gets an rdf:Statement node with
            sourceSystem, sourceRecordId and matchConfidence (RDF reification)

Usage:  python -m cia.build_graph --data data --out build
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef

from .adapters import load_all
from .resolve import resolve_all, write_review_queue

CIA = Namespace("https://example.org/cia#")
DATA = Namespace("https://example.org/cia/data/")
ONTOLOGY = Path(__file__).resolve().parents[2] / "ontology" / "core.ttl"


def uri(kind: str, ident: str) -> URIRef:
    """Readable, stable URIs: .../data/part/C-0012, .../data/unit/SN-2025-000017."""
    return DATA[f"{kind}/{ident}"]


def customer_id(name: str) -> str:
    """Field service only has customer names, so the id is a slug of the name."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class GraphBuilder:
    def __init__(self) -> None:
        self.g = Graph()
        self.g.bind("cia", CIA)
        self.g.bind("data", DATA)

    # -- entity: type + id + label + where the record came from
    def entity(self, kind: str, ident: str, cls, system: str, record: str, label: str | None = None) -> URIRef:
        s = uri(kind, ident)
        g = self.g
        g.add((s, RDF.type, cls))
        g.add((s, CIA.identifier, Literal(ident)))
        if label:
            g.add((s, RDFS.label, Literal(label)))
        g.add((s, CIA.sourceSystem, Literal(system)))
        g.add((s, CIA.sourceRecordId, Literal(record)))
        return s

    def attr(self, s: URIRef, p, value, datatype=None) -> None:
        if value not in (None, ""):
            self.g.add((s, p, Literal(value, datatype=datatype)))

    # -- link: the triple itself + a statement node holding its provenance
    def link(self, s: URIRef, p: URIRef, o: URIRef, system: str, record: str, confidence: float = 1.0) -> None:
        g = self.g
        g.add((s, p, o))
        stmt = DATA["stmt/" + hashlib.sha1(f"{s}|{p}|{o}".encode()).hexdigest()[:16]]  # deterministic id
        if (stmt, RDF.type, RDF.Statement) in g:
            return  # same fact seen again (e.g. part supplied by X in many POs): keep first provenance
        g.add((stmt, RDF.type, RDF.Statement))
        g.add((stmt, RDF.subject, s))
        g.add((stmt, RDF.predicate, p))
        g.add((stmt, RDF.object, o))
        g.add((stmt, CIA.sourceSystem, Literal(system)))
        g.add((stmt, CIA.sourceRecordId, Literal(record)))
        g.add((stmt, CIA.matchConfidence, Literal(f"{confidence:.2f}", datatype=XSD.decimal)))


def build(data: dict, resolved: dict) -> Graph:
    b = GraphBuilder()
    plm, erp, mes, field, quality = data["plm"], data["erp"], data["mes"], data["field"], data["quality"]

    # ---- PLM: products, assemblies, parts, bill of materials
    for r in plm["products"]:
        b.entity("product", r["product_id"], CIA.Product, "PLM", r["source_record_id"], r["name"])
    for r in plm["assemblies"]:
        b.entity("assembly", r["assembly_id"], CIA.Assembly, "PLM", r["source_record_id"], r["name"])
    part_uri = {}
    for r in plm["parts"]:
        part_uri[r["part_id"]] = b.entity("part", r["part_id"], CIA.Part, "PLM", r["source_record_id"], r["name"])
    kind_of = {**{r["product_id"]: "product" for r in plm["products"]},
               **{r["assembly_id"]: "assembly" for r in plm["assemblies"]},
               **{r["part_id"]: "part" for r in plm["parts"]}}
    for r in plm["bom"]:
        b.link(uri(kind_of[r["parent_id"]], r["parent_id"]), CIA.hasComponent,
               uri(kind_of[r["child_id"]], r["child_id"]), "PLM", r["source_record_id"])

    # ---- ERP: suppliers (as resolved clusters), purchase orders
    sup_of_record = {}
    for s in resolved["suppliers"]:
        sup_of_record[s["erp_supplier_id"]] = s
        b.entity("supplier", s["cluster_id"], CIA.Supplier, "ERP", s["cluster_id"], s["canonical_name"])
    for po in erp["purchase_orders"]:
        p = b.entity("po", po["po_id"], CIA.PurchaseOrder, "ERP", po["po_id"])
        b.attr(p, CIA.status, po["status"])
        b.attr(p, CIA.orderDate, po["order_date"], XSD.date)
        s = sup_of_record[po["erp_supplier_id"]]
        sup = uri("supplier", s["cluster_id"])
        b.link(p, CIA.suppliedBy, sup, "ERP", po["po_id"], s["confidence"])
        if po["part_id"] in part_uri:  # part ref resolved by rule => confidence 1.0
            b.link(part_uri[po["part_id"]], CIA.orderedIn, p, "ERP", po["po_id"])
            b.link(part_uri[po["part_id"]], CIA.suppliedBy, sup, "ERP", po["po_id"], s["confidence"])

    # ---- MES: lots, which PO deliveries they used, units
    lot_product = {}
    for r in mes["lots"]:
        lot = b.entity("lot", r["lot_id"], CIA.ProductionLot, "MES", r["source_record_id"])
        b.attr(lot, CIA.producedDate, r["produced_date"], XSD.date)
        b.link(lot, CIA.ofProduct, uri("product", r["product_id"]), "MES", r["source_record_id"])
        lot_product[r["lot_id"]] = r["product_id"]
    for r in mes["lot_components"]:
        b.link(uri("lot", r["lot_id"]), CIA.usesComponentLot, uri("po", r["po_id"]), "MES", r["source_record_id"])
    for r in mes["units"]:
        u = b.entity("unit", r["serial"], CIA.Unit, "MES", r["source_record_id"])
        b.link(u, CIA.producedIn, uri("lot", r["lot_id"]), "MES", r["source_record_id"])
        b.link(u, CIA.ofProduct, uri("product", lot_product[r["lot_id"]]), "MES", r["source_record_id"])

    # ---- Field service: plants, customers, installations
    for r in field["plants"]:
        pl = b.entity("plant", r["plant_id"], CIA.Plant, "FIELD", r["source_record_id"], r["name"])
        b.attr(pl, CIA.region, r["region"])
        cid = customer_id(r["customer"])
        cu = b.entity("customer", cid, CIA.Customer, "FIELD", r["source_record_id"], r["customer"])
        b.link(pl, CIA.operatedBy, cu, "FIELD", r["source_record_id"])
    for r in field["installed_units"]:
        b.link(uri("unit", r["serial"]), CIA.installedAt, uri("plant", r["plant_id"]), "FIELD", r["source_record_id"])

    # ---- Quality: only ACCEPTED fuzzy links enter the graph; the review queue stays outside
    link_of = {l["report_id"]: l for l in resolved["quality_links"]}
    for r in quality["reports"]:
        q = b.entity("quality", r["report_id"], CIA.QualityIssue, "QUALITY", r["report_id"])
        b.attr(q, CIA.description, r["description"])
        if r["report_id"] in link_of:
            l = link_of[r["report_id"]]
            b.link(q, CIA.concerns, part_uri[l["part_id"]], "QUALITY", r["report_id"], l["confidence"])
    return b.g


def load_graph(build_dir: Path) -> Graph:
    """Ontology + data in one graph, ready to query."""
    g = Graph()
    g.parse(ONTOLOGY, format="turtle")
    g.parse(Path(build_dir) / "graph.ttl", format="turtle")
    return g


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the knowledge graph")
    ap.add_argument("--data", default="data", type=Path)
    ap.add_argument("--out", default="build", type=Path)
    args = ap.parse_args()
    data = load_all(args.data)
    resolved = resolve_all(data)
    g = build(data, resolved)
    args.out.mkdir(parents=True, exist_ok=True)
    g.serialize(args.out / "graph.ttl", format="turtle")
    write_review_queue(resolved["review_queue"], args.out / "review_queue.csv")
    print(f"graph: {len(g)} triples -> {args.out / 'graph.ttl'}; review queue: {len(resolved['review_queue'])} items")


if __name__ == "__main__":
    main()
