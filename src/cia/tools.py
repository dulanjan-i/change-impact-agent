"""The six agent tools as plain, testable functions. The MCP server (server.py) only wraps these.

Guardrails, all enforced here (not by trusting the model):
  * read-only: nothing here writes to the graph; sparql_select accepts SELECT only
  * input validation: ids must look like ids, free text is length-capped
  * row limits: lists are capped and the true total is always reported
  * provenance: every link returned says which system and record it came from
"""
from __future__ import annotations

import re
from collections import deque

from rdflib import RDF, RDFS, Graph, Literal, URIRef
from rdflib.plugins.sparql import prepareQuery
from rapidfuzz import fuzz, process

from .build_graph import CIA
from .impact import impact_of_change as _impact

MAX_ITEMS = 25          # per category / list
MAX_LINKS = 40          # per direction in describe()
MAX_SPARQL_ROWS = 100
MAX_PATH_HOPS = 8
_ID = re.compile(r"^(?:([A-Za-z]+):)?([A-Za-z0-9][A-Za-z0-9._-]{0,63})$")  # optional "Type:" prefix

# Which systems each impact category's path crosses (static, from the ontology chain).
CATEGORY_SOURCES = {
    "assemblies": ["PLM"], "products": ["PLM"], "suppliers": ["ERP"], "open_orders": ["ERP"],
    "lots": ["ERP", "MES"], "units": ["ERP", "MES"], "plants": ["ERP", "MES", "FIELD"],
    "customers": ["ERP", "MES", "FIELD"], "quality_issues": ["QUALITY"],
}
# Links that mean physical traceability. explain_path only walks these: going through
# ofProduct or suppliedBy would connect things merely because they share a product model or
# a supplier, which reads like a real link but is not one.
TRACE_PREDICATES = [CIA.hasComponent, CIA.orderedIn, CIA.usesComponentLot, CIA.producedIn,
                    CIA.installedAt, CIA.operatedBy, CIA.concerns]
FORBIDDEN_SPARQL = re.compile(r"\b(INSERT|DELETE|LOAD|CLEAR|CREATE|DROP|ADD|MOVE|COPY|SERVICE|WITH)\b", re.I)


class ToolError(ValueError):
    """A problem the agent can fix (bad id, wrong type). The message tells it how."""


def _short(uri) -> str:
    return str(uri).split("#")[-1]


def _check_id(value: str, what: str = "id") -> tuple[str | None, str]:
    """Returns (type_prefix_or_None, id). 'Part:L-0002' -> ('Part', 'L-0002')."""
    value = (value or "").strip()
    m = _ID.match(value)
    if not m:
        raise ToolError(f"'{value}' is not a valid {what}. Use find_entity(text) to look up the exact id first.")
    return m.group(1), m.group(2)


class Tools:
    def __init__(self, graph: Graph):
        self.g = graph
        self.by_id: dict[str, list[URIRef]] = {}  # ids are NOT unique across types (part L-0002 vs lot L-0002)
        self.info: dict[URIRef, dict] = {}
        for s, ident in graph.subject_objects(CIA.identifier):
            types = [_short(t) for t in graph.objects(s, RDF.type)]
            label = graph.value(s, RDFS.label)
            self.by_id.setdefault(str(ident), []).append(s)
            self.info[s] = {"id": str(ident), "type": types[0] if types else None,
                            "label": str(label) if label else None}
        self._search_nodes = list(self.info)
        self._search_text = [f"{v['id']} {v['label'] or ''}".lower() for v in self.info.values()]
        # adjacency over traceability links, built once for explain_path
        self.adj: dict[URIRef, list] = {}
        for p in TRACE_PREDICATES:
            for s, o in graph.subject_objects(p):
                self.adj.setdefault(s, []).append((o, p, "forward"))
                self.adj.setdefault(o, []).append((s, p, "backward"))

    # ---------------------------------------------------------------- helpers
    def _node(self, entity_id: str, want_type: str | None = None) -> URIRef:
        prefix, ident = _check_id(entity_id)
        nodes = self.by_id.get(ident, [])
        for t in (prefix, want_type):
            if t:
                nodes = [n for n in nodes if self.info[n]["type"] == t]
        if not nodes:
            other = self.by_id.get(ident)
            if other and want_type:
                raise ToolError(f"'{ident}' is a {self.info[other[0]]['type']}, not a {want_type}.")
            raise ToolError(f"No entity with id '{entity_id}'. Use find_entity(text) to search.")
        if len(nodes) > 1:
            opts = " or ".join(f"'{self.info[n]['type']}:{ident}'" for n in nodes)
            raise ToolError(f"'{ident}' is ambiguous: use {opts}.")
        return nodes[0]

    def _provenance(self, s, p, o) -> dict:
        for st in self.g.subjects(RDF.subject, s):
            if (st, RDF.predicate, p) in self.g and (st, RDF.object, o) in self.g:
                c = self.g.value(st, CIA.matchConfidence)
                return {"source_system": str(self.g.value(st, CIA.sourceSystem)),
                        "source_record": str(self.g.value(st, CIA.sourceRecordId)),
                        "confidence": float(c) if c is not None else None}
        return {"source_system": None, "source_record": None, "confidence": None}

    def _entity_source(self, node) -> dict:
        return {"source_system": str(self.g.value(node, CIA.sourceSystem)),
                "source_record": str(self.g.value(node, CIA.sourceRecordId))}

    # ---------------------------------------------------------------- 1. find_entity
    def find_entity(self, text: str, limit: int = 5) -> dict:
        text = (text or "").strip()
        if not text or len(text) > 200:
            raise ToolError("text must be 1-200 characters")
        limit = max(1, min(int(limit), 10))
        if text in self.by_id:  # exact id (may match several types)
            return {"query": text, "candidates": [{**self.info[n], "score": 100.0} for n in self.by_id[text]]}
        hits = process.extract(text.lower(), self._search_text, scorer=fuzz.WRatio, limit=limit)
        return {"query": text, "candidates": [{**self.info[self._search_nodes[i]], "score": round(s, 1)}
                                              for _, s, i in hits]}

    # ---------------------------------------------------------------- 2. describe
    def describe(self, entity_id: str) -> dict:
        node = self._node(entity_id)
        attrs, out, inc, n_out, n_in = {}, [], [], 0, 0
        for p, o in self.g.predicate_objects(node):
            if p in (RDF.type, CIA.identifier, CIA.sourceSystem, CIA.sourceRecordId):
                continue
            if isinstance(o, Literal):
                attrs[_short(p)] = str(o)
            elif o in self.info:
                n_out += 1
                if len(out) < MAX_LINKS:
                    out.append({"relation": _short(p), "to": self.info[o], **self._provenance(node, p, o)})
        for s, p in self.g.subject_predicates(node):
            if s in self.info and p != RDF.subject:
                n_in += 1
                if len(inc) < MAX_LINKS:
                    inc.append({"relation": _short(p), "from": self.info[s], **self._provenance(s, p, node)})
        return {**self.info[node], "record_source": self._entity_source(node), "attributes": attrs,
                "outgoing": out, "outgoing_total": n_out, "incoming": inc, "incoming_total": n_in,
                "truncated": n_out > len(out) or n_in > len(inc)}

    # ---------------------------------------------------------------- 3. impact_of_change
    def impact_of_change(self, part_id: str) -> dict:
        node = self._node(part_id, want_type="Part")
        res = _impact(self.g, self.info[node]["id"])
        return {
            "part": self.info[node],
            "counts": res["counts"],
            "items": {cat: items[:MAX_ITEMS] for cat, items in res["items"].items()},
            "truncated": {cat: n > MAX_ITEMS for cat, n in res["counts"].items()},
            "sources_per_category": CATEGORY_SOURCES,
            "how_to_verify": "Use explain_path(part_id, any_item_id) to see the exact chain and source records.",
        }

    # ---------------------------------------------------------------- 4. open_orders
    def open_orders(self, part_id: str) -> dict:
        node = self._node(part_id, want_type="Part")
        rows = []
        for po in self.g.objects(node, CIA.orderedIn):
            if str(self.g.value(po, CIA.status)) != "OPEN":
                continue
            sup = self.g.value(po, CIA.suppliedBy)
            rows.append({"po_id": self.info[po]["id"], "order_date": str(self.g.value(po, CIA.orderDate)),
                         "supplier": self.info.get(sup), "supplier_link": self._provenance(po, CIA.suppliedBy, sup),
                         **self._provenance(node, CIA.orderedIn, po)})
        rows.sort(key=lambda r: r["order_date"])
        return {"part": self.info[node], "open_orders_total": len(rows), "open_orders": rows[:MAX_ITEMS]}

    # ---------------------------------------------------------------- 5. explain_path
    def explain_path(self, from_id: str, to_id: str) -> dict:
        start, goal = self._node(from_id), self._node(to_id)
        prev = {start: None}
        queue = deque([(start, 0)])
        while queue:
            cur, depth = queue.popleft()
            if cur == goal:
                break
            if depth >= MAX_PATH_HOPS:
                continue
            for nxt, p, direction in self.adj.get(cur, []):
                if nxt not in prev:
                    prev[nxt] = (cur, p, direction)
                    queue.append((nxt, depth + 1))
        if goal not in prev:
            return {"from": self.info[start], "to": self.info[goal], "found": False,
                    "note": f"No traceability path within {MAX_PATH_HOPS} hops."}
        hops, node = [], goal
        while prev[node] is not None:
            cur, p, direction = prev[node]
            s, o = (cur, node) if direction == "forward" else (node, cur)
            hops.append({"from": self.info[cur], "relation": _short(p), "direction": direction,
                         "to": self.info[node], **self._provenance(s, p, o)})
            node = cur
        hops.reverse()
        return {"from": self.info[start], "to": self.info[goal], "found": True, "hops": hops,
                "systems_crossed": sorted({h["source_system"] for h in hops if h["source_system"]})}

    # ---------------------------------------------------------------- 6. sparql_select
    def sparql_select(self, query: str) -> dict:
        q = (query or "").strip()
        if not q or len(q) > 4000:
            raise ToolError("query must be 1-4000 characters")
        if FORBIDDEN_SPARQL.search(q):
            raise ToolError("Only read-only SELECT queries are allowed (no updates, no SERVICE).")
        try:
            prepared = prepareQuery(q, initNs={"cia": CIA, "rdf": RDF, "rdfs": RDFS})
        except Exception as e:  # noqa: BLE001 - parser errors are returned to the agent to fix
            raise ToolError(f"SPARQL parse error: {e}") from e
        if prepared.algebra.name != "SelectQuery":
            raise ToolError("Only SELECT queries are allowed.")
        rows, total = [], 0
        result = self.g.query(prepared)
        cols = [str(v) for v in result.vars]
        for r in result:
            total += 1
            if total <= MAX_SPARQL_ROWS:
                rows.append({c: (str(r[c]) if r[c] is not None else None) for c in cols})
            elif total > 10 * MAX_SPARQL_ROWS:
                break
        return {"columns": cols, "rows": rows, "row_count_returned": len(rows),
                "truncated": total > MAX_SPARQL_ROWS,
                "note": "Prefixes cia:, rdf:, rdfs: are predefined. Results capped at 100 rows."}
