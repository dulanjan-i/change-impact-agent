"""MCP server exposing the six read-only tools over stdio.

An MCP client (Claude Code, Claude Desktop) starts this as a subprocess and talks JSON-RPC over stdin/stdout.
The docstrings below are what the model reads to choose a tool, so they are written for the model.

Run:   PYTHONPATH=src python -m cia.server          (expects build/graph.ttl; run `make graph` first)
Env:   CIA_BUILD=<dir>  to use another build directory
"""
from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .tools import Tools, ToolError

INSTRUCTIONS = """You answer engineering change-impact questions for a (synthetic) solar-inverter manufacturer.
Data comes from five systems (PLM, ERP, MES, FIELD service, QUALITY) joined into one validated knowledge graph.
Workflow: resolve names to ids with find_entity, then impact_of_change / open_orders, and use explain_path
to show how a link was established. Always cite source systems and record ids from tool results.
Never state a fact that no tool returned. Say when results are truncated. All tools are read-only."""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

mcp = MCPServer("change-impact", instructions=INSTRUCTIONS)
_tools: Tools | None = None


def set_tools(tools: Tools) -> None:
    """Inject a Tools instance (used by tests)."""
    global _tools
    _tools = tools


def tools() -> Tools:
    global _tools
    if _tools is None:
        from .build_graph import load_graph
        build = Path(os.environ.get("CIA_BUILD", Path(__file__).resolve().parents[2] / "build"))
        if not (build / "graph.ttl").exists():
            raise ToolError(f"No graph at {build}/graph.ttl. Run `make graph` first.")
        _tools = Tools(load_graph(build))
    return _tools


@mcp.tool(annotations=READ_ONLY)
def find_entity(text: str, limit: int = 5) -> dict:
    """Fuzzy-search any entity (part, product, supplier, plant, customer, lot, unit, order) by id or name.
    Use this first when the user gives a name ('the 470uF cap', 'Nordic Passives') instead of an exact id.
    Returns candidate ids with their type, label and a match score (0-100)."""
    return tools().find_entity(text, limit)


@mcp.tool(annotations=READ_ONLY)
def describe(entity_id: str) -> dict:
    """Show one entity: its attributes plus incoming and outgoing links, each with the source system,
    source record id and match confidence that established it. Lists are capped at 40 per direction."""
    return tools().describe(entity_id)


@mcp.tool(annotations=READ_ONLY)
def impact_of_change(part_id: str) -> dict:
    """The full impact set of changing a part: assemblies, products, suppliers, open orders, production lots,
    units, plants, customers and known quality issues. Returns exact counts plus up to 25 items per category,
    and which source systems each category is derived from."""
    return tools().impact_of_change(part_id)


@mcp.tool(annotations=READ_ONLY)
def open_orders(part_id: str) -> dict:
    """Purchase orders still OPEN for a part, with supplier, order date and the ERP record behind each."""
    return tools().open_orders(part_id)


@mcp.tool(annotations=READ_ONLY)
def explain_path(from_id: str, to_id: str) -> dict:
    """The chain of relations connecting two entities (e.g. a part and a plant), hop by hop, with the
    system and record behind every hop. Only physical traceability links are followed."""
    return tools().explain_path(from_id, to_id)


@mcp.tool(annotations=READ_ONLY)
def sparql_select(query: str) -> dict:
    """Escape hatch: run a read-only SPARQL SELECT over the graph (prefixes cia:, rdf:, rdfs: predefined;
    max 100 rows). Prefer the other tools. Classes: cia:Product, Assembly, Part, Supplier, PurchaseOrder,
    ProductionLot, Unit, Plant, Customer, QualityIssue. Properties: hasComponent, suppliedBy, orderedIn,
    usesComponentLot, producedIn, ofProduct, installedAt, operatedBy, concerns, identifier, status."""
    return tools().sparql_select(query)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
