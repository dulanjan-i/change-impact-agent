"""Tool and server tests: tool logic + guardrails, and a real MCP client talking to the server over stdio."""
import asyncio
import json
import os
import sys
from pathlib import Path

import generate_data as g
import pytest

from cia.adapters import load_all
from cia.build_graph import build
from cia.resolve import resolve_all
from cia.tools import MAX_ITEMS, MAX_SPARQL_ROWS, ToolError, Tools

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("w")
    g.generate(d / "data", 42)
    data = load_all(d / "data")
    graph = build(data, resolve_all(data))
    (d / "build").mkdir()
    graph.serialize(d / "build" / "graph.ttl", format="turtle")
    from cia.build_graph import load_graph
    return Tools(load_graph(d / "build")), d / "build", json.loads((d / "data" / "ground_truth.json").read_text())


def test_find_entity_resolves_a_name(built):
    t, _, _ = built
    assert t.find_entity("470uF 250V capacitor")["candidates"][0]["id"] == "C-0012"
    assert t.find_entity("C-0012")["candidates"][0]["score"] == 100.0


def test_impact_counts_exact_but_items_capped(built):
    t, _, gt = built
    r = t.impact_of_change("C-0012")
    assert r["counts"]["units"] == len(gt["impact"]["C-0012"]["units"])
    assert len(r["items"]["units"]) == MAX_ITEMS and r["truncated"]["units"]


def test_open_orders_carry_provenance(built):
    t, _, gt = built
    r = t.open_orders("C-0012")
    assert {o["po_id"] for o in r["open_orders"]} == set(gt["impact"]["C-0012"]["open_pos"])
    assert all(o["source_system"] == "ERP" and o["source_record"] == o["po_id"] for o in r["open_orders"])


def test_explain_path_crosses_systems_with_records(built):
    t, _, gt = built
    plant = gt["impact"]["C-0012"]["plants"][0]
    r = t.explain_path("C-0012", plant)
    assert r["found"] and r["systems_crossed"] == ["ERP", "FIELD", "MES"]
    assert all(h["source_record"] for h in r["hops"])
    assert [h["relation"] for h in r["hops"]] == ["orderedIn", "usesComponentLot", "producedIn", "installedAt"]


def test_describe_caps_links(built):
    t, _, _ = built
    d = t.describe("P-300")
    assert d["truncated"] and d["incoming_total"] > len(d["incoming"])


@pytest.mark.parametrize("q", ["DELETE WHERE { ?s ?p ?o }", "INSERT DATA { <a:b> <a:c> <a:d> }",
                               "ASK { ?s ?p ?o }", "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
                               "SELECT * WHERE { SERVICE <http://x> { ?s ?p ?o } }"])
def test_sparql_guard_blocks_non_select(built, q):
    t, _, _ = built
    with pytest.raises(ToolError):
        t.sparql_select(q)


def test_sparql_rows_capped(built):
    t, _, _ = built
    r = t.sparql_select("SELECT ?u WHERE { ?u a cia:Unit }")
    assert r["row_count_returned"] == MAX_SPARQL_ROWS and r["truncated"]


@pytest.mark.parametrize("call", [("describe", ("x'; DROP",)), ("describe", ("NOPE-1",)),
                                  ("impact_of_change", ("P-300",)), ("describe", ("Bogus:C-0012",)), ("find_entity", ("",))])
def test_bad_inputs_rejected_with_guidance(built, call):
    t, _, _ = built
    with pytest.raises(ToolError):
        getattr(t, call[0])(*call[1])


def test_graph_unchanged_after_all_tools(built):
    t, _, gt = built
    before = len(t.g)
    t.find_entity("cap")
    t.describe("C-0012")
    t.impact_of_change("C-0012")
    t.open_orders("C-0012")
    t.explain_path("C-0012", gt["impact"]["C-0012"]["plants"][0])
    t.sparql_select("SELECT * WHERE { ?s ?p ?o } LIMIT 5")
    assert len(t.g) == before


def test_real_mcp_client_over_stdio(built):
    """Start the server like Claude Code would, list tools, call one."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    _, build_dir, _ = built
    params = StdioServerParameters(command=sys.executable, args=["-m", "cia.server"],
                                   env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "CIA_BUILD": str(build_dir)})

    async def run():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = (await s.list_tools()).tools
                res = await s.call_tool("impact_of_change", {"part_id": "C-0012"})
                return tools, res

    tools, res = asyncio.run(run())
    assert {t.name for t in tools} == {"find_entity", "describe", "impact_of_change", "open_orders",
                                       "explain_path", "sparql_select"}
    assert all(t.annotations and t.annotations.read_only_hint and t.annotations.destructive_hint is False for t in tools)
    payload = res.structured_content or json.loads(res.content[0].text)
    payload = payload.get("result", payload)
    assert payload["counts"]["units"] == 282 and not res.is_error


def test_id_collision_between_part_and_lot_is_handled(built):
    """Regression: evaluation found inductor part L-0002 and production lot L-0002 share an id."""
    t, _, gt = built
    assert {c["type"] for c in t.find_entity("L-0002")["candidates"]} == {"Part", "ProductionLot"}
    r = t.impact_of_change("L-0002")                      # tool knows it needs a Part
    assert r["part"]["type"] == "Part"
    assert {i["id"] for i in r["items"]["lots"]} == set(gt["impact"]["L-0002"]["lots"])
    with pytest.raises(ToolError, match="ambiguous"):
        t.describe("L-0002")
    assert t.describe("ProductionLot:L-0002")["type"] == "ProductionLot"
    assert t.describe("Part:L-0002")["type"] == "Part"
