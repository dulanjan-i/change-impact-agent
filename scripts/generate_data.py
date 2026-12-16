#!/usr/bin/env python3
"""Generate five synthetic, deliberately messy source systems + ground truth.

Overview:
    1. build_truth()  -> one clean, hidden "reality" (the answer key)
    2. write_*()      -> five exporters, each writes ONE system's messy view of it
    3. ground_truth.json keeps the answer key + the mapping from messy -> true IDs,
       so the pipeline can later be scored with real precision / recall.

All data is synthetic. Same seed => byte-identical output (reproducible).

Usage:  python scripts/generate_data.py --out data --seed 42
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

# ---------------------------------------------------------------- sizes
N_PARTS = 80
N_POS = 300
N_LOTS = 40
N_UNITS = 2000
N_PLANTS = 150
N_QUALITY = 60

PRODUCTS = [
    ("P-100", "Helios 5K", "Residential"),
    ("P-200", "Helios 50K", "Commercial"),
    ("P-300", "Helios 250K", "Utility"),
]
ASSEMBLY_NAMES = [
    "Power stage", "DC input board", "Control board", "Cooling module", "Housing",
    "AC output filter", "EMC filter", "Gate driver board", "DC link", "Display module",
    "Communication module", "Relay unit", "Sensor board", "Fan unit", "Auxiliary supply",
]
SUPPLIERS = [  # index matters: TYPE_SUPPLIERS below points into this list
    "Kondensator GmbH", "Widerstand AG", "Halbleiter Werke GmbH", "Siliconix Elektronik GmbH",
    "Magnetics Nord GmbH", "Kuehltechnik Sued GmbH", "Gehaeuse Partner GmbH",
    "Steckverbinder Mueller GmbH", "Leiterplatten Express AG", "Solar Parts Europe BV",
    "PowerChip Components Ltd", "Nordic Passives AB",
]
# part-type letter -> (human kind word, short alias used in free text, preferred supplier indexes)
PART_TYPES = {
    "C": ("Capacitor", "cap", [0, 9, 11]),
    "R": ("Resistor", "res", [1, 11, 9]),
    "Q": ("Transistor", "FET", [2, 3, 10]),
    "L": ("Inductor", "choke", [4, 10]),
    "U": ("Controller IC", "IC", [3, 2, 10]),
    "M": ("Mechanical part", "mech part", [5, 6]),
    "X": ("Connector", "conn", [7, 8]),
}
TYPE_WEIGHTS = {"C": 25, "R": 20, "Q": 12, "L": 10, "U": 10, "M": 12, "X": 11}
REGIONS = ["Bayern", "Baden-Wuerttemberg", "Brandenburg", "Niedersachsen", "Sachsen",
           "Nordrhein-Westfalen", "Spain-South", "Italy-South", "Netherlands", "Poland"]
CUSTOMERS = [
    "Sonnenstrom Energie GmbH", "Nordwind Solar AG", "GreenGrid Betreiber GmbH",
    "Bavaria Photovoltaik KG", "Solarpark Mitte GmbH", "EnergieKontor Sued AG",
    "Helio Invest BV", "Iberia Solar SL", "Polska Energia Sp. z o.o.",
    "Adria Power Srl", "Lausitz Solar GmbH", "Elbe Energie GmbH",
]


# ================================================================= 1. THE TRUTH
def _spec(letter: str, rng: random.Random) -> str:
    """Make a plausible spec string for a part type, e.g. '470uF 450V'."""
    if letter == "C":
        return f"{rng.choice(['100nF','1uF','10uF','47uF','220uF','470uF','1000uF','2200uF'])} {rng.choice(['50V','250V','450V','630V'])}"
    if letter == "R":
        return f"{rng.choice(['0.1R','2.2R','1k','4.7k','10k','47k','100k'])} {rng.choice(['0.25W','1W','5W','50W'])}"
    if letter == "Q":
        return f"{rng.choice(['IGBT','SiC MOSFET','MOSFET'])} {rng.choice(['600V','1200V','1700V'])} {rng.choice([20,40,75,100,150])}A"
    if letter == "L":
        return f"{rng.choice(['10uH','100uH','1mH','2.2mH'])} {rng.choice(['5A','20A','50A'])}"
    if letter == "U":
        return f"{rng.choice(['DSP','gate driver','ADC','supervisor'])} {rng.choice(['rev A','rev B','rev C'])}"
    if letter == "M":
        return f"{rng.choice(['heatsink','enclosure panel','bracket','fan'])} {rng.choice(['small','medium','large'])}"
    return f"{rng.choice(['M12','DC plug','AC terminal','RJ45'])} {rng.choice(['2-pin','4-pin','8-pin'])}"


def build_truth(rng: random.Random) -> dict:
    """The clean reality. Every other file is derived from this."""
    # --- parts: global number 1..80, so ids look like C-0012, R-0003 ...
    letters = list(TYPE_WEIGHTS)
    weights = list(TYPE_WEIGHTS.values())
    parts, seen_names = [], set()
    for n in range(1, N_PARTS + 1):
        letter = "C" if n == 12 else rng.choices(letters, weights)[0]  # C-0012 is our demo part
        kind = PART_TYPES[letter][0]
        name = f"{kind} {_spec(letter, rng)}"
        k = 0
        while name in seen_names:          # names must be unique, or free-text matching is hopeless
            k += 1
            name = f"{kind} {_spec(letter, rng)}" if k < 20 else f"{name} v{k}"
        seen_names.add(name)
        parts.append({"part_id": f"{letter}-{n:04d}", "name": name, "category": kind, "letter": letter})

    # --- assemblies, grouped 5 per product
    assemblies = [{"assembly_id": f"A-{i+1:03d}", "name": nm, "product_id": PRODUCTS[i // 5][0]}
                  for i, nm in enumerate(ASSEMBLY_NAMES)]

    # --- BOM: every part used at least once, then top up each assembly to 6-10 parts (=> sharing)
    asm_parts = {a["assembly_id"]: set() for a in assemblies}
    for p in parts:
        asm_parts[rng.choice(assemblies)["assembly_id"]].add(p["part_id"])
    for a in assemblies:
        target = rng.randint(6, 10)
        while len(asm_parts[a["assembly_id"]]) < target:
            asm_parts[a["assembly_id"]].add(rng.choice(parts)["part_id"])

    # --- suppliers + which suppliers can deliver which part
    suppliers = [{"supplier_id": f"SUP-{i+1:02d}", "name": nm} for i, nm in enumerate(SUPPLIERS)]
    part_suppliers = {}
    for p in parts:
        pref = PART_TYPES[p["letter"]][2]
        chosen = rng.sample(pref, k=1 if rng.random() < 0.8 else min(2, len(pref)))
        part_suppliers[p["part_id"]] = [suppliers[i]["supplier_id"] for i in chosen]

    # --- ERP supplier records: one real supplier may exist as 1-3 duplicate records (the mess)
    erp_suppliers, erp_by_true = [], {}
    counter = 1001
    for s in suppliers:
        names = [s["name"]]
        for _ in range(rng.randint(0, 2)):
            v = supplier_variant(s["name"], rng)
            if v not in names:
                names.append(v)
        erp_by_true[s["supplier_id"]] = []
        for nm in names:
            rec = {"erp_supplier_id": f"S{counter}", "name": nm, "supplier_id": s["supplier_id"],
                   "country": "DE" if "GmbH" in s["name"] or "AG" in s["name"] else "EU"}
            counter += 1
            erp_suppliers.append(rec)
            erp_by_true[s["supplier_id"]].append(rec["erp_supplier_id"])

    # --- purchase orders
    start, end = date(2024, 1, 1), date(2026, 6, 30)
    pos = []
    for i in range(1, N_POS + 1):
        p = rng.choice(parts)["part_id"]
        sup = rng.choice(part_suppliers[p])
        d = start + timedelta(days=rng.randint(0, (end - start).days))
        pos.append({
            "po_id": f"PO-{i:05d}", "part_id": p, "supplier_id": sup,
            "erp_supplier_id": rng.choice(erp_by_true[sup]),
            "qty": rng.choice([100, 250, 500, 1000, 5000]),
            "order_date": d.isoformat(),
            "status": "OPEN" if (d > date(2026, 3, 31) and rng.random() < 0.7) or rng.random() < 0.05 else "CLOSED",
        })
    pos_by_part: dict[str, list] = {}
    for po in pos:
        pos_by_part.setdefault(po["part_id"], []).append(po)

    # --- production lots: each builds one product; records which PO delivery each component came from
    product_parts = {pr[0]: set() for pr in PRODUCTS}
    for a in assemblies:
        product_parts[a["product_id"]] |= asm_parts[a["assembly_id"]]
    lots, lot_components = [], []
    lot_start = date(2025, 3, 1)
    for i in range(1, N_LOTS + 1):
        prod = rng.choice(PRODUCTS)[0]
        d = lot_start + timedelta(days=rng.randint(0, 540))
        lots.append({"lot_id": f"L-{i:04d}", "product_id": prod, "produced_date": d.isoformat()})
        for part_id in rng.sample(sorted(product_parts[prod]), k=min(14, len(product_parts[prod]))):
            earlier = [po for po in pos_by_part.get(part_id, []) if po["order_date"] <= d.isoformat()]
            if earlier:  # a lot can only use parts that were ordered before it was built
                lot_components.append({"lot_id": f"L-{i:04d}", "part_id": part_id, "po_id": rng.choice(earlier)["po_id"]})

    # --- customers, plants, units
    customers = [{"customer_id": f"CU-{i+1:02d}", "name": nm} for i, nm in enumerate(CUSTOMERS)]
    plants = [{"plant_id": f"PL-{i:03d}", "name": f"Solar Park {i:03d}", "region": rng.choice(REGIONS),
               "customer_id": rng.choice(customers)["customer_id"]} for i in range(1, N_PLANTS + 1)]
    units, seq = [], 0
    for _ in range(N_UNITS):
        lot = rng.choice(lots)
        seq += 1
        year = lot["produced_date"][:4]
        installed = rng.random() < 0.85  # ~15% still in stock / not yet installed
        inst_date = None
        if installed:
            inst_date = (date.fromisoformat(lot["produced_date"]) + timedelta(days=rng.randint(30, 180))).isoformat()
        units.append({"serial": f"SN-{year}-{seq:06d}", "lot_id": lot["lot_id"], "product_id": lot["product_id"],
                      "plant_id": rng.choice(plants)["plant_id"] if installed else None, "installed_date": inst_date})

    # --- quality issues: each concerns ONE true part, but the report only has free text
    quality = []
    q_start = date(2025, 6, 1)
    for i in range(1, N_QUALITY + 1):
        p = rng.choice(parts)
        quality.append({"report_id": f"QR-{i:04d}", "part_id": p["part_id"],
                        "date": (q_start + timedelta(days=rng.randint(0, 480))).isoformat(),
                        "kind": rng.choice(["Complaint", "NCR"]),
                        "severity": rng.choice(["low", "medium", "high"])})

    return {
        "parts": parts, "assemblies": assemblies, "asm_parts": {k: sorted(v) for k, v in asm_parts.items()},
        "suppliers": suppliers, "part_suppliers": part_suppliers, "erp_suppliers": erp_suppliers,
        "pos": pos, "lots": lots, "lot_components": lot_components, "customers": customers,
        "plants": plants, "units": units, "quality": quality,
        "products": [{"product_id": a, "name": b, "family": c} for a, b, c in PRODUCTS],
    }


# ================================================================= MESS-MAKERS (the planted inconsistencies)
def supplier_variant(name: str, rng: random.Random) -> str:
    """'Kondensator GmbH' -> 'KONDENSATOR GMBH.', 'Kondensator', 'kondensator gmbh' ..."""
    stem = name
    for suf in (" GmbH", " AG", " BV", " Ltd", " AB"):
        stem = stem.replace(suf, "")
    options = [name.upper(), name.upper() + ".", stem, name.lower(), name.replace("GmbH", "G.m.b.H."), name + " ."]
    options = [o for o in options if o != name]
    return rng.choice(options)


def part_ref_variant(part_id: str, rng: random.Random) -> str:
    """ERP writes part ids sloppily: 'C-0012' -> 'C12', 'c_0012', 'C0012' (or sometimes correctly)."""
    letter, num = part_id.split("-")
    n = int(num)
    return rng.choice([f"{letter}{n}", f"{letter.lower()}_{n:04d}", f"{letter}{n:04d}", part_id])


def mes_lot_variant(lot_id: str, rng: random.Random) -> str:
    """MES prefixes lot ids: 'L-0007' -> 'MES-L0007' or 'L0007'."""
    n = int(lot_id.split("-")[1])
    return rng.choice([f"MES-L{n:04d}", f"L{n:04d}"])


def mes_date(iso: str | None, rng: random.Random) -> str:
    """MES writes dates in TWO formats: 2025-03-01 or 01.03.2025."""
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return iso if rng.random() < 0.5 else f"{d}.{m}.{y}"


def serial_variant(serial: str, rng: random.Random) -> str:
    """Field service drops the dashes about half the time: SN-2026-000123 -> SN2026000123."""
    return serial if rng.random() < 0.5 else serial.replace("-", "")


def free_text(part: dict, report: dict, rng: random.Random) -> str:
    """Quality staff type part names in prose, never IDs."""
    kind, alias, _ = PART_TYPES[part["letter"]]
    spec = part["name"][len(kind) + 1:]
    mention = rng.choice([part["name"], part["name"].lower(), f"{alias} {spec}", f"{spec} {kind.lower()}"])
    template = rng.choice([
        "Customer reported inverter shutdown after {n} months; suspected {m}.",
        "Incoming inspection: {m} out of tolerance, batch put on hold.",
        "Field return: {m} showed discoloration and overheating.",
        "NCR raised, {m} dimensions deviate from drawing.",
        "Intermittent fault traced to {m} after {n} months in operation.",
    ])
    return template.format(m=mention, n=rng.randint(2, 30))


# ================================================================= 2. EXPORTERS (one per system)
def _csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_plm(t: dict, out: Path) -> None:
    """PLM = engineering. Clean canonical ids; this is the 'master' for parts and BOM."""
    _csv(out / "plm/products.csv", ["product_id", "name", "family"],
         [[p["product_id"], p["name"], p["family"]] for p in t["products"]])
    _csv(out / "plm/assemblies.csv", ["assembly_id", "name"], [[a["assembly_id"], a["name"]] for a in t["assemblies"]])
    _csv(out / "plm/parts.csv", ["part_id", "name", "category"], [[p["part_id"], p["name"], p["category"]] for p in t["parts"]])
    bom = [[a["product_id"], a["assembly_id"], 1] for a in t["assemblies"]]
    bom += [[aid, pid, 1] for aid, plist in t["asm_parts"].items() for pid in plist]
    _csv(out / "plm/bom.csv", ["parent_id", "child_id", "qty"], bom)


def write_erp(t: dict, out: Path, rng: random.Random) -> None:
    """ERP = purchasing, SQLite. Duplicate supplier records, name variants, sloppy part ids."""
    path = out / "erp/erp.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE suppliers (erp_supplier_id TEXT PRIMARY KEY, name TEXT, country TEXT)")
    con.execute("CREATE TABLE purchase_orders (po_id TEXT PRIMARY KEY, erp_supplier_id TEXT, part_ref TEXT, "
                "qty INTEGER, order_date TEXT, status TEXT)")
    con.executemany("INSERT INTO suppliers VALUES (?,?,?)", [(s["erp_supplier_id"], s["name"], s["country"]) for s in t["erp_suppliers"]])
    con.executemany("INSERT INTO purchase_orders VALUES (?,?,?,?,?,?)",
                    [(p["po_id"], p["erp_supplier_id"], part_ref_variant(p["part_id"], rng), p["qty"], p["order_date"], p["status"]) for p in t["pos"]])
    con.commit()
    con.close()


def write_mes(t: dict, out: Path, rng: random.Random) -> None:
    """MES = production. Prefixed lot ids, two date formats."""
    _csv(out / "mes/lots.csv", ["lot_id", "product_id", "produced_date"],
         [[f"MES-L{int(l['lot_id'][2:]):04d}", l["product_id"], mes_date(l["produced_date"], rng)] for l in t["lots"]])
    _csv(out / "mes/lot_components.csv", ["lot_id", "part_id", "po_id"],
         [[mes_lot_variant(c["lot_id"], rng), c["part_id"], c["po_id"]] for c in t["lot_components"]])
    lot_date = {l["lot_id"]: l["produced_date"] for l in t["lots"]}
    _csv(out / "mes/units.csv", ["serial", "lot_id", "built_date"],
         [[u["serial"], mes_lot_variant(u["lot_id"], rng), mes_date(lot_date[u["lot_id"]], rng)] for u in t["units"]])


def write_field_service(t: dict, out: Path, rng: random.Random) -> None:
    """Field service = installed units at plants. JSON; serials with/without dashes."""
    cust = {c["customer_id"]: c["name"] for c in t["customers"]}
    by_plant: dict[str, list] = {p["plant_id"]: [] for p in t["plants"]}
    for u in t["units"]:
        if u["plant_id"]:
            by_plant[u["plant_id"]].append({"serial": serial_variant(u["serial"], rng), "installed": u["installed_date"]})
    doc = {"plants": [{"plant_id": p["plant_id"], "name": p["name"], "region": p["region"],
                       "customer": cust[p["customer_id"]], "installed_units": by_plant[p["plant_id"]]} for p in t["plants"]]}
    path = out / "field_service/installed_units.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")


def write_quality(t: dict, out: Path, rng: random.Random) -> None:
    """Quality = complaints/NCRs. NO part ids, only free text."""
    part = {p["part_id"]: p for p in t["parts"]}
    _csv(out / "quality/quality_reports.csv", ["report_id", "date", "type", "severity", "description"],
         [[q["report_id"], q["date"], q["kind"], q["severity"], free_text(part[q["part_id"]], q, rng)] for q in t["quality"]])


# ================================================================= 3. THE ANSWER KEY
def compute_impact(t: dict) -> dict:
    """For every part: the TRUE set of things a change to it touches. The impact query is graded against this."""
    asm_of: dict[str, set] = {}
    for aid, plist in t["asm_parts"].items():
        for pid in plist:
            asm_of.setdefault(pid, set()).add(aid)
    prod_of_asm = {a["assembly_id"]: a["product_id"] for a in t["assemblies"]}
    unit_plant = {u["serial"]: u["plant_id"] for u in t["units"]}
    units_of_lot: dict[str, list] = {}
    for u in t["units"]:
        units_of_lot.setdefault(u["lot_id"], []).append(u["serial"])
    plant_cust = {p["plant_id"]: p["customer_id"] for p in t["plants"]}
    lots_of_part: dict[str, set] = {}
    for c in t["lot_components"]:
        lots_of_part.setdefault(c["part_id"], set()).add(c["lot_id"])
    impact = {}
    for p in t["parts"]:
        pid = p["part_id"]
        lots = sorted(lots_of_part.get(pid, []))
        units = sorted(s for l in lots for s in units_of_lot.get(l, []))
        plants = sorted({unit_plant[s] for s in units if unit_plant[s]})
        impact[pid] = {
            "assemblies": sorted(asm_of.get(pid, [])),
            "products": sorted({prod_of_asm[a] for a in asm_of.get(pid, [])}),
            "lots": lots, "units": units, "plants": plants,
            "customers": sorted({plant_cust[pl] for pl in plants}),
            "suppliers": sorted(t["part_suppliers"][pid]),
            "open_pos": sorted(po["po_id"] for po in t["pos"] if po["part_id"] == pid and po["status"] == "OPEN"),
        }
    return impact


def write_ground_truth(t: dict, out: Path, rng: random.Random) -> None:
    """Answer key. Includes the mapping 'messy value -> true id' used to score entity resolution."""
    t = dict(t)
    # we replay the variant functions deterministically per record by recording what ERP actually stored
    con = sqlite3.connect(out / "erp/erp.sqlite")
    part_ref_map = {ref: None for (ref,) in con.execute("SELECT DISTINCT part_ref FROM purchase_orders")}
    po_ref = dict(con.execute("SELECT po_id, part_ref FROM purchase_orders"))
    con.close()
    po_true = {p["po_id"]: p["part_id"] for p in t["pos"]}
    for po_id, ref in po_ref.items():
        part_ref_map[ref] = po_true[po_id]
    gt = {
        "seed_note": "synthetic data; regenerate with scripts/generate_data.py",
        "truth": {k: t[k] for k in ("products", "assemblies", "asm_parts", "parts", "suppliers", "part_suppliers",
                                    "pos", "lots", "lot_components", "customers", "plants", "units", "quality")},
        "er_answer_key": {
            "erp_supplier_to_supplier": {s["erp_supplier_id"]: s["supplier_id"] for s in t["erp_suppliers"]},
            "erp_part_ref_to_part": part_ref_map,
            "quality_report_to_part": {q["report_id"]: q["part_id"] for q in t["quality"]},
        },
        "impact": compute_impact(t),
    }
    (out / "ground_truth.json").write_text(json.dumps(gt, indent=1), encoding="utf-8")


# ================================================================= entry point
def generate(out: Path, seed: int = 42) -> dict:
    # one Random per concern keeps outputs stable even if one exporter changes later
    rng_truth, rng_erp, rng_mes, rng_fs, rng_q = (random.Random(f"{seed}-{n}") for n in ("truth", "erp", "mes", "fs", "q"))
    out.mkdir(parents=True, exist_ok=True)
    t = build_truth(rng_truth)
    write_plm(t, out)
    write_erp(t, out, rng_erp)
    write_mes(t, out, rng_mes)
    write_field_service(t, out, rng_fs)
    write_quality(t, out, rng_q)
    write_ground_truth(t, out, rng_truth)
    return t


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="data", type=Path)
    ap.add_argument("--seed", default=42, type=int)
    args = ap.parse_args()
    t = generate(args.out, args.seed)
    print(f"Wrote 5 systems + ground_truth.json to {args.out}/")
    print(f"  parts={len(t['parts'])} suppliers={len(t['suppliers'])} (ERP records={len(t['erp_suppliers'])}) "
          f"POs={len(t['pos'])} lots={len(t['lots'])} units={len(t['units'])} plants={len(t['plants'])} quality={len(t['quality'])}")


if __name__ == "__main__":
    main()
