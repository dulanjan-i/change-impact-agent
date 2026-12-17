# Demo transcript: a real agent run

Recorded 2026-12-17 by running Claude Code headless against this repo's MCP server, with **only the six
read-only tools allowed** (no shell, no file access). Nothing below is edited except formatting.

Reproduce:

```bash
make graph
claude -p "We want to replace the 470uF 250V capacitor with a part from a new supplier. What does that change affect? Give counts per category, list the open purchase orders, and show one full traceability chain from the part to an affected plant with the source system and record for each hop." --mcp-config .mcp.json --strict-mcp-config --allowedTools "mcp__change-impact__find_entity,mcp__change-impact__describe,mcp__change-impact__impact_of_change,mcp__change-impact__open_orders,mcp__change-impact__explain_path,mcp__change-impact__sparql_select"
```

## Question

> We want to replace the 470uF 250V capacitor with a part from a new supplier. What does that change affect? Give counts per category, list the open purchase orders, and show one full traceability chain from the part to an affected plant with the source system and record for each hop.

## Tool calls the agent chose (4, 6 turns, 12.8 s)

1. `find_entity(text="470uF 250V capacitor")`
2. `impact_of_change(part_id="C-0012")`
3. `open_orders(part_id="C-0012")`
4. `explain_path(from_id="C-0012", to_id="PL-001")`

## Answer

Changing the 470uF 250V capacitor (**C-0012**, "Capacitor 470uF 250V") affects 1 assembly, 1 product, 1 supplier, 4 open purchase orders, 6 lots, 282 units, 122 plants and 12 customers. No quality issues are on record for it.

I resolved the name with a fuzzy search. C-0012 scored 95. The next closest were the 450V and 630V variants (C-0029 and C-0020), which scored 81.

## Counts per category

| Category | Count | Source systems | Items listed |
|---|---|---|---|
| Assemblies | 1 | PLM | A-014 Fan unit |
| Products | 1 | PLM | P-300 Helios 250K |
| Suppliers | 1 | ERP | SUPC-07 Nordic Passives AB (current supplier) |
| Open purchase orders | 4 | ERP | see below |
| Production lots | 6 | ERP, MES | L-0011, L-0023, L-0025, L-0028, L-0032, L-0040 |
| Units | 282 | ERP, MES | 25 of 282 returned |
| Plants | 122 | ERP, MES, FIELD | 25 of 122 returned |
| Customers | 12 | ERP, MES, FIELD | all 12 returned |
| Quality issues | 0 | QUALITY | none |

The tool returns exact counts but only up to 25 items per category. The unit and plant lists are therefore truncated. The other categories are complete.

The 12 customers are Adria Power Srl, Bavaria Photovoltaik KG, Elbe Energie GmbH, EnergieKontor Sued AG, GreenGrid Betreiber GmbH, Helio Invest BV, Iberia Solar SL, Lausitz Solar GmbH, Nordwind Solar AG, Polska Energia Sp. z o.o., Solarpark Mitte GmbH and Sonnenstrom Energie GmbH.

## Open purchase orders

All four are with Nordic Passives AB (SUPC-07). Source is ERP, confidence 1.0.

| PO | Order date |
|---|---|
| PO-00194 | 2025-02-02 |
| PO-00114 | 2026-04-12 |
| PO-00036 | 2026-05-09 |
| PO-00204 | 2026-06-14 |

PO-00194 has been open since February 2025. Check whether it is really still open or just never closed out.

## Traceability chain: part to Solar Park 001 (PL-001)

| Hop | From → To | Relation | Source system | Record |
|---|---|---|---|---|
| 1 | C-0012 → PO-00247 | orderedIn | ERP | PO-00247 |
| 2 | PO-00247 → Lot L-0011 | usesComponentLot | MES | L-0011:PO-00247 |
| 3 | L-0011 → Unit SN-2025-001566 | producedIn | MES | SN-2025-001566 |
| 4 | SN-2025-001566 → PL-001 | installedAt | FIELD | PL-001:SN-2025-001566 |

Every hop has confidence 1.0, and the chain crosses ERP, MES and FIELD.

PO-00247 is the purchase order in this chain, but it is not among the four open orders. Its link to the lot comes from a historical, already-received order. That is why the lots and units are affected even though only four POs are open.
