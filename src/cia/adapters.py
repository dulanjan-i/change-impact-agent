"""One small adapter per source system.

Each loader reads raw files, applies the rules from normalise.py, and tags every record with
source_system + source_record_id (the provenance fields of the ontology).
All adapters return plain dicts/lists so entity resolution and graph building stay independent of file formats.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

from .normalise import norm_date, norm_lot_id, norm_part_id, norm_serial, supplier_key


def _csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _tag(rec: dict, system: str, key: str) -> dict:
    return {**rec, "source_system": system, "source_record_id": rec[key]}


def load_plm(root: Path) -> dict:
    d = Path(root) / "plm"
    return {
        "products": [_tag(r, "PLM", "product_id") for r in _csv(d / "products.csv")],
        "assemblies": [_tag(r, "PLM", "assembly_id") for r in _csv(d / "assemblies.csv")],
        "parts": [_tag(r, "PLM", "part_id") for r in _csv(d / "parts.csv")],
        "bom": [{**r, "qty": int(r["qty"]), "source_system": "PLM", "source_record_id": f"{r['parent_id']}>{r['child_id']}"}
                for r in _csv(d / "bom.csv")],
    }


def load_erp(root: Path) -> dict:
    con = sqlite3.connect(Path(root) / "erp" / "erp.sqlite")
    con.row_factory = sqlite3.Row
    suppliers = [_tag({**dict(r), "supplier_key": supplier_key(r["name"])}, "ERP", "erp_supplier_id")
                 for r in con.execute("SELECT * FROM suppliers")]
    pos = [_tag({**dict(r), "part_id": norm_part_id(r["part_ref"])}, "ERP", "po_id")
           for r in con.execute("SELECT * FROM purchase_orders")]
    con.close()
    return {"suppliers": suppliers, "purchase_orders": pos}


def load_mes(root: Path) -> dict:
    d = Path(root) / "mes"
    return {
        "lots": [_tag({**r, "lot_id": norm_lot_id(r["lot_id"]), "produced_date": norm_date(r["produced_date"])}, "MES", "lot_id")
                 for r in _csv(d / "lots.csv")],
        "lot_components": [{**r, "lot_id": norm_lot_id(r["lot_id"]), "part_id": norm_part_id(r["part_id"]),
                            "source_system": "MES", "source_record_id": f"{norm_lot_id(r['lot_id'])}:{r['po_id']}"}
                           for r in _csv(d / "lot_components.csv")],
        "units": [_tag({**r, "serial": norm_serial(r["serial"]), "lot_id": norm_lot_id(r["lot_id"]),
                        "built_date": norm_date(r["built_date"])}, "MES", "serial") for r in _csv(d / "units.csv")],
    }


def load_field_service(root: Path) -> dict:
    doc = json.loads((Path(root) / "field_service" / "installed_units.json").read_text(encoding="utf-8"))
    plants, installed = [], []
    for p in doc["plants"]:
        plants.append({"plant_id": p["plant_id"], "name": p["name"], "region": p["region"], "customer": p["customer"],
                       "source_system": "FIELD", "source_record_id": p["plant_id"]})
        for u in p["installed_units"]:
            s = norm_serial(u["serial"])
            installed.append({"serial": s, "plant_id": p["plant_id"], "installed": norm_date(u["installed"]),
                              "source_system": "FIELD", "source_record_id": f"{p['plant_id']}:{s}"})
    return {"plants": plants, "installed_units": installed}


def load_quality(root: Path) -> dict:
    return {"reports": [{**_tag(r, "QUALITY", "report_id"), "date": norm_date(r["date"])}
                        for r in _csv(Path(root) / "quality" / "quality_reports.csv")]}


def load_all(root: Path) -> dict:
    return {"plm": load_plm(root), "erp": load_erp(root), "mes": load_mes(root),
            "field": load_field_service(root), "quality": load_quality(root)}
