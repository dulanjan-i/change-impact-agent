# Architecture

## 1. The question

An engineer at a solar-inverter manufacturer asks:

> "If we change capacitor **C-0012**, what does that affect?"

The answer is spread across five systems, and each one stores it differently. Answering manually means collecting input from several teams, which takes weeks. The goal is an answer in about a minute, with every step traceable to the record it came from.

## 2. Overview

```mermaid
flowchart LR
    subgraph SRC["① Five source systems (messy)"]
        PLM["PLM<br/>products, parts, BOM"]
        ERP["ERP<br/>suppliers, purchase orders"]
        MES["MES<br/>lots, serial units"]
        FS["Field service<br/>plants, customers"]
        QM["Quality<br/>free-text complaints"]
    end

    subgraph PIPE["② Pipeline: one trusted graph"]
        ADP["Adapters + rules<br/>C12 → C-0012"]
        ER["Entity resolution<br/>same supplier? which part?<br/>low confidence → review queue"]
        KG[("Knowledge graph<br/>facts + provenance<br/>shaped by the ontology")]
        SH["SHACL validation"]
    end

    subgraph AGENT["③ Agent layer"]
        MCP["MCP server<br/>6 read-only tools"]
        LLM["AI agent"]
    end

    ENG(["Engineer"])
    GT[["Ground truth<br/>(answer key)"]]
    EVAL["Evaluation<br/>precision / recall"]

    SRC --> ADP --> ER --> KG --> SH
    SH --> MCP <--> LLM <--> ENG
    GT -. grades .-> EVAL
    ER -. scored by .-> EVAL
    MCP -. scored by .-> EVAL
```

| Layer | Responsibility | Runs |
|---|---|---|
| ① Sources | Raw exports from PLM, ERP, MES, field service and quality | Given |
| ② Pipeline | Normalise IDs, resolve duplicates and free text, build the graph with provenance, validate it with SHACL | Ahead of time (batch) |
| ③ Agent | Answer questions through six small, read-only tools over the validated graph | At question time |

The **ontology** (`ontology/core.ttl`) defines which kinds of entities exist and how they may connect. The graph is built to that model, and the SHACL shapes (`ontology/shapes.ttl`) check that the data actually conforms.

## 3. One question through the system

Real values from the generated data (seed 42):

| Hop | System | What it contributes | Inconsistencies resolved |
|---|---|---|---|
| C-0012 is "Capacitor 470uF 250V", used in assembly **A-014 Fan unit** of product **P-300 Helios 250K** | PLM | Which products contain the part | none; PLM is the master |
| Bought from **Nordic Passives AB**; 6 purchase orders, **4 still open** | ERP | Supplier and orders in flight | Part written as `C12`, `c_0012`, `C0012`; the supplier exists as 3 records: `Nordic Passives AB`, `NORDIC PASSIVES AB`, `NORDIC PASSIVES AB.` |
| Deliveries from those orders went into **6 production lots** (e.g. L-0011 used PO-00247) | MES | Which production batches used it | Lots written `MES-L0011` / `L0011`; two date formats |
| Those lots built **282 units** | MES | Which physical inverters contain it | — |
| The units are installed at **122 plants** run by **12 customers** | Field service | Who is affected and must be informed | Serials with and without dashes |
| Complaints mentioning the part, if any | Quality | Known problems | Free text only, no IDs |

The agent walks this chain through the graph. Each hop carries its source, for example "the lot link came from MES record L-0011:PO-00247".

## 4. Design decisions

| Component | Without it |
|---|---|
| Synthetic generator with ground truth | No shareable data, and no way to measure accuracy |
| Deterministic normalisation rules | Every system keeps its own ID dialect |
| Entity resolution with confidence scores and a review queue | Duplicates and free text stay disconnected, or get merged wrongly |
| Ontology | Five schemas with five different meanings, and no shared model |
| Knowledge graph with provenance | Relations cannot be followed, and answers cannot be explained |
| SHACL validation | The agent would reason confidently over broken data |
| Small, read-only MCP tools | The model could invent answers or change data |
| Evaluation against ground truth | "It works" would only be a claim |
